import csv
import json
import random
import subprocess
import sys
from pathlib import Path

from scripts.eval_score import summarize, weighted_kappa
from scripts.eval_run import requirement_prf


def test_requirement_prf():
    gold = ["熟练使用 SQL", "熟悉 Python 数据分析", "有 A/B 实验经验"]
    pred = ["熟练使用 SQL 进行数据处理", "熟悉 Python 数据分析", "熟悉 Tableau"]
    m = requirement_prf(pred, gold)
    assert m["tp"] == 2 and m["precision"] == round(2 / 3, 3) and m["recall"] == round(2 / 3, 3)


def test_weighted_kappa():
    assert weighted_kappa([1, 2, 3, 4, 5], [1, 2, 3, 4, 5]) == 1.0
    assert weighted_kappa([5, 5, 1, 1], [1, 1, 5, 5]) < 0


def test_eval_pipeline_with_mock(tmp_path):
    root = Path(__file__).resolve().parents[1]
    env = {"CP_LLM_PROVIDER": "mock", "CP_DATABASE_URL": f"sqlite:///{tmp_path}/e.db", "PATH": "/usr/bin:/bin"}
    out = tmp_path / "run"
    r = subprocess.run([sys.executable, "-m", "scripts.eval_run", "--cases", "eval/cases", "--out", str(out)],
                       cwd=root, env=env, capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stderr[-2000:]
    metrics = json.loads((out / "auto_metrics.json").read_text())
    assert metrics["cases"] == 3 and metrics["requirement_extraction_f1_mean"] is not None
    key = json.loads((out / "rating_key.json").read_text())
    rows = list(csv.DictReader(open(out / "rating_sheet.csv", encoding="utf-8-sig")))
    assert len(rows) == len(key) and set(key.values()) == {"system", "baseline"}

    # 模拟两名评分者：系统输出整体打 4–5 分，基线打 2–3 分
    rng = random.Random(0)
    raters = []
    for _ in range(2):
        scores = {}
        for row in rows:
            hi = key[row["item_id"]] == "system"
            for dim in row["applicable_dims"].split(","):
                scores[(row["item_id"], dim)] = rng.choice([4, 5]) if hi else rng.choice([2, 3])
        raters.append(scores)
    s = summarize(key, raters)
    assert s["system_win_rate"] == 1.0
    assert s["by_task"]["match"]["accuracy"]["system"]["share_ge_4"] == 1.0
    assert s["inter_rater_weighted_kappa"] is not None
