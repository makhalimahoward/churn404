"""
window_test.py - does the 60 / 90 / 120-day window change the score?
Run:  python3 window_test.py BancABC_2026.csv
Standalone re-implementation (not your pipeline.py), so compare the
*pattern across windows*, not the exact 0.920.
"""
import sys
import numpy as np, pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.preprocessing import StandardScaler
from sklearn.metrics import roc_auc_score

# ---- settings (edit if your column names differ) ----
DATE, CUST, TYPE = "Date", "Customer ID", "Type"
FEE_WORD = "fee"                      # rows whose Type contains this are bank fees -> ignored
TEST_DAY = pd.Timestamp("2026-07-01") # fixed so 120 days of outcome still fits before 30 Oct
WINDOWS = [60, 90, 120]
N_TRAIN_DAYS = 2                      # training photos at TEST_DAY - W, TEST_DAY - 2W
# -----------------------------------------------------

def parse_dates(s):
    a = pd.to_datetime(s, errors="coerce")
    if a.isna().mean() > 0.05:                      # maybe day/month/year
        b = pd.to_datetime(s, errors="coerce", dayfirst=True)
        if b.isna().sum() < a.isna().sum():
            a = b
    return a

def load(path):
    head = pd.read_csv(path, nrows=0).columns.tolist()
    for col in (DATE, CUST, TYPE):
        if col not in head:
            sys.exit(f"Column '{col}' not found. Columns in file start with: {head[:15]}\n"
                     f"Edit DATE / CUST / TYPE at the top of this script.")
    df = pd.read_csv(path, usecols=[DATE, CUST, TYPE])
    df[DATE] = parse_dates(df[DATE])
    bad = int(df[DATE].isna().sum())
    print(f"unreadable dates: {bad:,}")
    df = df.dropna(subset=[DATE])
    df = df[~df[TYPE].astype(str).str.lower().str.contains(FEE_WORD)]
    return df[[CUST, DATE]].rename(columns={CUST: "c", DATE: "d"})

def snapshot(df, snap, W):
    """Features from before `snap` (lookback W) + quiet label from W days after."""
    past = df[df.d < snap]
    g = past.groupby("c").d
    feat = pd.DataFrame({"last": g.max(), "first": g.min(), "n_all": g.size()})
    feat["recency"] = (snap - feat["last"]).dt.days
    p = past.assign(age=(snap - past.d).dt.days)
    for k in (30, 60, W):
        feat[f"n{k}"] = p[p.age <= k].groupby("c").size()
    feat = feat.fillna(0)
    feat = feat[feat.recency <= W].copy()          # on the list: active in last W days
    third = max(W // 3, 1)
    recent = p[p.age <= third].groupby("c").size().reindex(feat.index).fillna(0)
    earlier = p[(p.age > third) & (p.age <= W)].groupby("c").size().reindex(feat.index).fillna(0)
    feat["trend"] = recent / third - earlier / max(W - third, 1)
    span = (feat["last"] - feat["first"]).dt.days
    feat["mean_gap"] = np.where(feat.n_all > 1, span / (feat.n_all - 1).clip(lower=1), W)
    feat["mean_gap"] = feat["mean_gap"].clip(lower=1)
    feat["rhythm_ratio"] = feat.recency / feat.mean_gap
    after = df[(df.d >= snap) & (df.d < snap + pd.Timedelta(days=W))]
    feat["quiet"] = (~feat.index.isin(set(after.c.unique()))).astype(int)
    X = feat[["recency", "n30", "n60", f"n{W}", "trend", "mean_gap", "rhythm_ratio"]].copy()
    X.columns = ["recency", "n30", "n60", "nW", "trend", "mean_gap", "rhythm_ratio"]
    return X, feat["quiet"]

def run(df, W):
    end = df.d.max()
    if TEST_DAY + pd.Timedelta(days=W) > end + pd.Timedelta(days=1):
        print(f"W={W}: not enough data after test day, skipped"); return
    train = [TEST_DAY - pd.Timedelta(days=W * i) for i in range(1, N_TRAIN_DAYS + 1)]
    parts = [snapshot(df, s, W) for s in train]
    Xtr = pd.concat([p[0] for p in parts]); ytr = pd.concat([p[1] for p in parts])
    Xte, yte = snapshot(df, TEST_DAY, W)
    if yte.nunique() < 2 or ytr.nunique() < 2:
        print(f"W={W}: only one outcome class, cannot score"); return
    sc = StandardScaler().fit(Xtr)
    m = LogisticRegression(max_iter=1000).fit(sc.transform(Xtr), ytr)
    auc = roc_auc_score(yte, m.predict_proba(sc.transform(Xte))[:, 1])
    ruleA = roc_auc_score(yte, Xte.recency)
    ruleB = roc_auc_score(yte, Xte.rhythm_ratio)
    print(f"W={W:>3} | test list {len(Xte):>6} | quiet {yte.mean():5.1%} | "
          f"train rows {len(Xtr):>6} | Nudge-like {auc:.3f} | RuleA {ruleA:.3f} | RuleB {ruleB:.3f}")
    print(f"        training photos: {[d.date().isoformat() for d in train]}")

if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit("Usage: python3 window_test.py BancABC_2026.csv")
    df = load(sys.argv[1])
    print(f"{len(df):,} rows, {df.d.min().date()} to {df.d.max().date()}, test day {TEST_DAY.date()}\n")
    for W in WINDOWS:
        run(df, W)