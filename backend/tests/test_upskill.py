import sys
from pathlib import Path

import pytest

from app.agent.tools import ToolRegistry
from app.agent.tools.base import TOOL_CACHE, Tool
from app.agent.tools.skills import load_skills, skill_tools
from app.api.deps import get_github_client, get_tool_factory
from app.samples import SAMPLE_JD, SAMPLE_RESUME

API = "/api/v1"

FAKE_REPOS = [
    {"full_name": "acme/powerbi-sales-dashboard", "url": "https://github.com/acme/powerbi-sales-dashboard",
     "description": "Sales dashboard built with Power BI", "stars": 850, "language": "Jupyter Notebook",
     "topics": ["powerbi"], "license": "MIT", "pushed_at": "2026-05-01T00:00:00Z"},
    {"full_name": "edu/spark-tutorial", "url": "https://github.com/edu/spark-tutorial",
     "description": "PySpark tutorial", "stars": 3200, "language": "Python",
     "topics": [], "license": "Apache-2.0", "pushed_at": "2026-02-01T00:00:00Z"},
]

FAKE_README = """# 电商 Power BI 销售看板
本项目使用 Python 清洗 Kaggle 电商数据，并用 Power BI 搭建销售看板。
README 说明项目目标：分析不同渠道的销售额与转化率。
包含数据分析代码：notebooks/analysis.ipynb 完成数据清洗与分组统计。
"""


