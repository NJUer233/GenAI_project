"""F3 回答反馈。"""

from statistics import mean

from app.agent.tools.skills import guidance
from app.core.config import Settings
from app.llm import prompts
from app.schemas.domain import DimensionScore, FeedbackLLM, FeedbackResult
from app.services.grounding import find_unsupported_numbers, verify_excerpt
from app.services.plugins import load_callable
from app.services.usage import TrackedLLM

DIMENSION_ORDER = ["relevance", "specificity", "structure", "evidence"]


def assemble_feedback(raw: FeedbackLLM, answer: str, resume_text: str, previous_score: float | None) -> FeedbackResult:
    dims = []
    for d in sorted(raw.dimensions, key=lambda d: DIMENSION_ORDER.index(d.name)):
        ok = bool(d.answer_excerpt) and verify_excerpt(d.answer_excerpt, answer)[0]
        dims.append(
            DimensionScore(
                name=d.name, score=d.score, comment=d.comment,
                answer_excerpt=d.answer_excerpt if ok else "", excerpt_verified=ok,
            )
        )
    # 4 个维度等权，1–5 分映射到 20–100
    overall = round(mean(d.score for d in dims) * 20, 1)
    order = {"high": 0, "medium": 1, "low": 2}
    return FeedbackResult(
        overall_score=overall,
        dimensions=dims,
        strengths=raw.strengths,
        weaknesses=raw.weaknesses,
        covered_answer_points=raw.covered_answer_points,
        missed_answer_points=raw.missed_answer_points,
        revision_steps=sorted(raw.revision_steps, key=lambda s: order[s.priority]),
        improved_answer_outline=raw.improved_answer_outline,
        follow_up_question=raw.follow_up_question,
        unsupported_numbers=find_unsupported_numbers(raw.improved_answer_outline, answer, resume_text),
        delta_vs_previous=round(overall - previous_score, 1) if previous_score is not None else None,
    )


def evaluate_answer(
    llm: TrackedLLM, settings: Settings, *, question: dict, answer: str, resume_text: str, jd_structured: dict,
    lang: str, previous_score: float | None,
) -> FeedbackResult:
    external = load_callable(settings.external_feedback_fn)
    if external:
        raw = FeedbackLLM.model_validate(
            external(
                resume_text=resume_text, jd_requirements=jd_structured.get("requirements", []),
                question=question, answer=answer, language=lang,
            )
        )
    else:
        g = guidance(settings, "feedback", question_type=question.get("type") or "behavioral")
        raw = llm.chat_json(
            task="feedback", system=prompts.with_guidance(prompts.FEEDBACK_SYSTEM, g.text), skills=g.used,
            user=prompts.feedback_user(question, answer, resume_text, jd_structured, lang),
            schema=FeedbackLLM,
            context={"question": question, "answer": answer, "resume_text": resume_text, "lang": lang},
            temperature=0.0,
        )
    return assemble_feedback(raw, answer, resume_text, previous_score)
