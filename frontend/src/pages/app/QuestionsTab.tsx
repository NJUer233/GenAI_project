import { useState } from "react";
import { api } from "../../api/endpoints";
import type { Answer, FeedbackResult, Question, QuestionType } from "../../api/types";
import { WithPlaceholders } from "../../components/Markdown";
import { Badge, Bar, Button, Card, ErrorBox, Field, Rating, ScoreRing, Spinner, Working } from "../../components/ui";
import { useAction, useLoad } from "../../lib/hooks";
import { COMPETENCY_LABEL, DIFFICULTY_LABEL, DIM_LABEL, fmtRelative, fmtScore, label, QTYPE_LABEL, scoreTone } from "../../lib/format";
import type { TabProps } from "../ApplicationDetail";

const QTYPES: QuestionType[] = ["technical", "behavioral", "resume_deep_dive", "gap_probe", "situational"];

export function FeedbackView({ fb, id }: { fb: FeedbackResult; id?: string }) {
  return (
    <div className="feedback">
      <div className="feedback-head">
        <ScoreRing score={fb.overall_score} size={84} />
        <div className="grow">
          <div className="dims">
            {fb.dimensions.map((d) => (
              <div key={d.name} className="dim">
                <div className="dim-head">
                  <span>{label(DIM_LABEL, d.name)}</span>
                  <strong>{d.score}/5</strong>
                </div>
                <Bar value={d.score} max={5} />
                {d.comment && <div className="small">{d.comment}</div>}
                {d.answer_excerpt && (
                  <div className={`small quote ${d.excerpt_verified ? "" : "quote-bad"}`} title={d.excerpt_verified ? "引用已在你的回答中核实" : "引用未在你的回答中找到"}>
                    “{d.answer_excerpt}”
                  </div>
                )}
              </div>
            ))}
          </div>
        </div>
      </div>
      {fb.delta_vs_previous !== null && fb.delta_vs_previous !== undefined && (
        <Badge tone={fb.delta_vs_previous >= 0 ? "good" : "bad"}>
          较上次 {fb.delta_vs_previous >= 0 ? "+" : ""}
          {fmtScore(fb.delta_vs_previous)} 分
        </Badge>
      )}
      <div className="grid grid-2">
        <div>
          <h4>做得好的</h4>
          <ul className="list list-good">{fb.strengths.map((s, i) => <li key={i}>{s}</li>)}</ul>
        </div>
        <div>
          <h4>需要改进</h4>
          <ul className="list list-bad">{fb.weaknesses.map((s, i) => <li key={i}>{s}</li>)}</ul>
        </div>
      </div>
      {(fb.covered_answer_points.length > 0 || fb.missed_answer_points.length > 0) && (
        <div className="grid grid-2">
          <div>
            <h4>覆盖到的要点</h4>
            <div className="tags">{fb.covered_answer_points.map((s, i) => <span key={i} className="tag tag-good">{s}</span>)}</div>
          </div>
          <div>
            <h4>遗漏的要点</h4>
            <div className="tags">{fb.missed_answer_points.map((s, i) => <span key={i} className="tag tag-bad">{s}</span>)}</div>
          </div>
        </div>
      )}
      {fb.revision_steps.length > 0 && (
        <>
          <h4>修改步骤</h4>
          <ol className="steps">{fb.revision_steps.map((s, i) => <li key={i}>{s.action}</li>)}</ol>
        </>
      )}
      {fb.improved_answer_outline && (
        <>
          <h4>示范提纲</h4>
          <div className="outline">
            <WithPlaceholders text={fb.improved_answer_outline} />
          </div>
          <div className="muted small">标黄的 [请补充：…] 需要你用自己的真实经历填写，系统不会替你编造。</div>
        </>
      )}
      {fb.unsupported_numbers.length > 0 && (
        <div className="alert alert-warn small">示范提纲中这些数字在你的回答和简历里都没有出处，使用前请确认：{fb.unsupported_numbers.join("、")}</div>
      )}
      {fb.follow_up_question && (
        <div className="followup">
          <span className="muted small">面试官可能追问</span>
          <div>{fb.follow_up_question}</div>
        </div>
      )}
      {id && (
        <div className="row end">
          <Rating target="feedback" id={id} />
        </div>
      )}
    </div>
  );
}

