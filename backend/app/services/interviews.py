"""多轮模拟面试：按题目计划提问 → 每次回答后由面试官评估并决定追问或换题 → 结束后生成整场复盘。

追问次数、题目推进、分数汇总都由代码控制，模型只负责"说什么"和单轮评估，避免面试失控或无限追问。
"""

from collections import defaultdict
from statistics import mean

from sqlalchemy.orm import Session

from app.agent.tools.skills import guidance, jd_text_for_role
from app.core.config import Settings
from app.core.errors import Conflict
from app.db.models import Application, InterviewSession, InterviewTurn, utcnow
from app.llm import prompts_ext
from app.llm.prompts import with_guidance
from app.schemas.features import InterviewerTurnLLM, InterviewReport, InterviewReportLLM, QuestionScore
from app.services import applications as apps
from app.services.actions import log_event
from app.services.documents import ensure_parsed
from app.services.grounding import verify_excerpt
from app.services.matching import summarize_for_questions
from app.services.questions import generate_questions
from app.services.textutil import normalize_for_match
from app.services.usage import TrackedLLM

MODE_TYPES = {
    "technical": ["technical", "resume_deep_dive", "gap_probe"],
    "behavioral": ["behavioral", "situational", "resume_deep_dive"],
    "mixed": None,
}


def _job(app: Application) -> str:
    return (app.jd.structured or {}).get("job_title") or app.title


def start(db: Session, llm: TrackedLLM, settings: Settings, app: Application, *, mode: str, persona: str,
          num_questions: int, max_followups: int, use_existing: bool) -> InterviewSession:
    plan: list[dict] = []
    if use_existing:
        plan = [q.payload for q in apps.current_questions(app)][:num_questions]
    if len(plan) < num_questions:
        report = apps.latest_match(app)
        generated = generate_questions(
            llm, settings, resume_text=app.resume.text, jd_structured=ensure_parsed(db, llm, app.jd),
            match_summary=summarize_for_questions(report.result) if report else None,
            count=num_questions - len(plan), lang=app.language, focus_types=MODE_TYPES[mode],
            extra="这是一场连续的模拟面试，题目按由浅入深排列。",
            avoid=[p["question"] for p in plan],
        )
        plan += [q.model_dump() for q in generated]
    session = InterviewSession(application_id=app.id, mode=mode, persona=persona, plan=plan,
                               max_followups=max_followups)
    db.add(session)
    db.flush()
    opening = prompts_ext.interview_opening(persona, _job(app), plan[0]["question"], app.language)
    db.add(InterviewTurn(session_id=session.id, seq=1, role="interviewer", content=opening, question_index=0,
                         meta={"kind": "question"}))
    db.commit()
    db.refresh(session)
    return session


def reply(db: Session, llm: TrackedLLM, settings: Settings, session: InterviewSession, text: str) -> InterviewSession:
    if session.status != "active":
        raise Conflict("面试已结束，可查看复盘报告或开始新的一场")
    app = session.application
    idx = session.current_index
    question = session.plan[idx]
    seq = len(session.turns) + 1
    exchange = [{"role": t.role, "content": t.content} for t in session.turns if t.question_index == idx]
    exchange.append({"role": "candidate", "content": text})
    can_follow = session.followups_used < session.max_followups
    next_q = session.plan[idx + 1]["question"] if idx + 1 < len(session.plan) else None

    g = guidance(settings, "interviewer_turn", job_title=_job(app), jd_text=jd_text_for_role(app.jd.structured or {}),
                 question_type=question.get("type", ""))
    out = llm.chat_json(
        task="interviewer_turn", skills=g.used,
        system=with_guidance(prompts_ext.interviewer_system(session.persona, _job(app), app.language), g.text),
        user=prompts_ext.interviewer_user(question, exchange, next_q, can_follow, app.resume.text),
        schema=InterviewerTurnLLM,
        context={"answer": text, "can_follow_up": can_follow, "next_question": next_q, "lang": app.language},
        temperature=0.5,
    )
    # 模型调用结束后再写库：调用期间不持有写事务，避免 SQLite 锁住用量记录等其他写入
    ev = out.evaluation
    excerpt_ok = bool(ev.answer_excerpt) and verify_excerpt(ev.answer_excerpt, text)[0]
    db.add(InterviewTurn(session_id=session.id, seq=seq, role="candidate", content=text, question_index=idx, meta={
        "score": ev.score, "notes": ev.notes, "answer_excerpt": ev.answer_excerpt if excerpt_ok else "",
        "follow_up_round": session.followups_used}))

    decision = out.decision if (out.decision == "next" or can_follow) else "next"
    message = out.message.strip()
    if decision == "follow_up":
        session.followups_used += 1
        db.add(InterviewTurn(session_id=session.id, seq=seq + 1, role="interviewer", content=message,
                             question_index=idx, meta={"kind": "follow_up"}))
    elif next_q:
        session.current_index = idx + 1
        session.followups_used = 0
        # 模型偶尔只说过渡语、漏了下一题，这里补上
        if normalize_for_match(next_q)[:20] not in normalize_for_match(message):
            message = f"{message}\n{next_q}".strip()
        db.add(InterviewTurn(session_id=session.id, seq=seq + 1, role="interviewer", content=message,
                             question_index=idx + 1, meta={"kind": "question"}))
    else:
        db.add(InterviewTurn(session_id=session.id, seq=seq + 1, role="interviewer", content=message,
                             question_index=idx, meta={"kind": "closing"}))
        db.commit()
        db.refresh(session)
        return finish(db, llm, session)
    db.commit()
    db.refresh(session)
    return session


