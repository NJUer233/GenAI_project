"""求职助手（对话式 Agent）。

在外部工具（GitHub、网页搜索、技能指南、MCP）之外，提供一组"内部工具"读取和操作用户自己的数据：
查看匹配报告、题目得分、简历；生成题目、写文书、做简历体检、提炼故事、发起后台调研等。
所有内部工具都在当前会话（workspace）范围内校验归属，模型无法访问其他用户的数据。
"""

import json
import re
from collections.abc import Callable
from datetime import datetime

from sqlalchemy.orm import Session

from app.agent.runner import run_research
from app.agent.tools.base import Tool, ToolError, ToolRegistry
from app.agent.tools.skills import scope_registry
from app.core.config import Settings
from app.core.errors import AppError
from app.db.models import Application, ChatMessage, Conversation, Question, Story, Workspace
from app.llm import prompts_ext
from app.llm.client import LLMClient
from app.llm.prompts import VERSIONS
from app.schemas.domain import JDProfile
from app.services import applications as apps
from app.services import jobs
from app.services.actions import do_match, do_questions
from app.services.health import check_resume
from app.services.stories import coverage, generate_stories
from app.services.tracker import dashboard
from app.services.writings import create_writing
from app.services.usage import TrackedLLM

HISTORY_LIMIT = 12
# 历史消息里附带的上一轮工具调用摘要长度，让模型在追问时不必重复调用工具
HISTORY_TRACE_CHARS = 1200
# 会写入用户数据或发起后台任务的工具；受 runner 的写操作防护约束
SIDE_EFFECT_TOOLS = {"run_match", "generate_questions", "write_document", "build_story_bank", "start_research"}
# 其中只新增记录的工具：读过 JD 原文后仍可执行（start_research 会联网，不在其中）
ADDITIVE_TOOLS = {"run_match", "generate_questions", "write_document", "build_story_bank"}
# 返回第三方内容的内部工具：JD 原文来自招聘方网页 / 他人文本，调研结果由网页内容生成。
# 读过这些内容后，本轮只允许 ADDITIVE_TOOLS 中的写操作，内容也不带进对话历史
EXTERNAL_OUTPUT_TOOLS = {
    "get_documents": lambda a: a.get("which", "both") in ("jd", "both"),
    "get_latest_job_result": True,
}
_ACTIVE_JOB = ("queued", "running")
# 从用户原话判断本轮明确要求了哪些"只新增"操作：读过网页后，只有这些写操作仍可在同一轮执行
# （如"先搜面经再出题"）。只看用户消息，网页内容影响不到；宁可漏判（用户再说一次即可），不要过宽
REQUEST_PATTERNS = {
    "generate_questions": r"出(几|一|些|点|套|批)?[道个]?题|面试题|题目|考题|练习题|模拟题|interview questions?|quiz",
    "write_document": r"求职信|自荐信|cover.?letter|自我介绍|self.?intro|感谢信|thank.?you|内推|referral"
                      r"|电梯演讲|elevator|文书",
    "run_match": r"匹配|match",
    "build_story_bank": r"故事|STAR|stor(y|ies)",
}


def requested_actions(text: str) -> set[str]:
    return {name for name, pat in REQUEST_PATTERNS.items() if re.search(pat, text or "", re.I)}
WRITING_KINDS = ["cover_letter", "self_intro", "thank_you", "referral_request", "elevator_pitch"]


def _obj(props: dict, required: list[str] | None = None) -> dict:
    return {"type": "object", "properties": props, "required": required or []}


_APP_ID = {"application_id": {"type": "string", "description": "投递 ID；对话已绑定投递时可省略"}}


