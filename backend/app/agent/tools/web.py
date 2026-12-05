"""网页工具：通用网页搜索（Tavily，可选）与网页正文抓取。"""

import httpx

from app.agent.tools.base import Tool, ToolError
from app.core.config import Settings
from app.core.errors import UnsupportedInput
from app.services.jd_fetch import fetch_page_text


def tavily_search(settings: Settings, query: str, max_results: int = 5) -> dict:
    try:
        resp = httpx.post(
            "https://api.tavily.com/search",
            json={"api_key": settings.tavily_api_key, "query": query, "max_results": max_results,
                  "search_depth": "basic"},
            timeout=20.0,
            proxy=settings.outbound_proxy or None,
        )
    except httpx.HTTPError as e:
        raise ToolError(f"搜索请求失败：{type(e).__name__}") from e
    if resp.status_code >= 400:
        raise ToolError(f"搜索服务返回 {resp.status_code}")
    results = resp.json().get("results", [])
    return {"query": query, "items": [
        {"title": r.get("title", ""), "url": r.get("url", ""), "snippet": (r.get("content") or "")[:400]}
        for r in results
    ]}


def fetch_url(settings: Settings, url: str, max_chars: int = 4000) -> dict:
    try:
        text = fetch_page_text(url, settings, min_chars=1)
    except UnsupportedInput as e:
        raise ToolError(e.message) from e
    return {"url": url, "text": text[:max_chars], "truncated": len(text) > max_chars}


def web_tools(settings: Settings) -> list[Tool]:
    tools = [
        Tool(
            name="fetch_url",
            description="抓取一个公开网页的正文文本（截断到 4000 字），用于阅读教程、官方文档或项目说明。",
            parameters={"type": "object", "properties": {"url": {"type": "string"}}, "required": ["url"]},
            func=lambda a: fetch_url(settings, a["url"]),
        )
    ]
    if settings.tavily_api_key:
        tools.append(
            Tool(
                name="web_search",
                description="通用网页搜索，返回标题、链接和摘要。适合查找官方文档、权威教程、课程。",
                parameters={
                    "type": "object",
                    "properties": {"query": {"type": "string"}},
                    "required": ["query"],
                },
                func=lambda a: tavily_search(settings, a["query"]),
            )
        )
    return tools
