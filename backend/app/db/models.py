"""数据模型。

层级：Workspace（匿名会话）→ Document（简历 / JD）→ Application（一次"简历×JD"投递）
→ MatchReport / Question → Answer → Feedback。删除 Workspace 会级联删除其全部数据。
"""

import uuid
from datetime import datetime, timezone

from sqlalchemy import JSON, DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.session import Base


def _uuid() -> str:
    return uuid.uuid4().hex


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)


class Workspace(TimestampMixin, Base):
    __tablename__ = "workspaces"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    consent_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    client_ip: Mapped[str | None] = mapped_column(String(64))

    documents: Mapped[list["Document"]] = relationship(back_populates="workspace", cascade="all, delete-orphan")
    applications: Mapped[list["Application"]] = relationship(
        back_populates="workspace", cascade="all, delete-orphan"
    )


class Document(TimestampMixin, Base):
    __tablename__ = "documents"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(16))  # resume | jd
    source: Mapped[str] = mapped_column(String(16))  # upload | text | url
    filename: Mapped[str | None] = mapped_column(String(255))
    source_url: Mapped[str | None] = mapped_column(String(2048))
    # 发给模型、做证据校验的都是这份文本（已脱敏）
    text: Mapped[str] = mapped_column(Text)
    pii_redactions: Mapped[dict] = mapped_column(JSON, default=dict)
    # 结构化解析结果（简历档案 / JD 要求清单），用户可修改
    structured: Mapped[dict | None] = mapped_column(JSON)
    language: Mapped[str] = mapped_column(String(8), default="zh")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    workspace: Mapped[Workspace] = relationship(back_populates="documents")


class Application(TimestampMixin, Base):
    __tablename__ = "applications"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"), index=True)
    resume_id: Mapped[str] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"))
    jd_id: Mapped[str] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"))
    title: Mapped[str] = mapped_column(String(255), default="")
    language: Mapped[str] = mapped_column(String(8), default="zh")
    # 投递跟踪
    status: Mapped[str] = mapped_column(String(16), default="preparing")
    priority: Mapped[int] = mapped_column(Integer, default=2)  # 1 高 / 2 中 / 3 低
    deadline: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    interview_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    job_url: Mapped[str | None] = mapped_column(String(2048))
    notes: Mapped[str | None] = mapped_column(Text)
    updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    workspace: Mapped[Workspace] = relationship(back_populates="applications")
    resume: Mapped[Document] = relationship(foreign_keys=[resume_id])
    jd: Mapped[Document] = relationship(foreign_keys=[jd_id])
    match_reports: Mapped[list["MatchReport"]] = relationship(
        back_populates="application", cascade="all, delete-orphan", order_by="MatchReport.created_at"
    )
    questions: Mapped[list["Question"]] = relationship(
        back_populates="application", cascade="all, delete-orphan", order_by="Question.position"
    )
    polish_results: Mapped[list["PolishResult"]] = relationship(
        back_populates="application", cascade="all, delete-orphan"
    )
    jobs: Mapped[list["Job"]] = relationship(back_populates="application", cascade="all, delete-orphan")
    practice_projects: Mapped[list["PracticeProject"]] = relationship(
        back_populates="application", cascade="all, delete-orphan", order_by="PracticeProject.created_at"
    )
    events: Mapped[list["ApplicationEvent"]] = relationship(
        back_populates="application", cascade="all, delete-orphan", order_by="ApplicationEvent.created_at"
    )
    writings: Mapped[list["Writing"]] = relationship(
        back_populates="application", cascade="all, delete-orphan", order_by="Writing.created_at"
    )
    interviews: Mapped[list["InterviewSession"]] = relationship(
        back_populates="application", cascade="all, delete-orphan", order_by="InterviewSession.created_at"
    )


class MatchReport(TimestampMixin, Base):
    __tablename__ = "match_reports"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    application_id: Mapped[str] = mapped_column(ForeignKey("applications.id", ondelete="CASCADE"), index=True)
    overall_score: Mapped[float] = mapped_column(Float)
    grounding_rate: Mapped[float] = mapped_column(Float)
    result: Mapped[dict] = mapped_column(JSON)
    prompt_version: Mapped[str] = mapped_column(String(32))
    model: Mapped[str] = mapped_column(String(128))

    application: Mapped[Application] = relationship(back_populates="match_reports")


