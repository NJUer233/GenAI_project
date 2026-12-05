"""简历体检：规则检查（结构、长度、量化、措辞、关键词覆盖）+ 模型补充定性问题。

分数完全由规则计算，模型只补充规则发现不了的问题，保证同一份简历分数稳定、可解释。
"""

import re
from statistics import mean

from app.agent.tools.skills import guidance
from app.llm import prompts_ext
from app.llm.prompts import with_guidance
from app.schemas.domain import JDProfile, ResumeProfile
from app.schemas.features import BulletStat, HealthIssue, HealthReviewLLM, KeywordCoverage, ResumeHealth
from app.services.grounding import verify_excerpt
from app.services.textutil import keywords, normalize_for_match, split_lines

SECTIONS = {
    "education": r"教育|学历|education",
    "experience": r"实习|工作经历|工作经验|experience|internship|employment",
    "projects": r"项目|project",
    "skills": r"技能|专业技能|skills|技术栈",
}
_WEAK = re.compile(
    r"^(负责|参与|协助|帮助|主要|配合|参加|responsible for|helped|assisted|worked on|involved in|participated)", re.I
)
_FIRST_PERSON = re.compile(r"我(?!们)|\bI\b|\bmy\b", re.I)


def _bullets(text: str, structured: dict | None) -> list[str]:
    out: list[str] = []
    if structured:
        p = ResumeProfile.model_validate(structured)
        for e in p.experiences + p.projects:
            out.extend(b.strip() for b in e.bullets if b.strip())
    return out or [ln for ln in split_lines(text) if len(ln) >= 12]


def _length_score(n: int, lang: str) -> float:
    lo, hi = (500, 2500) if lang == "zh" else (1800, 7000)  # 中文按字，英文按字符
    if lo <= n <= hi:
        return 100.0
    if n < lo:
        return round(max(0.0, 100 * n / lo), 1)
    return round(max(40.0, 100 - (n - hi) / hi * 100), 1)


