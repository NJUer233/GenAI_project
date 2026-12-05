import { useEffect, useRef, useState } from "react";
import { useNavigate, useParams, useSearchParams } from "react-router-dom";
import { api } from "../api/endpoints";
import type { ChatEvent, Message, TraceItem } from "../api/types";
import { Markdown } from "../components/Markdown";
import { Badge, Button, Empty, ErrorBox, Modal, Spinner, useConfirm, useToast } from "../components/ui";
import { errMsg, useLoad } from "../lib/hooks";
import { fmtRelative, label, TOOL_LABEL } from "../lib/format";

const SUGGESTIONS = [
  "我现在最该优先准备什么？",
  "我和这个岗位的差距在哪？",
  "针对我最弱的那项要求出 3 道面试题",
  "先搜一下这家公司的面经，再帮我出几道题",
  "帮我写一个 60 秒的自我介绍",
  "数据分析岗的面试一般考什么？",
];

interface LiveStep {
  tool: string;
  args: Record<string, unknown>;
  done?: boolean;
  ok?: boolean;
  summary?: string;
}

function argText(a: Record<string, unknown>) {
  const v = a.query ?? a.url ?? a.name ?? a.kind ?? a.which ?? "";
  return String(v).slice(0, 60);
}

function isBlocked(t: TraceItem) {
  return !t.ok && /"blocked":\s*true|已暂停/.test(t.result_preview);
}

