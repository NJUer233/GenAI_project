import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from "react";
import { scoreTone, fmtScore } from "../lib/format";
import { errMsg } from "../lib/hooks";
import { api } from "../api/endpoints";

// ---------- 按钮 ----------
type BtnProps = React.ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: "primary" | "secondary" | "ghost" | "danger";
  size?: "sm" | "md";
  loading?: boolean;
};
export function Button({ variant = "secondary", size = "md", loading, children, disabled, className = "", ...rest }: BtnProps) {
  return (
    <button className={`btn btn-${variant} btn-${size} ${className}`} disabled={disabled || loading} {...rest}>
      {loading && <span className="spinner spinner-sm" />}
      {children}
    </button>
  );
}

export function Spinner({ label }: { label?: string }) {
  return (
    <span className="inline-loading">
      <span className="spinner" />
      {label && <span>{label}</span>}
    </span>
  );
}

/** 调用模型时的等待提示：真实模型一次要 5–40 秒，给出预期，避免用户以为卡住了 */
export function Working({ label, hint }: { label: string; hint?: string }) {
  const [sec, setSec] = useState(0);
  useEffect(() => {
    const t = setInterval(() => setSec((s) => s + 1), 1000);
    return () => clearInterval(t);
  }, []);
  return (
    <div className="working">
      <span className="spinner" />
      <div>
        <div className="working-title">
          {label} <span className="muted">· {sec}s</span>
        </div>
        {hint && <div className="muted small">{hint}</div>}
      </div>
    </div>
  );
}

export function Card({ title, extra, children, className = "" }: { title?: ReactNode; extra?: ReactNode; children: ReactNode; className?: string }) {
  return (
    <section className={`card ${className}`}>
      {(title || extra) && (
        <header className="card-head">
          <h3>{title}</h3>
          {extra && <div className="card-extra">{extra}</div>}
        </header>
      )}
      <div className="card-body">{children}</div>
    </section>
  );
}

export function Badge({ tone = "default", children, title }: { tone?: "default" | "good" | "mid" | "bad" | "info" | "muted"; children: ReactNode; title?: string }) {
  return (
    <span className={`badge badge-${tone}`} title={title}>
      {children}
    </span>
  );
}

export function Empty({ title, children, action }: { title: string; children?: ReactNode; action?: ReactNode }) {
  return (
    <div className="empty">
      <div className="empty-title">{title}</div>
      {children && <div className="muted">{children}</div>}
      {action && <div className="empty-action">{action}</div>}
    </div>
  );
}

export function ErrorBox({ error, onRetry }: { error: unknown; onRetry?: () => void }) {
  if (!error) return null;
  return (
    <div className="alert alert-error">
      <span>{typeof error === "string" ? error : errMsg(error)}</span>
      {onRetry && (
        <Button size="sm" variant="ghost" onClick={onRetry}>
          重试
        </Button>
      )}
    </div>
  );
}

export function Alert({ tone = "info", children }: { tone?: "info" | "warn" | "error" | "success"; children: ReactNode }) {
  return <div className={`alert alert-${tone}`}>{children}</div>;
}

export function ScoreRing({ score, size = 96, label }: { score: number | null | undefined; size?: number; label?: string }) {
  const tone = scoreTone(score);
  const r = size / 2 - 7;
  const c = 2 * Math.PI * r;
  const pct = score === null || score === undefined ? 0 : Math.max(0, Math.min(100, score)) / 100;
  return (
    <div className={`ring ring-${tone}`} style={{ width: size, height: size }}>
      <svg width={size} height={size}>
        <circle cx={size / 2} cy={size / 2} r={r} className="ring-track" />
        <circle
          cx={size / 2}
          cy={size / 2}
          r={r}
          className="ring-value"
          strokeDasharray={c}
          strokeDashoffset={c * (1 - pct)}
          transform={`rotate(-90 ${size / 2} ${size / 2})`}
        />
      </svg>
      <div className="ring-text">
        <strong style={{ fontSize: size / 3.6 }}>{fmtScore(score)}</strong>
        {label && <span>{label}</span>}
      </div>
    </div>
  );
}

export function Bar({ value, max = 100, tone }: { value: number; max?: number; tone?: "good" | "mid" | "bad" | "none" }) {
  const pct = Math.max(0, Math.min(1, value / max)) * 100;
  return (
    <div className="bar">
      <div className={`bar-fill bar-${tone ?? scoreTone((value / max) * 100)}`} style={{ width: `${pct}%` }} />
    </div>
  );
}

export function Tabs<K extends string>({ tabs, active, onChange }: { tabs: { key: K; label: ReactNode }[]; active: K; onChange: (k: K) => void }) {
  return (
    <nav className="tabs">
      {tabs.map((t) => (
        <button key={t.key} className={`tab ${t.key === active ? "active" : ""}`} onClick={() => onChange(t.key)}>
          {t.label}
        </button>
      ))}
    </nav>
  );
}

