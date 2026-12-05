from app.agent.tools.base import Tool, ToolCallRecord, ToolError, ToolRegistry
from app.agent.tools.github import GitHubClient, github_tools
from app.agent.tools.mcp import mcp_tools
from app.agent.tools.skills import load_skills, skill_tools
from app.agent.tools.web import web_tools
from app.core.config import Settings

__all__ = ["Tool", "ToolCallRecord", "ToolError", "ToolRegistry", "build_registry"]


def build_registry(settings: Settings) -> ToolRegistry:
    reg = ToolRegistry(cache_ttl_s=settings.tool_cache_ttl_s)
    for tool in (
        github_tools(GitHubClient(settings))
        + web_tools(settings)
        + skill_tools(load_skills(settings.skills_dir or None))
        + mcp_tools(settings.mcp_servers)
    ):
        reg.add(tool)
    return reg
