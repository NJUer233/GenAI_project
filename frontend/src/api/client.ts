// HTTP 客户端：统一鉴权、错误格式、SSE 流式读取、文件下载

const BASE = (import.meta.env.VITE_API_BASE as string | undefined) || "/api/v1";
const TOKEN_KEY = "cp_token";
const EXPIRES_KEY = "cp_expires_at";

export class ApiError extends Error {
  status: number;
  code: string;
  requestId?: string;
  details?: unknown;
  constructor(status: number, code: string, message: string, requestId?: string, details?: unknown) {
    super(message);
    this.status = status;
    this.code = code;
    this.requestId = requestId;
    this.details = details;
  }
}

// ---------- 会话令牌 ----------
type AuthListener = () => void;
const listeners = new Set<AuthListener>();

export const auth = {
  token: () => localStorage.getItem(TOKEN_KEY),
  expiresAt: () => localStorage.getItem(EXPIRES_KEY),
  set(token: string, expiresAt: string) {
    localStorage.setItem(TOKEN_KEY, token);
    localStorage.setItem(EXPIRES_KEY, expiresAt);
    listeners.forEach((l) => l());
  },
  clear() {
    localStorage.removeItem(TOKEN_KEY);
    localStorage.removeItem(EXPIRES_KEY);
    listeners.forEach((l) => l());
  },
  subscribe(l: AuthListener) {
    listeners.add(l);
    return () => listeners.delete(l);
  },
};

function headers(extra?: HeadersInit, json = true): Headers {
  const h = new Headers(extra);
  const t = auth.token();
  if (t) h.set("Authorization", `Bearer ${t}`);
  if (json && !h.has("Content-Type")) h.set("Content-Type", "application/json");
  return h;
}

async function toError(res: Response): Promise<ApiError> {
  let body: { error?: { code?: string; message?: string; request_id?: string; details?: unknown } } | null = null;
  try {
    body = await res.json();
  } catch {
    /* 非 JSON（如代理返回的 HTML） */
  }
  const e = body?.error;
  if (e?.message) {
    let msg = e.message;
    if (e.code === "validation_error" && Array.isArray(e.details)) {
      const first = (e.details as { loc?: unknown[]; msg?: string }[])[0];
      if (first) msg += `：${(first.loc || []).slice(1).join(".")} ${first.msg ?? ""}`;
    }
    return new ApiError(res.status, e.code || "error", msg, e.request_id, e.details);
  }
  const fallback =
    res.status === 502 || res.status === 503 || res.status === 504
      ? "无法连接后端服务，请确认后端已启动（默认 http://localhost:8000）"
      : `请求失败（HTTP ${res.status}）`;
  return new ApiError(res.status, "http_error", fallback);
}

async function send(path: string, init: RequestInit = {}, json = true): Promise<Response> {
  let res: Response;
  try {
    res = await fetch(BASE + path, { ...init, headers: headers(init.headers, json) });
  } catch (err) {
    if ((err as Error).name === "AbortError") throw err;
    throw new ApiError(0, "network", "网络连接失败，请确认后端服务已启动");
  }
  if (res.status === 401) {
    const e = await toError(res);
    auth.clear(); // 令牌无效或会话已过期：回到隐私同意页
    throw e;
  }
  if (!res.ok) throw await toError(res);
  return res;
}

async function request<T>(method: string, path: string, body?: unknown, signal?: AbortSignal): Promise<T> {
  const res = await send(path, { method, body: body === undefined ? undefined : JSON.stringify(body), signal });
  if (res.status === 204) return undefined as T;
  return (await res.json()) as T;
}

export const http = {
  get: <T>(p: string, signal?: AbortSignal) => request<T>("GET", p, undefined, signal),
  post: <T>(p: string, body?: unknown) => request<T>("POST", p, body ?? {}),
  put: <T>(p: string, body: unknown) => request<T>("PUT", p, body),
  patch: <T>(p: string, body: unknown) => request<T>("PATCH", p, body),
  del: (p: string) => request<void>("DELETE", p),
  async upload<T>(p: string, form: FormData): Promise<T> {
    const res = await send(p, { method: "POST", body: form }, false);
    return (await res.json()) as T;
  },
  /** 带鉴权下载文件：浏览器直接打开链接无法带 Authorization 头 */
  async download(p: string, filename: string, open = false): Promise<void> {
    const res = await send(p, { method: "GET" }, false);
    const blob = await res.blob();
    const url = URL.createObjectURL(blob);
    if (open) {
      window.open(url, "_blank", "noopener");
    } else {
      const a = document.createElement("a");
      a.href = url;
      a.download = filename;
      document.body.appendChild(a);
      a.click();
      a.remove();
    }
    setTimeout(() => URL.revokeObjectURL(url), 60_000);
  },
  /**
   * POST 并读取 SSE 流。浏览器的 EventSource 只支持 GET 且不能带 Authorization 头，
   * 所以用 fetch 读取响应流，按 "event: / data:" 自行解析。
   */
  async stream(p: string, body: unknown, onEvent: (event: string, data: unknown) => void, signal?: AbortSignal) {
    const res = await send(p, { method: "POST", body: JSON.stringify(body), signal });
    if (!res.body) throw new ApiError(0, "stream", "浏览器不支持流式读取");
    const reader = res.body.getReader();
    const decoder = new TextDecoder();
    let buf = "";
    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;
      buf += decoder.decode(value, { stream: true }).replace(/\r\n/g, "\n");
      let idx: number;
      while ((idx = buf.indexOf("\n\n")) >= 0) {
        const block = buf.slice(0, idx);
        buf = buf.slice(idx + 2);
        let event = "message";
        const data: string[] = [];
        for (const line of block.split("\n")) {
          if (line.startsWith(":")) continue; // keep-alive 注释
          if (line.startsWith("event:")) event = line.slice(6).trim();
          else if (line.startsWith("data:")) data.push(line.slice(5).trimStart());
        }
        if (!data.length) continue;
        let parsed: unknown = data.join("\n");
        try {
          parsed = JSON.parse(parsed as string);
        } catch {
          /* 保留原文本 */
        }
        onEvent(event, parsed);
      }
    }
  },
};