class InternalTools:
    """把业务能力包装成函数调用工具。每个实例绑定一个数据库会话、一个用户会话和（可选的）当前投递。"""

    def __init__(self, db: Session, llm: TrackedLLM, settings: Settings, ws: Workspace,
                 default_app_id: str | None, client: LLMClient, tool_factory: Callable):
        self.db, self.llm, self.settings, self.ws = db, llm, settings, ws
        self.default_app_id = default_app_id
        self.client, self.tool_factory = client, tool_factory

    # ---- 辅助 ----

    def _app(self, args: dict) -> Application:
        app_id = args.get("application_id") or self.default_app_id
        if not app_id:
            raise ToolError("需要 application_id：先调用 list_applications 查看用户的投递")
        app = self.db.get(Application, app_id)
        if not app or app.workspace_id != self.ws.id:
            raise ToolError("投递不存在")
        return app

    @staticmethod
    def _guard(fn: Callable[[dict], dict]) -> Callable[[dict], dict]:
        def wrapped(args: dict) -> dict:
            try:
                return fn(args)
            except AppError as e:  # 业务错误（如"请先生成匹配报告"）交给模型理解并告诉用户
                raise ToolError(e.message) from e

        return wrapped

    # ---- 读取 ----

    def list_applications(self, args):
        rows = self.db.query(Application).filter(Application.workspace_id == self.ws.id).all()
        return {"items": [{"application_id": a.id, "title": a.title, "status": a.status,
                           "match_score": apps.compute_progress(a).match_score,
                           "interview_at": a.interview_at.isoformat() if a.interview_at else None,
                           "deadline": a.deadline.isoformat() if a.deadline else None} for a in rows]}

    def get_dashboard(self, args):
        d = dashboard(self.db, self.ws)
        return {k: d[k] for k in ("by_status", "upcoming", "common_gaps", "practice", "next_actions")}

    def get_match_report(self, args):
        app = self._app(args)
        r = apps.require_latest_match(app).result
        return {
            "overall_score": r["overall_score"], "sub_scores": r["sub_scores"], "summary": r["summary"],
            "items": [{"id": i["requirement_id"], "requirement": i["requirement"], "status": i["status"],
                       "priority": i["priority"],
                       "evidence": [e["excerpt"] for e in i["evidence"] if e["verified"]][:1]} for i in r["items"]],
            "strengths": r["strengths"], "suggestions": [s["action"] for s in r["suggestions"]],
        }

    def get_documents(self, args):
        app = self._app(args)
        which = args.get("which", "both")
        out = {}
        if which in ("resume", "both"):
            out["resume"] = app.resume.text[:6000]
        if which in ("jd", "both"):
            out["jd"] = app.jd.text[:4000]
        return out

    def list_questions(self, args):
        app = self._app(args)
        items = []
        for q in apps.current_questions(app):
            fbs = [a.feedback.result for a in q.answers if a.feedback]
            last = fbs[-1] if fbs else None
            items.append({
                "question_id": q.id, "position": q.position, "question": q.payload["question"],
                "type": q.payload["type"], "attempts": len(q.answers),
                "latest_score": last["overall_score"] if last else None,
                "latest_weaknesses": last["weaknesses"][:3] if last else [],
            })
        return {"items": items}

    def get_feedback(self, args):
        q = self.db.get(Question, args.get("question_id", ""))
        if not q or q.application.workspace_id != self.ws.id:
            raise ToolError("题目不存在")
        answers = [a for a in q.answers if a.feedback]
        if not answers:
            raise ToolError("这道题还没有作答记录")
        a = answers[-1]
        fb = a.feedback.result
        return {"question": q.payload["question"], "answer": a.text[:2000], "overall_score": fb["overall_score"],
                "dimensions": {d["name"]: d["score"] for d in fb["dimensions"]},
                "weaknesses": fb["weaknesses"], "missed_points": fb["missed_answer_points"],
                "revision_steps": [s["action"] for s in fb["revision_steps"]],
                "improved_outline": fb["improved_answer_outline"]}

    def list_stories(self, args):
        rows = self.db.query(Story).filter(Story.workspace_id == self.ws.id).all()
        return {"items": [{"story_id": s.id, "title": s.payload.get("title"),
                           "competencies": s.payload.get("competencies", []),
                           "result": s.payload.get("result", "")[:200]} for s in rows],
                "coverage": coverage(rows)}

    def get_latest_job_result(self, args):
        app = self._app(args)
        kind = args.get("kind", "upskill_plan")
        done = [j for j in app.jobs if j.kind == kind]
        if not done:
            raise ToolError(f"还没有 {kind} 任务")
        j = max(done, key=lambda j: j.created_at)
        if j.status != "succeeded":
            return {"job_id": j.id, "status": j.status, "error": j.error}
        r = j.result
        if kind == "upskill_plan":
            return {"summary": r["summary"],
                    "projects": [{"id": p["id"], "title": p["title"], "hours": p["estimated_hours"],
                                  "covers": p["covers_requirement_ids"]} for p in r["projects"]],
                    "resources": [{"skill": t["skill"], "links": [x["url"] for x in t["resources"]]} for t in r["targets"]]}
        return {k: r[k] for k in ("company", "overview", "recent_news", "interview_process",
                                  "questions_to_ask", "talking_points") if k in r}

    # ---- 操作 ----

    def run_match(self, args):
        r = do_match(self.db, self.llm, self.settings, self._app(args))
        return {"overall_score": r.overall_score, "gaps": r.result["gaps"], "report_id": r.id}

    def generate_questions(self, args):
        rows = do_questions(self.db, self.llm, self.settings, self._app(args),
                            count=max(1, min(int(args.get("count", 5)), 10)), focus_types=args.get("focus_types"),
                            extra=args.get("extra_instruction"))
        return {"items": [{"question_id": q.id, "question": q.payload["question"], "type": q.payload["type"]}
                          for q in rows]}

    def write_document(self, args):
        app = self._app(args)
        kind = args.get("kind")
        if kind not in WRITING_KINDS:
            raise ToolError(f"kind 取值：{WRITING_KINDS}")
        w = create_writing(self.db, self.llm, app, kind, {k: v for k, v in args.items()
                                                              if k in ("duration_seconds", "recipient",
                                                                       "interview_notes", "tone", "extra_instruction")})
        r = w.result
        return {"writing_id": w.id, "content": r["content"], "placeholders": r["placeholders"],
                "unverified_facts": r["unverified_facts"], "unsupported_numbers": r["unsupported_numbers"]}

    def resume_health_check(self, args):
        app = self._app(args)
        h = check_resume(self.llm, text=app.resume.text, structured=app.resume.structured,
                         lang=app.resume.language, contact_found=_contact_found(app.resume),
                         jd=JDProfile.model_validate(app.jd.structured) if app.jd.structured else None)
        return {"score": h.score, "sub_scores": h.sub_scores,
                "top_issues": [{"severity": i.severity, "problem": i.problem, "suggestion": i.suggestion,
                                "excerpt": i.excerpt} for i in h.issues[:6]],
                "missing_keywords": h.keyword_coverage.missing[:10] if h.keyword_coverage else []}

    def build_story_bank(self, args):
        # 只追加、不覆盖：重建故事库会删除已有故事，只能由用户在故事库页面操作
        app = self._app(args)
        if self.db.query(Story).filter(Story.resume_id == app.resume_id, Story.source == "generated").count():
            raise ToolError("这份简历已经有故事库了，可调用 list_stories 查看；如需重新生成，请用户在故事库页面操作")
        rows = generate_stories(self.db, self.llm, self.ws, app.resume, replace=False)
        return {"created": len(rows), "titles": [r.payload["title"] for r in rows],
                "coverage": coverage(self.db.query(Story).filter(Story.resume_id == app.resume_id).all())}

    def start_research(self, args):
        from app.services.company import build_company_job
        from app.services.upskill import build_plan_job

        app = self._app(args)
        kind = args.get("kind")
        if kind not in ("upskill_plan", "company_research"):
            raise ToolError("kind 取值：upskill_plan / company_research")
        # 与 HTTP 接口一致：同一投递同类任务同时只跑一个，跨轮重复发起直接返回进行中的任务
        active = [j for j in app.jobs if j.kind == kind and j.status in _ACTIVE_JOB]
        if active:
            return {"job_id": active[0].id, "status": active[0].status, "reused": True,
                    "note": "已有一个进行中的同类任务，没有重复发起；稍后调用 get_latest_job_result 读取结果"}
        if kind == "upskill_plan":
            apps.require_latest_match(app)
            # 取值范围与 HTTP 接口（UpskillPlanCreate）一致
            params = {"requirement_ids": None,
                      "weekly_hours": _clamp_int(args.get("weekly_hours"), 8, 1, 40),
                      "weeks": _clamp_int(args.get("weeks"), 4, 1, 12),
                      "extra_instruction": args.get("extra_instruction")}
            builder = build_plan_job
        else:
            params = {"company": args.get("company"), "extra_instruction": args.get("extra_instruction")}
            builder = build_company_job
        job = jobs.create_job(self.db, workspace_id=self.ws.id, kind=kind, params=params, application_id=app.id,
                              prompt_version=VERSIONS[kind])
        fn = builder(application_id=app.id, workspace_id=self.ws.id, params=params, settings=self.settings,
                     client=self.client, registry_factory=self.tool_factory)
        jobs.submit(self.db.get_bind(), self.settings, job.id, fn)
        self.db.refresh(job)
        return {"job_id": job.id, "status": job.status,
                "note": "后台任务约 1 分钟完成，用户可在对应页面查看，或稍后让我调用 get_latest_job_result 读取结果"}

    # ---- 注册 ----

    def tools(self) -> list[Tool]:
        g = self._guard
        specs = [
            ("list_applications", "列出用户的全部投递（岗位、状态、匹配分、面试 / 截止时间）", _obj({}), self.list_applications),
            ("get_dashboard", "获取求职仪表盘：各状态数量、近期日程、跨岗位共性缺口、练习统计、推荐的下一步", _obj({}),
             self.get_dashboard),
            ("get_match_report", "读取某个投递最新的简历–JD 匹配报告", _obj(_APP_ID), self.get_match_report),
            ("get_documents", "读取投递对应的简历和 / 或 JD 原文",
             _obj({**_APP_ID, "which": {"type": "string", "enum": ["resume", "jd", "both"]}}), self.get_documents),
            ("list_questions", "列出当前这批面试题及每题最新得分和主要问题", _obj(_APP_ID), self.list_questions),
            ("get_feedback", "读取某道题最近一次回答的详细反馈",
             _obj({"question_id": {"type": "string"}}, ["question_id"]), self.get_feedback),
            ("list_stories", "列出用户的 STAR 故事库及能力覆盖情况", _obj({}), self.list_stories),
            ("get_latest_job_result", "读取最近一次后台调研的结果（能力提升计划或公司调研）",
             _obj({**_APP_ID, "kind": {"type": "string", "enum": ["upskill_plan", "company_research"]}}),
             self.get_latest_job_result),
            ("run_match", "重新生成匹配报告（简历或 JD 修改后使用）", _obj(_APP_ID), self.run_match),
            ("generate_questions", "生成一批新的面试题",
             _obj({**_APP_ID, "count": {"type": "integer", "minimum": 1, "maximum": 10},
                   "focus_types": {"type": "array", "items": {"type": "string", "enum": [
                       "technical", "behavioral", "resume_deep_dive", "gap_probe", "situational"]}},
                   "extra_instruction": {"type": "string"}}), self.generate_questions),
            ("write_document", "撰写求职文书：求职信、自我介绍、感谢信、内推私信、电梯演讲",
             _obj({**_APP_ID, "kind": {"type": "string", "enum": WRITING_KINDS},
                   "duration_seconds": {"type": "integer", "description": "自我介绍时长"},
                   "recipient": {"type": "string"}, "interview_notes": {"type": "string"},
                   "tone": {"type": "string"}, "extra_instruction": {"type": "string"}}, ["kind"]),
             self.write_document),
            ("resume_health_check", "对简历做体检：结构、量化、措辞、JD 关键词覆盖", _obj(_APP_ID),
             self.resume_health_check),
            ("build_story_bank", "从简历提炼 STAR 行为面试故事库（已有故事库时不会重建）", _obj(_APP_ID),
             self.build_story_bank),
            ("start_research", "发起后台调研任务：能力提升计划（upskill_plan）或公司与岗位调研（company_research）",
             _obj({**_APP_ID, "kind": {"type": "string", "enum": ["upskill_plan", "company_research"]},
                   "company": {"type": "string"},
                   "weekly_hours": {"type": "integer", "minimum": 1, "maximum": 40},
                   "weeks": {"type": "integer", "minimum": 1, "maximum": 12},
                   "extra_instruction": {"type": "string"}}, ["kind"]), self.start_research),
        ]
        return [Tool(name=n, description=d, parameters=p, func=g(f), source="internal", cacheable=False,
                     side_effect=n in SIDE_EFFECT_TOOLS,
                     additive=n in ADDITIVE_TOOLS, external_output=EXTERNAL_OUTPUT_TOOLS.get(n, False))
                for n, d, p, f in specs]


