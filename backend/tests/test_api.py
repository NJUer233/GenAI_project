from app.samples import SAMPLE_ANSWER, SAMPLE_JD, SAMPLE_RESUME

API = "/api/v1"


def _setup_application(client, auth):
    r = client.post(f"{API}/documents/text", json={"kind": "resume", "text": SAMPLE_RESUME}, headers=auth)
    assert r.status_code == 201, r.text
    resume = r.json()
    r = client.post(f"{API}/documents/text", json={"kind": "jd", "text": SAMPLE_JD}, headers=auth)
    assert r.status_code == 201, r.text
    jd = r.json()
    r = client.post(f"{API}/applications", json={"resume_id": resume["id"], "jd_id": jd["id"]}, headers=auth)
    assert r.status_code == 201, r.text
    return resume, jd, r.json()


def test_health_and_meta(client):
    assert client.get(f"{API}/health").json()["status"] == "ok"
    assert "prompt_versions" in client.get(f"{API}/meta").json()


def test_session_requires_consent(client):
    r = client.post(f"{API}/sessions", json={"consent": False})
    assert r.status_code == 400
    assert r.json()["error"]["code"] == "consent_required"


def test_auth_required(client):
    r = client.get(f"{API}/documents")
    assert r.status_code == 401
    assert r.json()["error"]["request_id"]


def test_pii_redacted_on_upload(client, auth):
    resume, jd, _ = _setup_application(client, auth)
    assert "138 1234 5678" not in resume["text"]
    assert "zhangsan@example.com" not in resume["text"]
    assert resume["pii_redactions"] == {"EMAIL": 1, "PHONE": 1}
    assert jd["structured"]["requirements"], "JD 应解析出要求"


def test_full_flow(client, auth):
    _, jd, app = _setup_application(client, auth)
    app_id = app["id"]

    r = client.post(f"{API}/applications/{app_id}/match", headers=auth)
    assert r.status_code == 201, r.text
    report = r.json()["result"]
    assert len(report["items"]) == len(jd["structured"]["requirements"])
    assert 0 <= report["overall_score"] <= 100
    for item in report["items"]:
        if item["status"] != "not_evidenced":
            assert any(e["verified"] for e in item["evidence"])

    r = client.post(f"{API}/applications/{app_id}/questions", json={"count": 5}, headers=auth)
    assert r.status_code == 201, r.text
    questions = r.json()
    assert len(questions) == 5
    assert len({q["payload"]["question"] for q in questions}) == 5
    assert any(q["payload"]["type"] == "gap_probe" for q in questions)

    qid = questions[0]["id"]
    r = client.post(f"{API}/questions/{qid}/answers", json={"text": SAMPLE_ANSWER}, headers=auth)
    assert r.status_code == 201, r.text
    fb = r.json()["feedback"]["result"]
    assert [d["name"] for d in fb["dimensions"]] == ["relevance", "specificity", "structure", "evidence"]
    assert fb["delta_vs_previous"] is None

    r = client.post(f"{API}/questions/{qid}/answers", json={"text": SAMPLE_ANSWER + "我从中学会了用数据推动决策。"}, headers=auth)
    assert r.json()["attempt_no"] == 2
    assert r.json()["feedback"]["result"]["delta_vs_previous"] is not None

    # 已作答的题不能替换，未作答的可以
    assert client.post(f"{API}/questions/{qid}/regenerate", json={}, headers=auth).status_code == 409
    r = client.post(f"{API}/questions/{questions[1]['id']}/regenerate", json={}, headers=auth)
    assert r.status_code == 200, r.text

    r = client.post(f"{API}/applications/{app_id}/polish", json={"max_items": 3}, headers=auth)
    assert r.status_code == 201, r.text
    assert len(r.json()["result"]["items"]) == 3

    detail = client.get(f"{API}/applications/{app_id}", headers=auth).json()
    assert detail["progress"]["questions_answered"] == 1
    assert detail["progress"]["attempts_total"] == 2

    md = client.get(f"{API}/applications/{app_id}/report", headers=auth)
    assert md.status_code == 200 and "CareerPilot" in md.text
    html = client.get(f"{API}/applications/{app_id}/report?format=html", headers=auth)
    assert html.text.startswith("<!doctype html>") and "<table>" in html.text

    r = client.post(f"{API}/ratings", json={"target_type": "question", "target_id": qid, "dimension": "relevance", "score": 5}, headers=auth)
    assert r.status_code == 201

    admin = {"X-Admin-Key": "test-admin"}
    usage = client.get(f"{API}/admin/usage", headers=admin).json()
    assert {t["task"] for t in usage["tasks"]} >= {"parse_jd", "match", "questions", "feedback"}
    m = client.get(f"{API}/admin/metrics", headers=admin).json()
    assert m["user_ratings"]["question_relevance"]["n"] == 1


