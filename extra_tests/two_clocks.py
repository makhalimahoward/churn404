"""
two_clocks.py - the fix for the slow (old) crowd, plus a win-back list.
Needs window_test.py in the same folder.
Run:  python3 two_clocks.py BancABC_2026.csv
Nothing leaves your laptop. The CSV it writes uses short hashed IDs, not real ones.
"""
import sys, hashlib
import numpy as np, pandas as pd
from window_test import load

SLOW_GAP = 28      # usual gap in days at or above this = "slow" customer
LOOKBACK = 90      # on the list only if active in the last 90 days
OUTCOME = 90       # quiet = nothing in the next 90 days
OLD_DATES = pd.date_range("2024-01-01", "2025-06-01", freq="MS")   # old crowd's era
NEW_DATES = pd.to_datetime(["2026-06-01", "2026-07-01", "2026-08-01"])  # new crowd's era

def table(df, snap):
    past = df[df.d < snap]
    g = past.groupby("c").d
    t = pd.DataFrame({"last": g.max(), "first": g.min(), "n": g.size()})
    t["silent"] = (snap - t["last"]).dt.days
    t = t[(t.silent <= LOOKBACK) & (t.n >= 5)].copy()
    t["gap"] = ((t["last"] - t["first"]).dt.days / (t.n - 1).clip(lower=1)).clip(lower=1)
    t["ratio"] = t.silent / t.gap
    after = df[(df.d >= snap) & (df.d < snap + pd.Timedelta(days=OUTCOME))]
    t["quiet"] = (~t.index.isin(set(after.c.unique()))).astype(int)
    t["slow"] = t.gap >= SLOW_GAP
    return t

RULES = {
    "One clock: silent 30+ days":        lambda t: t.silent >= 30,
    "One clock: silent 60+ days":        lambda t: t.silent >= 60,
    "Own clock: silent > 1.25x own gap": lambda t: t.ratio > 1.25,
    "Own clock: silent > 1.5x own gap":  lambda t: t.ratio > 1.5,
}

def evaluate(dates, df, who):
    t = pd.concat([table(df, d) for d in dates])
    t = t[t.slow] if who == "slow" else t[~t.slow]
    if len(t) == 0 or t.quiet.sum() == 0:
        print(f"{who}: nothing to test"); return
    print(f"\n{who.upper()} customers | {len(t):,} customer-days | {t.quiet.mean():.0%} went quiet")
    print(f"{'rule':<36}{'flagged':>9}{'wrong alarms':>14}{'stops caught':>14}{'days silent at flag':>21}")
    for name, f in RULES.items():
        flag = f(t); n = int(flag.sum())
        if n == 0:
            print(f"{name:<36}{0:>9}"); continue
        wrong = 1 - t.quiet[flag].mean()
        caught = t.quiet[flag].sum() / t.quiet.sum()
        med = t.silent[flag & (t.quiet == 1)].median()
        print(f"{name:<36}{n:>9,}{wrong:>14.1%}{caught:>14.1%}{med:>21.0f}")

def winback(df):
    snap = df.d.max() + pd.Timedelta(days=1)
    g = df.groupby("c").d
    t = pd.DataFrame({"last": g.max(), "first": g.min(), "n": g.size()})
    t["silent"] = (snap - t["last"]).dt.days
    t = t[(t.silent > LOOKBACK) & (t.n >= 5)].copy()
    t["gap"] = ((t["last"] - t["first"]).dt.days / (t.n - 1).clip(lower=1)).clip(lower=1)
    t["ratio"] = (t.silent / t.gap).round(1)
    t["speed"] = np.where(t.gap >= SLOW_GAP, "slow", "fast")
    t["id"] = [hashlib.sha256(str(c).encode()).hexdigest()[:8] for c in t.index]
    t = t.sort_values("silent")
    print(f"\nWIN-BACK LIST (silent more than {LOOKBACK} days as of {snap.date()}): {len(t):,} customers")
    b = pd.cut(t.silent, [LOOKBACK, 180, 365, 10_000], labels=["91-180 days", "181-365 days", "over 365 days"])
    print(pd.crosstab(b, t.speed).to_string())
    t[["id", "speed", "silent", "gap", "ratio"]].rename(columns={"silent": "days_silent", "gap": "usual_gap"}) \
        .round(1).to_csv("winback_list.csv", index=False)
    print("saved winback_list.csv (hashed IDs, most recently lost first). Keep it on this laptop.")

if __name__ == "__main__":
    df = load(sys.argv[1])
    print(f"{len(df):,} rows, {df.d.min().date()} to {df.d.max().date()}")
    evaluate(OLD_DATES, df, "slow")
    evaluate(NEW_DATES, df, "fast")
    winback(df)