function TraceList({ trace }: { trace: TraceItem[] }) {
  const [open, setOpen] = useState(false);
  if (!trace.length) return null;
  const blocked = trace.filter(isBlocked).length;
  return (
    <div className="trace">
      <button className="link-btn small" onClick={() => setOpen((v) => !v)}>
        {open ? "▾" : "▸"} 调用了 {trace.length} 个工具
        {blocked > 0 && `（${blocked} 个写操作被安全策略拦截）`}
      </button>
      {open && (
        <ul className="trace-list">
          {trace.map((t, i) => (
            <li key={i}>
              <span className={t.ok ? "tone-good" : isBlocked(t) ? "tone-mid" : "tone-bad"}>{t.ok ? "✓" : isBlocked(t) ? "⏸" : "✗"}</span>
              <span>{label(TOOL_LABEL, t.tool)}</span>
              <span className="mono muted small">{argText(t.arguments)}</span>
              {t.external && <Badge tone="muted">外部内容</Badge>}
              {t.cached && <Badge tone="muted">缓存</Badge>}
              <span className="muted small">{t.latency_ms}ms</span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function NewConversation({ open, onClose, onCreate }: { open: boolean; onClose: () => void; onCreate: (appId: string | null) => void }) {
  const apps = useLoad(() => (open ? api.listApplications() : Promise.resolve([])), [open]);
  const [appId, setAppId] = useState<string>("");
  return (
    <Modal
      open={open}
      title="新对话"
      onClose={onClose}
      footer={
        <>
          <Button onClick={onClose}>取消</Button>
          <Button variant="primary" onClick={() => onCreate(appId || null)}>
            开始
          </Button>
        </>
      }
    >
      <div className="stack">
        <div className="muted">绑定一个投递后，助手默认围绕这个岗位回答，不用每次说明是哪个岗位。</div>
        <select className="input" value={appId} onChange={(e) => setAppId(e.target.value)}>
          <option value="">不绑定（可以问所有投递）</option>
          {(apps.data ?? []).map((a) => (
            <option key={a.id} value={a.id}>
              {a.title}
            </option>
          ))}
        </select>
      </div>
    </Modal>
  );
}

export default function Assistant() {
  const { cid } = useParams();
  const [search] = useSearchParams();
  const nav = useNavigate();
  const toast = useToast();
  const { confirm, node } = useConfirm();
  const convs = useLoad(() => api.listConversations(), []);
  const detail = useLoad(() => (cid ? api.getConversation(cid) : Promise.resolve(null)), [cid]);
  const apps = useLoad(() => api.listApplications(), []);
  const [messages, setMessages] = useState<Message[]>([]);
  const [text, setText] = useState("");
  const [sending, setSending] = useState(false);
  const [steps, setSteps] = useState<LiveStep[]>([]);
  const [thought, setThought] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [newOpen, setNewOpen] = useState(false);
  const abortRef = useRef<AbortController | null>(null);
  const endRef = useRef<HTMLDivElement>(null);
  const sendingRef = useRef(false);

  // 发送过程中（尤其是首条消息新建对话、路由切换时）不要用重新加载的对话覆盖正在显示的消息
  useEffect(() => {
    if (!sendingRef.current) setMessages(detail.data?.messages ?? []);
  }, [detail.data]);
  useEffect(() => endRef.current?.scrollIntoView({ behavior: "smooth", block: "end" }), [messages.length, steps.length, sending]);
  useEffect(() => () => abortRef.current?.abort(), []);

  // 从投递详情页跳过来时（?app=xxx），自动建一个绑定该投递的对话（ref 防止开发模式下重复创建）
  const autoCreated = useRef<string | null>(null);
  useEffect(() => {
    const appId = search.get("app");
    if (!cid && appId && autoCreated.current !== appId) {
      autoCreated.current = appId;
      api
        .createConversation(appId)
        .then((c) => {
          convs.reload();
          nav(`/assistant/${c.id}`, { replace: true });
        })
        .catch((e) => toast(errMsg(e), "error"));
    }
  }, [cid, search]); // eslint-disable-line react-hooks/exhaustive-deps

  const create = async (appId: string | null) => {
    setNewOpen(false);
    try {
      const c = await api.createConversation(appId);
      await convs.reload();
      nav(`/assistant/${c.id}`);
    } catch (e) {
      toast(errMsg(e), "error");
    }
  };

  const send = async (msg: string) => {
    const content = msg.trim();
    if (!content || sending) return;
    let convId = cid;
    if (!convId) {
      try {
        const c = await api.createConversation(null);
        convId = c.id;
        nav(`/assistant/${c.id}`, { replace: true });
      } catch (e) {
        setError(errMsg(e));
        return;
      }
    }
    setError(null);
    setText("");
    setSending(true);
    sendingRef.current = true;
    setSteps([]);
    setThought("");
    setMessages((m) => [...m, { id: `tmp-${Date.now()}`, role: "user", content, trace: [], created_at: new Date().toISOString() }]);
    const ctrl = new AbortController();
    abortRef.current = ctrl;
    try {
      await api.streamMessage(
        convId,
        content,
        (_event, data) => {
          const ev = data as ChatEvent;
          if (ev.type === "tool_call") setSteps((s) => [...s, { tool: ev.tool, args: ev.arguments }]);
          else if (ev.type === "tool_result")
            setSteps((s) => {
              const idx = s.map((x) => x.tool === ev.tool && !x.done).lastIndexOf(true);
              if (idx < 0) return s;
              const n = s.slice();
              n[idx] = { ...n[idx], done: true, ok: ev.ok, summary: ev.summary };
              return n;
            });
          else if (ev.type === "thought") setThought(ev.message);
          else if (ev.type === "message")
            setMessages((m) => [...m, { id: ev.message_id, role: "assistant", content: ev.content, trace: [], created_at: new Date().toISOString() }]);
          else if (ev.type === "error") setError(ev.message);
        },
        ctrl.signal,
      );
      // 流结束后取一次完整对话：拿到每条回答的工具调用记录
      const d = await api.getConversation(convId);
      setMessages(d.messages);
      convs.reload();
    } catch (e) {
      if ((e as Error).name !== "AbortError") setError(errMsg(e));
    } finally {
      sendingRef.current = false;
      setSending(false);
      setSteps([]);
      setThought("");
      abortRef.current = null;
    }
  };

  const stop = () => abortRef.current?.abort();

  const remove = async (id: string) => {
    if (!(await confirm("删除对话", "删除这段对话记录？", true))) return;
    try {
      await api.deleteConversation(id);
      await convs.reload();
      if (id === cid) nav("/assistant");
    } catch (e) {
      toast(errMsg(e), "error");
    }
  };

  const conv = detail.data;
  const boundApp = conv?.application_id ? (apps.data ?? []).find((a) => a.id === conv.application_id) : null;
  const list = (convs.data ?? []).slice().sort((a, b) => b.created_at.localeCompare(a.created_at));

  return (
    <div className="assistant">
      <aside className="conv-side">
        <Button variant="primary" className="btn-block" onClick={() => setNewOpen(true)}>
          + 新对话
        </Button>
        <div className="conv-list">
          {list.map((c) => (
            <div key={c.id} className={`conv-item ${c.id === cid ? "active" : ""}`}>
              <button className="grow left" onClick={() => nav(`/assistant/${c.id}`)}>
                <span className="conv-title">{c.title}</span>
                <span className="muted small">{fmtRelative(c.created_at)}</span>
              </button>
              <button className="icon-btn" title="删除" onClick={() => remove(c.id)}>
                ×
              </button>
            </div>
          ))}
          {!list.length && !convs.loading && <div className="muted small pad">还没有对话</div>}
        </div>
      </aside>

      <section className="chat-main">
        <header className="chat-head">
          <strong>{conv?.title ?? "求职助手"}</strong>
          {boundApp ? <Badge tone="info">围绕：{boundApp.title}</Badge> : conv ? <Badge tone="muted">未绑定投递</Badge> : null}
        </header>

        <div className="chat">
          {detail.loading && cid && !detail.data ? (
            <Spinner label="加载对话" />
          ) : messages.length === 0 && !sending ? (
            <Empty title="有什么可以帮你？">
              <div className="stack-sm">
                <span>助手可以读取你的匹配报告、题目得分和故事库，也能直接帮你出题、写文书、做简历体检，或联网调研。</span>
                <div className="suggestions-grid">
                  {SUGGESTIONS.map((s) => (
                    <button key={s} className="suggestion" onClick={() => send(s)}>
                      {s}
                    </button>
                  ))}
                </div>
              </div>
            </Empty>
          ) : (
            messages.map((m) => (
              <div key={m.id} className={`bubble-row ${m.role === "user" ? "me" : ""}`}>
                <div className={`bubble ${m.role === "user" ? "bubble-me" : "bubble-ai"}`}>
                  {m.role === "assistant" && <TraceList trace={m.trace} />}
                  {m.role === "user" ? <div className="prewrap">{m.content}</div> : <Markdown text={m.content} />}
                </div>
              </div>
            ))
          )}
          {sending && (
            <div className="bubble-row">
              <div className="bubble bubble-ai live">
                {steps.length === 0 && !thought && <span className="muted">正在思考…</span>}
                {steps.map((s, i) => (
                  <div key={i} className="live-step">
                    {s.done ? <span className={s.ok ? "tone-good" : "tone-bad"}>{s.ok ? "✓" : "✗"}</span> : <span className="spinner spinner-sm" />}
                    <span>{label(TOOL_LABEL, s.tool)}</span>
                    <span className="mono muted small">{argText(s.args)}</span>
                    {s.summary && <span className="muted small">· {s.summary}</span>}
                  </div>
                ))}
                {thought && <div className="muted small live-thought">{thought}</div>}
              </div>
            </div>
          )}
          <div ref={endRef} />
        </div>

        <ErrorBox error={error} />
        <div className="composer">
          <textarea
            className="textarea"
            rows={2}
            placeholder="输入问题，Enter 发送，Shift + Enter 换行"
            value={text}
            onChange={(e) => setText(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
                e.preventDefault();
                send(text);
              }
            }}
          />
          {sending ? (
            <Button onClick={stop}>停止</Button>
          ) : (
            <Button variant="primary" disabled={!text.trim()} onClick={() => send(text)}>
              发送
            </Button>
          )}
        </div>
      </section>
      <NewConversation open={newOpen} onClose={() => setNewOpen(false)} onCreate={create} />
      {node}
    </div>
  );
}
