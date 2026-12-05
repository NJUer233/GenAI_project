"""技能指南：包格式校验、按岗位选手册、按任务限定范围、渐进式读取、注入提示词与用量记录。"""

import pytest

from app.agent.tools import ToolRegistry
from app.agent.tools.base import TOOL_CACHE, Tool, ToolError
from app.agent.tools.skills import (
    guidance, guidance_for, load_skills, pick_reference, scope_registry, skill_tools, validate_skills,
)
from app.api.deps import get_tool_factory
from app.core.config import get_settings
from app.llm.mock import MockLLMClient
from app.samples import SAMPLE_ANSWER, SAMPLE_JD, SAMPLE_RESUME

API = "/api/v1"


def test_bundled_skills_follow_conventions():
    skills = load_skills()
    assert validate_skills(skills) == []
    assert {"resume-project-design", "learning-resource-selection", "company-research", "interview-playbooks",
            "behavioral-interview", "campus-recruiting-cn", "jd-matching", "resume-writing",
            "offer-decision-cn"} <= set(skills)


def test_adapted_skills_credit_their_sources():
    skills = load_skills()
    for name in ("jd-matching", "resume-writing", "offer-decision-cn", "behavioral-interview"):
        assert skills[name].credits and all("(MIT)" in c for c in skills[name].credits)


@pytest.mark.parametrize("title, expected", [
    ("数据分析师", "data-analyst"),
    ("金融数据分析师", "data-analyst"),
    ("Business Analyst Intern", "data-analyst"),
    ("推荐算法工程师", "data-science-ml"),
    ("风控算法工程师", "data-science-ml"),
    ("大模型应用工程师", "data-science-ml"),
    ("Java 后端开发工程师", "software-engineering"),
    ("前端开发实习生", "software-engineering"),
    ("产品经理（PM）", "product-manager"),
    ("行业研究员", "business-finance"),
    ("投资分析师", "business-finance"),
    ("行政专员", "general"),
])
def test_playbook_picked_by_job_title(title, expected):
    ref = pick_reference(load_skills()["interview-playbooks"], title)
    assert ref.path == f"references/{expected}.md"


def test_playbook_falls_back_to_jd_text_only_when_strong():
    pb = load_skills()["interview-playbooks"]
    assert pick_reference(pb, "管培生", "需要 SQL").path == "references/general.md"
    jd = "负责数据分析；搭建 BI 看板；输出商业分析报告；支持数据运营"
    assert pick_reference(pb, "管培生", jd).path == "references/data-analyst.md"


def test_read_skill_is_scoped_and_progressive():
    skills = load_skills()
    upskill = skill_tools(skills, "upskill")[0]
    enum = upskill.parameters["properties"]["name"]["enum"]
    assert set(enum) == {"resume-project-design", "learning-resource-selection"}
    assert "campus-recruiting-cn" not in upskill.description

    body = upskill.func({"name": "resume-project-design"})
    assert {"path": "references/project-archetypes.md", "title": "按岗位分类的项目原型"} in body["references"]
    assert "数据分析" not in body["content"][:50]  # 正文不含参考资料全文
    ref = upskill.func({"name": "resume-project-design", "reference": "project-archetypes.md"})
    assert ref["reference"] == "references/project-archetypes.md" and "Olist" in ref["content"]
    with pytest.raises(ToolError, match="open-datasets"):
        upskill.func({"name": "resume-project-design", "reference": "nope.md"})
    with pytest.raises(ToolError, match="可用"):
        upskill.func({"name": "campus-recruiting-cn"})  # 不适用于该任务

    assert skill_tools(skills, "nonexistent-task") == []


def test_scope_registry_replaces_or_removes_read_skill():
    reg = ToolRegistry()
    for t in skill_tools(load_skills()):
        reg.add(t)
    scope_registry(reg, "company_research")
    assert reg.tools["read_skill"].parameters["properties"]["name"]["enum"] == ["company-research"]
    scope_registry(reg, "no-such-task")
    assert "read_skill" not in reg.tools
    scope_registry(reg, "copilot")  # 没有 read_skill 时什么也不做
    assert "read_skill" not in reg.tools


