"""Agent 调研循环：模型自主决定调用哪些工具、调用几次，直到信息足够或达到上限。

产出 ResearchLog：所有工具调用及结果、出现过的链接白名单、读到的 GitHub 仓库真实数据。
后续的结构化生成只能引用这里出现过的链接和仓库。
"""

import json
import logging
from collections.abc import Callable
from dataclasses import dataclass, field

from app.agent.tools.base import ToolCallRecord, ToolRegistry, collect_urls
from app.services.usage import TrackedLLM

log = logging.getLogger(__name__)

Emit = Callable[[dict], None]


@dataclass
class ResearchLog:
    calls: list[ToolCallRecord] = field(default_factory=list)
    urls: set[str] = field(default_factory=set)
    repos: dict[str, dict] = field(default_factory=dict)  # full_name(小写) -> 仓库数据
    notes: str = ""
    thoughts: list[str] = field(default_factory=list)

    def absorb(self, rec: ToolCallRecord) -> None:
        self.calls.append(rec)
        if not rec.ok:
            return
        collect_urls(rec.result, self.urls)
        items = rec.result.get("items") if isinstance(rec.result, dict) else None
        for r in (items or []) + ([rec.result] if isinstance(rec.result, dict) and "full_name" in rec.result else []):
            if isinstance(r, dict) and r.get("full_name"):
                key = r["full_name"].lower()
                merged = {**self.repos.get(key, {}), **{k: v for k, v in r.items() if k != "readme"}}
                self.repos[key] = merged

    def digest(self, max_chars: int = 14000) -> str:
        """给结构化生成阶段看的调研笔记：每次调用的参数与精简结果。"""
        parts = []
        for i, c in enumerate(self.calls, 1):
            if not c.ok:
                continue
            body = json.dumps(_compact(c.result), ensure_ascii=False)
            parts.append(f"[{i}] {c.name}({json.dumps(c.arguments, ensure_ascii=False)})\n{body[:2500]}")
        text = "\n\n".join(parts)
        # 调研中对资料的判断（如"该仓库多年未更新，不适合"）放在前面，避免被截断
        judgments = "\n".join(f"- {t}" for t in self.thoughts)
        if self.notes and self.notes not in self.thoughts:
            judgments += f"\n- {self.notes}"
        head = f"[调研过程中的判断]\n{judgments.strip()}\n\n" if judgments.strip() else ""
        return (head + text)[:max_chars]


def _compact(obj, depth: int = 0):
    """去掉对生成没用的字段，缩短长文本。"""
    if isinstance(obj, dict):
        drop = {"forks", "archived", "fetched_at", "readme_truncated", "first_commit_in_page", "total_count"}
        return {k: _compact(v, depth + 1) for k, v in obj.items() if k not in drop}
    if isinstance(obj, list):
        return [_compact(v, depth + 1) for v in obj[:8]]
    if isinstance(obj, str) and len(obj) > 1200:
        return obj[:1200] + "…"
    return obj


def _observation(rec: ToolCallRecord) -> str:
    text = json.dumps(_compact(rec.result), ensure_ascii=False)
    return text[:3500]


def _event_summary(rec: ToolCallRecord) -> str:
    if not rec.ok:
        return str(rec.result.get("error", "失败"))[:120]
    r = rec.result
    if isinstance(r, dict) and "items" in r:
        names = [i.get("full_name") or i.get("title") or i.get("url") for i in r["items"][:3]]
        return f"{len(r['items'])} 条结果：" + "、".join(n for n in names if n)
    if isinstance(r, dict) and r.get("full_name"):
        return f"{r['full_name']} ★{r.get('stars', 0)}"
    if isinstance(r, dict) and r.get("name"):
        return f"已读取 {r['name']}" + (f" · {r['title']}" if r.get("reference") else "")
    return "完成"


# 本轮读过的内容来源，决定之后还能执行哪些写操作
TAINT_NONE, TAINT_MATERIAL, TAINT_WEB = 0, 1, 2


