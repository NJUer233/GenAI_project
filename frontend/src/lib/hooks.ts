import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError } from "../api/client";
import { api } from "../api/endpoints";
import type { Job } from "../api/types";

export function errMsg(e: unknown): string {
  if (e instanceof ApiError) {
    if (e.code === "rate_limited") return `${e.message}（每分钟可调用的模型接口次数有限）`;
    if (e.code === "budget_exceeded") return "今日模型用量已达上限，请明天再试";
    return e.message;
  }
  if (e instanceof Error) return e.message;
  return String(e);
}

/** 加载数据：返回 data / loading / error / reload；deps 变化时重新加载 */
export function useLoad<T>(fn: () => Promise<T>, deps: unknown[]) {
  const [data, setData] = useState<T | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<unknown>(null);
  const seq = useRef(0);
  const reload = useCallback(async () => {
    const my = ++seq.current;
    setLoading(true);
    setError(null);
    try {
      const v = await fn();
      if (my === seq.current) setData(v);
    } catch (e) {
      if (my === seq.current) setError(e);
    } finally {
      if (my === seq.current) setLoading(false);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps);
  useEffect(() => {
    reload();
  }, [reload]);
  return { data, setData, loading, error, reload };
}

/** 执行一个操作（通常是调用模型的耗时请求）：busy 期间按钮禁用，失败时给出错误 */
export function useAction() {
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const run = useCallback(async <T,>(key: string, fn: () => Promise<T>): Promise<T | undefined> => {
    setBusy(key);
    setError(null);
    try {
      return await fn();
    } catch (e) {
      setError(errMsg(e));
      return undefined;
    } finally {
      setBusy(null);
    }
  }, []);
  return { busy, error, setError, run };
}

/** 轮询后台任务直到结束（任务进度事件在 Job.events 里，随轮询逐步增加） */
export function useJobPoll<R>(initial: Job<R> | null, onDone?: (job: Job<R>) => void, intervalMs = 2000) {
  const [job, setJob] = useState<Job<R> | null>(initial);
  const doneRef = useRef(onDone);
  doneRef.current = onDone;
  useEffect(() => setJob(initial), [initial]);
  const active = job && (job.status === "queued" || job.status === "running");
  useEffect(() => {
    if (!job || !active) return;
    let stopped = false;
    const timer = setInterval(async () => {
      try {
        const j = await api.getJob<R>(job.id);
        if (stopped) return;
        setJob(j);
        if (j.status === "succeeded" || j.status === "failed") doneRef.current?.(j);
      } catch {
        /* 网络抖动：下一次再试 */
      }
    }, intervalMs);
    return () => {
      stopped = true;
      clearInterval(timer);
    };
  }, [job?.id, active, intervalMs]); // eslint-disable-line react-hooks/exhaustive-deps
  return job;
}
