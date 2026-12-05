"""扩展功能冒烟（真实模型 + 真实搜索）：简历体检、故事库、文书、多轮模拟面试、公司调研、求职助手。

用法（backend/ 目录下，读取 .env）：
    CP_DATABASE_URL=sqlite:///./smoke.db CP_JOBS_INLINE=true python -m scripts.smoke_features [公司名]
"""

import sys
import time

from fastapi.testclient import TestClient

from app.main import create_app
from app.samples import SAMPLE_ANSWER, SAMPLE_JD, SAMPLE_RESUME

API = "/api/v1"


def ok(r):
    if r.status_code >= 300:
        sys.exit(f"!! {r.request.method} {r.request.url.path} -> {r.status_code}\n{r.text[:1500]}")
    return r.json()


def step(name):
    print(f"\n=== {name}", flush=True)
    return time.perf_counter()


def main() -> None:
    company = sys.argv[1] if len(sys.argv) > 1 else "字节跳动"
    with TestClient(create_app()) as c:
        h = {"Authorization": f"Bearer {ok(c.post(f'{API}/sessions', json={'consent': True}))['token']}"}
        rid = ok(c.post(f"{API}/documents/text", json={"kind": "resume", "text": SAMPLE_RESUME}, headers=h))["id"]
        jid = ok(c.post(f"{API}/documents/text", json={"kind": "jd", "text": SAMPLE_JD}, headers=h))["id"]
        app = ok(c.post(f"{API}/applications", json={"resume_id": rid, "jd_id": jid, "status": "applied"}, headers=h))
        aid = app["id"]
        ok(c.post(f"{API}/applications/{aid}/match", headers=h))

        t = step("简历体检")
        hc = ok(c.post(f"{API}/documents/{rid}/health", json={"jd_id": jid}, headers=h))
        print(f"{hc['score']} 分 {hc['sub_scores']}（{time.perf_counter() - t:.0f}s）")
        for i in hc["issues"][:6]:
            print(f"  [{i['severity']}/{i['source']}] {i['problem']} → {i['suggestion'][:60]}")

        t = step("STAR 故事库")
        st = ok(c.post(f"{API}/documents/{rid}/stories", json={}, headers=h))
        for s in st:
            p = s["payload"]
            print(f"  · {p['title']} {p['competencies']} 依据核实={p['source_verified']} 待补充={p['missing_details'][:2]}")
        print("  缺少的常考能力：", ok(c.get(f"{API}/documents/{rid}/stories", headers=h))["coverage"]["missing_core"],
              f"（{time.perf_counter() - t:.0f}s）")

        t = step("自我介绍（60 秒）")
        w = ok(c.post(f"{API}/applications/{aid}/writings", json={"kind": "self_intro"}, headers=h))["result"]
        print(w["content"])
        print(f"  {w['char_count']} 字 ≈ {w['est_speaking_seconds']} 秒；未核实事实 {w['unverified_facts']}；"
              f"无出处数字 {w['unsupported_numbers']}；占位 {w['placeholders']}（{time.perf_counter() - t:.0f}s）")

        t = step("多轮模拟面试（压力面，2 题）")
        s = ok(c.post(f"{API}/applications/{aid}/interviews",
                      json={"num_questions": 2, "persona": "pressure", "max_followups": 1}, headers=h))
        print("面试官：", s["turns"][0]["content"])
        for ans in ["我做过一些数据分析的工作，主要是写 SQL。", SAMPLE_ANSWER, SAMPLE_ANSWER]:
            if s["status"] != "active":
                break
            print("候选人：", ans[:60])
            s = ok(c.post(f"{API}/interviews/{s['id']}/reply", json={"text": ans}, headers=h))
            cand = [x for x in s["turns"] if x["role"] == "candidate"][-1]
            print(f"   (评估 {cand['meta'].get('score')}/5：{cand['meta'].get('notes', '')[:60]})")
            print("面试官：", s["turns"][-1]["content"][:200])
        if s["status"] == "active":
            s = ok(c.post(f"{API}/interviews/{s['id']}/finish", headers=h))
        r = s["report"]
        print(f"复盘：{r['overall_score']} 分，{r['readiness']}；改进：{r['top_improvements']}（{time.perf_counter() - t:.0f}s）")

        t = step(f"公司调研：{company}")
        job = ok(c.post(f"{API}/applications/{aid}/company-research", json={"company": company}, headers=h))
        job = ok(c.get(f"{API}/jobs/{job['id']}", headers=h))
        for e in job["events"]:
            if e["type"] == "tool_call":
                print(f"  → {e['tool']} {e['arguments']}")
        if job["status"] != "succeeded":
            print("  失败：", job["error"])
        else:
            b = job["result"]
            print("  概况：", b["overview"][:150])
            print("  新闻：", [(n["date"], n["title"][:30]) for n in b["recent_news"]])
            print("  面经：", [p["point"][:40] for p in b["interview_experiences"]][:3])
            print("  市场技能（简历缺）：", b["resume_gaps_from_market"])
            print("  可问面试官：", b["questions_to_ask"][:3])
            print(f"  来源 {len(b['sources'])} 个，丢弃无出处链接 {b['dropped_links']}，{b['provenance']}"
                  f"（{time.perf_counter() - t:.0f}s）")

        t = step("求职助手对话")
        cid = ok(c.post(f"{API}/conversations", json={"application_id": aid}, headers=h))["id"]
        for q in ["我现在最该优先准备什么？", "帮我针对我最弱的那项要求出 2 道面试题"]:
            m = ok(c.post(f"{API}/conversations/{cid}/messages", json={"text": q}, headers=h))
            print(f"用户：{q}\n  工具：{[(x['tool'], x['ok']) for x in m['trace']]}\n助手：{m['content'][:500]}\n")
        print(f"（{time.perf_counter() - t:.0f}s）")

        d = ok(c.get(f"{API}/dashboard", headers=h))
        print("\n=== 仪表盘下一步：", [a["message"] for a in d["next_actions"][:5]])


if __name__ == "__main__":
    main()
