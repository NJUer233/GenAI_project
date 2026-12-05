import { useState } from "react";
import { ApiError } from "../../api/client";
import { api } from "../../api/endpoints";
import type { MatchItem, MatchReport } from "../../api/types";
import { Badge, Bar, Button, Card, Empty, ErrorBox, Rating, ScoreRing, Spinner, Working } from "../../components/ui";
import { useAction, useLoad } from "../../lib/hooks";
import { CATEGORY_LABEL, fmtRelative, fmtScore, label, MATCH_LABEL } from "../../lib/format";
import type { TabProps } from "../ApplicationDetail";

const STATUS_TONE = { matched: "good", partial: "mid", not_evidenced: "bad" } as const;
const PRI_TONE = { high: "bad", medium: "mid", low: "muted" } as const;
const PRI_LABEL = { high: "优先", medium: "建议", low: "可选" };

async function loadReport(id: string): Promise<MatchReport | null> {
  try {
    return await api.getMatch(id);
  } catch (e) {
    if (e instanceof ApiError && e.status === 422) return null; // 还没有匹配报告
    throw e;
  }
}

function ItemRow({ it }: { it: MatchItem }) {
  const [open, setOpen] = useState(false);
  return (
    <div className={`match-item ms-${it.status}`}>
      <button className="match-item-head" onClick={() => setOpen((v) => !v)}>
        <span className="mono muted">{it.requirement_id}</span>
        <span className="grow left">{it.requirement}</span>
        {it.priority === "must" ? <Badge tone="info">必须</Badge> : <Badge tone="muted">加分</Badge>}
        <Badge tone="muted">{label(CATEGORY_LABEL, it.category)}</Badge>
        <Badge tone={STATUS_TONE[it.status]}>{MATCH_LABEL[it.status]}</Badge>
        <span className="chev">{open ? "▴" : "▾"}</span>
      </button>
      {open && (
        <div className="match-item-body">
          {it.downgraded && (
            <div className="alert alert-warn small">
              模型判为「{MATCH_LABEL[it.model_status]}」，但引用的证据在简历原文中查不到，已降级为「未体现」。
            </div>
          )}
          {it.evidence.length > 0 ? (
            <div className="evidence">
              {it.evidence.map((ev, i) => (
                <blockquote key={i} className={ev.verified ? "ev-ok" : "ev-bad"}>
                  <span>“{ev.excerpt}”</span>
                  <span className="ev-tag">{ev.verified ? "✓ 已在简历中核实" : `✗ 未在简历中找到（相似度 ${Math.round(ev.similarity * 100)}%）`}</span>
                  {ev.note && <span className="muted small">{ev.note}</span>}
                </blockquote>
              ))}
            </div>
          ) : (
            <div className="muted small">简历中没有找到相关证据。</div>
          )}
          {it.reasoning && <p className="reasoning">{it.reasoning}</p>}
        </div>
      )}
    </div>
  );
}

