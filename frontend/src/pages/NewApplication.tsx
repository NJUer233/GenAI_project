import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { api } from "../api/endpoints";
import type { AppStatus, DocumentOut } from "../api/types";
import { DocumentInput, docTitle } from "../components/DocumentInput";
import { Button, Card, ErrorBox, Field, Working } from "../components/ui";
import { errMsg, useLoad } from "../lib/hooks";
import { fmtRelative, fromLocalInput, STATUS_LABEL } from "../lib/format";

function DocStep({ kind, value, onChange }: { kind: "resume" | "jd"; value: DocumentOut | null; onChange: (d: DocumentOut | null) => void }) {
  const docs = useLoad(() => api.listDocuments(kind), [kind]);
  const [creating, setCreating] = useState(false);
  const list = docs.data ?? [];
  const what = kind === "resume" ? "简历" : "岗位 JD";

  if (value) {
    const reqs = value.structured?.requirements;
    return (
      <div className="picked">
        <div className="grow">
          <strong>{docTitle(value)}</strong>
          <div className="muted small">
            {kind === "jd" && reqs ? `识别出 ${reqs.length} 条任职要求` : `${value.text.length} 字`}
            {Object.keys(value.pii_redactions ?? {}).length > 0 && " · 已隐去联系方式"}
          </div>
        </div>
        <Button size="sm" variant="ghost" onClick={() => onChange(null)}>
          更换
        </Button>
      </div>
    );
  }

  return (
    <div className="stack">
      {list.length > 0 && !creating && (
        <>
          <div className="muted small">选择已有的{what}：</div>
          <div className="pick-list">
            {list.map((d) => (
              <button key={d.id} className="pick-item" onClick={() => onChange(d)}>
                <strong>{docTitle(d)}</strong>
                <span className="muted small">{fmtRelative(d.created_at)}</span>
              </button>
            ))}
          </div>
          <Button variant="ghost" onClick={() => setCreating(true)}>
            + 新建{what}
          </Button>
        </>
      )}
      {(creating || list.length === 0) && !docs.loading && (
        <DocumentInput
          kind={kind}
          onCreated={(d) => {
            setCreating(false);
            docs.reload();
            onChange(d);
          }}
        />
      )}
    </div>
  );
}

export default function NewApplication() {
  const nav = useNavigate();
  const [resume, setResume] = useState<DocumentOut | null>(null);
  const [jd, setJd] = useState<DocumentOut | null>(null);
  const [title, setTitle] = useState("");
  const [status, setStatus] = useState<AppStatus>("preparing");
  const [priority, setPriority] = useState(2);
  const [deadline, setDeadline] = useState("");
  const [interviewAt, setInterviewAt] = useState("");
  const [jobUrl, setJobUrl] = useState("");
  const [runMatch, setRunMatch] = useState(true);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const submit = async () => {
    if (!resume || !jd) return;
    setError(null);
    setBusy("创建投递");
    try {
      const app = await api.createApplication({
        resume_id: resume.id,
        jd_id: jd.id,
        title: title.trim() || null,
        status,
        priority,
        deadline: fromLocalInput(deadline),
        interview_at: fromLocalInput(interviewAt),
        job_url: jobUrl.trim() || jd.source_url || null,
      });
      if (runMatch) {
        setBusy("正在生成匹配报告");
        try {
          await api.runMatch(app.id);
        } catch {
          /* 匹配失败不影响创建，进入详情页后可重试 */
        }
      }
      nav(`/applications/${app.id}/${runMatch ? "match" : "overview"}`);
    } catch (e) {
      setError(errMsg(e));
      setBusy(null);
    }
  };

  return (
    <div className="page page-narrow">
      <h1 className="page-title">新建投递</h1>
      <Card title={<><span className="step-no">1</span>简历</>}>
        <DocStep kind="resume" value={resume} onChange={setResume} />
      </Card>
      <Card title={<><span className="step-no">2</span>岗位 JD</>}>
        <DocStep kind="jd" value={jd} onChange={setJd} />
      </Card>
      <Card title={<><span className="step-no">3</span>投递信息</>}>
        <div className="form-grid">
          <Field label="岗位名称" hint="留空则使用 JD 中识别的岗位名">
            <input className="input" value={title} placeholder={jd?.structured?.job_title || "如：数据分析师（校招）"} onChange={(e) => setTitle(e.target.value)} />
          </Field>
          <Field label="当前状态">
            <select className="input" value={status} onChange={(e) => setStatus(e.target.value as AppStatus)}>
              {(["wishlist", "preparing", "applied", "interviewing"] as AppStatus[]).map((s) => (
                <option key={s} value={s}>
                  {STATUS_LABEL[s]}
                </option>
              ))}
            </select>
          </Field>
          <Field label="优先级">
            <select className="input" value={priority} onChange={(e) => setPriority(Number(e.target.value))}>
              <option value={1}>高</option>
              <option value={2}>中</option>
              <option value={3}>低</option>
            </select>
          </Field>
          <Field label="投递截止">
            <input className="input" type="datetime-local" value={deadline} onChange={(e) => setDeadline(e.target.value)} />
          </Field>
          <Field label="面试时间">
            <input className="input" type="datetime-local" value={interviewAt} onChange={(e) => setInterviewAt(e.target.value)} />
          </Field>
          <Field label="岗位链接">
            <input className="input" value={jobUrl} placeholder="可选" onChange={(e) => setJobUrl(e.target.value)} />
          </Field>
        </div>
        <label className="check">
          <input type="checkbox" checked={runMatch} onChange={(e) => setRunMatch(e.target.checked)} />
          创建后立即生成匹配报告（约 15–30 秒）
        </label>
      </Card>
      <ErrorBox error={error} />
      <div className="row end">
        {busy ? (
          <Working label={busy} hint={busy.includes("匹配") ? "逐条比对 JD 要求与简历证据" : undefined} />
        ) : (
          <>
            <Button onClick={() => nav(-1)}>取消</Button>
            <Button variant="primary" disabled={!resume || !jd} onClick={submit}>
              创建投递
            </Button>
          </>
        )}
      </div>
    </div>
  );
}
