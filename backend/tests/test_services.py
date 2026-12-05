import pytest

from app.core.ratelimit import SlidingWindowLimiter
from app.llm.client import extract_json
from app.schemas.domain import FeedbackLLM, JDProfile, MatchLLM
from app.services.feedback import assemble_feedback
from app.services.grounding import excerpt_similarity, find_unsupported_numbers, verify_excerpt
from app.services.jd_fetch import _assert_public, html_to_text
from app.services.matching import assemble_match
from app.services.pii import redact
from app.core.errors import UnsupportedInput

RESUME = "使用 Python 和 SQL 搭建用户留存分析看板，覆盖 3 个业务线。设计 A/B 测试，注册转化率提升 12%。"


def test_excerpt_exact_and_fuzzy():
    assert excerpt_similarity("搭建用户留存分析看板", RESUME) == 1.0
    # 换了标点 / 空格仍算命中
    assert verify_excerpt("使用Python和SQL，搭建用户留存分析看板", RESUME)[0]
    assert not verify_excerpt("带领 10 人团队完成千万级项目", RESUME)[0]


def test_unsupported_numbers():
    assert find_unsupported_numbers("转化率提升 12%，覆盖 3 个业务线", RESUME) == []
    assert find_unsupported_numbers("营收增长 35%", RESUME) == ["35%"]


def test_match_downgrades_fabricated_evidence():
    jd = JDProfile.model_validate({"requirements": [
        {"id": "R1", "text": "Python", "priority": "must"},
        {"id": "R2", "text": "团队管理", "priority": "must"},
        {"id": "R3", "text": "Spark", "priority": "nice"},
    ]})
    raw = MatchLLM.model_validate({"items": [
        {"requirement_id": "R1", "status": "matched", "evidence": [{"excerpt": "使用 Python 和 SQL 搭建用户留存分析看板"}]},
        {"requirement_id": "R2", "status": "matched", "evidence": [{"excerpt": "带领 10 人团队"}]},
    ]})
    res = assemble_match(raw, jd, RESUME)
    by = {i.requirement_id: i for i in res.items}
    assert by["R1"].status == "matched"
    assert by["R2"].status == "not_evidenced" and by["R2"].downgraded
    assert by["R3"].status == "not_evidenced"  # 模型漏判的要求补成未体现
    assert res.grounding_rate == 0.5
    assert res.overall_score == round(100 * 3 / 7, 1)


def test_feedback_requires_all_dimensions():
    with pytest.raises(ValueError):
        FeedbackLLM.model_validate({"dimensions": [{"name": "relevance", "score": 3, "comment": ""}]})


def test_feedback_score_and_excerpt_check():
    raw = FeedbackLLM.model_validate({
        "dimensions": [
            {"name": n, "score": s, "comment": "", "answer_excerpt": e}
            for n, s, e in [("relevance", 5, "我负责分析"), ("specificity", 3, "不存在的句子"),
                            ("structure", 4, ""), ("evidence", 4, "")]
        ],
        "improved_answer_outline": "结果：营收增长 40%",
    })
    res = assemble_feedback(raw, "我负责分析注册流程。", RESUME, previous_score=60.0)
    assert res.overall_score == 80.0
    assert res.delta_vs_previous == 20.0
    assert res.dimensions[0].excerpt_verified and not res.dimensions[1].excerpt_verified
    assert res.unsupported_numbers == ["40%"]


def test_pii_redaction():
    text, counts = redact("电话 +86 138-1234-5678，邮箱 a.b@c.com，身份证 11010119900307123X")
    assert "1234" not in text and "a.b@c.com" not in text
    assert counts == {"ID_CARD": 1, "EMAIL": 1, "PHONE": 1}


def test_extract_json_variants():
    assert extract_json('```json\n{"a": 1}\n```') == {"a": 1}
    assert extract_json('<think>…</think>好的：{"a": {"b": 2}} 以上') == {"a": {"b": 2}}


def test_rate_limiter():
    lim = SlidingWindowLimiter(2, window_s=60)
    assert lim.allow("ip")[0] and lim.allow("ip")[0]
    assert not lim.allow("ip")[0]
    assert lim.allow("other")[0]


def test_ssrf_guard():
    for url in ["http://127.0.0.1/", "http://10.0.0.1/", "file:///etc/passwd", "http://localhost/"]:
        with pytest.raises(UnsupportedInput):
            _assert_public(url)


def test_html_to_text():
    html = "<html><head><title>x</title></head><body><script>bad()</script><h1>岗位</h1><p>要求 Python</p></body></html>"
    assert html_to_text(html) == "岗位\n要求 Python"
