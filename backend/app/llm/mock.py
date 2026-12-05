"""离线 Mock 模型：用规则模拟各任务的输出，结构与真实模型完全一致。

用途：单元测试、前端联调、无 API Key 时的演示兜底。结果是确定性的，证据片段直接取自原文，
因此也能完整走通证据校验流程。
"""

import json
import re

from app.llm.client import LLMClient, LLMUsage
from app.services.textutil import keywords, normalize_for_match, split_lines

_NICE = re.compile(r"优先|加分|preferred|plus|bonus|nice to have", re.I)
_CATEGORY_RULES = [
    ("education", r"本科|硕士|博士|学历|学位|bachelor|master|phd|degree"),
    ("language", r"英语|日语|雅思|托福|六级|english|ielts|toefl|cet"),
    ("certification", r"证书|cpa|cfa|frm|pmp|certif"),
    ("experience", r"经验|实习|年以上|经历|experience|internship|years"),
    ("soft_skill", r"沟通|协作|团队|责任|学习能力|抗压|communication|teamwork|leadership|collaborat"),
]


def _category(text: str) -> str:
    for cat, pat in _CATEGORY_RULES:
        if re.search(pat, text, re.I):
            return cat
    return "hard_skill"


def _zh(ctx: dict) -> bool:
    return ctx.get("lang", "zh") == "zh"


