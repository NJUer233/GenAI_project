"""组员模块接入点。

小组分工里 B / C / E 各自交付可调用的 Python 函数（match.py / questions.py / feedback.py）。
在配置里填 "模块路径:函数名" 即可替换内置实现，函数签名与返回结构见 docs/module_contract.md。
返回值会经过与内置实现相同的 schema 校验和证据校验，接入不需要改后端代码。
"""

import importlib
from collections.abc import Callable
from functools import lru_cache

from app.core.errors import AppError


@lru_cache
def load_callable(spec: str) -> Callable | None:
    if not spec:
        return None
    if ":" not in spec:
        raise AppError(f"外部模块配置格式应为 'module.path:function'，当前为 {spec!r}", status_code=500)
    mod_name, fn_name = spec.split(":", 1)
    fn = getattr(importlib.import_module(mod_name), fn_name, None)
    if not callable(fn):
        raise AppError(f"外部模块 {spec} 不可调用", status_code=500)
    return fn
