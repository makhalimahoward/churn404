"""Churn404 pipeline: BancABC transaction file -> output/queue.csv (one row per customer).

Run:  python pipeline.py [path/to/BancABC_2026.csv] [--settings settings.json] [--out output]
Reads only the columns listed in COLS. Names, emails, phones and national IDs are never loaded.
Real customer IDs never reach queue.csv; only masked IDs do (private/id_map.csv stays local).
"""
import argparse, hashlib, json
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import roc_auc_score
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

HERE = Path(__file__).resolve().parent
COLS = ["Date", "Customer ID", "Transaction ID", "Type", "Amount (USD)", "customer_segment",
        "customer_status", "account_status", "kyc_status", "risk_rating", "products_held",
        "estimated_monthly_income_usd", "Account ID", "account_home_branch_id", "branch_name",
        "account_current_balance", "account_currency", "currency", "units_per_usd_mid_rate", "rate_date",
        "legal_name", "mobile_number"]
BASE = ["recency", "n30", "n60", "n90", "usd90", "trend", "mean_gap", "rhythm_ratio"]
TYPE_ORDER = {"save": 0, "warm": 1, "grow": 2, "leave": 3}
# Product names as BancABC uses them (bancabc.co.zw). Anything not listed keeps the name in the file.
# BancABC's own product names, only for products confirmed on BancABC's published information
# (Fixit Account, FlexiSave, Flexi-Current, Personal Loan, Visa cards, A360 app). Anything else is shown as its
# internal name and should be checked before the demo.
BANC = {"Credit Card": "Visa card", "Debit Card": "Visa card", "Fixed Deposit": "Fixit Account",
        "Savings Account": "FlexiSave Savings Account", "Current Account": "Flexi-Current Account",
        "Personal Loan": "Personal Loan", "Mobile Banking": "A360 app"}
DAY = pd.Timedelta(days=1)


def parse_dates(s):
    d = pd.to_datetime(s, format="%d/%m/%Y", errors="coerce")
    bad = d.isna()
    if bad.any():
        d[bad] = pd.to_datetime(s[bad], dayfirst=True, errors="coerce")
    return d


def to_number(s):
    return pd.to_numeric(s.astype(str).str.replace(",", "", regex=False), errors="coerce")


def home_accounts(df):
    """One row per customer: their largest account by balance (lowest Account ID on a tie).
    That account's branch becomes the customer's home branch, and its currency is their native currency."""
    # account_currency is mislabelled in the file (it disagrees with the rates), so the native currency
    # is the currency the account's transactions are actually in
    acct_ccy = df.groupby("Account ID")["currency"].agg(lambda x: x.mode().iat[0]).rename("native_currency")
    accts = df.drop_duplicates(["Customer ID", "Account ID"])[
        ["Customer ID", "Account ID", "account_home_branch_id", "branch_name", "account_current_balance"]].copy()
    accts = accts.join(acct_ccy, on="Account ID")
    accts["bal"] = to_number(accts["account_current_balance"])
    accts["acct_num"] = pd.to_numeric(accts["Account ID"], errors="coerce")
    top = accts.sort_values(["Customer ID", "bal", "acct_num"], ascending=[True, False, True])
    top = top.drop_duplicates("Customer ID").set_index("Customer ID")
    return top.rename(columns={"account_home_branch_id": "home_branch_id", "branch_name": "home_branch",
                               "bal": "home_balance"})[
        ["home_branch_id", "home_branch", "home_balance", "native_currency"]]


def snapshot(act, T, end, cfg, active_days=90):
    """One row per customer, using only what was known on date T (same logic as model2.py).
    Training keeps customers active in the last 90 days. Scoring reaches back further (alert_max_days)
    so customers already silent for 90 days or more still get a score and a 90-day alert."""
    q = cfg["quiet_days"]
    hist = act[act["d"] <= T]
    gg = hist.groupby("Customer ID")
    f = pd.DataFrame({"last": gg["d"].max(), "first": gg["d"].min(), "n_total": gg.size()})
    for n in (30, 60, 90):
        f[f"n{n}"] = hist[hist["d"] > T - n * DAY].groupby("Customer ID").size()
    f["usd90"] = hist[hist["d"] > T - 90 * DAY].groupby("Customer ID")["Amount (USD)"].sum()
    c0 = ["n30", "n60", "n90", "usd90"]
    f[c0] = f[c0].fillna(0)
    f["recency"] = (T - f["last"]).dt.days
    f["trend"] = f["n30"] - (f["n90"] - f["n30"]) / 2
    f["mean_gap"] = (f["last"] - f["first"]).dt.days / (f["n_total"] - 1).clip(lower=1)
    f["rhythm_ratio"] = f["recency"] / f["mean_gap"].clip(lower=1)
    f = f[f["recency"] < active_days].copy()
    if T + q * DAY <= end:  # outcome window fully inside the file
        fut = set(act[(act["d"] > T) & (act["d"] <= T + q * DAY)]["Customer ID"])
        f["y"] = (~f.index.isin(fut)).astype(float)
    else:
        f["y"] = np.nan
    return f


