"""技能指南（Skills）：把求职领域的方法论写成 Markdown，由 Agent 按需阅读，或由业务流程固定注入提示词。

目录结构（与 Agent Skills 的约定一致，渐进式披露：目录 → 正文 → 参考资料）：
    app/skills/<name>/SKILL.md            元数据 + 正文：流程、判断标准、反例、检查清单
    app/skills/<name>/references/*.md     较长的参考资料，模型需要时再读取，平时不占上下文
也兼容单文件 app/skills/<name>.md。

SKILL.md 开头的元数据（YAML）：
    name         与目录名一致
    description  做什么 + 什么时候用（模型据此决定是否阅读）
    applies_to   哪些 Agent 任务可以用 read_skill 读到它：upskill / company_research / copilot
    inject       哪些固定流程把它的某一节注入提示词：{任务名: 二级标题} ；"@role" 表示按岗位从
                 references 里挑一份（references 文件的元数据 match 是匹配岗位名称的正则）
    version      内容改动后加一；注入内容的版本会随结果记录，评测时能对齐
    credits      可选，借鉴的外部开源技能及其许可证（第三方声明见仓库根目录 THIRD_PARTY_NOTICES.md）

团队成员改这些 Markdown 即可扩充 Agent 的专业知识，无需改代码；文件修改时间变化后自动重新加载。
"""

import logging
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import yaml

from app.agent.tools.base import Tool, ToolError, ToolRegistry

log = logging.getLogger(__name__)

DEFAULT_DIR = Path(__file__).resolve().parents[2] / "skills"
AGENT_TASKS = {"upskill", "company_research", "copilot"}
INJECT_TASKS = {"match", "questions", "regenerate_question", "interviewer_turn", "feedback", "stories", "interview_report",
                "polish", "resume_health", "writing"}
ROLE = "@role"
FALLBACK_REFERENCE = "references/general.md"
MAX_BODY_CHARS = 8000  # SKILL.md 正文上限，更长的内容应拆进 references
_FRONT = re.compile(r"^---\s*\n(.*?)\n---\s*\n", re.S)


@dataclass
class Reference:
    path: str  # 相对技能目录，如 references/data-analyst.md
    title: str
    match: str
    body: str


@dataclass
class Skill:
    name: str
    description: str
    body: str
    version: str = "1"
    applies_to: list[str] = field(default_factory=list)
    inject: dict[str, str] = field(default_factory=dict)
    references: dict[str, Reference] = field(default_factory=dict)
    credits: list[str] = field(default_factory=list)
    source: str = ""

    @property
    def tag(self) -> str:
        return f"{self.name}@{self.version}"

    def section(self, heading: str) -> str:
        """取正文中某个二级标题下的内容（到下一个二级标题为止）。"""
        m = re.search(rf"^##\s+{re.escape(heading)}\s*$(.*?)(?=^##\s|\Z)", self.body, re.M | re.S)
        return m.group(1).strip() if m else ""


def _split_front(text: str) -> tuple[dict, str]:
    m = _FRONT.match(text)
    if not m:
        return {}, text.strip()
    try:
        meta = yaml.safe_load(m.group(1)) or {}
    except yaml.YAMLError as e:
        log.warning("技能元数据解析失败：%s", e)
        meta = {}
    return (meta if isinstance(meta, dict) else {}), text[m.end():].strip()


def _as_list(v) -> list[str]:
    if isinstance(v, str):
        return [x.strip() for x in v.split(",") if x.strip()]
    return [str(x) for x in v or []]


def _load_one(path: Path, default_name: str) -> Skill:
    meta, body = _split_front(path.read_text(encoding="utf-8"))
    refs: dict[str, Reference] = {}
    ref_dir = path.parent / "references"
    if path.name == "SKILL.md" and ref_dir.is_dir():
        for rp in sorted(ref_dir.glob("*.md")):
            rmeta, rbody = _split_front(rp.read_text(encoding="utf-8"))
            rel = f"references/{rp.name}"
            refs[rel] = Reference(path=rel, title=str(rmeta.get("title") or rp.stem), match=str(rmeta.get("match") or ""),
                                  body=rbody)
    return Skill(
        name=str(meta.get("name") or default_name), description=str(meta.get("description") or ""), body=body,
        version=str(meta.get("version") or "1"), applies_to=_as_list(meta.get("applies_to")),
        inject={str(k): str(v) for k, v in (meta.get("inject") or {}).items()}, references=refs,
        credits=[str(c) for c in meta.get("credits") or []], source=str(path),
    )