def _readiness(score: float) -> str:
    return "ready" if score >= 75 else "almost_ready" if score >= 55 else "not_ready"


def finish(db: Session, llm: TrackedLLM, session: InterviewSession) -> InterviewSession:
    if session.status == "finished" and session.report:
        return session
    app = session.application
    by_q: dict[int, list[InterviewTurn]] = defaultdict(list)
    for t in session.turns:
        if t.role == "candidate":
            by_q[t.question_index].append(t)

    records = []
    for idx, turns in sorted(by_q.items()):
        scores = [t.meta.get("score", 3) for t in turns]
        q = session.plan[idx]
        records.append({
            "index": idx, "question": q["question"], "type": q.get("type", ""),
            "score": round(mean(scores) * 20, 1), "follow_ups": len(turns) - 1,
            "answers": [t.content[:800] for t in turns], "evaluations": [t.meta.get("notes", "") for t in turns],
        })

    if records:
        g = guidance(llm.settings, "interview_report")
        raw = llm.chat_json(
            task="interview_report", system=with_guidance(prompts_ext.INTERVIEW_REPORT_SYSTEM, g.text), skills=g.used,
            user=prompts_ext.interview_report_user(_job(app), records, app.language),
            schema=InterviewReportLLM, context={"records": records, "lang": app.language}, temperature=0.0,
        )
    else:
        raw = InterviewReportLLM(overall_comment="没有作答记录" if app.language == "zh" else "No answers recorded")
    comments = {p.index: p for p in raw.per_question}
    questions = [
        QuestionScore(index=r["index"], question=r["question"], type=r["type"], score=r["score"],
                      follow_ups=r["follow_ups"], comment=comments[r["index"]].comment if r["index"] in comments else "",
                      better_answer_hint=comments[r["index"]].better_answer_hint if r["index"] in comments else "")
        for r in records
    ]
    by_type: dict[str, list[float]] = defaultdict(list)
    for q in questions:
        by_type[q.type].append(q.score)
    overall = round(mean(q.score for q in questions), 1) if questions else 0.0
    cand_turns = [t for t in session.turns if t.role == "candidate"]
    first, last = session.turns[0].created_at, session.turns[-1].created_at
    report = InterviewReport(
        overall_score=overall, readiness=_readiness(overall) if questions else "not_ready",
        by_type={k: round(mean(v), 1) for k, v in by_type.items()}, questions=questions,
        strengths=raw.strengths, weaknesses=raw.weaknesses, top_improvements=raw.top_improvements,
        overall_comment=raw.overall_comment, answered=len(questions),
        total_candidate_chars=sum(len(t.content) for t in cand_turns),
        duration_seconds=int((last - first).total_seconds()),
    )
    session.report = report.model_dump()
    session.status = "finished"
    session.finished_at = utcnow()
    log_event(db, app, "system", f"完成模拟面试：{overall} 分（{len(questions)} 题）", session_id=session.id,
              score=overall)
    db.commit()
    db.refresh(session)
    return session
