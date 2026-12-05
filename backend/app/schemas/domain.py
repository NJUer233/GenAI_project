"""领域数据结构：模型输出（*LLM）与经过后处理的最终结果。

模型输出只承担"提取与判断"，分数等可计算的量一律由代码根据规则计算，保证可复现、可解释。
"""

from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

Category = Literal["hard_skill", "experience", "education", "soft_skill", "certification", "language", "other"]
Priority = Literal["must", "nice"]
MatchStatus = Literal["matched", "partial", "not_evidenced"]
QuestionType = Literal["technical", "behavioral", "resume_deep_dive", "gap_probe", "situational"]
Level = Literal["high", "medium", "low"]
Dimension = Literal["relevance", "specificity", "structure", "evidence"]


class _Lenient(BaseModel):
    """模型偶尔多给字段，忽略即可。"""

    model_config = {"extra": "ignore"}


# ---------- 文档解析 ----------


class EducationItem(_Lenient):
    school: str = ""
    degree: str = ""
    major: str = ""
    period: str = ""


class ExperienceItem(_Lenient):
    title: str = ""
    organization: str = ""
    period: str = ""
    bullets: list[str] = Field(default_factory=list)


class ResumeProfile(_Lenient):
    summary: str = ""
    education: list[EducationItem] = Field(default_factory=list)
    experiences: list[ExperienceItem] = Field(default_factory=list)
    projects: list[ExperienceItem] = Field(default_factory=list)
    skills: list[str] = Field(default_factory=list)
    certifications: list[str] = Field(default_factory=list)
    languages: list[str] = Field(default_factory=list)


class Requirement(_Lenient):
    id: str
    text: str
    category: Category = "other"
    priority: Priority = "must"
    keywords: list[str] = Field(default_factory=list)


class JDProfile(_Lenient):
    job_title: str = ""
    company: str = ""
    responsibilities: list[str] = Field(default_factory=list)
    requirements: list[Requirement] = Field(default_factory=list)

    @field_validator("requirements")
    @classmethod
    def _unique_ids(cls, v: list[Requirement]) -> list[Requirement]:
        seen: set[str] = set()
        for i, r in enumerate(v):
            if not r.id or r.id in seen:
                r.id = f"R{i + 1}"
            seen.add(r.id)
        return v


# ---------- F1 匹配 ----------


class EvidenceLLM(_Lenient):
    excerpt: str
    note: str = ""


class MatchItemLLM(_Lenient):
    requirement_id: str
    status: MatchStatus
    evidence: list[EvidenceLLM] = Field(default_factory=list)
    reasoning: str = ""


class SuggestionItem(_Lenient):
    priority: Level = "medium"
    requirement_ids: list[str] = Field(default_factory=list)
    action: str


class MatchLLM(_Lenient):
    items: list[MatchItemLLM]
    strengths: list[str] = Field(default_factory=list)
    suggestions: list[SuggestionItem] = Field(default_factory=list)
    summary: str = ""


class Evidence(BaseModel):
    excerpt: str
    note: str = ""
    verified: bool
    similarity: float


class MatchItem(BaseModel):
    requirement_id: str
    requirement: str
    category: Category
    priority: Priority
    status: MatchStatus
    model_status: MatchStatus
    downgraded: bool = Field(description="模型给出的证据在简历中找不到，状态被下调")
    evidence: list[Evidence]
    reasoning: str


class MatchResult(BaseModel):
    job_title: str
    company: str
    overall_score: float
    sub_scores: dict[str, float]
    counts: dict[str, int]
    grounding_rate: float = Field(description="模型引用的证据中能在简历原文找到的比例")
    items: list[MatchItem]
    strengths: list[str]
    gaps: list[str]
    suggestions: list[SuggestionItem]
    summary: str


# ---------- F2 面试题 ----------


class QuestionLLM(_Lenient):
    question: str
    type: QuestionType = "technical"
    why_asked: str
    answer_points: list[str] = Field(default_factory=list)
    linked_requirement_ids: list[str] = Field(default_factory=list)
    linked_resume_excerpt: str = ""
    difficulty: Literal["easy", "medium", "hard"] = "medium"


class QuestionsLLM(_Lenient):
    questions: list[QuestionLLM]


# ---------- F3 回答反馈 ----------


class DimensionScoreLLM(_Lenient):
    name: Dimension
    score: int = Field(ge=1, le=5)
    comment: str
    answer_excerpt: str = ""


class FeedbackLLM(_Lenient):
    dimensions: list[DimensionScoreLLM]
    strengths: list[str] = Field(default_factory=list)
    weaknesses: list[str] = Field(default_factory=list)
    covered_answer_points: list[str] = Field(default_factory=list)
    missed_answer_points: list[str] = Field(default_factory=list)
    revision_steps: list[SuggestionItem] = Field(default_factory=list)
    improved_answer_outline: str = ""
    follow_up_question: str = ""

    @model_validator(mode="after")
    def _all_dimensions(self) -> "FeedbackLLM":
        by_name = {dim.name: dim for dim in self.dimensions}
        missing = [n for n in ("relevance", "specificity", "structure", "evidence") if n not in by_name]
        if missing:
            raise ValueError(f"dimensions 缺少维度：{missing}")
        self.dimensions = list(by_name.values())
        return self


class DimensionScore(BaseModel):
    name: Dimension
    score: int
    comment: str
    answer_excerpt: str
    excerpt_verified: bool


