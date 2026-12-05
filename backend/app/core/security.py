"""匿名会话令牌：明文只在创建时返回一次，库里只存 SHA-256。"""

import hashlib
import hmac
import secrets


def new_token() -> str:
    return "cp_" + secrets.token_urlsafe(32)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def constant_time_equals(a: str, b: str) -> bool:
    return hmac.compare_digest(a.encode(), b.encode())