def _signature(d: Path) -> tuple:
    return tuple(sorted((str(p), p.stat().st_mtime_ns) for p in d.rglob("*.md")))


@lru_cache(maxsize=8)
def _load_dir(d: str, _sig: tuple) -> dict[str, Skill]:
    root = Path(d)
    found: list[tuple[Path, str]] = [(p, p.parent.name) for p in sorted(root.glob("*/SKILL.md"))]
    found += [(p, p.stem) for p in sorted(root.glob("*.md"))]
    skills: dict[str, Skill] = {}
    for path, default_name in found:
        s = _load_one(path, default_name)
        if s.name in skills:
            log.warning("技能 %s 重复定义，忽略 %s", s.name, path)
            continue
        skills[s.name] = s
    return skills


def load_skills(directory: str | Path | None = None) -> dict[str, Skill]:
    d = Path(directory) if directory else DEFAULT_DIR
    if not d.is_dir():
        return {}
    return _load_dir(str(d.resolve()), _signature(d))


def validate_skills(skills: dict[str, Skill]) -> list[str]:
    """检查技能包是否符合约定，返回问题列表（测试中要求为空）。"""
    problems = []
    for s in skills.values():
        where = s.source or s.name
        if not re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", s.name):
            problems.append(f"{where}: name 应为小写短横线格式")
        if s.source.endswith("SKILL.md") and Path(s.source).parent.name != s.name:
            problems.append(f"{where}: name 与目录名不一致")
        if len(s.description) < 30:
            problems.append(f"{where}: description 过短，应说明做什么、什么时候用")
        if len(s.body) > MAX_BODY_CHARS:
            problems.append(f"{where}: 正文超过 {MAX_BODY_CHARS} 字，应拆到 references")
        if not s.applies_to and not s.inject:
            problems.append(f"{where}: 既没有 applies_to 也没有 inject，不会被使用")
        for t in s.applies_to:
            if t not in AGENT_TASKS:
                problems.append(f"{where}: applies_to 含未知任务 {t}")
        for task, target in s.inject.items():
            if task not in INJECT_TASKS:
                problems.append(f"{where}: inject 含未知任务 {task}")
            elif target == ROLE:
                if FALLBACK_REFERENCE not in s.references:
                    problems.append(f"{where}: 按岗位注入需要 {FALLBACK_REFERENCE} 作为兜底")
            elif not s.section(target):
                problems.append(f"{where}: inject 指向的小节「{target}」不存在或为空")
        for ref in s.references.values():
            if ref.path not in s.body:
                problems.append(f"{where}: 正文没有提到 {ref.path}，模型不会知道去读它")
        for ref in re.findall(r"references/[\w.-]+\.md", s.body):
            if ref not in s.references:
                problems.append(f"{where}: 正文提到的 {ref} 不存在")
    return problems


# ---------------- 供 Agent 按需阅读 ----------------


def skill_tools(skills: dict[str, Skill], task: str | None = None) -> list[Tool]:
    """read_skill 工具。task 给定时只暴露适用于该任务的技能，目录更短、模型更容易选对。"""
    avail = {n: s for n, s in skills.items() if task is None or task in s.applies_to}
    if not avail:
        return []

    def _read(a: dict) -> dict:
        s = avail.get(a.get("name", ""))
        if not s:
            raise ToolError(f"没有名为 {a.get('name')} 的指南，可用：{', '.join(avail)}")
        ref = (a.get("reference") or "").strip()
        if ref:
            r = s.references.get(ref) or s.references.get(f"references/{ref.removeprefix('references/')}")
            if not r:
                raise ToolError(f"{s.name} 没有参考资料 {ref}，可用：{', '.join(s.references) or '无'}")
            return {"name": s.name, "reference": r.path, "title": r.title, "content": r.body}
        out = {"name": s.name, "version": s.version, "content": s.body}
        if s.references:
            out["references"] = [{"path": r.path, "title": r.title} for r in s.references.values()]
            out["hint"] = "需要时再用 reference 参数读取具体参考资料，不必全部读取"
        return out

    catalog = "；".join(f"{s.name}：{s.description}" for s in avail.values())
    return [
        Tool(
            name="read_skill",
            description=f"阅读一份方法论指南（先读正文，需要细节时再读其中的参考资料）。可用指南——{catalog}",
            parameters={
                "type": "object",
                "properties": {
                    "name": {"type": "string", "enum": list(avail)},
                    "reference": {"type": "string", "description": "可选，参考资料路径，如 references/xxx.md"},
                },
                "required": ["name"],
            },
            func=_read,
            source="skill",
        )
    ]


