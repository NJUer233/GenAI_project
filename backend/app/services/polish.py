"""简历条目润色：面向目标 JD 改写，禁止引入原文没有的事实。"""

from app.agent.tools.skills import guidance
from app.core.errors import UnsupportedInput
from app.llm import prompts
from app.schemas.domain import JDProfile, PolishItem, PolishLLM, PolishResultData, ResumeProfile
from app.services.grounding import find_unsupported_numbers, verify_excerpt
from app.services.textutil import keywords, normalize_for_match, split_lines
from app.services.usage import TrackedLLM


def _candidate_bullets(resume_text: str, resume_structured: dict | None) -> list[str]:
    bullets: list[str] = []
    if resume_structured:
        profile = ResumeProfile.model_validate(resume_structured)
        for exp in profile.experiences + profile.projects:
            bullets.extend(b for b in exp.bullets if b.strip())
    return bullets or [ln for ln in split_lines(resume_text) if len(ln) >= 12]


def select_bullets(
    resume_text: str, resume_structured: dict | None, jd: JDProfile, target_ids: list[str] | None, limit: int
) -> list[str]:
    """按与目标要求的关键词重合度挑出最值得改写的条目。"""
    reqs = [r for r in jd.requirements if not target_ids or r.id in target_ids] or jd.requirements
    kws = {normalize_for_match(k) for r in reqs for k in (r.keywords or keywords(r.text))}
    kws.discard("")
    scored = []
    for i, b in enumerate(_candidate_bullets(resume_text, resume_structured)):
        nb = normalize_for_match(b)
        scored.append((sum(1 for k in kws if k in nb), -i, b))
    scored.sort(reverse=True)
    return [b for _, _, b in scored[:limit]]


def polish_bullets(
    llm: TrackedLLM, *, resume_text: str, resume_structured: dict | None, jd_structured: dict, lang: str,
    bullets: list[str] | None, target_ids: list[str] | None, max_items: int,
) -> PolishResultData:
    jd = JDProfile.model_validate(jd_structured)
    bullets = [b.strip() for b in (bullets or []) if b.strip()][:max_items] or select_bullets(
        resume_text, resume_structured, jd, target_ids, max_items
    )
    if not bullets:
        raise UnsupportedInput("没有找到可润色的简历条目")
    g = guidance(llm.settings, "polish")
    raw = llm.chat_json(
        task="polish", system=prompts.with_guidance(prompts.POLISH_SYSTEM, g.text), skills=g.used, user=prompts.polish_user(bullets, jd.model_dump(), lang, target_ids),
        schema=PolishLLM, context={"bullets": bullets, "jd": jd.model_dump(), "lang": lang}, temperature=0.4,
    )
    valid_ids = {r.id for r in jd.requirements}
    items = []
    for it in raw.items:
        it.target_requirement_ids = [r for r in it.target_requirement_ids if r in valid_ids]
        items.append(
            PolishItem(
                **it.model_dump(),
                unsupported_numbers=find_unsupported_numbers(it.rewritten, it.original, resume_text),
                original_found_in_resume=verify_excerpt(it.original, resume_text)[0],
            )
        )
    return PolishResultData(items=items)
