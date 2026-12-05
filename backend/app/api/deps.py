"""路由层共用依赖：数据库会话、当前会话鉴权、模型客户端、限流、管理员校验。"""

from datetime import datetime, timezone
from functools import lru_cache

from fastapi import Depends, Header, Request
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.errors import Forbidden, RateLimited, Unauthorized
from app.core.ratelimit import SlidingWindowLimiter
from app.core.security import constant_time_equals, hash_token
from app.db.models import Workspace, utcnow
from app.db.session import get_db
from app.llm.client import LLMClient, build_client
from app.services.usage import TrackedLLM


def as_utc(dt: datetime) -> datetime:
    """SQLite 读回的时间不带时区，统一按 UTC 处理。"""
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


@lru_cache
def _default_client() -> LLMClient:
    return build_client(get_settings())


def get_llm_client() -> LLMClient:
    return _default_client()


@lru_cache
def get_limiter() -> SlidingWindowLimiter:
    return SlidingWindowLimiter(get_settings().rate_limit_per_minute)


def client_ip(request: Request) -> str:
    """限流和会话记录用的客户端地址。

    只有配置了可信代理层数时才读 X-Forwarded-For：每层代理会把它看到的对端地址追加到末尾，
    所以从右数第 N 个才是真实客户端；更靠左的部分是客户端自己写的，取它会让限流被轻易绕过。
    """
    hops = get_settings().trusted_proxy_hops
    fwd = request.headers.get("x-forwarded-for") if hops > 0 else None
    if fwd:
        parts = [p.strip() for p in fwd.split(",") if p.strip()]
        if len(parts) >= hops:
            return parts[-hops]
    return request.client.host if request.client else "unknown"


def current_workspace(
    authorization: str | None = Header(None, description="Bearer <token>"),
    db: Session = Depends(get_db),
) -> Workspace:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise Unauthorized("缺少会话令牌，请先调用 POST /sessions 创建会话")
    token = authorization.split(" ", 1)[1].strip()
    ws = db.query(Workspace).filter(Workspace.token_hash == hash_token(token)).one_or_none()
    if not ws:
        raise Unauthorized("会话令牌无效")
    if as_utc(ws.expires_at) < utcnow():
        raise Unauthorized("会话已过期，数据已按隐私政策删除，请重新开始")
    ws.last_seen_at = utcnow()
    db.commit()
    return ws


def rate_limited(request: Request, limiter: SlidingWindowLimiter = Depends(get_limiter)) -> None:
    ok, retry_after = limiter.allow(client_ip(request))
    if not ok:
        raise RateLimited(f"请求过于频繁，请 {int(retry_after) + 1} 秒后重试")


def tracked_llm(
    ws: Workspace = Depends(current_workspace),
    db: Session = Depends(get_db),
    client: LLMClient = Depends(get_llm_client),
    settings: Settings = Depends(get_settings),
) -> TrackedLLM:
    return TrackedLLM(client, db, ws.id, settings)


def require_admin(
    x_admin_key: str | None = Header(None), settings: Settings = Depends(get_settings)
) -> None:
    if not settings.admin_key:
        raise Forbidden("管理接口未启用（未配置 CP_ADMIN_KEY）")
    if not x_admin_key or not constant_time_equals(x_admin_key, settings.admin_key):
        raise Forbidden("管理密钥错误")


def get_tool_factory():
    """返回 settings -> ToolRegistry 的工厂。测试里覆盖它以注入假工具。"""
    from app.agent.tools import build_registry

    return build_registry


def get_github_client(settings: Settings = Depends(get_settings)):
    from app.agent.tools.github import GitHubClient

    return GitHubClient(settings)
