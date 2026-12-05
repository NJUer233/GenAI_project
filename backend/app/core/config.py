"""应用配置。所有项均可通过环境变量或 .env 覆盖（前缀 CP_）。"""

from functools import lru_cache
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="CP_", env_file=".env", extra="ignore")

    app_name: str = "CareerPilot API"
    env: Literal["dev", "test", "prod"] = "dev"
    api_prefix: str = "/api/v1"
    cors_origins: list[str] = Field(default_factory=lambda: ["*"])

    # 数据库：默认 SQLite，换成 postgresql+psycopg://... 即可上生产
    database_url: str = "sqlite:///./careerpilot.db"

    # LLM：默认走 SiliconFlow 的 OpenAI 兼容接口；provider=mock 时完全离线运行（测试 / 演示兜底）
    llm_provider: Literal["openai", "mock"] = "openai"
    llm_base_url: str = "https://api.siliconflow.cn/v1"
    llm_api_key: str = ""
    llm_model: str = "deepseek-ai/DeepSeek-V4.1-Flash"
    # 图片转写用的视觉模型（如 SiliconFlow 上的 Qwen VL 系列）；留空则不支持图片上传
    llm_vision_model: str = ""
    llm_timeout_s: float = 120.0
    llm_max_retries: int = 2
    llm_json_mode: bool = True  # 请求 response_format=json_object；服务端不支持时自动降级
    # 关闭思考模式以降低延迟与 token。SiliconFlow 用顶层 enable_thinking，vLLM 用 chat_template_kwargs
    llm_thinking_param: Literal["enable_thinking", "chat_template_kwargs", "none"] = "enable_thinking"
    llm_temperature: float = 0.3
    llm_cache_ttl_hours: int = 72  # 确定性任务结果缓存时长，0 关闭
    # 每百万 token 价格（人民币），用于成本估算；按 SiliconFlow 控制台的实际价格填写
    llm_price_input_per_m: float = 1.0
    llm_price_output_per_m: float = 4.0

    # 会话与数据保留
    session_ttl_hours: int = 24
    redact_pii: bool = True

    # 限流与预算
    rate_limit_per_minute: int = 20  # 每 IP 每分钟可调用的 LLM 接口次数
    workspace_daily_token_budget: int = 400_000
    # 前面有几层可信反向代理（Nginx / 平台网关）。0 = 直接对外，忽略 X-Forwarded-For（客户端可伪造）；
    # N = 取 X-Forwarded-For 从右数第 N 个地址（最左边的部分由客户端自己填写，不可信）
    trusted_proxy_hops: int = 0

    # 上传限制
    max_upload_mb: int = 10
    max_text_chars: int = 30_000

    # 所有出站请求（模型、GitHub、网页抓取、搜索）使用的 HTTP 代理，如 http://star-proxy.oa.com:3128；留空直连
    outbound_proxy: str = ""

    # 网页抓取（JD 链接、Agent 的 fetch_url 工具）
    url_fetch_timeout_s: float = 10.0
    url_fetch_max_bytes: int = 2_000_000

    # Agent 工具
    github_token: str = ""  # 可选；不填时 GitHub 搜索限额为每分钟 10 次
    tavily_api_key: str = ""  # 可选；填了才启用 web_search 工具
    # 外部 MCP 服务，JSON 数组。HTTP：{"name","url","headers"}；本地进程：{"name","command","args","env"}
    mcp_servers: list[dict] = Field(default_factory=list)
    skills_dir: str = ""  # 技能指南目录，留空用 app/skills
    skills_inject: bool = True  # 出题、反馈、模拟面试等流程是否注入技能指南（评测做消融时关掉）
    tool_cache_ttl_s: int = 3600
    agent_max_steps: int = 6  # 调研阶段最多几轮模型调用
    agent_max_tool_calls: int = 14

    # 后台任务：inline=true 时在请求内同步执行（测试用）
    jobs_inline: bool = False
    jobs_max_workers: int = 4

    # 管理 / 评测接口的密钥；为空则这些接口关闭
    admin_key: str = ""

    # 组员模块接入：填 "包.模块:函数"，留空用内置实现
    external_match_fn: str = ""
    external_questions_fn: str = ""
    external_feedback_fn: str = ""


@lru_cache
def get_settings() -> Settings:
    return Settings()
