// 与后端 /api/v1 的数据结构一一对应（来源：OpenAPI 文档 + 实际返回结构）

export type Lang = "zh" | "en";
export type AppStatus = "wishlist" | "preparing" | "applied" | "interviewing" | "offer" | "rejected" | "withdrawn";
export type QuestionType = "technical" | "behavioral" | "resume_deep_dive" | "gap_probe" | "situational";
export type MatchStatus = "matched" | "partial" | "not_evidenced";
export type Priority = "high" | "medium" | "low";
export type WritingKind = "cover_letter" | "self_intro" | "thank_you" | "referral_request" | "elevator_pitch";
export type InterviewMode = "mixed" | "technical" | "behavioral";
export type Persona = "friendly" | "standard" | "pressure";
export type JobStatus = "queued" | "running" | "succeeded" | "failed";

export interface Meta {
  max_upload_mb: number;
  max_text_chars: number;
  session_ttl_hours: number;
  supported_uploads: string[];
  competencies: string[];
  features: { web_search: boolean; github_token: boolean; vision: boolean; mcp_servers: number; skills: number };
}

export interface SessionOut {
  workspace_id: string;
  token?: string | null;
  expires_at: string;
}

// ---------- 文档 ----------
export interface Requirement {
  id: string;
  text: string;
  category: string;
  priority: "must" | "nice";
  keywords?: string[];
}
export interface JDProfile {
  job_title: string;
  company: string;
  responsibilities: string[];
  requirements: Requirement[];
}
export interface ResumeProfile {
  summary: string;
  education: unknown[];
  experiences: { title: string; organization: string; period: string; bullets: string[] }[];
  projects: unknown[];
  skills: string[];
  certifications: string[];
  languages: string[];
}
export interface DocumentOut {
  id: string;
  kind: "resume" | "jd";
  source: string;
  filename: string | null;
  source_url: string | null;
  text: string;
  pii_redactions: Record<string, number>;
  structured: (JDProfile & ResumeProfile) | null;
  language: string;
  created_at: string;
  updated_at: string;
}

// ---------- 投递 ----------
export interface ProgressOut {
  match_score: number | null;
  match_versions: number;
  questions_total: number;
  questions_answered: number;
  attempts_total: number;
  avg_latest_feedback: number | null;
  avg_first_feedback: number | null;
  improvement: number | null;
}
export interface Application {
  id: string;
  resume_id: string;
  jd_id: string;
  title: string;
  language: string;
  status: AppStatus;
  priority: number;
  deadline: string | null;
  interview_at: string | null;
  job_url: string | null;
  notes: string | null;
  created_at: string;
  progress: ProgressOut;
}
export interface EventOut {
  id: string;
  kind: string;
  message: string;
  data: Record<string, unknown>;
  created_at: string;
}

// ---------- 匹配 ----------
export interface Evidence {
  excerpt: string;
  note: string;
  verified: boolean;
  similarity: number;
}
export interface SuggestionItem {
  priority: Priority;
  requirement_ids: string[];
  action: string;
}
export interface MatchItem {
  requirement_id: string;
  requirement: string;
  category: string;
  priority: "must" | "nice";
  status: MatchStatus;
  model_status: MatchStatus;
  downgraded: boolean;
  evidence: Evidence[];
  reasoning: string;
}
export interface MatchResult {
  job_title: string;
  company: string;
  overall_score: number;
  sub_scores: Record<string, number>;
  counts: Record<string, number>;
  grounding_rate: number;
  items: MatchItem[];
  strengths: string[];
  gaps: string[];
  suggestions: SuggestionItem[];
  summary: string;
}
export interface MatchReport {
  id: string;
  application_id: string;
  overall_score: number;
  grounding_rate: number;
  result: MatchResult;
  prompt_version: string;
  model: string;
  created_at: string;
}

// ---------- 面试题与反馈 ----------
export interface QuestionPayload {
  question: string;
  type: QuestionType;
  why_asked: string;
  answer_points: string[];
  linked_requirement_ids: string[];
  linked_resume_excerpt: string;
  difficulty: "easy" | "medium" | "hard";
}
export interface Question {
  id: string;
  batch_id: string;
  position: number;
  payload: QuestionPayload;
  created_at: string;
}
export interface DimensionScore {
  name: "relevance" | "specificity" | "structure" | "evidence";
  score: number;
  comment: string;
  answer_excerpt: string;
  excerpt_verified: boolean;
}
export interface FeedbackResult {
  overall_score: number;
  dimensions: DimensionScore[];
  strengths: string[];
  weaknesses: string[];
  covered_answer_points: string[];
  missed_answer_points: string[];
  revision_steps: SuggestionItem[];
  improved_answer_outline: string;
  follow_up_question: string;
  unsupported_numbers: string[];
  delta_vs_previous?: number | null;
}
export interface Answer {
  id: string;
  question_id: string;
  attempt_no: number;
  text: string;
  created_at: string;
  feedback: { id: string; overall_score: number; result: FeedbackResult; created_at: string } | null;
}
export interface StoryRecommendation {
  story_id: string;
  title: string;
  score: number;
  competencies: string[];
}