def test_guidance_by_task_and_question_type():
    s = get_settings()
    g = guidance(s, "interviewer_turn", job_title="数据分析师", question_type="behavioral")
    assert g.used == ["behavioral-interview@2#追问策略", "interview-playbooks@1:references/data-analyst.md"]
    assert "【方法论参考：数据分析 / 商业分析】" in g.text and "追问的目的是" in g.text
    # 技术题不套用 STAR 标准
    g = guidance(s, "interviewer_turn", job_title="数据分析师", question_type="technical")
    assert g.used == ["interview-playbooks@1:references/data-analyst.md"]
    assert guidance(s, "feedback", question_type="technical").used == []
    assert guidance(s, "feedback", question_type="behavioral").used == ["behavioral-interview@2#评分锚点"]
    assert guidance_for("questions", job_title="数据分析师", enabled=False).text == ""
    assert guidance(s, "match").used == ["jd-matching@1#判定标准"]
    assert {t: guidance(s, t).used for t in ("polish", "resume_health", "writing")} == {
        "polish": ["resume-writing@1#改写规则"], "resume_health": ["resume-writing@1#体检要点"],
        "writing": ["resume-writing@1#文书取材"]}
    assert "职责范围词不能新增" in guidance(s, "polish").text


def test_custom_skill_dir_single_file_and_reload(tmp_path):
    (tmp_path / "quick-tips.md").write_text(
        "---\nname: quick-tips\ndescription: 单文件格式的技能指南示例，用于测试兼容旧格式与热加载是否正常\n"
        "applies_to: copilot\n---\n# 提示\n第一版\n", encoding="utf-8")
    skills = load_skills(tmp_path)
    assert skills["quick-tips"].applies_to == ["copilot"] and validate_skills(skills) == []
    import os
    import time
    p = tmp_path / "quick-tips.md"
    p.write_text(p.read_text(encoding="utf-8").replace("第一版", "第二版"), encoding="utf-8")
    os.utime(p, (time.time() + 5, time.time() + 5))
    assert "第二版" in load_skills(tmp_path)["quick-tips"].body


def test_validate_catches_broken_packages(tmp_path):
    d = tmp_path / "Bad_Name"
    (d / "references").mkdir(parents=True)
    (d / "SKILL.md").write_text(
        "---\nname: Bad_Name\ndescription: 太短\napplies_to: [nowhere]\ninject:\n  feedback: 不存在的小节\n---\n"
        "见 references/missing.md\n", encoding="utf-8")
    (d / "references" / "orphan.md").write_text("孤立的参考资料", encoding="utf-8")
    problems = "\n".join(validate_skills(load_skills(tmp_path)))
    for expected in ["小写短横线", "description 过短", "未知任务 nowhere", "不存在的小节", "orphan.md", "missing.md 不存在"]:
        assert expected in problems


# ---------------- 接入业务流程 ----------------


@pytest.fixture()
def spy(monkeypatch):
    seen: list[dict] = []
    original = MockLLMClient.chat_json

    def wrapped(self, **kw):
        seen.append({"task": kw["task"], "system": kw["system"]})
        return original(self, **kw)

    monkeypatch.setattr(MockLLMClient, "chat_json", wrapped)
    return seen


@pytest.fixture()
def app_ctx(client, auth):
    resume = client.post(f"{API}/documents/text", json={"kind": "resume", "text": SAMPLE_RESUME}, headers=auth).json()
    jd = client.post(f"{API}/documents/text", json={"kind": "jd", "text": SAMPLE_JD}, headers=auth).json()
    app = client.post(f"{API}/applications", json={"resume_id": resume["id"], "jd_id": jd["id"]}, headers=auth).json()
    return {"app": app, "resume": resume}


def test_questions_feedback_interview_get_role_guidance(client, auth, app_ctx, spy):
    aid = app_ctx["app"]["id"]
    qs = client.post(f"{API}/applications/{aid}/questions", json={"count": 3}, headers=auth).json()
    q_prompt = next(c["system"] for c in spy if c["task"] == "questions")
    assert "【方法论参考：数据分析 / 商业分析】" in q_prompt and "SRM" in q_prompt

    q = qs[0]
    client.post(f"{API}/questions/{q['id']}/answers", json={"text": SAMPLE_ANSWER}, headers=auth)
    fb_prompt = next(c["system"] for c in spy if c["task"] == "feedback")
    assert ("评分锚点" in fb_prompt) == (q["payload"]["type"] in ("behavioral", "resume_deep_dive"))

    s = client.post(f"{API}/applications/{aid}/interviews", json={"num_questions": 2}, headers=auth).json()
    client.post(f"{API}/interviews/{s['id']}/reply", json={"text": "我做过数据分析。"}, headers=auth)
    iv_prompt = next(c["system"] for c in spy if c["task"] == "interviewer_turn")
    assert "数据分析岗面试手册" in iv_prompt

    usage = client.get(f"{API}/admin/metrics", headers={"X-Admin-Key": "test-admin"}).json()["skills"]
    assert usage["injected"]["interview-playbooks@1:references/data-analyst.md"] >= 2


