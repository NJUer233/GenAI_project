import json
from datetime import timedelta

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy.orm import Session

from app.api.deps import as_utc, client_ip, current_workspace
from app.core.config import Settings, get_settings
from app.core.errors import AppError
from app.core.security import hash_token, new_token
from app.db.models import Workspace, utcnow
from app.db.session import get_db
from app.schemas.api import SessionCreate, SessionOut
from app.services.retention import delete_workspace

router = APIRouter(prefix="/sessions", tags=["sessions"])


@router.post("", response_model=SessionOut, status_code=201, summary="创建匿名会话（需同意隐私说明）")
def create_session(
    body: SessionCreate, request: Request, db: Session = Depends(get_db), settings: Settings = Depends(get_settings)
):
    if not body.consent:
        raise AppError("需要同意隐私说明后才能使用", code="consent_required")
    token = new_token()
    now = utcnow()
    ws = Workspace(
        token_hash=hash_token(token), consent_at=now, last_seen_at=now,
        expires_at=now + timedelta(hours=settings.session_ttl_hours), client_ip=client_ip(request),
    )
    db.add(ws)
    db.commit()
    return SessionOut(workspace_id=ws.id, token=token, expires_at=as_utc(ws.expires_at))


@router.get("/me", response_model=SessionOut, summary="查看当前会话")
def get_session(ws: Workspace = Depends(current_workspace)):
    return SessionOut(workspace_id=ws.id, expires_at=as_utc(ws.expires_at))


@router.delete("/me", status_code=204, summary="立即删除当前会话及全部数据")
def delete_session(ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)):
    delete_workspace(db, ws)


@router.get("/me/export", summary="导出当前会话的全部数据（JSON，数据可携带）")
def export_session(ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)):
    from app.db.models import Conversation, Story

    def row(obj, exclude=()):
        return {c.name: getattr(obj, c.name) for c in obj.__table__.columns if c.name not in exclude}

    data = {
        "workspace": row(ws, exclude=("token_hash", "client_ip")),
        "documents": [row(d) for d in ws.documents],
        "stories": [row(s) for s in db.query(Story).filter(Story.workspace_id == ws.id)],
        "applications": [],
        "conversations": [],
    }
    for a in ws.applications:
        data["applications"].append({
            **row(a),
            "events": [row(e) for e in a.events],
            "match_reports": [row(r) for r in a.match_reports],
            "questions": [{**row(q), "answers": [{**row(x), "feedback": row(x.feedback) if x.feedback else None}
                                                 for x in q.answers]} for q in a.questions],
            "polish_results": [row(p) for p in a.polish_results],
            "writings": [row(w) for w in a.writings],
            "interviews": [{**row(s), "turns": [row(t) for t in s.turns]} for s in a.interviews],
            "jobs": [row(j) for j in a.jobs],
            "practice_projects": [row(p) for p in a.practice_projects],
        })
    for c in db.query(Conversation).filter(Conversation.workspace_id == ws.id):
        data["conversations"].append({**row(c), "messages": [row(m) for m in c.messages]})
    body = json.dumps(data, ensure_ascii=False, default=str, indent=1)
    return Response(body, media_type="application/json",
                    headers={"Content-Disposition": 'attachment; filename="careerpilot-export.json"'})
