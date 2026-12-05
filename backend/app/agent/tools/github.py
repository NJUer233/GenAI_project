"""GitHub 工具：搜索开源仓库、读取仓库详情与 README。

所有展示给用户的仓库信息（星数、语言、更新时间）都来自这里的 API 结果，而不是模型的记忆。
"""

import base64
import re
from datetime import datetime, timezone

import httpx

from app.agent.tools.base import Tool, ToolError
from app.core.config import Settings

_REPO_RE = re.compile(r"^[\w.-]+/[\w.-]+$")
_URL_RE = re.compile(r"github\.com/([\w.-]+/[\w.-]+?)(?:\.git)?(?:/|$)")


def parse_repo(ref: str) -> str:
    """接受 owner/repo 或 GitHub 链接，返回 owner/repo。"""
    ref = ref.strip()
    m = _URL_RE.search(ref)
    full = m.group(1) if m else ref
    if not _REPO_RE.match(full):
        raise ToolError(f"无法识别的仓库：{ref}（应为 owner/repo 或 GitHub 链接）")
    return full


def _summary(r: dict) -> dict:
    return {
        "full_name": r["full_name"],
        "url": r["html_url"],
        "description": (r.get("description") or "")[:300],
        "stars": r.get("stargazers_count", 0),
        "forks": r.get("forks_count", 0),
        "language": r.get("language"),
        "topics": r.get("topics", [])[:8],
        "license": (r.get("license") or {}).get("spdx_id"),
        "pushed_at": r.get("pushed_at"),
        "archived": r.get("archived", False),
    }


class GitHubClient:
    def __init__(self, settings: Settings):
        headers = {"Accept": "application/vnd.github+json", "User-Agent": "CareerPilot",
                   "X-GitHub-Api-Version": "2022-11-28"}
        if settings.github_token:
            headers["Authorization"] = f"Bearer {settings.github_token}"
        self._http = httpx.Client(
            base_url="https://api.github.com", headers=headers, timeout=15.0,
            proxy=settings.outbound_proxy or None,
        )

    def _get(self, path: str, **kw) -> httpx.Response:
        try:
            resp = self._http.get(path, **kw)
        except httpx.HTTPError as e:
            raise ToolError(f"GitHub 请求失败：{type(e).__name__}") from e
        if resp.status_code in (403, 429) and resp.headers.get("x-ratelimit-remaining") == "0":
            raise ToolError("GitHub 接口频率受限，请稍后再试或减少搜索次数")
        if resp.status_code == 404:
            raise ToolError("仓库不存在或不可访问")
        if resp.status_code >= 400:
            raise ToolError(f"GitHub 返回 {resp.status_code}")
        return resp

    def search_repositories(self, query: str, language: str | None = None, min_stars: int = 30,
                            limit: int = 6) -> dict:
        q = f"{query} stars:>={min_stars} archived:false"
        if language:
            q += f" language:{language}"
        data = self._get("/search/repositories", params={"q": q, "per_page": min(limit, 10)}).json()
        return {"query": q, "total_count": data.get("total_count", 0),
                "items": [_summary(r) for r in data.get("items", [])[:limit]]}

    def get_repository(self, ref: str, readme_chars: int = 6000) -> dict:
        full = parse_repo(ref)
        info = _summary(self._get(f"/repos/{full}").json())
        try:
            langs = self._get(f"/repos/{full}/languages").json()
            total = sum(langs.values()) or 1
            info["languages"] = {k: round(v / total, 3) for k, v in list(langs.items())[:8]}
        except ToolError:
            info["languages"] = {}
        try:
            readme = self._get(f"/repos/{full}/readme").json()
            text = base64.b64decode(readme.get("content", "")).decode("utf-8", errors="replace")
            info["readme"] = text[:readme_chars]
            info["readme_truncated"] = len(text) > readme_chars
        except ToolError:
            info["readme"] = ""
            info["readme_truncated"] = False
        try:
            commits = self._get(f"/repos/{full}/commits", params={"per_page": 30}).json()
            info["recent_commits"] = len(commits)
            if commits:
                info["first_commit_in_page"] = commits[-1]["commit"]["author"]["date"]
                info["last_commit"] = commits[0]["commit"]["author"]["date"]
        except (ToolError, KeyError, TypeError):
            info["recent_commits"] = None
        info["fetched_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
        return info


def github_tools(client: GitHubClient) -> list[Tool]:
    return [
        Tool(
            name="github_search_repositories",
            description=(
                "在 GitHub 搜索开源仓库，返回仓库名、链接、简介、星数、主要语言、最近更新时间。"
                "GitHub 要求所有关键词都匹配，所以 query 只用 2–3 个英文关键词，例如 'power bi dashboard'、"
                "'pyspark tutorial'；结果为 0 时去掉一个词或降低 min_stars 再试。"
            ),
            parameters={
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "搜索关键词"},
                    "language": {"type": "string", "description": "可选，限定主要编程语言，如 Python、Jupyter Notebook"},
                    "min_stars": {"type": "integer", "description": "最少星数，默认 30", "minimum": 0},
                },
                "required": ["query"],
            },
            func=lambda a: client.search_repositories(
                a["query"], a.get("language"), int(a.get("min_stars", 30)), limit=6
            ),
        ),
        Tool(
            name="github_get_repository",
            description="读取一个 GitHub 仓库的详情：README（截断）、语言占比、最近提交情况。用于确认仓库是否适合作为学习参考。",
            parameters={
                "type": "object",
                "properties": {"repo": {"type": "string", "description": "owner/repo 或 GitHub 链接"}},
                "required": ["repo"],
            },
            func=lambda a: client.get_repository(a["repo"], readme_chars=3000),
        ),
    ]
