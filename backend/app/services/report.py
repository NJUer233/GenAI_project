"""导出备考报告：Markdown（便于复制）与独立 HTML（浏览器打印即可存 PDF）。"""

import html
import re

from app.db.models import Application
from app.services.applications import compute_progress, current_questions, latest_match

STATUS_LABEL = {
    "zh": {"matched": "✅ 匹配", "partial": "🟡 部分匹配", "not_evidenced": "⚪ 简历未体现"},
    "en": {"matched": "✅ Matched", "partial": "🟡 Partial", "not_evidenced": "⚪ Not evidenced"},
}
T = {
    "zh": {
        "title": "CareerPilot 备考报告", "progress": "练习进度", "match": "简历–JD 匹配", "score": "匹配度",
        "req": "岗位要求", "status": "结论", "evidence": "简历证据", "gaps": "待补强", "sugg": "准备建议",
        "questions": "模拟面试", "why": "为什么问", "points": "回答要点", "answer": "我的回答（最新）",
        "fb": "反馈", "follow": "可能的追问", "polish": "简历润色建议", "none": "暂无",
        "answered": "已答题数", "improve": "平均提升",
        "upskill": "能力提升计划", "projects": "练手项目", "resources": "学习资源", "deliverables": "交付物",
        "verified": "核验完成度", "mock": "模拟面试", "company": "公司调研", "ask": "可以问面试官的问题",
        "writings": "求职文书",
    },
    "en": {
        "title": "CareerPilot Preparation Report", "progress": "Progress", "match": "Resume–JD Match",
        "score": "Match score", "req": "Requirement", "status": "Status", "evidence": "Resume evidence",
        "gaps": "Gaps", "sugg": "Suggestions", "questions": "Mock Interview", "why": "Why asked",
        "points": "Answer points", "answer": "My latest answer", "fb": "Feedback", "follow": "Likely follow-up",
        "polish": "Resume polishing", "none": "None yet", "answered": "Answered", "improve": "Avg. improvement",
        "upskill": "Upskilling Plan", "projects": "Practice projects", "resources": "Resources",
        "deliverables": "Deliverables", "verified": "Verified completion", "mock": "Mock interviews",
        "company": "Company research", "ask": "Questions to ask", "writings": "Application documents",
    },
}


def _cell(s: str) -> str:
    return s.replace("|", "\\|").replace("\n", " ")


def build_markdown(app: Application) -> str:
    lang = app.language if app.language in T else "zh"
    t, labels = T[lang], STATUS_LABEL[lang]
    p = compute_progress(app)
    out = [f"# {t['title']}：{app.title}" if lang == "zh" else f"# {t['title']}: {app.title}", ""]
    out += [
        f"## {t['progress']}",
        f"- {t['score']}: {p.match_score if p.match_score is not None else '-'}",
        f"- {t['answered']}: {p.questions_answered}/{p.questions_total}",
        f"- {t['improve']}: {p.improvement if p.improvement is not None else '-'}",
        "",
    ]

    report = latest_match(app)
    out.append(f"## {t['match']}")
    if report:
        r = report.result
        out += [f"**{t['score']}: {r['overall_score']}** / 100", "", r.get("summary", ""), ""]
        out += [f"| {t['req']} | {t['status']} | {t['evidence']} |", "|---|---|---|"]
        for it in r["items"]:
            ev = "；".join(e["excerpt"] for e in it["evidence"] if e["verified"]) or "-"
            out.append(f"| {_cell(it['requirement'])} | {labels[it['status']]} | {_cell(ev)} |")
        if r["gaps"]:
            out += ["", f"### {t['gaps']}"] + [f"- {g}" for g in r["gaps"]]
        if r["suggestions"]:
            out += ["", f"### {t['sugg']}"] + [f"- [{s['priority']}] {s['action']}" for s in r["suggestions"]]
    else:
        out.append(t["none"])
    out.append("")

    out.append(f"## {t['questions']}")
    qs = current_questions(app)
    if not qs:
        out.append(t["none"])
    for q in qs:
        pl = q.payload
        out += ["", f"### Q{q.position}. {pl['question']}", f"*{t['why']}*: {pl['why_asked']}", "", f"*{t['points']}*:"]
        out += [f"- {pt}" for pt in pl.get("answer_points", [])]
        if q.answers:
            a = q.answers[-1]
            out += ["", f"*{t['answer']}*:", "", "> " + a.text.replace("\n", "\n> ")]
            if a.feedback:
                fb = a.feedback.result
                dims = ", ".join(f"{d['name']} {d['score']}/5" for d in fb["dimensions"])
                out += ["", f"*{t['fb']}*: **{fb['overall_score']}** ({dims})"]
                out += [f"- {s['action']}" for s in fb["revision_steps"]]
                if fb.get("follow_up_question"):
                    out.append(f"- {t['follow']}: {fb['follow_up_question']}")
    out.append("")

    plans = [j for j in app.jobs if j.kind == "upskill_plan" and j.status == "succeeded"]
    if plans:
        plan = max(plans, key=lambda j: j.created_at).result
        out += [f"## {t['upskill']}", "", plan["summary"], ""]
        for tg in plan["targets"]:
            out.append(f"### {tg['requirement_id']} {tg['skill']}")
            out += [f"- [{r['title']}]({r['url']})：{r['why']}" for r in tg["resources"]]
        for pr in plan["projects"]:
            out += ["", f"### {pr['id']}. {pr['title']}（{pr['estimated_hours']}h）", pr["summary"], "",
                    f"*{t['deliverables']}*:"] + [f"- {d}" for d in pr["deliverables"]]
        out.append("")
    if app.practice_projects:
        out.append(f"## {t['projects']}")
        for pp in app.practice_projects:
            v = pp.verification
            rate = f"{round(v['completion_rate'] * 100)}%" if v else "-"
            out.append(f"- {pp.proposal['title']}：{pp.status}，{t['verified']} {rate}"
                       + (f"，{pp.repo_url}" if pp.repo_url else ""))
        out.append("")

    mocks = [x for x in app.interviews if x.report]
    if mocks:
        out.append(f"## {t['mock']}")
        for m in mocks:
            r = m.report
            out.append(f"- {m.created_at:%Y-%m-%d} {m.mode}/{m.persona}: **{r['overall_score']}**（{r['readiness']}）")
            out += [f"  - {x}" for x in r["top_improvements"][:3]]
        out.append("")
    briefs = [j for j in app.jobs if j.kind == "company_research" and j.status == "succeeded"]
    if briefs:
        b = max(briefs, key=lambda j: j.created_at).result
        out += [f"## {t['company']}：{b['company']}", "", b["overview"], ""]
        out += [f"- [{n['title']}]({n['url']}) {n['date']}" for n in b["recent_news"]]
        if b["questions_to_ask"]:
            out += ["", f"### {t['ask']}"] + [f"- {q}" for q in b["questions_to_ask"]]
        out.append("")
    if app.writings:
        out.append(f"## {t['writings']}")
        latest: dict[str, object] = {}
        for w in app.writings:
            latest[w.kind] = w
        for w in latest.values():
            out += ["", f"### {w.kind}", "", w.result["content"]]
        out.append("")

    if app.polish_results:
        out.append(f"## {t['polish']}")
        for it in app.polish_results[-1].result["items"]:
            out += [f"- ~~{it['original']}~~", f"  → {it['rewritten']}"]
    return "\n".join(out).strip() + "\n"