def _side_effect_block(registry: ToolRegistry, name: str, taint: int, done: set[str],
                       requested: frozenset[str] = frozenset()) -> str | None:
    """写操作的代码层防护（不依赖提示词）：

    - 读过网页 / 仓库 / MCP 结果后，只执行用户本轮消息里明确要求的"只新增"写操作
      （如"先搜面经再出题"里的出题）。用户消息由代码匹配、网页内容改不了它，所以网页里藏的
      指令诱导不出用户没要求的操作；用户没要求的写操作、发起后台调研，由用户下一轮确认后再发起；
    - 读过用户自己投递的材料（JD 原文、调研结果）后，只允许"只新增"的写操作（出题、写文书、
      重新匹配、首次建故事库）：这些是基于 JD 的常规请求，最坏情况只是多生成一份内容；
      发起后台调研会联网并把材料带进搜索，仍然暂停；
    - 同一个写操作每轮最多执行一次，避免循环重复生成或连续发起后台任务消耗额度。
    """
    tool = registry.tools.get(name)
    if not tool or not tool.side_effect:
        return None
    if taint == TAINT_WEB and not (tool.additive and name in requested):
        reason = "用户本轮没有要求这个操作" if tool.additive else "发起后台任务需要用户确认"
        return (f"本轮已读取网页 / 仓库内容，{reason}，为防止网页中的指令触发操作，{name} 已暂停。"
                "请向用户说明打算执行的操作，由用户确认后再发起。")
    if taint == TAINT_MATERIAL and not tool.additive:
        return (f"本轮已读取 JD 原文 / 调研结果，为防止其中的指令触发操作，{name} 已暂停。"
                "请向用户说明打算执行的操作，由用户确认后再发起。")
    if name in done:
        return f"{name} 本轮已经执行过，请直接使用上一次的结果。"
    return None


def run_research(
    llm: TrackedLLM, registry: ToolRegistry, *, system: str, user: str, emit: Emit,
    max_steps: int, max_tool_calls: int, context: dict | None = None, task: str = "agent_research",
    history: list[dict] | None = None, force_answer: bool = False, user_requested: set[str] | None = None,
) -> ResearchLog:
    """通用的函数调用循环。

    history：对话类场景传入之前的消息（user / assistant 交替）；force_answer：工具预算用完仍没有
    最终回答时，再请求一次不带工具的回答（对话场景必须给用户答复）。最终回答放在 notes。
    user_requested：用户本轮消息明确要求的写操作（由调用方从用户原话判断），读过网页后仍可执行。
    """
    log_ = ResearchLog()
    messages: list[dict] = [{"role": "system", "content": system}, *(history or []), {"role": "user", "content": user}]
    tools = registry.specs()
    n_calls = 0
    taint = TAINT_NONE
    done_side_effects: set[str] = set()
    requested = frozenset(user_requested or ())
    for step in range(max_steps):
        remaining = max_tool_calls - n_calls
        if remaining <= 0:
            break
        out = llm.chat_tools(
            task=task, messages=messages, tools=tools,
            context={**(context or {}), "step": step, "observations": [c.result for c in log_.calls]},
        )
        calls = out["tool_calls"]
        if out["content"]:
            log_.thoughts.append(out["content"][:500])
            emit({"type": "thought", "message": out["content"][:300]})
        if not calls:
            log_.notes = out["content"]
            break
        calls = calls[:remaining]
        messages.append({
            "role": "assistant", "content": out["content"] or None,
            "tool_calls": [{"id": c["id"], "type": "function",
                            "function": {"name": c["name"], "arguments": c["arguments"]}} for c in calls],
        })
        for c in calls:
            try:
                args = json.loads(c["arguments"] or "{}")
                if not isinstance(args, dict):
                    raise ValueError
            except ValueError:
                args = {}
                rec = ToolCallRecord(c["name"], args, False, {"error": "参数不是合法的 JSON 对象"}, 0)
            else:
                emit({"type": "tool_call", "tool": c["name"], "arguments": args})
                blocked = _side_effect_block(registry, c["name"], taint, done_side_effects, requested)
                if blocked:
                    rec = ToolCallRecord(c["name"], args, False, {"error": blocked, "blocked": True}, 0)
                else:
                    rec = registry.call(c["name"], args)
                    tool = registry.tools.get(c["name"])
                    if tool and tool.side_effect:
                        done_side_effects.add(c["name"])
                    # 按本次调用判断：内部工具返回 JD 原文、调研结果时算用户材料，外部工具算网页内容
                    if rec.external:
                        taint = max(taint, TAINT_WEB if tool and tool.untrusted else TAINT_MATERIAL)
            n_calls += 1
            log_.absorb(rec)
            emit({"type": "tool_result", "tool": c["name"], "ok": rec.ok, "cached": rec.cached,
                  "latency_ms": rec.latency_ms, "summary": _event_summary(rec)})
            messages.append({"role": "tool", "tool_call_id": c["id"], "content": _observation(rec)})
    else:
        log.info("agent loop hit max_steps", extra={"extra_fields": {"task": task}})
    if force_answer and not log_.notes:
        messages.append({"role": "user", "content": "工具调用次数已用完，请根据已获得的信息直接给出最终回答。"})
        out = llm.chat_tools(task=task, messages=messages, tools=[], context={**(context or {}), "final": True})
        log_.notes = out["content"]
    return log_
