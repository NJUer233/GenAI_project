"""上传文件 → 纯文本。支持 PDF / DOCX / TXT / Markdown / 图片（图片走视觉模型转写）。"""

import io
import re

from app.core.errors import UnsupportedInput
from app.llm import prompts
from app.services.usage import TrackedLLM

IMAGE_MIMES = {"image/png", "image/jpeg", "image/webp"}
_EXT_MIME = {
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".txt": "text/plain",
    ".md": "text/markdown",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
}


def guess_mime(filename: str, declared: str | None) -> str:
    ext = ("." + filename.rsplit(".", 1)[-1].lower()) if "." in filename else ""
    return _EXT_MIME.get(ext) or (declared or "application/octet-stream")


def _sniff(data: bytes) -> str | None:
    if data.startswith(b"%PDF"):
        return "application/pdf"
    if data.startswith(b"\x89PNG"):
        return "image/png"
    if data.startswith(b"\xff\xd8"):
        return "image/jpeg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    if data.startswith(b"PK"):
        return _EXT_MIME[".docx"]
    return None


def _pdf_text(data: bytes) -> str:
    from pypdf import PdfReader

    try:
        reader = PdfReader(io.BytesIO(data))
        return "\n".join((p.extract_text() or "") for p in reader.pages)
    except Exception as e:
        raise UnsupportedInput(f"PDF 解析失败：{type(e).__name__}") from e


def _docx_text(data: bytes) -> str:
    import docx

    try:
        doc = docx.Document(io.BytesIO(data))
    except Exception as e:
        raise UnsupportedInput(f"DOCX 解析失败：{type(e).__name__}") from e
    parts = [p.text for p in doc.paragraphs]
    for table in doc.tables:
        for row in table.rows:
            parts.append(" | ".join(c.text for c in row.cells))
    return "\n".join(parts)


def _clean(text: str) -> str:
    text = text.replace("\x00", "")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n\s*\n+", "\n\n", text)
    return text.strip()


def extract_text(data: bytes, filename: str, declared_mime: str | None, llm: TrackedLLM) -> str:
    mime = _sniff(data) or guess_mime(filename, declared_mime)
    if mime == "application/pdf":
        text = _pdf_text(data)
        if len(text.strip()) < 30:
            raise UnsupportedInput("PDF 中没有可提取的文字（可能是扫描件），请上传截图或直接粘贴文本")
    elif mime == _EXT_MIME[".docx"]:
        text = _docx_text(data)
    elif mime in IMAGE_MIMES:
        text = llm.transcribe_image(image=data, mime=mime, prompt=prompts.TRANSCRIBE_PROMPT)
        if len(text.strip()) < 30:
            raise UnsupportedInput("未能从图片中识别出足够的文字，请上传更清晰的图片或直接粘贴文本")
    elif mime.startswith("text/"):
        text = data.decode("utf-8", errors="replace")
    else:
        raise UnsupportedInput(f"不支持的文件类型：{mime}（支持 PDF / DOCX / TXT / MD / PNG / JPG / WEBP）")
    return _clean(text)
