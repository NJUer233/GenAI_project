from datetime import timedelta

import pytest

from app.agent.tools import ToolRegistry
from app.agent.tools.base import TOOL_CACHE, Tool
from app.api.deps import get_tool_factory
from app.db.models import utcnow
from app.samples import SAMPLE_ANSWER, SAMPLE_JD, SAMPLE_RESUME

API = "/api/v1"

SEARCH_ITEMS = [
    {"title": "示例科技公司介绍", "url": "https://www.example-tech.com/about", "snippet": "主营数据服务"},
    {"title": "示例科技数据分析师面经", "url": "https://www.nowcoder.com/discuss/123", "snippet": "两轮技术面"},
]


def fake_registry(settings):
    reg = ToolRegistry(cache_ttl_s=0)
    reg.add(Tool(name="web_search", description="search",
                 parameters={"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]},
                 func=lambda a: {"query": a["query"], "items": SEARCH_ITEMS}, cacheable=False))
    reg.add(Tool(name="github_search_repositories", description="gh",
                 parameters={"type": "object", "properties": {"query": {"type": "string"}}},
                 func=lambda a: {"items": [{"full_name": "a/b", "url": "https://github.com/a/b", "stars": 10}]},
                 cacheable=False))
    return reg


@pytest.fixture()
def ctx(client, auth):
    client.app.dependency_overrides[get_tool_factory] = lambda: fake_registry
    TOOL_CACHE.clear()
    resume = client.post(f"{API}/documents/text", json={"kind": "resume", "text": SAMPLE_RESUME}, headers=auth).json()
    jd = client.post(f"{API}/documents/text", json={"kind": "jd", "text": SAMPLE_JD}, headers=auth).json()
    app = client.post(f"{API}/applications", json={"resume_id": resume["id"], "jd_id": jd["id"],
                                                   "status": "preparing"}, headers=auth).json()
    return {"resume": resume, "jd": jd, "app": app}


# ---------------- 投递跟踪 / 仪表盘 ----------------


def test_tracker_status_flow_and_timeline(client, auth, ctx):
    aid = ctx["app"]["id"]
    soon = (utcnow() + timedelta(days=2)).isoformat()
    r = client.patch(f"{API}/applications/{aid}", json={"status": "applied", "interview_at": soon, "priority": 1},
                     headers=auth)
    assert r.status_code == 200 and r.json()["status"] == "applied"
    # offer 之后不能回到 preparing
    client.patch(f"{API}/applications/{aid}", json={"status": "offer"}, headers=auth)
    assert client.patch(f"{API}/applications/{aid}", json={"status": "preparing"}, headers=auth).status_code == 422
    client.post(f"{API}/applications/{aid}/events", json={"message": "HR 电话沟通"}, headers=auth)
    events = client.get(f"{API}/applications/{aid}/events", headers=auth).json()
    kinds = [e["kind"] for e in events]
    assert kinds.count("status") == 3 and "note" in kinds


def test_dashboard_next_actions(client, auth, ctx):
    aid = ctx["app"]["id"]
    soon = (utcnow() + timedelta(days=3)).isoformat()
    client.patch(f"{API}/applications/{aid}", json={"interview_at": soon}, headers=auth)
    d = client.get(f"{API}/dashboard", headers=auth).json()
    kinds = {a["kind"] for a in d["next_actions"]}
    assert {"match", "mock_interview", "company_research"} <= kinds
    assert d["upcoming"][0]["kind"] == "interview"

    client.post(f"{API}/applications/{aid}/match", headers=auth)
    d = client.get(f"{API}/dashboard", headers=auth).json()
    kinds = {a["kind"] for a in d["next_actions"]}
    assert "match" not in kinds and "questions" in kinds
    assert d["common_gaps"] and d["pipeline"][0]["match_score"] is not None


# ---------------- 简历体检 ----------------


def test_resume_health(client, auth, ctx):
    r = client.post(f"{API}/documents/{ctx['resume']['id']}/health", json={"jd_id": ctx["jd"]["id"]}, headers=auth)
    assert r.status_code == 200, r.text
    h = r.json()
    assert 0 <= h["score"] <= 100
    assert set(h["sub_scores"]) == {"structure", "length", "quantification", "wording", "keywords"}
    assert h["stats"]["contact_found"] is True  # 联系方式已脱敏，但体检能识别出原本有
    assert "spark" in [k.lower() for k in h["keyword_coverage"]["missing"]]
    assert any(i["source"] == "llm" for i in h["issues"])
    assert client.post(f"{API}/documents/{ctx['jd']['id']}/health", json={}, headers=auth).status_code == 422


def test_health_rules_detect_weak_bullets():
    from app.services.health import rule_check

    text = "教育背景\n某大学\n实习经历\n负责公司的数据分析工作和日常报表的整理与输出\n参与项目会议并协助完成相关的文档撰写工作\n技能\nPython"
    base, issues, stats, _ = rule_check(text, None, "zh", contact_found=False, jd=None)
    assert sum(s.weak_opening for s in stats) == 2
    cats = {i.category for i in issues}
    assert {"wording", "quantification", "format"} <= cats
    assert "projects" in base["sections_missing"]


# ---------------- 故事库 ----------------


def test_story_bank(client, auth, ctx):
    rid = ctx["resume"]["id"]
    r = client.post(f"{API}/documents/{rid}/stories", json={}, headers=auth)
    assert r.status_code == 201, r.text
    stories = r.json()
    assert stories and all(s["payload"]["source_verified"] for s in stories)
    listing = client.get(f"{API}/documents/{rid}/stories", headers=auth).json()
    assert "conflict" in listing["coverage"]["missing_core"]

    manual = client.post(f"{API}/documents/{rid}/stories/manual", json={
        "title": "和产品经理意见冲突", "situation": "需求口径不一致", "action": "用数据说服",
        "competencies": ["conflict", "communication", "bogus"]}, headers=auth)
    assert manual.status_code == 201 and manual.json()["payload"]["competencies"] == ["conflict", "communication"]
    # 重新生成时保留手动故事
    client.post(f"{API}/documents/{rid}/stories", json={"replace": True}, headers=auth)
    listing = client.get(f"{API}/documents/{rid}/stories", headers=auth).json()
    assert any(s["source"] == "user" for s in listing["items"])
    assert "conflict" not in listing["coverage"]["missing_core"]

    client.post(f"{API}/applications/{ctx['app']['id']}/match", headers=auth)
    qs = client.post(f"{API}/applications/{ctx['app']['id']}/questions",
                     json={"count": 5, "focus_types": ["behavioral"]}, headers=auth).json()
    rec = client.get(f"{API}/questions/{qs[0]['id']}/stories", headers=auth).json()
    assert rec["recommendations"]


# ---------------- 文书 ----------------


def test_writings(client, auth, ctx):
    aid = ctx["app"]["id"]
    r = client.post(f"{API}/applications/{aid}/writings", json={"kind": "self_intro"}, headers=auth)
    assert r.status_code == 201, r.text
    w = r.json()
    assert w["params"]["duration_seconds"] == 60
    res = w["result"]
    assert res["est_speaking_seconds"] > 0 and res["placeholders"]
    # 简历里没有的"国家奖学金"被标为未核实
    assert res["unverified_facts"] == 1
    assert [f["verified"] for f in res["facts_used"]][-1] is False
    assert len(client.get(f"{API}/applications/{aid}/writings", headers=auth).json()) == 1


# ---------------- 多轮模拟面试 ----------------


def test_mock_interview_full_session(client, auth, ctx):
    aid = ctx["app"]["id"]
    r = client.post(f"{API}/applications/{aid}/interviews",
                    json={"num_questions": 2, "max_followups": 1, "persona": "pressure"}, headers=auth)
    assert r.status_code == 201, r.text
    s = r.json()
    assert len(s["plan"]) == 2 and s["turns"][0]["role"] == "interviewer"
    assert s["plan"][0]["question"] in s["turns"][0]["content"]
    sid = s["id"]

    # 简短回答 → 追问；再次简短回答 → 已用完追问次数，进入下一题
    s = client.post(f"{API}/interviews/{sid}/reply", json={"text": "我做过数据分析。"}, headers=auth).json()
    assert s["turns"][-1]["meta"]["kind"] == "follow_up" and s["current_index"] == 0
    s = client.post(f"{API}/interviews/{sid}/reply", json={"text": "主要是写 SQL。"}, headers=auth).json()
    assert s["current_index"] == 1 and s["turns"][-1]["meta"]["kind"] == "question"
    assert s["plan"][1]["question"] in s["turns"][-1]["content"]

    # 最后一题给出充分回答 → 自动结束并生成复盘
    s = client.post(f"{API}/interviews/{sid}/reply", json={"text": SAMPLE_ANSWER}, headers=auth).json()
    assert s["status"] == "finished"
    rep = s["report"]
    assert rep["answered"] == 2 and rep["questions"][0]["follow_ups"] == 1
    assert rep["questions"][0]["score"] < rep["questions"][1]["score"]
    assert rep["readiness"] in ("not_ready", "almost_ready", "ready")
    assert client.post(f"{API}/interviews/{sid}/reply", json={"text": "还有吗"}, headers=auth).status_code == 409

    events = client.get(f"{API}/applications/{aid}/events", headers=auth).json()
    assert any("模拟面试" in e["message"] for e in events)


def test_interview_finish_early(client, auth, ctx):
    aid = ctx["app"]["id"]
    sid = client.post(f"{API}/applications/{aid}/interviews", json={"num_questions": 3}, headers=auth).json()["id"]
    client.post(f"{API}/interviews/{sid}/reply", json={"text": SAMPLE_ANSWER}, headers=auth)
    s = client.post(f"{API}/interviews/{sid}/finish", headers=auth).json()
    assert s["status"] == "finished" and s["report"]["answered"] == 1


# ---------------- 公司调研 ----------------


def test_company_research(client, auth, ctx):
    aid = ctx["app"]["id"]
    r = client.post(f"{API}/applications/{aid}/company-research", json={}, headers=auth)
    assert r.status_code == 202
    job = client.get(f"{API}/jobs/{r.json()['id']}", headers=auth).json()
    # 示例 JD 没写公司名 → 明确报错
    assert job["status"] == "failed" and "company" in job["error"]

    r = client.post(f"{API}/applications/{aid}/company-research", json={"company": "示例科技"}, headers=auth)
    job = client.get(f"{API}/jobs/{r.json()['id']}", headers=auth).json()
    assert job["status"] == "succeeded", job["error"]
    brief = job["result"]
    assert brief["dropped_links"] == 1  # 编造的新闻链接被丢弃
    assert all(n["url"] != "https://fake.example.com/news" for n in brief["recent_news"])
    assert {s["url"] for s in brief["sources"]} == {i["url"] for i in SEARCH_ITEMS}
    skills = {m["skill"]: m for m in brief["market_skills"]}
    assert skills["SQL"]["in_resume"] and not skills["Spark"]["in_resume"]
    assert "Spark" in brief["resume_gaps_from_market"]
    assert any(e.get("tool") == "web_search" for e in job["events"])


def test_company_research_requires_search(client, auth, ctx):
    client.app.dependency_overrides[get_tool_factory] = lambda: (lambda s: ToolRegistry())
    r = client.post(f"{API}/applications/{ctx['app']['id']}/company-research", json={"company": "X"}, headers=auth)
    job = client.get(f"{API}/jobs/{r.json()['id']}", headers=auth).json()
    assert job["status"] == "failed" and "TAVILY" in job["error"]


# ---------------- 求职助手 ----------------


def test_copilot_uses_internal_tools(client, auth, ctx):
    aid = ctx["app"]["id"]
    conv = client.post(f"{API}/conversations", json={"application_id": aid}, headers=auth).json()
    cid = conv["id"]

    # 还没有匹配报告：工具返回业务错误，助手仍然给出回答
    m = client.post(f"{API}/conversations/{cid}/messages", json={"text": "我和这个岗位的差距在哪"}, headers=auth).json()
    assert m["trace"][0]["tool"] == "get_match_report" and not m["trace"][0]["ok"]
    assert "请先生成匹配报告" in m["trace"][0]["result_preview"]

    client.post(f"{API}/applications/{aid}/match", headers=auth)
    m = client.post(f"{API}/conversations/{cid}/messages", json={"text": "再看看匹配差距"}, headers=auth).json()
    assert m["trace"][0]["ok"] and m["content"]

    m = client.post(f"{API}/conversations/{cid}/messages", json={"text": "帮我写一封求职信"}, headers=auth).json()
    assert m["trace"][0]["tool"] == "write_document" and m["trace"][0]["ok"]
    assert len(client.get(f"{API}/applications/{aid}/writings", headers=auth).json()) == 1

    detail = client.get(f"{API}/conversations/{cid}", headers=auth).json()
    assert detail["title"].startswith("我和这个岗位") and len(detail["messages"]) == 6


def test_copilot_story_bank_never_overwrites(client, auth, ctx):
    aid = ctx["app"]["id"]
    cid = client.post(f"{API}/conversations", json={"application_id": aid}, headers=auth).json()["id"]
    m = client.post(f"{API}/conversations/{cid}/messages", json={"text": "帮我整理故事"}, headers=auth).json()
    assert m["trace"][0]["tool"] == "build_story_bank" and m["trace"][0]["ok"]
    before = client.get(f"{API}/documents/{ctx['resume']['id']}/stories", headers=auth).json()
    # 第二次不会重建，故事保持不变
    m = client.post(f"{API}/conversations/{cid}/messages", json={"text": "再整理一次故事"}, headers=auth).json()
    assert not m["trace"][0]["ok"] and "故事库页面" in m["trace"][0]["result_preview"]
    assert client.get(f"{API}/documents/{ctx['resume']['id']}/stories", headers=auth).json() == before


def test_copilot_stream_and_isolation(client, auth, ctx):
    cid = client.post(f"{API}/conversations", json={}, headers=auth).json()["id"]
    r = client.post(f"{API}/conversations/{cid}/messages", json={"text": "看看我的仪表盘", "stream": True}, headers=auth)
    assert r.status_code == 200
    assert "event: tool_call" in r.text and "event: message" in r.text and r.text.rstrip().endswith("data: {}")

    other = {"Authorization": f"Bearer {client.post(f'{API}/sessions', json={'consent': True}).json()['token']}"}
    assert client.get(f"{API}/conversations/{cid}", headers=other).status_code == 404
    assert client.post(f"{API}/conversations", json={"application_id": ctx["app"]["id"]}, headers=other).status_code == 404


def test_copilot_cannot_touch_other_workspace(client, auth, ctx):
    from app.agent.copilot import InternalTools
    from app.agent.tools.base import ToolError
    from app.db.models import Workspace

    class _DB:
        def get(self, model, key):
            return type("A", (), {"workspace_id": "someone-else"})()

    tools = InternalTools(_DB(), None, None, Workspace(id="me"), None, None, None)
    with pytest.raises(ToolError):
        tools._app({"application_id": "x"})


# ---------------- 其他 ----------------


def test_export_and_cascade_delete(client, auth, ctx):
    aid = ctx["app"]["id"]
    client.post(f"{API}/applications/{aid}/writings", json={"kind": "elevator_pitch"}, headers=auth)
    client.post(f"{API}/documents/{ctx['resume']['id']}/stories", json={}, headers=auth)
    exp = client.get(f"{API}/sessions/me/export", headers=auth)
    assert exp.status_code == 200 and "attachment" in exp.headers["content-disposition"]
    data = exp.json()
    assert "token_hash" not in data["workspace"]
    assert data["applications"][0]["writings"] and data["stories"]
    assert client.delete(f"{API}/sessions/me", headers=auth).status_code == 204


def test_llm_cache_hits(client, auth, ctx):
    aid = ctx["app"]["id"]
    client.post(f"{API}/applications/{aid}/match", headers=auth)
    client.post(f"{API}/applications/{aid}/match", headers=auth)
    usage = client.get(f"{API}/admin/usage", headers={"X-Admin-Key": "test-admin"}).json()
    match = next(t for t in usage["tasks"] if t["task"] == "match")
    assert match["calls"] == 2 and match["cached"] == 1


def test_prompt_injection_guard_in_prompts():
    from app.llm import prompts, prompts_ext

    for sys_prompt in [prompts.MATCH_SYSTEM, prompts.FEEDBACK_SYSTEM, prompts_ext.WRITING_SYSTEM,
                       prompts_ext.interviewer_system("standard", "x", "zh"), prompts_ext.copilot_system("", "zh")]:
        assert "安全规则" in sys_prompt


def test_auto_migration_adds_columns():
    from sqlalchemy import create_engine, inspect, text

    from app.db.session import init_db

    eng = create_engine("sqlite://")
    with eng.begin() as c:
        c.execute(text("CREATE TABLE applications (id VARCHAR(32) PRIMARY KEY, workspace_id VARCHAR(32), "
                       "resume_id VARCHAR(32), jd_id VARCHAR(32), title VARCHAR(255), language VARCHAR(8), created_at DATETIME)"))
        c.execute(text("INSERT INTO applications (id, title) VALUES ('a1', 'old')"))
    init_db(eng)
    cols = {c["name"] for c in inspect(eng).get_columns("applications")}
    assert {"status", "priority", "interview_at", "notes"} <= cols
    with eng.connect() as c:
        assert c.execute(text("SELECT status, priority FROM applications")).one() == ("preparing", 2)


def test_usage_record_does_not_deadlock_sqlite(tmp_path):
    """业务事务已有写入时记录用量，不能因 SQLite 写锁报 database is locked。"""
    from sqlalchemy.orm import Session

    from app.core.config import Settings
    from app.db.models import LLMCall, Workspace
    from app.db.session import init_db, make_engine
    from app.llm.client import LLMUsage
    from app.llm.mock import MockLLMClient
    from app.services.usage import TrackedLLM

    eng = make_engine(f"sqlite:///{tmp_path}/lock.db")
    init_db(eng)
    with Session(bind=eng) as db:
        db.add(Workspace(id="w1", token_hash="h", consent_at=utcnow(), expires_at=utcnow()))
        db.flush()  # 持有写事务
        llm = TrackedLLM(MockLLMClient(), db, "w1", Settings(_env_file=None))
        llm._record("t", LLMUsage(model="m", prompt_tokens=1))
        db.commit()
        assert db.query(LLMCall).count() == 1
    with Session(bind=eng) as db:  # 无写事务时走独立会话
        TrackedLLM(MockLLMClient(), db, "w1", Settings(_env_file=None))._record("t2", None, error="x")
        assert db.query(LLMCall).count() == 2


def test_self_intro_too_long_is_compressed():
    from app.schemas.features import WritingLLM
    from app.core.config import get_settings
    from app.services.writings import write

    calls = []

    class LLM:
        settings = get_settings()

        def chat_json(self, **kw):
            calls.append(kw["context"]["params"])
            n = 600 if len(calls) == 1 else 200
            return WritingLLM(content="我" * n)

    r = write(LLM(), kind="self_intro", resume_text="", jd={}, strengths=[], lang="zh", params={"duration_seconds": 60})
    assert len(calls) == 2 and "压缩到 220 字" in calls[1]["extra_instruction"]
    assert r.est_speaking_seconds <= 60 and r.target_seconds == 60


def test_keyword_coverage_counts_requirements_not_synonyms():
    from app.schemas.domain import JDProfile
    from app.services.health import rule_check

    jd = JDProfile.model_validate({"requirements": [
        {"id": "R1", "text": "A/B 实验", "keywords": ["A/B 测试", "AB 实验", "实验设计"]},
        {"id": "R2", "text": "Spark", "keywords": ["Spark"]},
    ]})
    _, _, _, cov = rule_check("设计并分析 A/B 测试", None, "zh", True, jd)
    assert cov.rate == 0.5 and cov.missing == ["Spark"]
