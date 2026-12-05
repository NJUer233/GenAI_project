"""扩展功能路由：投递跟踪与仪表盘、简历体检、STAR 故事库、求职文书、多轮模拟面试、公司调研。"""

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.deps import current_workspace, get_llm_client, get_tool_factory, rate_limited, tracked_llm
from app.core.config import Settings, get_settings
from app.core.errors import NotFound, UnsupportedInput
from app.db.models import InterviewSession, Story, Workspace, Writing
from app.db.session import get_db
from app.llm.client import LLMClient
from app.llm.prompts import VERSIONS
from app.schemas.api import (
    ApplicationDetail, ApplicationPatch, CompanyResearchCreate, EventCreate, EventOut, HealthIn, InterviewCreate,
    InterviewOut, InterviewReply, JobOut, StoriesCreate, StoryIn, StoryOut, WritingCreate, WritingOut,
)
from app.schemas.domain import JDProfile
from app.schemas.features import ALL_COMPETENCIES, ResumeHealth, StoryPayload
from app.services import applications as apps
from app.services import interviews as iv
from app.services import jobs
from app.services.actions import log_event
from app.services.company import build_company_job
from app.services.documents import ensure_parsed, get_document
from app.services.health import check_resume
from app.services.stories import coverage, generate_stories, recommend
from app.services.tracker import check_transition, dashboard
from app.services.usage import TrackedLLM
from app.services.writings import create_writing

router = APIRouter(tags=["features"])


# ---------------- 投递跟踪 ----------------


@router.patch("/applications/{app_id}", response_model=ApplicationDetail,
              summary="更新投递：状态、优先级、截止日期、面试时间、备注")
def patch_application(
    app_id: str, body: ApplicationPatch, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)
):
    from app.api.routes.applications import _detail

    app = apps.get_application(db, ws, app_id)
    data = body.model_dump(exclude_unset=True)
    if "status" in data and data["status"] != app.status:
        check_transition(app.status, data["status"])
        log_event(db, app, "status", f"状态：{app.status} → {data['status']}", old=app.status, new=data["status"])
    for k in ("interview_at", "deadline"):
        if k in data and data[k] != getattr(app, k):
            log_event(db, app, "system", f"{'面试时间' if k == 'interview_at' else '截止日期'}更新为 {data[k]}")
    for k, v in data.items():
        setattr(app, k, v)
    db.commit()
    return _detail(app)


@router.get("/applications/{app_id}/events", response_model=list[EventOut], summary="投递时间线")
def list_events(app_id: str, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)):
    return apps.get_application(db, ws, app_id).events


@router.post("/applications/{app_id}/events", response_model=EventOut, status_code=201, summary="添加备注到时间线")
def add_note(app_id: str, body: EventCreate, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)):
    app = apps.get_application(db, ws, app_id)
    log_event(db, app, "note", body.message)
    db.commit()
    return app.events[-1]


@router.get("/dashboard", summary="求职仪表盘：状态漏斗、近期日程、共性缺口、练习统计、下一步推荐")
def get_dashboard(ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)):
    return dashboard(db, ws)


# ---------------- 简历体检 ----------------


@router.post("/documents/{doc_id}/health", response_model=ResumeHealth, dependencies=[Depends(rate_limited)],
             summary="简历体检：结构、长度、量化、措辞、JD 关键词覆盖，规则打分 + 模型补充问题")
def resume_health(
    doc_id: str,
    body: HealthIn,
    ws: Workspace = Depends(current_workspace),
    db: Session = Depends(get_db),
    llm: TrackedLLM = Depends(tracked_llm),
):
    from app.agent.copilot import _contact_found

    doc = get_document(db, ws, doc_id)
    if doc.kind != "resume":
        raise UnsupportedInput("只能对简历做体检")
    jd = None
    if body.jd_id:
        jd_doc = get_document(db, ws, body.jd_id)
        jd = JDProfile.model_validate(ensure_parsed(db, llm, jd_doc))
    return check_resume(llm, text=doc.text, structured=ensure_parsed(db, llm, doc), lang=doc.language,
                        contact_found=_contact_found(doc), jd=jd)


