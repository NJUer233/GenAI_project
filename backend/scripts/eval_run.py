"""批量评测：同一批案例分别跑 CareerPilot 与单提示词基线，产出自动指标和盲评表。

用法（backend/ 目录下，模型配置读 .env）：
    python -m scripts.eval_run --cases eval/cases --out eval/runs/20261201
    python -m scripts.eval_run --no-skills ...   # 消融：出题、反馈不注入技能指南，对比指南带来的效果

输出：
    results.jsonl   每个案例两套系统的完整输出
    auto_metrics.json  自动指标：JD 要求提取 P/R/F1（对照人工标注）、证据核验率、降级数、反馈中的无出处数字
    rating_sheet.csv   盲评表：同一任务的两份输出随机标为 A / B，评分者看不到来源
    rating_key.json    A / B 与系统的对应关系（评分结束后再用 eval_score 揭盲）
"""

import argparse
import csv
import json
import random
import time
from pathlib import Path

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.session import engine, init_db
from app.llm import prompts
from app.llm.client import build_client
from app.services.documents import parse_structured
from app.services.feedback import evaluate_answer
from app.services.grounding import excerpt_similarity
from app.services.matching import run_match, summarize_for_questions
from app.services.questions import generate_questions
from app.services.textutil import detect_language
from app.services.usage import TrackedLLM

DIMENSIONS = {
    "match": ["accuracy", "evidence", "actionability"],
    "questions": ["relevance", "specificity", "usefulness"],
    "feedback": ["accuracy", "specificity", "actionability"],
}


def requirement_prf(pred: list[str], gold: list[str], threshold: float = 0.5) -> dict:
    """要求提取的 P / R / F1：预测项与标注项的双向文本重合度取较大者，超过阈值视为命中（一对一贪心匹配）。"""
    used: set[int] = set()
    tp = 0
    for p in pred:
        best, best_j = 0.0, -1
        for j, g in enumerate(gold):
            if j in used:
                continue
            sim = max(excerpt_similarity(g, p), excerpt_similarity(p, g))
            if sim > best:
                best, best_j = sim, j
        if best >= threshold:
            used.add(best_j)
            tp += 1
    prec = tp / len(pred) if pred else 0.0
    rec = tp / len(gold) if gold else 0.0
    f1 = 2 * prec * rec / (prec + rec) if prec + rec else 0.0
    return {"precision": round(prec, 3), "recall": round(rec, 3), "f1": round(f1, 3), "tp": tp,
            "pred": len(pred), "gold": len(gold)}


def _fmt_match(r: dict) -> str:
    lines = [f"总分 {r['overall_score']}", r["summary"], ""]
    for it in r["items"]:
        ev = "；".join(e["excerpt"] for e in it["evidence"] if e["verified"])
        lines.append(f"- [{it['status']}] {it['requirement']}" + (f"（证据：{ev}）" if ev else ""))
    lines += ["", "建议："] + [f"- {s['action']}" for s in r["suggestions"]]
    return "\n".join(lines)


def _fmt_questions(qs: list[dict]) -> str:
    return "\n\n".join(f"{i}. {q['question']}\n   为什么问：{q['why_asked']}\n   要点：{'；'.join(q['answer_points'])}"
                       for i, q in enumerate(qs, 1))


def _fmt_feedback(f: dict) -> str:
    dims = "，".join(f"{d['name']} {d['score']}/5" for d in f["dimensions"])
    return "\n".join([f"总分 {f['overall_score']}（{dims}）", "不足：" + "；".join(f["weaknesses"]),
                      "修改建议："] + [f"- {s['action']}" for s in f["revision_steps"]]
                     + [f"改进提纲：{f['improved_answer_outline']}"])