// ---------- 简历体检 / 润色 ----------
export interface HealthIssue {
  severity: Priority;
  category: string;
  excerpt: string;
  problem: string;
  suggestion: string;
  source: "rule" | "llm";
  excerpt_verified: boolean;
}
export interface ResumeHealth {
  score: number;
  sub_scores: Record<string, number>;
  stats: Record<string, number | boolean>;
  sections_found: string[];
  sections_missing: string[];
  bullets: { text: string; length: number; quantified: boolean; weak_opening: boolean; too_long: boolean }[];
  keyword_coverage: { jd_title: string; covered: string[]; missing: string[]; rate: number } | null;
  issues: HealthIssue[];
  summary: string;
}
export interface PolishItem {
  original: string;
  rewritten: string;
  rationale: string;
  target_requirement_ids: string[];
  needs_user_input: string[];
  unsupported_numbers: string[];
  original_found_in_resume: boolean;
}
export interface PolishOut {
  id: string;
  result: { items: PolishItem[] };
  created_at: string;
}

// ---------- 故事库 ----------
export interface StoryPayload {
  title: string;
  source_excerpt?: string;
  situation: string;
  task: string;
  action: string;
  result: string;
  competencies: string[];
  missing_details?: string[];
  suitable_questions: string[];
  source_verified?: boolean;
  unsupported_numbers?: string[];
}
export interface Story {
  id: string;
  resume_id: string;
  payload: StoryPayload;
  source: "generated" | "manual" | string;
  created_at: string;
}
export interface StoriesOut {
  items: Story[];
  coverage: { counts: Record<string, number>; missing_core: string[] };
}
export interface StoryIn {
  title: string;
  situation: string;
  task: string;
  action: string;
  result: string;
  competencies: string[];
  suitable_questions: string[];
}

// ---------- 文书 ----------
export interface WritingResult {
  kind: WritingKind;
  title: string;
  content: string;
  char_count: number;
  word_count: number;
  est_speaking_seconds?: number;
  target_seconds?: number;
  facts_used: { claim: string; resume_excerpt: string; verified: boolean }[];
  unverified_facts: number;
  unsupported_numbers: string[];
  placeholders: string[];
  tips: string[];
}
export interface Writing {
  id: string;
  application_id: string;
  kind: WritingKind;
  params: Record<string, unknown>;
  result: WritingResult;
  created_at: string;
}

// ---------- 模拟面试 ----------
export interface Turn {
  seq: number;
  role: "interviewer" | "candidate";
  content: string;
  question_index: number;
  meta: { kind?: "question" | "follow_up" | "closing"; score?: number; notes?: string; answer_excerpt?: string };
  created_at: string;
}
export interface InterviewReport {
  overall_score: number;
  readiness: "ready" | "almost_ready" | "not_ready";
  by_type: Record<string, number>;
  questions: { index: number; question: string; type: string; score: number; follow_ups: number; comment: string; better_answer_hint: string }[];
  strengths: string[];
  weaknesses: string[];
  top_improvements: string[];
  overall_comment: string;
  answered: number;
  total_candidate_chars: number;
  duration_seconds: number;
}
export interface Interview {
  id: string;
  application_id: string;
  mode: InterviewMode;
  persona: Persona;
  status: "active" | "finished";
  current_index: number;
  plan: QuestionPayload[];
  turns: Turn[];
  report: InterviewReport | null;
  created_at: string;
  finished_at: string | null;
}

// ---------- 后台任务 ----------
export interface JobEvent {
  seq: number;
  t: number;
  type: "status" | "thought" | "tool_call" | "tool_result" | string;
  message?: string;
  tool?: string;
  arguments?: Record<string, unknown>;
  ok?: boolean;
  summary?: string;
}
export interface Job<R = unknown> {
  id: string;
  kind: "upskill_plan" | "company_research" | string;
  status: JobStatus;
  application_id: string | null;
  params: Record<string, unknown>;
  events: JobEvent[];
  result: R | null;
  error: string | null;
  created_at: string;
  finished_at: string | null;
}

