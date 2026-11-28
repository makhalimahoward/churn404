"""Churn404 finale checker: every point from the BancABC prep call, checked against the code.

Run from the churn404 folder:
    python tools/finale_check.py                 # full report
    python tools/finale_check.py --todo          # only what is not done yet
    python tools/finale_check.py --tick 8.3      # mark a manual item done (8.3 = section 8, item 3)
    python tools/finale_check.py --untick 8.3
    python tools/finale_check.py --data ~/BancABC_2026.csv   # also checks the CSV for a currency column

AUTO items look for evidence in the code (keywords, endpoints, fields). They are heuristics:
a PASS means "something is there", so still check it with your eyes in the demo.
MANUAL items (pitch, logistics) are ticked by hand and saved in tools/finale_manual.json.
Standard library only.
"""
import argparse, csv, json, re, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STATE = Path(__file__).resolve().parent / "finale_manual.json"

# Fill these from bancabc.co.zw so the product check is real, not generic.
BANCABC_PRODUCTS = []          # e.g. ["Easy Save Account", "...", "..."]

USE_COLOR = sys.stdout.isatty()
def c(code, s): return f"\033[{code}m{s}\033[0m" if USE_COLOR else s
LABEL = {"PASS": c("32", "PASS"), "FAIL": c("31", "FAIL"), "WARN": c("33", "WARN"),
         "DONE": c("32", "DONE"), "TODO": c("31", "TODO")}


# ---------- reading the project ----------
def read(name):
    p = ROOT / name
    return p.read_text(errors="ignore") if p.exists() else ""

HTML = read("index.html")
SERVER = read("server.py")
PIPE = read("pipeline.py")
AI = read("local_ai.py") + read("agent_tools.py")
ALL = "\n".join([HTML, SERVER, PIPE, AI])
UI = HTML + SERVER          # what a user can actually see or call


def has(text, *patterns, flags=re.I):
    """True if every pattern is found."""
    return all(re.search(p, text, flags) for p in patterns)

def any_of(text, *patterns, flags=re.I):
    return any(re.search(p, text, flags) for p in patterns)

def queue_columns():
    """Columns pipeline.py writes into queue.csv (the q = pd.DataFrame({...}) block)."""
    m = re.search(r"q = pd\.DataFrame\(\{(.*?)\}\)", PIPE, re.S)
    return set(re.findall(r'"([a-z_0-9]+)":', m.group(1))) if m else set()

QCOLS = queue_columns()
ROLES = lambda: any_of(UI, r"login", r"sign in", r"role[- ]?(switch|select|picker)", r"/api/login")


# ---------- the checks ----------
def auto(ok, hint, warn=False):
    return ("PASS" if ok else ("WARN" if warn else "FAIL")), hint

def jargon():
    words = ["logit", "z-score", r"\bz\b score", "coefficient", "sigmoid", "intercept", "ROC", "AUC",
             "rhythm_ratio", "mean_gap", "usd90", "n30"]
    found = [w for w in words if re.search(w, HTML)]
    return auto(not found, "Jargon on screen: " + ", ".join(found) +
                " (fine inside a hidden 'technical' tab, not on the main views)" if found else "No jargon found",
                warn=bool(found))

def products_real():
    if not BANCABC_PRODUCTS:
        return "WARN", "BANCABC_PRODUCTS is empty: paste real product names from the BancABC website at the top of this file"
    missing = [p for p in BANCABC_PRODUCTS if p.lower() not in ALL.lower()]
    return auto(not missing, "Not used anywhere: " + ", ".join(missing) if missing else "All listed products are used")

def search_wide():
    m = re.search(r"def api_customers.*?return", SERVER, re.S)
    body = m.group(0) if m else ""
    fields = [f for f in ("name", "segment", "product", "risk", "type") if f in body]
    return auto(len(fields) >= 2, f"Search looks at: masked_id{', ' + ', '.join(fields) if fields else ' only'}. "
                "Make it match name, segment, product and risk too")

def currency_data(data_path):
    if not data_path:
        return "WARN", "Run with --data path/to/BancABC_2026.csv to check for a currency column"
    p = Path(data_path).expanduser()
    if not p.exists():
        return "FAIL", f"CSV not found: {p}"
    with open(p, newline="", errors="ignore") as f:
        header = next(csv.reader(f))
    cols = [h for h in header if re.search(r"curr|ccy|zig|zwg", h, re.I)]
    return auto(bool(cols), f"Currency columns in the file: {cols}" if cols else
                "No currency column in the CSV: tell the judges churn by currency needs that field, "
                "or derive it (e.g. from FX transaction types) and say so")