function QuestionCard({ q, onReplaced, onAnswered }: { q: Question; onReplaced: (q: Question) => void; onAnswered: () => void }) {
  const [open, setOpen] = useState(false);
  const [showPoints, setShowPoints] = useState(false);
  const [text, setText] = useState("");
  const [sel, setSel] = useState<number | null>(null);
  const answers = useLoad(() => api.listAnswers(q.id), [q.id]);
  const stories = useLoad(() => (open ? api.questionStories(q.id) : Promise.resolve(null)), [q.id, open]);
  const { busy, error, run } = useAction();
  const p = q.payload;
  const list: Answer[] = answers.data ?? [];
  const latest = list[list.length - 1];
  const shown = sel === null ? latest : list.find((a) => a.attempt_no === sel) ?? latest;

  const submit = () =>
    run("answer", async () => {
      const a = await api.answer(q.id, text.trim());
      answers.setData([...list, a]);
      setSel(null);
      setText("");
      onAnswered();
    });
  const regen = () =>
    run("regen", async () => {
      onReplaced(await api.regenerateQuestion(q.id));
    });

  return (
    <div className={`qcard ${open ? "open" : ""}`}>
      <button className="qcard-head" onClick={() => setOpen((v) => !v)}>
        <span className="qno">Q{q.position}</span>
        <span className="grow left">{p.question}</span>
        <span className="qmeta">
          <Badge tone="info">{label(QTYPE_LABEL, p.type)}</Badge>
          <Badge tone="muted">{label(DIFFICULTY_LABEL, p.difficulty)}</Badge>
          {latest?.feedback ? (
            <Badge tone={scoreTone(latest.feedback.overall_score) === "good" ? "good" : scoreTone(latest.feedback.overall_score) === "mid" ? "mid" : "bad"}>
              {fmtScore(latest.feedback.overall_score)} 分 · {list.length} 次
            </Badge>
          ) : (
            <Badge tone="muted">未作答</Badge>
          )}
        </span>
      </button>
      {open && (
        <div className="qcard-body">
          <div className="why">
            <span className="muted small">为什么问这道题</span>
            <div>{p.why_asked}</div>
            {p.linked_resume_excerpt && <div className="quote small">关联简历：“{p.linked_resume_excerpt}”</div>}
            {p.linked_requirement_ids.length > 0 && <div className="mono muted small">对应 JD 要求：{p.linked_requirement_ids.join(" ")}</div>}
          </div>

          {(stories.data?.recommendations.length ?? 0) > 0 && (
            <div className="hint-box">
              可以用故事库里的：
              {stories.data!.recommendations.map((s) => (
                <span key={s.story_id} className="tag">
                  {s.title}
                  {s.competencies.length > 0 && <span className="muted"> · {s.competencies.map((c) => label(COMPETENCY_LABEL, c)).join("/")}</span>}
                </span>
              ))}
            </div>
          )}

          {p.answer_points.length > 0 && (
            <div>
              <button className="link-btn" onClick={() => setShowPoints((v) => !v)}>
                {showPoints ? "收起参考要点" : "查看参考要点（建议先自己答）"}
              </button>
              {showPoints && <ul className="list">{p.answer_points.map((s, i) => <li key={i}>{s}</li>)}</ul>}
            </div>
          )}

          <Field label={list.length ? `第 ${list.length + 1} 次作答` : "你的回答"} hint="像面试时一样口语化作答即可；行为题建议包含背景、任务、行动、结果。">
            <textarea className="textarea" rows={6} maxLength={8000} value={text} onChange={(e) => setText(e.target.value)} placeholder="在这里写下你的回答…" />
          </Field>
          <ErrorBox error={error} />
          {busy === "answer" ? (
            <Working label="正在评估你的回答" hint="四个维度打分，引用会回查你的原话，约 10–20 秒" />
          ) : (
            <div className="row gap-sm">
              <Button variant="primary" disabled={text.trim().length < 10} onClick={submit}>
                提交并获取反馈
              </Button>
              {list.length === 0 && (
                <Button variant="ghost" loading={busy === "regen"} onClick={regen}>
                  换一道题
                </Button>
              )}
            </div>
          )}

          {answers.loading && !answers.data && <Spinner />}
          {shown && (
            <div className="answer-block">
              <div className="row between wrap">
                <h4>反馈</h4>
                {list.length > 1 && (
                  <div className="chips">
                    {list.map((a) => (
                      <button key={a.id} className={`chip ${shown.id === a.id ? "active" : ""}`} onClick={() => setSel(a.attempt_no)}>
                        第 {a.attempt_no} 次 {a.feedback ? `· ${fmtScore(a.feedback.overall_score)}` : ""}
                      </button>
                    ))}
                  </div>
                )}
              </div>
              <details className="my-answer">
                <summary>
                  我的回答 <span className="muted small">{fmtRelative(shown.created_at)}</span>
                </summary>
                <div className="prewrap">{shown.text}</div>
              </details>
              {shown.feedback ? <FeedbackView fb={shown.feedback.result} id={shown.feedback.id} /> : <span className="muted">这次作答没有生成反馈。</span>}
            </div>
          )}
        </div>
      )}
    </div>
  );
}

