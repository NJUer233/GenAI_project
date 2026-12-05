"""能力提升：Agent 调研生成计划（后台任务）→ 采纳练手项目 → 提交仓库核验 → 写入简历。"""

import json
import time

from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from app.api.deps import current_workspace, get_github_client, get_llm_client, get_tool_factory, rate_limited, tracked_llm
from app.core.config import Settings, get_settings
from app.core.errors import NotFound, UnsupportedInput
from app.db.models import Job, PracticeProject, Workspace, utcnow
from app.db.session import get_db
from app.llm.client import LLMClient
from app.llm.prompts import VERSIONS
from app.schemas.api import (
    ApplyToResumeIn, DocumentOut, JobOut, ProjectAdopt, ProjectOut, ProjectPatch, ProjectVerifyIn, ToolInfo,
    UpskillPlanCreate,
)
from app.services import applications as apps
from app.services import jobs
from app.services.documents import update_document
from app.services.upskill import build_plan_job, resume_section, verify_project
from app.services.usage import TrackedLLM

router = APIRouter(tags=["upskill"])

_FINAL = {"succeeded", "failed"}


def _get_job(db: Session, ws: Workspace, job_id: str) -> Job:
    job = db.get(Job, job_id)
    if not job or job.workspace_id != ws.id:
        raise NotFound("任务不存在")
    return job


def _get_project(db: Session, ws: Workspace, project_id: str) -> PracticeProject:
    p = db.get(PracticeProject, project_id)
    if not p or p.application.workspace_id != ws.id:
        raise NotFound("项目不存在")
    return p


# ---------------- 计划 ----------------


@router.post("/applications/{app_id}/upskill-plans", response_model=JobOut, status_code=202,
             dependencies=[Depends(rate_limited)],
             summary="发起能力提升计划（Agent 联网调研，后台执行，约 1 分钟）")
def create_upskill_plan(
    app_id: str,
    body: UpskillPlanCreate,
    ws: Workspace = Depends(current_workspace),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    client: LLMClient = Depends(get_llm_client),
    tool_factory=Depends(get_tool_factory),
):
    app = apps.get_application(db, ws, app_id)
    apps.require_latest_match(app)
    running = [j for j in app.jobs if j.kind == "upskill_plan" and j.status not in _FINAL]
    if running:
        return running[0]  # 同一投递同时只跑一个，重复点击直接返回进行中的任务
    params = body.model_dump()
    job = jobs.create_job(db, workspace_id=ws.id, kind="upskill_plan", params=params, application_id=app.id,
                          prompt_version=VERSIONS["upskill_plan"])
    fn = build_plan_job(application_id=app.id, workspace_id=ws.id, params=params, settings=settings,
                        client=client, registry_factory=tool_factory)
    jobs.submit(db.get_bind(), settings, job.id, fn)
    db.refresh(job)
    return job


@router.get("/applications/{app_id}/upskill-plans", response_model=list[JobOut], summary="历次提升计划（最新在前）")
def list_upskill_plans(app_id: str, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)):
    app = apps.get_application(db, ws, app_id)
    return sorted((j for j in app.jobs if j.kind == "upskill_plan"), key=lambda j: j.created_at, reverse=True)


@router.get("/jobs/{job_id}", response_model=JobOut, summary="查询后台任务状态、进度事件与结果")
def get_job(job_id: str, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)):
    return _get_job(db, ws, job_id)


@router.get("/jobs/{job_id}/events", summary="以 Server-Sent Events 推送任务进度（after=已收到的最后序号）")
def stream_job_events(
    job_id: str,
    request: Request,
    after: int = 0,
    ws: Workspace = Depends(current_workspace),
    db: Session = Depends(get_db),
):
    _get_job(db, ws, job_id)
    bind = db.get_bind()

    def gen():
        sent = after
        deadline = time.monotonic() + 600
        last_beat = time.monotonic()
        while time.monotonic() < deadline:
            with Session(bind=bind) as s:
                job = s.get(Job, job_id)
                if job is None:
                    return
                for ev in job.events[sent:]:
                    yield f"id: {ev['seq']}\nevent: progress\ndata: {json.dumps(ev, ensure_ascii=False)}\n\n"
                sent = len(job.events)
                if job.status in _FINAL:
                    done = {"status": job.status, "error": job.error}
                    yield f"event: done\ndata: {json.dumps(done, ensure_ascii=False)}\n\n"
                    return
            if time.monotonic() - last_beat > 15:
                last_beat = time.monotonic()
                yield ": keep-alive\n\n"
            time.sleep(1.0)

    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


