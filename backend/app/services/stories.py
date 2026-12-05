"""STAR 故事库：从简历提炼行为面试故事，统计能力覆盖，并为题目推荐合适的故事。"""

import re

from sqlalchemy.orm import Session

from app.agent.tools.skills import guidance
from app.db.models import Document, Story, Workspace
from app.llm import prompts_ext
from app.llm.prompts import with_guidance
from app.schemas.features import ALL_COMPETENCIES, StoriesLLM, StoryPayload
from app.services.grounding import find_unsupported_numbers, verify_excerpt
from app.services.textutil import keywords, normalize_for_match
from app.services.usage import TrackedLLM

# 题目文本 → 考察的能力。用于给题目推荐故事和统计覆盖缺口
COMPETENCY_CUES = {
    "leadership": r"带领|领导|带队|主导|lead|led|leadership",
    "teamwork": r"团队|协作|合作|配合|team|collaborat",
    "communication": r"沟通|说服|表达|汇报|communicat|persuad|stakeholder",
    "problem_solving": r"解决|难题|困难|挑战|problem|challenge|obstacle",
    "conflict": r"冲突|分歧|意见不同|矛盾|conflict|disagree",
    "failure": r"失败|挫折|错误|教训|fail|mistake|setback",
    "initiative": r"主动|推动|自发|initiative|proactive|own",
    "analytical": r"分析|数据|指标|洞察|analy|data|metric",
    "learning": r"学习|新技术|快速上手|自学|learn|new skill",
    "pressure": r"压力|紧急|deadline|截止|多任务|pressure|tight",
    "customer_focus": r"用户|客户|需求方|customer|user|client",
    "innovation": r"创新|改进|优化|新方法|innovat|improv|creative",
}


def competencies_of(text: str) -> list[str]:
    return [c for c, pat in COMPETENCY_CUES.items() if re.search(pat, text, re.I)]


def generate_stories(db: Session, llm: TrackedLLM, ws: Workspace, resume: Document, *, replace: bool) -> list[Story]:
    g = guidance(llm.settings, "stories")
    raw = llm.chat_json(
        task="stories", system=with_guidance(prompts_ext.STORIES_SYSTEM, g.text), skills=g.used,
        user=prompts_ext.stories_user(resume.text, resume.language),
        schema=StoriesLLM, context={"resume_text": resume.text, "lang": resume.language}, temperature=0.0,
    )
    if replace:
        db.query(Story).filter(Story.resume_id == resume.id, Story.source == "generated").delete()
    rows = []
    for st in raw.stories[:6]:
        body = " ".join([st.situation, st.task, st.action, st.result])
        payload = StoryPayload(
            **st.model_dump(),
            source_verified=bool(st.source_excerpt) and verify_excerpt(st.source_excerpt, resume.text)[0],
            unsupported_numbers=find_unsupported_numbers(body, resume.text),
        )
        rows.append(Story(workspace_id=ws.id, resume_id=resume.id, payload=payload.model_dump()))
    db.add_all(rows)
    db.commit()
    return rows


def coverage(stories: list[Story]) -> dict:
    counts = {c: 0 for c in ALL_COMPETENCIES}
    for s in stories:
        for c in s.payload.get("competencies", []):
            if c in counts:
                counts[c] += 1
    # 行为面试最常考的能力，没有故事时提示补充
    core = ["teamwork", "problem_solving", "communication", "conflict", "failure", "leadership", "pressure"]
    return {"counts": counts, "missing_core": [c for c in core if counts[c] == 0]}


def recommend(stories: list[Story], question_text: str, limit: int = 3) -> list[dict]:
    wanted = set(competencies_of(question_text))
    q_kws = {normalize_for_match(k) for k in keywords(question_text, limit=10)} - {""}
    scored = []
    for s in stories:
        p = s.payload
        comp_hits = len(wanted & set(p.get("competencies", [])))
        body = normalize_for_match(" ".join([p.get("title", ""), p.get("situation", ""), p.get("action", "")]))
        kw_hits = sum(1 for k in q_kws if k in body)
        score = comp_hits * 2 + kw_hits
        if score:
            scored.append((score, s))
    scored.sort(key=lambda x: -x[0])
    return [{"story_id": s.id, "title": s.payload.get("title", ""), "score": sc,
             "competencies": s.payload.get("competencies", [])} for sc, s in scored[:limit]]
