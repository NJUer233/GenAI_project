"""能力提升：Agent 调研 → 生成学习计划与练手项目 → 核验用户提交的仓库 → 写入简历。

可信性约束：
- 计划中的链接只能来自调研阶段工具真实返回过的结果，其余丢弃并计数；
- 仓库的星数、语言等以 GitHub API 数据为准，覆盖模型的说法；
- 简历条目模板只描述"要做什么"，结果留占位；只有核验过仓库后，才根据仓库内容生成可写进简历的条目。
"""

from collections import Counter
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.agent.runner import ResearchLog, run_research
from app.agent.tools import ToolRegistry
from app.agent.tools.base import ToolError, normalize_url
from app.agent.tools.github import GitHubClient
from app.agent.tools.skills import scope_registry
from app.core.config import Settings
from app.core.errors import UnsupportedInput
from app.db.models import Application
from app.llm import prompts
from app.llm.client import LLMClient
from app.schemas.domain import (
    DeliverableCheck, JDProfile, ProjectProposal, ProjectVerification, ProjectVerifyLLM, Provenance, RepoRef,
    Resource, UpskillPlan, UpskillPlanLLM, UpskillTarget, VerifiedBullet,
)
from app.services.applications import latest_match
from app.services.grounding import find_unsupported_numbers, verify_excerpt
from app.services.usage import TrackedLLM

MAX_TARGETS = 4
_PRIORITY_ORDER = {"must": 0, "nice": 1}
_STATUS_ORDER = {"not_evidenced": 0, "partial": 1, "matched": 2}


def select_targets(report_result: dict, requirement_ids: list[str] | None) -> tuple[str, list[dict]]:
    """挑出要补的能力：优先 must 类的未体现 / 部分匹配；全部匹配时改为强化 must 类要求。"""
    items = report_result["items"]
    if requirement_ids:
        chosen = [i for i in items if i["requirement_id"] in requirement_ids]
        if not chosen:
            raise UnsupportedInput("指定的要求编号在匹配报告中不存在")
        mode = "close_gaps" if any(i["status"] != "matched" for i in chosen) else "strengthen"
    else:
        gaps = [i for i in items if i["status"] != "matched"]
        if gaps:
            mode, chosen = "close_gaps", gaps
        else:
            mode, chosen = "strengthen", [i for i in items if i["priority"] == "must"] or items
    chosen = sorted(chosen, key=lambda i: (_PRIORITY_ORDER[i["priority"]], _STATUS_ORDER[i["status"]]))
    return mode, [
        {"requirement_id": i["requirement_id"], "requirement": i["requirement"], "priority": i["priority"],
         "status": i["status"], "category": i["category"]}
        for i in chosen[:MAX_TARGETS]
    ]


STALE_DAYS = 730


def _is_stale(pushed_at: str | None) -> bool:
    if not pushed_at:
        return False
    try:
        pushed = datetime.fromisoformat(pushed_at.replace("Z", "+00:00"))
    except ValueError:
        return False
    return (datetime.now(timezone.utc) - pushed).days > STALE_DAYS


def _repo_ref(data: dict) -> RepoRef:
    return RepoRef(
        stale=_is_stale(data.get("pushed_at")),
        full_name=data["full_name"], url=data.get("url", f"https://github.com/{data['full_name']}"),
        description=data.get("description") or "", stars=data.get("stars") or 0, language=data.get("language"),
        topics=data.get("topics") or [], license=data.get("license"), pushed_at=data.get("pushed_at"),
    )


