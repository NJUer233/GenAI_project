"""可复用的业务动作：HTTP 路由和求职助手（对话 Agent 的内部工具）共用同一套实现。"""

import uuid

from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.errors import UnsupportedInput
from app.db.models import Application, ApplicationEvent, MatchReport, Question
from app.llm.prompts import VERSIONS
from app.services import applications as apps
from app.services.documents import ensure_parsed
from app.services.matching import run_match, summarize_for_questions
from app.services.questions import generate_questions
from app.services.usage import TrackedLLM


def log_event(db: Session, app: Application, kind: str, message: str, **data) -> None:
    db.add(ApplicationEvent(application_id=app.id, kind=kind, message=message, data=data))


def do_match(db: Session, llm: TrackedLLM, settings: Settings, app: Application) -> MatchReport:
    jd_structured = ensure_parsed(db, llm, app.jd)
    result = run_match(llm, settings, app.resume.text, jd_structured, app.language)
    report = MatchReport(
        application_id=app.id, overall_score=result.overall_score, grounding_rate=result.grounding_rate,
        result=result.model_dump(), prompt_version=VERSIONS["match"], model=llm.model,
    )
    db.add(report)
    log_event(db, app, "system", f"生成匹配报告：{result.overall_score} 分", score=result.overall_score)
    db.commit()
    return report


def do_questions(
    db: Session, llm: TrackedLLM, settings: Settings, app: Application, *, count: int,
    focus_types: list[str] | None = None, extra: str | None = None,
) -> list[Question]:
    report = apps.latest_match(app)
    jd_structured = ensure_parsed(db, llm, app.jd)
    generated = generate_questions(
        llm, settings, resume_text=app.resume.text, jd_structured=jd_structured,
        match_summary=summarize_for_questions(report.result) if report else None, count=count,
        lang=app.language, focus_types=focus_types, extra=extra,
        avoid=[q.payload["question"] for q in app.questions],
    )
    if not generated:
        raise UnsupportedInput("没有生成有效题目，请调整要求后重试")
    batch = uuid.uuid4().hex
    rows = [
        Question(
            application_id=app.id, match_report_id=report.id if report else None, batch_id=batch,
            position=i + 1, payload=q.model_dump(), prompt_version=VERSIONS["questions"],
        )
        for i, q in enumerate(generated)
    ]
    db.add_all(rows)
    db.commit()
    return rows
