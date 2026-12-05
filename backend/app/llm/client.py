"""模型调用层。

LLMClient 定义统一接口；OpenAICompatClient 对接任何 OpenAI 兼容服务（DashScope / vLLM / 自建网关）；
MockLLMClient（见 mock.py）离线返回确定性结果。业务代码只依赖接口。
"""

import base64
import json
import logging
import re
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import TypeVar

from openai import AuthenticationError, BadRequestError
from pydantic import BaseModel, ValidationError

from app.core.config import Settings
from app.core.errors import LLMError, UnsupportedInput

T = TypeVar("T", bound=BaseModel)
log = logging.getLogger(__name__)


@dataclass
class LLMUsage:
    model: str
    prompt_tokens: int = 0
    completion_tokens: int = 0
    latency_ms: int = 0

    def add(self, other: "LLMUsage") -> None:
        self.prompt_tokens += other.prompt_tokens
        self.completion_tokens += other.completion_tokens
        self.latency_ms += other.latency_ms


def _err_msg(e: Exception) -> str:
    return f"{type(e).__name__}: {str(e)[:200]}"


_THINK = re.compile(r"<think>.*?</think>", re.S)
_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$", re.M)


def extract_json(text: str) -> dict:
    """从模型输出里取出 JSON 对象：去掉思考段与代码块围栏，截取最外层花括号。"""
    t = _THINK.sub("", text).strip()
    t = _FENCE.sub("", t).strip()
    start, end = t.find("{"), t.rfind("}")
    if start == -1 or end <= start:
        raise ValueError("输出中没有 JSON 对象")
    return json.loads(t[start : end + 1])


class LLMClient(ABC):
    model: str

    @abstractmethod
    def chat_json(
        self, *, task: str, system: str, user: str, schema: type[T], context: dict | None = None,
        temperature: float | None = None,
    ) -> tuple[T, LLMUsage]: ...

    @abstractmethod
    def chat_text(
        self, *, task: str, system: str | None, user: str, context: dict | None = None
    ) -> tuple[str, LLMUsage]: ...

    @abstractmethod
    def transcribe_image(self, *, image: bytes, mime: str, prompt: str) -> tuple[str, LLMUsage]: ...

    @abstractmethod
    def chat_tools(
        self, *, task: str, messages: list[dict], tools: list[dict], context: dict | None = None
    ) -> tuple[dict, LLMUsage]:
        """一轮函数调用。返回 {"content": str, "tool_calls": [{"id", "name", "arguments"(JSON 字符串)}]}。"""


