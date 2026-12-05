import { useState } from "react";
import { api } from "../../api/endpoints";
import type { PolishOut, ResumeHealth, Story, StoryIn } from "../../api/types";
import { WithPlaceholders } from "../../components/Markdown";
import { Badge, Bar, Button, Card, CopyButton, Empty, ErrorBox, Field, Modal, Rating, ScoreRing, Spinner, Tabs, useConfirm, Working } from "../../components/ui";
import { useAction, useLoad } from "../../lib/hooks";
import { COMPETENCY_LABEL, fmtScore, HEALTH_CATEGORY_LABEL, label, SEVERITY_LABEL } from "../../lib/format";
import type { TabProps } from "../ApplicationDetail";
import { useMeta } from "../../lib/meta";

type Sub = "health" | "polish" | "stories";
const SEV_TONE = { high: "bad", medium: "mid", low: "muted" } as const;

function HealthPanel({ app }: TabProps) {
  const [h, setH] = useState<ResumeHealth | null>(null);
  const { busy, error, run } = useAction();
  const check = () => run("h", async () => setH(await api.health(app.resume_id, app.jd_id)));

  if (busy) return <Working label="正在体检简历" hint="规则检查结构、篇幅、量化、措辞和 JD 关键词，再由模型补充定性问题，约 10–20 秒" />;
  if (!h)
    return (
      <Card>
        <Empty title="简历体检" action={<Button variant="primary" onClick={check}>开始体检</Button>}>
          检查结构是否完整、条目是否量化、措辞是否有力，以及对这个岗位 JD 关键词的覆盖情况。
        </Empty>
        <ErrorBox error={error} />
      </Card>
    );

  const issues = h.issues.slice().sort((a, b) => ["high", "medium", "low"].indexOf(a.severity) - ["high", "medium", "low"].indexOf(b.severity));
  return (
    <div className="stack">
      <Card title="体检结果" extra={<Button size="sm" onClick={check}>重新体检</Button>}>
        <div className="overview">
          <ScoreRing score={h.score} size={120} label="健康分" />
          <div className="grow stack-sm">
            {h.summary && <p className="summary">{h.summary}</p>}
            <div className="kv-bars">
              {Object.entries(h.sub_scores).map(([k, v]) => (
                <div key={k} className="kv-bar">
                  <span>{label(HEALTH_CATEGORY_LABEL, k)}</span>
                  <Bar value={v} />
                  <span className="num">{fmtScore(v)}</span>
                </div>
              ))}
            </div>
            {h.sections_missing.length > 0 && <div className="small">缺少的板块：{h.sections_missing.join("、")}</div>}
          </div>
        </div>
      </Card>
      {h.keyword_coverage && (
        <Card title={`JD 关键词覆盖 ${Math.round(h.keyword_coverage.rate * 100)}%`}>
          <div className="tags">
            {h.keyword_coverage.covered.map((k) => (
              <span key={k} className="tag tag-good">
                ✓ {k}
              </span>
            ))}
            {h.keyword_coverage.missing.map((k) => (
              <span key={k} className="tag tag-bad">
                ✗ {k}
              </span>
            ))}
          </div>
        </Card>
      )}
      <Card title={`问题清单（${issues.length}）`}>
        {issues.length === 0 ? (
          <span className="muted">没有发现明显问题。</span>
        ) : (
          <div className="issues">
            {issues.map((i, idx) => (
              <div key={idx} className="issue">
                <div className="row gap-sm">
                  <Badge tone={SEV_TONE[i.severity]}>{SEVERITY_LABEL[i.severity]}</Badge>
                  <Badge tone="muted">{label(HEALTH_CATEGORY_LABEL, i.category)}</Badge>
                  <Badge tone="muted">{i.source === "rule" ? "规则" : "模型"}</Badge>
                </div>
                {i.excerpt && <div className="quote small">“{i.excerpt}”</div>}
                <div>{i.problem}</div>
                <div className="suggest">→ {i.suggestion}</div>
              </div>
            ))}
          </div>
        )}
      </Card>
    </div>
  );
}

