"""
crowd_test.py - does the model work on the OLD crowd (Group A) too?
Needs window_test.py in the same folder.
Run:  python3 crowd_test.py BancABC_2026.csv
"""
import sys
import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.preprocessing import StandardScaler
from sklearn.metrics import roc_auc_score
from window_test import load, snapshot

W = 90
TEST_DAYS = ["2024-06-01", "2025-03-01", "2025-07-01"]   # inside Group A's era
GROUP_B_TRAIN = ["2026-02-01", "2026-05-03"]             # the original practice days

def fit(df, days):
    parts = [snapshot(df, pd.Timestamp(d), W) for d in days]
    X = pd.concat([p[0] for p in parts]); y = pd.concat([p[1] for p in parts])
    sc = StandardScaler().fit(X)
    return sc, LogisticRegression(max_iter=1000).fit(sc.transform(X), y)

def score(sc, m, X, y):
    return roc_auc_score(y, m.predict_proba(sc.transform(X))[:, 1])

if __name__ == "__main__":
    df = load(sys.argv[1])
    print(f"{len(df):,} rows, {df.d.min().date()} to {df.d.max().date()}\n")
    scB, mB = fit(df, GROUP_B_TRAIN)
    for t in TEST_DAYS:
        t0 = pd.Timestamp(t)
        Xte, yte = snapshot(df, t0, W)
        if len(Xte) == 0 or yte.nunique() < 2:
            print(f"{t}: no usable list or only one outcome, skipped"); continue
        train = [(t0 - pd.Timedelta(days=W * i)).date().isoformat() for i in (1, 2)]
        scA, mA = fit(df, train)
        print(f"test {t} | list {len(Xte):>6} | quiet {yte.mean():5.1%} | "
              f"trained on old crowd {score(scA, mA, Xte, yte):.3f} | "
              f"trained on new crowd {score(scB, mB, Xte, yte):.3f} | "
              f"RuleA {roc_auc_score(yte, Xte.recency):.3f} | RuleB {roc_auc_score(yte, Xte.rhythm_ratio):.3f}")
        print(f"        old-crowd practice days: {train}")