export interface SourcedPoint {
  point: string;
  url: string;
  url_verified: boolean;
}
export interface CompanyBrief {
  company: string;
  overview: string;
  business: string[];
  recent_news: { title: string; url: string; date: string; summary: string }[];
  culture: SourcedPoint[];
  interview_process: SourcedPoint[];
  interview_experiences: SourcedPoint[];
  market_skills: { skill: string; evidence: string; in_resume: boolean; in_jd: boolean }[];
  resume_gaps_from_market: string[];
  questions_to_ask: string[];
  talking_points: string[];
  sources: { title: string; url: string }[];
  dropped_links: number;
  disclaimer: string;
  provenance?: { tool_calls: number; urls_seen: number; failed_tool_calls: number };
}

export interface RepoRef {
  full_name: string;
  url: string;
  description: string;
  stars: number;
  language: string | null;
  stale: boolean;
}
export interface ProjectProposal {
  id: string;
  title: string;
  summary: string;
  covers_requirement_ids: string[];
  tech_stack: string[];
  difficulty: string;
  estimated_hours: number;
  deliverables: string[];
  milestones: { week: number; goal: string; tasks: string[] }[];
  reference_repos: RepoRef[];
  resume_bullet_template: string;
  interview_talking_points: string[];
  numbers_to_confirm: string[];
}
export interface UpskillPlan {
  mode: "close_gaps" | "strengthen";
  summary: string;
  weekly_hours: number;
  weeks: number;
  targets: {
    requirement_id: string;
    requirement: string;
    priority: string;
    current_status: MatchStatus;
    skill: string;
    why_it_matters: string;
    resources: { title: string; url: string; type: string; why: string }[];
  }[];
  projects: ProjectProposal[];
  reference_repos: RepoRef[];
  schedule: { week: number; goal: string; tasks: string[] }[];
  provenance: { tool_calls: number; urls_seen: number; resources_kept: number; resources_dropped: number };
}

export interface ProjectVerification {
  repo: RepoRef;
  languages: Record<string, number>;
  recent_commits: number | null;
  last_commit: string | null;
  deliverables: {
    deliverable: string;
    status: "evidenced" | "partial" | "not_found";
    evidence_excerpt: string;
    comment: string;
    excerpt_verified: boolean;
    downgraded: boolean;
  }[];
  completion_rate: number;
  resume_bullets: { text: string; source_excerpt: string; source_verified: boolean; unsupported_numbers: string[] }[];
  summary: string;
  next_steps: string[];
  verified_at: string;
}
export interface Project {
  id: string;
  application_id: string;
  source_job_id: string | null;
  proposal: ProjectProposal;
  status: "planned" | "in_progress" | "done";
  repo_url: string | null;
  verification: ProjectVerification | null;
  applied_to_resume_at: string | null;
  created_at: string;
}

// ---------- 仪表盘 ----------
export interface Dashboard {
  applications: number;
  by_status: Record<AppStatus, number>;
  upcoming: { application_id: string; title: string; kind: "interview" | "deadline"; at: string; days_left: number }[];
  common_gaps: { requirement: string; applications: number; titles: string[] }[];
  practice: {
    answers_scored: number;
    avg_latest_score: number | null;
    by_question_type: Record<string, number>;
    weakest_type: string | null;
    mock_interviews: number;
    avg_mock_score: number | null;
  };
  pipeline: { application_id: string; title: string; status: AppStatus; priority: number; match_score: number | null }[];
  next_actions: { priority: number; application_id: string; kind: string; message: string; endpoint: string | null }[];
}

// ---------- 求职助手 ----------
export interface Conversation {
  id: string;
  application_id: string | null;
  title: string;
  created_at: string;
}
export interface TraceItem {
  tool: string;
  arguments: Record<string, unknown>;
  ok: boolean;
  cached: boolean;
  latency_ms: number;
  external?: boolean;
  result_preview: string;
}
export interface Message {
  id: string;
  role: "user" | "assistant";
  content: string;
  trace: TraceItem[];
  created_at: string;
}
export interface ConversationDetail extends Conversation {
  messages: Message[];
}
export type ChatEvent =
  | { type: "tool_call"; tool: string; arguments: Record<string, unknown> }
  | { type: "tool_result"; tool: string; ok: boolean; cached: boolean; latency_ms: number; summary: string }
  | { type: "thought"; message: string }
  | { type: "message"; message_id: string; content: string }
  | { type: "error"; code: string; message: string };