def assemble_plan(
    raw: UpskillPlanLLM, research: ResearchLog, targets: list[dict], mode: str, jd: JDProfile,
    weekly_hours: int, weeks: int,
) -> UpskillPlan:
    by_target = {t["requirement_id"]: t for t in targets}
    valid_req_ids = {r.id for r in jd.requirements}
    kept = dropped = repos_dropped = 0

    out_targets: list[UpskillTarget] = []
    for t in raw.targets:
        base = by_target.get(t.requirement_id)
        if not base:
            continue
        resources = []
        for r in t.resources:
            if normalize_url(r.url) in research.urls:
                resources.append(Resource(title=r.title, url=r.url, type=r.type, why=r.why))
                kept += 1
            else:
                dropped += 1
        out_targets.append(UpskillTarget(
            requirement_id=base["requirement_id"], requirement=base["requirement"], priority=base["priority"],
            current_status=base["status"], skill=t.skill, why_it_matters=t.why_it_matters, resources=resources,
        ))
    # 模型漏掉的目标也要出现在计划里（只是没有资源）
    covered = {t.requirement_id for t in out_targets}
    for t in targets:
        if t["requirement_id"] not in covered:
            out_targets.append(UpskillTarget(
                requirement_id=t["requirement_id"], requirement=t["requirement"], priority=t["priority"],
                current_status=t["status"], skill=t["requirement"], why_it_matters="", resources=[],
            ))

    used_repos: dict[str, RepoRef] = {}
    projects: list[ProjectProposal] = []
    for i, p in enumerate(raw.projects, 1):
        refs = []
        for name in p.reference_repos:
            data = research.repos.get(name.strip().lower().removeprefix("https://github.com/"))
            if data:
                ref = _repo_ref(data)
                refs.append(ref)
                used_repos[ref.full_name.lower()] = ref
            else:
                repos_dropped += 1
        projects.append(ProjectProposal(
            id=f"P{i}", title=p.title, summary=p.summary,
            covers_requirement_ids=[r for r in p.covers_requirement_ids if r in valid_req_ids],
            tech_stack=p.tech_stack, difficulty=p.difficulty, estimated_hours=p.estimated_hours,
            deliverables=p.deliverables, milestones=[m for m in p.milestones if m.week <= weeks],
            reference_repos=refs, resume_bullet_template=p.resume_bullet_template,
            interview_talking_points=p.interview_talking_points,
            numbers_to_confirm=find_unsupported_numbers(p.resume_bullet_template),
        ))
    for t in out_targets:
        for r in t.resources:
            if r.type == "repo":
                for key, data in research.repos.items():
                    if normalize_url(data.get("url", "")) == normalize_url(r.url):
                        used_repos.setdefault(key, _repo_ref(data))

    tools_used = Counter(c.name for c in research.calls)
    return UpskillPlan(
        mode=mode, summary=raw.summary, weekly_hours=weekly_hours, weeks=weeks, targets=out_targets,
        projects=projects,
        reference_repos=sorted(used_repos.values(), key=lambda r: -r.stars),
        schedule=[m for m in raw.schedule if m.week <= weeks],
        provenance=Provenance(
            tool_calls=len(research.calls), tools_used=dict(tools_used),
            failed_tool_calls=sum(1 for c in research.calls if not c.ok), urls_seen=len(research.urls),
            resources_kept=kept, resources_dropped=dropped, repos_dropped=repos_dropped,
        ),
    )


def build_plan_job(
    *, application_id: str, workspace_id: str, params: dict, settings: Settings, client: LLMClient,
    registry_factory,
):
    def run(db: Session, emit) -> dict:
        app = db.get(Application, application_id)
        if app is None:
            raise UnsupportedInput("投递记录已被删除")
        report = latest_match(app)
        if report is None:
            raise UnsupportedInput("请先生成匹配报告")
        llm = TrackedLLM(client, db, workspace_id, settings)
        jd = JDProfile.model_validate(app.jd.structured or {})
        mode, targets = select_targets(report.result, params.get("requirement_ids"))
        emit({"type": "status", "message": f"确定提升目标：{len(targets)} 项",
              "targets": [t["requirement_id"] for t in targets]})

        registry: ToolRegistry = registry_factory(settings)
        scope_registry(registry, "upskill", settings.skills_dir or None)
        emit({"type": "status", "message": "可用工具：" + "、".join(t["name"] for t in registry.describe())})
        resume_summary = (app.resume.structured or {}).get("summary") or app.resume.text[:300]
        brief = prompts.research_user(
            f"{jd.job_title} @ {jd.company}".strip(" @"), targets, resume_summary,
            params["weekly_hours"], params["weeks"], params.get("extra_instruction"),
        )
        research = run_research(
            llm, registry,
            system=prompts.research_system(settings.agent_max_tool_calls, "web_search" in registry.tools,
                                           "read_skill" in registry.tools),
            user=brief, emit=emit, max_steps=settings.agent_max_steps,
            max_tool_calls=settings.agent_max_tool_calls, context={"targets": targets},
        )
        if not research.repos and not research.urls:
            raise UnsupportedInput("调研没有获得任何可用资料（外部服务可能暂时不可用），请稍后重试")

        emit({"type": "status", "message": "正在整理学习计划与练手项目"})
        raw = llm.chat_json(
            task="upskill_plan", system=prompts.UPSKILL_SYSTEM,
            user=prompts.upskill_user(brief, research.digest(), app.language),
            schema=UpskillPlanLLM,
            context={"targets": targets, "repos": list(research.repos.values()), "lang": app.language,
                     "weeks": params["weeks"]},
            temperature=0.4,
        )
        plan = assemble_plan(raw, research, targets, mode, jd, params["weekly_hours"], params["weeks"])
        emit({"type": "status", "message": (
            f"完成：{len(plan.projects)} 个练手项目、{sum(len(t.resources) for t in plan.targets)} 个学习资源"
            + (f"（已丢弃 {plan.provenance.resources_dropped} 个无出处链接）" if plan.provenance.resources_dropped else "")
        )})
        return plan.model_dump()

    return run


