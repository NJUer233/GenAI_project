from fastapi import APIRouter, Depends, Query
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.agent.tools.skills import load_skills
from app.core.config import Settings, get_settings
from app.core.errors import NotFound
from app.db.session import get_db
from app.llm.prompts import VERSIONS
from app.schemas.features import ALL_COMPETENCIES

router = APIRouter(tags=["meta"])


@router.get("/health", summary="存活与数据库连通性检查")
def health(db: Session = Depends(get_db), settings: Settings = Depends(get_settings)):
    db.execute(text("SELECT 1"))
    return {"status": "ok", "env": settings.env, "llm_provider": settings.llm_provider, "model": "mock-llm" if settings.llm_provider == "mock" else settings.llm_model}


@router.get("/meta", summary="前端需要的配置：限制、提示词版本、枚举取值")
def meta(settings: Settings = Depends(get_settings)):
    return {
        "max_upload_mb": settings.max_upload_mb,
        "max_text_chars": settings.max_text_chars,
        "session_ttl_hours": settings.session_ttl_hours,
        "prompt_versions": VERSIONS,
        "question_types": ["technical", "behavioral", "resume_deep_dive", "gap_probe", "situational"],
        "feedback_dimensions": ["relevance", "specificity", "structure", "evidence"],
        "match_status": ["matched", "partial", "not_evidenced"],
        "supported_uploads": ["pdf", "docx", "txt", "md", "png", "jpg", "jpeg", "webp"],
        "application_status": ["wishlist", "preparing", "applied", "interviewing", "offer", "rejected", "withdrawn"],
        "writing_kinds": ["cover_letter", "self_intro", "thank_you", "referral_request", "elevator_pitch"],
        "interview_modes": ["mixed", "technical", "behavioral"],
        "interview_personas": ["friendly", "standard", "pressure"],
        "competencies": ALL_COMPETENCIES,
        "features": {"web_search": bool(settings.tavily_api_key), "github_token": bool(settings.github_token),
                     "vision": bool(settings.llm_vision_model), "mcp_servers": len(settings.mcp_servers),
                     "skills": len(load_skills(settings.skills_dir or None)), "skills_inject": settings.skills_inject},
    }


@router.get("/skills", summary="技能指南目录：Agent 可阅读的方法论，以及哪些流程会自动注入")
def list_skills(settings: Settings = Depends(get_settings)):
    return [
        {"name": s.name, "version": s.version, "description": s.description, "applies_to": s.applies_to,
         "inject": s.inject, "references": [{"path": r.path, "title": r.title} for r in s.references.values()],
         "credits": s.credits}
        for s in load_skills(settings.skills_dir or None).values()
    ]


@router.get("/skills/{name}", summary="阅读一份技能指南（正文或其中的参考资料，Markdown）")
def read_skill(name: str, reference: str | None = Query(None, description="参考资料路径，如 references/data-analyst.md"),
               settings: Settings = Depends(get_settings)):
    s = load_skills(settings.skills_dir or None).get(name)
    if not s:
        raise NotFound("没有这份技能指南")
    if reference:
        r = s.references.get(reference)
        if not r:
            raise NotFound("没有这份参考资料")
        return {"name": s.name, "version": s.version, "reference": r.path, "title": r.title, "content": r.body}
    return {"name": s.name, "version": s.version, "description": s.description, "content": s.body,
            "references": [{"path": r.path, "title": r.title} for r in s.references.values()]}
