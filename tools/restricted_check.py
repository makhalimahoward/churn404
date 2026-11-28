import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import roc_auc_score
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

DEFAULT = Path.home() / "Downloads/2026_BancABC_Hackathon_DataSet/BancABC_2026/BancABC_2026.csv"
path = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT

cols = ["Date", "Customer ID", "Type", "Amount (USD)", "customer_status"]
df = pd.read_csv(path, usecols=cols, low_memory=False)
df["d"] = pd.to_datetime(df["Date"], format="%d/%m/%Y")

out = []


def p(*a):
    s = " ".join(str(x) for x in a)
    print(s)
    out.append(s)


act = df[df["Type"] != "SERVICE FEE"]
status = df.drop_duplicates("Customer ID").set_index("Customer ID")["customer_status"]
DAY = pd.Timedelta(days=1)
BASE = ["recency", "n30", "n60", "n90", "usd90", "trend", "mean_gap", "rhythm_ratio"]


def snapshot(T):
    hist = act[act["d"] <= T]
    gg = hist.groupby("Customer ID")
    f = pd.DataFrame({"last": gg["d"].max(), "first": gg["d"].min(), "n_total": gg.size()})
    for n in (30, 60, 90):
        f[f"n{n}"] = hist[hist["d"] > T - n * DAY].groupby("Customer ID").size()
    f["usd90"] = hist[hist["d"] > T - 90 * DAY].groupby("Customer ID")["Amount (USD)"].sum()
    z = ["n30", "n60", "n90", "usd90"]
    f[z] = f[z].fillna(0)
    f["recency"] = (T - f["last"]).dt.days
    f["trend"] = f["n30"] - (f["n90"] - f["n30"]) / 2
    span = (f["last"] - f["first"]).dt.days
    f["mean_gap"] = span / (f["n_total"] - 1).clip(lower=1)
    f["rhythm_ratio"] = f["recency"] / f["mean_gap"].clip(lower=1)
    f = f[f["n90"] > 0].copy()
    nxt = act[(act["d"] > T) & (act["d"] <= T + 90 * DAY)]
    f["y"] = (~f.index.isin(set(nxt["Customer ID"]))).astype(int)
    f["status"] = status.reindex(f.index)
    return f


def z_test(k1, n1, k2, n2):
    p1, p2 = k1 / n1, k2 / n2
    pool = (k1 + k2) / (n1 + n2)
    se = math.sqrt(pool * (1 - pool) * (1 / n1 + 1 / n2))
    z = (p1 - p2) / se if se > 0 else float("nan")
    pv = math.erfc(abs(z) / math.sqrt(2)) if se > 0 else float("nan")
    return p1 - p2, z, pv


train = pd.concat([snapshot(pd.Timestamp("2026-02-01")), snapshot(pd.Timestamp("2026-05-03"))])
test = snapshot(pd.Timestamp("2026-08-01"))
test = test[test["status"].isin(["Active", "Restricted"])].copy()

lr = make_pipeline(StandardScaler(), LogisticRegression(max_iter=1000))
lr.fit(train[BASE], train["y"])
test["score"] = lr.predict_proba(test[BASE])[:, 1]
cut = test["score"].quantile(0.8)
test["flagged"] = (test["score"] >= cut).astype(int)
A = test[test["status"] == "Active"]
R = test[test["status"] == "Restricted"]

p("RESTRICTED vs ACTIVE CHECK (test date 2026-08-01, same model and flag rule as model2.py)")
p(f"Active: {len(A)} customers | Restricted: {len(R)} customers | flag cut-off score: {cut:.4f}")

p("\n1. IS THE GAP REAL OR CHANCE? (flagged = top 20% of scores)")
d, z, pv = z_test(int(R["flagged"].sum()), len(R), int(A["flagged"].sum()), len(A))
p(f"flag rate: Restricted {R['flagged'].mean():.3f} | Active {A['flagged'].mean():.3f} | "
  f"difference {d:+.3f} | z = {z:.1f} | p = {pv:.2g}")
d, z, pv = z_test(int(R["y"].sum()), len(R), int(A["y"].sum()), len(A))
p(f"quiet rate: Restricted {R['y'].mean():.3f} | Active {A['y'].mean():.3f} | "
  f"difference {d:+.3f} | z = {z:.1f} | p = {pv:.2g}")
p("(p below 0.05 means the difference is very unlikely to be chance.)")

p("\n2. AVERAGE MEASURES BY GROUP (what the model actually sees)")
p(test.groupby("status")[BASE + ["n_total", "y", "score"]].mean().round(3).T.to_string())
p("\nMEDIANS")
p(test.groupby("status")[BASE + ["n_total"]].median().round(3).T.to_string())

p("\n3. WHICH MEASURES EXPLAIN THE SCORE GAP?")
p("contribution = model weight x (Restricted average - Active average), on standardised measures.")
p("A negative number pulls Restricted scores down; the biggest numbers explain the gap.")
sc = lr.named_steps["standardscaler"]
clf = lr.named_steps["logisticregression"]
Z = pd.DataFrame(sc.transform(test[BASE]), index=test.index, columns=BASE)
diff = Z[test["status"] == "Restricted"].mean() - Z[test["status"] == "Active"].mean()
contrib = (clf.coef_[0] * diff).rename("contribution")
tab = pd.DataFrame({"weight": clf.coef_[0], "std_difference": diff, "contribution": contrib}).round(3)
p(tab.sort_values("contribution").to_string())
p(f"total pull on the score (log-odds): {contrib.sum():+.3f}")

p("\n4. FLAG RATE BY GROUP WITHIN HISTORY-LENGTH BANDS (like with like)")
rk = test["n_total"].rank(method="first")
test["band"] = pd.qcut(rk, 3, labels=["short", "medium", "long"])
rows = []
for b, sub in test.groupby("band", observed=True):
    a, r = sub[sub["status"] == "Active"], sub[sub["status"] == "Restricted"]
    rows.append({"history": b, "active_n": len(a), "restricted_n": len(r),
                 "active_flag": round(a["flagged"].mean(), 3), "restricted_flag": round(r["flagged"].mean(), 3),
                 "active_quiet": round(a["y"].mean(), 3), "restricted_quiet": round(r["y"].mean(), 3)})
p(pd.DataFrame(rows).to_string(index=False))
p("(If the two flag rates are close inside each band, the gap comes from different history lengths.)")

p("\n5. RANKING QUALITY BY GROUP")
for name, g in (("Active", A), ("Restricted", R)):
    p(f"{name}: ROC-AUC {roc_auc_score(g['y'], g['score']):.3f}")

p("\n6. SAME CHECK ON EARLIER DATES (model was trained on these, so treat as a rough look)")
rows = []
for T in ("2026-02-01", "2026-05-03"):
    s = snapshot(pd.Timestamp(T))
    s = s[s["status"].isin(["Active", "Restricted"])].copy()
    s["score"] = lr.predict_proba(s[BASE])[:, 1]
    s["flagged"] = (s["score"] >= s["score"].quantile(0.8)).astype(int)
    g = s.groupby("status")
    rows.append({"date": T,
                 "active_flag": round(g["flagged"].mean()["Active"], 3),
                 "restricted_flag": round(g["flagged"].mean()["Restricted"], 3),
                 "active_quiet": round(g["y"].mean()["Active"], 3),
                 "restricted_quiet": round(g["y"].mean()["Restricted"], 3)})
p(pd.DataFrame(rows).to_string(index=False))

Path("restricted_check_output.txt").write_text("\n".join(out))
print("\nSaved restricted_check_output.txt")