def test_questions_without_match_still_work(client, auth):
    _, _, app = _setup_application(client, auth)
    r = client.post(f"{API}/applications/{app['id']}/questions", json={"count": 3}, headers=auth)
    assert r.status_code == 201 and len(r.json()) == 3


def test_edit_jd_requirements(client, auth):
    _, jd, app = _setup_application(client, auth)
    structured = jd["structured"]
    structured["requirements"] = [{"id": "R1", "text": "熟练使用 Rust", "category": "hard_skill", "priority": "must", "keywords": ["rust"]}]
    r = client.patch(f"{API}/documents/{jd['id']}", json={"structured": structured}, headers=auth)
    assert r.status_code == 200
    report = client.post(f"{API}/applications/{app['id']}/match", headers=auth).json()["result"]
    assert [i["status"] for i in report["items"]] == ["not_evidenced"]
    assert report["overall_score"] == 0


def test_workspace_isolation(client, auth):
    _, _, app = _setup_application(client, auth)
    other = {"Authorization": f"Bearer {client.post(f'{API}/sessions', json={'consent': True}).json()['token']}"}
    assert client.get(f"{API}/applications/{app['id']}", headers=other).status_code == 404


def test_delete_session_removes_data(client, auth):
    _setup_application(client, auth)
    assert client.delete(f"{API}/sessions/me", headers=auth).status_code == 204
    assert client.get(f"{API}/documents", headers=auth).status_code == 401


def test_upload_txt(client, auth):
    files = {"file": ("resume.txt", SAMPLE_RESUME.encode(), "text/plain")}
    r = client.post(f"{API}/documents/upload", data={"kind": "resume"}, files=files, headers=auth)
    assert r.status_code == 201, r.text
    assert r.json()["source"] == "upload"


def test_upload_rejects_unknown_type(client, auth):
    files = {"file": ("a.bin", b"\x00\x01\x02" * 20, "application/octet-stream")}
    r = client.post(f"{API}/documents/upload", data={"kind": "resume"}, files=files, headers=auth)
    assert r.status_code == 422


def test_admin_requires_key(client):
    assert client.get(f"{API}/admin/usage").status_code == 403
    assert client.get(f"{API}/admin/usage", headers={"X-Admin-Key": "wrong"}).status_code == 403


def test_baseline(client):
    r = client.post(
        f"{API}/admin/baseline",
        json={"task": "match", "resume_text": SAMPLE_RESUME, "jd_text": SAMPLE_JD},
        headers={"X-Admin-Key": "test-admin"},
    )
    assert r.status_code == 200 and r.json()["output"]


def test_external_match_module(client, auth, monkeypatch):
    """组员模块通过配置接入后，返回值同样经过证据回查与打分。"""
    from app.core.config import get_settings
    from app.services.plugins import load_callable

    def fake_match(*, resume_text, jd_requirements, language):
        return {"items": [{"requirement_id": r["id"], "status": "matched",
                           "evidence": [{"excerpt": "编造的经历片段不存在"}]} for r in jd_requirements]}

    import types, sys
    mod = types.ModuleType("fake_team_match")
    mod.run = fake_match
    monkeypatch.setitem(sys.modules, "fake_team_match", mod)
    monkeypatch.setattr(get_settings(), "external_match_fn", "fake_team_match:run")
    load_callable.cache_clear()

    _, _, app = _setup_application(client, auth)
    report = client.post(f"{API}/applications/{app['id']}/match", headers=auth).json()["result"]
    assert all(i["downgraded"] and i["status"] == "not_evidenced" for i in report["items"])
    assert report["grounding_rate"] == 0.0
    load_callable.cache_clear()


def test_upload_docx_and_pdf(client, auth):
    import io
    import docx
    from pypdf import PdfWriter

    d = docx.Document()
    for line in SAMPLE_RESUME.splitlines():
        d.add_paragraph(line)
    buf = io.BytesIO()
    d.save(buf)
    files = {"file": ("cv.docx", buf.getvalue(), "application/octet-stream")}
    r = client.post(f"{API}/documents/upload", data={"kind": "resume"}, files=files, headers=auth)
    assert r.status_code == 201, r.text
    assert "A/B 测试" in r.json()["text"]

    # 没有文字层的 PDF（扫描件）给出明确提示
    w = PdfWriter()
    w.add_blank_page(200, 200)
    pbuf = io.BytesIO()
    w.write(pbuf)
    files = {"file": ("scan.pdf", pbuf.getvalue(), "application/pdf")}
    r = client.post(f"{API}/documents/upload", data={"kind": "resume"}, files=files, headers=auth)
    assert r.status_code == 422 and "扫描件" in r.json()["error"]["message"]
