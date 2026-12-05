import { useState } from "react";
import { api } from "../../api/endpoints";
import type { CompanyBrief, Job, JobEvent, Project, SourcedPoint, UpskillPlan } from "../../api/types";
import { WithPlaceholders } from "../../components/Markdown";
import { Alert, Badge, Bar, Button, Card, Empty, ErrorBox, Field, Spinner, Tabs, useConfirm, useToast, Working } from "../../components/ui";
import { errMsg, useAction, useJobPoll, useLoad } from "../../lib/hooks";
import { DELIVERABLE_LABEL, fmtRelative, label, MATCH_LABEL, PROJECT_STATUS_LABEL, TOOL_LABEL } from "../../lib/format";
import { useMeta } from "../../lib/meta";
import type { TabProps } from "../ApplicationDetail";

type Sub = "company" | "upskill" | "projects";

/** 后台 Agent 任务的实时进度：调用了哪些工具、拿到了什么 */
function JobProgress({ job }: { job: Job }) {
  const running = job.status === "queued" || job.status === "running";
  const evs = job.events;
  return (
    <div className="job">
      <div className="row gap-sm">
        {running ? <Spinner /> : null}
        <strong>{job.status === "queued" ? "排队中" : job.status === "running" ? "Agent 调研中…" : job.status === "succeeded" ? "已完成" : "失败"}</strong>
        <span className="muted small">{fmtRelative(job.created_at)}发起 · 通常需要 1–2 分钟，可以先去做别的</span>
      </div>
      {evs.length > 0 && (
        <ol className="job-events">
          {evs.map((e: JobEvent) => (
            <li key={e.seq} className={`je je-${e.type} ${e.ok === false ? "je-fail" : ""}`}>
              <span className="je-t mono">{e.t.toFixed(0)}s</span>
              {e.type === "tool_call" ? (
                <span>
                  → {label(TOOL_LABEL, e.tool)} <span className="mono muted small">{summarizeArgs(e.arguments)}</span>
                </span>
              ) : e.type === "tool_result" ? (
                <span className="muted">
                  {e.ok ? "✓" : "✗"} {e.summary}
                </span>
              ) : e.type === "thought" ? (
                <span className="muted">思考：{e.message}</span>
              ) : (
                <span>{e.message}</span>
              )}
            </li>
          ))}
        </ol>
      )}
      {job.status === "failed" && <Alert tone="error">{job.error || "任务失败"}</Alert>}
    </div>
  );
}

function summarizeArgs(a?: Record<string, unknown>) {
  if (!a) return "";
  const v = a.query ?? a.url ?? a.repo ?? a.name ?? "";
  return String(v).slice(0, 80);
}

function Points({ items }: { items: SourcedPoint[] }) {
  if (!items.length) return <span className="muted">未检索到</span>;
  return (
    <ul className="list">
      {items.map((p, i) => (
        <li key={i}>
          {p.point}
          {p.url && p.url_verified && (
            <a className="src" href={p.url} target="_blank" rel="noopener noreferrer">
              来源
            </a>
          )}
        </li>
      ))}
    </ul>
  );
}

