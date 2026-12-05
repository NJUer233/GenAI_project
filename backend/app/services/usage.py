"""带用量记录与预算控制的模型调用包装。业务服务统一通过它调用模型。"""

import hashlib
import logging
from datetime import timedelta, timezone

from sqlalchemy import event, func, select
from sqlalchemy.exc import OperationalError
from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.errors import BudgetExceeded, LLMError
from app.db.models import LLMCache, LLMCall, utcnow
from app.llm.client import LLMClient, LLMUsage


log = logging.getLogger(__name__)


def _has_pending_writes(db: Session) -> bool:
    """当前事务里是否已经有写入（已 flush 或待 flush）。"""
    if db.new or db.dirty or db.deleted:
        return True
    return bool(db.info.get("_cp_flushed"))


@event.listens_for(Session, "after_flush")
def _mark_flushed(session, _ctx):
    session.info["_cp_flushed"] = True


@event.listens_for(Session, "after_commit")
@event.listens_for(Session, "after_rollback")
def _clear_flushed(session):
    session.info.pop("_cp_flushed", None)


class TrackedLLM:
    def __init__(self, client: LLMClient, db: Session, workspace_id: str | None, settings: Settings):
        self.client = client
        self.db = db
        self.workspace_id = workspace_id
        self.settings = settings

    @property
    def model(self) -> str:
        return self.client.model

    def tokens_used_24h(self) -> int:
        if not self.workspace_id:
            return 0
        since = utcnow() - timedelta(hours=24)
        q = select(func.coalesce(func.sum(LLMCall.prompt_tokens + LLMCall.completion_tokens), 0)).where(
            LLMCall.workspace_id == self.workspace_id, LLMCall.created_at >= since
        )
        return int(self.db.execute(q).scalar_one())

    def _check_budget(self) -> None:
        if self.workspace_id and self.tokens_used_24h() >= self.settings.workspace_daily_token_budget:
            raise BudgetExceeded("今日用量已达上限，请明天再试")

    def _cache_key(self, task: str, system: str, user: str, schema) -> str:
        raw = "\x1f".join([self.client.model, task, schema.__name__, system, user])
        return hashlib.sha256(raw.encode()).hexdigest()

    def _cache_get(self, key: str):
        row = self.db.get(LLMCache, key)
        if not row:
            return None
        created = row.created_at if row.created_at.tzinfo else row.created_at.replace(tzinfo=timezone.utc)
        if utcnow() - created > timedelta(hours=self.settings.llm_cache_ttl_hours):
            return None
        return row.value

    def _write_side(self, obj, merge: bool = False) -> None:
        """用独立会话写入（业务事务回滚也不丢用量）。若当前请求的事务正持有 SQLite 写锁，
        改为挂到当前会话、随业务一起提交，避免自己等自己导致 database is locked。"""
        if self.db.in_transaction() and self.db.get_bind().dialect.name == "sqlite" and _has_pending_writes(self.db):
            self.db.merge(obj) if merge else self.db.add(obj)
            return
        try:
            with Session(bind=self.db.get_bind()) as s:
                s.merge(obj) if merge else s.add(obj)
                s.commit()
        except OperationalError:
            log.warning("side write failed, attaching to request session", exc_info=True)
            self.db.merge(obj) if merge else self.db.add(obj)

    def _cache_put(self, key: str, task: str, value: dict) -> None:
        self._write_side(LLMCache(key=key, workspace_id=self.workspace_id, task=task, value=value,
                                  created_at=utcnow()), merge=True)

    def _record(self, task: str, usage: LLMUsage | None, error: str | None = None, cached: bool = False,
                skills: list[str] | None = None) -> None:
        self._write_side(LLMCall(
            workspace_id=self.workspace_id,
            task=task,
            model=usage.model if usage else self.client.model,
            prompt_tokens=usage.prompt_tokens if usage else 0,
            completion_tokens=usage.completion_tokens if usage else 0,
            latency_ms=usage.latency_ms if usage else 0,
            success=error is None,
            cached=cached,
            error=error[:500] if error else None,
            skills=skills or None,
        ))

    def chat_json(self, *, task, system, user, schema, context=None, temperature=None, skills=None):
        # 只缓存确定性调用；结果按会话隔离
        cacheable = temperature == 0 and self.workspace_id and self.settings.llm_cache_ttl_hours > 0
        key = self._cache_key(task, system, user, schema) if cacheable else None
        if key:
            hit = self._cache_get(key)
            if hit is not None:
                try:
                    data = schema.model_validate(hit)
                except ValidationError:
                    pass
                else:
                    self._record(task, LLMUsage(model=self.client.model), cached=True, skills=skills)
                    return data
        self._check_budget()
        try:
            data, usage = self.client.chat_json(
                task=task, system=system, user=user, schema=schema, context=context, temperature=temperature
            )
        except LLMError as e:
            self._record(task, None, e.message, skills=skills)
            raise
        self._record(task, usage, skills=skills)
        if key:
            self._cache_put(key, task, data.model_dump())
        return data

    def chat_text(self, *, task, system, user, context=None) -> tuple[str, LLMUsage]:
        self._check_budget()
        try:
            text, usage = self.client.chat_text(task=task, system=system, user=user, context=context)
        except LLMError as e:
            self._record(task, None, e.message)
            raise
        self._record(task, usage)
        return text, usage

    def transcribe_image(self, *, image: bytes, mime: str, prompt: str) -> str:
        self._check_budget()
        try:
            text, usage = self.client.transcribe_image(image=image, mime=mime, prompt=prompt)
        except LLMError as e:
            self._record("transcribe", None, e.message)
            raise
        self._record("transcribe", usage)
        return text

    def chat_tools(self, *, task: str, messages: list[dict], tools: list[dict], context: dict | None = None) -> dict:
        self._check_budget()
        try:
            out, usage = self.client.chat_tools(task=task, messages=messages, tools=tools, context=context)
        except LLMError as e:
            self._record(task, None, e.message)
            raise
        self._record(task, usage)
        return out
