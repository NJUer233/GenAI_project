"""公司与岗位调研（后台 Agent 任务）：公司概况、近期新闻、文化、面试流程与面经、同类岗位技能需求。

与能力提升计划相同的可信性约束：所有链接必须来自调研中工具真实返回的结果。
"""

from collections import Counter
import re

from sqlalchemy.orm import Session

from app.agent.runner import ResearchLog, run_research
from app.agent.tools.base import normalize_url
from app.agent.tools.skills import scope_registry
from app.core.config import Settings
from app.core.errors import UnsupportedInput
from app.db.models import Application
from app.llm import prompts_ext
from app.llm.client import LLMClient
from app.schemas.domain import JDProfile
from app.schemas.features import CompanyBrief, CompanyBriefLLM, MarketSkill, SourcedPoint
from app.services.actions import log_event
from app.services.textutil import SKILL_VOCAB, nfkc, normalize_for_match
from app.services.usage import TrackedLLM

RESEARCH_TOOLS = {"web_search", "fetch_url", "read_skill"}
DISCLAIMER = "以上信息来自公开网络，面经为个人分享，可能过时或不准确，请以公司官方信息为准。"

# ---- 市场技能与简历比对 ----
# 模型给出的往往是短语（"SQL 数据处理（有 Spark 经验优先）""沟通与团队协作能力"），整条做子串匹配
# 必然查不到，会把简历里明明有的技能报成缺口。这里拆成关键词逐个查，命中任意一个即视为简历已体现。
_SPLIT = re.compile(r"[、，,；;/／|与和及或&＋+]|以及|或者|等")
_PAREN = re.compile(r"[（(][^）)]*[）)]")
_LEAD = re.compile(r"^(熟练掌握|熟练使用|熟练|熟悉|掌握|精通|了解|使用|运用|具备|具有|拥有|良好的|良好|较强的|较强|有)+")
_TAIL = re.compile(r"(相关)?(能力|经验|工具|技能|知识|基础|者|优先)+$")
# 拆出来单独出现时没有区分度的词：命中它们不能说明简历具备这项技能
_GENERIC = {"数据", "处理", "数据处理", "分析", "设计", "评估", "建设", "流程", "体系", "业务", "开发",
            "实验", "工作", "项目", "相关", "沟通能力", "可视化工具"}


def _skill_terms(skill: str) -> list[str]:
    text = nfkc(skill).lower()
    main = _PAREN.sub(" ", text).strip() or text  # 括号里多是"优先""加分"之类的补充说明
    terms = [v for v in SKILL_VOCAB if len(v) > 1 and v in main]  # 已知技能词（含 "power bi"、"a/b"）
    for part in _SPLIT.split(main):
        for word in re.findall(r"[a-z][a-z0-9+#.\-]*[a-z0-9+#]", part):  # 词表外的英文工具名
            terms.append(word)
        zh = re.sub(r"[a-z0-9+#.\-\s]+", "", part)
        zh = _TAIL.sub("", _LEAD.sub("", zh))
        if len(zh) >= 2 and zh not in _GENERIC:
            terms.append(zh)
    return list(dict.fromkeys(terms))


def _term_in(term: str, text_lower: str, text_norm: str) -> bool:
    if term.isascii():
        # 英文按词边界匹配，避免 "ab" 命中 "tableau"；空格 / 斜杠可有可无（Power BI = PowerBI，A/B = AB）
        pat = r"[\s/]*".join(re.escape(ch) for ch in term.replace(" ", "").replace("/", ""))
        return re.search(rf"(?<![a-z0-9]){pat}(?![a-z0-9])", text_lower) is not None
    return normalize_for_match(term) in text_norm


def skill_mentioned(skill: str, text: str) -> bool:
    terms = _skill_terms(skill)
    if not terms:
        return False
    lower, norm = nfkc(text).lower(), normalize_for_match(text)
    return any(_term_in(t, lower, norm) for t in terms)


def _sources(research: ResearchLog) -> list[dict]:
    seen, out = set(), []
    for c in research.calls:
        if not c.ok or not isinstance(c.result, dict):
            continue
        items = c.result.get("items") or ([c.result] if c.result.get("url") else [])
        for it in items:
            url = it.get("url")
            if url and normalize_url(url) not in seen:
                seen.add(normalize_url(url))
                out.append({"title": it.get("title") or url, "url": url})
    return out