function BriefView({ b }: { b: CompanyBrief }) {
  return (
    <div className="stack">
      <Card title={`${b.company} 公司简报`}>
        <p>{b.overview}</p>
        {b.business.length > 0 && <div className="tags">{b.business.map((x, i) => <span key={i} className="tag">{x}</span>)}</div>}
        <div className="muted small mt">{b.disclaimer}</div>
      </Card>
      <div className="grid grid-2">
        <Card title="近期动态">
          {b.recent_news.length ? (
            <ul className="list">
              {b.recent_news.map((n, i) => (
                <li key={i}>
                  {n.date && <span className="mono muted small">{n.date} </span>}
                  <a href={n.url} target="_blank" rel="noopener noreferrer">
                    {n.title}
                  </a>
                  {n.summary && <div className="small muted">{n.summary}</div>}
                </li>
              ))}
            </ul>
          ) : (
            <span className="muted">未检索到</span>
          )}
        </Card>
        <Card title="文化与价值观">
          <Points items={b.culture} />
        </Card>
        <Card title="面试流程">
          <Points items={b.interview_process} />
        </Card>
        <Card title="面经要点" extra={<span className="muted small">个人分享，仅供参考</span>}>
          <Points items={b.interview_experiences} />
        </Card>
      </div>
      <Card title="同类岗位的市场技能需求">
        <div className="tags">
          {b.market_skills.map((m, i) => (
            <span key={i} className={`tag ${m.in_resume ? "tag-good" : "tag-bad"}`} title={m.evidence}>
              {m.in_resume ? "✓" : "✗"} {m.skill}
              {m.in_jd && <span className="muted"> · JD</span>}
            </span>
          ))}
        </div>
        {b.resume_gaps_from_market.length > 0 && <div className="small mt">简历中还没有体现：{b.resume_gaps_from_market.join("、")}</div>}
      </Card>
      <div className="grid grid-2">
        <Card title="可以问面试官的问题">
          <ol className="steps">{b.questions_to_ask.map((x, i) => <li key={i}>{x}</li>)}</ol>
        </Card>
        <Card title="「为什么选择我们」可以讲">
          <ul className="list">{b.talking_points.map((x, i) => <li key={i}>{x}</li>)}</ul>
        </Card>
      </div>
      <details className="sources">
        <summary>
          参考来源 {b.sources.length} 个{b.dropped_links > 0 && `（已丢弃 ${b.dropped_links} 个无出处链接）`}
        </summary>
        <ul className="list">
          {b.sources.map((s, i) => (
            <li key={i}>
              <a href={s.url} target="_blank" rel="noopener noreferrer">
                {s.title}
              </a>
            </li>
          ))}
        </ul>
      </details>
    </div>
  );
}

function CompanyPanel({ app }: TabProps) {
  const meta = useMeta();
  const list = useLoad(() => api.listCompanyResearch(app.id), [app.id]);
  const latest = (list.data ?? []).slice().sort((a, b) => b.created_at.localeCompare(a.created_at))[0] ?? null;
  const job = useJobPoll<CompanyBrief>(latest, () => list.reload());
  const [company, setCompany] = useState("");
  const [extra, setExtra] = useState("");
  const { busy, error, run } = useAction();
  const disabled = meta ? !meta.features.web_search : false;

  const start = () =>
    run("c", async () => {
      await api.startCompanyResearch(app.id, { company: company.trim() || null, extra_instruction: extra.trim() || null });
      await list.reload();
    });

  if (list.loading && !list.data) return <Spinner label="加载中" />;
  const running = job && (job.status === "queued" || job.status === "running");

  return (
    <div className="stack">
      <Card title="公司与岗位调研">
        <p className="muted">Agent 会联网搜索公司概况、近期新闻、面试流程与面经、同类岗位的技能需求，整理成面试前简报。所有链接都来自真实检索结果。</p>
        {disabled && <Alert tone="warn">后端没有配置网页搜索（CP_TAVILY_API_KEY），暂时无法使用公司调研。</Alert>}
        <div className="form-grid">
          <Field label="公司名称" hint="留空则使用 JD 中识别的公司">
            <input className="input" value={company} onChange={(e) => setCompany(e.target.value)} />
          </Field>
          <Field label="额外关注（可选）">
            <input className="input" maxLength={500} placeholder="如：重点看数据团队的面试题" value={extra} onChange={(e) => setExtra(e.target.value)} />
          </Field>
        </div>
        <ErrorBox error={error} />
        <Button variant="primary" disabled={disabled || !!running} loading={busy === "c"} onClick={start}>
          {running ? "调研进行中" : latest ? "重新调研" : "开始调研"}
        </Button>
      </Card>
      {job && (job.status !== "succeeded" || !job.result) && <Card><JobProgress job={job} /></Card>}
      {job?.status === "succeeded" && job.result && (
        <>
          <details className="sources">
            <summary>调研过程（{job.events.filter((e) => e.type === "tool_call").length} 次工具调用）</summary>
            <JobProgress job={job} />
          </details>
          <BriefView b={job.result} />
        </>
      )}
    </div>
  );
}

