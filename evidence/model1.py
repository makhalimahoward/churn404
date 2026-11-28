import numpy as np
import pandas as pd
from pathlib import Path
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.inspection import permutation_importance
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, roc_auc_score
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

path = Path.home() / "Downloads/2026_BancABC_Hackathon_DataSet/BancABC_2026/BancABC_2026.csv"
df = pd.read_csv(path, usecols=["Date", "Customer ID", "Type", "Amount (USD)", "customer_status"], low_memory=False)
df["d"] = pd.to_datetime(df["Date"], format="%d/%m/%Y")
out = []
def p(*a):
    s = " ".join(str(x) for x in a)
    print(s); out.append(s)

act = df[df["Type"] != "SERVICE FEE"]

g = df.groupby("Customer ID")["d"].agg(first="min", last="max", n="size")
g["gap"] = (g["last"] - g["first"]).dt.days / (g["n"] - 1)
g = g.join(df.drop_duplicates("Customer ID").set_index("Customer ID")["customer_status"])
p("AVG DAYS BETWEEN A CUSTOMER'S TRANSACTIONS BY BANK STATUS (all txn types)")
p(g.groupby("customer_status")["gap"].agg(["median", "mean"]).round(1).to_string())

def snapshot(T):
    hist = act[act["d"] <= T]
    gg = hist.groupby("Customer ID")
    f = pd.DataFrame({"last": gg["d"].max(), "first": gg["d"].min(), "n_total": gg.size()})
    for n in (30, 60, 90):
        f[f"n{n}"] = hist[hist["d"] > T - pd.Timedelta(days=n)].groupby("Customer ID").size()
    f["usd90"] = hist[hist["d"] > T - pd.Timedelta(days=90)].groupby("Customer ID")["Amount (USD)"].sum()
    cols0 = ["n30", "n60", "n90", "usd90"]
    f[cols0] = f[cols0].fillna(0)
    f["recency"] = (T - f["last"]).dt.days
    f["trend"] = f["n30"] - (f["n90"] - f["n30"]) / 2
    f["mean_gap"] = (f["last"] - f["first"]).dt.days / (f["n_total"] - 1).clip(lower=1)
    f["rhythm_ratio"] = f["recency"] / f["mean_gap"].clip(lower=1)
    f = f[f["n90"] > 0].copy()
    fut = set(act[(act["d"] > T) & (act["d"] <= T + pd.Timedelta(days=90))]["Customer ID"])
    f["y"] = (~f.index.isin(fut)).astype(int)
    return f

train = pd.concat([snapshot(pd.Timestamp("2026-02-01")), snapshot(pd.Timestamp("2026-05-03"))])
test = snapshot(pd.Timestamp("2026-08-01"))
p(f"\nTRAIN rows {len(train)} (quiet rate {train['y'].mean():.3f}) | TEST rows {len(test)} (quiet rate {test['y'].mean():.3f})")

base = ["recency", "n30", "n60", "n90", "usd90", "trend", "mean_gap", "rhythm_ratio"]
withcount = base + ["n_total"]
ytr, yte = train["y"], test["y"]

def evaluate(name, score, y):
    score = np.asarray(score); y = np.asarray(y)
    ys = y[np.argsort(-score)]
    s = f"{name}: ROC-AUC {roc_auc_score(y, score):.3f} | PR-AUC {average_precision_score(y, score):.3f}"
    for k in (50, 100, 500, 2000):
        s += f" | P@{k} {ys[:k].mean():.3f}"
    s += f" | lift@10% {ys[:len(ys)//10].mean() / y.mean():.2f}"
    p(s)

p("\nRESULTS ON TEST SNAPSHOT 2026-08-01 (trained only on earlier snapshots)")
evaluate("Rule: recency", test["recency"], yte)
evaluate("Rule: rhythm ratio", test["rhythm_ratio"], yte)
lr = make_pipeline(StandardScaler(), LogisticRegression(max_iter=1000)).fit(train[base], ytr)
evaluate("Logistic regression", lr.predict_proba(test[base])[:, 1], yte)
gb = HistGradientBoostingClassifier(max_iter=200, learning_rate=0.05, random_state=0).fit(train[base], ytr)
evaluate("Gradient boosting", gb.predict_proba(test[base])[:, 1], yte)
gb2 = HistGradientBoostingClassifier(max_iter=200, learning_rate=0.05, random_state=0).fit(train[withcount], ytr)
evaluate("Gradient boosting + total txn count (artefact check)", gb2.predict_proba(test[withcount])[:, 1], yte)

pi = permutation_importance(gb, test[base], yte, scoring="roc_auc", n_repeats=3, random_state=0)
p("\nFEATURE IMPORTANCE (drop in ROC-AUC when shuffled)")
for name, v in sorted(zip(base, pi.importances_mean), key=lambda x: -x[1]):
    p(f"{name}: {v:.4f}")

Path("model1_output.txt").write_text("\n".join(out))
