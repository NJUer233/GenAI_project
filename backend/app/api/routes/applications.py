"""投递主流程：创建投递 → F1 匹配 → F2 出题 → F3 作答与反馈 → 润色 → 导出。"""

from typing import Literal

from fastapi import APIRouter, Depends
from fastapi.responses import HTMLResponse, PlainTextResponse
from sqlalchemy.orm import Session

from app.api.deps import current_workspace, rate_limited, tracked_llm
from app.core.config import Settings, get_settings
from app.core.errors import Conflict, UnsupportedInput
from app.db.models import Answer, Application, Feedback, PolishResult, Workspace
from app.db.session import get_db
from app.llm.prompts import VERSIONS
from app.schemas.api import (
    AnswerCreate, AnswerOut, ApplicationCreate, ApplicationDetail, ApplicationOut, MatchReportOut, PolishCreate,
    PolishOut, QuestionOut, QuestionRegenerate, QuestionsCreate,
)
from app.services import applications as apps
from app.services.documents import ensure_parsed, get_document
from app.services.actions import do_match, do_questions, log_event
from app.services.feedback import evaluate_answer
from app.services.matching import summarize_for_questions
from app.services.polish import polish_bullets
from app.services.questions import generate_questions
from app.services.report import build_markdown, markdown_to_html
from app.services.usage import TrackedLLM

router = APIRouter(prefix="/applications", tags=["applications"])
question_router = APIRouter(prefix="/questions", tags=["questions"])


def _detail(app: Application) -> ApplicationDetail:
    return ApplicationDetail.model_validate({**ApplicationOut.model_validate(app).model_dump(),
                                             "progress": apps.compute_progress(app)})


# ---------------- 投递 ----------------


@router.post("", response_model=ApplicationDetail, status_code=201, summary="用一份简历和一份 JD 创建投递")
def create_application(
    body: ApplicationCreate, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)
):
    resume = get_document(db, ws, body.resume_id)
    jd = get_document(db, ws, body.jd_id)
    if resume.kind != "resume" or jd.kind != "jd":
        raise UnsupportedInput("resume_id 必须是简历，jd_id 必须是 JD")
    title = body.title
    if not title and jd.structured:
        title = " @ ".join(x for x in (jd.structured.get("job_title"), jd.structured.get("company")) if x)
    app = Application(
        workspace_id=ws.id, resume_id=resume.id, jd_id=jd.id, title=title or "未命名岗位",
        language=body.language or jd.language, status=body.status, priority=body.priority,
        deadline=body.deadline, interview_at=body.interview_at, job_url=body.job_url, notes=body.notes,
    )
    db.add(app)
    db.flush()
    log_event(db, app, "status", f"创建投递，状态：{body.status}", status=body.status)
    db.commit()
    return _detail(app)


@router.get("", response_model=list[ApplicationDetail], summary="列出全部投递及进度（多岗位对比）")
def list_applications(ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)):
    rows = db.query(Application).filter(Application.workspace_id == ws.id).order_by(Application.created_at.desc())
    return [_detail(a) for a in rows]


@router.get("/{app_id}", response_model=ApplicationDetail)
def get_application(app_id: str, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)):
    return _detail(apps.get_application(db, ws, app_id))


@router.delete("/{app_id}", status_code=204)
def delete_application(app_id: str, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)):
    db.delete(apps.get_application(db, ws, app_id))
    db.commit()


# ---------------- F1 匹配 ----------------


@router.post("/{app_id}/match", response_model=MatchReportOut, status_code=201,
             dependencies=[Depends(rate_limited)], summary="生成（或重新生成）匹配报告")
def create_match(
    app_id: str,
    ws: Workspace = Depends(current_workspace),
    db: Session = Depends(get_db),
    llm: TrackedLLM = Depends(tracked_llm),
    settings: Settings = Depends(get_settings),
):
    return do_match(db, llm, settings, apps.get_application(db, ws, app_id))


@router.get("/{app_id}/match", response_model=MatchReportOut, summary="最新匹配报告")
def get_match(app_id: str, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)):
    return apps.require_latest_match(apps.get_application(db, ws, app_id))


@router.get("/{app_id}/match/history", response_model=list[MatchReportOut], summary="历次匹配报告（改简历前后对比）")
def match_history(app_id: str, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)):
    return apps.get_application(db, ws, app_id).match_reports


# ---------------- F2 出题 ----------------


@router.post("/{app_id}/questions", response_model=list[QuestionOut], status_code=201,
             dependencies=[Depends(rate_limited)], summary="生成一批面试题")
