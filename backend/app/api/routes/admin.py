"""运维与评测接口（需 X-Admin-Key）：用量 / 成本统计、质量指标汇总、单提示词基线、清理过期数据。"""

from collections import Counter
from statistics import mean

from fastapi import APIRouter, Depends
from sqlalchemy import case, func
from sqlalchemy.orm import Session

from app.api.deps import get_llm_client, require_admin
from app.core.config import Settings, get_settings
from app.db.models import ChatMessage, Feedback, Job, LLMCall, MatchReport, PracticeProject, Rating
from app.db.session import get_db
from app.llm import prompts
from app.llm.client import LLMClient
from app.schemas.api import BaselineIn, BaselineOut
from app.services.retention import purge_expired
from app.services.usage import TrackedLLM

router = APIRouter(prefix="/admin", tags=["admin"], dependencies=[Depends(require_admin)])


@router.get("/usage", summary="按任务汇总模型调用量、延迟与估算成本")
def usage(db: Session = Depends(get_db), settings: Settings = Depends(get_settings)):
    rows = (
        db.query(
            LLMCall.task,
            func.count(LLMCall.id),
            func.sum(LLMCall.prompt_tokens),
            func.sum(LLMCall.completion_tokens),
            func.avg(LLMCall.latency_ms),
            func.sum(case((LLMCall.success.is_(False), 1), else_=0)),
            func.sum(case((LLMCall.cached.is_(True), 1), else_=0)),
        )
        .group_by(LLMCall.task)
        .all()
    )
    tasks, total_cost = [], 0.0
    for task, n, pt, ct, lat, fails, cached in rows:
        cost = (pt or 0) / 1e6 * settings.llm_price_input_per_m + (ct or 0) / 1e6 * settings.llm_price_output_per_m
        total_cost += cost
        tasks.append({
            "task": task, "calls": n, "failures": int(fails or 0), "cached": int(cached or 0),
            "prompt_tokens": int(pt or 0),
            "completion_tokens": int(ct or 0), "avg_latency_ms": round(lat or 0), "est_cost_rmb": round(cost, 4),
        })
    return {"tasks": tasks, "est_total_cost_rmb": round(total_cost, 4)}


@router.get("/metrics", summary="评测指标汇总：证据支撑率、评分分布、用户满意度")
def metrics(db: Session = Depends(get_db)):
    reports = db.query(MatchReport).all()
    grounding = [r.grounding_rate for r in reports]
    downgraded = sum(r.result["counts"].get("downgraded", 0) for r in reports)
    items = sum(len(r.result["items"]) for r in reports)
    fb_scores = [f.overall_score for f in db.query(Feedback).all()]

    def _ratings(target: str, dimension: str | None = None) -> dict:
        q = db.query(Rating.score).filter(Rating.target_type == target)
        if dimension:
            q = q.filter(Rating.dimension == dimension)
        scores = [s for (s,) in q.all()]
        return {
            "n": len(scores),
            "mean": round(mean(scores), 2) if scores else None,
            "share_ge_4": round(sum(s >= 4 for s in scores) / len(scores), 3) if scores else None,
        }

    plans = [j.result for j in db.query(Job).filter(Job.kind == "upskill_plan", Job.status == "succeeded")]
    n_jobs = db.query(Job).filter(Job.kind == "upskill_plan").count()
    kept = sum(p["provenance"]["resources_kept"] for p in plans)
    dropped = sum(p["provenance"]["resources_dropped"] for p in plans)
    verified = [p.verification["completion_rate"] for p in db.query(PracticeProject) if p.verification]

    # 技能指南的使用情况：固定流程注入了哪些（按版本），Agent 主动阅读了哪些
    injected = Counter(tag for (tags,) in db.query(LLMCall.skills).filter(LLMCall.skills.isnot(None)) for tag in tags or [])
    read: Counter = Counter()
    traces = [e for (evs,) in db.query(Job.events) for e in evs or [] if e.get("type") == "tool_call"]
    traces += [t for (tr,) in db.query(ChatMessage.trace).filter(ChatMessage.role == "assistant") for t in tr or []]
    for t in traces:
        if t.get("tool") == "read_skill":
            a = t.get("arguments") or {}
            read["/".join(x for x in (a.get("name"), a.get("reference")) if x)] += 1
    return {
        "skills": {"injected": dict(injected.most_common()), "read_by_agents": dict(read.most_common())},
        "upskill": {
            "plans_succeeded": len(plans),
            "plans_total": n_jobs,
            "avg_tool_calls": round(mean(p["provenance"]["tool_calls"] for p in plans), 1) if plans else None,
            "resource_link_survival": round(kept / (kept + dropped), 3) if kept + dropped else None,
            "projects_verified": len(verified),
            "avg_completion_rate": round(mean(verified), 3) if verified else None,
        },
        "match": {
            "reports": len(reports),
            "avg_grounding_rate": round(mean(grounding), 3) if grounding else None,
            "downgraded_items": downgraded,
            "total_items": items,
        },
        "feedback": {"n": len(fb_scores), "avg_score": round(mean(fb_scores), 1) if fb_scores else None},
        "user_ratings": {
            "question_relevance": _ratings("question"),
            "feedback_actionability": _ratings("feedback"),
            "match_report": _ratings("match_report"),
            "overall_satisfaction": _ratings("overall"),
        },
    }


@router.post("/baseline", response_model=BaselineOut, summary="单提示词基线（同模型、无结构化流程），供评测对比")
def baseline(
    body: BaselineIn,
    db: Session = Depends(get_db),
    client: LLMClient = Depends(get_llm_client),
    settings: Settings = Depends(get_settings),
):
    llm = TrackedLLM(client, db, None, settings)
    text, usage = llm.chat_text(
        task="baseline", system=None,
        user=prompts.baseline_user(body.task, body.resume_text, body.jd_text, body.question, body.answer),
    )
    return BaselineOut(
        task=body.task, output=text, model=usage.model,
        prompt_tokens=usage.prompt_tokens, completion_tokens=usage.completion_tokens,
    )


@router.post("/purge", summary="立即清理过期会话")
def purge(db: Session = Depends(get_db)):
    return {"deleted_workspaces": purge_expired(db)}
