import hashlib
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, roc_auc_score
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

HOME = Path.home()
DEFAULT = HOME / "Downloads/2026_BancABC_Hackathon_DataSet/BancABC_2026"
DEFAULT = DEFAULT / "BancABC_2026.csv"
path = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT

cols = ["Date", "Customer ID", "Type", "Amount (USD)",
        "customer_segment", "customer_status", "kyc_status"]
df = pd.read_csv(path, usecols=cols, low_memory=False)
df["d"] = pd.to_datetime(df["Date"], format="%d/%m/%Y")

out = []


def p(*a):
    s = " ".join(str(x) for x in a)
    print(s)
    out.append(s)


act = df[df["Type"] != "SERVICE FEE"]
CUST_COLS = ["customer_segment", "customer_status", "kyc_status"]
cust = df.drop_duplicates("Customer ID").set_index("Customer ID")[CUST_COLS]


def snapshot(T):
    day = pd.Timedelta(days=1)
    hist = act[act["d"] <= T]
    gg = hist.groupby("Customer ID")
    f = pd.DataFrame({"last": gg["d"].max(),
                      "first": gg["d"].min(),
                      "n_total": gg.size()})
    for n in (30, 60, 90):
        recent = hist[hist["d"] > T - n * day]
        f[f"n{n}"] = recent.groupby("Customer ID").size()
    r90 = hist[hist["d"] > T - 90 * day]
    f["usd90"] = r90.groupby("Customer ID")["Amount (USD)"].sum()
    cols0 = ["n30", "n60", "n90", "usd90"]
    f[cols0] = f[cols0].fillna(0)
    f["recency"] = (T - f["last"]).dt.days
    f["trend"] = f["n30"] - (f["n90"] - f["n30"]) / 2
    span = (f["last"] - f["first"]).dt.days
    f["mean_gap"] = span / (f["n_total"] - 1).clip(lower=1)
    f["rhythm_ratio"] = f["recency"] / f["mean_gap"].clip(lower=1)
    f = f[f["n90"] > 0].copy()
    nxt = act[(act["d"] > T) & (act["d"] <= T + 90 * day)]
    fut = set(nxt["Customer ID"])
    f["y"] = (~f.index.isin(fut)).astype(int)
    return f


base = ["recency", "n30", "n60", "n90", "usd90",
        "trend", "mean_gap", "rhythm_ratio"]
train = pd.concat([snapshot(pd.Timestamp("2026-02-01")),
                   snapshot(pd.Timestamp("2026-05-03"))])
test = snapshot(pd.Timestamp("2026-08-01")).join(cust)

lr = make_pipeline(StandardScaler(), LogisticRegression(max_iter=1000))
lr.fit(train[base], train["y"])
test["score"] = lr.predict_proba(test[base])[:, 1]
y = test["y"].to_numpy()
n = len(y)
p("TEST SNAPSHOT 2026-08-01:", n, "customers, quiet rate",
  round(y.mean(), 3))

scores = {
    "Rule: recency": test["recency"].to_numpy(),
    "Rule: rhythm ratio": test["rhythm_ratio"].to_numpy(),
    "Logistic regression": test["score"].to_numpy(),
}
LOG = "Logistic regression"
rng = np.random.default_rng(42)
B = 300
roc = {k: [] for k in scores}
pr = {k: [] for k in scores}
diff = {"roc_rec": [], "roc_rh": [], "pr_rec": [], "pr_rh": []}
for _ in range(B):
    idx = rng.integers(0, n, n)
    yb = y[idx]
    if yb.min() == yb.max():
        continue
    r = {}
    for k, s in scores.items():
        sb = s[idx]
        r[k] = (roc_auc_score(yb, sb), average_precision_score(yb, sb))
        roc[k].append(r[k][0])
        pr[k].append(r[k][1])
    diff["roc_rec"].append(r[LOG][0] - r["Rule: recency"][0])
    diff["roc_rh"].append(r[LOG][0] - r["Rule: rhythm ratio"][0])
    diff["pr_rec"].append(r[LOG][1] - r["Rule: recency"][1])
    diff["pr_rh"].append(r[LOG][1] - r["Rule: rhythm ratio"][1])


def ci(v):
    lo, hi = np.percentile(v, [2.5, 97.5])
    return f"[{lo:.3f}, {hi:.3f}]"


