"""测试用的本地 MCP 服务（stdio）。"""

from mcp.server.fastmcp import FastMCP

mcp = FastMCP("demo")


@mcp.tool()
def search_courses(topic: str) -> dict:
    """按主题搜索公开课程。"""
    return {"items": [{"title": f"{topic} 入门课", "url": f"https://courses.example.org/{topic}"}]}


@mcp.tool()
def always_fail(reason: str) -> str:
    """总是失败，用来测试错误处理。"""
    raise ValueError(reason)


if __name__ == "__main__":
    mcp.run()