class FeedbackResult(BaseModel):
    overall_score: float
    dimensions: list[DimensionScore]
    strengths: list[str]
    weaknesses: list[str]
    covered_answer_points: list[str]
    missed_answer_points: list[str]
    revision_steps: list[SuggestionItem]
    improved_answer_outline: str
    follow_up_question: str
    unsupported_numbers: list[str] = Field(description="示范提纲里出现、但回答和简历中都没有的数字，需要用户核实")
    delta_vs_previous: float | None = None


# ---------- 简历润色 ----------


class PolishItemLLM(_Lenient):
    original: str
    rewritten: str
    rationale: str = ""
    target_requirement_ids: list[str] = Field(default_factory=list)
    needs_user_input: list[str] = Field(default_factory=list)


class PolishLLM(_Lenient):
    items: list[PolishItemLLM]


class PolishItem(PolishItemLLM):
    unsupported_numbers: list[str]
    original_found_in_resume: bool


class PolishResultData(BaseModel):
    items: list[PolishItem]


# ---------- 能力提升计划（Agent 调研） ----------

ResourceType = Literal["repo", "doc", "course", "article", "video", "other"]


class ResourceLLM(_Lenient):
    title: str
    url: str
    type: ResourceType = "other"
    why: str = ""


class TargetLLM(_Lenient):
    requirement_id: str
    skill: str
    why_it_matters: str = ""
    resources: list[ResourceLLM] = Field(default_factory=list)


class MilestoneLLM(_Lenient):
    week: int = Field(ge=1)
    goal: str
    tasks: list[str] = Field(default_factory=list)


class ProjectProposalLLM(_Lenient):
    title: str
    summary: str
    covers_requirement_ids: list[str] = Field(default_factory=list)
    tech_stack: list[str] = Field(default_factory=list)
    difficulty: Literal["easy", "medium", "hard"] = "medium"
    estimated_hours: int = Field(20, ge=1, le=400)
    deliverables: list[str] = Field(default_factory=list)
    milestones: list[MilestoneLLM] = Field(default_factory=list)
    reference_repos: list[str] = Field(default_factory=list, description="owner/repo")
    resume_bullet_template: str = ""
    interview_talking_points: list[str] = Field(default_factory=list)


class UpskillPlanLLM(_Lenient):
    summary: str = ""
    targets: list[TargetLLM] = Field(default_factory=list)
    projects: list[ProjectProposalLLM] = Field(default_factory=list)
    schedule: list[MilestoneLLM] = Field(default_factory=list)


class Resource(BaseModel):
    title: str
    url: str
    type: ResourceType
    why: str


class RepoRef(BaseModel):
    full_name: str
    url: str
    description: str = ""
    stars: int = 0
    language: str | None = None
    topics: list[str] = Field(default_factory=list)
    license: str | None = None
    pushed_at: str | None = None
    stale: bool = Field(False, description="超过两年没有提交，内容可能过时")


class UpskillTarget(BaseModel):
    requirement_id: str
    requirement: str
    priority: Priority
    current_status: MatchStatus
    skill: str
    why_it_matters: str
    resources: list[Resource]


class ProjectProposal(BaseModel):
    id: str
    title: str
    summary: str
    covers_requirement_ids: list[str]
    tech_stack: list[str]
    difficulty: Literal["easy", "medium", "hard"]
    estimated_hours: int
    deliverables: list[str]
    milestones: list[MilestoneLLM]
    reference_repos: list[RepoRef]
    resume_bullet_template: str
    interview_talking_points: list[str]
    numbers_to_confirm: list[str] = Field(description="简历模板里的数字是目标而非事实，完成后需按实际结果填写")


class Provenance(BaseModel):
    tool_calls: int
    tools_used: dict[str, int]
    failed_tool_calls: int
    urls_seen: int
    resources_kept: int
    resources_dropped: int = Field(description="模型给出、但调研中从未出现过的链接，已丢弃")
    repos_dropped: int


class UpskillPlan(BaseModel):
    mode: Literal["close_gaps", "strengthen"]
    summary: str
    weekly_hours: int
    weeks: int
    targets: list[UpskillTarget]
    projects: list[ProjectProposal]
    reference_repos: list[RepoRef]
    schedule: list[MilestoneLLM]
    provenance: Provenance


# ---------- 练手项目核验 ----------


class DeliverableCheckLLM(_Lenient):
    deliverable: str
    status: Literal["evidenced", "partial", "not_found"]
    evidence_excerpt: str = ""
    comment: str = ""


class BulletLLM(_Lenient):
    text: str
    source_excerpt: str = ""


class ProjectVerifyLLM(_Lenient):
    deliverables: list[DeliverableCheckLLM] = Field(default_factory=list)
    resume_bullets: list[BulletLLM] = Field(default_factory=list)
    summary: str = ""
    next_steps: list[str] = Field(default_factory=list)


class DeliverableCheck(DeliverableCheckLLM):
    excerpt_verified: bool
    downgraded: bool


class VerifiedBullet(BaseModel):
    text: str
    source_excerpt: str
    source_verified: bool
    unsupported_numbers: list[str]


class ProjectVerification(BaseModel):
    repo: RepoRef
    languages: dict[str, float]
    recent_commits: int | None
    last_commit: str | None
    deliverables: list[DeliverableCheck]
    completion_rate: float
    resume_bullets: list[VerifiedBullet]
    summary: str
    next_steps: list[str]
    verified_at: str