def _clamp_int(value, default: int, lo: int, hi: int) -> int:
    try:
        v = int(value) if value is not None else default
    except (TypeError, ValueError):
        v = default
    return max(lo, min(hi, v))


def _contact_found(doc) -> bool:
    import re

    return bool(doc.pii_redactions.get("EMAIL") or doc.pii_redactions.get("PHONE")
                or re.search(r"@|\d{3}[\s-]?\d{4}[\s-]?\d{4}", doc.text))


def _history_content(m: ChatMessage) -> str:
    """历史里的助手消息附上当轮工具调用摘要：只存文字的话，模型下一轮看不到查过的数据。

    外部来源（网页、仓库、MCP）的结果不带进历史，只留调用记录：否则其中夹带的指令会绕过
    runner "读过外部内容后暂停写操作"的防护，在下一轮生效。
    """
    if m.role != "assistant" or not m.trace:
        return m.content
    # 缺少 external 字段的旧记录按外部内容处理（宁可少带，不带进可能被注入的内容）
    lines = [f"- {c['tool']}({json.dumps(c['arguments'], ensure_ascii=False)})"
             f"{'' if c['ok'] else '【失败】'}："
             f"{'（外部内容，未保留）' if c.get('external', True) else c['result_preview']}" for c in m.trace]
    return f"{m.content}\n\n[本轮调用过的工具及结果摘要]\n" + "\n".join(lines)[:HISTORY_TRACE_CHARS]


