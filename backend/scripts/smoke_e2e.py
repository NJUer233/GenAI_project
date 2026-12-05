"""端到端冒烟测试：用真实模型把 会话→上传→匹配→出题→作答→润色→导出 跑一遍并打印关键结果。

用法（在 backend/ 目录下，模型配置读取 .env，默认 SiliconFlow DeepSeek-V4.1-Flash）：
    CP_LLM_API_KEY=sk-... CP_DATABASE_URL=sqlite:///./smoke.db python -m scripts.smoke_e2e
"""

import json
import sys
import time

from fastapi.testclient import TestClient

from app.main import create_app
from app.samples import SAMPLE_ANSWER, SAMPLE_JD, SAMPLE_RESUME

API = "/api/v1"


def _check(r, expect=201):
    if r.status_code != expect:
        print(f"!! {r.request.method} {r.request.url.path} -> {r.status_code}\n{r.text}", file=sys.stderr)
        sys.exit(1)
    return r.json() if "json" in r.headers.get("content-type", "") else r.text


def _step(name, fn):
    t0 = time.perf_counter()
    out = fn()
    print(f"\n=== {name}  ({time.perf_counter() - t0:.1f}s)")
    return out


def main() -> None:
    with TestClient(create_app()) as c:
        token = _check(c.post(f"{API}/sessions", json={"consent": True}))["token"]
        h = {"Authorization": f"Bearer {token}"}

        resume = _step("解析简历", lambda: _check(c.post(f"{API}/documents/text", json={"kind": "resume", "text": SAMPLE_RESUME}, headers=h)))
        print("脱敏:", resume["pii_redactions"], "| 技能:", resume["structured"]["skills"])
        jd = _step("解析 JD", lambda: _check(c.post(f"{API}/documents/text", json={"kind": "jd", "text": SAMPLE_JD}, headers=h)))
        for r in jd["structured"]["requirements"]:
            print(f"  {r['id']} [{r['priority']}/{r['category']}] {r['text']}")

        app = _check(c.post(f"{API}/applications", json={"resume_id": resume["id"], "jd_id": jd["id"]}, headers=h))
        print("投递:", app["title"])

        rep = _step("F1 匹配", lambda: _check(c.post(f"{API}/applications/{app['id']}/match", headers=h)))["result"]
        print(f"总分 {rep['overall_score']} | 证据核验率 {rep['grounding_rate']} | {rep['counts']}")
        for it in rep["items"]:
            ev = it["evidence"][0]["excerpt"] if it["evidence"] else ""
            print(f"  {it['requirement_id']} {it['status']:<14} {'(降级)' if it['downgraded'] else ''} {ev[:50]}")

        qs = _step("F2 出题", lambda: _check(c.post(f"{API}/applications/{app['id']}/questions", json={"count": 5}, headers=h)))
        for q in qs:
            p = q["payload"]
            print(f"  Q{q['position']} [{p['type']}] {p['question']}\n      why: {p['why_asked'][:80]}")

        ans = _step("F3 反馈", lambda: _check(c.post(f"{API}/questions/{qs[0]['id']}/answers", json={"text": SAMPLE_ANSWER}, headers=h)))
        fb = ans["feedback"]["result"]
        print("总分", fb["overall_score"], {d["name"]: d["score"] for d in fb["dimensions"]})
        print("修改建议:", [s["action"] for s in fb["revision_steps"]])
        print("追问:", fb["follow_up_question"], "| 未核实数字:", fb["unsupported_numbers"])

        pol = _step("简历润色", lambda: _check(c.post(f"{API}/applications/{app['id']}/polish", json={"max_items": 2}, headers=h)))
        for it in pol["result"]["items"]:
            print(f"  - {it['original']}\n    → {it['rewritten']}  未核实数字={it['unsupported_numbers']}")

        md = _check(c.get(f"{API}/applications/{app['id']}/report", headers=h), expect=200)
        print(f"\n=== 导出报告 {len(md)} 字符")
        print(json.dumps(_check(c.get(f"{API}/applications/{app['id']}", headers=h), expect=200)["progress"], ensure_ascii=False))


if __name__ == "__main__":
    main()