export default function QuestionsTab({ app, reloadApp }: TabProps) {
  const qs = useLoad(() => api.listQuestions(app.id), [app.id]);
  const { busy, error, run } = useAction();
  const [count, setCount] = useState(5);
  const [types, setTypes] = useState<QuestionType[]>([]);
  const [extra, setExtra] = useState("");
  const [showGen, setShowGen] = useState(false);

  const generate = () =>
    run("gen", async () => {
      const r = await api.generateQuestions(app.id, { count, focus_types: types.length ? types : null, extra_instruction: extra.trim() || null });
      qs.setData(r);
      setShowGen(false);
      reloadApp();
    });

  const toggle = (t: QuestionType) => setTypes((xs) => (xs.includes(t) ? xs.filter((x) => x !== t) : [...xs, t]));
  const list = qs.data ?? [];

  const generator = (
    <div className="stack">
      <div className="form-grid">
        <Field label="题目数量">
          <input className="input" type="number" min={1} max={10} value={count} onChange={(e) => setCount(Math.max(1, Math.min(10, Number(e.target.value) || 1)))} />
        </Field>
        <Field label="额外要求（可选）">
          <input className="input" value={extra} maxLength={500} placeholder="如：多问 SQL 和 A/B 测试" onChange={(e) => setExtra(e.target.value)} />
        </Field>
      </div>
      <div>
        <div className="field-label">题型（不选则自动搭配）</div>
        <div className="chips">
          {QTYPES.map((t) => (
            <button key={t} className={`chip ${types.includes(t) ? "active" : ""}`} onClick={() => toggle(t)}>
              {QTYPE_LABEL[t]}
            </button>
          ))}
        </div>
      </div>
      <ErrorBox error={error} />
      {busy ? (
        <Working label="正在出题" hint="结合 JD 要求、匹配差距和你的简历出题，并避开已经出过的题，约 20–40 秒" />
      ) : (
        <div className="row gap-sm">
          <Button variant="primary" onClick={generate}>
            生成 {count} 道题
          </Button>
          {list.length > 0 && <Button onClick={() => setShowGen(false)}>取消</Button>}
        </div>
      )}
    </div>
  );

  if (qs.loading && !qs.data) return <Spinner label="加载中" />;
  if (qs.error) return <ErrorBox error={qs.error} onRetry={qs.reload} />;

  if (!list.length) {
    return (
      <Card title="生成面试题">
        <p className="muted">题目会结合 JD 要求、匹配报告里的差距和你的简历经历。建议先生成匹配报告，题目会更有针对性。</p>
        {generator}
      </Card>
    );
  }

  return (
    <div className="stack">
      <div className="row between">
        <span className="muted">当前这批 {list.length} 道题。点击题目展开作答。</span>
        {!showGen && (
          <Button variant="primary" onClick={() => setShowGen(true)}>
            生成新一批
          </Button>
        )}
      </div>
      {showGen && <Card title="生成新一批题目">{generator}</Card>}
      <div className="stack-sm">
        {list.map((q) => (
          <QuestionCard
            key={q.id}
            q={q}
            onReplaced={(nq) => qs.setData(list.map((x) => (x.id === q.id ? nq : x)))}
            onAnswered={reloadApp}
          />
        ))}
      </div>
    </div>
  );
}
