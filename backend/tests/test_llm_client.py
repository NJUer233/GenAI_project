from types import SimpleNamespace

import httpx
import pytest
from openai import BadRequestError

from app.core.config import Settings
from app.core.errors import LLMError, UnsupportedInput
from app.llm.client import OpenAICompatClient
from app.schemas.domain import ResumeProfile


def _resp(content: str):
    return SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content=content))],
        usage=SimpleNamespace(prompt_tokens=10, completion_tokens=5),
    )


def _bad_request():
    req = httpx.Request("POST", "https://api.siliconflow.cn/v1/chat/completions")
    return BadRequestError("unsupported param", response=httpx.Response(400, request=req), body=None)


def _client(**kw) -> OpenAICompatClient:
    return OpenAICompatClient(Settings(llm_provider="openai", llm_api_key="sk-test", **kw))


def test_defaults_point_to_siliconflow():
    s = Settings(_env_file=None)
    assert s.llm_base_url == "https://api.siliconflow.cn/v1"
    assert s.llm_model == "deepseek-ai/DeepSeek-V4.1-Flash"


def test_missing_key_is_clear_error():
    with pytest.raises(LLMError, match="API Key"):
        OpenAICompatClient(Settings(llm_provider="openai", llm_api_key=""))


def test_request_params_and_fallback_on_bad_request(monkeypatch):
    c = _client()
    calls = []

    def fake_create(**kwargs):
        calls.append(kwargs)
        if len(calls) == 1:
            raise _bad_request()
        return _resp('{"summary": "ok"}')

    monkeypatch.setattr(c._client.chat.completions, "create", fake_create)
    profile, usage = c.chat_json(task="parse_resume", system="s", user="u", schema=ResumeProfile)
    assert profile.summary == "ok"
    assert calls[0]["model"] == "deepseek-ai/DeepSeek-V4.1-Flash"
    assert calls[0]["response_format"] == {"type": "json_object"}
    assert calls[0]["extra_body"] == {"enable_thinking": False}
    assert "response_format" not in calls[1] and "extra_body" not in calls[1]
    # 降级后记住，不再发送 response_format
    c.chat_json(task="parse_resume", system="s", user="u", schema=ResumeProfile)
    assert "response_format" not in calls[2]


def test_image_without_vision_model():
    with pytest.raises(UnsupportedInput):
        _client().transcribe_image(image=b"x", mime="image/png", prompt="p")