function PlanView({ job, app, onAdopted }: { job: Job<UpskillPlan>; app: TabProps["app"]; onAdopted: () => void }) {
  const plan = job.result!;
  const toast = useToast();
  const [adopting, setAdopting] = useState<string | null>(null);
  const adopt = async (pid: string) => {
    setAdopting(pid);
    try {
      await api.adoptProject(app.id, job.id, pid);
      toast("已加入「练手项目」，完成后提交 GitHub 仓库进行核验", "success");
      onAdopted();
    } catch (e) {
      toast(errMsg(e), "error");
    } finally {
      setAdopting(null);
    }
  };
  return (
    <div className="stack">
      <Card title="补强思路" extra={<span className="muted small">每周 {plan.weekly_hours} 小时 · {plan.weeks} 周</span>}>
        <p>{plan.summary}</p>
        <div className="muted small">
          调研 {plan.provenance.tool_calls} 次工具调用，保留 {plan.provenance.resources_kept} 个资源
          {plan.provenance.resources_dropped > 0 && `，丢弃 ${plan.provenance.resources_dropped} 个无出处链接`}
        </div>
      </Card>
      <Card title="学习目标与资源">
        <div className="stack">
          {plan.targets.map((t) => (
            <div key={t.requirement_id} className="target">
              <div className="row gap-sm wrap">
                <span className="mono muted">{t.requirement_id}</span>
                <strong>{t.skill}</strong>
                <Badge tone={t.current_status === "not_evidenced" ? "bad" : t.current_status === "partial" ? "mid" : "good"}>{MATCH_LABEL[t.current_status]}</Badge>
              </div>
              {t.why_it_matters && <div className="small muted">{t.why_it_matters}</div>}
              {t.resources.length > 0 ? (
                <ul className="resources">
                  {t.resources.map((r, i) => (
                    <li key={i}>
                      <Badge tone="muted">{r.type}</Badge>
                      <a href={r.url} target="_blank" rel="noopener noreferrer">
                        {r.title}
                      </a>
                      {r.why && <span className="small muted"> — {r.why}</span>}
                    </li>
                  ))}
                </ul>
              ) : (
                <div className="small muted">没有找到可靠资源，建议通过下方练手项目补强。</div>
              )}
            </div>
          ))}
        </div>
      </Card>
      <Card title="推荐的练手项目">
        <div className="stack">
          {plan.projects.map((p) => (
            <div key={p.id} className="proposal">
              <div className="row between gap-sm wrap">
                <strong>
                  {p.id} · {p.title}
                </strong>
                <span className="row gap-sm">
                  <Badge tone="muted">约 {p.estimated_hours} 小时</Badge>
                  <Badge tone="info">覆盖 {p.covers_requirement_ids.join(" ")}</Badge>
                  <Button size="sm" variant="primary" loading={adopting === p.id} onClick={() => adopt(p.id)}>
                    采纳
                  </Button>
                </span>
              </div>
              <p>{p.summary}</p>
              {p.tech_stack.length > 0 && <div className="tags">{p.tech_stack.map((x) => <span key={x} className="tag">{x}</span>)}</div>}
              <h4>交付物（核验时逐项检查）</h4>
              <ul className="list">{p.deliverables.map((d, i) => <li key={i}>{d}</li>)}</ul>
              {p.milestones.length > 0 && (
                <>
                  <h4>里程碑</h4>
                  <ul className="list">
                    {p.milestones.map((m, i) => (
                      <li key={i}>
                        第 {m.week} 周：{m.goal}
                      </li>
                    ))}
                  </ul>
                </>
              )}
              {p.reference_repos.length > 0 && (
                <div className="small">
                  参考仓库：
                  {p.reference_repos.map((r) => (
                    <a key={r.full_name} className="repo" href={r.url} target="_blank" rel="noopener noreferrer">
                      {r.full_name} ★{r.stars}
                      {r.stale && " (久未更新)"}
                    </a>
                  ))}
                </div>
              )}
              <div className="template">
                <span className="muted small">简历条目模板（完成后才能写进简历）</span>
                <div>
                  <WithPlaceholders text={p.resume_bullet_template} />
                </div>
              </div>
            </div>
          ))}
        </div>
      </Card>
    </div>
  );
}

