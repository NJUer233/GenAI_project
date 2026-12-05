import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { api } from "../../api/endpoints";
import type { AppStatus } from "../../api/types";
import { Button, Card, ErrorBox, Field, useConfirm, useToast } from "../../components/ui";
import { errMsg, useAction, useLoad } from "../../lib/hooks";
import { fmtDateTime, fmtRelative, fromLocalInput, STATUS_LABEL, toLocalInput, TRANSITIONS } from "../../lib/format";
import type { TabProps } from "../ApplicationDetail";

export default function OverviewTab({ app, reloadApp, go }: TabProps) {
  const nav = useNavigate();
  const toast = useToast();
  const { confirm, node } = useConfirm();
  const events = useLoad(() => api.listEvents(app.id), [app.id]);
  const { busy, error, run } = useAction();

  const [form, setForm] = useState({
    title: app.title,
    priority: app.priority,
    deadline: toLocalInput(app.deadline),
    interview_at: toLocalInput(app.interview_at),
    job_url: app.job_url ?? "",
    notes: app.notes ?? "",
  });
  const [note, setNote] = useState("");
  useEffect(() => {
    setForm({
      title: app.title,
      priority: app.priority,
      deadline: toLocalInput(app.deadline),
      interview_at: toLocalInput(app.interview_at),
      job_url: app.job_url ?? "",
      notes: app.notes ?? "",
    });
  }, [app]);

  const changeStatus = (s: AppStatus) =>
    run("status", async () => {
      await api.patchApplication(app.id, { status: s });
      toast(`状态已更新为「${STATUS_LABEL[s]}」`, "success");
      reloadApp();
      events.reload();
    });

  const save = () =>
    run("save", async () => {
      await api.patchApplication(app.id, {
        title: form.title.trim() || null,
        priority: form.priority,
        deadline: fromLocalInput(form.deadline),
        interview_at: fromLocalInput(form.interview_at),
        job_url: form.job_url.trim() || null,
        notes: form.notes,
      });
      toast("已保存", "success");
      reloadApp();
      events.reload();
    });

  const addNote = () =>
    run("note", async () => {
      await api.addEvent(app.id, note.trim());
      setNote("");
      events.reload();
    });

  const remove = async () => {
    if (!(await confirm("删除投递", `将删除「${app.title}」及其匹配报告、题目、练习记录、文书和调研结果。简历和 JD 文档会保留。`, true))) return;
    try {
      await api.deleteApplication(app.id);
      toast("已删除", "success");
      nav("/applications");
    } catch (e) {
      toast(errMsg(e), "error");
    }
  };

  const next = TRANSITIONS[app.status] ?? [];
  const p = app.progress;

  return (
    <div className="grid grid-main">
      <div className="stack">
        <Card title="状态">
          <div className="row gap-sm wrap">
            <span className={`status st-${app.status}`}>当前：{STATUS_LABEL[app.status]}</span>
            <span className="muted small">变更为</span>
            {next.map((s) => (
              <Button key={s} size="sm" loading={busy === "status"} onClick={() => changeStatus(s)}>
                {STATUS_LABEL[s]}
              </Button>
            ))}
          </div>
        </Card>

        <Card title="准备进度">
          <div className="checklist">
            <button className={`check-item ${p.match_score !== null ? "done" : ""}`} onClick={() => go("match")}>
              <span className="check-mark">{p.match_score !== null ? "✓" : "1"}</span>
              <span className="grow">
                匹配分析
                <span className="muted small">{p.match_score !== null ? `${p.match_score} 分，共 ${p.match_versions} 个版本` : "看清楚岗位要求和自己的差距"}</span>
              </span>
            </button>
            <button className={`check-item ${p.questions_total > 0 ? "done" : ""}`} onClick={() => go("questions")}>
              <span className="check-mark">{p.questions_total > 0 ? "✓" : "2"}</span>
              <span className="grow">
                生成面试题
                <span className="muted small">{p.questions_total > 0 ? `已生成 ${p.questions_total} 道` : "针对 JD 和你的简历出题"}</span>
              </span>
            </button>
            <button className={`check-item ${p.questions_answered > 0 ? "done" : ""}`} onClick={() => go("questions")}>
              <span className="check-mark">{p.questions_answered > 0 ? "✓" : "3"}</span>
              <span className="grow">
                作答并获取反馈
                <span className="muted small">
                  {p.questions_answered > 0 ? `已答 ${p.questions_answered} 道，共 ${p.attempts_total} 次作答` : "每道题都会按四个维度打分"}
                </span>
              </span>
            </button>
            <button className="check-item" onClick={() => go("interview")}>
              <span className="check-mark">4</span>
              <span className="grow">
                模拟面试
                <span className="muted small">多轮追问，结束后生成复盘报告</span>
              </span>
            </button>
          </div>
        </Card>

        <Card
          title="投递信息"
          extra={
            <Button size="sm" variant="primary" loading={busy === "save"} onClick={save}>
              保存
            </Button>
          }
        >
          <div className="form-grid">
            <Field label="岗位名称">
              <input className="input" value={form.title} onChange={(e) => setForm({ ...form, title: e.target.value })} />
            </Field>
            <Field label="优先级">
              <select className="input" value={form.priority} onChange={(e) => setForm({ ...form, priority: Number(e.target.value) })}>
                <option value={1}>高</option>
                <option value={2}>中</option>
                <option value={3}>低</option>
              </select>
            </Field>
            <Field label="投递截止">
              <input className="input" type="datetime-local" value={form.deadline} onChange={(e) => setForm({ ...form, deadline: e.target.value })} />
            </Field>
            <Field label="面试时间">
              <input className="input" type="datetime-local" value={form.interview_at} onChange={(e) => setForm({ ...form, interview_at: e.target.value })} />
            </Field>
            <Field label="岗位链接">
              <input className="input" value={form.job_url} onChange={(e) => setForm({ ...form, job_url: e.target.value })} />
            </Field>
          </div>
          <Field label="备注">
            <textarea className="textarea" rows={3} value={form.notes} onChange={(e) => setForm({ ...form, notes: e.target.value })} />
          </Field>
        </Card>
        <ErrorBox error={error} />
      </div>

      <div className="stack">
        <Card title="导出">
          <div className="row gap-sm wrap">
            <Button onClick={() => api.downloadReport(app.id, "markdown").catch((e) => toast(errMsg(e), "error"))}>下载报告（Markdown）</Button>
            <Button onClick={() => api.downloadReport(app.id, "html").catch((e) => toast(errMsg(e), "error"))}>打开报告（网页 / 可打印）</Button>
          </div>
        </Card>

        <Card title="时间线">
          <div className="row gap-sm">
            <input className="input" placeholder="记一笔：如 HR 电话沟通了薪资范围" value={note} onChange={(e) => setNote(e.target.value)} onKeyDown={(e) => e.key === "Enter" && note.trim() && addNote()} />
            <Button disabled={!note.trim()} loading={busy === "note"} onClick={addNote}>
              添加
            </Button>
          </div>
          <ul className="events">
            {(events.data ?? [])
              .slice()
              .reverse()
              .map((e) => (
                <li key={e.id} className={`event event-${e.kind}`}>
                  <span className="event-dot" />
                  <div>
                    <div>{e.message}</div>
                    <div className="muted small" title={fmtDateTime(e.created_at)}>
                      {fmtRelative(e.created_at)}
                    </div>
                  </div>
                </li>
              ))}
          </ul>
        </Card>

        <Card title="危险操作">
          <Button variant="danger" onClick={remove}>
            删除这个投递
          </Button>
        </Card>
      </div>
      {node}
    </div>
  );
}