def fake_registry(settings):
    reg = ToolRegistry(cache_ttl_s=0)
    reg.add(Tool(
        name="github_search_repositories", description="search",
        parameters={"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]},
        func=lambda a: {"query": a["query"], "items": FAKE_REPOS}, cacheable=False,
    ))
    for t in skill_tools(load_skills()):
        reg.add(t)
    return reg


class FakeGitHub:
    def __init__(self, readme=FAKE_README):
        self.readme = readme

    def get_repository(self, ref, readme_chars=6000):
        return {**FAKE_REPOS[0], "full_name": "student/ecom-dashboard", "url": "https://github.com/student/ecom-dashboard",
                "readme": self.readme, "languages": {"Jupyter Notebook": 0.9, "Python": 0.1},
                "recent_commits": 12, "last_commit": "2026-11-20T00:00:00Z"}


@pytest.fixture()
def flow(client, auth):
    client.app.dependency_overrides[get_tool_factory] = lambda: fake_registry
    client.app.dependency_overrides[get_github_client] = lambda: FakeGitHub()
    TOOL_CACHE.clear()
    resume = client.post(f"{API}/documents/text", json={"kind": "resume", "text": SAMPLE_RESUME}, headers=auth).json()
    jd = client.post(f"{API}/documents/text", json={"kind": "jd", "text": SAMPLE_JD}, headers=auth).json()
    app = client.post(f"{API}/applications", json={"resume_id": resume["id"], "jd_id": jd["id"]}, headers=auth).json()
    return {"app": app, "resume": resume, "jd": jd}


def test_plan_requires_match(client, auth, flow):
    r = client.post(f"{API}/applications/{flow['app']['id']}/upskill-plans", json={}, headers=auth)
    assert r.status_code == 422


def test_full_upskill_flow(client, auth, flow):
    app_id = flow["app"]["id"]
    before = client.post(f"{API}/applications/{app_id}/match", headers=auth).json()["result"]
    assert before["gaps"]

    r = client.post(f"{API}/applications/{app_id}/upskill-plans", json={"weekly_hours": 6, "weeks": 3}, headers=auth)
    assert r.status_code == 202, r.text
    job = client.get(f"{API}/jobs/{r.json()['id']}", headers=auth).json()
    assert job["status"] == "succeeded", job["error"]
    plan = job["result"]

    kinds = [e["type"] for e in job["events"]]
    assert "tool_call" in kinds and "tool_result" in kinds
    assert any(e.get("tool") == "read_skill" for e in job["events"])

    # 无出处的链接与仓库被丢弃，保留下来的仓库数据来自工具
    prov = plan["provenance"]
    assert prov["resources_dropped"] >= 1 and prov["repos_dropped"] == 1
    urls = {res["url"] for t in plan["targets"] for res in t["resources"]}
    assert "https://example.com/fabricated" not in urls
    p1 = plan["projects"][0]
    assert [r["full_name"] for r in p1["reference_repos"]] == ["acme/powerbi-sales-dashboard", "edu/spark-tutorial"]
    assert p1["reference_repos"][1]["stars"] == 3200
    assert p1["numbers_to_confirm"] == ["30%"]
    assert all(m["week"] <= 3 for m in p1["milestones"])

    # SSE 回放全部事件并以 done 结束
    sse = client.get(f"{API}/jobs/{job['id']}/events", headers=auth)
    assert sse.text.count("event: progress") == len(job["events"]) and "event: done" in sse.text

    project = client.post(f"{API}/applications/{app_id}/projects",
                          json={"plan_job_id": job["id"], "proposal_id": "P1"}, headers=auth)
    assert project.status_code == 201, project.text
    pid = project.json()["id"]

    assert client.post(f"{API}/projects/{pid}/apply-to-resume", json={"bullets": ["x"]}, headers=auth).status_code == 422

    v = client.post(f"{API}/projects/{pid}/verify",
                    json={"repo_url": "https://github.com/student/ecom-dashboard"}, headers=auth)
    assert v.status_code == 200, v.text
    ver = v.json()["verification"]
    assert ver["completion_rate"] == 1.0 and v.json()["status"] == "done"
    assert all(b["source_verified"] for b in ver["resume_bullets"])

    bullets = [b["text"] for b in ver["resume_bullets"]]
    doc = client.post(f"{API}/projects/{pid}/apply-to-resume", json={"bullets": bullets}, headers=auth)
    assert doc.status_code == 200, doc.text
    assert "项目地址：https://github.com/student/ecom-dashboard" in doc.json()["text"]

    after = client.post(f"{API}/applications/{app_id}/match", headers=auth).json()["result"]
    assert after["overall_score"] >= before["overall_score"]

    report = client.get(f"{API}/applications/{app_id}/report", headers=auth).text
    assert "能力提升计划" in report and "练手项目" in report

    m = client.get(f"{API}/admin/metrics", headers={"X-Admin-Key": "test-admin"}).json()["upskill"]
    assert m["plans_succeeded"] == 1 and m["projects_verified"] == 1


def test_verify_requires_readme(client, auth, flow):
    app_id = flow["app"]["id"]
    client.post(f"{API}/applications/{app_id}/match", headers=auth)
    job = client.post(f"{API}/applications/{app_id}/upskill-plans", json={}, headers=auth).json()
    pid = client.post(f"{API}/applications/{app_id}/projects",
                      json={"plan_job_id": job["id"], "proposal_id": "P1"}, headers=auth).json()["id"]
    client.app.dependency_overrides[get_github_client] = lambda: FakeGitHub(readme="")
    r = client.post(f"{API}/projects/{pid}/verify", json={"repo_url": "https://github.com/a/b"}, headers=auth)
    assert r.status_code == 422 and "README" in r.json()["error"]["message"]


def test_fabricated_verification_excerpt_downgraded():
    from app.schemas.domain import ProjectVerifyLLM
    from app.services import upskill

    class LLM:
        def chat_json(self, **kw):
            return ProjectVerifyLLM.model_validate({
                "deliverables": [{"deliverable": "上线部署", "status": "evidenced", "evidence_excerpt": "已部署到云服务器，日活 1 万"}],
                "resume_bullets": [{"text": "服务 1 万日活用户", "source_excerpt": "日活 1 万"}],
            })

    v = upskill.verify_project(LLM(), FakeGitHub(), proposal={"title": "x", "deliverables": ["上线部署"]},
                               repo_url="student/ecom-dashboard", lang="zh")
    assert v.deliverables[0].status == "not_found" and v.deliverables[0].downgraded
    assert v.completion_rate == 0.0
    assert not v.resume_bullets[0].source_verified
    assert v.resume_bullets[0].unsupported_numbers == ["1万"]


def test_tools_endpoint(client, flow):
    names = {t["name"] for t in client.get(f"{API}/tools").json()}
    assert {"github_search_repositories", "read_skill"} <= names


def test_runner_handles_bad_arguments_and_errors():
    from app.agent.runner import run_research

    reg = ToolRegistry(cache_ttl_s=0)
    reg.add(Tool(name="boom", description="", parameters={"type": "object", "properties": {}},
                 func=lambda a: (_ for _ in ()).throw(RuntimeError("down")), cacheable=False))
    script = [
        {"content": "", "tool_calls": [{"id": "1", "name": "boom", "arguments": "{}"},
                                       {"id": "2", "name": "boom", "arguments": "not json"},
                                       {"id": "3", "name": "missing", "arguments": "{}"}]},
        {"content": "总结", "tool_calls": []},
    ]

    class LLM:
        def chat_tools(self, **kw):
            return script.pop(0)

    events = []
    log = run_research(LLM(), reg, system="s", user="u", emit=events.append, max_steps=5, max_tool_calls=10)
    assert [c.ok for c in log.calls] == [False, False, False]
    assert "down" in log.calls[0].result["error"]
    assert log.notes == "总结"


def test_runner_respects_tool_budget():
    from app.agent.runner import run_research

    reg = ToolRegistry(cache_ttl_s=0)
    reg.add(Tool(name="t", description="", parameters={"type": "object", "properties": {}},
                 func=lambda a: {"ok": 1}, cacheable=False))

    class LLM:
        def chat_tools(self, **kw):
            return {"content": "", "tool_calls": [{"id": str(i), "name": "t", "arguments": "{}"} for i in range(4)]}

    log = run_research(LLM(), reg, system="s", user="u", emit=lambda e: None, max_steps=10, max_tool_calls=6)
    assert len(log.calls) == 6


def test_mcp_stdio_server_tools():
    from app.agent.tools import mcp as mcp_mod

    mcp_mod.clear_cache()
    server = {"name": "demo", "command": sys.executable,
              "args": [str(Path(__file__).with_name("mcp_demo_server.py"))]}
    tools = {t.name: t for t in mcp_mod.mcp_tools([server])}
    assert set(tools) == {"mcp__demo__search_courses", "mcp__demo__always_fail"}
    reg = ToolRegistry()
    for t in tools.values():
        reg.add(t)
    ok = reg.call("mcp__demo__search_courses", {"topic": "spark"})
    assert ok.ok and ok.result["items"][0]["url"] == "https://courses.example.org/spark"
    bad = reg.call("mcp__demo__always_fail", {"reason": "nope"})
    assert not bad.ok and "nope" in bad.result["error"]


def test_mcp_unavailable_server_is_skipped():
    from app.agent.tools import mcp as mcp_mod

    mcp_mod.clear_cache()
    assert mcp_mod.mcp_tools([{"name": "dead", "command": sys.executable, "args": ["-c", "import sys; sys.exit(1)"]}]) == []


def test_stale_flag_and_judgments_in_digest():
    from app.agent.runner import ResearchLog
    from app.services.upskill import _repo_ref

    assert _repo_ref({"full_name": "a/b", "pushed_at": "2016-01-01T00:00:00Z"}).stale
    assert not _repo_ref({"full_name": "a/b", "pushed_at": "2026-10-01T00:00:00Z"}).stale
    log = ResearchLog(thoughts=["jadianes/spark-py-notebooks 2016 年后无更新，排除"])
    assert log.digest().startswith("[调研过程中的判断]\n- jadianes")
