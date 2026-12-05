"""工具注册表：统一描述内置工具、技能指南与 MCP 工具，供 Agent 以函数调用方式使用。

工具函数接收参数字典、返回可 JSON 序列化的结果；出错时抛 ToolError，注册表会把错误作为
观察结果交还给模型（让它换个方式重试），而不是中断整个任务。
"""

import json
import re
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any


class ToolError(Exception):
    pass


@dataclass
class Tool:
    name: str
    description: str
    parameters: dict
    func: Callable[[dict], Any]
    source: str = "builtin"  # builtin | skill | internal | mcp:<server>
    cacheable: bool = True
    side_effect: bool = False  # 会写入用户数据或发起后台任务
    # 只新增记录（新一批题目、新文书、新版本报告），不删除 / 覆盖已有数据、不发起联网任务。
    # 读过用户自己的材料（JD 原文、调研结果）后仍可执行，见 runner._side_effect_block
    additive: bool = False
    # 内部工具也可能把第三方内容原样交给模型（JD 原文、网页调研结果）。
    # True 表示总是；也可以传函数，按本次参数判断（如只读简历时不算）
    external_output: bool | Callable[[dict], bool] = False

    @property
    def untrusted(self) -> bool:
        """结果来自外部（网页、GitHub、MCP），可能夹带针对模型的指令。"""
        return self.source == "builtin" or self.source.startswith("mcp:")

    def returns_external(self, arguments: dict) -> bool:
        """本次调用的结果是否含第三方内容：决定是否暂停写操作、是否带进对话历史。"""
        if self.untrusted:
            return True
        if callable(self.external_output):
            return bool(self.external_output(arguments))
        return bool(self.external_output)

    def spec(self) -> dict:
        return {"type": "function", "function": {"name": self.name, "description": self.description,
                                                 "parameters": self.parameters}}


@dataclass
class ToolCallRecord:
    name: str
    arguments: dict
    ok: bool
    result: Any
    latency_ms: int
    cached: bool = False
    external: bool = False  # 结果含第三方内容（见 Tool.returns_external）


class _TTLCache:
    def __init__(self):
        self._data: dict[str, tuple[float, Any]] = {}
        self._lock = threading.Lock()

    def get(self, key: str, ttl: float) -> Any | None:
        with self._lock:
            hit = self._data.get(key)
            if hit and time.monotonic() - hit[0] < ttl:
                return hit[1]
            return None

    def set(self, key: str, value: Any) -> None:
        with self._lock:
            if len(self._data) > 2000:
                self._data.clear()
            self._data[key] = (time.monotonic(), value)

    def clear(self) -> None:
        with self._lock:
            self._data.clear()


# 进程级缓存：不同用户搜同一个关键词时复用结果，节省 GitHub / 搜索配额
TOOL_CACHE = _TTLCache()

_URL_KEYS = {"url", "html_url"}


def collect_urls(obj: Any, out: set[str]) -> set[str]:
    """递归收集工具结果里出现过的链接，作为后续"只能引用工具返回过的链接"的白名单。"""
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k in _URL_KEYS and isinstance(v, str) and v.startswith("http"):
                out.add(normalize_url(v))
            else:
                collect_urls(v, out)
    elif isinstance(obj, list):
        for v in obj:
            collect_urls(v, out)
    return out


def normalize_url(url: str) -> str:
    return url.strip().rstrip("/").split("#")[0].lower()


def safe_tool_name(name: str) -> str:
    return re.sub(r"[^a-zA-Z0-9_-]", "_", name)[:64]


@dataclass
class ToolRegistry:
    tools: dict[str, Tool] = field(default_factory=dict)
    cache_ttl_s: float = 3600

    def add(self, tool: Tool) -> None:
        self.tools[tool.name] = tool

    def specs(self) -> list[dict]:
        return [t.spec() for t in self.tools.values()]

    def describe(self) -> list[dict]:
        return [{"name": t.name, "description": t.description, "source": t.source} for t in self.tools.values()]

    def call(self, name: str, arguments: dict) -> ToolCallRecord:
        tool = self.tools.get(name)
        if not tool:
            return ToolCallRecord(name, arguments, False, {"error": f"未知工具 {name}"}, 0)
        key = f"{name}:{json.dumps(arguments, sort_keys=True, ensure_ascii=False)}"
        external = tool.returns_external(arguments)
        if tool.cacheable:
            hit = TOOL_CACHE.get(key, self.cache_ttl_s)
            if hit is not None:
                return ToolCallRecord(name, arguments, True, hit, 0, cached=True, external=external)
        t0 = time.perf_counter()
        try:
            result = tool.func(arguments)
            ok = True
        except ToolError as e:
            result, ok = {"error": str(e)}, False
        except Exception as e:  # 工具实现的意外错误同样交给模型处理
            result, ok = {"error": f"{type(e).__name__}: {str(e)[:200]}"}, False
        rec = ToolCallRecord(name, arguments, ok, result, int((time.perf_counter() - t0) * 1000),
                             external=external and ok)
        if ok and tool.cacheable:
            TOOL_CACHE.set(key, result)
        return rec
