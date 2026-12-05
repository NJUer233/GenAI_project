"""投递跟踪与仪表盘：状态流转、时间线、跨岗位共性缺口、练习统计和"下一步做什么"推荐。"""

from collections import Counter
from datetime import datetime, timedelta, timezone
from statistics import mean

from sqlalchemy.orm import Session

from app.core.errors import UnsupportedInput
from app.db.models import Application, Story, Workspace, utcnow
from app.schemas.features import NextAction
from app.services.applications import compute_progress, current_questions, latest_match

STATUSES = ["wishlist", "preparing", "applied", "interviewing", "offer", "rejected", "withdrawn"]
CLOSED = {"offer", "rejected", "withdrawn"}
# 允许的状态流转；被拒 / 放弃后仍可重新开启，offer 之后只能放弃
TRANSITIONS = {
    "wishlist": {"preparing", "applied", "withdrawn"},
    "preparing": {"wishlist", "applied", "withdrawn"},
    "applied": {"interviewing", "rejected", "offer", "withdrawn"},
    "interviewing": {"offer", "rejected", "withdrawn", "applied"},
    "offer": {"withdrawn"},
    "rejected": {"preparing", "applied"},
    "withdrawn": {"preparing", "wishlist"},
}


def _utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def check_transition(current: str, new: str) -> None:
    if new != current and new not in TRANSITIONS.get(current, set()):
        raise UnsupportedInput(f"不能从 {current} 变更为 {new}")


def next_actions(app: Application, now: datetime, has_stories: bool) -> list[NextAction]:
    if app.status in CLOSED:
        return []
    acts: list[NextAction] = []
    base = f"/applications/{app.id}"

    def add(priority, kind, msg, endpoint=None):
        acts.append(NextAction(priority=priority, application_id=app.id, kind=kind, message=f"【{app.title}】{msg}",
                               endpoint=endpoint))

    deadline, interview_at = _utc(app.deadline), _utc(app.interview_at)
    report = latest_match(app)
    questions = current_questions(app)
    finished_mock = [s for s in app.interviews if s.status == "finished"]
    company_done = any(j.kind == "company_research" and j.status == "succeeded" for j in app.jobs)
    plan_done = any(j.kind == "upskill_plan" and j.status == "succeeded" for j in app.jobs)

    if deadline and app.status in ("wishlist", "preparing") and now <= deadline <= now + timedelta(days=3):
        add(1, "deadline", f"投递截止还剩 {max(0, (deadline - now).days)} 天，尽快完成投递")
    if not report:
        add(1, "match", "还没有生成匹配报告，先看看简历和岗位的差距", f"POST {base}/match")
    else:
        if not questions:
            add(2, "questions", "生成针对性面试题开始练习", f"POST {base}/questions")
        unanswered = [q for q in questions if not q.answers]
        if unanswered and questions:
            add(3, "practice", f"还有 {len(unanswered)} 道题没练习", f"POST /questions/{unanswered[0].id}/answers")
        for q in questions:
            fbs = [a.feedback.overall_score for a in q.answers if a.feedback]
            if fbs and fbs[-1] < 60:
                add(2, "retry", f"Q{q.position} 最新得分 {fbs[-1]}，参考反馈重答一次", f"POST /questions/{q.id}/answers")
        if report.result.get("gaps") and not plan_done:
            add(3, "upskill", f"有 {len(report.result['gaps'])} 项要求简历未体现，生成能力提升计划",
                f"POST {base}/upskill-plans")
    if interview_at and now <= interview_at <= now + timedelta(days=7):
        days = (interview_at - now).days
        if not any(_utc(s.finished_at) and _utc(s.finished_at) > now - timedelta(days=7) for s in finished_mock):
            add(1, "mock_interview", f"{days} 天后面试，安排一场完整的模拟面试", f"POST {base}/interviews")
        if not company_done:
            add(1, "company_research", f"{days} 天后面试，先做公司调研", f"POST {base}/company-research")
    if interview_at and interview_at < now and app.status == "interviewing":
        if not any(w.kind == "thank_you" and _utc(w.created_at) > interview_at for w in app.writings):
            add(2, "thank_you", "面试已结束，24 小时内发一封感谢信", f"POST {base}/writings")
    if app.status == "interviewing" and not has_stories:
        add(3, "stories", "建立 STAR 故事库，应对行为面试", f"POST /documents/{app.resume_id}/stories")
    return acts


def dashboard(db: Session, ws: Workspace) -> dict:
    now = utcnow()
    apps_ = db.query(Application).filter(Application.workspace_id == ws.id).all()
    resumes_with_stories = {s.resume_id for s in db.query(Story).filter(Story.workspace_id == ws.id)}

    counts = Counter(a.status for a in apps_)
    upcoming = []
    for a in apps_:
        for kind, dt in (("deadline", _utc(a.deadline)), ("interview", _utc(a.interview_at))):
            if dt and now - timedelta(days=1) <= dt <= now + timedelta(days=14):
                upcoming.append({"application_id": a.id, "title": a.title, "kind": kind, "at": dt.isoformat(),
                                 "days_left": (dt - now).days})
    upcoming.sort(key=lambda x: x["at"])

    gap_counter: Counter[str] = Counter()
    gap_apps: dict[str, list[str]] = {}
    for a in apps_:
        r = latest_match(a)
        if not r:
            continue
        for it in r.result["items"]:
            if it["status"] != "matched":
                key = it["requirement"]
                gap_counter[key] += 1
                gap_apps.setdefault(key, []).append(a.title)
    common_gaps = [{"requirement": k, "applications": len(gap_apps[k]), "titles": gap_apps[k]}
                   for k, _ in gap_counter.most_common(8)]

    type_scores: dict[str, list[float]] = {}
    latest_scores = []
    for a in apps_:
        for q in a.questions:
            fbs = [x.feedback.overall_score for x in q.answers if x.feedback]
            if fbs:
                latest_scores.append(fbs[-1])
                type_scores.setdefault(q.payload.get("type", "other"), []).append(fbs[-1])
    mock_scores = [s.report["overall_score"] for a in apps_ for s in a.interviews if s.report]

    actions: list[NextAction] = []
    for a in apps_:
        actions += next_actions(a, now, a.resume_id in resumes_with_stories)
    actions.sort(key=lambda x: x.priority)

    return {
        "applications": len(apps_),
        "by_status": {s: counts.get(s, 0) for s in STATUSES},
        "upcoming": upcoming,
        "common_gaps": common_gaps,
        "practice": {
            "answers_scored": len(latest_scores),
            "avg_latest_score": round(mean(latest_scores), 1) if latest_scores else None,
            "by_question_type": {k: round(mean(v), 1) for k, v in type_scores.items()},
            "weakest_type": min(type_scores, key=lambda k: mean(type_scores[k])) if type_scores else None,
            "mock_interviews": len(mock_scores),
            "avg_mock_score": round(mean(mock_scores), 1) if mock_scores else None,
        },
        "pipeline": [
            {"application_id": a.id, "title": a.title, "status": a.status, "priority": a.priority,
             "match_score": compute_progress(a).match_score}
            for a in sorted(apps_, key=lambda a: (a.status in CLOSED, a.priority))
        ],
        "next_actions": [x.model_dump() for x in actions[:12]],
    }
