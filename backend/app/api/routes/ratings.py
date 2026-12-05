from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.deps import current_workspace
from app.core.errors import NotFound
from app.db.models import Answer, Application, MatchReport, PolishResult, Question, Rating, Workspace
from app.db.session import get_db
from app.schemas.api import RatingCreate, RatingOut

router = APIRouter(prefix="/ratings", tags=["ratings"])

# 评价目标 → (表, 取所属投递的方式)，用于确认目标属于当前会话
_TARGETS = {
    "match_report": (MatchReport, lambda o: o.application),
    "question": (Question, lambda o: o.application),
    "feedback": (Answer, lambda o: o.question.application),  # 以 answer_id 指代那次反馈
    "polish": (PolishResult, lambda o: o.application),
}


@router.post("", response_model=RatingOut, status_code=201, summary="用户对输出打分（1–5），用于满意度与质量统计")
def create_rating(body: RatingCreate, ws: Workspace = Depends(current_workspace), db: Session = Depends(get_db)):
    if body.target_type != "overall":
        model, owner = _TARGETS[body.target_type]
        obj = db.get(model, body.target_id) if body.target_id else None
        app: Application | None = owner(obj) if obj else None
        if not app or app.workspace_id != ws.id:
            raise NotFound("评价对象不存在")
    rating = Rating(workspace_id=ws.id, **body.model_dump())
    db.add(rating)
    db.commit()
    return rating