def product_candidate(r, m, income_cut):
    """One product per customer, first rule that fires.
    Rules 1 to 3 are the concept paper's. Rules 4 and 5 are PROPOSED for staff review and are not validated
    against outcomes. They come last, so they never take a customer from a paper rule.
    income_cut = top-quarter monthly income among customers with income (computed in the pipeline run)."""
    h = r["held"]
    inc = float(r.get("estimated_monthly_income_usd") or 0)
    # Paper rules
    if r["ev_cash"] >= m and not ({"Fixed Deposit", "Savings Account"} & h):
        return "Fixed Deposit", "deposits cash regularly"
    if r["ev_forex"] >= m and "Foreign Currency Account" not in h:
        return "Foreign Currency Account", "buys foreign currency regularly"
    if r["ev_pos"] >= m and "Credit Card" not in h:
        return "Credit Card", "spends steadily by card"
    # Proposed rules (for staff review)
    if r["ev_cash"] >= m and "Fixed Deposit" in h and "Savings Account" not in h:
        return "Savings", "deposits cash regularly and holds a Fixed Deposit but no savings account"
    if inc >= income_cut and "Current Account" in h and "Current (Gold)" not in h:
        return "Current (Gold)", "top-quarter income with a current account, upgrade to Gold"
    return "", ""


def churn_window(p, quiet_days):
    """How soon they are likely to go fully quiet if nothing changes.
    The model gives p = chance of no activity in the next quiet_days. Assuming a steady rate,
    the halfway point is quiet_days x ln2 / -ln(1-p) days."""
    p = min(max(float(p), 0.01), 0.99)
    days = int(round(min(max(quiet_days * np.log(2) / -np.log(1 - p), 7), 365)))
    label = ("within 2 weeks" if days < 15 else "within a month" if days < 32 else
             "in 1 to 3 months" if days < 93 else "in 3 months or more")
    return days, label