function UpskillPanel({ app, go, onAdopted }: TabProps & { onAdopted: () => void }) {
  const list = useLoad(() => api.listUpskill(app.id), [app.id]);
  const latest = (list.data ?? []).slice().sort((a, b) => b.created_at.localeCompare(a.created_at))[0] ?? null;
  const job = useJobPoll<UpskillPlan>(latest, () => list.reload());
  const [hours, setHours] = useState(8);
  const [weeks, setWeeks] = useState(4);
  const [extra, setExtra] = useState("");
  const { busy, error, run } = useAction();
  const noMatch = app.progress.match_score === null;

  const start = () =>
    run("u", async () => {
      await api.startUpskill(app.id, { weekly_hours: hours, weeks, extra_instruction: extra.trim() || null });
      await list.reload();
    });

  if (list.loading && !list.data) return <Spinner label="加载中" />;
  const running = job && (job.status === "queued" || job.status === "running");

  return (
    <div className="stack">
      <Card title="能力提升计划">
        <p className="muted">根据匹配报告里的差距，Agent 会搜索 GitHub、官方文档和教程，给出学习资源和可以写进简历的练手项目。</p>
        {noMatch ? (
          <Alert tone="warn">
            需要先生成匹配报告。<button className="link-btn" onClick={() => go("match")}>去生成 →</button>
          </Alert>
        ) : (
          <>
            <div className="form-grid">
              <Field label="每周可投入（小时）">
                <input className="input" type="number" min={1} max={40} value={hours} onChange={(e) => setHours(Math.max(1, Math.min(40, Number(e.target.value) || 1)))} />
              </Field>
              <Field label="持续周数">
                <input className="input" type="number" min={1} max={12} value={weeks} onChange={(e) => setWeeks(Math.max(1, Math.min(12, Number(e.target.value) || 1)))} />
              </Field>
              <Field label="额外要求（可选）">
                <input className="input" maxLength={500} placeholder="如：偏向 Python 项目" value={extra} onChange={(e) => setExtra(e.target.value)} />
              </Field>
            </div>
            <ErrorBox error={error} />
            <Button variant="primary" disabled={!!running} loading={busy === "u"} onClick={start}>
              {running ? "调研进行中" : latest ? "重新制定计划" : "制定计划"}
            </Button>
          </>
        )}
      </Card>
      {job && (job.status !== "succeeded" || !job.result) && <Card><JobProgress job={job} /></Card>}
      {job?.status === "succeeded" && job.result && (
        <>
          <details className="sources">
            <summary>调研过程（{job.events.filter((e) => e.type === "tool_call").length} 次工具调用）</summary>
            <JobProgress job={job} />
          </details>
          <PlanView job={job} app={app} onAdopted={onAdopted} />
        </>
      )}
    </div>
  );
}

