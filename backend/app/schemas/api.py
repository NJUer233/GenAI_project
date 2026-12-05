"""HTTP 请求 / 响应模型。"""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, HttpUrl

from app.schemas.domain import FeedbackResult, MatchResult, PolishResultData, QuestionLLM, QuestionType

Language = Literal["zh", "en"]


class ORM(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# ---------- 会话 ----------


class SessionCreate(BaseModel):
    consent: bool = Field(description="用户已阅读并同意隐私说明，必须为 true")


class SessionOut(BaseModel):
    workspace_id: str
    token: str | None = Field(None, description="仅创建时返回一次，之后放在 Authorization: Bearer 头里")
    expires_at: datetime


# ---------- 文档 ----------


class DocumentTextIn(BaseModel):
    kind: Literal["resume", "jd"]
    text: str = Field(min_length=20)
    parse: bool = True


class DocumentUrlIn(BaseModel):
    url: HttpUrl
    parse: bool = True


class DocumentPatch(BaseModel):
    text: str | None = Field(None, min_length=20)
    structured: dict | None = None


class DocumentOut(ORM):
    id: str
    kind: str
    source: str
    filename: str | None
    source_url: str | None
    text: str
    pii_redactions: dict
    structured: dict | None
    language: str
    created_at: datetime
    updated_at: datetime


# ---------- 投递 ----------


AppStatus = Literal["wishlist", "preparing", "applied", "interviewing", "offer", "rejected", "withdrawn"]


class ApplicationCreate(BaseModel):
    resume_id: str
    jd_id: str
    title: str | None = None
    language: Language | None = Field(None, description="输出语言，缺省按 JD 自动判断")
    status: AppStatus = "preparing"
    priority: int = Field(2, ge=1, le=3)
    deadline: datetime | None = None
    interview_at: datetime | None = None
    job_url: str | None = None
    notes: str | None = Field(None, max_length=5000)


class ApplicationPatch(BaseModel):
    title: str | None = Field(None, max_length=255)
    status: AppStatus | None = None
    priority: int | None = Field(None, ge=1, le=3)
    deadline: datetime | None = None
    interview_at: datetime | None = None
    job_url: str | None = None
    notes: str | None = Field(None, max_length=5000)


class ApplicationOut(ORM):
    id: str
    resume_id: str
    jd_id: str
    title: str
    language: str
    status: str
    priority: int
    deadline: datetime | None
    interview_at: datetime | None
    job_url: str | None
    notes: str | None
    created_at: datetime


class ProgressOut(BaseModel):
    match_score: float | None
    match_versions: int
    questions_total: int
    questions_answered: int
    attempts_total: int
    avg_latest_feedback: float | None
    avg_first_feedback: float | None
    improvement: float | None = Field(description="各题最新一次与第一次得分之差的平均值")


class ApplicationDetail(ApplicationOut):
    progress: ProgressOut


# ---------- F1 ----------


class MatchReportOut(ORM):
    id: str
    application_id: str
    overall_score: float
    grounding_rate: float
    result: MatchResult
    prompt_version: str
    model: str
    created_at: datetime


# ---------- F2 ----------


class QuestionsCreate(BaseModel):
    count: int = Field(5, ge=1, le=10)
    focus_types: list[QuestionType] | None = Field(None, description="只出这些题型；缺省按缺口与要求自动分配")
    extra_instruction: str | None = Field(None, max_length=500)


class QuestionOut(ORM):
    id: str
    batch_id: str
    position: int
    payload: QuestionLLM
    created_at: datetime


class QuestionRegenerate(BaseModel):
    extra_instruction: str | None = Field(None, max_length=500)


# ---------- F3 ----------


class AnswerCreate(BaseModel):
    text: str = Field(min_length=10, max_length=8000)


class FeedbackOut(ORM):
    id: str
    overall_score: float
    result: FeedbackResult
    prompt_version: str
    model: str
    created_at: datetime


class AnswerOut(ORM):
    id: str
    question_id: str
    attempt_no: int
    text: str
    created_at: datetime
    feedback: FeedbackOut | None


# ---------- 润色 ----------


class PolishCreate(BaseModel):
    bullets: list[str] | None = Field(None, description="待润色的简历条目；缺省自动挑选与 JD 关联最强的条目")
    target_requirement_ids: list[str] | None = None
    max_items: int = Field(5, ge=1, le=15)


class PolishOut(ORM):
    id: str
    result: PolishResultData
    prompt_version: str
    created_at: datetime


# ---------- 评价 ----------


class RatingCreate(BaseModel):
    target_type: Literal["match_report", "question", "feedback", "polish", "overall"]
    target_id: str | None = None
    dimension: Literal["overall", "relevance", "actionability", "accuracy", "satisfaction"] = "overall"
    score: int = Field(ge=1, le=5)
    comment: str | None = Field(None, max_length=2000)


class RatingOut(ORM):
    id: str
    target_type: str
    target_id: str | None
    dimension: str
    score: int
    created_at: datetime


# ---------- 评测 / 管理 ----------


class BaselineIn(BaseModel):
    task: Literal["match", "questions", "feedback"]
    resume_text: str
    jd_text: str
    question: str | None = None
    answer: str | None = None
    language: Language = "zh"


class BaselineOut(BaseModel):
    task: str
    output: str
    model: str
    prompt_tokens: int
    completion_tokens: int


# ---------- 能力提升（Agent） ----------


class UpskillPlanCreate(BaseModel):
    requirement_ids: list[str] | None = Field(None, description="只针对这些要求；缺省自动挑选缺口")
    weekly_hours: int = Field(8, ge=1, le=40)
    weeks: int = Field(4, ge=1, le=12)
    extra_instruction: str | None = Field(None, max_length=500)


class JobOut(ORM):
    id: str
    kind: str
    status: Literal["queued", "running", "succeeded", "failed"]
    application_id: str | None
    params: dict
    events: list[dict]
    result: dict | None
    error: str | None
    prompt_version: str
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None


class ProjectAdopt(BaseModel):
    plan_job_id: str
    proposal_id: str = Field(description="计划中的项目编号，如 P1")


class ProjectPatch(BaseModel):
    status: Literal["planned", "in_progress", "done"] | None = None
    repo_url: HttpUrl | None = None


class ProjectVerifyIn(BaseModel):
    repo_url: HttpUrl | None = Field(None, description="GitHub 仓库链接；缺省使用已登记的链接")


class ApplyToResumeIn(BaseModel):
    bullets: list[str] = Field(min_length=1, max_length=5, description="要写入简历的条目，可在核验结果基础上修改")


class ProjectOut(ORM):
    id: str
    application_id: str
    source_job_id: str | None
    proposal: dict
    status: str
    repo_url: str | None
    verification: dict | None
    applied_to_resume_at: datetime | None
    created_at: datetime
    updated_at: datetime


class ToolInfo(BaseModel):
    name: str
    description: str
    source: str


# ---------- 投递跟踪 ----------


class EventCreate(BaseModel):
    message: str = Field(min_length=1, max_length=2000)


class EventOut(ORM):
    id: str
    kind: str
    message: str
    data: dict
    created_at: datetime


# ---------- 简历体检 / 故事库 / 文书 ----------


class HealthIn(BaseModel):
    jd_id: str | None = Field(None, description="可选，提供时额外检查 JD 关键词覆盖")


class StoriesCreate(BaseModel):
    replace: bool = Field(True, description="替换之前自动生成的故事（用户手动编辑 / 新增的保留）")


class StoryIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    situation: str = ""
    task: str = ""
    action: str = ""
    result: str = ""
    competencies: list[str] = Field(default_factory=list)
    suitable_questions: list[str] = Field(default_factory=list)


class StoryOut(ORM):
    id: str
    resume_id: str
    payload: dict
    source: str
    created_at: datetime


class WritingCreate(BaseModel):
    kind: Literal["cover_letter", "self_intro", "thank_you", "referral_request", "elevator_pitch"]
    duration_seconds: int | None = Field(None, ge=15, le=600, description="自我介绍时长，默认 60 秒")
    recipient: str | None = Field(None, max_length=200)
    interview_notes: str | None = Field(None, max_length=3000, description="感谢信用：面试中聊到的内容")
    tone: str | None = Field(None, max_length=100)
    extra_instruction: str | None = Field(None, max_length=500)


class WritingOut(ORM):
    id: str
    application_id: str
    kind: str
    params: dict
    result: dict
    prompt_version: str
    created_at: datetime


# ---------- 多轮模拟面试 ----------


class InterviewCreate(BaseModel):
    mode: Literal["mixed", "technical", "behavioral"] = "mixed"
    persona: Literal["friendly", "standard", "pressure"] = "standard"
    num_questions: int = Field(5, ge=1, le=10)
    max_followups: int = Field(2, ge=0, le=3, description="每题最多追问次数")
    use_existing_questions: bool = Field(False, description="优先使用已生成的题目")


class InterviewReply(BaseModel):
    text: str = Field(min_length=1, max_length=6000)


class TurnOut(ORM):
    seq: int
    role: str
    content: str
    question_index: int
    meta: dict
    created_at: datetime


class InterviewOut(ORM):
    id: str
    application_id: str
    mode: str
    persona: str
    status: str
    current_index: int
    plan: list[dict]
    turns: list[TurnOut]
    report: dict | None
    created_at: datetime
    finished_at: datetime | None


# ---------- 公司调研 ----------


class CompanyResearchCreate(BaseModel):
    company: str | None = Field(None, max_length=200, description="缺省使用 JD 中识别出的公司")
    extra_instruction: str | None = Field(None, max_length=500)


# ---------- 求职助手对话 ----------


class ConversationCreate(BaseModel):
    application_id: str | None = Field(None, description="绑定投递后，助手默认操作这个投递")
    title: str | None = Field(None, max_length=255)


class MessageCreate(BaseModel):
    text: str = Field(min_length=1, max_length=4000)
    stream: bool = Field(False, description="true 时以 SSE 推送工具调用过程与最终回答")


class MessageOut(ORM):
    id: str
    role: str
    content: str
    trace: list[dict]
    created_at: datetime


class ConversationOut(ORM):
    id: str
    application_id: str | None
    title: str
    created_at: datetime


class ConversationDetail(ConversationOut):
    messages: list[MessageOut]
