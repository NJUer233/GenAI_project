from typing import Literal

from fastapi import APIRouter, Depends, File, Form, UploadFile
from sqlalchemy.orm import Session

from app.api.deps import current_workspace, rate_limited, tracked_llm
from app.core.config import Settings, get_settings
from app.core.errors import UnsupportedInput
from app.db.models import Document, Workspace
from app.db.session import get_db
from app.schemas.api import DocumentOut, DocumentPatch, DocumentTextIn, DocumentUrlIn
from app.services import documents as svc
from app.services.jd_fetch import fetch_jd_text
from app.services.parsing import extract_text
from app.services.usage import TrackedLLM

router = APIRouter(prefix="/documents", tags=["documents"])


@router.post(
    "/upload", response_model=DocumentOut, status_code=201, dependencies=[Depends(rate_limited)],
    summary="上传简历 / JD 文件（PDF、DOCX、TXT、MD、图片）",
)
def upload_document(
    kind: Literal["resume", "jd"] = Form(...),
    parse: bool = Form(True),
    file: UploadFile = File(...),
    ws: Workspace = Depends(current_workspace),
    db: Session = Depends(get_db),
    llm: TrackedLLM = Depends(tracked_llm),
    settings: Settings = Depends(get_settings),
):
    limit = settings.max_upload_mb * 1024 * 1024
    data = file.file.read(limit + 1)
    if len(data) > limit:
        raise UnsupportedInput(f"文件超过 {settings.max_upload_mb} MB")
    if not data:
        raise UnsupportedInput("文件为空")
    text = extract_text(data, file.filename or "upload", file.content_type, llm)
    # 原始文件只用于提取文字，不落盘
    return svc.create_document(
        db, llm, settings, ws, kind=kind, text=text, source="upload", filename=file.filename, parse=parse
    )


@router.post("/text", response_model=DocumentOut, status_code=201, dependencies=[Depends(rate_limited)],
             summary="粘贴文本创建简历 / JD")
def create_from_text(
    body: DocumentTextIn,
    ws: Workspace = Depends(current_workspace),
    db: Session = Depends(get_db),
    llm: TrackedLLM = Depends(tracked_llm),
    settings: Settings = Depends(get_settings),
):
    return svc.create_document(db, llm, settings, ws, kind=body.kind, text=body.text, source="text", parse=body.parse)


@router.post("/url", response_model=DocumentOut, status_code=201, dependencies=[Depends(rate_limited)],
             summary="通过招聘页面链接创建 JD")
def create_from_url(
    body: DocumentUrlIn,
    ws: Workspace = Depends(current_workspace),
    db: Session = Depends(get_db),
    llm: TrackedLLM = Depends(tracked_llm),
    settings: Settings = Depends(get_settings),
):
    text = fetch_jd_text(str(body.url), settings)
    return svc.create_document(
        db, llm, settings, ws, kind="jd", text=text, source="url", source_url=str(body.url), parse=body.parse
    )


@router.get("", response_model=list[DocumentOut], summary="列出当前会话的文档")
def list_documents(
    kind: Literal["resume", "jd"] | None = None,
    ws: Workspace = Depends(current_workspace),
    db: Session = Depends(get_db),
):
    q = db.query(Document).filter(Document.workspace_id == ws.id)
    if kind:
        q = q.filter(Document.kind == kind)
    return q.order_by(Document.created_at.desc()).all()


@router.get("/{doc_id}", response_model=DocumentOut)
def get_document(doc_id: str, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)):
    return svc.get_document(db, ws, doc_id)


@router.patch("/{doc_id}", response_model=DocumentOut, dependencies=[Depends(rate_limited)],
              summary="修改原文或结构化结果（如纠正提取出的 JD 要求）")
def patch_document(
    doc_id: str,
    body: DocumentPatch,
    ws: Workspace = Depends(current_workspace),
    db: Session = Depends(get_db),
    llm: TrackedLLM = Depends(tracked_llm),
    settings: Settings = Depends(get_settings),
):
    doc = svc.get_document(db, ws, doc_id)
    return svc.update_document(db, llm, settings, doc, text=body.text, structured=body.structured)


@router.post("/{doc_id}/parse", response_model=DocumentOut, dependencies=[Depends(rate_limited)],
             summary="重新做结构化解析")
def reparse_document(
    doc_id: str,
    ws: Workspace = Depends(current_workspace),
    db: Session = Depends(get_db),
    llm: TrackedLLM = Depends(tracked_llm),
):
    doc = svc.get_document(db, ws, doc_id)
    doc.structured = svc.parse_structured(llm, doc.kind, doc.text, doc.language)
    db.commit()
    return doc


@router.delete("/{doc_id}", status_code=204)
def delete_document(doc_id: str, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)):
    doc = svc.get_document(db, ws, doc_id)
    db.delete(doc)
    db.commit()