class Question(TimestampMixin, Base):
    __tablename__ = "questions"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    application_id: Mapped[str] = mapped_column(ForeignKey("applications.id", ondelete="CASCADE"), index=True)
    match_report_id: Mapped[str | None] = mapped_column(ForeignKey("match_reports.id", ondelete="SET NULL"))
    batch_id: Mapped[str] = mapped_column(String(32), index=True)
    position: Mapped[int] = mapped_column(Integer)
    payload: Mapped[dict] = mapped_column(JSON)
    prompt_version: Mapped[str] = mapped_column(String(32))

    application: Mapped[Application] = relationship(back_populates="questions")
    answers: Mapped[list["Answer"]] = relationship(
        back_populates="question", cascade="all, delete-orphan", order_by="Answer.attempt_no"
    )


class Answer(TimestampMixin, Base):
    __tablename__ = "answers"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    question_id: Mapped[str] = mapped_column(ForeignKey("questions.id", ondelete="CASCADE"), index=True)
    attempt_no: Mapped[int] = mapped_column(Integer)
    text: Mapped[str] = mapped_column(Text)

    question: Mapped[Question] = relationship(back_populates="answers")
    feedback: Mapped["Feedback | None"] = relationship(
        back_populates="answer", cascade="all, delete-orphan", uselist=False
    )


class Feedback(TimestampMixin, Base):
    __tablename__ = "feedback"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    answer_id: Mapped[str] = mapped_column(ForeignKey("answers.id", ondelete="CASCADE"), unique=True)
    overall_score: Mapped[float] = mapped_column(Float)
    result: Mapped[dict] = mapped_column(JSON)
    prompt_version: Mapped[str] = mapped_column(String(32))
    model: Mapped[str] = mapped_column(String(128))

    answer: Mapped[Answer] = relationship(back_populates="feedback")


class PolishResult(TimestampMixin, Base):
    __tablename__ = "polish_results"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    application_id: Mapped[str] = mapped_column(ForeignKey("applications.id", ondelete="CASCADE"), index=True)
    result: Mapped[dict] = mapped_column(JSON)
    prompt_version: Mapped[str] = mapped_column(String(32))

    application: Mapped[Application] = relationship(back_populates="polish_results")


