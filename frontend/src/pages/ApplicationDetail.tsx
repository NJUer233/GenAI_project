import { useNavigate, useParams } from "react-router-dom";
import { api } from "../api/endpoints";
import type { Application } from "../api/types";
import { Button, ErrorBox, ScoreRing, Spinner, Tabs } from "../components/ui";
import { useLoad } from "../lib/hooks";
import { fmtDateTime, STATUS_LABEL } from "../lib/format";
import OverviewTab from "./app/OverviewTab";
import MatchTab from "./app/MatchTab";
import QuestionsTab from "./app/QuestionsTab";
import InterviewTab from "./app/InterviewTab";
import ResumeTab from "./app/ResumeTab";
import WritingsTab from "./app/WritingsTab";
import ResearchTab from "./app/ResearchTab";

export type TabKey = "overview" | "match" | "questions" | "interview" | "resume" | "writings" | "research";
const TABS: { key: TabKey; label: string }[] = [
  { key: "overview", label: "概览" },
  { key: "match", label: "匹配分析" },
  { key: "questions", label: "面试题" },
  { key: "interview", label: "模拟面试" },
  { key: "resume", label: "简历优化" },
  { key: "writings", label: "求职文书" },
  { key: "research", label: "调研与补强" },
];

export interface TabProps {
  app: Application;
  reloadApp: () => void;
  go: (tab: TabKey) => void;
}

export default function ApplicationDetail() {
  const { id = "", tab = "overview" } = useParams();
  const nav = useNavigate();
  const { data: app, loading, error, reload } = useLoad(() => api.getApplication(id), [id]);
  const active = (TABS.some((t) => t.key === tab) ? tab : "overview") as TabKey;
  const go = (k: TabKey) => nav(`/applications/${id}/${k}`, { replace: false });

  if (loading && !app) return <Spinner label="加载中" />;
  if (error) return <ErrorBox error={error} onRetry={reload} />;
  if (!app) return null;

  const p = app.progress;
  const props: TabProps = { app, reloadApp: reload, go };

  return (
    <div className="page">
      <div className="detail-head">
        <ScoreRing score={p.match_score} size={72} label="匹配分" />
        <div className="grow">
          <h1 className="page-title">{app.title || "未命名岗位"}</h1>
          <div className="row gap-sm wrap">
            <span className={`status st-${app.status}`}>{STATUS_LABEL[app.status]}</span>
            {app.interview_at && <span className="muted small">面试：{fmtDateTime(app.interview_at)}</span>}
            {app.deadline && <span className="muted small">截止：{fmtDateTime(app.deadline)}</span>}
            {app.job_url && (
              <a className="small" href={app.job_url} target="_blank" rel="noopener noreferrer">
                岗位链接 ↗
              </a>
            )}
          </div>
        </div>
        <div className="detail-stats">
          <div>
            <strong>
              {p.questions_answered}/{p.questions_total}
            </strong>
            <span>已练习题目</span>
          </div>
          <div>
            <strong>{p.avg_latest_feedback ?? "—"}</strong>
            <span>回答均分</span>
          </div>
          <div>
            <strong className={p.improvement && p.improvement > 0 ? "tone-good" : ""}>
              {p.improvement === null ? "—" : `${p.improvement > 0 ? "+" : ""}${p.improvement}`}
            </strong>
            <span>重答提升</span>
          </div>
          <Button size="sm" onClick={() => nav(`/assistant?app=${app.id}`)}>
            问助手
          </Button>
        </div>
      </div>
      <Tabs tabs={TABS} active={active} onChange={go} />
      <div className="tab-body">
        {active === "overview" && <OverviewTab {...props} />}
        {active === "match" && <MatchTab {...props} />}
        {active === "questions" && <QuestionsTab {...props} />}
        {active === "interview" && <InterviewTab {...props} />}
        {active === "resume" && <ResumeTab {...props} />}
        {active === "writings" && <WritingsTab {...props} />}
        {active === "research" && <ResearchTab {...props} />}
      </div>
    </div>
  );
}
