"""投递（简历 × JD）相关的查询与进度统计。"""

from statistics import mean

from sqlalchemy.orm import Session

from app.core.errors import NotFound, UnsupportedInput
from app.db.models import Application, MatchReport, Question, Workspace
from app.schemas.api import ProgressOut


def get_application(db: Session, ws: Workspace, app_id: str) -> Application:
    app = db.get(Application, app_id)
    if not app or app.workspace_id != ws.id:
        raise NotFound("投递记录不存在")
    return app


def get_question(db: Session, ws: Workspace, question_id: str) -> Question:
    q = db.get(Question, question_id)
    if not q or q.application.workspace_id != ws.id:
        raise NotFound("题目不存在")
    return q


def latest_match(app: Application) -> MatchReport | None:
    return app.match_reports[-1] if app.match_reports else None


def require_latest_match(app: Application) -> MatchReport:
    report = latest_match(app)
    if not report:
        raise UnsupportedInput("请先生成匹配报告")
    return report


def current_questions(app: Application) -> list[Question]:
    """最新一批题目（按批次生成时间），保持题号顺序。"""
    if not app.questions:
        return []
    latest_batch = max(app.questions, key=lambda q: q.created_at).batch_id
    return sorted((q for q in app.questions if q.batch_id == latest_batch), key=lambda q: q.position)


def compute_progress(app: Application) -> ProgressOut:
    report = latest_match(app)
    questions = app.questions
    answered = [q for q in questions if q.answers]
    firsts, latests, deltas = [], [], []
    attempts = 0
    for q in answered:
        scored = [a.feedback.overall_score for a in q.answers if a.feedback]
        attempts += len(q.answers)
        if scored:
            firsts.append(scored[0])
            latests.append(scored[-1])
            deltas.append(scored[-1] - scored[0])
    return ProgressOut(
        match_score=report.overall_score if report else None,
        match_versions=len(app.match_reports),
        questions_total=len(questions),
        questions_answered=len(answered),
        attempts_total=attempts,
        avg_latest_feedback=round(mean(latests), 1) if latests else None,
        avg_first_feedback=round(mean(firsts), 1) if firsts else None,
        improvement=round(mean(deltas), 1) if deltas else None,
    )
