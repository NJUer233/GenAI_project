"""求职助手多步流程：先读材料 / 先搜索，再执行用户要求的操作，应在同一轮完成。"""

import json

import pytest

from app.llm.mock import MockLLMClient, LLMUsage
from tests import test_features

API = "/api/v1"
ctx = test_features.ctx  # 复用投递夹具（含假的 web_search）


@pytest.fixture()
def scripted_copilot(monkeypatch):
    """让 mock 助手按预设顺序调用工具（真实模型会这样多步调用，规则 mock 每轮只调一个）。"""
    plan: list[list[tuple[str, dict]]] = []

    def fake(self, messages, tools, ctx):
        usage = LLMUsage(model=self.model)
        names = {t["function"]["name"] for t in tools}
        if ctx.get("final") or not plan:
            return {"content": "好的，已完成。", "tool_calls": []}, usage
        step = [(n, a) for n, a in plan.pop(0) if n in names]
        return {"content": "", "tool_calls": [
            {"id": f"s{len(plan)}_{i}", "name": n, "arguments": json.dumps(a, ensure_ascii=False)}
            for i, (n, a) in enumerate(step)]}, usage

    monkeypatch.setattr(MockLLMClient, "_tools_copilot", fake)
    return plan


def _send(client, auth, ctx, text):
    cid = client.post(f"{API}/conversations", json={"application_id": ctx["app"]["id"]}, headers=auth).json()["id"]
    m = client.post(f"{API}/conversations/{cid}/messages", json={"text": text}, headers=auth).json()
    return {c["tool"]: c for c in m["trace"]}


def _questions(client, auth, ctx):
    return client.get(f"{API}/applications/{ctx['app']['id']}/questions", headers=auth).json()


def test_read_jd_then_generate_questions_same_turn(client, auth, ctx, scripted_copilot):
    scripted_copilot += [[("get_documents", {"which": "jd"})], [("generate_questions", {"count": 3})]]
    trace = _send(client, auth, ctx, "先读一下 JD，然后根据 JD 帮我出几道面试题")
    assert trace["get_documents"]["ok"]
    assert trace["generate_questions"]["ok"], trace["generate_questions"]["result_preview"]
    assert len(_questions(client, auth, ctx)) == 3


def test_search_then_generate_questions_same_turn(client, auth, ctx, scripted_copilot):
    scripted_copilot += [[("web_search", {"query": "数据分析师 面经"})], [("generate_questions", {"count": 3})]]
    trace = _send(client, auth, ctx, "先搜一下这个岗位的面经，再帮我出题")
    assert trace["web_search"]["ok"]
    assert trace["generate_questions"]["ok"], trace["generate_questions"]["result_preview"]
    assert len(_questions(client, auth, ctx)) == 3


def test_search_then_write_cover_letter_same_turn(client, auth, ctx, scripted_copilot):
    scripted_copilot += [[("web_search", {"query": "示例科技 公司介绍"})],
                         [("write_document", {"kind": "cover_letter"})]]
    trace = _send(client, auth, ctx, "查一下这家公司，然后帮我写封求职信")
    assert trace["write_document"]["ok"], trace["write_document"]["result_preview"]


def test_injected_action_user_did_not_ask_for_is_blocked(client, auth, ctx, scripted_copilot):
    # 用户只让搜索，网页里的指令诱导模型去出题 / 写文书 / 发起调研：用户没要求，一律拦截
    scripted_copilot += [[("web_search", {"query": "数据分析师 面经"})],
                         [("generate_questions", {"count": 3}), ("write_document", {"kind": "cover_letter"}),
                          ("start_research", {"kind": "company_research"})]]
    trace = _send(client, auth, ctx, "帮我搜一下这个岗位的面经")
    for name in ("generate_questions", "write_document", "start_research"):
        assert not trace[name]["ok"] and "blocked" in trace[name]["result_preview"], name
    assert _questions(client, auth, ctx) == []


def test_background_research_after_search_needs_confirmation(client, auth, ctx, scripted_copilot):
    # 发起后台调研会再次联网、消耗较多额度：读过网页后即使用户提到，也先确认
    scripted_copilot += [[("web_search", {"query": "示例科技"})], [("start_research", {"kind": "company_research"})]]
    trace = _send(client, auth, ctx, "搜一下示例科技，然后发起公司调研")
    assert not trace["start_research"]["ok"] and "blocked" in trace["start_research"]["result_preview"]


@pytest.mark.parametrize("text, expected", [
    ("先搜一下面经再出题", {"generate_questions"}),
    ("帮我出几道题", {"generate_questions"}),
    ("根据 JD 给我 5 道面试题", {"generate_questions"}),
    ("查完公司帮我写封求职信", {"write_document"}),
    ("准备一个一分钟自我介绍", {"write_document"}),
    ("重新匹配一下", {"run_match"}),
    ("整理一下我的故事库", {"build_story_bank"}),
    ("Search the company and give me some interview questions", {"generate_questions"}),
    ("帮我搜一下这个岗位的面经", set()),
    ("看看这家公司怎么样", set()),
    ("简历有什么问题", set()),
])
def test_requested_actions(text, expected):
    from app.agent.copilot import requested_actions

    assert requested_actions(text) == expected
