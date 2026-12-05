"""汇总盲评结果并揭盲：两名评分者各填一份 rating_sheet.csv，计算各系统得分、≥4 分占比、胜率与评分者一致性。

用法：
    python -m scripts.eval_score --key eval/runs/X/rating_key.json rater1.csv rater2.csv [--out summary.json]

一致性用二次加权 Cohen's kappa（适合 1–5 有序评分）；分差 ≥2 的条目列为"需讨论"，对应计划书中
"两名评审独立打分、分歧讨论解决"的流程。
"""

import argparse
import csv
import json
from collections import defaultdict
from statistics import mean

SCORE_COLS = ["accuracy", "evidence", "actionability", "relevance", "specificity", "usefulness"]


def load(path: str) -> dict[tuple[str, str], int]:
    scores = {}
    with open(path, encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            for col in SCORE_COLS:
                v = (row.get(col) or "").strip()
                if v:
                    scores[(row["item_id"], col)] = int(float(v))
    return scores


def weighted_kappa(a: list[int], b: list[int], k: int = 5) -> float | None:
    if len(a) < 2:
        return None
    n = len(a)
    obs = [[0.0] * k for _ in range(k)]
    for x, y in zip(a, b):
        obs[x - 1][y - 1] += 1
    ra = [sum(obs[i]) for i in range(k)]
    cb = [sum(obs[i][j] for i in range(k)) for j in range(k)]
    num = den = 0.0
    for i in range(k):
        for j in range(k):
            w = ((i - j) ** 2) / ((k - 1) ** 2)
            num += w * obs[i][j]
            den += w * ra[i] * cb[j] / n
    return round(1 - num / den, 3) if den else 1.0


def summarize(key: dict[str, str], raters: list[dict]) -> dict:
    merged: dict[tuple[str, str], list[int]] = defaultdict(list)
    for r in raters:
        for k, v in r.items():
            merged[k].append(v)

    by_sys_task_dim: dict[tuple[str, str, str], list[float]] = defaultdict(list)
    item_means: dict[str, list[float]] = defaultdict(list)
    for (item, dim), vals in merged.items():
        src = key[item]
        task = item.split("|")[1].split("#")[0]
        by_sys_task_dim[(src, task, dim)].append(mean(vals))
        item_means[item].append(mean(vals))

    table: dict = defaultdict(lambda: defaultdict(dict))
    for (src, task, dim), vals in sorted(by_sys_task_dim.items()):
        table[task][dim][src] = {"mean": round(mean(vals), 2), "share_ge_4": round(sum(v >= 4 for v in vals) / len(vals), 3),
                                 "n": len(vals)}

    # 胜率：同一 case×task 下 A/B 两份输出的平均分比较
    pairs: dict[str, dict[str, float]] = defaultdict(dict)
    for item, vals in item_means.items():
        case, task, _ = item.split("|")
        pairs[f"{case}|{task}"][key[item]] = mean(vals)
    wins = ties = total = 0
    for p in pairs.values():
        if len(p) == 2:
            total += 1
            if p["system"] > p["baseline"]:
                wins += 1
            elif p["system"] == p["baseline"]:
                ties += 1

    agreement = None
    disputes = []
    if len(raters) >= 2:
        common = sorted(set(raters[0]) & set(raters[1]))
        agreement = weighted_kappa([raters[0][k] for k in common], [raters[1][k] for k in common])
        disputes = [{"item_id": k[0], "dimension": k[1], "scores": [raters[0][k], raters[1][k]]}
                    for k in common if abs(raters[0][k] - raters[1][k]) >= 2]

    return {"by_task": table, "system_win_rate": round(wins / total, 3) if total else None, "ties": ties,
            "pairs": total, "inter_rater_weighted_kappa": agreement, "disputes": disputes}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--key", required=True)
    ap.add_argument("--out")
    ap.add_argument("sheets", nargs="+")
    args = ap.parse_args()
    key = json.loads(open(args.key, encoding="utf-8").read())
    result = summarize(key, [load(p) for p in args.sheets])
    text = json.dumps(result, ensure_ascii=False, indent=1)
    if args.out:
        open(args.out, "w", encoding="utf-8").write(text)
    print(text)


if __name__ == "__main__":
    main()