def create_questions(
    app_id: str,
    body: QuestionsCreate,
    ws: Workspace = Depends(current_workspace),
    db: Session = Depends(get_db),
    llm: TrackedLLM = Depends(tracked_llm),
    settings: Settings = Depends(get_settings),
):
    app = apps.get_application(db, ws, app_id)
    return do_questions(db, llm, settings, app, count=body.count, focus_types=body.focus_types,
                        extra=body.extra_instruction)


@router.get("/{app_id}/questions", response_model=list[QuestionOut], summary="题目列表")
def list_questions(
    app_id: str,
    scope: Literal["latest", "all"] = "latest",
    ws: Workspace = Depends(current_workspace),
    db: Session = Depends(get_db),
):
    app = apps.get_application(db, ws, app_id)
    return apps.current_questions(app) if scope == "latest" else app.questions


@question_router.post("/{question_id}/regenerate", response_model=QuestionOut, dependencies=[Depends(rate_limited)],
                      summary="换一道题（替换未作答的题目）")
def regenerate_question(
    question_id: str,
    body: QuestionRegenerate,
    ws: Workspace = Depends(current_workspace),
    db: Session = Depends(get_db),
    llm: TrackedLLM = Depends(tracked_llm),
    settings: Settings = Depends(get_settings),
):
    q = apps.get_question(db, ws, question_id)
    if q.answers:
        raise Conflict("该题已有作答记录，不能替换；可以生成新一批题目")
    app = q.application
    report = apps.latest_match(app)
    new = generate_questions(
        llm, settings, resume_text=app.resume.text, jd_structured=ensure_parsed(db, llm, app.jd),
        match_summary=summarize_for_questions(report.result) if report else None, count=1, lang=app.language,
        focus_types=[q.payload["type"]], extra=body.extra_instruction,
        avoid=[x.payload["question"] for x in app.questions],
    )
    if not new:
        raise UnsupportedInput("没有生成新的题目，请稍后重试")
    q.payload = new[0].model_dump()
    db.commit()
    return q


# ---------------- F3 作答与反馈 ----------------


@question_router.post("/{question_id}/answers", response_model=AnswerOut, status_code=201,
                      dependencies=[Depends(rate_limited)], summary="提交回答并获取反馈（可多次重答）")
def submit_answer(
    question_id: str,
    body: AnswerCreate,
    ws: Workspace = Depends(current_workspace),
    db: Session = Depends(get_db),
    llm: TrackedLLM = Depends(tracked_llm),
    settings: Settings = Depends(get_settings),
):
    q = apps.get_question(db, ws, question_id)
    app = q.application
    previous = next((a.feedback.overall_score for a in reversed(q.answers) if a.feedback), None)
    result = evaluate_answer(
        llm, settings, question=q.payload, answer=body.text, resume_text=app.resume.text,
        jd_structured=ensure_parsed(db, llm, app.jd), lang=app.language, previous_score=previous,
    )
    answer = Answer(question_id=q.id, attempt_no=len(q.answers) + 1, text=body.text)
    answer.feedback = Feedback(
        overall_score=result.overall_score, result=result.model_dump(),
        prompt_version=VERSIONS["feedback"], model=llm.model,
    )
    db.add(answer)
    db.commit()
    return answer


@question_router.get("/{question_id}/answers", response_model=list[AnswerOut], summary="该题的全部作答与反馈")
def list_answers(question_id: str, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)):
    return apps.get_question(db, ws, question_id).answers


# ---------------- 润色 ----------------


@router.post("/{app_id}/polish", response_model=PolishOut, status_code=201, dependencies=[Depends(rate_limited)],
             summary="针对 JD 润色简历条目")
def create_polish(
    app_id: str,
    body: PolishCreate,
    ws: Workspace = Depends(current_workspace),
    db: Session = Depends(get_db),
    llm: TrackedLLM = Depends(tracked_llm),
):
    app = apps.get_application(db, ws, app_id)
    result = polish_bullets(
        llm, resume_text=app.resume.text, resume_structured=ensure_parsed(db, llm, app.resume),
        jd_structured=ensure_parsed(db, llm, app.jd), lang=app.language, bullets=body.bullets,
        target_ids=body.target_requirement_ids, max_items=body.max_items,
    )
    row = PolishResult(application_id=app.id, result=result.model_dump(), prompt_version=VERSIONS["polish"])
    db.add(row)
    db.commit()
    return row


# ---------------- 导出 ----------------


@router.get("/{app_id}/report", summary="导出备考报告（markdown / html，html 可直接打印为 PDF）")
def export_report(
    app_id: str,
    format: Literal["markdown", "html"] = "markdown",
    ws: Workspace = Depends(current_workspace),
    db: Session = Depends(get_db),
):
    app = apps.get_application(db, ws, app_id)
    md = build_markdown(app)
    if format == "html":
        return HTMLResponse(markdown_to_html(md, app.title))
    return PlainTextResponse(md, media_type="text/markdown; charset=utf-8")
