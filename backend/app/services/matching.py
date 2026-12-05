"""F1 简历–JD 匹配。

流程：模型逐条判定 → 证据逐条回查简历原文 → 查无出处的结论下调 → 代码按权重计算分数。
"""

from app.agent.tools.skills import guidance
from app.core.config import Settings
from app.core.errors import UnsupportedInput
from app.llm import prompts
from app.schemas.domain import Evidence, JDProfile, MatchItem, MatchItemLLM, MatchLLM, MatchResult
from app.services.grounding import verify_excerpt
from app.services.plugins import load_callable
from app.services.usage import TrackedLLM

PRIORITY_WEIGHT = {"must": 3.0, "nice": 1.0}
STATUS_CREDIT = {"matched": 1.0, "partial": 0.5, "not_evidenced": 0.0}


def _score(items: list[MatchItem]) -> float:
    total = sum(PRIORITY_WEIGHT[i.priority] for i in items)
    if not total:
        return 0.0
    got = sum(PRIORITY_WEIGHT[i.priority] * STATUS_CREDIT[i.status] for i in items)
    return round(100 * got / total, 1)


def assemble_match(raw: MatchLLM, jd: JDProfile, resume_text: str) -> MatchResult:
    by_id = {i.requirement_id: i for i in raw.items}
    items: list[MatchItem] = []
    n_evidence = n_verified = 0
    for req in jd.requirements:
        llm_item = by_id.get(req.id) or MatchItemLLM(
            requirement_id=req.id, status="not_evidenced", reasoning="模型未返回该要求的判定"
        )
        evidence = []
        for ev in llm_item.evidence:
            ok, sim = verify_excerpt(ev.excerpt, resume_text)
            n_evidence += 1
            n_verified += ok
            evidence.append(Evidence(excerpt=ev.excerpt, note=ev.note, verified=ok, similarity=sim))
        status = llm_item.status
        downgraded = False
        if status != "not_evidenced" and not any(e.verified for e in evidence):
            status, downgraded = "not_evidenced", True
        items.append(
            MatchItem(
                requirement_id=req.id, requirement=req.text, category=req.category, priority=req.priority,
                status=status, model_status=llm_item.status, downgraded=downgraded,
                evidence=evidence, reasoning=llm_item.reasoning,
            )
        )

    sub_scores = {}
    for cat in sorted({i.category for i in items}):
        sub_scores[cat] = _score([i for i in items if i.category == cat])
    counts = {s: sum(1 for i in items if i.status == s) for s in STATUS_CREDIT}
    counts["downgraded"] = sum(1 for i in items if i.downgraded)
    gaps = [i.requirement for i in sorted(items, key=lambda i: i.priority != "must") if i.status == "not_evidenced"]
    valid_ids = {r.id for r in jd.requirements}
    suggestions = []
    for s in raw.suggestions:
        s.requirement_ids = [r for r in s.requirement_ids if r in valid_ids]
        suggestions.append(s)
    order = {"high": 0, "medium": 1, "low": 2}
    suggestions.sort(key=lambda s: order[s.priority])

    return MatchResult(
        job_title=jd.job_title, company=jd.company, overall_score=_score(items), sub_scores=sub_scores,
        counts=counts, grounding_rate=round(n_verified / n_evidence, 3) if n_evidence else 1.0,
        items=items, strengths=raw.strengths, gaps=gaps, suggestions=suggestions, summary=raw.summary,
    )


def run_match(llm: TrackedLLM, settings: Settings, resume_text: str, jd_structured: dict, lang: str) -> MatchResult:
    jd = JDProfile.model_validate(jd_structured)
    if not jd.requirements:
        raise UnsupportedInput("JD 中没有识别到任何要求，请在 JD 编辑页补充要求后重试")
    external = load_callable(settings.external_match_fn)
    if external:
        raw = MatchLLM.model_validate(
            external(
                resume_text=resume_text, jd_requirements=[r.model_dump() for r in jd.requirements], language=lang
            )
        )
    else:
        g = guidance(settings, "match")
        raw = llm.chat_json(
            task="match", system=prompts.with_guidance(prompts.MATCH_SYSTEM, g.text), skills=g.used, user=prompts.match_user(resume_text, jd.model_dump(), lang),
            schema=MatchLLM, context={"resume_text": resume_text, "jd": jd.model_dump(), "lang": lang},
            temperature=0.0,
        )
    return assemble_match(raw, jd, resume_text)


def summarize_for_questions(result: dict) -> dict:
    """给出题环节用的精简版报告，减少 token。"""
    return {
        "overall_score": result["overall_score"],
        "items": [
            {"requirement_id": i["requirement_id"], "requirement": i["requirement"], "status": i["status"]}
            for i in result["items"]
        ],
        "gaps": result["gaps"],
    }