function PolishPanel({ app }: TabProps) {
  const [res, setRes] = useState<PolishOut | null>(null);
  const [n, setN] = useState(5);
  const { busy, error, run } = useAction();
  const go = () => run("p", async () => setRes(await api.polish(app.id, { max_items: n })));

  return (
    <div className="stack">
      <Card title="面向这个岗位润色简历条目">
        <p className="muted">
          按 JD 要求改写最相关的经历条目。规则：不新增事实；缺的数据用 <mark className="placeholder">[请补充：…]</mark> 占位；改写后出现的、原文没有的数字会被标出。
        </p>
        <div className="row gap-sm">
          <Field label="改写条数">
            <input className="input input-sm" type="number" min={1} max={10} value={n} onChange={(e) => setN(Math.max(1, Math.min(10, Number(e.target.value) || 1)))} />
          </Field>
          {busy ? (
            <Working label="正在润色" hint="约 10–20 秒" />
          ) : (
            <Button variant="primary" onClick={go}>
              {res ? "重新润色" : "开始润色"}
            </Button>
          )}
        </div>
        <ErrorBox error={error} />
      </Card>
      {res && (
        <Card title={`改写结果（${res.result.items.length}）`} extra={<Rating target="polish" id={res.id} />}>
          <div className="stack">
            {res.result.items.map((it, i) => (
              <div key={i} className="polish-item">
                <div className="polish-before">
                  <span className="muted small">原文{!it.original_found_in_resume && "（未在简历中逐字找到）"}</span>
                  <div>{it.original}</div>
                </div>
                <div className="polish-after">
                  <div className="row between">
                    <span className="muted small">改写</span>
                    <CopyButton text={it.rewritten} />
                  </div>
                  <div>
                    <WithPlaceholders text={it.rewritten} />
                  </div>
                </div>
                {it.rationale && <div className="small muted">思路：{it.rationale}</div>}
                {it.needs_user_input.length > 0 && <div className="small">需要你补充：{it.needs_user_input.join("；")}</div>}
                {it.unsupported_numbers.length > 0 && <div className="alert alert-warn small">这些数字原文中没有，请确认属实再用：{it.unsupported_numbers.join("、")}</div>}
              </div>
            ))}
          </div>
        </Card>
      )}
    </div>
  );
}

const EMPTY_STORY: StoryIn = { title: "", situation: "", task: "", action: "", result: "", competencies: [], suitable_questions: [] };

/** 打开时按 key 重新挂载，表单初始值直接取自传入的故事 */
function StoryEditor({ story, onClose, onSave }: { story: Story | null; onClose: () => void; onSave: (s: StoryIn) => Promise<void> }) {
  const meta = useMeta();
  const comps = meta?.competencies ?? Object.keys(COMPETENCY_LABEL);
  const p = story?.payload;
  const [f, setF] = useState<StoryIn>(() =>
    p ? { title: p.title, situation: p.situation, task: p.task, action: p.action, result: p.result, competencies: p.competencies ?? [], suitable_questions: p.suitable_questions ?? [] } : EMPTY_STORY,
  );
  const [qs, setQs] = useState(() => (p?.suitable_questions ?? []).join("\n"));
  const [busy, setBusy] = useState(false);

  const toggle = (c: string) => setF({ ...f, competencies: f.competencies.includes(c) ? f.competencies.filter((x) => x !== c) : [...f.competencies, c] });
  return (
    <Modal
      open
      wide
      title={story ? "编辑故事" : "新增故事"}
      onClose={onClose}
      footer={
        <>
          <Button onClick={onClose}>取消</Button>
          <Button
            variant="primary"
            disabled={!f.title.trim()}
            loading={busy}
            onClick={async () => {
              setBusy(true);
              try {
                await onSave({ ...f, suitable_questions: qs.split("\n").map((x) => x.trim()).filter(Boolean) });
              } finally {
                setBusy(false);
              }
            }}
          >
            保存
          </Button>
        </>
      }
    >
      <div className="stack">
        <Field label="标题">
          <input className="input" maxLength={200} value={f.title} onChange={(e) => setF({ ...f, title: e.target.value })} />
        </Field>
        <div className="form-grid form-grid-2">
          <Field label="S · 背景">
            <textarea className="textarea" rows={3} value={f.situation} onChange={(e) => setF({ ...f, situation: e.target.value })} />
          </Field>
          <Field label="T · 任务">
            <textarea className="textarea" rows={3} value={f.task} onChange={(e) => setF({ ...f, task: e.target.value })} />
          </Field>
          <Field label="A · 行动">
            <textarea className="textarea" rows={3} value={f.action} onChange={(e) => setF({ ...f, action: e.target.value })} />
          </Field>
          <Field label="R · 结果">
            <textarea className="textarea" rows={3} value={f.result} onChange={(e) => setF({ ...f, result: e.target.value })} />
          </Field>
        </div>
        <div>
          <div className="field-label">体现的能力</div>
          <div className="chips">
            {comps.map((c) => (
              <button key={c} className={`chip ${f.competencies.includes(c) ? "active" : ""}`} onClick={() => toggle(c)}>
                {label(COMPETENCY_LABEL, c)}
              </button>
            ))}
          </div>
        </div>
        <Field label="适合回答的问题" hint="每行一个">
          <textarea className="textarea" rows={3} value={qs} onChange={(e) => setQs(e.target.value)} />
        </Field>
      </div>
    </Modal>
  );
}

