"""Churn404 model check: rules vs logistic regression vs gradient boosting on the replay date.

Run:  python compare.py [path/to/BancABC_2026.csv] [--settings settings.json] [--out output]
Uses the same snapshot code as pipeline.py, so the numbers match the replay. Writes output/comparison.json.
Reads only the columns in COLS. Names, emails, phones and national IDs are never loaded.
"""
import argparse, hashlib, json
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, roc_auc_score
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from pipeline import BASE, COLS, DAY, parse_dates, snapshot

HERE = Path(__file__).resolve().parent
KS = (50, 100, 500, 2000)


def precision_at(y, s, k):
    return float(y[np.argsort(-s)[:k]].mean())


def boot_ci(y, s, reps=200, seed=0):
    rng = np.random.default_rng(seed)
    vals = []
    for _ in range(reps):
        idx = rng.integers(0, len(y), len(y))
        if y[idx].min() != y[idx].max():
            vals.append(roc_auc_score(y[idx], s[idx]))
    lo, hi = np.percentile(vals, [2.5, 97.5])
    return [round(float(lo), 3), round(float(hi), 3)]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("data", nargs="?")
    ap.add_argument("--settings", default=str(HERE / "settings.json"))
    ap.add_argument("--out", default=str(HERE / "output"))
    a = ap.parse_args()
    cfg = json.load(open(a.settings))
    path = Path(a.data) if a.data else Path.home() / cfg["default_data_path"]
    out = Path(a.out)

    df = pd.read_csv(path, usecols=COLS, low_memory=False)
    df["d"] = parse_dates(df["Date"])
    df = df.dropna(subset=["d"])
    end = df["d"].max()
    act = df[df["Type"] != "SERVICE FEE"]
    T = pd.Timestamp(cfg["asof"])

    train = pd.concat([snapshot(act, pd.Timestamp(t), end, cfg) for t in cfg["train_dates"]]).dropna(subset=["y"])
    test_all = snapshot(act, T, end, cfg)
    if test_all["y"].isna().any():
        raise SystemExit("The file ends before the 90-day outcome window closes. Use the full BancABC file.")
    test = test_all
    y = test["y"].to_numpy().astype(int)

    lr = make_pipeline(StandardScaler(), LogisticRegression(max_iter=1000)).fit(train[BASE], train["y"])
    gb = HistGradientBoostingClassifier(max_iter=200, learning_rate=0.05, random_state=0).fit(train[BASE], train["y"])
    scores = {
        "Rule: days since last transaction": test["recency"].to_numpy(float),
        "Rule: rhythm ratio": test["rhythm_ratio"].to_numpy(float),
        "Logistic regression (main model)": lr.predict_proba(test[BASE])[:, 1],
        "Gradient boosting": gb.predict_proba(test[BASE])[:, 1],
    }

    models = []
    for name, s in scores.items():
        base_rate = y.mean()
        top10 = y[np.argsort(-s)[: len(y) // 10]].mean()
        models.append({
            "name": name,
            "roc_auc": round(float(roc_auc_score(y, s)), 3),
            "roc_ci": boot_ci(y, s),
            "pr_auc": round(float(average_precision_score(y, s)), 3),
            "precision_at": {str(k): round(precision_at(y, s, k), 3) for k in KS},
            "lift_top10": round(float(top10 / base_rate), 2),
        })

    # Failure case: the first customer the main model ranks high who stayed active.
    main_s = scores["Logistic regression (main model)"]
    order = np.argsort(-main_s)
    false_pos = [i for i in order if y[i] == 0]
    first_i = int(false_pos[0]) if false_pos else None
    failure = None
    if first_i is not None:
        cid = test.index[first_i]
        rank = int(np.where(order == first_i)[0][0]) + 1
        r = test.iloc[first_i]
        nxt = act[(act["Customer ID"] == cid) & (act["d"] > T) & (act["d"] <= T + cfg["quiet_days"] * DAY)]
        mask = hashlib.sha256((str(cid) + cfg["salt"]).encode()).hexdigest()[: cfg["mask_len"]]
        failure = {
            "masked_id": mask,
            "rank": rank,
            "score": round(float(main_s[first_i]), 4),
            "days_since_last": int(r["recency"]),
            "usual_gap_days": round(float(r["mean_gap"]), 1),
            "rhythm_ratio": round(float(r["rhythm_ratio"]), 2),
            "txns_30d": int(r["n30"]),
            "txns_90d": int(r["n90"]),
            "txns_next_90d": int(len(nxt)),
        }
    false_alarms = {str(k): int((y[order[:k]] == 0).sum()) for k in (100, 500, 2000, 5000)}

    result = {
        "asof": cfg["asof"],
        "test_customers": int(len(y)),
        "quiet_rate": round(float(y.mean()), 3),
        "train_rows": int(len(train)),
        "models": models,
        "false_alarms_in_top": false_alarms,
        "failure_case": failure,
    }
    out.mkdir(parents=True, exist_ok=True)
    (out / "comparison.json").write_text(json.dumps(result, indent=2))
    print(f"Replay {cfg['asof']}: {len(y):,} customers, quiet rate {y.mean():.3f}")
    for m in models:
        print(f"{m['name']}: ROC-AUC {m['roc_auc']} {m['roc_ci']} | PR-AUC {m['pr_auc']}")
    if failure:
        print(f"First false alarm: rank {failure['rank']}, stayed active ({failure['txns_next_90d']} transactions next 90 days)")
    print(f"Wrote {out / 'comparison.json'}")


if __name__ == "__main__":
    main()
