import { useEffect, useRef, useState } from "react";
import { api } from "../../api/endpoints";
import type { Interview, InterviewMode, Persona } from "../../api/types";
import { Badge, Bar, Button, Card, Empty, ErrorBox, Field, ScoreRing, Spinner, Working } from "../../components/ui";
import { useAction, useLoad } from "../../lib/hooks";
import { fmtRelative, fmtScore, label, MODE_LABEL, PERSONA_LABEL, QTYPE_LABEL, READINESS_LABEL } from "../../lib/format";
import type { TabProps } from "../ApplicationDetail";

const PERSONA_DESC: Record<Persona, string> = {
  friendly: "语气温和，适合第一次练习",
  standard: "正常的面试节奏和追问",
  pressure: "连续追问细节，模拟压力面",
};

function Report({ s }: { s: Interview }) {
  const r = s.report!;
  return (
    <div className="stack">
      <div className="overview">
        <ScoreRing score={r.overall_score} size={120} label="整场得分" />
        <div className="grow stack-sm">
          <div className="row gap-sm">
            <Badge tone={r.readiness === "ready" ? "good" : r.readiness === "almost_ready" ? "mid" : "bad"}>{label(READINESS_LABEL, r.readiness)}</Badge>
            <span className="muted small">
              答了 {r.answered} 题 · 用时 {Math.max(1, Math.round(r.duration_seconds / 60))} 分钟 · 共 {r.total_candidate_chars} 字
            </span>
          </div>
          <p className="summary">{r.overall_comment}</p>
          <div className="kv-bars">
            {Object.entries(r.by_type).map(([t, v]) => (
              <div key={t} className="kv-bar">
                <span>{label(QTYPE_LABEL, t)}</span>
                <Bar value={v} />
                <span className="num">{fmtScore(v)}</span>
              </div>
            ))}
          </div>
        </div>
      </div>
      <div className="grid grid-3">
        <div>
          <h4>亮点</h4>
          <ul className="list list-good">{r.strengths.map((x, i) => <li key={i}>{x}</li>)}</ul>
        </div>
        <div>
          <h4>问题</h4>
          <ul className="list list-bad">{r.weaknesses.map((x, i) => <li key={i}>{x}</li>)}</ul>
        </div>
        <div>
          <h4>优先改进</h4>
          <ol className="steps">{r.top_improvements.map((x, i) => <li key={i}>{x}</li>)}</ol>
        </div>
      </div>
      <h4>逐题复盘</h4>
      <div className="stack-sm">
        {r.questions.map((q) => (
          <div key={q.index} className="review-q">
            <div className="row between gap-sm">
              <strong>
                {q.index + 1}. {q.question}
              </strong>
              <span className="row gap-sm nowrap">
                <Badge tone="info">{label(QTYPE_LABEL, q.type)}</Badge>
                {q.follow_ups > 0 && <Badge tone="muted">追问 {q.follow_ups}</Badge>}
                <Badge tone={q.score >= 75 ? "good" : q.score >= 55 ? "mid" : "bad"}>{fmtScore(q.score)}</Badge>
              </span>
            </div>
            {q.comment && <div className="small">{q.comment}</div>}
            {q.better_answer_hint && <div className="small muted">更好的答法：{q.better_answer_hint}</div>}
          </div>
        ))}
      </div>
    </div>
  );
}

function Session({ initial, onChange }: { initial: Interview; onChange: (s: Interview) => void }) {
  const [s, setS] = useState(initial);
  const [text, setText] = useState("");
  const { busy, error, run } = useAction();
  const endRef = useRef<HTMLDivElement>(null);
  useEffect(() => setS(initial), [initial]);
  useEffect(() => endRef.current?.scrollIntoView({ behavior: "smooth", block: "end" }), [s.turns.length, busy]);

  const update = (n: Interview) => {
    setS(n);
    onChange(n);
  };
  const reply = () =>
    run("reply", async () => {
      const n = await api.replyInterview(s.id, text.trim());
      setText("");
      update(n);
    });
  const finish = () => run("finish", async () => update(await api.finishInterview(s.id)));

  const active = s.status === "active";
  return (
    <div className="stack">
      <div className="row between wrap">
        <div className="row gap-sm">
          <Badge tone="info">{label(PERSONA_LABEL, s.persona)}</Badge>
          <Badge tone="muted">{label(MODE_LABEL, s.mode)}</Badge>
          <span className="muted small">
            第 {Math.min(s.current_index + 1, s.plan.length)} / {s.plan.length} 题
          </span>
        </div>
        {active && (
          <Button size="sm" loading={busy === "finish"} onClick={finish}>
            结束并生成复盘
          </Button>
        )}
      </div>
      <div className="chat chat-interview">
        {s.turns.map((t) => (
          <div key={t.seq} className={`bubble-row ${t.role === "candidate" ? "me" : ""}`}>
            <div className={`bubble ${t.role === "candidate" ? "bubble-me" : ""}`}>
              {t.role === "interviewer" && t.meta.kind === "follow_up" && <span className="bubble-tag">追问</span>}
              <div className="prewrap">{t.content}</div>
              {t.role === "candidate" && t.meta.score !== undefined && (
                <div className="bubble-eval">
                  面试官评估 {t.meta.score}/5{t.meta.notes ? `：${t.meta.notes}` : ""}
                </div>
              )}
            </div>
          </div>
        ))}
        {busy === "reply" && (
          <div className="bubble-row">
            <div className="bubble typing">面试官正在思考…</div>
          </div>
        )}
        <div ref={endRef} />
      </div>
      <ErrorBox error={error} />
      {active ? (
        busy === "finish" ? (
          <Working label="正在生成复盘报告" hint="逐题打分、按题型汇总并给出改进优先级" />
        ) : (
          <div className="composer">
            <textarea
              className="textarea"
              rows={4}
              placeholder="像真实面试一样回答，Ctrl + Enter 发送"
              value={text}
              disabled={!!busy}
              onChange={(e) => setText(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && (e.ctrlKey || e.metaKey) && text.trim()) reply();
              }}
            />
            <Button variant="primary" disabled={!text.trim() || !!busy} onClick={reply}>
              发送回答
            </Button>
          </div>
        )
      ) : (
        s.report && (
          <Card title="复盘报告">
            <Report s={s} />
          </Card>
        )
      )}
    </div>
  );
}