def line(name, a, b):
    return (f"{name}: ROC-AUC {np.mean(a):+.3f} {ci(a)} | "
            f"PR-AUC {np.mean(b):+.3f} {ci(b)}")


p("\n1. BOOTSTRAP 95% INTERVALS (", len(roc[LOG]), "resamples )")
for k, s in scores.items():
    a = roc_auc_score(y, s)
    b = average_precision_score(y, s)
    p(f"{k}: ROC-AUC {a:.3f} {ci(roc[k])} | "
      f"PR-AUC {b:.3f} {ci(pr[k])}")
p(line("Logistic minus recency", diff["roc_rec"], diff["pr_rec"]))
p(line("Logistic minus rhythm rule", diff["roc_rh"], diff["pr_rh"]))
p("(An interval that excludes 0 means the model reliably beats the rule.)")

p("\n2. CALIBRATION (deciles of predicted score)")
test["bin"] = pd.qcut(test["score"], 10, duplicates="drop")
cal = test.groupby("bin", observed=True).agg(
    customers=("y", "size"),
    mean_predicted=("score", "mean"),
    actual_quiet_rate=("y", "mean")).round(3)
p(cal.to_string())

cut = test["score"].quantile(0.8)
test["flagged"] = (test["score"] >= cut).astype(int)
for col in ("customer_segment", "customer_status"):
    p(f"\n3. FAIRNESS VIEW BY {col} (flagged = top 20% of scores)")
    rows = []
    for g, sub in test.groupby(col):
        if sub["y"].nunique() == 2:
            auc = roc_auc_score(sub["y"], sub["score"])
        else:
            auc = float("nan")
        rows.append({col: g,
                     "customers": len(sub),
                     "quiet_rate": round(sub["y"].mean(), 3),
                     "mean_score": round(sub["score"].mean(), 3),
                     "flag_rate": round(sub["flagged"].mean(), 3),
                     "roc_auc": round(auc, 3)})
    p(pd.DataFrame(rows).to_string(index=False))

p("\n4. ROC-AUC BY HISTORY LENGTH")
rk = test["n_total"].rank(method="first")
test["hist_bucket"] = pd.qcut(rk, 3, labels=["short", "medium", "long"])
for b, sub in test.groupby("hist_bucket", observed=True):
    if sub["y"].nunique() == 2:
        auc = roc_auc_score(sub["y"], sub["score"])
    else:
        auc = float("nan")
    lo = int(sub["n_total"].min())
    hi = int(sub["n_total"].max())
    p(f"{b}: n={len(sub)}, history {lo}-{hi} txns, "
      f"quiet rate {sub['y'].mean():.3f}, ROC-AUC {auc:.3f}")


def mask(cid):
    raw = (str(cid) + "churn404").encode()
    return hashlib.sha256(raw).hexdigest()[:6]


ranked = test.sort_values("score", ascending=False).reset_index()
ranked = ranked.rename(columns={"index": "Customer ID"})
ranked.index = ranked.index + 1
p("\n5. FAILURE CASES (masked IDs; rank = position in score order)")
fa = ranked[ranked["y"] == 0]
p("False alarms (flagged, but stayed active):")
for k in (100, 500, 2000, 5000):
    cnt = int((ranked.head(k)["y"] == 0).sum())
    p(f"  false alarms in the top {k}: {cnt}")
first_fa = int(fa.index[0]) if len(fa) else "none"
p("  rank of the first false alarm:", first_fa)
show = ["Customer ID", "score", "recency", "n30", "n90",
        "mean_gap", "rhythm_ratio", "y"]
names = ["masked_id", "score", "days_since_last", "txns_30d", "txns_90d",
         "usual_gap_days", "rhythm_ratio", "went_quiet"]
if len(fa):
    ex = fa.head(3)[show].copy()
    ex["Customer ID"] = ex["Customer ID"].map(mask)
    ex.columns = names
    p(ex.round(2).to_string())
p("Misses (went quiet, but scored low):")
ms = ranked[ranked["y"] == 1].tail(3)[show].copy()
ms["Customer ID"] = ms["Customer ID"].map(mask)
ms.columns = names
p(ms.round(2).to_string())

Path("model2_output.txt").write_text("\n".join(out))
print("\nSaved model2_output.txt")
