"""数据保留：过期会话连同其全部数据一并删除（用量统计 llm_calls 不含个人信息，保留）。"""

import logging

from sqlalchemy.orm import Session

from app.db.models import Workspace, utcnow

log = logging.getLogger(__name__)


def purge_expired(db: Session) -> int:
    expired = db.query(Workspace).filter(Workspace.expires_at < utcnow()).all()
    for ws in expired:
        db.delete(ws)  # ORM 级联删除文档 / 投递 / 题目 / 回答 / 反馈 / 评价
    db.commit()
    if expired:
        log.info("purged expired workspaces", extra={"extra_fields": {"count": len(expired)}})
    return len(expired)


def delete_workspace(db: Session, ws: Workspace) -> None:
    db.delete(ws)
    db.commit()