function StoriesPanel({ app }: TabProps) {
  const meta = useMeta();
  const data = useLoad(() => api.listStories(app.resume_id), [app.resume_id]);
  const { busy, error, run } = useAction();
  const { confirm, node } = useConfirm();
  const [edit, setEdit] = useState<{ open: boolean; story: Story | null }>({ open: false, story: null });
  const items = data.data?.items ?? [];
  const cov = data.data?.coverage;
  const comps = meta?.competencies ?? Object.keys(COMPETENCY_LABEL);

  const generate = async () => {
    const hasGenerated = items.some((s) => s.source === "generated");
    if (hasGenerated && !(await confirm("重新提炼故事", "将替换之前自动提炼的故事；你手动新增的故事会保留。"))) return;
    await run("gen", async () => {
      await api.generateStories(app.resume_id, true);
      await data.reload();
    });
  };
  const save = async (s: StoryIn) => {
    await run("save", async () => {
      if (edit.story) await api.updateStory(edit.story.id, s);
      else await api.addStory(app.resume_id, s);
      setEdit({ open: false, story: null });
      await data.reload();
    });
  };
  const remove = async (s: Story) => {
    if (!(await confirm("删除故事", `删除「${s.payload.title}」？`, true))) return;
    await run("del", async () => {
      await api.deleteStory(s.id);
      await data.reload();
    });
  };

  if (data.loading && !data.data) return <Spinner label="加载中" />;
  return (
    <div className="stack">
      <Card
        title="STAR 故事库"
        extra={
          <div className="row gap-sm">
            <Button size="sm" onClick={() => setEdit({ open: true, story: null })}>
              手动新增
            </Button>
            <Button size="sm" variant="primary" loading={busy === "gen"} onClick={generate}>
              {items.length ? "重新提炼" : "从简历提炼"}
            </Button>
          </div>
        }
      >
        <p className="muted">行为面试的素材库。故事只来自你的简历，缺的细节会标为待补充；面试题页会为每道题推荐可用的故事。</p>
        {busy === "gen" && <Working label="正在从简历提炼故事" hint="约 15–25 秒" />}
        {cov && (
          <div className="coverage">
            {comps.map((c) => {
              const n = cov.counts[c] ?? 0;
              const missing = cov.missing_core.includes(c);
              return (
                <span key={c} className={`cov ${n ? "cov-on" : ""} ${missing ? "cov-missing" : ""}`} title={missing ? "常考能力，还没有故事" : ""}>
                  {label(COMPETENCY_LABEL, c)} <strong>{n}</strong>
                </span>
              );
            })}
          </div>
        )}
        {cov && cov.missing_core.length > 0 && (
          <div className="alert alert-warn small">还缺这些常考能力的故事：{cov.missing_core.map((c) => label(COMPETENCY_LABEL, c)).join("、")}。可以回忆课程项目、社团、比赛中的经历手动补充。</div>
        )}
        <ErrorBox error={error} />
      </Card>
      {items.length === 0 ? (
        <Card>
          <Empty title="故事库是空的">点击「从简历提炼」自动生成，或手动新增。</Empty>
        </Card>
      ) : (
        <div className="story-grid">
          {items.map((s) => {
            const p = s.payload;
            return (
              <div key={s.id} className="story">
                <div className="row between gap-sm">
                  <strong>{p.title}</strong>
                  <span className="row gap-sm nowrap">
                    {s.source === "manual" ? <Badge tone="info">手动</Badge> : p.source_verified === false ? <Badge tone="bad">依据未核实</Badge> : null}
                    <button className="link-btn" onClick={() => setEdit({ open: true, story: s })}>
                      编辑
                    </button>
                    <button className="link-btn text-danger" onClick={() => remove(s)}>
                      删除
                    </button>
                  </span>
                </div>
                <div className="tags">{p.competencies.map((c) => <span key={c} className="tag">{label(COMPETENCY_LABEL, c)}</span>)}</div>
                <dl className="star-grid">
                  <dt>S</dt>
                  <dd><WithPlaceholders text={p.situation || "—"} /></dd>
                  <dt>T</dt>
                  <dd><WithPlaceholders text={p.task || "—"} /></dd>
                  <dt>A</dt>
                  <dd><WithPlaceholders text={p.action || "—"} /></dd>
                  <dt>R</dt>
                  <dd><WithPlaceholders text={p.result || "—"} /></dd>
                </dl>
                {(p.missing_details?.length ?? 0) > 0 && <div className="small muted">待补充：{p.missing_details!.join("；")}</div>}
              </div>
            );
          })}
        </div>
      )}
      {edit.open && <StoryEditor key={edit.story?.id ?? "new"} story={edit.story} onClose={() => setEdit({ open: false, story: null })} onSave={save} />}
      {node}
    </div>
  );
}

export default function ResumeTab(props: TabProps) {
  const [sub, setSub] = useState<Sub>("health");
  return (
    <div className="stack">
      <div className="subtabs">
        <Tabs
          tabs={[
            { key: "health" as Sub, label: "简历体检" },
            { key: "polish" as Sub, label: "条目润色" },
            { key: "stories" as Sub, label: "STAR 故事库" },
          ]}
          active={sub}
          onChange={setSub}
        />
      </div>
      {sub === "health" && <HealthPanel {...props} />}
      {sub === "polish" && <PolishPanel {...props} />}
      {sub === "stories" && <StoriesPanel {...props} />}
    </div>
  );
}