export default function InterviewTab({ app, reloadApp }: TabProps) {
  const list = useLoad(() => api.listInterviews(app.id), [app.id]);
  const [current, setCurrent] = useState<Interview | null>(null);
  const [mode, setMode] = useState<InterviewMode>("mixed");
  const [persona, setPersona] = useState<Persona>("standard");
  const [num, setNum] = useState(3);
  const [followups, setFollowups] = useState(2);
  const [useExisting, setUseExisting] = useState(false);
  const { busy, error, run } = useAction();
  const sessions = list.data ?? [];
  const autoOpened = useRef(false);

  // 进入页面时，如果有进行中的面试，直接打开（只自动打开一次，用户返回列表后不再弹回去）
  useEffect(() => {
    if (autoOpened.current || !list.data) return;
    autoOpened.current = true;
    const act = list.data.find((s) => s.status === "active");
    if (act) setCurrent(act);
  }, [list.data]);

  const start = () =>
    run("start", async () => {
      const s = await api.startInterview(app.id, { mode, persona, num_questions: num, max_followups: followups, use_existing_questions: useExisting });
      setCurrent(s);
      list.reload();
    });

  if (list.loading && !list.data) return <Spinner label="加载中" />;

  if (current) {
    return (
      <div className="stack">
        <div className="row">
          <Button variant="ghost" size="sm" onClick={() => { setCurrent(null); list.reload(); }}>
            ← 返回面试列表
          </Button>
        </div>
        <Session
          initial={current}
          onChange={(s) => {
            if (s.status === "finished") {
              list.reload();
              reloadApp();
            }
          }}
        />
      </div>
    );
  }

  return (
    <div className="grid grid-main">
      <Card title="开始一场模拟面试">
        <div className="stack">
          <div>
            <div className="field-label">面试官风格</div>
            <div className="persona-grid">
              {(["friendly", "standard", "pressure"] as Persona[]).map((p) => (
                <button key={p} className={`persona ${persona === p ? "active" : ""}`} onClick={() => setPersona(p)}>
                  <strong>{PERSONA_LABEL[p]}</strong>
                  <span className="muted small">{PERSONA_DESC[p]}</span>
                </button>
              ))}
            </div>
          </div>
          <div className="form-grid">
            <Field label="题目方向">
              <select className="input" value={mode} onChange={(e) => setMode(e.target.value as InterviewMode)}>
                {(["mixed", "technical", "behavioral"] as InterviewMode[]).map((m) => (
                  <option key={m} value={m}>
                    {MODE_LABEL[m]}
                  </option>
                ))}
              </select>
            </Field>
            <Field label="题目数量">
              <input className="input" type="number" min={1} max={10} value={num} onChange={(e) => setNum(Math.max(1, Math.min(10, Number(e.target.value) || 1)))} />
            </Field>
            <Field label="每题最多追问">
              <input className="input" type="number" min={0} max={3} value={followups} onChange={(e) => setFollowups(Math.max(0, Math.min(3, Number(e.target.value) || 0)))} />
            </Field>
          </div>
          <label className="check">
            <input type="checkbox" checked={useExisting} onChange={(e) => setUseExisting(e.target.checked)} />
            优先使用「面试题」页已生成的题目
          </label>
          <ErrorBox error={error} />
          {busy ? (
            <Working label="正在准备面试" hint="生成题目计划，约 15–30 秒" />
          ) : (
            <Button variant="primary" onClick={start}>
              开始面试
            </Button>
          )}
        </div>
      </Card>
      <Card title="面试记录">
        {sessions.length === 0 ? (
          <Empty title="还没有模拟面试">结束后会生成整场复盘：逐题得分、题型得分和改进优先级。</Empty>
        ) : (
          <ul className="session-list">
            {sessions
              .slice()
              .sort((a, b) => b.created_at.localeCompare(a.created_at))
              .map((s) => (
                <li key={s.id}>
                  <button className="session-item" onClick={() => setCurrent(s)}>
                    <span className="grow left">
                      <strong>
                        {PERSONA_LABEL[s.persona]} · {MODE_LABEL[s.mode]}
                      </strong>
                      <span className="muted small">
                        {s.plan.length} 题 · {fmtRelative(s.created_at)}
                      </span>
                    </span>
                    {s.status === "active" ? <Badge tone="info">进行中</Badge> : <Badge tone={s.report && s.report.overall_score >= 75 ? "good" : s.report && s.report.overall_score >= 55 ? "mid" : "bad"}>{fmtScore(s.report?.overall_score)} 分</Badge>}
                  </button>
                </li>
              ))}
          </ul>
        )}
      </Card>
    </div>
  );
}
