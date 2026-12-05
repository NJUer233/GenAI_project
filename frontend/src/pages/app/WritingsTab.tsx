import { useState } from "react";
import { api } from "../../api/endpoints";
import type { Writing, WritingKind } from "../../api/types";
import { WithPlaceholders } from "../../components/Markdown";
import { Badge, Button, Card, CopyButton, Empty, ErrorBox, Field, Spinner, useConfirm, Working } from "../../components/ui";
import { useAction, useLoad } from "../../lib/hooks";
import { fmtRelative, WRITING_LABEL } from "../../lib/format";
import type { TabProps } from "../ApplicationDetail";

const KINDS: { kind: WritingKind; desc: string }[] = [
  { kind: "self_intro", desc: "按时长控制字数，超时自动压缩" },
  { kind: "cover_letter", desc: "投递时附上的求职信" },
  { kind: "elevator_pitch", desc: "30 秒说清楚你是谁、为什么适合" },
  { kind: "referral_request", desc: "发给学长学姐 / 员工的内推私信" },
  { kind: "thank_you", desc: "面试后 24 小时内发出" },
];

function WritingCard({ w, onDelete }: { w: Writing; onDelete: () => void }) {
  const r = w.result;
  const [showFacts, setShowFacts] = useState(false);
  return (
    <div className="writing">
      <div className="row between wrap gap-sm">
        <div className="row gap-sm">
          <strong>{WRITING_LABEL[w.kind] ?? w.kind}</strong>
          <span className="muted small">{fmtRelative(w.created_at)}</span>
        </div>
        <div className="row gap-sm">
          <CopyButton text={r.content} />
          <Button size="sm" variant="ghost" className="text-danger" onClick={onDelete}>
            删除
          </Button>
        </div>
      </div>
      <div className="writing-body">
        <WithPlaceholders text={r.content} />
      </div>
      <div className="row gap-sm wrap">
        <Badge tone="muted">{r.char_count} 字</Badge>
        {r.est_speaking_seconds !== undefined && (
          <Badge tone={r.target_seconds && r.est_speaking_seconds > r.target_seconds * 1.1 ? "mid" : "good"}>
            约 {r.est_speaking_seconds} 秒{r.target_seconds ? ` / 目标 ${r.target_seconds} 秒` : ""}
          </Badge>
        )}
        {r.facts_used.length > 0 && (
          <button className="link-btn" onClick={() => setShowFacts((v) => !v)}>
            <Badge tone={r.unverified_facts ? "bad" : "good"}>
              {r.unverified_facts ? `${r.unverified_facts} 条事实未在简历中核实` : `${r.facts_used.length} 条事实均已核实`}
            </Badge>
          </button>
        )}
        {r.placeholders.length > 0 && <Badge tone="mid">{r.placeholders.length} 处需补充</Badge>}
      </div>
      {showFacts && (
        <ul className="facts">
          {r.facts_used.map((f, i) => (
            <li key={i} className={f.verified ? "" : "fact-bad"}>
              <span>{f.verified ? "✓" : "✗"}</span>
              <span>
                {f.claim}
                {f.resume_excerpt && <span className="muted small"> ← 简历：“{f.resume_excerpt}”</span>}
              </span>
            </li>
          ))}
        </ul>
      )}
      {r.unsupported_numbers.length > 0 && <div className="alert alert-warn small">这些数字在简历中没有出处，请确认：{r.unsupported_numbers.join("、")}</div>}
      {r.tips.length > 0 && <div className="small muted">提示：{r.tips.join("；")}</div>}
    </div>
  );
}

export default function WritingsTab({ app }: TabProps) {
  const list = useLoad(() => api.listWritings(app.id), [app.id]);
  const { busy, error, run } = useAction();
  const { confirm, node } = useConfirm();
  const [kind, setKind] = useState<WritingKind>("self_intro");
  const [duration, setDuration] = useState(60);
  const [recipient, setRecipient] = useState("");
  const [notes, setNotes] = useState("");
  const [tone, setTone] = useState("");
  const [extra, setExtra] = useState("");

  const create = () =>
    run("w", async () => {
      const w = await api.createWriting(app.id, {
        kind,
        duration_seconds: kind === "self_intro" ? duration : null,
        recipient: ["cover_letter", "referral_request", "thank_you"].includes(kind) ? recipient.trim() || null : null,
        interview_notes: kind === "thank_you" ? notes.trim() || null : null,
        tone: tone.trim() || null,
        extra_instruction: extra.trim() || null,
      });
      list.setData([w, ...(list.data ?? [])]);
    });

  const remove = async (w: Writing) => {
    if (!(await confirm("删除文书", `删除这份${WRITING_LABEL[w.kind]}？`, true))) return;
    await run("del", async () => {
      await api.deleteWriting(w.id);
      list.setData((list.data ?? []).filter((x) => x.id !== w.id));
    });
  };

  const items = (list.data ?? []).slice().sort((a, b) => b.created_at.localeCompare(a.created_at));

  return (
    <div className="grid grid-main">
      <div className="stack">
        {list.loading && !list.data ? (
          <Spinner label="加载中" />
        ) : items.length === 0 ? (
          <Card>
            <Empty title="还没有文书">选择右侧的文书类型生成。每条事实都会回查简历，查不到的会标出来。</Empty>
          </Card>
        ) : (
          items.map((w) => <WritingCard key={w.id} w={w} onDelete={() => remove(w)} />)
        )}
      </div>
      <Card title="生成文书">
        <div className="stack">
          <div className="kind-list">
            {KINDS.map((k) => (
              <button key={k.kind} className={`kind ${kind === k.kind ? "active" : ""}`} onClick={() => setKind(k.kind)}>
                <strong>{WRITING_LABEL[k.kind]}</strong>
                <span className="muted small">{k.desc}</span>
              </button>
            ))}
          </div>
          {kind === "self_intro" && (
            <Field label={`时长：${duration} 秒`}>
              <input type="range" min={30} max={180} step={15} value={duration} onChange={(e) => setDuration(Number(e.target.value))} />
            </Field>
          )}
          {["cover_letter", "referral_request", "thank_you"].includes(kind) && (
            <Field label={kind === "referral_request" ? "收件人（如：王学长，数据平台组）" : "收件人（可选）"}>
              <input className="input" maxLength={200} value={recipient} onChange={(e) => setRecipient(e.target.value)} />
            </Field>
          )}
          {kind === "thank_you" && (
            <Field label="面试中聊到的内容" hint="写得越具体，感谢信越不像模板">
              <textarea className="textarea" rows={3} maxLength={3000} value={notes} onChange={(e) => setNotes(e.target.value)} />
            </Field>
          )}
          <Field label="语气（可选）">
            <input className="input" maxLength={100} placeholder="如：真诚、简洁" value={tone} onChange={(e) => setTone(e.target.value)} />
          </Field>
          <Field label="额外要求（可选）">
            <input className="input" maxLength={500} placeholder="如：突出 A/B 测试经历" value={extra} onChange={(e) => setExtra(e.target.value)} />
          </Field>
          <ErrorBox error={error} />
          {busy === "w" ? (
            <Working label={`正在撰写${WRITING_LABEL[kind]}`} hint="约 10–20 秒" />
          ) : (
            <Button variant="primary" onClick={create}>
              生成{WRITING_LABEL[kind]}
            </Button>
          )}
        </div>
      </Card>
      {node}
    </div>
  );
}