def scope_registry(registry: ToolRegistry, task: str, directory: str | None = None) -> None:
    """把注册表里通用的 read_skill 换成只含该任务适用指南的版本。"""
    if "read_skill" not in registry.tools:
        return
    tools = skill_tools(load_skills(directory), task)
    if tools:
        registry.add(tools[0])
    else:
        registry.tools.pop("read_skill")


# ---------------- 供固定流程注入提示词 ----------------


def _role_score(pattern: str, title: str, jd_text: str) -> tuple[int, int, int]:
    """岗位名称里最长的命中词优先（"数据分析师"更像数据分析而不是金融分析师）；一样长时取位置更靠后的，
    因为中文岗位名的中心词在后（"风控算法工程师"是算法岗）；最后看 JD 正文命中次数。"""
    if not pattern:
        return 0, 0, 0
    rx = re.compile(pattern, re.I)
    hits = [(len(m.group(0)), m.end()) for m in rx.finditer(title)]
    longest, last_end = max(hits, default=(0, 0))
    return longest, last_end, min(len(rx.findall(jd_text)), 20)


def pick_reference(skill: Skill, job_title: str, jd_text: str = "") -> Reference | None:
    scored = [(_role_score(r.match, job_title or "", jd_text or ""), r) for r in skill.references.values() if r.match]
    scored = [x for x in scored if x[0] > (0, 0, 0)]
    if scored:
        best = max(scored, key=lambda x: x[0])
        # 岗位名称没有命中、只靠 JD 正文命中时，要求出现足够多次才采用，避免被偶然提到的词带偏
        if best[0][0] > 0 or best[0][2] >= 3:
            return best[1]
    return skill.references.get(FALLBACK_REFERENCE)


@dataclass
class Guidance:
    text: str
    used: list[str]  # 如 ["interview-playbooks@1:references/data-analyst.md"]


def guidance_for(task: str, *, job_title: str = "", jd_text: str = "", directory: str | None = None,
                 enabled: bool = True, exclude: Iterable[str] = ()) -> Guidance:
    """收集所有声明了 inject[task] 的技能内容，拼成一段可直接放进提示词的参考资料。"""
    if not enabled:
        return Guidance("", [])
    parts, used = [], []
    skip = set(exclude)
    for s in load_skills(directory).values():
        target = s.inject.get(task)
        if s.name in skip:
            continue
        if not target:
            continue
        if target == ROLE:
            ref = pick_reference(s, job_title, jd_text)
            if ref is None:
                continue
            parts.append(f"【方法论参考：{ref.title}】\n{ref.body}")
            used.append(f"{s.tag}:{ref.path}")
        else:
            body = s.section(target)
            if body:
                parts.append(f"【方法论参考：{s.name} · {target}】\n{body}")
                used.append(f"{s.tag}#{target}")
    return Guidance("\n\n".join(parts), used)


# 行为面试指南只适用于讲亲身经历的题目；技术题、情景题（"如果……你会怎么做"）不按 STAR 标准评判
EXPERIENCE_QUESTION_TYPES = {"behavioral", "resume_deep_dive"}


def guidance(settings, task: str, *, job_title: str = "", jd_text: str = "", question_type: str | None = None) -> Guidance:
    """业务流程使用的入口：按配置决定是否注入，按题型决定是否带上行为面试指南。"""
    exclude = () if question_type is None or question_type in EXPERIENCE_QUESTION_TYPES else ("behavioral-interview",)
    return guidance_for(task, job_title=job_title, jd_text=jd_text, directory=settings.skills_dir or None,
                        enabled=settings.skills_inject, exclude=exclude)


def jd_text_for_role(jd: dict) -> str:
    return " ".join([*(jd.get("responsibilities") or []), *(r.get("text", "") for r in jd.get("requirements") or [])])