def sections(data_path):
    S = []
    S.append(("1. Design & branding", [
        ("AUTO", "BancABC name on the dashboard", lambda: auto(any_of(HTML, r"BancABC", r"Bank ABC"), "Put BancABC in the header/title")),
        ("AUTO", "BancABC logo image", lambda: auto(any_of(HTML, r"<img[^>]*(logo|bancabc)", r"logo\.(svg|png)", r"<svg[^>]*bancabc"),
                                                     "Add the BancABC logo (static/bancabc-logo.svg or .png)")),
        ("AUTO", "BancABC brand colours as CSS variables", lambda: auto(has(HTML, r"--(brand|bancabc|abc)[\w-]*\s*:"),
                                                                        "Define --brand-* colours taken from the BancABC site")),
        ("AUTO", "Real BancABC products used", products_real),
        ("AUTO", "No technical jargon on screen", jargon),
        ("MANUAL", "UI checked by someone non-technical (can they use it without help?)", None),
    ]))
    S.append(("2. Client profile", [
        ("AUTO", "Customer name or pseudonym", lambda: auto(any_of(QCOLS and " ".join(QCOLS) or "", r"name", r"pseudonym") or
                                                           any_of(SERVER, r"pseudonym|display_name"),
                                                           "Add a readable pseudonym (e.g. 'T. Moyo') next to the masked ID")),
        ("AUTO", "Products currently held shown on profile", lambda: auto(any(x in QCOLS for x in ("products", "products_held", "held")),
                                                                         "Write products_held into queue.csv and show it on the profile")),
        ("AUTO", "Revenue the bank earns from the customer", lambda: auto(any_of(ALL, r"revenue", r"income_to_bank", r"fee_income"),
                                                                         "Estimate monthly revenue per customer (fees + margin) and show it")),
        ("AUTO", "Average revenue per user (ARPU)", lambda: auto(any_of(ALL, r"\barpu\b", r"average revenue"),
                                                                 "Show ARPU overall and per segment")),
        ("AUTO", "Revenue lost if the customer churns", lambda: auto(any_of(ALL, r"revenue[_ ]at[_ ]risk", r"lost revenue", r"revenue lost", r"potential loss"),
                                                                     "Show 'revenue at risk' per customer and the total")),
        ("AUTO", "Churn prediction per customer (risk)", lambda: auto("risk_band" in QCOLS, "risk_band missing from queue.csv")),
        ("AUTO", "How soon they are expected to churn", lambda: auto(any_of(ALL, r"days?_to_churn", r"expected[_ ]churn", r"churn[_ ](date|in|window|eta)", r"likely to leave (in|within)"),
                                                                     "Add an estimate like 'likely to go fully quiet within ~X days' (from their usual gap)")),
        ("AUTO", "Cross-sell recommendation", lambda: auto("product_suggestion" in QCOLS, "product_suggestion missing")),
    ]))
    S.append(("3. Silent churn alerts", [
        ("AUTO", "30 / 60 / 90 day inactivity alerts", lambda: auto(has(UI, r"alert") and has(UI, r"\b30\b", r"\b60\b", r"\b90\b"),
                                                                    "Add alert badges/list for customers quiet 30, 60 and 90+ days")),
        ("AUTO", "Alerts endpoint or panel", lambda: auto(any_of(SERVER, r"/api/alerts"), "Add /api/alerts and a bell/alerts panel")),
        ("AUTO", "Alerts go to the right role", lambda: auto(has(UI, r"alert") and any_of(UI, r"\brole\b"),
                                                             "RM sees their customers' alerts, manager sees the summary")),
    ]))
    S.append(("4. Search & navigation", [
        ("AUTO", "Keyword search across fields", search_wide),
        ("AUTO", "Filters in the UI", lambda: auto(has(HTML, r'id="filters"'), "Add filters")),
        ("MANUAL", "Any customer found in under 10 seconds from any screen", None),
    ]))
    S.append(("5. Reports", [
        ("AUTO", "On-demand report", lambda: auto(any_of(SERVER, r"/api/report"), "Add an on-demand report")),
        ("AUTO", "Weekly report", lambda: auto(any_of(UI, r"weekly report", r"report/week"), "Add a weekly report")),
        ("AUTO", "Month-end report", lambda: auto(any_of(UI, r"month[- ]?end", r"monthly", r"report/month"), "Add a month-end report")),
        ("AUTO", "Download as CSV or PDF", lambda: auto(any_of(SERVER, r"text/csv", r"Content-Disposition"),
                                                        "Serve reports as a file download (CSV, and PDF via print)")),
        ("AUTO", "High-risk clients quick summary", lambda: auto(any_of(UI, r"high[- ]risk (summary|report|clients)", r"report/high"),
                                                                 "One-click 'high-risk clients' report")),
        ("AUTO", "Churn rate by segment", lambda: auto(any_of(UI, r"churn[_ ]rate.{0,40}segment", r"segment.{0,40}churn[_ ]rate"),
                                                       "Table/chart of churn rate per segment")),
        ("AUTO", "Churn rate by currency (USD / ZiG)", lambda: auto(any_of(UI, r"\bzig\b", r"\bzwg\b", r"by currency"),
                                                                    "Churn rate per currency, or an honest note if the data lacks it")),
        ("AUTO", "CSV has a currency column", lambda: currency_data(data_path)),
        ("AUTO", "Trend over the last 6-7 months", lambda: auto(any_of(UI, r"churn (rate )?trend", r"monthly churn", r"churn.{0,20}by month", r"months?_back"),
                                                                "Line chart of churn rate per month", warn=False)),
    ]))
    S.append(("6. AI", [
        ("AUTO", "AI assistant in the UI", lambda: auto(has(HTML, r'id="aiPanel"'), "Add the assistant panel")),
        ("AUTO", "Model named in plain English somewhere visible", lambda: auto(any_of(HTML, r"qwen", r"about (the )?ai"),
                                                                                 "Add an 'About the AI' note: what predicts churn, what runs the assistant")),
        ("MANUAL", "Ollama + qwen2.5:3b installed and warm on the DEMO laptop", None),
        ("MANUAL", "Smart mode tested on the 5 questions you will ask live", None),
    ]))
    S.append(("7. Role-based access", [
        ("AUTO", "Login or role switcher", lambda: auto(any_of(UI, r"login", r"sign in", r"role[- ]?(switch|select|picker)", r"/api/login"),
                                                        "Add a simple login/role picker")),
        ("AUTO", "Relationship officer role", lambda: auto(ROLES() and any_of(UI, r"relationship (officer|manager)", r"retention officer"),
                                                           "Add the relationship officer role")),
        ("AUTO", "Manager role", lambda: auto(ROLES() and any_of(UI, r"branch manager", r"(?<!relationship )manager (view|dashboard)", r"supervisor"),
                                              "Add the manager role")),
        ("AUTO", "Server enforces role (not just hidden buttons)", lambda: auto(any_of(SERVER, r"\brole\b") and any_of(SERVER, r"403|forbidden"),
                                                                                "Check the role on API calls and return 403 when not allowed")),
        ("MANUAL", "Roles match the list the bank sends (via mentors)", None),
    ]))
    S.append(("8. Pitch (15 min, hard stop)", [
        ("MANUAL", "No PowerPoint: live prototype demo only", None),
        ("MANUAL", "Opens with the problem statement and our understanding (~1 min)", None),
        ("MANUAL", "Brief plain-English tech + AI description (~1 min)", None),
        ("MANUAL", "Demo script written, business story first", None),
        ("MANUAL", "Presenter(s) chosen", None),
        ("MANUAL", "3+ timed rehearsals, finishing in 13-14 min", None),
        ("MANUAL", "Q&A answers ready (incl. 'quiet = history ended' artefact)", None),
        ("MANUAL", "Backup: screen recording of the demo in case something breaks", None),
    ]))
    S.append(("9. Logistics (Fri 4 Dec)", [
        ("MANUAL", "Demo laptop chosen: good battery, fast, HDMI port", None),
        ("MANUAL", "HDMI tested on an external screen", None),
        ("MANUAL", "App runs fully offline on the demo laptop", None),
        ("MANUAL", "Charger + HDMI adapter packed", None),
        ("MANUAL", "At venue by 8:00 AM", None),
        ("MANUAL", "Jeans (navy T-shirts provided)", None),
        ("MANUAL", "Indemnity forms + Student Affairs letter done", None),
    ]))
    return S


