import { Link, useNavigate } from "react-router-dom";
import { api } from "../api/endpoints";
import type { AppStatus } from "../api/types";
import { Badge, Bar, Button, Card, Empty, ErrorBox, ScoreRing, Spinner } from "../components/ui";
import { useLoad } from "../lib/hooks";
import { fmtDateTime, fmtScore, label, PRIORITY_LABEL, QTYPE_LABEL, scoreTone, STATUS_LABEL, STATUS_ORDER } from "../lib/format";

// 下一步推荐 → 投递详情的对应标签页
export const ACTION_TAB: Record<string, string> = {
  match: "match",
  questions: "questions",
  practice: "questions",
  retry: "questions",
  mock_interview: "interview",
  company_research: "research",
  upskill: "research",
  thank_you: "writings",
  stories: "resume",
  deadline: "overview",
};

export default function Dashboard() {
  const nav = useNavigate();
  const { data, loading, error, reload } = useLoad(() => api.dashboard(), []);

  if (loading && !data) return <Spinner label="加载中" />;
  if (error) return <ErrorBox error={error} onRetry={reload} />;
  if (!data) return null;

  if (data.applications === 0) {
    return (
      <div className="page">
        <h1 className="page-title">仪表盘</h1>
        <Card>
          <Empty
            title="还没有投递"
            action={
              <Button variant="primary" onClick={() => nav("/applications/new")}>
                新建第一个投递
              </Button>
            }
          >
            上传一份简历和一个岗位 JD，就能看到匹配分析、面试题和下一步建议。
          </Empty>
        </Card>
      </div>
    );
  }

  const p = data.practice;
  const maxStatus = Math.max(1, ...STATUS_ORDER.map((s) => data.by_status[s] ?? 0));

  return (
    <div className="page">
      <div className="page-head">
        <h1 className="page-title">仪表盘</h1>
        <Button variant="primary" onClick={() => nav("/applications/new")}>
          + 新建投递
        </Button>
      </div>

      <div className="grid grid-4">
        <div className="stat">
          <span className="stat-label">投递总数</span>
          <strong className="stat-value">{data.applications}</strong>
        </div>
        <div className="stat">
          <span className="stat-label">已评分回答</span>
          <strong className="stat-value">{p.answers_scored}</strong>
        </div>
        <div className="stat">
          <span className="stat-label">回答平均分</span>
          <strong className={`stat-value tone-${scoreTone(p.avg_latest_score)}`}>{fmtScore(p.avg_latest_score)}</strong>
        </div>
        <div className="stat">
          <span className="stat-label">模拟面试</span>
          <strong className="stat-value">
            {p.mock_interviews}
            <span className="stat-sub"> 场 · 均分 {fmtScore(p.avg_mock_score)}</span>
          </strong>
        </div>
      </div>

      <div className="grid grid-2">
        <Card title="下一步建议">
          {data.next_actions.length === 0 ? (
            <span className="muted">暂时没有待办，保持节奏。</span>
          ) : (
            <ul className="action-list">
              {data.next_actions.slice(0, 8).map((a, i) => (
                <li key={i}>
                  <span className={`dot dot-p${a.priority}`} />
                  <span className="grow">{a.message}</span>
                  <Button size="sm" variant="ghost" onClick={() => nav(`/applications/${a.application_id}/${ACTION_TAB[a.kind] ?? "overview"}`)}>
                    去处理 →
                  </Button>
                </li>
              ))}
            </ul>
          )}
        </Card>

        <Card title="未来 14 天">
          {data.upcoming.length === 0 ? (
            <span className="muted">没有临近的面试或截止日期。可在投递详情里填写。</span>
          ) : (
            <ul className="timeline">
              {data.upcoming.map((u, i) => (
                <li key={i}>
                  <Badge tone={u.days_left <= 2 ? "bad" : u.days_left <= 7 ? "mid" : "info"}>
                    {u.days_left <= 0 ? "今天" : `${u.days_left} 天后`}
                  </Badge>
                  <span>
                    {u.kind === "interview" ? "面试" : "截止"} · <Link to={`/applications/${u.application_id}`}>{u.title}</Link>
                  </span>
                  <span className="muted small">{fmtDateTime(u.at)}</span>
                </li>
              ))}
            </ul>
          )}
        </Card>
      </div>

      <div className="grid grid-2">
        <Card title="投递进度">
          <div className="funnel">
            {STATUS_ORDER.map((s: AppStatus) => (
              <div key={s} className="funnel-row">
                <span className="funnel-label">{STATUS_LABEL[s]}</span>
                <div className="funnel-bar">
                  <div className={`funnel-fill st-${s}`} style={{ width: `${((data.by_status[s] ?? 0) / maxStatus) * 100}%` }} />
                </div>
                <span className="funnel-num">{data.by_status[s] ?? 0}</span>
              </div>
            ))}
          </div>
        </Card>

        <Card title="练习情况">
          {Object.keys(p.by_question_type).length === 0 ? (
            <span className="muted">还没有作答记录。在投递的「面试题」页回答后，这里会显示各题型的平均分。</span>
          ) : (
            <div className="kv-bars">
              {Object.entries(p.by_question_type).map(([t, s]) => (
                <div key={t} className="kv-bar">
                  <span>
                    {label(QTYPE_LABEL, t)}
                    {t === p.weakest_type && <Badge tone="bad">最弱</Badge>}
                  </span>
                  <Bar value={s} />
                  <span className="num">{fmtScore(s)}</span>
                </div>
              ))}
            </div>
          )}
        </Card>
      </div>

      {data.common_gaps.length > 0 && (
        <Card title="跨岗位共性缺口" extra={<span className="muted small">多个投递都缺的能力，优先补</span>}>
          <ul className="gap-list">
            {data.common_gaps.map((g, i) => (
              <li key={i}>
                <strong>{g.requirement}</strong>
                <span className="muted small">
                  {g.applications} 个投递：{g.titles.join("、")}
                </span>
              </li>
            ))}
          </ul>
        </Card>
      )}

      <Card title="全部投递">
        <table className="table">
          <thead>
            <tr>
              <th>岗位</th>
              <th>状态</th>
              <th>优先级</th>
              <th>匹配分</th>
            </tr>
          </thead>
          <tbody>
            {data.pipeline.map((r) => (
              <tr key={r.application_id} className="clickable" onClick={() => nav(`/applications/${r.application_id}`)}>
                <td>{r.title}</td>
                <td>
                  <span className={`status st-${r.status}`}>{STATUS_LABEL[r.status]}</span>
                </td>
                <td>{PRIORITY_LABEL[r.priority]}</td>
                <td>
                  <div className="row gap-sm">
                    <ScoreRing score={r.match_score} size={36} />
                  </div>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </Card>
    </div>
  );
}