def run_case(llm: TrackedLLM, settings, case: dict) -> dict:
    lang = detect_language(case["jd"])
    out: dict = {"id": case["id"], "lang": lang, "system": {}, "baseline": {}, "auto": {}}
    t0 = time.perf_counter()
    jd = parse_structured(llm, "jd", case["jd"], lang)
    out["auto"]["requirement_extraction"] = requirement_prf([r["text"] for r in jd["requirements"]],
                                                            case.get("gold_requirements", []))
    match = run_match(llm, settings, case["resume"], jd, lang).model_dump()
    out["system"]["match"] = match
    out["auto"]["grounding_rate"] = match["grounding_rate"]
    out["auto"]["downgraded_items"] = match["counts"]["downgraded"]
    qs = generate_questions(llm, settings, resume_text=case["resume"], jd_structured=jd,
                            match_summary=summarize_for_questions(match), count=5, lang=lang)
    out["system"]["questions"] = [q.model_dump() for q in qs]
    out["auto"]["question_types"] = sorted({q.type for q in qs})
    out["system"]["feedback"] = []
    for a in case.get("answers", []):
        question = {"question": a["question"], "type": a.get("type", "behavioral"), "why_asked": "", "answer_points": []}
        fb = evaluate_answer(llm, settings, question=question, answer=a["answer"], resume_text=case["resume"],
                             jd_structured=jd, lang=lang, previous_score=None).model_dump()
        out["system"]["feedback"].append(fb)
    out["auto"]["feedback_unsupported_numbers"] = sum(len(f["unsupported_numbers"]) for f in out["system"]["feedback"])
    out["auto"]["system_seconds"] = round(time.perf_counter() - t0, 1)

    t0 = time.perf_counter()
    for task in ("match", "questions"):
        text, _ = llm.chat_text(task="baseline", system=None,
                                user=prompts.baseline_user(task, case["resume"], case["jd"], None, None))
        out["baseline"][task] = text
    out["baseline"]["feedback"] = []
    for a in case.get("answers", []):
        text, _ = llm.chat_text(task="baseline", system=None, user=prompts.baseline_user(
            "feedback", case["resume"], case["jd"], a["question"], a["answer"]))
        out["baseline"]["feedback"].append(text)
    out["auto"]["baseline_seconds"] = round(time.perf_counter() - t0, 1)
    return out


def rating_rows(result: dict, rng: random.Random) -> tuple[list[dict], dict]:
    items = [("match", _fmt_match(result["system"]["match"]), result["baseline"]["match"]),
             ("questions", _fmt_questions(result["system"]["questions"]), result["baseline"]["questions"])]
    for i, (fb, bl) in enumerate(zip(result["system"]["feedback"], result["baseline"]["feedback"])):
        items.append((f"feedback#{i}", _fmt_feedback(fb), bl))
    rows, key = [], {}
    for task, sys_text, base_text in items:
        pair = [("system", sys_text), ("baseline", base_text)]
        rng.shuffle(pair)
        dims = DIMENSIONS[task.split("#")[0]]
        for label, (source, text) in zip("AB", pair):
            item_id = f"{result['id']}|{task}|{label}"
            key[item_id] = source
            rows.append({"item_id": item_id, "case": result["id"], "task": task, "label": label, "content": text,
                         **{d: "" for d in ("accuracy", "evidence", "actionability", "relevance", "specificity",
                                            "usefulness")},
                         "applicable_dims": ",".join(dims), "comment": ""})
    return rows, key


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--cases", default="eval/cases")
    ap.add_argument("--out", default=f"eval/runs/{time.strftime('%Y%m%d-%H%M%S')}")
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--no-skills", action="store_true", help="不注入技能指南（消融实验）")
    args = ap.parse_args()

    settings = get_settings()
    if args.no_skills:
        settings.skills_inject = False
    init_db()
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    cases = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(Path(args.cases).glob("*.json"))]
    rng = random.Random(args.seed)
    client = build_client(settings)

    results, sheet, key, autos = [], [], {}, {}
    with Session(bind=engine) as db:
        llm = TrackedLLM(client, db, None, settings)
        for case in cases:
            print(f"== {case['id']}", flush=True)
            r = run_case(llm, settings, case)
            print(json.dumps(r["auto"], ensure_ascii=False))
            results.append(r)
            autos[r["id"]] = r["auto"]
            rows, k = rating_rows(r, rng)
            sheet += rows
            key.update(k)

    with open(out_dir / "results.jsonl", "w", encoding="utf-8") as f:
        for r in results:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    f1s = [a["requirement_extraction"]["f1"] for a in autos.values()]
    summary = {
        "cases": len(results),
        "requirement_extraction_f1_mean": round(sum(f1s) / len(f1s), 3) if f1s else None,
        "grounding_rate_mean": round(sum(a["grounding_rate"] for a in autos.values()) / len(autos), 3) if autos else None,
        "per_case": autos,
        "targets": {"requirement_extraction_f1": 0.85, "grounding_rate": 0.9},
        "skills_inject": settings.skills_inject,
    }
    (out_dir / "auto_metrics.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
    with open(out_dir / "rating_sheet.csv", "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(sheet[0].keys()))
        w.writeheader()
        w.writerows(sheet)
    (out_dir / "rating_key.json").write_text(json.dumps(key, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\n写入 {out_dir}：results.jsonl / auto_metrics.json / rating_sheet.csv（{len(sheet)} 行）/ rating_key.json")
    print(f"要求提取 F1 均值 {summary['requirement_extraction_f1_mean']}，证据核验率均值 {summary['grounding_rate_mean']}")


if __name__ == "__main__":
    main()