export default function MatchTab({ app, reloadApp, go }: TabProps) {
  const report = useLoad(() => loadReport(app.id), [app.id]);
  const history = useLoad(() => api.matchHistory(app.id), [app.id]);
  const { busy, error, run } = useAction();
  const [filter, setFilter] = useState<"all" | "gap">("all");

  const rerun = () =>
    run("match", async () => {
      const r = await api.runMatch(app.id);
      report.setData(r);
      history.reload();
      reloadApp();
    });

  if (report.loading && !report.data) return <Spinner label="加载中" />;
  if (report.error) return <ErrorBox error={report.error} onRetry={report.reload} />;

  if (busy) return <Working label="正在生成匹配报告" hint="模型逐条判断 JD 要求，系统再把每条证据回查简历原文，约 15–30 秒" />;

  const r = report.data;
  if (!r) {
    return (
      <Card>
        <Empty title="还没有匹配报告" action={<Button variant="primary" onClick={rerun}>生成匹配报告</Button>}>
          逐条比对 JD 要求和简历证据，找出优势与差距。
        </Empty>
        <ErrorBox error={error} />
      </Card>
    );
  }

  const res = r.result;
  const items = filter === "gap" ? res.items.filter((i) => i.status !== "matched") : res.items;
  // 历史按时间正序返回：上一个版本 = 当前版本之前的那一份
  const hist = history.data ?? [];
  const curIdx = hist.findIndex((h) => h.id === r.id);
  const prev = curIdx > 0 ? hist[curIdx - 1] : null;
  const histDesc = hist.slice().reverse();

  return (
    <div className="stack">
      <ErrorBox error={error} />
      <Card
        title="匹配总览"
        extra={
          <div className="row gap-sm">
            <span className="muted small">{fmtRelative(r.created_at)}生成</span>
            <Button size="sm" onClick={rerun}>
              重新匹配
            </Button>
          </div>
        }
      >
        <div className="overview">
          <ScoreRing score={res.overall_score} size={120} label="总分" />
          <div className="grow stack-sm">
            <p className="summary">{res.summary}</p>
            <div className="row gap-sm wrap">
              <Badge tone="good">已体现 {res.counts.matched ?? 0}</Badge>
              <Badge tone="mid">部分 {res.counts.partial ?? 0}</Badge>
              <Badge tone="bad">未体现 {res.counts.not_evidenced ?? 0}</Badge>
              {(res.counts.downgraded ?? 0) > 0 && <Badge tone="muted" title="模型给出的证据在简历中查不到，系统已降级">降级 {res.counts.downgraded}</Badge>}
              <Badge tone="info" title="模型引用的证据中，能在简历原文中逐字找到的比例">证据核实率 {Math.round(res.grounding_rate * 100)}%</Badge>
              {prev && (
                <Badge tone={res.overall_score >= prev.overall_score ? "good" : "bad"}>
                  较上次 {res.overall_score >= prev.overall_score ? "+" : ""}
                  {fmtScore(res.overall_score - prev.overall_score)}
                </Badge>
              )}
            </div>
            <div className="kv-bars">
              {Object.entries(res.sub_scores).map(([k, v]) => (
                <div key={k} className="kv-bar">
                  <span>{label(CATEGORY_LABEL, k)}</span>
                  <Bar value={v} />
                  <span className="num">{fmtScore(v)}</span>
                </div>
              ))}
            </div>
          </div>
        </div>
        <div className="row end">
          <Rating target="match_report" id={r.id} />
        </div>
      </Card>

      <div className="grid grid-2">
        <Card title="优势">
          {res.strengths.length ? (
            <ul className="list list-good">
              {res.strengths.map((s, i) => (
                <li key={i}>{s}</li>
              ))}
            </ul>
          ) : (
            <span className="muted">—</span>
          )}
        </Card>
        <Card title="改进建议">
          {res.suggestions.length ? (
            <ul className="suggestions">
              {res.suggestions.map((s, i) => (
                <li key={i}>
                  <Badge tone={PRI_TONE[s.priority]}>{PRI_LABEL[s.priority]}</Badge>
                  <span>{s.action}</span>
                  {s.requirement_ids.length > 0 && <span className="mono muted small">{s.requirement_ids.join(" ")}</span>}
                </li>
              ))}
            </ul>
          ) : (
            <span className="muted">—</span>
          )}
          <div className="row gap-sm wrap mt">
            <Button size="sm" onClick={() => go("resume")}>
              去润色简历
            </Button>
            <Button size="sm" onClick={() => go("research")}>
              制定补强计划
            </Button>
            <Button size="sm" onClick={() => go("questions")}>
              针对差距出题
            </Button>
          </div>
        </Card>
      </div>

      <Card
        title={`逐条要求（${res.items.length}）`}
        extra={
          <div className="chips">
            <button className={`chip ${filter === "all" ? "active" : ""}`} onClick={() => setFilter("all")}>
              全部
            </button>
            <button className={`chip ${filter === "gap" ? "active" : ""}`} onClick={() => setFilter("gap")}>
              只看差距
            </button>
          </div>
        }
      >
        <div className="match-items">
          {items.map((it) => (
            <ItemRow key={it.requirement_id} it={it} />
          ))}
        </div>
        <div className="muted small mt">点击某条要求查看证据。如果 JD 要求识别得不准，可以在「简历与 JD」页修改后重新匹配。</div>
      </Card>

      {hist.length > 1 && (
        <Card title="历史版本">
          <table className="table">
            <thead>
              <tr>
                <th>时间</th>
                <th>总分</th>
                <th>证据核实率</th>
                <th>提示词版本</th>
              </tr>
            </thead>
            <tbody>
              {histDesc.map((h) => (
                <tr key={h.id} className={h.id === r.id ? "current" : ""}>
                  <td>{fmtRelative(h.created_at)}</td>
                  <td>{fmtScore(h.overall_score)}</td>
                  <td>{Math.round(h.grounding_rate * 100)}%</td>
                  <td className="mono muted">{h.prompt_version}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Card>
      )}
    </div>
  );
}
