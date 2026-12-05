"""求职文书：求职信、自我介绍、感谢信、内推私信、电梯演讲。每条关于候选人的事实都回查简历。"""

import re

from app.agent.tools.skills import guidance
from app.llm import prompts_ext
from app.llm.prompts import with_guidance
from app.schemas.features import Fact, WritingLLM, WritingResult
from app.services.grounding import find_unsupported_numbers, verify_excerpt
from app.services.usage import TrackedLLM

_PLACEHOLDER = re.compile(r"\[请补充[:：][^\]]*\]|\[please add[^\]]*\]", re.I)


def _counts(text: str, lang: str) -> tuple[int, int, int]:
    chars = len(re.sub(r"\s", "", text))
    words = len(re.findall(r"[A-Za-z]+(?:'[A-Za-z]+)?", text))
    # 中文口播约每分钟 220 字，英文约每分钟 140 词
    seconds = round(chars / 220 * 60) if lang == "zh" else round(words / 140 * 60)
    return chars, words, seconds


TIMED_KINDS = {"self_intro": None, "elevator_pitch": 30}


def _target_seconds(kind: str, params: dict) -> int | None:
    if kind not in TIMED_KINDS:
        return None
    return params.get("duration_seconds") or TIMED_KINDS[kind]


def write(llm: TrackedLLM, *, kind: str, resume_text: str, jd: dict, strengths: list[str], lang: str,
          params: dict) -> WritingResult:
    g = guidance(llm.settings, "writing")

    def _gen(p: dict) -> WritingLLM:
        return llm.chat_json(
            task="writing", system=with_guidance(prompts_ext.WRITING_SYSTEM, g.text), skills=g.used,
            user=prompts_ext.writing_user(kind, resume_text, jd, strengths, lang, p),
            schema=WritingLLM,
            context={"kind": kind, "resume_text": resume_text, "jd": jd, "lang": lang, "params": p},
            temperature=0.6,
        )

    raw = _gen(params)
    target = _target_seconds(kind, params)
    if target:
        # 口播稿超时 25% 以上时压缩重写一次（模型对字数的控制不稳定）
        seconds = _counts(_PLACEHOLDER.sub("", raw.content), lang)[2]
        if seconds > target * 1.25:
            limit = int(target / 60 * (220 if lang == "zh" else 140))
            unit = "字" if lang == "zh" else "词"
            note = f"上一版约 {seconds} 秒，超出 {target} 秒的时长要求。请保留最重要的亮点，压缩到 {limit} {unit}以内。"
            raw = _gen({**params, "extra_instruction": " ".join(x for x in (params.get("extra_instruction"), note) if x)})
    facts = [
        Fact(claim=f.claim, resume_excerpt=f.resume_excerpt,
             verified=bool(f.resume_excerpt) and verify_excerpt(f.resume_excerpt, resume_text)[0])
        for f in raw.facts_used
    ]
    placeholders = list(dict.fromkeys(raw.placeholders + _PLACEHOLDER.findall(raw.content)))
    chars, words, seconds = _counts(_PLACEHOLDER.sub("", raw.content), lang)
    extra_sources = [params.get("interview_notes") or "", params.get("extra_instruction") or ""]
    return WritingResult(
        kind=kind, title=raw.title, content=raw.content, char_count=chars, word_count=words,
        est_speaking_seconds=seconds, target_seconds=target, facts_used=facts, unverified_facts=sum(not f.verified for f in facts),
        unsupported_numbers=find_unsupported_numbers(raw.content, resume_text, *extra_sources),
        placeholders=placeholders, tips=raw.tips,
    )


def create_writing(db, llm: TrackedLLM, app, kind: str, params: dict):
    """生成并保存一篇文书（路由和求职助手共用）。"""
    from app.db.models import Writing
    from app.llm.prompts import VERSIONS
    from app.services.applications import latest_match
    from app.services.documents import ensure_parsed

    jd = ensure_parsed(db, llm, app.jd)
    report = latest_match(app)
    strengths = report.result.get("strengths", []) if report else []
    result = write(llm, kind=kind, resume_text=app.resume.text, jd=jd, strengths=strengths, lang=app.language,
                   params=params)
    w = Writing(application_id=app.id, kind=kind, params=params, result=result.model_dump(),
                prompt_version=VERSIONS["writing"])
    db.add(w)
    db.commit()
    return w