# ---------- running ----------
def load_state():
    try:
        return json.loads(STATE.read_text())
    except Exception:
        return {}

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--todo", action="store_true")
    ap.add_argument("--tick"); ap.add_argument("--untick")
    ap.add_argument("--data")
    a = ap.parse_args()

    state = load_state()
    if a.tick or a.untick:
        key = a.tick or a.untick
        state[key] = bool(a.tick)
        STATE.write_text(json.dumps(state, indent=2))
        print(f"{'Ticked' if a.tick else 'Unticked'} {key}")

    if not HTML:
        print("index.html not found: run this from inside the churn404 project (python tools/finale_check.py)")
        return 1

    totals = {"done": 0, "all": 0}
    for si, (title, items) in enumerate(sections(a.data), 1):
        lines = []
        for ii, (kind, text, fn) in enumerate(items, 1):
            key = f"{si}.{ii}"
            if kind == "AUTO":
                status, hint = fn()
                done = status == "PASS"
            else:
                done = bool(state.get(key))
                status, hint = ("DONE" if done else "TODO"), f"tick with --tick {key}"
            totals["all"] += 1; totals["done"] += done
            if a.todo and done:
                continue
            tag = "auto  " if kind == "AUTO" else "manual"
            lines.append(f"  {LABEL[status]}  {key:<5} [{tag}] {text}" +
                         ("" if done else "\n" + " " * 22 + c("2", "-> " + hint)))
        if lines:
            print(c("1", f"\n{title}"))
            print("\n".join(lines))

    pct = totals["done"] / totals["all"] * 100
    bar = "#" * int(pct // 5) + "-" * (20 - int(pct // 5))
    print(c("1", f"\nReady: {totals['done']}/{totals['all']}  [{bar}] {pct:.0f}%"))
    return 0

if __name__ == "__main__":
    sys.exit(main())