class Job(TimestampMixin, Base):
    """耗时较长的 Agent 任务（如能力提升计划）。events 按时间记录进度，供前端轮询或 SSE 展示。"""

    __tablename__ = "jobs"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"), index=True)
    application_id: Mapped[str | None] = mapped_column(ForeignKey("applications.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(32), index=True)
    status: Mapped[str] = mapped_column(String(16), default="queued")  # queued | running | succeeded | failed
    params: Mapped[dict] = mapped_column(JSON, default=dict)
    events: Mapped[list] = mapped_column(JSON, default=list)
    result: Mapped[dict | None] = mapped_column(JSON)
    error: Mapped[str | None] = mapped_column(String(500))
    prompt_version: Mapped[str] = mapped_column(String(32), default="")
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    application: Mapped[Application | None] = relationship(back_populates="jobs")


class PracticeProject(TimestampMixin, Base):
    """用户从提升计划中采纳的练手项目：计划 → 进行中 → 提交仓库核验 → 写入简历。"""

    __tablename__ = "practice_projects"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    application_id: Mapped[str] = mapped_column(ForeignKey("applications.id", ondelete="CASCADE"), index=True)
    source_job_id: Mapped[str | None] = mapped_column(String(32))
    proposal: Mapped[dict] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String(16), default="planned")  # planned | in_progress | done
    repo_url: Mapped[str | None] = mapped_column(String(512))
    verification: Mapped[dict | None] = mapped_column(JSON)
    applied_to_resume_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    application: Mapped[Application] = relationship(back_populates="practice_projects")


class ApplicationEvent(TimestampMixin, Base):
    """投递时间线：状态变更、备注、系统事件（生成报告、完成模拟面试等）。"""

    __tablename__ = "application_events"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    application_id: Mapped[str] = mapped_column(ForeignKey("applications.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(16))  # status | note | system
    message: Mapped[str] = mapped_column(Text)
    data: Mapped[dict] = mapped_column(JSON, default=dict)

    application: Mapped[Application] = relationship(back_populates="events")


class Story(TimestampMixin, Base):
    """STAR 故事库：从简历经历中提炼、可复用于行为面试的故事。挂在简历上，跨岗位共用。"""

    __tablename__ = "stories"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"), index=True)
    resume_id: Mapped[str] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"), index=True)
    payload: Mapped[dict] = mapped_column(JSON)
    source: Mapped[str] = mapped_column(String(16), default="generated")  # generated | user
    updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class Writing(TimestampMixin, Base):
    """求职文书：求职信、自我介绍、感谢信、内推邮件等。"""

    __tablename__ = "writings"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    application_id: Mapped[str] = mapped_column(ForeignKey("applications.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(32))
    params: Mapped[dict] = mapped_column(JSON, default=dict)
    result: Mapped[dict] = mapped_column(JSON)
    prompt_version: Mapped[str] = mapped_column(String(32))

    application: Mapped[Application] = relationship(back_populates="writings")


class InterviewSession(TimestampMixin, Base):
    """多轮模拟面试：面试官按题目计划提问，根据回答决定追问或换题，结束后生成整场报告。"""

    __tablename__ = "interview_sessions"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    application_id: Mapped[str] = mapped_column(ForeignKey("applications.id", ondelete="CASCADE"), index=True)
    mode: Mapped[str] = mapped_column(String(16))  # mixed | technical | behavioral
    persona: Mapped[str] = mapped_column(String(16))  # friendly | standard | pressure
    plan: Mapped[list] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String(16), default="active")  # active | finished
    current_index: Mapped[int] = mapped_column(Integer, default=0)
    followups_used: Mapped[int] = mapped_column(Integer, default=0)
    max_followups: Mapped[int] = mapped_column(Integer, default=2)
    report: Mapped[dict | None] = mapped_column(JSON)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    application: Mapped[Application] = relationship(back_populates="interviews")
    turns: Mapped[list["InterviewTurn"]] = relationship(
        back_populates="session", cascade="all, delete-orphan", order_by="InterviewTurn.seq"
    )


class InterviewTurn(TimestampMixin, Base):
    __tablename__ = "interview_turns"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    session_id: Mapped[str] = mapped_column(ForeignKey("interview_sessions.id", ondelete="CASCADE"), index=True)
    seq: Mapped[int] = mapped_column(Integer)
    role: Mapped[str] = mapped_column(String(16))  # interviewer | candidate
    content: Mapped[str] = mapped_column(Text)
    question_index: Mapped[int] = mapped_column(Integer)
    meta: Mapped[dict] = mapped_column(JSON, default=dict)

    session: Mapped[InterviewSession] = relationship(back_populates="turns")


class Conversation(TimestampMixin, Base):
    """求职助手对话。可绑定某个投递（助手就能读取并操作该投递的数据），也可以是通用对话。"""

    __tablename__ = "conversations"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"), index=True)
    application_id: Mapped[str | None] = mapped_column(ForeignKey("applications.id", ondelete="CASCADE"), index=True)
    title: Mapped[str] = mapped_column(String(255), default="新对话")

    messages: Mapped[list["ChatMessage"]] = relationship(
        back_populates="conversation", cascade="all, delete-orphan", order_by="ChatMessage.created_at"
    )


class ChatMessage(TimestampMixin, Base):
    __tablename__ = "chat_messages"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    conversation_id: Mapped[str] = mapped_column(ForeignKey("conversations.id", ondelete="CASCADE"), index=True)
    role: Mapped[str] = mapped_column(String(16))  # user | assistant
    content: Mapped[str] = mapped_column(Text)
    trace: Mapped[list] = mapped_column(JSON, default=list)  # 本轮调用过的工具及结果摘要

    conversation: Mapped[Conversation] = relationship(back_populates="messages")


class Rating(TimestampMixin, Base):
    """用户对某个输出的 1–5 分评价，用于统计满意度 / 题目相关性 / 反馈可操作性。"""

    __tablename__ = "ratings"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"), index=True)
    target_type: Mapped[str] = mapped_column(String(32))  # match_report | question | feedback | polish | overall
    target_id: Mapped[str | None] = mapped_column(String(32))
    dimension: Mapped[str] = mapped_column(String(32), default="overall")
    score: Mapped[int] = mapped_column(Integer)
    comment: Mapped[str | None] = mapped_column(Text)


class LLMCall(TimestampMixin, Base):
    """每次模型调用的用量记录。不关联外键：会话删除后仍保留匿名统计。"""

    __tablename__ = "llm_calls"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    workspace_id: Mapped[str | None] = mapped_column(String(32), index=True)
    task: Mapped[str] = mapped_column(String(32), index=True)
    model: Mapped[str] = mapped_column(String(128))
    prompt_tokens: Mapped[int] = mapped_column(Integer, default=0)
    completion_tokens: Mapped[int] = mapped_column(Integer, default=0)
    latency_ms: Mapped[int] = mapped_column(Integer, default=0)
    success: Mapped[bool] = mapped_column(default=True)
    cached: Mapped[bool] = mapped_column(default=False)
    error: Mapped[str | None] = mapped_column(String(500))
    skills: Mapped[list | None] = mapped_column(JSON)  # 注入提示词的技能指南版本，如 interview-playbooks@1:references/data-analyst.md


class LLMCache(TimestampMixin, Base):
    """确定性任务（temperature=0）的结果缓存。按会话隔离，删除会话时一并删除，不跨用户复用。"""

    __tablename__ = "llm_cache"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"), index=True)
    task: Mapped[str] = mapped_column(String(32))
    value: Mapped[dict] = mapped_column(JSON)