def rule_check(text: str, structured: dict | None, lang: str, contact_found: bool,
               jd: JDProfile | None) -> tuple[dict, list[HealthIssue], list[BulletStat], KeywordCoverage | None]:
    issues: list[HealthIssue] = []
    zh = lang == "zh"

    # 只把较短的行当作板块标题，避免"参与项目会议"之类的正文被误判为"项目"板块
    headings = [ln.strip(" #*:：|【】[]") for ln in text.splitlines() if 0 < len(ln.strip()) <= 16]
    found = [k for k, pat in SECTIONS.items() if any(re.search(pat, h, re.I) for h in headings)]
    missing = [k for k in SECTIONS if k not in found]
    for m in missing:
        sev = "high" if m in ("education", "experience") and not (m == "experience" and "projects" in found) else "medium"
        issues.append(HealthIssue(source="rule", severity=sev, category="structure", problem=(
            f"没有识别到「{m}」板块" if zh else f"No '{m}' section detected"),
            suggestion="补充该板块并使用清晰的小标题" if zh else "Add the section with a clear heading"))
    if not contact_found:
        issues.append(HealthIssue(source="rule", severity="high", category="format",
                                  problem="没有找到手机或邮箱" if zh else "No phone or email found",
                                  suggestion="在简历顶部写明联系方式" if zh else "Put contact info at the top"))

    bullets = _bullets(text, structured)
    limit = 80 if zh else 220
    stats = [
        BulletStat(text=b, length=len(b), quantified=bool(re.search(r"\d", b)),
                   weak_opening=bool(_WEAK.match(b.strip())), too_long=len(b) > limit)
        for b in bullets
    ]
    n = len(stats) or 1
    quant_rate = sum(s.quantified for s in stats) / n
    weak_rate = sum(s.weak_opening for s in stats) / n
    long_rate = sum(s.too_long for s in stats) / n
    first_person = len(_FIRST_PERSON.findall(text))

    if stats and quant_rate < 0.4:
        issues.append(HealthIssue(source="rule", severity="high", category="quantification", problem=(
            f"只有 {quant_rate:.0%} 的经历条目包含数字，成果不够具体" if zh
            else f"Only {quant_rate:.0%} of bullets contain numbers"),
            suggestion="为主要经历补充规模、效率、准确率等真实的量化结果" if zh
            else "Add real metrics (scale, efficiency, accuracy) to key bullets"))
    for s in stats:
        if s.weak_opening:
            issues.append(HealthIssue(source="rule", severity="medium", category="wording", excerpt=s.text[:60],
                                      problem="以“负责 / 参与”等弱动词开头，看不出个人贡献" if zh else "Weak opening verb",
                                      suggestion="改用“设计、搭建、主导、优化”等动作动词，并写清你本人做了什么" if zh
                                      else "Start with a strong action verb describing your own contribution"))
        if s.too_long:
            issues.append(HealthIssue(source="rule", severity="low", category="format", excerpt=s.text[:60],
                                      problem="单条过长，不便快速阅读" if zh else "Bullet too long",
                                      suggestion="拆成两条或删去次要信息" if zh else "Split or trim"))
    if first_person >= 3:
        issues.append(HealthIssue(source="rule", severity="low", category="wording", problem=(
            f"出现 {first_person} 次第一人称" if zh else f"{first_person} first-person pronouns"),
            suggestion="简历条目通常省略主语" if zh else "Omit pronouns in bullets"))

    coverage = None
    if jd and jd.requirements:
        # 按要求统计：一条要求的任一关键词（含同义写法）出现在简历中即算覆盖
        norm_text = normalize_for_match(text)
        covered, missing_kw = [], []
        for r in jd.requirements:
            terms = [k for k in (r.keywords or keywords(r.text, limit=3)) if normalize_for_match(k)]
            if not terms:
                continue
            hit = next((t for t in terms if normalize_for_match(t) in norm_text), None)
            (covered if hit else missing_kw).append(hit or terms[0])
        total = len(covered) + len(missing_kw)
        coverage = KeywordCoverage(jd_title=jd.job_title, covered=covered, missing=missing_kw,
                                   rate=round(len(covered) / total, 3) if total else 1.0)
        if coverage.rate < 0.7 and missing_kw:
            issues.append(HealthIssue(source="rule", severity="high" if coverage.rate < 0.5 else "medium",
                                      category="keywords", problem=(
                f"JD 要求的关键词覆盖率 {coverage.rate:.0%}，ATS 筛选可能吃亏" if zh else f"JD keyword coverage {coverage.rate:.0%}"),
                suggestion=("确有相关经历的，把这些词自然写进经历描述：" if zh else "Where truthful, mention: ")
                + "、".join(missing_kw[:8])))

    sub = {
        "structure": round(100 * len(found) / len(SECTIONS) - (0 if contact_found else 20), 1),
        "length": _length_score(len(text), lang),
        "quantification": round(min(1.0, quant_rate / 0.6) * 100, 1),
        "wording": round(max(0.0, 100 * (1 - weak_rate) - 5 * max(0, first_person - 2) - 30 * long_rate), 1),
    }
    if coverage:
        sub["keywords"] = round(coverage.rate * 100, 1)
    rule_stats = {
        "chars": len(text), "bullets": len(stats), "quantified_rate": round(quant_rate, 3),
        "weak_opening_rate": round(weak_rate, 3), "first_person": first_person, "contact_found": contact_found,
    }
    return {"sub_scores": sub, "stats": rule_stats, "sections_found": found, "sections_missing": missing}, \
        issues, stats, coverage


_ORDER = {"high": 0, "medium": 1, "low": 2}


def check_resume(llm, *, text: str, structured: dict | None, lang: str, contact_found: bool,
                 jd: JDProfile | None) -> ResumeHealth:
    base, issues, stats, coverage = rule_check(text, structured, lang, contact_found, jd)
    g = guidance(llm.settings, "resume_health")
    review = llm.chat_json(
        task="resume_health", system=with_guidance(prompts_ext.HEALTH_SYSTEM, g.text), skills=g.used,
        user=prompts_ext.health_user(text, {"scores": base["sub_scores"], "stats": base["stats"]},
                                     jd.job_title if jd else None, lang),
        schema=HealthReviewLLM, context={"text": text, "lang": lang}, temperature=0.0,
    )
    for it in review.issues[:8]:
        ok = not it.excerpt or verify_excerpt(it.excerpt, text)[0]
        issues.append(HealthIssue(**it.model_dump(), source="llm", excerpt_verified=ok))
    issues.sort(key=lambda i: (_ORDER[i.severity], i.source != "rule"))
    return ResumeHealth(
        score=round(mean(base["sub_scores"].values()), 1), sub_scores=base["sub_scores"], stats=base["stats"],
        sections_found=base["sections_found"], sections_missing=base["sections_missing"], bullets=stats,
        keyword_coverage=coverage, issues=issues, summary=review.summary,
    )