def test_guidance_can_be_disabled_for_ablation(client, auth, app_ctx, spy, monkeypatch):
    monkeypatch.setattr(get_settings(), "skills_inject", False)
    client.post(f"{API}/applications/{app_ctx['app']['id']}/questions", json={"count": 2}, headers=auth)
    assert "方法论参考" not in next(c["system"] for c in spy if c["task"] == "questions")


def test_stories_get_extraction_criteria(client, auth, app_ctx, spy):
    client.post(f"{API}/documents/{app_ctx['resume']['id']}/stories", json={}, headers=auth)
    assert "故事提炼标准" in next(c["system"] for c in spy if c["task"] == "stories")


def test_match_polish_health_writing_get_guidance(client, auth, app_ctx, spy):
    aid, rid = app_ctx["app"]["id"], app_ctx["resume"]["id"]
    client.post(f"{API}/applications/{aid}/match", headers=auth)
    client.post(f"{API}/applications/{aid}/polish", json={}, headers=auth)
    client.post(f"{API}/documents/{rid}/health", json={}, headers=auth)
    client.post(f"{API}/applications/{aid}/writings", json={"kind": "cover_letter"}, headers=auth)
    prompts = {c["task"]: c["system"] for c in spy}
    assert "没写\" ≠ \"不会" in prompts["match"]
    assert "【方法论参考：resume-writing · 改写规则】" in prompts["polish"]
    assert "体检要点" in prompts["resume_health"] and "文书取材" in prompts["writing"]


def test_agents_read_scoped_skills(client, auth, app_ctx):
    def registry(settings):
        reg = ToolRegistry(cache_ttl_s=0)
        reg.add(Tool(name="web_search", description="s", parameters={"type": "object", "properties": {}},
                     func=lambda a: {"items": [{"title": "t", "url": "https://example.com/a", "snippet": "x"}]},
                     cacheable=False))
        for t in skill_tools(load_skills()):
            reg.add(t)
        return reg

    client.app.dependency_overrides[get_tool_factory] = lambda: registry
    TOOL_CACHE.clear()
    aid = app_ctx["app"]["id"]
    r = client.post(f"{API}/applications/{aid}/company-research", json={"company": "示例科技"}, headers=auth)
    job = client.get(f"{API}/jobs/{r.json()['id']}", headers=auth).json()
    assert job["status"] == "succeeded", job["error"]
    reads = [e["arguments"] for e in job["events"] if e.get("type") == "tool_call" and e["tool"] == "read_skill"]
    assert reads == [{"name": "company-research"}]

    cid = client.post(f"{API}/conversations", json={}, headers=auth).json()["id"]
    m = client.post(f"{API}/conversations/{cid}/messages", json={"text": "秋招一般什么时候开始？"}, headers=auth).json()
    assert m["trace"][0]["tool"] == "read_skill" and m["trace"][0]["ok"]
    assert "中国校园招聘指南" in m["trace"][0]["result_preview"]

    usage = client.get(f"{API}/admin/metrics", headers={"X-Admin-Key": "test-admin"}).json()["skills"]
    assert usage["read_by_agents"] == {"company-research": 1, "campus-recruiting-cn": 1}


def test_skills_api(client):
    listing = {s["name"]: s for s in client.get(f"{API}/skills").json()}
    pb = listing["interview-playbooks"]
    assert pb["inject"]["questions"] == "@role" and len(pb["references"]) == 6
    doc = client.get(f"{API}/skills/interview-playbooks", params={"reference": "references/product-manager.md"}).json()
    assert doc["title"] == "产品经理 / 产品运营" and "RICE" in doc["content"]
    assert client.get(f"{API}/skills/nope").status_code == 404
    assert client.get(f"{API}/skills/interview-playbooks", params={"reference": "x.md"}).status_code == 404
    assert listing["offer-decision-cn"]["applies_to"] == ["copilot"] and listing["offer-decision-cn"]["credits"]
    assert client.get(f"{API}/meta").json()["features"]["skills"] == 9