# ---------------- 练手项目 ----------------


@router.post("/applications/{app_id}/projects", response_model=ProjectOut, status_code=201,
             summary="从提升计划中采纳一个练手项目")
def adopt_project(
    app_id: str, body: ProjectAdopt, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)
):
    app = apps.get_application(db, ws, app_id)
    job = _get_job(db, ws, body.plan_job_id)
    if job.application_id != app.id or job.kind != "upskill_plan" or job.status != "succeeded":
        raise UnsupportedInput("计划不存在或尚未完成")
    proposal = next((p for p in job.result["projects"] if p["id"] == body.proposal_id), None)
    if not proposal:
        raise NotFound("计划中没有这个项目")
    project = PracticeProject(application_id=app.id, source_job_id=job.id, proposal=proposal)
    db.add(project)
    db.commit()
    return project


@router.get("/applications/{app_id}/projects", response_model=list[ProjectOut], summary="已采纳的练手项目")
def list_projects(app_id: str, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)):
    return apps.get_application(db, ws, app_id).practice_projects


@router.patch("/projects/{project_id}", response_model=ProjectOut, summary="更新项目状态或登记仓库链接")
def patch_project(
    project_id: str, body: ProjectPatch, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)
):
    p = _get_project(db, ws, project_id)
    if body.status:
        p.status = body.status
    if body.repo_url:
        p.repo_url = str(body.repo_url)
    db.commit()
    return p


@router.delete("/projects/{project_id}", status_code=204)
def delete_project(project_id: str, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)):
    db.delete(_get_project(db, ws, project_id))
    db.commit()


@router.post("/projects/{project_id}/verify", response_model=ProjectOut, dependencies=[Depends(rate_limited)],
             summary="读取 GitHub 仓库，核验交付物并生成有据可查的简历条目")
def verify(
    project_id: str,
    body: ProjectVerifyIn,
    ws: Workspace = Depends(current_workspace),
    db: Session = Depends(get_db),
    llm: TrackedLLM = Depends(tracked_llm),
    gh=Depends(get_github_client),
):
    p = _get_project(db, ws, project_id)
    repo_url = str(body.repo_url) if body.repo_url else p.repo_url
    if not repo_url:
        raise UnsupportedInput("请提供 GitHub 仓库链接")
    result = verify_project(llm, gh, proposal=p.proposal, repo_url=repo_url, lang=p.application.language)
    p.repo_url = repo_url
    p.verification = result.model_dump()
    if result.completion_rate >= 0.8 and p.status != "done":
        p.status = "done"
    elif p.status == "planned":
        p.status = "in_progress"
    db.commit()
    return p


@router.post("/projects/{project_id}/apply-to-resume", response_model=DocumentOut,
             dependencies=[Depends(rate_limited)], summary="把核验后的项目条目写入简历（之后可重新匹配看分数变化）")
def apply_to_resume(
    project_id: str,
    body: ApplyToResumeIn,
    ws: Workspace = Depends(current_workspace),
    db: Session = Depends(get_db),
    llm: TrackedLLM = Depends(tracked_llm),
    settings: Settings = Depends(get_settings),
):
    p = _get_project(db, ws, project_id)
    if not p.verification:
        raise UnsupportedInput("请先提交仓库完成核验，再写入简历")
    bullets = [b.strip() for b in body.bullets if b.strip()]
    if not bullets or any(len(b) > 300 for b in bullets):
        raise UnsupportedInput("每条简历条目需为 1–300 字")
    resume = p.application.resume
    section = resume_section(p.proposal["title"], bullets, p.repo_url, p.application.language)
    doc = update_document(db, llm, settings, resume, text=f"{resume.text.rstrip()}\n\n{section}", structured=None)
    p.applied_to_resume_at = utcnow()
    db.commit()
    return doc


# ---------------- 工具 ----------------


@router.get("/tools", response_model=list[ToolInfo], summary="Agent 当前可用的工具（内置 / 技能指南 / MCP）")
def list_tools(settings: Settings = Depends(get_settings), tool_factory=Depends(get_tool_factory)):
    return tool_factory(settings).describe()
