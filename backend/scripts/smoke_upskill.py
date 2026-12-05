"""能力提升全流程冒烟（真实模型 + 真实 GitHub）：匹配 → Agent 调研出计划 → 采纳项目 → 核验仓库。

用法（backend/ 目录下，读取 .env）：
    CP_DATABASE_URL=sqlite:///./smoke.db CP_JOBS_INLINE=true python -m scripts.smoke_upskill [owner/repo]
最后一个参数是用来演示核验的公开仓库，缺省用一个公开的 Power BI 示例仓库。
"""

import sys
import time

from fastapi.testclient import TestClient

from app.main import create_app
from app.samples import SAMPLE_JD, SAMPLE_RESUME

API = "/api/v1"


def ok(r, code=(200, 201, 202)):
    if r.status_code not in code:
        sys.exit(f"!! {r.request.method} {r.request.url.path} -> {r.status_code}\n{r.text}")
    return r.json()


def main() -> None:
    demo_repo = sys.argv[1] if len(sys.argv) > 1 else None
    with TestClient(create_app()) as c:
        h = {"Authorization": f"Bearer {ok(c.post(f'{API}/sessions', json={'consent': True}))['token']}"}
        print("工具：", [t["name"] for t in ok(c.get(f"{API}/tools"))])
        rid = ok(c.post(f"{API}/documents/text", json={"kind": "resume", "text": SAMPLE_RESUME}, headers=h))["id"]
        jid = ok(c.post(f"{API}/documents/text", json={"kind": "jd", "text": SAMPLE_JD}, headers=h))["id"]
        app = ok(c.post(f"{API}/applications", json={"resume_id": rid, "jd_id": jid}, headers=h))
        rep = ok(c.post(f"{API}/applications/{app['id']}/match", headers=h))["result"]
        print(f"匹配 {rep['overall_score']}，缺口：{rep['gaps']}")

        t0 = time.perf_counter()
        job = ok(c.post(f"{API}/applications/{app['id']}/upskill-plans", json={"weekly_hours": 8, "weeks": 4}, headers=h))
        while job["status"] not in ("succeeded", "failed"):
            time.sleep(2)
            job = ok(c.get(f"{API}/jobs/{job['id']}", headers=h))
        print(f"\n=== 计划任务 {job['status']}（{time.perf_counter() - t0:.0f}s）")
        for e in job["events"]:
            if e["type"] == "tool_call":
                print(f"  [{e['t']:>5}s] → {e['tool']} {e['arguments']}")
            elif e["type"] == "tool_result":
                print(f"  [{e['t']:>5}s] ← {'✓' if e['ok'] else '✗'} {e['summary']}")
            else:
                print(f"  [{e['t']:>5}s] {e['type']}: {e.get('message', '')}")
        if job["status"] != "succeeded":
            sys.exit(job["error"])
        plan = job["result"]
        print("\n来源追溯：", plan["provenance"])
        print("思路：", plan["summary"])
        for t in plan["targets"]:
            print(f"\n- {t['requirement_id']} {t['skill']}（{t['current_status']}）")
            for r in t["resources"]:
                print(f"    · [{r['type']}] {r['title']} {r['url']}")
        for p in plan["projects"]:
            print(f"\n## {p['id']} {p['title']}  {p['estimated_hours']}h  覆盖 {p['covers_requirement_ids']}")
            print("  ", p["summary"])
            print("   交付物：", p["deliverables"])
            print("   参考：", [(r["full_name"], r["stars"]) for r in p["reference_repos"]])
            print("   简历模板：", p["resume_bullet_template"])

        if demo_repo:
            proj = ok(c.post(f"{API}/applications/{app['id']}/projects",
                             json={"plan_job_id": job["id"], "proposal_id": "P1"}, headers=h))
            v = ok(c.post(f"{API}/projects/{proj['id']}/verify", json={"repo_url": f"https://github.com/{demo_repo}"}, headers=h))
            ver = v["verification"]
            print(f"\n=== 核验 {demo_repo}：完成度 {ver['completion_rate']}，状态 {v['status']}")
            for d in ver["deliverables"]:
                print(f"  {d['status']:<10} {d['deliverable']}  | {d['evidence_excerpt'][:60]}")
            for b in ver["resume_bullets"]:
                print(f"  • {b['text']}  (依据已核实={b['source_verified']}, 未核实数字={b['unsupported_numbers']})")


if __name__ == "__main__":
    main()