# ---------------- 核验 ----------------


def _repo_material(repo: dict) -> str:
    langs = "、".join(repo.get("languages", {}) or [])
    return (
        f"仓库：{repo['full_name']}\n简介：{repo.get('description', '')}\n主题：{', '.join(repo.get('topics', []))}\n"
        f"语言：{langs}\n最近提交数（最多统计 30）：{repo.get('recent_commits')}\n\nREADME：\n{repo.get('readme', '')}"
    )


def verify_project(
    llm: TrackedLLM, gh: GitHubClient, *, proposal: dict, repo_url: str, lang: str,
) -> ProjectVerification:
    try:
        repo = gh.get_repository(repo_url, readme_chars=12000)
    except ToolError as e:
        raise UnsupportedInput(f"无法读取仓库：{e}") from e
    if not repo.get("readme", "").strip():
        raise UnsupportedInput("仓库没有 README。请先在 README 中说明项目目标、技术栈、实现过程和结果，再提交核验")
    material = _repo_material(repo)
    raw = llm.chat_json(
        task="project_verify", system=prompts.VERIFY_SYSTEM, user=prompts.verify_user(proposal, material, lang),
        schema=ProjectVerifyLLM, context={"proposal": proposal, "repo": repo, "lang": lang}, temperature=0.0,
    )
    checks = []
    for d in raw.deliverables:
        ok = bool(d.evidence_excerpt) and verify_excerpt(d.evidence_excerpt, material)[0]
        downgraded = d.status != "not_found" and not ok
        checks.append(DeliverableCheck(
            **{**d.model_dump(), "status": "not_found" if downgraded else d.status},
            excerpt_verified=ok, downgraded=downgraded,
        ))
    credit = {"evidenced": 1.0, "partial": 0.5, "not_found": 0.0}
    rate = round(sum(credit[c.status] for c in checks) / len(checks), 3) if checks else 0.0
    bullets = [
        VerifiedBullet(
            text=b.text, source_excerpt=b.source_excerpt,
            source_verified=bool(b.source_excerpt) and verify_excerpt(b.source_excerpt, material)[0],
            unsupported_numbers=find_unsupported_numbers(b.text, material),
        )
        for b in raw.resume_bullets
    ]
    return ProjectVerification(
        repo=_repo_ref(repo), languages=repo.get("languages", {}), recent_commits=repo.get("recent_commits"),
        last_commit=repo.get("last_commit"), deliverables=checks, completion_rate=rate, resume_bullets=bullets,
        summary=raw.summary, next_steps=raw.next_steps,
        verified_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
    )


def resume_section(title: str, bullets: list[str], repo_url: str | None, lang: str) -> str:
    head = f"项目经历 | {title}" if lang == "zh" else f"Project | {title}"
    lines = [head] + [f"- {b.strip()}" for b in bullets]
    if repo_url:
        lines.append(("项目地址：" if lang == "zh" else "Repository: ") + repo_url)
    return "\n".join(lines)