function ProjectCard({ p, onChange, onRemove, go }: { p: Project; onChange: (p: Project) => void; onRemove: () => void; go: TabProps["go"] }) {
  const toast = useToast();
  const [repo, setRepo] = useState(p.repo_url ?? "");
  const [picked, setPicked] = useState<number[]>([]);
  const { busy, error, run } = useAction();
  const v = p.verification;

  const verify = () => run("v", async () => {
    const n = await api.verifyProject(p.id, repo.trim());
    onChange(n);
    setPicked(n.verification?.resume_bullets.map((_, i) => i).filter((i) => n.verification!.resume_bullets[i].source_verified) ?? []);
  });
  const setStatus = (status: Project["status"]) => run("s", async () => onChange(await api.patchProject(p.id, { status })));
  const apply = () =>
    run("a", async () => {
      await api.applyToResume(p.id, picked.map((i) => v!.resume_bullets[i].text));
      toast("已写入简历。重新匹配后可以看到分数变化", "success");
      onChange({ ...p, applied_to_resume_at: new Date().toISOString() });
    });

  return (
    <div className="project">
      <div className="row between gap-sm wrap">
        <strong>{p.proposal.title}</strong>
        <span className="row gap-sm">
          <select className="input input-sm" value={p.status} onChange={(e) => setStatus(e.target.value as Project["status"])}>
            {(["planned", "in_progress", "done"] as const).map((s) => (
              <option key={s} value={s}>
                {PROJECT_STATUS_LABEL[s]}
              </option>
            ))}
          </select>
          <Button size="sm" variant="ghost" className="text-danger" onClick={onRemove}>
            移除
          </Button>
        </span>
      </div>
      <div className="small muted">{p.proposal.summary}</div>
      <div className="row gap-sm">
        <input className="input" placeholder="https://github.com/你的用户名/仓库名" value={repo} onChange={(e) => setRepo(e.target.value)} />
        <Button variant="primary" disabled={!/github\.com\/[^/]+\/[^/]+/.test(repo)} loading={busy === "v"} onClick={verify}>
          {v ? "重新核验" : "核验仓库"}
        </Button>
      </div>
      {busy === "v" && <Working label="正在核验仓库" hint="读取 README 和提交记录，逐项检查交付物，约 15–30 秒" />}
      <ErrorBox error={error} />
      {v && (
        <div className="verify">
          <div className="row gap-sm">
            <span>完成度</span>
            <div className="grow">
              <Bar value={v.completion_rate * 100} />
            </div>
            <strong>{Math.round(v.completion_rate * 100)}%</strong>
          </div>
          <ul className="deliverables">
            {v.deliverables.map((d, i) => (
              <li key={i} className={`dl dl-${d.status}`}>
                <Badge tone={d.status === "evidenced" ? "good" : d.status === "partial" ? "mid" : "bad"}>{DELIVERABLE_LABEL[d.status]}</Badge>
                <div>
                  <div>{d.deliverable}</div>
                  {d.evidence_excerpt && <div className="quote small">“{d.evidence_excerpt}”</div>}
                  {d.downgraded && <div className="small muted">引用在 README 中找不到，已降级</div>}
                </div>
              </li>
            ))}
          </ul>
          {v.summary && <p className="small">{v.summary}</p>}
          {v.next_steps.length > 0 && <div className="small">下一步：{v.next_steps.join("；")}</div>}
          {v.resume_bullets.length > 0 && (
            <div className="bullets">
              <h4>根据仓库生成的简历条目</h4>
              {v.resume_bullets.map((b, i) => (
                <label key={i} className={`bullet ${b.source_verified ? "" : "bullet-bad"}`}>
                  <input type="checkbox" checked={picked.includes(i)} onChange={(e) => setPicked(e.target.checked ? [...picked, i] : picked.filter((x) => x !== i))} />
                  <span>
                    {b.text}
                    {!b.source_verified && <span className="small text-danger"> （依据未在 README 中核实）</span>}
                    {b.unsupported_numbers.length > 0 && <span className="small text-warn"> （数字无出处：{b.unsupported_numbers.join("、")}）</span>}
                  </span>
                </label>
              ))}
              <div className="row gap-sm">
                <Button variant="primary" disabled={!picked.length} loading={busy === "a"} onClick={apply}>
                  写入简历（{picked.length} 条）
                </Button>
                {p.applied_to_resume_at && (
                  <Button onClick={() => go("match")}>已写入，去重新匹配 →</Button>
                )}
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
}

function ProjectsPanel({ app, go, version }: TabProps & { version: number }) {
  const list = useLoad(() => api.listProjects(app.id), [app.id, version]);
  const { confirm, node } = useConfirm();
  const toast = useToast();
  const items = list.data ?? [];
  if (list.loading && !list.data) return <Spinner label="加载中" />;
  return (
    <div className="stack">
      {items.length === 0 ? (
        <Card>
          <Empty title="还没有练手项目" action={<span className="muted small">在「能力提升计划」里采纳一个推荐项目</span>}>
            完成项目后提交 GitHub 仓库，系统会读 README 逐项核验交付物，再根据仓库内容生成可以写进简历的条目。
          </Empty>
        </Card>
      ) : (
        items.map((p) => (
          <ProjectCard
            key={p.id}
            p={p}
            go={go}
            onChange={(n) => list.setData(items.map((x) => (x.id === n.id ? n : x)))}
            onRemove={async () => {
              if (!(await confirm("移除项目", `移除「${p.proposal.title}」？`, true))) return;
              try {
                await api.deleteProject(p.id);
                list.setData(items.filter((x) => x.id !== p.id));
              } catch (e) {
                toast(errMsg(e), "error");
              }
            }}
          />
        ))
      )}
      {node}
    </div>
  );
}

export default function ResearchTab(props: TabProps) {
  const [sub, setSub] = useState<Sub>("company");
  const [version, setVersion] = useState(0);
  return (
    <div className="stack">
      <div className="subtabs">
        <Tabs
          tabs={[
            { key: "company" as Sub, label: "公司调研" },
            { key: "upskill" as Sub, label: "能力提升计划" },
            { key: "projects" as Sub, label: "练手项目" },
          ]}
          active={sub}
          onChange={setSub}
        />
      </div>
      {sub === "company" && <CompanyPanel {...props} />}
      {sub === "upskill" && <UpskillPanel {...props} onAdopted={() => setVersion((v) => v + 1)} />}
      {sub === "projects" && <ProjectsPanel {...props} version={version} />}
    </div>
  );
}