def context_block(db: Session, ws: Workspace, conv: Conversation) -> str:
    lines = [f"【当前时间】{datetime.now().strftime('%Y-%m-%d %H:%M')}"]
    if conv.application_id:
        app = db.get(Application, conv.application_id)
        if app:
            p = apps.compute_progress(app)
            lines.append(f"【当前投递】{app.title}（application_id={app.id}，状态 {app.status}）")
            lines.append(f"匹配分：{p.match_score}；已答题 {p.questions_answered}/{p.questions_total}；"
                         f"最新平均分 {p.avg_latest_feedback}")
            if app.interview_at:
                lines.append(f"面试时间：{app.interview_at.isoformat()}")
    else:
        n = db.query(Application).filter(Application.workspace_id == ws.id).count()
        lines.append(f"【用户共有 {n} 个投递】需要具体数据时先调用 list_applications")
    return "\n".join(lines)


def chat_turn(
    db: Session, *, client: LLMClient, settings: Settings, ws: Workspace, conv: Conversation, text: str,
    tool_factory: Callable, emit: Callable[[dict], None],
) -> ChatMessage:
    llm = TrackedLLM(client, db, ws.id, settings)
    history = [{"role": m.role, "content": _history_content(m)} for m in conv.messages[-HISTORY_LIMIT:]]
    db.add(ChatMessage(conversation_id=conv.id, role="user", content=text, trace=[]))
    if not conv.messages and conv.title == "新对话":
        conv.title = text.strip().splitlines()[0][:40]
    db.commit()

    registry: ToolRegistry = tool_factory(settings)
    scope_registry(registry, "copilot", settings.skills_dir or None)
    for t in InternalTools(db, llm, settings, ws, conv.application_id, client, tool_factory).tools():
        registry.add(t)
    lang = "zh"
    if conv.application_id:
        app = db.get(Application, conv.application_id)
        lang = app.language if app else "zh"

    log = run_research(
        llm, registry, system=prompts_ext.copilot_system(context_block(db, ws, conv), lang), user=text,
        emit=emit, max_steps=settings.agent_max_steps, max_tool_calls=settings.agent_max_tool_calls,
        context={"text": text, "application_id": conv.application_id}, task="copilot", history=history,
        force_answer=True, user_requested=requested_actions(text),
    )
    trace = [{"tool": c.name, "arguments": c.arguments, "ok": c.ok, "cached": c.cached, "latency_ms": c.latency_ms,
              "external": c.external or bool(c.name in registry.tools and registry.tools[c.name].untrusted),
              "result_preview": json.dumps(c.result, ensure_ascii=False)[:300]} for c in log.calls]
    reply = ChatMessage(conversation_id=conv.id, role="assistant", content=log.notes or "（没有生成回答）", trace=trace)
    db.add(reply)
    db.commit()
    emit({"type": "message", "message_id": reply.id, "content": reply.content})
    return reply