class OpenAICompatClient(LLMClient):
    def __init__(self, settings: Settings):
        from openai import OpenAI

        import httpx

        if not settings.llm_api_key:
            raise LLMError("未配置模型 API Key（CP_LLM_API_KEY）", status_code=500)
        self.s = settings
        self.model = settings.llm_model
        self.vision_model = settings.llm_vision_model
        self._json_mode = settings.llm_json_mode
        self._client = OpenAI(
            base_url=settings.llm_base_url,
            api_key=settings.llm_api_key,
            timeout=settings.llm_timeout_s,
            max_retries=settings.llm_max_retries,
            http_client=httpx.Client(proxy=settings.outbound_proxy or None, timeout=settings.llm_timeout_s),
        )

    def _create(
        self, messages: list[dict], *, json_mode: bool, temperature: float | None, model: str | None = None,
        tools: list[dict] | None = None,
    ):
        kwargs: dict = {
            "model": model or self.model,
            "messages": messages,
            "temperature": self.s.llm_temperature if temperature is None else temperature,
        }
        if tools:
            kwargs["tools"] = tools
            kwargs["tool_choice"] = "auto"
        use_json = json_mode and self._json_mode
        if use_json:
            kwargs["response_format"] = {"type": "json_object"}
        if self.s.llm_thinking_param == "enable_thinking":
            kwargs["extra_body"] = {"enable_thinking": False}
        elif self.s.llm_thinking_param == "chat_template_kwargs":
            kwargs["extra_body"] = {"chat_template_kwargs": {"enable_thinking": False}}
        t0 = time.perf_counter()
        try:
            resp = self._client.chat.completions.create(**kwargs)
        except BadRequestError as e:
            # 部分模型不支持 response_format / enable_thinking：去掉这些参数重试一次，并记住不再发送
            if not (use_json or "extra_body" in kwargs):
                raise LLMError(f"模型服务拒绝请求：{_err_msg(e)}") from e
            log.warning("llm bad request, retrying without optional params: %s", _err_msg(e))
            self._json_mode = False
            kwargs.pop("response_format", None)
            kwargs.pop("extra_body", None)
            try:
                resp = self._client.chat.completions.create(**kwargs)
            except Exception as e2:
                raise LLMError(f"模型服务调用失败：{_err_msg(e2)}") from e2
        except AuthenticationError as e:
            raise LLMError("模型服务鉴权失败，请检查 CP_LLM_API_KEY", status_code=500) from e
        except Exception as e:  # openai 已按 max_retries 重试过连接错误 / 429 / 5xx
            log.exception("llm request failed")
            raise LLMError(f"模型服务调用失败：{_err_msg(e)}") from e
        usage = LLMUsage(
            model=kwargs["model"],
            prompt_tokens=getattr(resp.usage, "prompt_tokens", 0) or 0,
            completion_tokens=getattr(resp.usage, "completion_tokens", 0) or 0,
            latency_ms=int((time.perf_counter() - t0) * 1000),
        )
        return resp.choices[0].message, usage

    def chat_json(self, *, task, system, user, schema, context=None, temperature=None):
        messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
        total = LLMUsage(model=self.model)
        last_err: Exception | None = None
        # 第一次失败后，把错误反馈给模型让它自我修正一次
        for attempt in range(2):
            msg, usage = self._create(messages, json_mode=True, temperature=temperature)
            content = msg.content or ""
            total.add(usage)
            try:
                return schema.model_validate(extract_json(content)), total
            except (ValueError, ValidationError) as e:
                last_err = e
                log.warning("llm json invalid", extra={"extra_fields": {"task": task, "attempt": attempt}})
                messages += [
                    {"role": "assistant", "content": content[:4000]},
                    {"role": "user", "content": f"上面的输出不符合要求：{str(e)[:800]}\n请重新输出完整、合法的 JSON 对象。"},
                ]
        raise LLMError(f"模型输出格式错误（{task}）：{str(last_err)[:200]}")

    def chat_text(self, *, task, system, user, context=None):
        messages = ([{"role": "system", "content": system}] if system else []) + [{"role": "user", "content": user}]
        msg, usage = self._create(messages, json_mode=False, temperature=None)
        return _THINK.sub("", msg.content or "").strip(), usage

    def transcribe_image(self, *, image, mime, prompt):
        if not self.vision_model:
            raise UnsupportedInput("当前未配置视觉模型（CP_LLM_VISION_MODEL），暂不支持图片，请上传 PDF / Word 或直接粘贴文本")
        b64 = base64.b64encode(image).decode()
        messages = [
            {
                "role": "user",
                "content": [
                    {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}},
                    {"type": "text", "text": prompt},
                ],
            }
        ]
        msg, usage = self._create(messages, json_mode=False, temperature=0.0, model=self.vision_model)
        return _THINK.sub("", msg.content or "").strip(), usage

    def chat_tools(self, *, task, messages, tools, context=None):
        msg, usage = self._create(messages, json_mode=False, temperature=0.2, tools=tools)
        calls = [
            {"id": tc.id, "name": tc.function.name, "arguments": tc.function.arguments or "{}"}
            for tc in (msg.tool_calls or [])
        ]
        return {"content": _THINK.sub("", msg.content or "").strip(), "tool_calls": calls}, usage


def build_client(settings: Settings) -> LLMClient:
    if settings.llm_provider == "mock":
        from app.llm.mock import MockLLMClient

        return MockLLMClient()
    return OpenAICompatClient(settings)