def assemble_brief(raw: CompanyBriefLLM, research: ResearchLog, resume_text: str, jd_text: str) -> CompanyBrief:
    dropped = 0

    def keep(url: str) -> bool:
        nonlocal dropped
        if not url:
            return False
        if normalize_url(url) in research.urls:
            return True
        dropped += 1
        return False

    def points(items) -> list[SourcedPoint]:
        out = []
        for p in items:
            ok = keep(p.url)
            out.append(SourcedPoint(point=p.point, url=p.url if ok else "", url_verified=ok))
        return out

    news = [n for n in raw.recent_news if keep(n.url)][:5]
    skills = []
    for m in raw.market_skills[:12]:
        skills.append(MarketSkill(skill=m.skill, evidence=m.evidence,
                                  in_resume=skill_mentioned(m.skill, resume_text),
                                  in_jd=skill_mentioned(m.skill, jd_text)))
    return CompanyBrief(
        company=raw.company, overview=raw.overview, business=raw.business, recent_news=news,
        culture=points(raw.culture), interview_process=points(raw.interview_process),
        interview_experiences=points(raw.interview_experiences), market_skills=skills,
        resume_gaps_from_market=[s.skill for s in skills if not s.in_resume],
        questions_to_ask=raw.questions_to_ask, talking_points=raw.talking_points,
        sources=_sources(research), dropped_links=dropped, disclaimer=DISCLAIMER,
    )


def build_company_job(*, application_id: str, workspace_id: str, params: dict, settings: Settings,
                      client: LLMClient, registry_factory):
    def run(db: Session, emit) -> dict:
        app = db.get(Application, application_id)
        if app is None:
            raise UnsupportedInput("投递记录已被删除")
        jd = JDProfile.model_validate(app.jd.structured or {})
        company = params.get("company") or jd.company
        if not company:
            raise UnsupportedInput("JD 中没有识别到公司名称，请在请求中填写 company")
        full = registry_factory(settings)
        registry = type(full)(cache_ttl_s=full.cache_ttl_s)
        for name, tool in full.tools.items():
            if name in RESEARCH_TOOLS or tool.source.startswith("mcp:"):
                registry.add(tool)
        scope_registry(registry, "company_research", settings.skills_dir or None)
        if "web_search" not in registry.tools:
            raise UnsupportedInput("公司调研需要网页搜索工具，请配置 CP_TAVILY_API_KEY 或接入搜索类 MCP 服务")
        emit({"type": "status", "message": f"开始调研：{company} / {jd.job_title}"})

        llm = TrackedLLM(client, db, workspace_id, settings)
        brief = prompts_ext.company_research_user(company, jd.job_title, [r.text for r in jd.requirements],
                                                  params.get("extra_instruction"))
        research = run_research(
            llm, registry, system=prompts_ext.company_research_system(settings.agent_max_tool_calls, "read_skill" in registry.tools),
            user=brief, emit=emit, max_steps=settings.agent_max_steps, max_tool_calls=settings.agent_max_tool_calls,
            context={"company": company, "job": jd.job_title}, task="company_research",
        )
        if not research.urls:
            raise UnsupportedInput("没有检索到任何资料，请稍后重试")
        emit({"type": "status", "message": "正在整理公司简报"})
        resume_summary = (app.resume.structured or {}).get("summary") or app.resume.text[:300]
        raw = llm.chat_json(
            task="company_brief", system=prompts_ext.COMPANY_BRIEF_SYSTEM,
            user=prompts_ext.company_brief_user(brief, resume_summary, research.digest(), app.language),
            schema=CompanyBriefLLM,
            context={"company": company, "sources": _sources(research), "requirements": [r.text for r in jd.requirements],
                     "lang": app.language},
            temperature=0.2,
        )
        result = assemble_brief(raw, research, app.resume.text, app.jd.text)
        payload = result.model_dump()
        payload["provenance"] = {
            "tool_calls": len(research.calls), "tools_used": dict(Counter(c.name for c in research.calls)),
            "failed_tool_calls": sum(1 for c in research.calls if not c.ok), "urls_seen": len(research.urls),
        }
        log_event(db, app, "system", f"完成公司调研：{company}", sources=len(result.sources))
        db.commit()
        emit({"type": "status", "message": f"完成：引用 {len(result.sources)} 个来源"
              + (f"，丢弃 {result.dropped_links} 个无出处链接" if result.dropped_links else "")})
        return payload

    return run
