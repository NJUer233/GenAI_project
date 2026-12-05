import { useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import { api } from "../api/endpoints";
import type { AppStatus } from "../api/types";
import { Button, Card, Empty, ErrorBox, ScoreRing, Spinner } from "../components/ui";
import { useLoad } from "../lib/hooks";
import { fmtDate, fmtScore, PRIORITY_LABEL, STATUS_LABEL, STATUS_ORDER } from "../lib/format";

export default function Applications() {
  const nav = useNavigate();
  const { data, loading, error, reload } = useLoad(() => api.listApplications(), []);
  const [filter, setFilter] = useState<AppStatus | "all">("all");
  const [kw, setKw] = useState("");

  const rows = useMemo(() => {
    const list = (data ?? []).filter((a) => (filter === "all" || a.status === filter) && a.title.toLowerCase().includes(kw.toLowerCase()));
    return list.sort((a, b) => a.priority - b.priority || b.created_at.localeCompare(a.created_at));
  }, [data, filter, kw]);

  return (
    <div className="page">
      <div className="page-head">
        <h1 className="page-title">我的投递</h1>
        <Button variant="primary" onClick={() => nav("/applications/new")}>
          + 新建投递
        </Button>
      </div>
      <ErrorBox error={error} onRetry={reload} />
      {loading && !data ? (
        <Spinner label="加载中" />
      ) : !data?.length ? (
        <Card>
          <Empty title="还没有投递" action={<Button variant="primary" onClick={() => nav("/applications/new")}>新建投递</Button>}>
            一个投递 = 一份简历 + 一个岗位 JD。之后的匹配、出题、模拟面试都围绕它进行。
          </Empty>
        </Card>
      ) : (
        <>
          <div className="toolbar">
            <div className="chips">
              <button className={`chip ${filter === "all" ? "active" : ""}`} onClick={() => setFilter("all")}>
                全部 {data.length}
              </button>
              {STATUS_ORDER.map((s) => {
                const n = data.filter((a) => a.status === s).length;
                return n ? (
                  <button key={s} className={`chip ${filter === s ? "active" : ""}`} onClick={() => setFilter(s)}>
                    {STATUS_LABEL[s]} {n}
                  </button>
                ) : null;
              })}
            </div>
            <input className="input input-sm" placeholder="搜索岗位" value={kw} onChange={(e) => setKw(e.target.value)} />
          </div>
          <div className="app-grid">
            {rows.map((a) => (
              <button key={a.id} className="app-card" onClick={() => nav(`/applications/${a.id}`)}>
                <div className="app-card-head">
                  <ScoreRing score={a.progress.match_score} size={56} />
                  <div className="grow">
                    <div className="app-card-title">{a.title || "未命名岗位"}</div>
                    <div className="row gap-sm">
                      <span className={`status st-${a.status}`}>{STATUS_LABEL[a.status]}</span>
                      <span className="muted small">优先级 {PRIORITY_LABEL[a.priority]}</span>
                    </div>
                  </div>
                </div>
                <div className="app-card-meta">
                  <span>
                    练习 {a.progress.questions_answered}/{a.progress.questions_total} 题
                  </span>
                  <span>回答均分 {fmtScore(a.progress.avg_latest_feedback)}</span>
                  {a.interview_at && <span className="text-accent">面试 {fmtDate(a.interview_at)}</span>}
                  {!a.interview_at && a.deadline && <span className="text-warn">截止 {fmtDate(a.deadline)}</span>}
                </div>
              </button>
            ))}
          </div>
        </>
      )}
    </div>
  );
}
