// 枚举值的中文名称、时间格式化等展示工具
import type { AppStatus } from "../api/types";

export const STATUS_LABEL: Record<AppStatus, string> = {
  wishlist: "想投",
  preparing: "准备中",
  applied: "已投递",
  interviewing: "面试中",
  offer: "已获 offer",
  rejected: "未通过",
  withdrawn: "已放弃",
};
export const STATUS_ORDER: AppStatus[] = ["wishlist", "preparing", "applied", "interviewing", "offer", "rejected", "withdrawn"];

// 与后端 services/tracker.py 的 TRANSITIONS 保持一致
export const TRANSITIONS: Record<AppStatus, AppStatus[]> = {
  wishlist: ["preparing", "applied", "withdrawn"],
  preparing: ["wishlist", "applied", "withdrawn"],
  applied: ["interviewing", "rejected", "offer", "withdrawn"],
  interviewing: ["offer", "rejected", "withdrawn", "applied"],
  offer: ["withdrawn"],
  rejected: ["preparing", "applied"],
  withdrawn: ["preparing", "wishlist"],
};

export const PRIORITY_LABEL: Record<number, string> = { 1: "高", 2: "中", 3: "低" };

export const QTYPE_LABEL: Record<string, string> = {
  technical: "技术题",
  behavioral: "行为题",
  resume_deep_dive: "简历深挖",
  gap_probe: "短板追问",
  situational: "情景题",
};

export const DIFFICULTY_LABEL: Record<string, string> = { easy: "简单", medium: "中等", hard: "困难" };

export const DIM_LABEL: Record<string, string> = {
  relevance: "切题度",
  specificity: "具体性",
  structure: "结构",
  evidence: "证据",
};

export const MATCH_LABEL: Record<string, string> = {
  matched: "已体现",
  partial: "部分体现",
  not_evidenced: "未体现",
};

export const CATEGORY_LABEL: Record<string, string> = {
  hard_skill: "硬技能",
  experience: "经验",
  education: "学历",
  soft_skill: "软技能",
  certification: "证书",
  language: "语言",
  other: "其他",
};

export const HEALTH_CATEGORY_LABEL: Record<string, string> = {
  structure: "结构",
  content: "内容",
  quantification: "量化",
  wording: "措辞",
  keywords: "关键词",
  format: "格式",
  consistency: "一致性",
  length: "篇幅",
};

export const SEVERITY_LABEL: Record<string, string> = { high: "高", medium: "中", low: "低" };

export const COMPETENCY_LABEL: Record<string, string> = {
  leadership: "领导力",
  teamwork: "团队协作",
  communication: "沟通",
  problem_solving: "解决问题",
  conflict: "处理冲突",
  failure: "失败与复盘",
  initiative: "主动性",
  analytical: "分析能力",
  learning: "学习能力",
  pressure: "抗压",
  customer_focus: "用户导向",
  innovation: "创新",
};

export const WRITING_LABEL: Record<string, string> = {
  cover_letter: "求职信",
  self_intro: "自我介绍",
  thank_you: "面试感谢信",
  referral_request: "内推私信",
  elevator_pitch: "电梯演讲",
};

export const PERSONA_LABEL: Record<string, string> = { friendly: "友好", standard: "标准", pressure: "压力面" };
export const MODE_LABEL: Record<string, string> = { mixed: "综合", technical: "技术向", behavioral: "行为向" };
export const READINESS_LABEL: Record<string, string> = { ready: "准备充分", almost_ready: "基本就绪", not_ready: "还需准备" };
export const PROJECT_STATUS_LABEL: Record<string, string> = { planned: "计划中", in_progress: "进行中", done: "已完成" };
export const DELIVERABLE_LABEL: Record<string, string> = { evidenced: "已完成", partial: "部分完成", not_found: "未找到" };

export const TOOL_LABEL: Record<string, string> = {
  list_applications: "查看投递列表",
  get_dashboard: "读取仪表盘",
  get_match_report: "读取匹配报告",
  get_documents: "读取简历 / JD",
  list_questions: "查看面试题",
  get_feedback: "读取回答反馈",
  list_stories: "查看故事库",
  get_latest_job_result: "读取调研结果",
  run_match: "重新匹配",
  generate_questions: "生成面试题",
  write_document: "撰写文书",
  resume_health_check: "简历体检",
  build_story_bank: "提炼故事库",
  start_research: "发起后台调研",
  web_search: "网页搜索",
  fetch_url: "读取网页",
  read_skill: "阅读方法论指南",
  github_search_repositories: "搜索 GitHub",
  github_get_repository: "读取 GitHub 仓库",
};

export const label = (map: Record<string, string>, key: string | null | undefined) => (key ? map[key] ?? key : "");

/** 后端（SQLite）返回的时间不带时区，按 UTC 处理 */
export function parseDate(s: string | null | undefined): Date | null {
  if (!s) return null;
  const hasTz = /[zZ]|[+-]\d{2}:?\d{2}$/.test(s);
  const d = new Date(hasTz ? s : `${s}Z`);
  return Number.isNaN(d.getTime()) ? null : d;
}

export function fmtDateTime(s: string | null | undefined): string {
  const d = parseDate(s);
  if (!d) return "—";
  return d.toLocaleString("zh-CN", { year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit" });
}

export function fmtDate(s: string | null | undefined): string {
  const d = parseDate(s);
  if (!d) return "—";
  return d.toLocaleDateString("zh-CN", { month: "2-digit", day: "2-digit" });
}

export function fmtRelative(s: string | null | undefined): string {
  const d = parseDate(s);
  if (!d) return "";
  const diff = (Date.now() - d.getTime()) / 1000;
  if (diff < 60) return "刚刚";
  if (diff < 3600) return `${Math.floor(diff / 60)} 分钟前`;
  if (diff < 86400) return `${Math.floor(diff / 3600)} 小时前`;
  return fmtDateTime(s);
}

/** <input type="datetime-local"> 的值 <-> 后端 ISO（UTC） */
export function toLocalInput(s: string | null | undefined): string {
  const d = parseDate(s);
  if (!d) return "";
  const off = d.getTimezoneOffset() * 60000;
  return new Date(d.getTime() - off).toISOString().slice(0, 16);
}
export function fromLocalInput(v: string): string | null {
  if (!v) return null;
  const d = new Date(v);
  return Number.isNaN(d.getTime()) ? null : d.toISOString();
}

export function scoreTone(score: number | null | undefined): "good" | "mid" | "bad" | "none" {
  if (score === null || score === undefined) return "none";
  if (score >= 75) return "good";
  if (score >= 55) return "mid";
  return "bad";
}

export const fmtScore = (s: number | null | undefined) => (s === null || s === undefined ? "—" : `${Math.round(s * 10) / 10}`);
