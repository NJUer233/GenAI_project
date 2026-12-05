"""F2 个性化面试题。"""

from app.agent.tools.skills import guidance, jd_text_for_role
from app.core.config import Settings
from app.llm import prompts
from app.schemas.domain import JDProfile, QuestionLLM, QuestionsLLM
from app.services.grounding import verify_excerpt
from app.services.plugins import load_callable
from app.services.textutil import normalize_for_match
from app.services.usage import TrackedLLM


def _postprocess(qs: list[QuestionLLM], jd: JDProfile, resume_text: str, avoid: list[str]) -> list[QuestionLLM]:
    valid_ids = {r.id for r in jd.requirements}
    seen = {normalize_for_match(q) for q in avoid}
    out = []
    for q in qs:
        key = normalize_for_match(q.question)
        if not key or key in seen:
            continue
        seen.add(key)
        q.linked_requirement_ids = [r for r in q.linked_requirement_ids if r in valid_ids]
        # 引用的简历片段查无出处就清空，避免题目建立在不存在的经历上
        if q.linked_resume_excerpt and not verify_excerpt(q.linked_resume_excerpt, resume_text)[0]:
            q.linked_resume_excerpt = ""
        out.append(q)
    return out


def generate_questions(
    llm: TrackedLLM, settings: Settings, *, resume_text: str, jd_structured: dict, match_summary: dict | None,
    count: int, lang: str, focus_types: list[str] | None = None, extra: str | None = None,
    avoid: list[str] | None = None,
) -> list[QuestionLLM]:
    jd = JDProfile.model_validate(jd_structured)
    avoid = avoid or []
    external = load_callable(settings.external_questions_fn)
    if external:
        raw = QuestionsLLM.model_validate(
            external(
                resume_text=resume_text, jd_requirements=[r.model_dump() for r in jd.requirements],
                match_report=match_summary, count=count, language=lang,
            )
        )
    else:
        task = "questions" if count > 1 else "regenerate_question"
        g = guidance(settings, task, job_title=jd.job_title, jd_text=jd_text_for_role(jd_structured))
        raw = llm.chat_json(
            task=task, system=prompts.with_guidance(prompts.QUESTIONS_SYSTEM, g.text), skills=g.used,
            user=prompts.questions_user(resume_text, jd.model_dump(), match_summary, count, lang, focus_types, extra, avoid),
            schema=QuestionsLLM,
            context={
                "resume_text": resume_text, "jd": jd.model_dump(), "match": match_summary, "count": count,
                "focus_types": focus_types, "avoid": avoid, "lang": lang,
            },
            temperature=0.7,
        )
    return _postprocess(raw.questions, jd, resume_text, avoid)[:count]
