"""MCP 适配器：把外部 MCP 服务（HTTP 或本地进程）暴露的工具接入 Agent 的工具注册表。

配置示例（CP_MCP_SERVERS，JSON 数组）：
    [{"name": "search", "url": "https://example.com/mcp", "headers": {"Authorization": "Bearer ..."}},
     {"name": "fetch", "command": "uvx", "args": ["mcp-server-fetch"]}]

每次调用新建一个会话，调用方不需要管理连接生命周期；工具列表按服务缓存 10 分钟。
Agent 在后台线程里运行，这里用 asyncio.run 把异步 SDK 包成同步调用。
"""

import asyncio
import json
import logging
import threading
import time
from contextlib import asynccontextmanager
from datetime import timedelta

from app.agent.tools.base import Tool, ToolError, safe_tool_name

log = logging.getLogger(__name__)

_LIST_TTL_S = 600
_list_cache: dict[str, tuple[float, list]] = {}
_lock = threading.Lock()


@asynccontextmanager
async def _session(server: dict):
    from mcp import ClientSession, StdioServerParameters

    timeout = float(server.get("timeout_s", 30))
    if server.get("command"):
        from mcp.client.stdio import stdio_client

        params = StdioServerParameters(command=server["command"], args=server.get("args", []),
                                       env=server.get("env"))
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write, read_timeout_seconds=timedelta(seconds=timeout)) as s:
                await s.initialize()
                yield s
    else:
        # HTTP 客户端的接口在 mcp 2.x 中有变化（requirements 已限定 <2）；按需导入，不影响本地进程方式
        from mcp.client.streamable_http import streamablehttp_client

        async with streamablehttp_client(server["url"], headers=server.get("headers"), timeout=timeout) as (
            read, write, _,
        ):
            async with ClientSession(read, write, read_timeout_seconds=timedelta(seconds=timeout)) as s:
                await s.initialize()
                yield s


async def _list_tools(server: dict) -> list:
    async with _session(server) as s:
        return (await s.list_tools()).tools


async def _call_tool(server: dict, name: str, arguments: dict):
    async with _session(server) as s:
        return await s.call_tool(name, arguments)


def _run(coro):
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)
    # 已在事件循环中（极少见）：换一个线程执行
    box: dict = {}

    def _target():
        try:
            box["v"] = asyncio.run(coro)
        except BaseException as e:  # noqa: BLE001
            box["e"] = e

    t = threading.Thread(target=_target)
    t.start()
    t.join()
    if "e" in box:
        raise box["e"]
    return box["v"]


def _result_to_json(result) -> dict:
    if getattr(result, "structuredContent", None):
        payload = result.structuredContent
    else:
        texts = [c.text for c in result.content if getattr(c, "type", "") == "text"]
        joined = "\n".join(texts)
        try:
            payload = json.loads(joined)
        except (ValueError, TypeError):
            payload = {"text": joined[:6000]}
    if result.isError:
        raise ToolError(str(payload)[:500])
    return payload if isinstance(payload, dict) else {"result": payload}


def list_server_tools(server: dict) -> list:
    key = server["name"]
    with _lock:
        hit = _list_cache.get(key)
        if hit and time.monotonic() - hit[0] < _LIST_TTL_S:
            return hit[1]
    tools = _run(_list_tools(server))
    with _lock:
        _list_cache[key] = (time.monotonic(), tools)
    return tools


def mcp_tools(servers: list[dict]) -> list[Tool]:
    out: list[Tool] = []
    for server in servers:
        name = server.get("name")
        if not name or not (server.get("url") or server.get("command")):
            log.warning("skip invalid mcp server config: %s", server)
            continue
        allow = set(server.get("tools") or [])  # 可选：只启用部分工具
        try:
            remote_tools = list_server_tools(server)
        except Exception as e:  # 某个 MCP 服务不可用时不影响其他工具
            log.warning("mcp server %s unavailable: %s", name, e)
            continue
        for t in remote_tools:
            if allow and t.name not in allow:
                continue

            def _call(args: dict, _srv=server, _tool=t.name) -> dict:
                try:
                    return _result_to_json(_run(_call_tool(_srv, _tool, args)))
                except ToolError:
                    raise
                except Exception as e:
                    raise ToolError(f"MCP 调用失败：{type(e).__name__}: {str(e)[:200]}") from e

            out.append(
                Tool(
                    name=safe_tool_name(f"mcp__{name}__{t.name}"),
                    description=f"[MCP:{name}] {t.description or t.name}"[:1000],
                    parameters=t.inputSchema or {"type": "object", "properties": {}},
                    func=_call,
                    source=f"mcp:{name}",
                    cacheable=bool(server.get("cacheable", False)),
                )
            )
    return out


def clear_cache() -> None:
    with _lock:
        _list_cache.clear()