# ---------------- STAR 故事库 ----------------


def _get_story(db: Session, ws: Workspace, story_id: str) -> Story:
    s = db.get(Story, story_id)
    if not s or s.workspace_id != ws.id:
        raise NotFound("故事不存在")
    return s


@router.post("/documents/{doc_id}/stories", response_model=list[StoryOut], status_code=201,
             dependencies=[Depends(rate_limited)], summary="从简历提炼 STAR 故事库")
def create_stories(
    doc_id: str,
    body: StoriesCreate,
    ws: Workspace = Depends(current_workspace),
    db: Session = Depends(get_db),
    llm: TrackedLLM = Depends(tracked_llm),
):
    doc = get_document(db, ws, doc_id)
    if doc.kind != "resume":
        raise UnsupportedInput("只能从简历提炼故事")
    return generate_stories(db, llm, ws, doc, replace=body.replace)


@router.get("/documents/{doc_id}/stories", summary="故事列表与能力覆盖（哪些常考能力还没有故事）")
def list_stories(doc_id: str, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)):
    get_document(db, ws, doc_id)
    rows = db.query(Story).filter(Story.resume_id == doc_id).order_by(Story.created_at).all()
    return {"items": [StoryOut.model_validate(r).model_dump() for r in rows], "coverage": coverage(rows)}


@router.post("/documents/{doc_id}/stories/manual", response_model=StoryOut, status_code=201, summary="手动新增故事")
def add_story(doc_id: str, body: StoryIn, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)):
    doc = get_document(db, ws, doc_id)
    comps = [c for c in body.competencies if c in ALL_COMPETENCIES]
    payload = StoryPayload(**{**body.model_dump(), "competencies": comps}, source_verified=False)
    row = Story(workspace_id=ws.id, resume_id=doc.id, payload=payload.model_dump(), source="user")
    db.add(row)
    db.commit()
    return row


@router.put("/stories/{story_id}", response_model=StoryOut, summary="编辑故事（补充细节后保存）")
def update_story(story_id: str, body: StoryIn, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)):
    s = _get_story(db, ws, story_id)
    comps = [c for c in body.competencies if c in ALL_COMPETENCIES]
    s.payload = {**s.payload, **body.model_dump(), "competencies": comps}
    s.source = "user"
    db.commit()
    return s


@router.delete("/stories/{story_id}", status_code=204)
def delete_story(story_id: str, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)):
    db.delete(_get_story(db, ws, story_id))
    db.commit()


@router.get("/questions/{question_id}/stories", summary="为这道题推荐可用的故事")
def stories_for_question(question_id: str, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)):
    q = apps.get_question(db, ws, question_id)
    rows = db.query(Story).filter(Story.resume_id == q.application.resume_id).all()
    return {"question": q.payload["question"], "recommendations": recommend(rows, q.payload["question"])}


# ---------------- 求职文书 ----------------


@router.post("/applications/{app_id}/writings", response_model=WritingOut, status_code=201,
             dependencies=[Depends(rate_limited)], summary="生成求职信 / 自我介绍 / 感谢信 / 内推私信 / 电梯演讲")
def create_writing_route(
    app_id: str,
    body: WritingCreate,
    ws: Workspace = Depends(current_workspace),
    db: Session = Depends(get_db),
    llm: TrackedLLM = Depends(tracked_llm),
):
    app = apps.get_application(db, ws, app_id)
    params = body.model_dump(exclude={"kind"}, exclude_none=True)
    if body.kind == "self_intro":
        params.setdefault("duration_seconds", 60)
    return create_writing(db, llm, app, body.kind, params)


@router.get("/applications/{app_id}/writings", response_model=list[WritingOut], summary="历史文书")
def list_writings(app_id: str, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)):
    return apps.get_application(db, ws, app_id).writings