class MockLLMClient(LLMClient):
    model = "mock-llm"

    def chat_json(self, *, task, system, user, schema, context=None, temperature=None):
        ctx = context or {}
        handler = getattr(self, f"_{task}", None)
        if handler is None:
            raise ValueError(f"mock 不支持任务 {task}")
        data = handler(ctx)
        usage = LLMUsage(model=self.model, prompt_tokens=len(system + user) // 2, completion_tokens=len(str(data)) // 2)
        return schema.model_validate(data), usage

    def chat_text(self, *, task, system, user, context=None):
        text = "【Mock 基线输出】\n" + user[:300]
        return text, LLMUsage(model=self.model, prompt_tokens=len(user) // 2, completion_tokens=len(text) // 2)

    def transcribe_image(self, *, image, mime, prompt):
        return "", LLMUsage(model=self.model)

    def chat_tools(self, *, task, messages, tools, context=None):
        """脚本化的工具调用。能力提升调研：读技能指南并按目标搜 GitHub；公司调研：网页搜索；
        求职助手：按用户消息中的关键词调用对应的内部工具。"""
        ctx = context or {}
        if task == "company_research":
            return self._tools_company(messages, tools, ctx)
        if task == "copilot":
            return self._tools_copilot(messages, tools, ctx)
        names = {t["function"]["name"]: t["function"] for t in tools}
        usage = LLMUsage(model=self.model, prompt_tokens=200, completion_tokens=50)
        if any(m.get("role") == "tool" for m in messages):
            return {"content": "（Mock）调研完成，已找到参考仓库。", "tool_calls": []}, usage
        calls = []
        if "read_skill" in names:
            first = names["read_skill"]["parameters"]["properties"]["name"]["enum"][0]
            calls.append({"id": "c0", "name": "read_skill", "arguments": json.dumps({"name": first})})
        if "github_search_repositories" in names:
            for i, t in enumerate(ctx.get("targets", [])[:3], 1):
                q = " ".join(keywords(t["requirement"], limit=2)) or t["requirement"]
                calls.append({"id": f"c{i}", "name": "github_search_repositories",
                              "arguments": json.dumps({"query": q}, ensure_ascii=False)})
        return {"content": "", "tool_calls": calls}, usage

    # ---------------- 各任务 ----------------

    def _parse_resume(self, ctx: dict) -> dict:
        text = ctx["text"]
        lines = split_lines(text)
        bullets = [ln for ln in lines if len(ln) >= 12][:12]
        return {
            "summary": lines[0][:60] if lines else "",
            "education": [],
            "experiences": [{"title": "", "organization": "", "period": "", "bullets": bullets}],
            "projects": [],
            "skills": keywords(text, limit=15),
            "certifications": [],
            "languages": [],
        }

    def _parse_jd(self, ctx: dict) -> dict:
        lines = split_lines(ctx["text"])
        title = lines[0][:40] if lines else ""
        reqs = []
        for ln in lines[1:]:
            if len(reqs) >= 12:
                break
            kws = keywords(ln, limit=5)
            if not kws:
                continue
            reqs.append(
                {
                    "id": f"R{len(reqs) + 1}",
                    "text": ln,
                    "category": _category(ln),
                    "priority": "nice" if _NICE.search(ln) else "must",
                    "keywords": kws,
                }
            )
        return {"job_title": title, "company": "", "responsibilities": [], "requirements": reqs}

    def _match(self, ctx: dict) -> dict:
        resume_lines = split_lines(ctx["resume_text"])
        norm_lines = [normalize_for_match(ln) for ln in resume_lines]
        items, gaps = [], []
        for r in ctx["jd"]["requirements"]:
            kws = [normalize_for_match(k) for k in (r.get("keywords") or keywords(r["text"]))]
            kws = [k for k in kws if k]
            best_idx, best_hits = -1, 0
            for i, ln in enumerate(norm_lines):
                hits = sum(1 for k in kws if k in ln)
                if hits > best_hits:
                    best_idx, best_hits = i, hits
            ratio = best_hits / len(kws) if kws else 0
            if best_hits and ratio >= 0.5:
                status = "matched"
            elif best_hits:
                status = "partial"
            else:
                status = "not_evidenced"
                gaps.append(r["id"])
            evidence = []
            if status != "not_evidenced":
                evidence = [{"excerpt": resume_lines[best_idx][:80], "note": "关键词命中" if _zh(ctx) else "keyword hit"}]
            items.append(
                {
                    "requirement_id": r["id"],
                    "status": status,
                    "evidence": evidence,
                    "reasoning": f"命中 {best_hits}/{len(kws)} 个关键词" if _zh(ctx) else f"{best_hits}/{len(kws)} keywords",
                }
            )
        suggestions = [
            {
                "priority": "high",
                "requirement_ids": [g],
                "action": "如有相关经历请补充到简历中，否则提前准备该要求的学习计划与案例"
                if _zh(ctx)
                else "Add relevant experience if you have it; otherwise prepare a learning plan and an example.",
            }
            for g in gaps[:4]
        ]
        return {
            "items": items,
            "strengths": [i["evidence"][0]["excerpt"] for i in items if i["status"] == "matched"][:3],
            "suggestions": suggestions,
            "summary": "（Mock）基于关键词的匹配结果。" if _zh(ctx) else "(Mock) keyword-based match.",
        }

    def _questions(self, ctx: dict) -> dict:
        jd = ctx["jd"]
        reqs = jd["requirements"] or [{"id": "R1", "text": jd.get("job_title", "该岗位"), "keywords": []}]
        match = ctx.get("match") or {}
        gap_ids = [i["requirement_id"] for i in match.get("items", []) if i["status"] != "matched"]
        resume_lines = [ln for ln in split_lines(ctx["resume_text"]) if len(ln) >= 12]
        types = ctx.get("focus_types") or ["gap_probe", "resume_deep_dive", "technical", "behavioral", "situational"]
        avoid = set(ctx.get("avoid") or [])
        zh = _zh(ctx)
        out = []
        i = 0
        while len(out) < ctx.get("count", 5) and i < 50:
            qtype = types[i % len(types)]
            if qtype == "gap_probe" and gap_ids:
                rid = gap_ids[i % len(gap_ids)]
            else:
                rid = reqs[i % len(reqs)]["id"]
            req = next((r for r in reqs if r["id"] == rid), reqs[0])
            excerpt = resume_lines[i % len(resume_lines)] if (qtype == "resume_deep_dive" and resume_lines) else ""
            if zh:
                q = {
                    "gap_probe": f"简历中没有明显体现「{req['text']}」，请谈谈你在这方面的了解或相关经历。",
                    "resume_deep_dive": f"你在简历中写到「{excerpt[:40]}」，请具体讲讲你承担的部分和结果。",
                    "technical": f"结合实际例子，说明你如何运用「{req['text']}」解决问题。",
                    "behavioral": "讲一次你在团队中推动一件困难的事情并取得结果的经历。",
                    "situational": f"如果入职第一周就要交付与「{req['text']}」相关的任务，你会怎么安排？",
                }[qtype]
            else:
                q = {
                    "gap_probe": f"Your resume does not clearly show '{req['text']}'. What is your experience with it?",
                    "resume_deep_dive": f"You wrote '{excerpt[:40]}'. What exactly was your part and the result?",
                    "technical": f"Give a concrete example of applying '{req['text']}'.",
                    "behavioral": "Tell me about a time you drove a difficult task to completion in a team.",
                    "situational": f"In your first week you must deliver something involving '{req['text']}'. How would you plan it?",
                }[qtype]
            i += 1
            if q in avoid or any(q == o["question"] for o in out):
                continue
            out.append(
                {
                    "question": q,
                    "type": qtype,
                    "why_asked": (f"考察 JD 要求 {rid}" if zh else f"Probes requirement {rid}"),
                    "answer_points": (
                        ["说明具体场景", "讲清个人行动", "给出可量化的结果", "总结收获"]
                        if zh
                        else ["Context", "Your actions", "Measurable result", "Lesson learned"]
                    ),
                    "linked_requirement_ids": [rid],
                    "linked_resume_excerpt": excerpt,
                    "difficulty": "medium",
                }
            )
        return {"questions": out}

    def _regenerate_question(self, ctx: dict) -> dict:
        return self._questions({**ctx, "count": 1})

    def _feedback(self, ctx: dict) -> dict:
        ans = ctx["answer"]
        zh = _zh(ctx)
        sentences = [s for s in re.split(r"[。！？.!?\n]", ans) if len(s.strip()) >= 6]
        has_num = bool(re.search(r"\d", ans))
        star = sum(bool(re.search(p, ans, re.I)) for p in [r"当时|背景|situation", r"任务|目标|task", r"我(负责|做|通过)|action", r"结果|最终|提升|result"])
        length_score = 1 + min(4, len(ans) // 80)
        q_kws = keywords(ctx["question"]["question"])
        rel_hits = sum(1 for k in q_kws if k in ans.lower())
        dims = {
            "relevance": min(5, 2 + rel_hits),
            "specificity": min(5, length_score + (1 if has_num else 0)),
            "structure": min(5, 1 + star),
            "evidence": min(5, 2 + (1 if has_num else 0) + (1 if len(sentences) >= 3 else 0)),
        }
        first = sentences[0].strip() if sentences else ""
        points = ctx["question"].get("answer_points", [])
        return {
            "dimensions": [
                {"name": k, "score": max(1, v), "comment": f"（Mock）{k} 得分 {v}", "answer_excerpt": first[:60]}
                for k, v in dims.items()
            ],
            "strengths": [("回答切题" if zh else "On topic")] if rel_hits else [],
            "weaknesses": [] if has_num else [("缺少量化结果" if zh else "No measurable result")],
            "covered_answer_points": points[: len(sentences) // 2],
            "missed_answer_points": points[len(sentences) // 2 :],
            "revision_steps": [
                {"priority": "high", "requirement_ids": [], "action": "按 STAR 结构重组回答" if zh else "Restructure with STAR"},
                {"priority": "medium", "requirement_ids": [], "action": "补充具体数据" if zh else "Add concrete numbers"},
            ],
            "improved_answer_outline": ("1. 情境：[请补充：项目背景]\n2. 行动：" + first[:40] + "\n3. 结果：[请补充：量化结果]")
            if zh
            else ("1. Situation: [please add]\n2. Action: " + first[:40] + "\n3. Result: [please add]"),
            "follow_up_question": "这个结果是怎么衡量的？" if zh else "How did you measure that result?",
        }

    def _polish(self, ctx: dict) -> dict:
        zh = _zh(ctx)
        items = []
        for b in ctx["bullets"]:
            rewritten = (("主导" if zh else "Led ") + b.lstrip("负责参与 ")) + ("，[请补充：量化成果]" if zh else ", [please add: measurable result]")
            items.append(
                {
                    "original": b,
                    "rewritten": rewritten,
                    "rationale": "动词开头并补充结果占位" if zh else "Action verb + result placeholder",
                    "target_requirement_ids": [],
                    "needs_user_input": ["量化成果" if zh else "measurable result"],
                }
            )
        return {"items": items}


    def _upskill_plan(self, ctx: dict) -> dict:
        zh = _zh(ctx)
        repos = ctx.get("repos", [])
        targets = ctx["targets"]
        return {
            "summary": "（Mock）围绕缺口安排一个综合练手项目。" if zh else "(Mock) one project covering the gaps.",
            "targets": [
                {
                    "requirement_id": t["requirement_id"],
                    "skill": t["requirement"],
                    "why_it_matters": "岗位要求" if zh else "Required by the role",
                    "resources": [
                        {"title": r["full_name"], "url": r["url"], "type": "repo", "why": "高星参考实现"}
                        for r in repos[:2]
                    ] + [{"title": "编造的链接", "url": "https://example.com/fabricated", "type": "article", "why": ""}],
                }
                for t in targets
            ],
            "projects": [
                {
                    "title": "综合练手项目" if zh else "Portfolio project",
                    "summary": "覆盖全部目标能力" if zh else "Covers all targets",
                    "covers_requirement_ids": [t["requirement_id"] for t in targets],
                    "tech_stack": ["Python"],
                    "difficulty": "medium",
                    "estimated_hours": 20,
                    "deliverables": ["README 说明项目目标", "包含数据分析代码"],
                    "milestones": [{"week": w, "goal": f"第 {w} 周目标", "tasks": []} for w in range(1, ctx.get("weeks", 4) + 1)],
                    "reference_repos": [r["full_name"] for r in repos[:2]] + ["fake/not-searched"],
                    "resume_bullet_template": "使用 Python 完成 [完成后填写：项目内容]，提升 30% [完成后填写：指标]",
                    "interview_talking_points": ["为什么选这个题目"],
                }
            ],
            "schedule": [{"week": 1, "goal": "打基础", "tasks": []}],
        }

    def _project_verify(self, ctx: dict) -> dict:
        readme = ctx["repo"].get("readme", "")
        lines = [ln.strip("# ").strip() for ln in readme.splitlines() if len(ln.strip()) >= 8]
        checks = []
        for d in ctx["proposal"].get("deliverables", []):
            kws = [k for k in keywords(d) if k in readme.lower()]
            hit = next((ln for ln in lines if any(k in ln.lower() for k in kws)), "")
            checks.append({"deliverable": d, "status": "evidenced" if hit else "not_found",
                           "evidence_excerpt": hit[:100], "comment": ""})
        return {
            "deliverables": checks,
            "resume_bullets": [{"text": ln, "source_excerpt": ln} for ln in lines[:2]],
            "summary": "（Mock）核验完成",
            "next_steps": ["补充结果截图"],
        }

    # ---------------- 工具调用：公司调研 / 求职助手 ----------------

    def _tools_company(self, messages, tools, ctx):
        usage = LLMUsage(model=self.model, prompt_tokens=150, completion_tokens=40)
        if any(m.get("role") == "tool" for m in messages):
            return {"content": "（Mock）公司调研完成。", "tool_calls": []}, usage
        company, job = ctx.get("company", ""), ctx.get("job", "")
        queries = [f"{company} 公司介绍", f"{company} {job} 面经"]
        skill = [{"id": "s0", "name": "read_skill", "arguments": json.dumps({"name": "company-research"})}] \
            if any(t["function"]["name"] == "read_skill" for t in tools) else []
        return {"content": "", "tool_calls": skill + [
            {"id": f"w{i}", "name": "web_search", "arguments": json.dumps({"query": q}, ensure_ascii=False)}
            for i, q in enumerate(queries)
        ]}, usage

    _COPILOT_ROUTES = [
        (r"秋招|春招|校招|笔试|群面|时间线", "read_skill", {"name": "campus-recruiting-cn"}),
        (r"怎么面|考什么|面试重点", "read_skill", {"name": "interview-playbooks"}),
        (r"仪表盘|进度|下一步|dashboard", "get_dashboard", {}),
        (r"体检|简历.*问题|health", "resume_health_check", {}),
        (r"求职信|cover letter", "write_document", {"kind": "cover_letter"}),
        (r"自我介绍|self.?intro", "write_document", {"kind": "self_intro", "duration_seconds": 60}),
        (r"故事|story", "build_story_bank", {}),
        (r"出题|面试题|questions", "generate_questions", {"count": 3}),
        (r"匹配|差距|缺口|gap|match", "get_match_report", {}),
        (r"投递|岗位列表|applications", "list_applications", {}),
        (r"github|仓库|开源", "github_search_repositories", {"query": "data analysis"}),
    ]

    def _tools_copilot(self, messages, tools, ctx):
        usage = LLMUsage(model=self.model, prompt_tokens=300, completion_tokens=60)
        tool_msgs = [m for m in messages if m.get("role") == "tool"]
        if ctx.get("final") or tool_msgs:
            last = tool_msgs[-1]["content"][:200] if tool_msgs else ""
            return {"content": f"（Mock 助手）已完成查询。结果摘要：{last}", "tool_calls": []}, usage
        names = {t["function"]["name"] for t in tools}
        text = ctx.get("text", "")
        for pat, name, args in self._COPILOT_ROUTES:
            if re.search(pat, text, re.I) and name in names:
                return {"content": "", "tool_calls": [
                    {"id": "t1", "name": name, "arguments": json.dumps(args, ensure_ascii=False)}]}, usage
        return {"content": "（Mock 助手）你好，我可以帮你分析匹配、出题、写求职信、做简历体检和公司调研。",
                "tool_calls": []}, usage

    # ---------------- 扩展功能 ----------------

    def _resume_health(self, ctx: dict) -> dict:
        lines = [ln for ln in split_lines(ctx["text"]) if len(ln) >= 12]
        issues = []
        if lines:
            issues.append({"severity": "medium", "category": "content", "excerpt": lines[0][:40],
                           "problem": "（Mock）描述偏空泛" if _zh(ctx) else "(Mock) vague",
                           "suggestion": "写清个人贡献与结果" if _zh(ctx) else "State your contribution"})
        return {"issues": issues, "summary": "（Mock）整体结构完整。" if _zh(ctx) else "(Mock) OK"}

    def _stories(self, ctx: dict) -> dict:
        from app.services.stories import competencies_of

        lines = [ln for ln in split_lines(ctx["resume_text"]) if len(ln) >= 15][:4]
        return {"stories": [
            {"title": ln[:20], "source_excerpt": ln, "situation": "[请补充：项目背景]", "task": ln,
             "action": ln, "result": "[请补充：量化结果]",
             "competencies": (competencies_of(ln) or ["problem_solving"])[:3],
             "missing_details": ["遇到的困难", "量化结果"], "suitable_questions": ["讲一个你解决难题的例子"]}
            for ln in lines
        ]}

    def _writing(self, ctx: dict) -> dict:
        lines = [ln for ln in split_lines(ctx["resume_text"]) if len(ln) >= 12][:2]
        zh = _zh(ctx)
        body = ("您好，我希望申请贵司岗位。" if zh else "Dear team, I am applying. ") + "".join(lines) + \
            ("[请补充：为什么选择贵公司]" if zh else "[please add: why this company]")
        return {"title": ctx["kind"], "content": body,
                "facts_used": [{"claim": ln[:20], "resume_excerpt": ln} for ln in lines]
                + [{"claim": "曾获国家奖学金", "resume_excerpt": "国家奖学金"}],
                "placeholders": [], "tips": ["投递前通读一遍"]}

    def _interviewer_turn(self, ctx: dict) -> dict:
        ans = ctx["answer"]
        zh = _zh(ctx)
        score = 2 if len(ans) < 40 else 4
        follow = ctx["can_follow_up"] and len(ans) < 60
        nxt = ctx.get("next_question")
        if follow:
            msg = "能具体说说你本人做了什么、结果如何吗？" if zh else "What exactly did you do, and what was the result?"
        elif nxt:
            msg = ("好的，我们看下一个问题。" if zh else "OK, next question. ") + nxt
        else:
            msg = "今天的面试就到这里，谢谢！" if zh else "That's all for today, thank you!"
        first = re.split(r"[。！？.!?\n]", ans)[0]
        return {"evaluation": {"score": score, "notes": "（Mock）评估", "answer_excerpt": first[:40]},
                "decision": "follow_up" if follow else "next", "message": msg}

    def _interview_report(self, ctx: dict) -> dict:
        recs = ctx["records"]
        return {"overall_comment": "（Mock）整体表现尚可。", "strengths": ["回答切题"], "weaknesses": ["缺少量化"],
                "per_question": [{"index": r["index"], "comment": "（Mock）", "better_answer_hint": "补充数据"}
                                 for r in recs],
                "top_improvements": ["使用 STAR 结构", "补充数据", "控制时长"], "readiness": "almost_ready"}

    def _company_brief(self, ctx: dict) -> dict:
        src = ctx.get("sources", [])
        pts = [{"point": s["title"], "url": s["url"]} for s in src[:2]]
        return {
            "company": ctx.get("company", ""), "overview": "（Mock）公司概况", "business": ["主营业务 A"],
            "recent_news": [{"title": s["title"], "url": s["url"], "date": "", "summary": ""} for s in src[:1]]
            + [{"title": "编造新闻", "url": "https://fake.example.com/news", "date": "", "summary": ""}],
            "culture": pts, "interview_process": pts[:1], "interview_experiences": pts,
            "market_skills": [{"skill": k, "evidence": "多家招聘信息"} for k in ["SQL", "Python", "Spark", "Tableau"]],
            "questions_to_ask": ["团队目前最大的挑战是什么？"], "talking_points": ["与业务方向契合"],
        }