def gate_reasons(r):
    why = []
    if r["account_status"] != "Active":
        why.append({"Frozen": "Account is frozen", "Dormant": "Account is dormant"}.get(
            r["account_status"], f"Account is {str(r['account_status']).lower()}"))
    elif r["customer_status"] != "Active":
        why.append("Account is restricted" if r["customer_status"] == "Restricted"
                   else f"Customer is {str(r['customer_status']).lower()}")
    if r["kyc_status"] != "Verified":
        why.append({"Pending": "ID check is pending", "Review Due": "ID review is due"}.get(
            r["kyc_status"], "ID check is not complete"))
    if r["risk_rating"] == "High":
        why.append("Bank risk rating is High")
    return "; ".join(why)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("data", nargs="?")
    ap.add_argument("--settings", default=str(HERE / "settings.json"))
    ap.add_argument("--out", default=str(HERE / "output"))
    ap.add_argument("--asof", default=None, help="rebuild the list for this date (YYYY-MM-DD) instead of the settings date")
    a = ap.parse_args()
    with open(a.settings) as fh:
        cfg = json.load(fh)
    if a.asof:
        cfg["asof"] = a.asof
    # Data file: command-line argument first, then the file next to this script, then the settings path
    if a.data:
        path = Path(a.data)
    elif (HERE / "BancABC_2026.csv").exists():
        path = HERE / "BancABC_2026.csv"
    else:
        path = Path.home() / cfg.get("default_data_path", "BancABC_2026.csv")
    if not path.exists():
        raise SystemExit(f"Data file not found: {path}\nPass it explicitly: python3 pipeline.py path/to/BancABC_2026.csv")
    print(f"Reading {path}")
    out = Path(a.out); (out / "private").mkdir(parents=True, exist_ok=True)

    # ---- 1. load and data health ----
    df = pd.read_csv(path, usecols=COLS, low_memory=False, dtype={"mobile_number": str})
    df["d"] = parse_dates(df["Date"])
    health = {
        "file": path.name, "rows": int(len(df)), "customers": int(df["Customer ID"].nunique()),
        "date_min": str(df["d"].min().date()), "date_max": str(df["d"].max().date()),
        "unparseable_dates": int(df["d"].isna().sum()),
        "duplicate_transaction_ids": int(df["Transaction ID"].duplicated().sum()),
        "fully_duplicate_rows": int(df.duplicated().sum()),
        "blank_cells_pct": {c: round(float(df[c].isna().mean() * 100), 1) for c in COLS},
        "service_fee_rows_excluded": int((df["Type"] == "SERVICE FEE").sum()),
    }
    df = df.dropna(subset=["d"])
    end = df["d"].max()
    act = df[df["Type"] != "SERVICE FEE"]
    health["rows_used_as_customer_activity"] = int(len(act))
    cust = df.drop_duplicates("Customer ID").set_index("Customer ID")[
        ["customer_segment", "customer_status", "account_status", "kyc_status", "risk_rating",
         "products_held", "estimated_monthly_income_usd"]]
    cust = cust.join(home_accounts(df))
    cust = cust.join(df.drop_duplicates("Customer ID").set_index("Customer ID")[["legal_name", "mobile_number"]])
    # the usable rate per currency: the latest mid rate in the file, one value per currency
    rates = df.sort_values("rate_date").groupby("currency")["units_per_usd_mid_rate"].last()
    rates["USD"] = 1.0
    health["rates_used"] = {k: float(v) for k, v in rates.items()}
    health["currency_label_mismatch_pct"] = round(float((df["currency"] != df["account_currency"]).mean() * 100), 1)

    # ---- 2. train on earlier dates, score the as-of date ----
    T = pd.Timestamp(cfg["asof"])
    train = pd.concat([snapshot(act, pd.Timestamp(t), end, cfg) for t in cfg["train_dates"]])
    train = train.dropna(subset=["y"])
    lr = make_pipeline(StandardScaler(), LogisticRegression(max_iter=1000)).fit(train[BASE], train["y"])
    t = snapshot(act, T, end, cfg, cfg.get("alert_max_days", cfg["quiet_days"])).join(cust)

    # Revenue is an ESTIMATE. Margin and fee come from settings.json (revenue block) and are not bank figures.
    rv = cfg.get("revenue", {})
    margin = float(rv.get("margin_pct", 2.0)) / 100
    fee = float(rv.get("monthly_fee_usd", 1.0))
    t["balance_usd"] = t["home_balance"] / rates.reindex(t["native_currency"]).to_numpy()
    n_products = t["products_held"].fillna("").astype(str).str.split(r"[|,;]").apply(
        lambda L: sum(1 for x in L if x.strip()))
    t["products_n"] = n_products
    t["est_annual_revenue_usd"] = (t["balance_usd"] * margin + n_products * fee * 12).round(2)
    t["score"] = lr.predict_proba(t[BASE])[:, 1]
    auc = None
    core = t[t["recency"] < 90]   # AUC on the same customers as before, so it stays comparable
    if core["y"].notna().all() and core["y"].nunique() == 2:
        auc = float(roc_auc_score(core["y"], core["score"]))

    # ---- 3. risk band (rank based) and confidence ----
    order = t.sort_values(["score", "rhythm_ratio"], ascending=False).index
    pos = pd.Series(np.arange(len(order)) / len(order), index=order)
    t["band_pos"] = pos
    hi, md = cfg["bands"]["high"], cfg["bands"]["medium"]
    # use t["band_pos"] (aligned to t by customer), not the sorted series pos, or bands get shuffled against scores
    t["risk_band"] = np.where(t["band_pos"] < hi, "High", np.where(t["band_pos"] < hi + md, "Medium", "Low"))
    c = cfg["confidence"]
    t["confidence"] = np.select(
        [t["n_total"] < c["not_enough_evidence_below"], t["n_total"] < c["medium_from"],
         t["n_total"] < c["high_from"]], ["Not enough evidence", "Low", "Medium"], "High")

    # ---- 4. value score (0-100, percentile based) ----
    w = cfg["value"]["weights"]
    t["held"] = t["products_held"].fillna("").apply(lambda s: {x.strip() for x in s.split("|") if x.strip()})
    pct = lambda s: s.rank(pct=True) * 100
    t["pct_income"] = pct(t["estimated_monthly_income_usd"])
    t["pct_usd"] = pct(t["usd90"])
    t["pct_products"] = pct(t["held"].apply(len))
    t["value_score"] = (w["income"] * t["pct_income"] + w["usd90"] * t["pct_usd"]
                        + w["products"] * t["pct_products"]).round().astype(int)
    hv = t["value_score"] >= cfg["value"]["high_threshold"]

    # ---- 5. product gaps and eligibility gates ----
    win = cfg["product_window_days"]
    recent = act[(act["d"] > T - win * DAY) & (act["d"] <= T)]
    bc = recent.groupby(["Customer ID", "Type"]).size().unstack(fill_value=0)
    for col, name in (("FOREX_PURCHASE", "ev_forex"), ("CASH_DEPOSIT", "ev_cash"), ("POS_PURCHASE", "ev_pos")):
        t[name] = bc[col].reindex(t.index).fillna(0) if col in bc else 0
    _inc = t["estimated_monthly_income_usd"].astype(float)
    income_cut = float(_inc[_inc > 0].quantile(0.75)) if (_inc > 0).any() else float("inf")
    cand = t.apply(lambda r: product_candidate(r, cfg["product_min_events"], income_cut), axis=1)
    t["candidate"] = [x[0] for x in cand]; t["why_product"] = [x[1] for x in cand]
    print("\nProduct candidates before gating (per rule):\n" + t["candidate"].value_counts().to_string())
    t["blocked_reason"] = t.apply(gate_reasons, axis=1)
    t["eligible"] = t["blocked_reason"] == ""

    # ---- 6. four types and actions ----
    at_risk = t["risk_band"].isin(cfg["at_risk_bands"])
    has_cand = t["candidate"] != ""
    t["type"] = np.select([at_risk & hv, at_risk & ~hv, ~at_risk & hv & has_cand],
                          ["save", "warm", "grow"], "leave")
    svc = ~t["eligible"]
    t["action"] = np.select(
        [t["type"] == "leave", svc, t["type"] == "save", t["type"] == "warm"],
        ["No contact", "Service follow-up only", "Call personally", "Send approved text"], "Review one product")
    t["offer_status"] = np.select(
        [t["type"] == "leave", t["type"] == "warm", svc, t["type"] == "save"],
        ["none", "none", "blocked", "after_service"], "allowed")
    t["product_suggestion"] = np.where(t["eligible"] & t["type"].isin(["save", "grow"]), t["candidate"], "")
    t["blocked_offer"] = np.where(svc & has_cand & (t["type"] != "leave"), t["candidate"], "")

    # ---- 7. plain-language reasons (top model signals for each customer) ----
    sc, clf = lr.named_steps["standardscaler"], lr.named_steps["logisticregression"]
    contrib = ((t[BASE] - sc.mean_) / sc.scale_) * clf.coef_[0]
    t["drivers"] = [[k for k in row.drop("usd90").nlargest(2).index if row[k] > 0] for _, row in contrib.iterrows()]

    def tx(n): return f"{int(n)} transaction" + ("" if int(n) == 1 else "s")
    def phrase(k, r):
        return {
            "recency": f"{int(r['recency'])} days since their last transaction",
            "n30": f"{tx(r['n30'])} in the last 30 days",
            "n60": f"{tx(r['n60'])} in the last 60 days",
            "n90": f"{tx(r['n90'])} in the last 90 days",
            "usd90": f"USD {r['usd90']:,.0f} moved in the last 90 days",
            "trend": f"activity is falling ({int(r['n30'])} in the last 30 days, {int(r['n90'] - r['n30'])} in the 60 days before)",
            "mean_gap": f"a usual gap of {r['mean_gap']:.0f} days between transactions",
            "rhythm_ratio": f"silence is {r['rhythm_ratio']:.2f} times their usual gap",
        }[k]

    def reasons(r):
        if r["type"] in ("save", "warm"):
            if r["rhythm_ratio"] >= 1:
                r1 = (f"Churn risk: {r['risk_band']} band. Silent {int(r['recency'])} days against a usual gap of "
                      f"{r['mean_gap']:.0f} days (ratio {r['rhythm_ratio']:.2f}).")
            else:
                r1 = (f"Churn risk: {r['risk_band']} band, but not quiet by their own rhythm yet: silent "
                      f"{int(r['recency'])} days against a usual gap of {r['mean_gap']:.0f}. The model flagged "
                      "them on their recent pattern, so this is a weak signal.")
            if r["drivers"]:
                r1 += " Main signals in the model: " + "; ".join(phrase(k, r) for k in r["drivers"]) + "."
            r2 = ("High value, so a personal call is worth the time." if r["type"] == "save"
                  else "Lower value, so a short text is enough.")
        elif r["type"] == "grow":
            r1 = f"Active and on their normal rhythm. They {r['why_product']} but have no {BANC.get(r['candidate'], r['candidate'])}."
            r2 = "High value, so one product conversation is worth the time."
        else:
            r1 = "Active and on their normal rhythm."
            r2 = ("No product gap found, so there is nothing to offer." if r["value_score"] >= cfg["value"]["high_threshold"]
                  else "Lower value, so contact would cost more than it earns.")
        return pd.Series([r1, r2])
    t[["reason_1", "reason_2"]] = t.apply(reasons, axis=1)

    # ---- 7b. silent alerts, how soon they may leave, revenue a month ----
    # Alert thresholds are the IT Administrator's quiet thresholds (runtime.json), 30/60/90 by default
    rt_path = out / "runtime.json"
    q1, q2, q3 = (json.load(open(rt_path)).get("quiet_days") if rt_path.exists() else None) or [30, 60, 90]
    t["alert"] = np.select([t["recency"] >= q3, t["recency"] >= q2, t["recency"] >= q1],
                           [str(q3), str(q2), str(q1)], "")
    win = t["score"].apply(lambda p: churn_window(p, cfg["quiet_days"]))
    risky = t["type"].isin(["save", "warm"])
    t["churn_days"] = np.where(risky, [w[0] for w in win], 0)
    t["churn_window"] = np.where(risky, [w[1] for w in win], "")
    t["revenue_pm_usd"] = (t["est_annual_revenue_usd"] / 12).round(2)
    banc = lambda name: BANC.get(name, name)

    # ---- 8. masked ids, ordering, daily list ----
    t["masked_id"] = [hashlib.sha256((str(i) + cfg["salt"]).encode()).hexdigest()[:cfg["mask_len"]] for i in t.index]
    assert t["masked_id"].is_unique, "masked id collision: raise mask_len in settings.json"
    t["type_ord"] = t["type"].map(TYPE_ORDER)
    t["weak"] = ((t["rhythm_ratio"] < 1) & t["type"].isin(["save", "warm"])).astype(int)
    t = t.sort_values(["type_ord", "weak", "value_score", "rhythm_ratio"], ascending=[True, True, False, False])
    t["rank"] = np.arange(1, len(t) + 1)
    t["in_daily_list"] = (t["type"] != "leave") & (t["rank"] <= cfg["daily_limit"])

    q = pd.DataFrame({
        "rank": t["rank"], "masked_id": t["masked_id"], "segment": t["customer_segment"], "type": t["type"],
        "action": t["action"], "risk_band": t["risk_band"], "score": t["score"].round(4),
        "confidence": t["confidence"],
        "signal": np.where(~t["type"].isin(["save", "warm"]), "", np.where(t["rhythm_ratio"] >= 1, "Strong", "Weak")),
        "value_score": t["value_score"],
        "days_quiet": t["recency"].astype(int), "usual_gap_days": t["mean_gap"].round(1),
        "rhythm_ratio": t["rhythm_ratio"].round(2), "txns_30d": t["n30"].astype(int), "txns_90d": t["n90"].astype(int),
        "history_txns": t["n_total"].astype(int), "last_txn_date": t["last"].dt.date,
        "customer_status": t["customer_status"], "kyc_status": t["kyc_status"], "risk_rating": t["risk_rating"],
        "eligible": t["eligible"], "blocked_reason": t["blocked_reason"], "offer_status": t["offer_status"],
        "product_suggestion": t["product_suggestion"], "blocked_offer": t["blocked_offer"],
        "reason_1": t["reason_1"], "reason_2": t["reason_2"], "in_daily_list": t["in_daily_list"],
        "home_branch_id": t["home_branch_id"], "home_branch": t["home_branch"],
        "native_currency": t["native_currency"],
        "balance_usd_est": t["balance_usd"].round(2),
        "est_annual_revenue_usd": t["est_annual_revenue_usd"],
        "revenue_pm_usd": t["revenue_pm_usd"],
        "products": t["held"].apply(lambda h: " | ".join(sorted(banc(x) for x in h))),
        "alert": t["alert"], "churn_days": t["churn_days"], "churn_window": t["churn_window"],
        "went_quiet": t["y"].astype("Int64"),
        "cash_deposits_window": t["ev_cash"].astype(int), "card_spends_window": t["ev_pos"].astype(int),
        "forex_buys_window": t["ev_forex"].astype(int), "why_product": t["why_product"],
        "estimated_monthly_income_usd": t["estimated_monthly_income_usd"].round(0),
    })
    q.to_csv(out / "queue.csv", index=False)

    # ---- 10. model parameters and trace: raw rows -> measures -> model -> gates -> action ----
    sc, clf = lr.named_steps["standardscaler"], lr.named_steps["logisticregression"]
    params = {"features": BASE,
              "mean": dict(zip(BASE, sc.mean_.tolist())), "scale": dict(zip(BASE, sc.scale_.tolist())),
              "coef": dict(zip(BASE, clf.coef_[0].tolist())), "intercept": float(clf.intercept_[0])}
    (out / "model_params.json").write_text(json.dumps(params, indent=2))

    lim = cfg.get("trace_limit", 300)    # per contact type; 0 = write a working for every customer
    top = t if not lim else t.groupby("type", sort=False).head(lim)   # t is already in rank order
    win90 = act[(act["d"] <= T) & (act["d"] > T - 90 * DAY) & act["Customer ID"].isin(top.index)]
    rows_by = {k: g.sort_values("d") for k, g in win90.groupby("Customer ID")}
    hist = act[(act["d"] <= T) & act["Customer ID"].isin(top.index)]
    gaps_by = {k: g.sort_values("d")["d"].diff().dt.days.dropna().astype(int).tolist()
               for k, g in hist.groupby("Customer ID")}
    band_cut = {"high_below": cfg["bands"]["high"], "medium_below": cfg["bands"]["high"] + cfg["bands"]["medium"]}
    vw, vthr = cfg["value"]["weights"], cfg["value"]["high_threshold"]
    gate = lambda ok, text: {"check": text, "pass": bool(ok)}
    trace = {}
    for cid, r in top.iterrows():
        tx_rows = rows_by.get(cid)
        rows = [] if tx_rows is None else [
            {"date": x["d"].strftime("%d %b %Y"), "type": x["Type"], "usd": round(float(x["Amount (USD)"]), 2)}
            for _, x in tx_rows.iterrows()]
        gaps = gaps_by.get(cid, [])
        model = {}
        for f in BASE:
            x = float(r[f])
            z = (x - params["mean"][f]) / params["scale"][f]
            model[f] = {"value": x, "mean": params["mean"][f], "scale": params["scale"][f],
                        "z": z, "coef": params["coef"][f], "contrib": z * params["coef"][f]}
        logit = params["intercept"] + sum(v["contrib"] for v in model.values())
        is_hv = bool(r["value_score"] >= vthr)
        if r["risk_band"] in cfg["at_risk_bands"]:
            branch = (f"At risk ({r['risk_band']} band) and value {int(r['value_score'])} "
                      f"{'at or above' if is_hv else 'below'} {vthr} → {'Save now' if is_hv else 'Keep warm'}")
        elif is_hv and r["candidate"]:
            branch = f"Not at risk, value {int(r['value_score'])} at or above {vthr}, product gap found → Grow"
        else:
            branch = "Not at risk, and no high-value product gap → Leave alone"
        trace[r["masked_id"]] = {
            "asof": cfg["asof"],
            "transactions_90d": rows,
            "measures": {
                "days_since_last": int(r["recency"]), "usual_gap_days": round(float(r["mean_gap"]), 1),
                "rhythm_ratio": round(float(r["rhythm_ratio"]), 2), "txns_30d": int(r["n30"]),
                "txns_60d": int(r["n60"]), "txns_90d": int(r["n90"]), "usd_90d": round(float(r["usd90"]), 2),
                "history_txns": int(r["n_total"]), "model_score": round(float(r["score"]), 4),
                "risk_band": r["risk_band"], "signal": "Weak" if r["weak"] else "Strong"},
            "value": {"score": int(r["value_score"]), "income_usd_pm": int(r["estimated_monthly_income_usd"]),
                      "usd_90d": round(float(r["usd90"]), 2), "products": sorted(r["held"])},
            "gates": [
                gate(r["account_status"] == "Active", f"Account status: {r['account_status']}"),
                gate(r["customer_status"] == "Active", f"Customer status: {r['customer_status']}"),
                gate(r["kyc_status"] == "Verified", f"ID check: {r['kyc_status']}"),
                gate(r["risk_rating"] != "High", f"Bank risk rating: {r['risk_rating']}"),
            ],
            "result": {"type": r["type"], "action": r["action"], "offer_status": r["offer_status"],
                       "blocked_reason": r["blocked_reason"] or "", "product_candidate": r["candidate"] or ""},
            "working": {
                "gaps_days": gaps,
                "mean_gap": float(r["mean_gap"]),
                "median_gap": float(np.median(gaps)) if gaps else None,
                "days_since_last": int(r["recency"]),
                "gap_used": float(max(r["mean_gap"], 1)),
                "ratio": float(r["rhythm_ratio"]),
                "model": model,
                "intercept": params["intercept"],
                "logit": float(logit),
                "sigmoid": float(1 / (1 + np.exp(-logit))),
                "band": {"position": float(r["band_pos"]), **band_cut},
                "value_parts": {"income": {"pct": float(r["pct_income"]), "weight": vw["income"]},
                                "usd": {"pct": float(r["pct_usd"]), "weight": vw["usd90"]},
                                "products": {"pct": float(r["pct_products"]), "weight": vw["products"]}},
                "value_score": int(r["value_score"]), "value_threshold": vthr,
                "branch": branch,
            },
        }
    (out / "trace.json").write_text(json.dumps(trace))
    pd.DataFrame({"masked_id": t["masked_id"], "customer_id": t.index}).to_csv(out / "private" / "id_map.csv", index=False)
    # contact file for the RM reveal: legal name and mobile only. No email, national ID or date of birth.
    pd.DataFrame({"masked_id": t["masked_id"], "legal_name": t["legal_name"],
                  "mobile_number": t["mobile_number"]}).to_csv(out / "private" / "contacts.csv", index=False)

    rev_at_risk = float(t.loc[t["risk_band"].isin(cfg["at_risk_bands"]), "est_annual_revenue_usd"].sum())
    meta = {"asof": cfg["asof"], "label": f"Replay of {cfg['asof']}", "scored_customers": int(len(q)),
            "est_annual_revenue_at_risk_usd": round(rev_at_risk, 0),
            "revenue_note": "ESTIMATE: margin and monthly fee from settings.json, not bank figures",
            "daily_limit": cfg["daily_limit"], "quiet_days": cfg["quiet_days"],
            "replay_roc_auc": None if auc is None else round(auc, 3),
            "train_rows": int(len(train)), "train_dates": cfg["train_dates"]}
    (out / "queue_meta.json").write_text(json.dumps(meta, indent=2))
    (out / "data_health.json").write_text(json.dumps(health, indent=2))

    # ---- 9. summary ----
    print(f"Loaded {health['rows']:,} rows, {health['customers']:,} customers, {health['date_min']} to {health['date_max']}")
    print(f"Scored {len(q):,} customers on {cfg['asof']}; quiet rate {t['y'].mean():.3f}" if auc is not None else f"Scored {len(q):,} customers")
    print("Replay ROC-AUC:", "n/a" if auc is None else f"{auc:.3f}  (paper reports 0.920 on the real file)")
    print("\nTypes:\n" + q["type"].value_counts().reindex(list(TYPE_ORDER)).to_string())
    print(f"\nEligible for an offer: {int(q['eligible'].sum()):,} of {len(q):,}")
    print("Blocked reasons:\n" + q.loc[~q["eligible"], "blocked_reason"].value_counts().head(8).to_string())
    print("\nConfidence:\n" + q["confidence"].value_counts().to_string())
    print("\nProduct suggestions:\n" + q.loc[q["product_suggestion"] != "", "product_suggestion"].value_counts().to_string())
    print(f"\nDaily list ({cfg['daily_limit']}):\n" + q.loc[q["in_daily_list"], "type"].value_counts().to_string())
    print(f"\nWrote {out/'queue.csv'}, trace.json and model_params.json")


if __name__ == "__main__":
    main()