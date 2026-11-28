"""Churn404 overlap check: are the same customers in both the training and the test data?

Run:  python overlap.py [path/to/BancABC_2026.csv] [--settings settings.json] [--out output]
Prints counts only, never customer IDs. Writes output/overlap.json.

Two questions:
1. How many replay (test) customers also appear in the training snapshots?
2. If the model is retrained with those shared customers removed, does the ROC-AUC change?
"""
import argparse, json
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import roc_auc_score
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from pipeline import BASE, COLS, parse_dates, snapshot

HERE = Path(__file__).resolve().parent


def fit_score(train, test):
    m = make_pipeline(StandardScaler(), LogisticRegression(max_iter=1000))
    m.fit(train[BASE], train["y"])
    return m.predict_proba(test[BASE])[:, 1]


def safe_auc(y, s):
    return round(float(roc_auc_score(y, s)), 3) if len(set(y)) == 2 else None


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
    test = snapshot(act, T, end, cfg)
    if test["y"].isna().any():
        raise SystemExit("The file ends before the 90-day outcome window closes. Use the full BancABC file.")
    y = test["y"].to_numpy().astype(int)

    shared = set(train.index) & set(test.index)
    in_test = np.array([cid in shared for cid in test.index])

    s_full = fit_score(train, test)
    train_clean = train[~train.index.isin(shared)]
    s_clean = fit_score(train_clean, test)

    result = {
        "test_customers": int(len(test)),
        "test_customers_also_in_training": int(in_test.sum()),
        "share_also_in_training_pct": round(100 * float(in_test.mean()), 1),
        "training_rows": int(len(train)),
        "training_rows_removed_in_control": int(len(train) - len(train_clean)),
        "roc_auc_full_model": safe_auc(y, s_full),
        "roc_auc_control_no_shared_customers": safe_auc(y, s_clean),
        "roc_auc_shared_customers_only": safe_auc(y[in_test], s_full[in_test]),
        "roc_auc_new_customers_only": safe_auc(y[~in_test], s_full[~in_test]),
        "quiet_rate_shared_pct": round(100 * float(y[in_test].mean()), 1) if in_test.any() else None,
        "quiet_rate_new_pct": round(100 * float(y[~in_test].mean()), 1) if (~in_test).any() else None,
    }
    out.mkdir(parents=True, exist_ok=True)
    (out / "overlap.json").write_text(json.dumps(result, indent=2))

    print(f"Test customers: {result['test_customers']:,}")
    print(f"Also in training: {result['test_customers_also_in_training']:,} ({result['share_also_in_training_pct']}%)")
    print(f"Training rows removed in control: {result['training_rows_removed_in_control']:,}")
    print(f"ROC-AUC, full model: {result['roc_auc_full_model']}")
    print(f"ROC-AUC, control (no shared customers in training): {result['roc_auc_control_no_shared_customers']}")
    print(f"ROC-AUC, shared customers only: {result['roc_auc_shared_customers_only']}")
    print(f"ROC-AUC, new customers only: {result['roc_auc_new_customers_only']}")
    print(f"Quiet rate, shared: {result['quiet_rate_shared_pct']}% | new: {result['quiet_rate_new_pct']}%")
    print(f"Wrote {out / 'overlap.json'}")


if __name__ == "__main__":
    main()
