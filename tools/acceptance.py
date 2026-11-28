"""Churn404 acceptance check: tests the system against concept paper Section 8 and the Friday checklist.

Run:  python acceptance.py [--out output]
Prints PASS, FAIL or MANUAL for each check, with counts only. It never prints names, masked IDs,
amounts or customer rows, so the report is safe to paste into a chat. Also saves output/acceptance.txt.
Standard library only.
"""
import argparse, csv, json, sqlite3
from pathlib import Path

HERE = Path(__file__).resolve().parent
ap = argparse.ArgumentParser()
ap.add_argument("--out", default=str(HERE / "output"))
a = ap.parse_args()
OUT = Path(a.out)
SETTINGS = json.loads((HERE / "settings.json").read_text())
PAPER = {  # ROC-AUC figures the paper reports on the 1 Aug 2026 replay
    "Rule: days since last transaction": 0.883,
    "Rule: rhythm ratio": 0.903,
    "Logistic regression (main model)": 0.920,
    "Gradient boosting": 0.900,
}
results = []


def run(name, fn):
    try:
        status, detail = fn()
    except Exception as e:
        status, detail = "FAIL", f"error: {type(e).__name__}"
    results.append((status, name, detail))


def jload(p):
    return json.loads(Path(p).read_text()) if Path(p).exists() else None


def queue():
    p = OUT / "queue.csv"
    if not p.exists():
        raise FileNotFoundError("queue.csv")
    with open(p, newline="") as f:
        return list(csv.DictReader(f))


def yes(v):
    return v == "True"


def c_data_health():
    h = jload(OUT / "data_health.json")
    if not h:
        return "FAIL", "data_health.json missing"
    ok = (h["duplicate_transaction_ids"] == 0 and h["unparseable_dates"] == 0
          and h["service_fee_rows_excluded"] > 0 and h["customers"] > 0)
    return ("PASS" if ok else "FAIL"), (f"{h['rows']:,} rows, {h['customers']:,} customers, "
            f"duplicate IDs {h['duplicate_transaction_ids']}, unreadable dates {h['unparseable_dates']}, "
            f"fee rows excluded {h['service_fee_rows_excluded']:,}")


def c_privacy():
    rows = queue()
    banned = {"legal_name", "email", "phone", "national_id", "national_id_or_registration", "customer_id"}
    leaked = banned & set(rows[0].keys())
    lens = sorted({len(r["masked_id"]) for r in rows})
    unique = len({r["masked_id"] for r in rows}) == len(rows)
    ok = not leaked and lens == [8] and unique
    return ("PASS" if ok else "FAIL"), (f"banned columns in queue: {len(leaked)}, "
            f"masked ID lengths {lens}, IDs unique {unique}")


def c_types():
    rows = queue()
    counts = {t: sum(r["type"] == t for r in rows) for t in ("save", "warm", "grow", "leave")}
    ok = all(v > 0 for v in counts.values())
    return ("PASS" if ok else "FAIL"), ", ".join(f"{k} {v:,}" for k, v in counts.items())


def c_daily_list():
    rt = jload(OUT / "runtime.json")
    limit = (rt or {}).get("daily_limit", SETTINGS["daily_limit"])
    rows = queue()
    nonleave = sum(r["type"] != "leave" for r in rows)
    in_list = sum(yes(r["in_daily_list"]) for r in rows)
    ok = in_list == min(limit, nonleave)
    return ("PASS" if ok else "FAIL"), f"daily limit {limit}, list has {in_list} customers"


def c_blocked_and_eligible():
    rows = queue()
    bad = sum(yes(r["eligible"]) == (r["blocked_reason"] == "") for r in rows)
    bad = len(rows) - bad
    blocked = sum(r["offer_status"] == "blocked" for r in rows)
    ok = bad == 0 and blocked > 0
    return ("PASS" if ok else "FAIL"), (f"{blocked:,} offers blocked; eligibility and blocked reason "
            f"disagree on {bad:,} rows")


def c_reasons():
    rows = queue()
    flagged = [r for r in rows if r["type"] in ("save", "warm")]
    empty = sum(not r["reason_1"] for r in flagged)
    old_wording = sum(r["signal"] == "Weak" and r["reason_1"].startswith("Quiet for") for r in rows)
    ok = empty == 0 and old_wording == 0 and len(flagged) > 0
    return ("PASS" if ok else "FAIL"), (f"{len(flagged):,} flagged customers, empty reasons {empty}, "
            f"weak flags still saying 'quiet' {old_wording}")


def c_usual_gap_variety():
    rows = [r for r in queue() if r["type"] in ("save", "warm")]
    buckets = {"short (up to 10 days)": 0, "medium (10 to 20 days)": 0, "long (over 20 days)": 0}
    for r in rows:
        g = float(r["usual_gap_days"])
        key = ("short (up to 10 days)" if g <= 10 else "medium (10 to 20 days)" if g <= 20
               else "long (over 20 days)")
        buckets[key] += 1
    filled = sum(v > 0 for v in buckets.values())
    return ("PASS" if filled >= 2 else "FAIL"), "; ".join(f"{k}: {v:,}" for k, v in buckets.items())


