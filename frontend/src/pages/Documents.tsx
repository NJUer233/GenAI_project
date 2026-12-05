import { useEffect, useState } from "react";
import { api } from "../api/endpoints";
import type { DocumentOut, Requirement } from "../api/types";
import { DocumentInput, docTitle } from "../components/DocumentInput";
import { WithPlaceholders } from "../components/Markdown";
import { Badge, Button, Card, Empty, ErrorBox, Modal, Spinner, Tabs, useConfirm, useToast, Working } from "../components/ui";
import { errMsg, useAction, useLoad } from "../lib/hooks";
import { CATEGORY_LABEL, fmtRelative } from "../lib/format";

const CATEGORIES = Object.keys(CATEGORY_LABEL);

/** 修正模型提取的 JD 要求：匹配、出题都以这份清单为准 */
function RequirementsEditor({ doc, onSaved }: { doc: DocumentOut; onSaved: (d: DocumentOut) => void }) {
  const [reqs, setReqs] = useState<Requirement[]>(doc.structured?.requirements ?? []);
  const { busy, error, run } = useAction();
  const toast = useToast();
  useEffect(() => setReqs(doc.structured?.requirements ?? []), [doc]);

  const set = (i: number, patch: Partial<Requirement>) => setReqs(reqs.map((r, j) => (j === i ? { ...r, ...patch } : r)));
  const add = () => {
    const n = Math.max(0, ...reqs.map((r) => Number(r.id.replace(/\D/g, "")) || 0)) + 1;
    setReqs([...reqs, { id: `R${n}`, text: "", category: "hard_skill", priority: "must", keywords: [] }]);
  };
  const save = () =>
    run("save", async () => {
      const cleaned = reqs.filter((r) => r.text.trim()).map((r) => ({ ...r, text: r.text.trim() }));
      const d = await api.patchDocument(doc.id, { structured: { ...doc.structured, requirements: cleaned } });
      toast("已保存。相关投递需要重新匹配才会生效", "success");
      onSaved(d);
    });

  return (
    <div className="stack">
      <div className="muted small">模型从 JD 中提取的任职要求。识别错了可以直接改；"A 或 B"这类可替代的要求请写成一条。</div>
      <div className="req-editor">
        {reqs.map((r, i) => (
          <div key={i} className="req-row">
            <span className="mono muted">{r.id}</span>
            <input className="input grow" value={r.text} onChange={(e) => set(i, { text: e.target.value })} />
            <select className="input input-sm" value={r.priority} onChange={(e) => set(i, { priority: e.target.value as Requirement["priority"] })}>
              <option value="must">必须</option>
              <option value="nice">加分</option>
            </select>
            <select className="input input-sm" value={r.category} onChange={(e) => set(i, { category: e.target.value })}>
              {CATEGORIES.map((c) => (
                <option key={c} value={c}>
                  {CATEGORY_LABEL[c]}
                </option>
              ))}
            </select>
            <button className="icon-btn" title="删除" onClick={() => setReqs(reqs.filter((_, j) => j !== i))}>
              ×
            </button>
          </div>
        ))}
      </div>
      <ErrorBox error={error} />
      <div className="row gap-sm">
        <Button onClick={add}>+ 添加要求</Button>
        <Button variant="primary" loading={busy === "save"} onClick={save}>
          保存要求清单
        </Button>
      </div>
    </div>
  );
}

function ResumeSummary({ doc }: { doc: DocumentOut }) {
  const s = doc.structured;
  if (!s) return <span className="muted">还没有结构化信息，可以点击「重新解析」。</span>;
  return (
    <div className="stack-sm">
      {s.summary && <p>{s.summary}</p>}
      {s.skills?.length > 0 && <div className="tags">{s.skills.map((k) => <span key={k} className="tag">{k}</span>)}</div>}
      {s.experiences?.map((e, i) => (
        <div key={i} className="exp">
          <strong>{[e.title, e.organization].filter(Boolean).join(" · ") || "经历"}</strong>
          {e.period && <span className="muted small"> {e.period}</span>}
          <ul className="list">{e.bullets.map((b, j) => <li key={j}>{b}</li>)}</ul>
        </div>
      ))}
    </div>
  );
}

