"""文档的创建、解析与修改。"""

from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.errors import NotFound, UnsupportedInput
from app.db.models import Document, Workspace
from app.llm import prompts
from app.schemas.domain import JDProfile, ResumeProfile
from app.services.pii import redact
from app.services.textutil import detect_language
from app.services.usage import TrackedLLM

_SCHEMAS = {"resume": ResumeProfile, "jd": JDProfile}


def parse_structured(llm: TrackedLLM, kind: str, text: str, lang: str) -> dict:
    if kind == "resume":
        profile = llm.chat_json(
            task="parse_resume", system=prompts.PARSE_RESUME_SYSTEM, user=prompts.parse_resume_user(text, lang),
            schema=ResumeProfile, context={"text": text, "lang": lang}, temperature=0.0,
        )
    else:
        profile = llm.chat_json(
            task="parse_jd", system=prompts.PARSE_JD_SYSTEM, user=prompts.parse_jd_user(text, lang),
            schema=JDProfile, context={"text": text, "lang": lang}, temperature=0.0,
        )
    return profile.model_dump()


def create_document(
    db: Session, llm: TrackedLLM, settings: Settings, ws: Workspace, *, kind: str, text: str, source: str,
    filename: str | None = None, source_url: str | None = None, parse: bool = True,
) -> Document:
    text = text.strip()
    if len(text) < 20:
        raise UnsupportedInput("文本内容过短")
    if len(text) > settings.max_text_chars:
        raise UnsupportedInput(f"文本过长（超过 {settings.max_text_chars} 字），请删减后再提交")
    redacted, counts = redact(text) if settings.redact_pii else (text, {})
    lang = detect_language(redacted)
    doc = Document(
        workspace_id=ws.id, kind=kind, source=source, filename=filename, source_url=source_url,
        text=redacted, pii_redactions=counts, language=lang,
    )
    if parse:
        doc.structured = parse_structured(llm, kind, redacted, lang)
    db.add(doc)
    db.commit()
    return doc


def get_document(db: Session, ws: Workspace, doc_id: str) -> Document:
    doc = db.get(Document, doc_id)
    if not doc or doc.workspace_id != ws.id:
        raise NotFound("文档不存在")
    return doc


def update_document(
    db: Session, llm: TrackedLLM, settings: Settings, doc: Document, *, text: str | None, structured: dict | None
) -> Document:
    if text is not None:
        redacted, counts = redact(text.strip()) if settings.redact_pii else (text.strip(), {})
        doc.text = redacted
        doc.pii_redactions = counts
        doc.language = detect_language(redacted)
        if structured is None:
            # 原文改了而用户没给新的结构化结果，就重新解析，避免两者不一致
            doc.structured = parse_structured(llm, doc.kind, redacted, doc.language)
    if structured is not None:
        try:
            doc.structured = _SCHEMAS[doc.kind].model_validate(structured).model_dump()
        except ValidationError as e:
            raise UnsupportedInput(f"结构化数据格式不正确：{e.errors()[0]['msg']}") from e
    db.commit()
    return doc


def ensure_parsed(db: Session, llm: TrackedLLM, doc: Document) -> dict:
    if not doc.structured:
        doc.structured = parse_structured(llm, doc.kind, doc.text, doc.language)
        db.commit()
    return doc.structured