export function Modal({ open, title, onClose, children, footer, wide }: { open: boolean; title: string; onClose: () => void; children: ReactNode; footer?: ReactNode; wide?: boolean }) {
  useEffect(() => {
    if (!open) return;
    const h = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", h);
    return () => window.removeEventListener("keydown", h);
  }, [open, onClose]);
  if (!open) return null;
  return (
    <div className="modal-mask" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div className={`modal ${wide ? "modal-wide" : ""}`} role="dialog" aria-modal="true">
        <header className="modal-head">
          <h3>{title}</h3>
          <button className="icon-btn" onClick={onClose} aria-label="关闭">
            ×
          </button>
        </header>
        <div className="modal-body">{children}</div>
        {footer && <footer className="modal-foot">{footer}</footer>}
      </div>
    </div>
  );
}

export function Field({ label, hint, children }: { label: string; hint?: ReactNode; children: ReactNode }) {
  return (
    <label className="field">
      <span className="field-label">{label}</span>
      {children}
      {hint && <span className="field-hint">{hint}</span>}
    </label>
  );
}

export function List({ items, empty = "—" }: { items: ReactNode[] | undefined; empty?: string }) {
  if (!items || !items.length) return <span className="muted">{empty}</span>;
  return (
    <ul className="list">
      {items.map((x, i) => (
        <li key={i}>{x}</li>
      ))}
    </ul>
  );
}

export function CopyButton({ text, label = "复制" }: { text: string; label?: string }) {
  const [done, setDone] = useState(false);
  return (
    <Button
      size="sm"
      variant="ghost"
      onClick={async () => {
        try {
          await navigator.clipboard.writeText(text);
        } catch {
          const ta = document.createElement("textarea");
          ta.value = text;
          document.body.appendChild(ta);
          ta.select();
          document.execCommand("copy");
          ta.remove();
        }
        setDone(true);
        setTimeout(() => setDone(false), 1500);
      }}
    >
      {done ? "已复制" : label}
    </Button>
  );
}

/** 1–5 分评价，提交到 /ratings，供评测统计满意度 */
export function Rating({ target, id }: { target: "match_report" | "question" | "feedback" | "polish"; id: string }) {
  const [score, setScore] = useState(0);
  const [sent, setSent] = useState(false);
  const toast = useToast();
  return (
    <span className="rating" title="这个结果对你有帮助吗？">
      <span className="muted small">{sent ? "感谢评价" : "有帮助吗"}</span>
      {[1, 2, 3, 4, 5].map((n) => (
        <button
          key={n}
          className={`star ${n <= score ? "on" : ""}`}
          disabled={sent}
          onClick={async () => {
            setScore(n);
            try {
              await api.rate(target, id, n);
              setSent(true);
            } catch (e) {
              toast(errMsg(e), "error");
            }
          }}
        >
          ★
        </button>
      ))}
    </span>
  );
}

// ---------- 全局提示 ----------
type ToastFn = (msg: string, tone?: "info" | "success" | "error") => void;
const ToastCtx = createContext<ToastFn>(() => {});
export const useToast = () => useContext(ToastCtx);

export function ToastProvider({ children }: { children: ReactNode }) {
  const [items, setItems] = useState<{ id: number; msg: string; tone: string }[]>([]);
  const idRef = useRef(0);
  const push = useCallback<ToastFn>((msg, tone = "info") => {
    const id = ++idRef.current;
    setItems((xs) => [...xs, { id, msg, tone }]);
    setTimeout(() => setItems((xs) => xs.filter((x) => x.id !== id)), tone === "error" ? 6000 : 3000);
  }, []);
  return (
    <ToastCtx.Provider value={push}>
      {children}
      <div className="toasts">
        {items.map((t) => (
          <div key={t.id} className={`toast toast-${t.tone}`}>
            {t.msg}
          </div>
        ))}
      </div>
    </ToastCtx.Provider>
  );
}

/** 确认对话框（替代 window.confirm，样式统一） */
export function useConfirm() {
  const [state, setState] = useState<{ title: string; body: ReactNode; danger?: boolean; resolve: (ok: boolean) => void } | null>(null);
  const confirm = useCallback(
    (title: string, body: ReactNode, danger = false) => new Promise<boolean>((resolve) => setState({ title, body, danger, resolve })),
    [],
  );
  const close = (ok: boolean) => {
    state?.resolve(ok);
    setState(null);
  };
  const node = (
    <Modal
      open={!!state}
      title={state?.title ?? ""}
      onClose={() => close(false)}
      footer={
        <>
          <Button onClick={() => close(false)}>取消</Button>
          <Button variant={state?.danger ? "danger" : "primary"} onClick={() => close(true)}>
            确定
          </Button>
        </>
      }
    >
      {state?.body}
    </Modal>
  );
  return { confirm, node };
}