function DocDetail({ doc, onChange, onDeleted }: { doc: DocumentOut; onChange: (d: DocumentOut) => void; onDeleted: () => void }) {
  const [view, setView] = useState<"structured" | "text">("structured");
  const [editing, setEditing] = useState(false);
  const [text, setText] = useState(doc.text);
  const { busy, error, run } = useAction();
  const { confirm, node } = useConfirm();
  const toast = useToast();
  useEffect(() => {
    setText(doc.text);
    setEditing(false);
  }, [doc]);

  const saveText = () =>
    run("text", async () => {
      onChange(await api.patchDocument(doc.id, { text }));
      setEditing(false);
      toast("已保存并重新解析", "success");
    });
  const reparse = () => run("parse", async () => onChange(await api.parseDocument(doc.id)));
  const remove = async () => {
    if (!(await confirm("删除文档", "使用这份文档的投递（及其匹配报告、练习记录）会一并删除，且无法恢复。", true))) return;
    try {
      await api.deleteDocument(doc.id);
      onDeleted();
    } catch (e) {
      toast(errMsg(e), "error");
    }
  };

  const redactions = Object.entries(doc.pii_redactions ?? {}).filter(([, n]) => n > 0);
  return (
    <Card
      title={docTitle(doc)}
      extra={
        <div className="row gap-sm">
          <Button size="sm" loading={busy === "parse"} onClick={reparse}>
            重新解析
          </Button>
          <Button size="sm" variant="ghost" className="text-danger" onClick={remove}>
            删除
          </Button>
        </div>
      }
    >
      <div className="row gap-sm wrap">
        <Badge tone="info">{doc.kind === "resume" ? "简历" : "JD"}</Badge>
        <Badge tone="muted">{doc.source === "upload" ? "上传" : doc.source === "url" ? "链接" : "粘贴"}</Badge>
        {redactions.length > 0 && (
          <Badge tone="good" title="发送给模型前已隐去">
            已脱敏：{redactions.map(([k, n]) => `${k} ×${n}`).join("，")}
          </Badge>
        )}
        <span className="muted small">更新于 {fmtRelative(doc.updated_at)}</span>
        {doc.source_url && (
          <a className="small" href={doc.source_url} target="_blank" rel="noopener noreferrer">
            原始链接 ↗
          </a>
        )}
      </div>
      <Tabs
        tabs={[
          { key: "structured" as const, label: doc.kind === "jd" ? "任职要求" : "结构化信息" },
          { key: "text" as const, label: "原文" },
        ]}
        active={view}
        onChange={setView}
      />
      {busy === "parse" && <Working label="正在重新解析" />}
      {view === "structured" && busy !== "parse" && (doc.kind === "jd" ? <RequirementsEditor doc={doc} onSaved={onChange} /> : <ResumeSummary doc={doc} />)}
      {view === "text" &&
        (editing ? (
          <div className="stack">
            <textarea className="textarea" rows={18} value={text} onChange={(e) => setText(e.target.value)} />
            <div className="muted small">保存后会重新解析（约 5–15 秒）。脱敏标记如 [PHONE] 请保留。</div>
            {busy === "text" ? (
              <Working label="保存并重新解析" />
            ) : (
              <div className="row gap-sm">
                <Button variant="primary" onClick={saveText}>
                  保存
                </Button>
                <Button onClick={() => setEditing(false)}>取消</Button>
              </div>
            )}
          </div>
        ) : (
          <div className="stack">
            <div className="doc-text">
              <WithPlaceholders text={doc.text} />
            </div>
            <div>
              <Button size="sm" onClick={() => setEditing(true)}>
                编辑原文
              </Button>
            </div>
          </div>
        ))}
      <ErrorBox error={error} />
      {node}
    </Card>
  );
}

export default function Documents() {
  const list = useLoad(() => api.listDocuments(), []);
  const [sel, setSel] = useState<string | null>(null);
  const [adding, setAdding] = useState<"resume" | "jd" | null>(null);
  const docs = list.data ?? [];
  const current = docs.find((d) => d.id === sel) ?? null;

  useEffect(() => {
    if (!sel && docs.length) setSel(docs[0].id);
  }, [docs, sel]);

  const replace = (d: DocumentOut) => list.setData(docs.map((x) => (x.id === d.id ? d : x)));

  const group = (kind: "resume" | "jd") => (
    <div className="doc-group">
      <div className="row between">
        <h4>{kind === "resume" ? "简历" : "岗位 JD"}</h4>
        <Button size="sm" variant="ghost" onClick={() => setAdding(kind)}>
          + 新建
        </Button>
      </div>
      {docs
        .filter((d) => d.kind === kind)
        .map((d) => (
          <button key={d.id} className={`doc-item ${d.id === sel ? "active" : ""}`} onClick={() => setSel(d.id)}>
            <strong>{docTitle(d)}</strong>
            <span className="muted small">{fmtRelative(d.created_at)}</span>
          </button>
        ))}
    </div>
  );

  return (
    <div className="page">
      <h1 className="page-title">简历与 JD</h1>
      <ErrorBox error={list.error} onRetry={list.reload} />
      {list.loading && !list.data ? (
        <Spinner label="加载中" />
      ) : docs.length === 0 ? (
        <Card>
          <Empty
            title="还没有文档"
            action={
              <div className="row gap-sm">
                <Button variant="primary" onClick={() => setAdding("resume")}>
                  添加简历
                </Button>
                <Button onClick={() => setAdding("jd")}>添加 JD</Button>
              </div>
            }
          >
            也可以在「新建投递」时直接添加。
          </Empty>
        </Card>
      ) : (
        <div className="split">
          <aside className="split-side">
            {group("resume")}
            {group("jd")}
          </aside>
          <div className="split-main">
            {current && (
              <DocDetail
                key={current.id}
                doc={current}
                onChange={replace}
                onDeleted={() => {
                  setSel(null);
                  list.reload();
                }}
              />
            )}
          </div>
        </div>
      )}
      <Modal open={!!adding} wide title={adding === "resume" ? "新建简历" : "新建岗位 JD"} onClose={() => setAdding(null)}>
        {adding && (
          <DocumentInput
            kind={adding}
            onCreated={(d) => {
              setAdding(null);
              list.setData([d, ...docs]);
              setSel(d.id);
            }}
          />
        )}
      </Modal>
    </div>
  );
}
