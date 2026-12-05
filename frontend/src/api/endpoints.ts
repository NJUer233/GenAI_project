// 后端接口的类型化封装（前缀 /api/v1）
import { http } from "./client";
import type {
  Answer, Application, AppStatus, CompanyBrief, ConversationDetail, Conversation, Dashboard, DocumentOut,
  EventOut, Interview, InterviewMode, Job, MatchReport, Message, Meta, Persona, PolishOut, Project, Question,
  QuestionType, ResumeHealth, SessionOut, StoriesOut, Story, StoryIn, StoryRecommendation, UpskillPlan, Writing,
  WritingKind,
} from "./types";

const q = (params: Record<string, string | undefined>) => {
  const s = new URLSearchParams(Object.entries(params).filter(([, v]) => v) as [string, string][]).toString();
  return s ? `?${s}` : "";
};

export interface ApplicationInput {
  resume_id: string;
  jd_id: string;
  title?: string | null;
  status?: AppStatus;
  priority?: number;
  deadline?: string | null;
  interview_at?: string | null;
  job_url?: string | null;
  notes?: string | null;
}

export const api = {
  meta: () => http.get<Meta>("/meta"),

  // 会话
  createSession: () => http.post<SessionOut>("/sessions", { consent: true }),
  me: () => http.get<SessionOut>("/sessions/me"),
  deleteSession: () => http.del("/sessions/me"),
  exportData: () => http.download("/sessions/me/export", "careerpilot-export.json"),

  // 文档
  listDocuments: (kind?: "resume" | "jd") => http.get<DocumentOut[]>(`/documents${q({ kind })}`),
  getDocument: (id: string) => http.get<DocumentOut>(`/documents/${id}`),
  createTextDocument: (kind: "resume" | "jd", text: string) =>
    http.post<DocumentOut>("/documents/text", { kind, text, parse: true }),
  createUrlDocument: (url: string) => http.post<DocumentOut>("/documents/url", { url, parse: true }),
  uploadDocument: (kind: "resume" | "jd", file: File) => {
    const f = new FormData();
    f.append("kind", kind);
    f.append("parse", "true");
    f.append("file", file);
    return http.upload<DocumentOut>("/documents/upload", f);
  },
  patchDocument: (id: string, body: { text?: string; structured?: unknown }) =>
    http.patch<DocumentOut>(`/documents/${id}`, body),
  parseDocument: (id: string) => http.post<DocumentOut>(`/documents/${id}/parse`),
  deleteDocument: (id: string) => http.del(`/documents/${id}`),

  // 投递与跟踪
  listApplications: () => http.get<Application[]>("/applications"),
  getApplication: (id: string) => http.get<Application>(`/applications/${id}`),
  createApplication: (body: ApplicationInput) => http.post<Application>("/applications", body),
  patchApplication: (id: string, body: Partial<ApplicationInput>) => http.patch<Application>(`/applications/${id}`, body),
  deleteApplication: (id: string) => http.del(`/applications/${id}`),
  listEvents: (id: string) => http.get<EventOut[]>(`/applications/${id}/events`),
  addEvent: (id: string, message: string) => http.post<EventOut>(`/applications/${id}/events`, { message }),
  dashboard: () => http.get<Dashboard>("/dashboard"),
  downloadReport: (id: string, format: "markdown" | "html") =>
    http.download(`/applications/${id}/report?format=${format}`, "careerpilot-report.md", format === "html"),

  // 匹配
  runMatch: (id: string) => http.post<MatchReport>(`/applications/${id}/match`),
  getMatch: (id: string) => http.get<MatchReport>(`/applications/${id}/match`),
  matchHistory: (id: string) => http.get<MatchReport[]>(`/applications/${id}/match/history`),

  // 面试题与反馈
  listQuestions: (id: string) => http.get<Question[]>(`/applications/${id}/questions`),
  generateQuestions: (id: string, body: { count: number; focus_types?: QuestionType[] | null; extra_instruction?: string | null }) =>
    http.post<Question[]>(`/applications/${id}/questions`, body),
  regenerateQuestion: (qid: string, extra?: string) =>
    http.post<Question>(`/questions/${qid}/regenerate`, { extra_instruction: extra || null }),
  listAnswers: (qid: string) => http.get<Answer[]>(`/questions/${qid}/answers`),
  answer: (qid: string, text: string) => http.post<Answer>(`/questions/${qid}/answers`, { text }),
  questionStories: (qid: string) =>
    http.get<{ question: string; recommendations: StoryRecommendation[] }>(`/questions/${qid}/stories`),

  // 简历体检 / 润色 / 故事库
  health: (resumeId: string, jdId?: string) => http.post<ResumeHealth>(`/documents/${resumeId}/health`, { jd_id: jdId ?? null }),
  polish: (id: string, body: { max_items: number; target_requirement_ids?: string[] | null }) =>
    http.post<PolishOut>(`/applications/${id}/polish`, body),
  listStories: (resumeId: string) => http.get<StoriesOut>(`/documents/${resumeId}/stories`),
  generateStories: (resumeId: string, replace: boolean) =>
    http.post<Story[]>(`/documents/${resumeId}/stories`, { replace }),
  addStory: (resumeId: string, body: StoryIn) => http.post<Story>(`/documents/${resumeId}/stories/manual`, body),
  updateStory: (storyId: string, body: StoryIn) => http.put<Story>(`/stories/${storyId}`, body),
  deleteStory: (storyId: string) => http.del(`/stories/${storyId}`),

  // 文书
  listWritings: (id: string) => http.get<Writing[]>(`/applications/${id}/writings`),
  createWriting: (
    id: string,
    body: { kind: WritingKind; duration_seconds?: number | null; recipient?: string | null; interview_notes?: string | null; tone?: string | null; extra_instruction?: string | null },
  ) => http.post<Writing>(`/applications/${id}/writings`, body),
  deleteWriting: (wid: string) => http.del(`/writings/${wid}`),

  // 模拟面试
  listInterviews: (id: string) => http.get<Interview[]>(`/applications/${id}/interviews`),
  getInterview: (sid: string) => http.get<Interview>(`/interviews/${sid}`),
  startInterview: (
    id: string,
    body: { mode: InterviewMode; persona: Persona; num_questions: number; max_followups: number; use_existing_questions: boolean },
  ) => http.post<Interview>(`/applications/${id}/interviews`, body),
  replyInterview: (sid: string, text: string) => http.post<Interview>(`/interviews/${sid}/reply`, { text }),
  finishInterview: (sid: string) => http.post<Interview>(`/interviews/${sid}/finish`),

  // 后台调研任务
  getJob: <R>(jobId: string) => http.get<Job<R>>(`/jobs/${jobId}`),
  listCompanyResearch: (id: string) => http.get<Job<CompanyBrief>[]>(`/applications/${id}/company-research`),
  startCompanyResearch: (id: string, body: { company?: string | null; extra_instruction?: string | null }) =>
    http.post<Job<CompanyBrief>>(`/applications/${id}/company-research`, body),
  listUpskill: (id: string) => http.get<Job<UpskillPlan>[]>(`/applications/${id}/upskill-plans`),
  startUpskill: (id: string, body: { weekly_hours: number; weeks: number; requirement_ids?: string[] | null; extra_instruction?: string | null }) =>
    http.post<Job<UpskillPlan>>(`/applications/${id}/upskill-plans`, body),

  // 练手项目
  listProjects: (id: string) => http.get<Project[]>(`/applications/${id}/projects`),
  adoptProject: (id: string, planJobId: string, proposalId: string) =>
    http.post<Project>(`/applications/${id}/projects`, { plan_job_id: planJobId, proposal_id: proposalId }),
  patchProject: (pid: string, body: { status?: Project["status"]; repo_url?: string | null }) =>
    http.patch<Project>(`/projects/${pid}`, body),
  deleteProject: (pid: string) => http.del(`/projects/${pid}`),
  verifyProject: (pid: string, repoUrl: string) => http.post<Project>(`/projects/${pid}/verify`, { repo_url: repoUrl }),
  applyToResume: (pid: string, bullets: string[]) => http.post<DocumentOut>(`/projects/${pid}/apply-to-resume`, { bullets }),

  // 求职助手
  listConversations: () => http.get<Conversation[]>("/conversations"),
  getConversation: (cid: string) => http.get<ConversationDetail>(`/conversations/${cid}`),
  createConversation: (applicationId: string | null) =>
    http.post<Conversation>("/conversations", { application_id: applicationId }),
  deleteConversation: (cid: string) => http.del(`/conversations/${cid}`),
  sendMessage: (cid: string, text: string) => http.post<Message>(`/conversations/${cid}/messages`, { text, stream: false }),
  streamMessage: (cid: string, text: string, onEvent: (event: string, data: unknown) => void, signal?: AbortSignal) =>
    http.stream(`/conversations/${cid}/messages`, { text, stream: true }, onEvent, signal),

  // 评价
  rate: (target_type: "match_report" | "question" | "feedback" | "polish" | "overall", target_id: string | null, score: number) =>
    http.post("/ratings", { target_type, target_id, score }),
};