def _inline(s: str) -> str:
    s = html.escape(s)
    s = re.sub(r"\[([^\]]+)\]\((https?://[^)\s]+)\)", r'<a href="\2">\1</a>', s)
    s = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", s)
    s = re.sub(r"~~(.+?)~~", r"<del>\1</del>", s)
    s = re.sub(r"\*(.+?)\*", r"<em>\1</em>", s)
    return s


def markdown_to_html(md: str, title: str) -> str:
    """只覆盖 build_markdown 用到的语法：标题、列表、表格、引用、段落。"""
    body: list[str] = []
    lines = md.splitlines()
    i = 0
    while i < len(lines):
        ln = lines[i]
        if ln.startswith("#"):
            level = len(ln) - len(ln.lstrip("#"))
            body.append(f"<h{level}>{_inline(ln[level:].strip())}</h{level}>")
        elif ln.startswith("|"):
            rows = []
            while i < len(lines) and lines[i].startswith("|"):
                if not re.match(r"^\|[-|\s]+\|$", lines[i]):
                    cells = [c.strip().replace("\\|", "|") for c in re.split(r"(?<!\\)\|", lines[i])[1:-1]]
                    rows.append(cells)
                i += 1
            head, *rest = rows
            body.append("<table><tr>" + "".join(f"<th>{_inline(c)}</th>" for c in head) + "</tr>")
            body += ["<tr>" + "".join(f"<td>{_inline(c)}</td>" for c in r) + "</tr>" for r in rest]
            body.append("</table>")
            continue
        elif ln.lstrip().startswith("- ") or ln.startswith("  →"):
            items = []
            while i < len(lines) and (lines[i].lstrip().startswith("- ") or lines[i].startswith("  →")):
                if lines[i].startswith("  →") and items:
                    items[-1] += "<br>" + _inline(lines[i].strip())
                else:
                    items.append(_inline(lines[i].lstrip()[2:]))
                i += 1
            body.append("<ul>" + "".join(f"<li>{x}</li>" for x in items) + "</ul>")
            continue
        elif ln.startswith(">"):
            quote = []
            while i < len(lines) and lines[i].startswith(">"):
                quote.append(_inline(lines[i][1:].strip()))
                i += 1
            body.append("<blockquote>" + "<br>".join(quote) + "</blockquote>")
            continue
        elif ln.strip():
            body.append(f"<p>{_inline(ln)}</p>")
        i += 1
    css = (
        "body{font-family:-apple-system,'PingFang SC','Microsoft YaHei',sans-serif;max-width:860px;margin:32px auto;"
        "padding:0 16px;color:#222;line-height:1.6}table{border-collapse:collapse;width:100%;font-size:14px}"
        "th,td{border:1px solid #ddd;padding:6px 8px;vertical-align:top}th{background:#f5f5f5}"
        "blockquote{border-left:4px solid #ddd;margin:8px 0;padding:4px 12px;color:#555}"
        "h1{border-bottom:2px solid #333}h2{margin-top:32px;border-bottom:1px solid #eee}"
        "@media print{body{margin:0}}"
    )
    return (
        f"<!doctype html><html><head><meta charset='utf-8'><title>{html.escape(title)}</title>"
        f"<style>{css}</style></head><body>{''.join(body)}</body></html>"
    )
