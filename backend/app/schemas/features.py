"""扩展功能的数据结构：简历体检、STAR 故事库、求职文书、多轮模拟面试、公司调研、仪表盘。

与 domain.py 一致：*LLM 是模型输出，其余是经过校验 / 计算后的最终结果。
"""

from typing import Literal

from pydantic import BaseModel, Field

from app.schemas.domain import Level, _Lenient

# ---------- 简历体检 ----------

HealthCategory = Literal["structure", "content", "quantification", "wording", "keywords", "format", "consistency"]


class HealthIssueLLM(_Lenient):
    severity: Level = "medium"
    category: HealthCategory = "content"
    excerpt: str = ""
    problem: str
    suggestion: str


class HealthReviewLLM(_Lenient):
    issues: list[HealthIssueLLM] = Field(default_factory=list)
    summary: str = ""


class HealthIssue(HealthIssueLLM):
    source: Literal["rule", "llm"]
    excerpt_verified: bool = True


class BulletStat(BaseModel):
    text: str
    length: int
    quantified: bool
    weak_opening: bool
    too_long: bool


class KeywordCoverage(BaseModel):
    jd_title: str
    covered: list[str]
    missing: list[str]
    rate: float


class ResumeHealth(BaseModel):
    score: float
    sub_scores: dict[str, float]
    stats: dict[str, float | int | bool]
    sections_found: list[str]
    sections_missing: list[str]
    bullets: list[BulletStat]
    keyword_coverage: KeywordCoverage | None
    issues: list[HealthIssue]
    summary: str


# ---------- STAR 故事库 ----------

Competency = Literal[
    "leadership", "teamwork", "communication", "problem_solving", "conflict", "failure", "initiative",
    "analytical", "learning", "pressure", "customer_focus", "innovation",
]
ALL_COMPETENCIES: list[str] = list(Competency.__args__)  # type: ignore[attr-defined]


class StoryLLM(_Lenient):
    title: str
    source_excerpt: str = Field("", description="故事依据的简历原文片段")
    situation: str = ""
    task: str = ""
    action: str = ""
    result: str = ""
    competencies: list[Competency] = Field(default_factory=list)
    missing_details: list[str] = Field(default_factory=list)
    suitable_questions: list[str] = Field(default_factory=list)


class StoriesLLM(_Lenient):
    stories: list[StoryLLM]


class StoryPayload(StoryLLM):
    source_verified: bool = False
    unsupported_numbers: list[str] = Field(default_factory=list)


# ---------- 求职文书 ----------

WritingKind = Literal["cover_letter", "self_intro", "thank_you", "referral_request", "elevator_pitch"]


class FactLLM(_Lenient):
    claim: str
    resume_excerpt: str = ""


class WritingLLM(_Lenient):
    title: str = ""
    content: str
    facts_used: list[FactLLM] = Field(default_factory=list)
    placeholders: list[str] = Field(default_factory=list)
    tips: list[str] = Field(default_factory=list)


class Fact(FactLLM):
    verified: bool


class WritingResult(BaseModel):
    kind: WritingKind
    title: str
    content: str
    char_count: int
    word_count: int
    est_speaking_seconds: int
    target_seconds: int | None = None
    facts_used: list[Fact]
    unverified_facts: int
    unsupported_numbers: list[str]
    placeholders: list[str]
    tips: list[str]


# ---------- 多轮模拟面试 ----------


class TurnEvalLLM(_Lenient):
    score: int = Field(3, ge=1, le=5)
    notes: str = ""
    answer_excerpt: str = ""


class InterviewerTurnLLM(_Lenient):
    evaluation: TurnEvalLLM = Field(default_factory=TurnEvalLLM)
    decision: Literal["follow_up", "next"] = "next"
    message: str


class PerQuestionLLM(_Lenient):
    index: int
    comment: str = ""
    better_answer_hint: str = ""


class InterviewReportLLM(_Lenient):
    overall_comment: str
    strengths: list[str] = Field(default_factory=list)
    weaknesses: list[str] = Field(default_factory=list)
    per_question: list[PerQuestionLLM] = Field(default_factory=list)
    top_improvements: list[str] = Field(default_factory=list)
    readiness: Literal["not_ready", "almost_ready", "ready"] = "almost_ready"


class QuestionScore(BaseModel):
    index: int
    question: str
    type: str
    score: float
    follow_ups: int
    comment: str
    better_answer_hint: str


class InterviewReport(BaseModel):
    overall_score: float
    readiness: Literal["not_ready", "almost_ready", "ready"]
    by_type: dict[str, float]
    questions: list[QuestionScore]
    strengths: list[str]
    weaknesses: list[str]
    top_improvements: list[str]
    overall_comment: str
    answered: int
    total_candidate_chars: int
    duration_seconds: int


# ---------- 公司与岗位调研 ----------


class NewsLLM(_Lenient):
    title: str
    url: str
    date: str = ""
    summary: str = ""


class SourcedPointLLM(_Lenient):
    point: str
    url: str = ""


class MarketSkillLLM(_Lenient):
    skill: str
    evidence: str = ""


class CompanyBriefLLM(_Lenient):
    company: str = ""
    overview: str = ""
    business: list[str] = Field(default_factory=list)
    recent_news: list[NewsLLM] = Field(default_factory=list)
    culture: list[SourcedPointLLM] = Field(default_factory=list)
    interview_process: list[SourcedPointLLM] = Field(default_factory=list)
    interview_experiences: list[SourcedPointLLM] = Field(default_factory=list)
    market_skills: list[MarketSkillLLM] = Field(default_factory=list)
    questions_to_ask: list[str] = Field(default_factory=list)
    talking_points: list[str] = Field(default_factory=list)


class MarketSkill(MarketSkillLLM):
    in_resume: bool
    in_jd: bool


class SourcedPoint(SourcedPointLLM):
    url_verified: bool


class CompanyBrief(BaseModel):
    company: str
    overview: str
    business: list[str]
    recent_news: list[NewsLLM]
    culture: list[SourcedPoint]
    interview_process: list[SourcedPoint]
    interview_experiences: list[SourcedPoint]
    market_skills: list[MarketSkill]
    resume_gaps_from_market: list[str]
    questions_to_ask: list[str]
    talking_points: list[str]
    sources: list[dict]
    dropped_links: int
    disclaimer: str


# ---------- 仪表盘 ----------


class NextAction(BaseModel):
    priority: int = Field(description="1 最高")
    application_id: str | None
    kind: str
    message: str
    endpoint: str | None = Field(None, description="建议调用的接口，前端可做成按钮")