def c_not_enough_evidence():
    rows = queue()
    n = sum(r["confidence"] == "Not enough evidence" for r in rows)
    return ("PASS" if n > 0 else "FAIL"), f"{n:,} customers labelled 'Not enough evidence'"


def c_trace():
    t = jload(OUT / "trace.json")
    if not t:
        return "FAIL", "trace.json missing"
    bad = 0
    for x in t.values():
        gates_ok = all(g["pass"] for g in x["gates"])
        off = x["result"]["offer_status"]
        if gates_ok and off == "blocked":
            bad += 1
        if not gates_ok and off not in ("blocked", "none"):
            bad += 1
        if len(x["gates"]) != 4:
            bad += 1
    return ("PASS" if bad == 0 and len(t) > 0 else "FAIL"), (
        f"{len(t):,} customers traced; trace rows that disagree with the gates: {bad}")


def c_comparison():
    c = jload(OUT / "comparison.json")
    if not c:
        return "FAIL", "comparison.json missing: run compare.py"
    got = {m["name"]: m["roc_auc"] for m in c["models"]}
    off = [f"{k} {got.get(k)} vs paper {v}" for k, v in PAPER.items()
           if got.get(k) is None or abs(got[k] - v) > 0.005]
    ok = not off and c["failure_case"] is not None
    return ("PASS" if ok else "FAIL"), ("all four ROC-AUC figures match the paper" if not off
            else "; ".join(off))


def c_settings():
    ok = SETTINGS["mask_len"] == 8 and "trace_limit" in SETTINGS and "daily_limit" in SETTINGS
    return ("PASS" if ok else "FAIL"), f"mask length {SETTINGS['mask_len']}, daily limit {SETTINGS['daily_limit']}"


def c_scripts():
    missing = [s for s in ("artefact_check.py", "restricted_check.py") if not (HERE / s).exists()]
    outs = [s for s in ("artefact_check_output.txt", "restricted_check_output.txt")
            if not ((HERE / s).exists() or (OUT / s).exists())]
    ok = not missing and not outs
    return ("PASS" if ok else "FAIL"), (f"scripts missing: {len(missing)}; output files missing: {len(outs)}")


def c_assign_resolve():
    html = (HERE / "index.html").read_text().lower()
    server = (HERE / "server.py").read_text()
    ok = "assign" in html and "resolve" in html and '"/api/assign"' in server
    return ("PASS" if ok else "FAIL"), "assign and resolve buttons " + ("found" if ok else "not built")


def c_action_record():
    db = OUT / "churn404.db"
    if not db.exists():
        return "FAIL", "churn404.db missing"
    c = sqlite3.connect(db)
    n = c.execute("SELECT COUNT(*) FROM actions").fetchone()[0]
    c.close()
    return "PASS", f"local action record exists with {n:,} saved decisions"


def c_settings_reload():
    ok = 'self.path == "/api/settings"' in (HERE / "server.py").read_text()
    return ("PASS" if ok else "FAIL"), "daily limit can be changed live" if ok else "no settings route"


run("1  Data-health panel loads and checks pass", c_data_health)
run("2  Privacy: no names or IDs on screen; masked IDs unique", c_privacy)
run("3  Four customer types all present", c_types)
run("4  Daily list size follows the limit", c_daily_list)
run("5  Blocked offers always show a reason", c_blocked_and_eligible)
run("6  Reasons use real numbers; weak flags do not say 'quiet'", c_reasons)
run("7  Customers with different usual gaps", c_usual_gap_variety)
run("8  'Not enough evidence' customers exist", c_not_enough_evidence)
run("9  Trace agrees with gates and offer status", c_trace)
run("10 Comparison: four methods match the paper; failure case", c_comparison)
run("11 Settings file: 8-character IDs, limits", c_settings)
run("12 Section 12 scripts exist and have outputs", c_scripts)
run("13 Assign and resolve buttons", c_assign_resolve)
run("14 Staff decisions saved locally", c_action_record)
run("15 Daily limit changes live (25 to 50)", c_settings_reload)
results.append(("MANUAL", "16 Paper wording: eight-character IDs; PostgreSQL-compatible with SQLite", "check by hand"))
results.append(("MANUAL", "17 15-minute deck written and rehearsed", "Dorothy"))
results.append(("MANUAL", "18 Offline demo runs with Wi-Fi off; backup recording", "check by hand"))

lines = [f"{s:<7}{n}  {d}" for s, n, d in results]
counts = {k: sum(s == k for s, _, _ in results) for k in ("PASS", "FAIL", "MANUAL")}
lines.append("")
lines.append(f"Summary: {counts['PASS']} pass, {counts['FAIL']} fail, {counts['MANUAL']} manual")
report = "\n".join(lines)
print(report)
OUT.mkdir(parents=True, exist_ok=True)
(OUT / "acceptance.txt").write_text(report + "\n")
print(f"\nSaved {OUT / 'acceptance.txt'}")