@router.delete("/writings/{writing_id}", status_code=204)
def delete_writing(writing_id: str, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)):
    w = db.get(Writing, writing_id)
    if not w or w.application.workspace_id != ws.id:
        raise NotFound("文书不存在")
    db.delete(w)
    db.commit()


# ---------------- 多轮模拟面试 ----------------


def _get_session(db: Session, ws: Workspace, sid: str) -> InterviewSession:
    s = db.get(InterviewSession, sid)
    if not s or s.application.workspace_id != ws.id:
        raise NotFound("面试不存在")
    return s


@router.post("/applications/{app_id}/interviews", response_model=InterviewOut, status_code=201,
             dependencies=[Depends(rate_limited)], summary="开始一场多轮模拟面试（面试官会根据回答追问）")
def start_interview(
    app_id: str,
    body: InterviewCreate,
    ws: Workspace = Depends(current_workspace),
    db: Session = Depends(get_db),
    llm: TrackedLLM = Depends(tracked_llm),
    settings: Settings = Depends(get_settings),
):
    app = apps.get_application(db, ws, app_id)
    return iv.start(db, llm, settings, app, mode=body.mode, persona=body.persona, num_questions=body.num_questions,
                    max_followups=body.max_followups, use_existing=body.use_existing_questions)


@router.get("/applications/{app_id}/interviews", response_model=list[InterviewOut], summary="历次模拟面试")
def list_interviews(app_id: str, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)):
    return apps.get_application(db, ws, app_id).interviews


@router.get("/interviews/{session_id}", response_model=InterviewOut, summary="面试记录与复盘")
def get_interview(session_id: str, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)):
    return _get_session(db, ws, session_id)


@router.post("/interviews/{session_id}/reply", response_model=InterviewOut, dependencies=[Depends(rate_limited)],
             summary="回答面试官，返回面试官的追问 / 下一题；最后一题答完自动生成复盘")
def reply_interview(
    session_id: str,
    body: InterviewReply,
    ws: Workspace = Depends(current_workspace),
    db: Session = Depends(get_db),
    llm: TrackedLLM = Depends(tracked_llm),
    settings: Settings = Depends(get_settings),
):
    return iv.reply(db, llm, settings, _get_session(db, ws, session_id), body.text)


@router.post("/interviews/{session_id}/finish", response_model=InterviewOut, dependencies=[Depends(rate_limited)],
             summary="提前结束面试并生成复盘")
def finish_interview(
    session_id: str,
    ws: Workspace = Depends(current_workspace),
    db: Session = Depends(get_db),
    llm: TrackedLLM = Depends(tracked_llm),
):
    return iv.finish(db, llm, _get_session(db, ws, session_id))


# ---------------- 公司调研 ----------------


@router.post("/applications/{app_id}/company-research", response_model=JobOut, status_code=202,
             dependencies=[Depends(rate_limited)], summary="发起公司与岗位调研（联网搜索，后台执行）")
def create_company_research(
    app_id: str,
    body: CompanyResearchCreate,
    ws: Workspace = Depends(current_workspace),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    client: LLMClient = Depends(get_llm_client),
    tool_factory=Depends(get_tool_factory),
):
    app = apps.get_application(db, ws, app_id)
    running = [j for j in app.jobs if j.kind == "company_research" and j.status in ("queued", "running")]
    if running:
        return running[0]
    params = body.model_dump()
    job = jobs.create_job(db, workspace_id=ws.id, kind="company_research", params=params, application_id=app.id,
                          prompt_version=VERSIONS["company_research"])
    fn = build_company_job(application_id=app.id, workspace_id=ws.id, params=params, settings=settings,
                           client=client, registry_factory=tool_factory)
    jobs.submit(db.get_bind(), settings, job.id, fn)
    db.refresh(job)
    return job


@router.get("/applications/{app_id}/company-research", response_model=list[JobOut], summary="历次公司调研")
def list_company_research(app_id: str, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)):
    app = apps.get_application(db, ws, app_id)
    return sorted((j for j in app.jobs if j.kind == "company_research"), key=lambda j: j.created_at, reverse=True)

