"""Churn404 local server. Serves the dashboard and a small JSON API over output/queue.csv.
Staff actions and case states are saved in a local SQLite database (output/churn404.db).

Run:  python server.py [--out output] [--port 8000]   then open http://127.0.0.1:8000
Binds to 127.0.0.1 only: nothing leaves this computer. Standard library only (pandas is used for the period reports).
"""
import argparse, csv, datetime, io, json, os, re, sqlite3, time, urllib.request
import hashlib
from urllib.parse import unquote, parse_qsl, urlsplit
from html import escape as _esc
import charts

# ===== CAMPAIGNS (merged from campaigns.py) =====
camp_STATUSES = ("draft", "awaiting_approval", "approved", "sent", "closed")
camp_MOVES = {                       # step -> (must currently be, becomes)
    "submit": ("draft", "awaiting_approval"),
    "return": ("awaiting_approval", "draft"),
    "approve": ("awaiting_approval", "approved"),
    "send": ("approved", "sent"),
    "close": ("sent", "closed"),
}
# Approved wording comes from Compliance. Until it arrives these are placeholders, marked DRAFT on purpose.
camp_MESSAGES = {
    "check_in": {"label": "Check-in", "text": "[DRAFT WORDING] We would like to check how your banking is going. Visit any BancABC branch or reply to us."},
    "fees": {"label": "Fees review", "text": "[DRAFT WORDING] Let us review the fees on your account with you. Visit any BancABC branch or reply to us."},
    "app": {"label": "App help", "text": "[DRAFT WORDING] Need help with the BancABC app? Visit any branch or reply to us and we will help."},
}
camp_THEME_MESSAGE = {"Fees": "fees", "App": "app", "Service": "check_in", "Branch distance": "check_in", "Remittances": "check_in"}
camp_RETAINED = "Customer confirmed they are staying"
camp_RM_OUTCOMES = ("Reached, agreed to stay", "Reached, not interested", "Not reached")
camp_ACTION_SAVE = "Call personally, using the approved script"
camp_MAX_CONTROL = 20                # the control group can never be more than 20% of a campaign


class camp_CampaignError(Exception):
    pass


def camp_now():
    return time.strftime("%Y-%m-%d %H:%M:%S")


def camp_init(c):
    c.execute("""CREATE TABLE IF NOT EXISTS campaigns (
        id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, audience_kind TEXT NOT NULL,
        branch TEXT NOT NULL DEFAULT '', product TEXT NOT NULL DEFAULT '', message_key TEXT NOT NULL,
        control_pct INTEGER NOT NULL, status TEXT NOT NULL, created_by TEXT NOT NULL, created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL, approved_by TEXT, sent_at TEXT, seed TEXT NOT NULL DEFAULT '')""")
    c.execute("""CREATE TABLE IF NOT EXISTS campaign_log (
        id INTEGER PRIMARY KEY AUTOINCREMENT, campaign_id INTEGER NOT NULL, at TEXT NOT NULL,
        actor TEXT NOT NULL, from_status TEXT, to_status TEXT NOT NULL, note TEXT NOT NULL DEFAULT '')""")
    c.execute("""CREATE TABLE IF NOT EXISTS campaign_tasks (
        id INTEGER PRIMARY KEY AUTOINCREMENT, campaign_id INTEGER NOT NULL, masked_id TEXT NOT NULL,
        branch TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'open', outcome TEXT NOT NULL DEFAULT '',
        done_by TEXT NOT NULL DEFAULT '', done_at TEXT NOT NULL DEFAULT '', UNIQUE (campaign_id, masked_id))""")
    c.execute("""CREATE TABLE IF NOT EXISTS campaign_members (
        campaign_id INTEGER NOT NULL, masked_id TEXT NOT NULL, grp TEXT NOT NULL,
        PRIMARY KEY (campaign_id, masked_id))""")


def camp_group_of(seed, mid, pct):
    """Control or treatment. Fixed by the campaign's seed, so the same customer always lands in the same group."""
    h = int(hashlib.sha256(f"{seed}|{mid}".encode()).hexdigest()[:8], 16) % 100
    return "control" if h < pct else "treatment"


def camp_log(c, cid, actor, frm, to, note, now):
    c.execute("INSERT INTO campaign_log (campaign_id, at, actor, from_status, to_status, note) VALUES (?,?,?,?,?,?)",
              (cid, now, actor, frm, to, note))


def camp_create(c, actor, body, audience_kinds, products, branches, now=None):
    """Save a new campaign as a draft. Every field is checked here, not trusted from the page."""
    now = now or camp_now()
    name = str(body.get("name") or "").strip()
    kind = str(body.get("audience_kind") or "")
    branch = str(body.get("branch") or "").strip()
    product = str(body.get("product") or "").strip()
    msg = str(body.get("message_key") or "")
    try:
        pct = int(body.get("control_pct", 10))
    except (TypeError, ValueError):
        raise camp_CampaignError("the control group must be a whole number")
    if not 3 <= len(name) <= 80:
        raise camp_CampaignError("name the campaign (3 to 80 characters)")
    if kind not in audience_kinds:
        raise camp_CampaignError("unknown audience")
    if branch and branch not in branches:
        raise camp_CampaignError("unknown branch")
    if product and product not in products:
        raise camp_CampaignError("only BancABC's real products can be offered")
    if msg not in camp_MESSAGES:
        raise camp_CampaignError("unknown message")
    if not 0 <= pct <= camp_MAX_CONTROL:
        raise camp_CampaignError(f"the control group must be between 0 and {camp_MAX_CONTROL} percent")
    cur = c.execute("""INSERT INTO campaigns (name, audience_kind, branch, product, message_key, control_pct,
                       status, created_by, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?)""",
                    (name, kind, branch, product, msg, pct, "draft", actor, now, now))
    cid = cur.lastrowid
    c.execute("UPDATE campaigns SET seed=? WHERE id=?", (f"{cid}:{now}", cid))
    camp_log(c, cid, actor, None, "draft", "created", now)
    return cid


def camp_freeze(c, cid, row, eligible):
    """Fix the customer list when the campaign is sent: each customer is either treatment or control, for good."""
    if c.execute("SELECT 1 FROM campaign_members WHERE campaign_id=? LIMIT 1", (cid,)).fetchone():
        raise camp_CampaignError("this campaign already has a frozen list")
    ids = list(dict.fromkeys(eligible))
    if not ids:
        raise camp_CampaignError("no customers match this audience right now")
    for mid in ids:
        c.execute("INSERT INTO campaign_members (campaign_id, masked_id, grp) VALUES (?,?,?)",
                  (cid, mid, camp_group_of(row["seed"], mid, row["control_pct"])))


def camp_transition(c, cid, actor, step, now=None, eligible=None, note=""):
    """Move a campaign one step along: submit, return, approve, send, close. Each step is checked and logged."""
    now = now or camp_now()
    row = c.execute("SELECT * FROM campaigns WHERE id=?", (cid,)).fetchone()
    if not row:
        raise camp_CampaignError("campaign not found")
    if step not in camp_MOVES:
        raise camp_CampaignError("unknown step")
    frm, to = camp_MOVES[step]
    if row["status"] != frm:
        raise camp_CampaignError(f"this campaign is {row['status'].replace('_', ' ')}, so it cannot {step} yet")
    if step == "approve" and actor == row["created_by"]:
        raise camp_CampaignError("the person who made the campaign cannot approve it")
    if step == "send":
        if eligible is None:
            raise camp_CampaignError("no customer list supplied")
        camp_freeze(c, cid, row, eligible)
        c.execute("UPDATE campaigns SET sent_at=? WHERE id=?", (now, cid))
    if step == "approve":
        c.execute("UPDATE campaigns SET approved_by=? WHERE id=?", (actor, cid))
    c.execute("UPDATE campaigns SET status=?, updated_at=? WHERE id=?", (to, now, cid))
    camp_log(c, cid, actor, frm, to, note, now)
    return to


def camp_send_list(c, cid, by_id):
    """CSV for the channel team: treatment customers only, masked IDs, the approved message. Never control customers."""
    row = c.execute("SELECT * FROM campaigns WHERE id=?", (cid,)).fetchone()
    if not row:
        raise camp_CampaignError("campaign not found")
    if row["status"] not in ("sent", "closed"):
        raise camp_CampaignError("the list is available once the campaign has been sent")
    msg = camp_MESSAGES[row["message_key"]]["text"]
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["Campaign", "Customer", "Branch", "Product", "Message"])
    for m in c.execute("SELECT masked_id FROM campaign_members WHERE campaign_id=? AND grp='treatment' ORDER BY masked_id",
                       (cid,)):
        r = by_id.get(m["masked_id"], {})
        w.writerow([row["name"], m["masked_id"], r.get("home_branch", ""), row["product"], msg])
    return buf.getvalue()


def camp_results(c, cid):
    """Treatment against control. 'Contacted' means any logged contact after sending, by an RM or by the channel.
    Those contacts are not caused by the message alone, so the gap is an indication, not proof."""
    row = c.execute("SELECT * FROM campaigns WHERE id=?", (cid,)).fetchone()
    if not row:
        raise camp_CampaignError("campaign not found")
    out = {"status": row["status"], "sent_at": row["sent_at"], "groups": {}, "lift_pts": None,
           "note": "Contacts include RM calls, so they are not caused by the message alone. Read the gap as a signal."}
    if not row["sent_at"]:
        return out
    members = [dict(m) for m in c.execute("SELECT masked_id, grp FROM campaign_members WHERE campaign_id=?", (cid,))]
    acts = [dict(a) for a in c.execute("SELECT masked_id, reason FROM actions WHERE created_at >= ?", (row["sent_at"],))]
    for g in ("treatment", "control"):
        ids = {m["masked_id"] for m in members if m["grp"] == g}
        contacted = {a["masked_id"] for a in acts if a["masked_id"] in ids}
        saved = {a["masked_id"] for a in acts if a["masked_id"] in ids and a.get("reason") == camp_RETAINED}
        n = len(ids)
        out["groups"][g] = {"customers": n, "contacted": len(contacted), "saved": len(saved),
                            "contact_rate_pct": round(100 * len(contacted) / n) if n else None,
                            "save_rate_pct": round(100 * len(saved) / n) if n else None}
    t, k = out["groups"]["treatment"]["save_rate_pct"], out["groups"]["control"]["save_rate_pct"]
    out["lift_pts"] = t - k if t is not None and k is not None else None
    return out


def camp_create_tasks(c, cid, by_id):
    """After sending: one RM call task per treatment customer in Save now, in their own branch.
    Keep warm customers go to the channel team, so they camp_create no RM task. Control customers never do."""
    for m in c.execute("SELECT masked_id FROM campaign_members WHERE campaign_id=? AND grp='treatment'", (cid,)).fetchall():
        r = by_id.get(m["masked_id"])
        if not r or r.get("type") != "save":
            continue
        c.execute("INSERT OR IGNORE INTO campaign_tasks (campaign_id, masked_id, branch) VALUES (?,?,?)",
                  (cid, m["masked_id"], r.get("home_branch", "")))


def camp_rm_tasks(c, branch):
    """The RM sees only tasks in their own branch, for campaigns that have been sent."""
    rows = c.execute("""SELECT t.id, t.masked_id, t.status, t.outcome, c.name AS campaign, c.message_key
                        FROM campaign_tasks t JOIN campaigns c ON c.id = t.campaign_id
                        WHERE t.branch = ? AND c.status IN ('sent', 'closed')
                        ORDER BY t.status, t.id""", (branch,)).fetchall()
    return [{"id": r["id"], "masked_id": r["masked_id"], "status": r["status"], "outcome": r["outcome"],
             "campaign": r["campaign"], "action": camp_ACTION_SAVE,
             "script": camp_MESSAGES[r["message_key"]]["text"]} for r in rows]


def camp_task_done(c, tid, branch, outcome, who, now=None):
    """Record the RM's outcome. It is also written to the action log, so Results can count it."""
    now = now or camp_now()
    if outcome not in camp_RM_OUTCOMES:
        raise camp_CampaignError("choose one of the outcomes")
    row = c.execute("SELECT masked_id, branch, status FROM campaign_tasks WHERE id=?", (tid,)).fetchone()
    if not row:
        raise camp_CampaignError("task not found")
    if row["branch"] != branch:
        raise camp_CampaignError("this customer is in another branch")
    if row["status"] != "open":
        raise camp_CampaignError("this task is already done")
    c.execute("UPDATE campaign_tasks SET status='done', outcome=?, done_by=?, done_at=? WHERE id=?",
              (outcome, who, now, tid))
    agreed = outcome == "Reached, agreed to stay"
    c.execute("""INSERT INTO actions (masked_id, type, action, outcome, staff, created_at, reason, lost_reason, follow_up_date)
                 VALUES (?,?,?,?,?,?,?,?,?)""",
              (row["masked_id"], "save", "Campaign call", outcome, who, now,
               camp_RETAINED if agreed else (outcome), None, None))
# ===== END CAMPAIGNS =====

# ===== PRODUCTS (merged from products.py) =====
prod_PRODUCT_INFO = {
    "Savings": {"what": "A place to keep money that earns interest.",
                "rule": "Proposed rule, for staff review. Customers who deposit cash regularly and hold a Fixed Deposit but no savings account."},
    "Current (Gold)": {"what": "A premium everyday account for higher earners.",
                       "rule": "Proposed rule, for staff review. Top-quarter income customers who hold a current account but not Gold."},
    "Fixed Deposit": {"what": "Money locked away for a set period to earn a higher rate.",
                      "rule": "Customers who deposit cash regularly and hold no Fixed Deposit or savings account."},
    "Student": {"what": "An account for students.",
                "rule": "Not scored yet. Needs a student flag or date of birth, which the queue does not have."},
    "Multi-Currency Visa": {"what": "A card for holding and spending several currencies.",
                            "rule": "Customers who buy foreign currency regularly. This is the concept paper's forex rule, mapped to this card. The product team should confirm the mapping."},
    "Visa Travel": {"what": "A card for spending abroad in foreign currency.",
                    "rule": "Not one of the concept paper's product rules, so it is not scored."},
    "Salary-Based Loan": {"what": "A loan repaid from a regular salary.",
                          "rule": "Loans are for staff review only, per the concept paper. No automatic suggestion."},
    "School Fees Loan": {"what": "A loan to pay school fees.",
                         "rule": "Not scored yet. Needs school fee payment history, which the queue does not have."},
    "City Hopper": {"what": "The product definition has not been confirmed yet.",
                    "rule": "Not scored yet. Needs the product definition from the product team."},
    "Receiving remittances": {"what": "Money sent home by family abroad.",
                              "rule": "Not a product suggestion. Counted from RM feedback notes that mention remittances or family abroad."},
}


def prod_num(x):
    """A number from the queue, or None when the column is missing (the pipeline has not been rerun yet)."""
    if x in (None, ""):
        return None
    try:
        return int(float(x))
    except (TypeError, ValueError):
        return None


def prod_product_detail(name, rows, limit=20):
    name = unquote(name)
    info = prod_PRODUCT_INFO.get(name)
    if info is None:
        return None
    hits = [r for r in rows if r.get("product_suggestion") == name and r.get("type") in ("save", "grow")]
    hits.sort(key=lambda r: -(prod_num(r.get("value_score")) or 0))
    sample = [{
        "masked_id": r["masked_id"],
        "branch": r.get("home_branch", ""),
        "reason": r.get("why_product", ""),
        "cash_deposits": prod_num(r.get("cash_deposits_window")),
        "card_spends": prod_num(r.get("card_spends_window")),
        "forex_buys": prod_num(r.get("forex_buys_window")),
        "income_usd_pm": prod_num(r.get("estimated_monthly_income_usd")),
        "value_score": prod_num(r.get("value_score")),
    } for r in hits[:limit]]
    return {"product": name, "what": info["what"], "rule": info["rule"], "count": len(hits), "sample": sample}
# ===== END PRODUCTS =====


import accounts
import admin_ai
import agent_tools
import local_ai
import rm_ai
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse
from html import escape

HERE = Path(__file__).resolve().parent
ap = argparse.ArgumentParser()
ap.add_argument("--out", default=str(HERE / "output"))
ap.add_argument("--port", type=int, default=8000)
args = ap.parse_args()
OUT = Path(args.out)
CFG = json.load(open(HERE / "settings.json"))
STAFF = CFG.get("staff_name", "Relationship manager")   # fallback only; actions are signed by the logged-in user
DATA_ROLES = ("rm", "marketing")    # customer data. The IT Administrator is kept out on purpose (segregation of duties)
ADMIN_ROLES = ("it_admin",)
TYPES = ["save", "warm", "grow", "leave"]
CONTENT_TYPES = {"html": "text/html", "css": "text/css", "js": "application/javascript",
                 "png": "image/png", "svg": "image/svg+xml", "woff2": "font/woff2"}

# ---- case rules ----
# A case is one customer's open item. Only "resolved" counts toward done.
#   open        no case (default)
#   follow_up   needs another contact, comes back on follow_up_date
#   waiting     waiting on the customer, check again on follow_up_date
#   resolved    closed for a stated reason
RESOLVE_REASONS = ["Problem fixed", "Customer confirmed they are staying", "Customer asked to leave",
                   "No response after 3 attempts", "Not eligible", "Other"]
KEEP_OPEN_REASONS = ["Needs another call", "Waiting on customer", "Raised a complaint", "Other"]
LEFT_REASON = "Customer asked to leave"
COMPLAINT_REASON = "Raised a complaint"
# Customer feedback: what the RM heard. Lists kept short so the Customer Voice page stays readable
# No bank is ever named. The RM only records that the customer found an alternative bank that offers it better.
FEEDBACK_COMPETITORS = ["Alternative bank"]
FEEDBACK_INFLUENCERS = ["Self", "Family locally", "Family abroad", "Employer", "Friend"]
FEEDBACK_TAGS = ["Fees", "Service", "App", "Remittances", "Branch distance"]
# When a customer asks to leave, the RM also records why. Kept at the front of the note, so no new column
LOST_REASONS = ["Fees", "Service", "Competitor", "Moved", "Other"]
NOTE_SEP = " \u00b7 "

def lost_reason_of(k):
    """The 'why they left' recorded on a resolved case, or 'Not recorded' for older cases without one."""
    head = (k.get("note") or "").split(NOTE_SEP)[0].strip()
    return head if head in LOST_REASONS else "Not recorded"
ACTION_LABEL = {"resolved": "Resolved", "follow_up": "Follow-up booked",
                "waiting": "Waiting on customer", "open": "Reopened"}

def TODAY():
    return time.strftime("%Y-%m-%d")

# ---- load the scored queue once ----
def conv(r):
    for k in ("rank", "value_score", "days_quiet", "txns_30d", "txns_90d", "history_txns"):
        r[k] = int(r[k])
    for k in ("score", "usual_gap_days", "rhythm_ratio"):
        r[k] = float(r[k])
    for k in ("eligible", "in_daily_list"):
        r[k] = r[k] == "True"
    r["went_quiet"] = int(float(r["went_quiet"])) if r["went_quiet"] not in ("", None) else None
    return r

with open(OUT / "queue.csv", newline="") as f:
    Q = sorted((conv(r) for r in csv.DictReader(f)), key=lambda r: r["rank"])
BY_ID = {r["masked_id"]: r for r in Q}
BY_TYPE = {t: [r for r in Q if r["type"] == t] for t in TYPES}
NONLEAVE = [r for r in Q if r["type"] != "leave"]
META = json.load(open(OUT / "queue_meta.json"))
TRACE = json.load(open(OUT / "trace.json")) if (OUT / "trace.json").exists() else {}
COMPARE = json.load(open(OUT / "comparison.json")) if (OUT / "comparison.json").exists() else {}
HEALTH = json.load(open(OUT / "data_health.json"))
PARAMS = json.load(open(OUT / "model_params.json")) if (OUT / "model_params.json").exists() else {}
AI_TOOLS = agent_tools.Tools(Q, TRACE, META, COMPARE, HEALTH, PARAMS)
LOCAL_MODEL = CFG.get("local_model", "qwen2.5:3b")   # the model Ollama runs on this laptop
RUNTIME = OUT / "runtime.json"
LIMIT = CFG["daily_limit"]
if RUNTIME.exists():
    LIMIT = json.load(open(RUNTIME)).get("daily_limit", LIMIT)

# Model settings and training facts for Abby. An allowlist on purpose: the hashing salt is never included
MODEL_INFO = {
    "label": META.get("label"), "asof": META.get("asof"), "train_dates": CFG.get("train_dates"),
    "train_rows": META.get("train_rows"), "quiet_days": CFG.get("quiet_days"),
    "replay_roc_auc": META.get("replay_roc_auc"), "features": PARAMS.get("features"),
    "coef": PARAMS.get("coef"), "intercept": PARAMS.get("intercept"),
    "mean": PARAMS.get("mean"), "scale": PARAMS.get("scale"),
    "bands": CFG.get("bands"), "at_risk_bands": CFG.get("at_risk_bands"), "value": CFG.get("value"),
    "confidence": CFG.get("confidence"), "product_window_days": CFG.get("product_window_days"),
    "product_min_events": CFG.get("product_min_events"), "daily_limit": LIMIT,
    "revenue_note": META.get("revenue_note"), "revenue": CFG.get("revenue"),
    "comparison": COMPARE or None,
}

# ---- local records (schema is Postgres-compatible) ----
DB = OUT / "churn404.db"
from contextlib import contextmanager
import threading


_tls = threading.local()


@contextmanager
def db():
    """One database connection per request. A db() block opened inside another one (for example an audit
    write inside a save) reuses the same connection, so the two never fight over the lock.
    Commits on success, rolls back on error, always closes. Waits up to 15 seconds for a lock."""
    outer = getattr(_tls, "conn", None)
    if outer is not None:
        yield outer
        return
    c = sqlite3.connect(DB, timeout=15)
    c.row_factory = sqlite3.Row
    _tls.conn = c
    try:
        yield c
        c.commit()
    except Exception:
        c.rollback()
        raise
    finally:
        _tls.conn = None
        c.close()


with sqlite3.connect(DB, timeout=15) as _w:
    _w.execute("PRAGMA journal_mode=WAL")
_w_closed = True
with db() as c:
    c.execute("""CREATE TABLE IF NOT EXISTS actions (
        id INTEGER PRIMARY KEY AUTOINCREMENT, masked_id TEXT NOT NULL, type TEXT NOT NULL,
        action TEXT NOT NULL, outcome TEXT NOT NULL, staff TEXT NOT NULL, created_at TEXT NOT NULL)""")
    for col in ("reason TEXT", "lost_reason TEXT", "follow_up_date TEXT"):
        try:
            c.execute(f"ALTER TABLE actions ADD COLUMN {col}")
        except sqlite3.OperationalError:
            pass   # column already there
    c.execute("""CREATE TABLE IF NOT EXISTS assignments (
        masked_id TEXT PRIMARY KEY, assignee TEXT NOT NULL, updated_at TEXT NOT NULL)""")
    c.execute("""CREATE TABLE IF NOT EXISTS cases (
        masked_id TEXT PRIMARY KEY, status TEXT NOT NULL, reason TEXT NOT NULL,
        note TEXT NOT NULL DEFAULT '', follow_up_date TEXT, updated_at TEXT NOT NULL, staff TEXT NOT NULL)""")

with db() as c:
    accounts.init(c)
    camp_init(c)
    c.execute("""CREATE TABLE IF NOT EXISTS feedback (
        id INTEGER PRIMARY KEY AUTOINCREMENT, masked_id TEXT NOT NULL, created_at TEXT NOT NULL,
        staff TEXT NOT NULL, branch TEXT NOT NULL, competitor TEXT NOT NULL DEFAULT '',
        influencer TEXT NOT NULL DEFAULT '', tags TEXT NOT NULL DEFAULT '')""")
    try:
        c.execute("ALTER TABLE feedback ADD COLUMN note TEXT NOT NULL DEFAULT ''")
    except sqlite3.OperationalError:
        pass   # column already there
    # Old rows may carry a bank name. Replace it with the neutral label so no bank is shown anywhere.
    c.execute("UPDATE feedback SET competitor='Alternative bank' WHERE competitor!='' AND competitor!='Alternative bank'")

def cases_map():
    with db() as c:
        return {r["masked_id"]: dict(r) for r in c.execute("SELECT * FROM cases")}

def done_ids():
    """Only resolved cases count as done. A logged call alone does not."""
    with db() as c:
        return {r[0] for r in c.execute("SELECT masked_id FROM cases WHERE status='resolved'")}

def is_due(k):
    return bool(k) and k["status"] in ("follow_up", "waiting") and (k["follow_up_date"] or "") <= TODAY()

def actions_for(mid):
    """The last contacts logged for one customer, for Abby."""
    with db() as c:
        return [dict(r) for r in c.execute(
            "SELECT created_at, action, outcome, staff FROM actions WHERE masked_id=? ORDER BY id DESC LIMIT 10", (mid,))]

def assignee_of(mid):
    with db() as c:
        r = c.execute("SELECT assignee FROM assignments WHERE masked_id=?", (mid,)).fetchone()
    return r["assignee"] if r else ""

def out_row(r, done, cm):
    k = cm.get(r["masked_id"])
    d = dict(r)
    d["done"] = r["masked_id"] in done
    d["assignee"] = assignee_of(r["masked_id"])
    d["case"] = {x: k[x] for x in ("status", "reason", "note", "follow_up_date", "updated_at")} if k else None
    d["due"] = is_due(k)
    return d

def meta():
    return {**META, "daily_limit": LIMIT}

def listing(t, limit):
    return NONLEAVE[:limit] if t == "all" else BY_TYPE[t][:limit]

RM_ROLES = ("rm",)
# An RM may only call these. Everything else under /api/ is bank-wide and answers them with 403.
RM_OPEN = {"/api/rm/queue", "/api/rm/followups", "/api/rm/campaign-tasks", "/api/rm/report/activity", "/api/rm/voice", "/api/rm/feedback", "/api/rm/numbers", "/api/rm/report", "/api/settings",
           "/api/rm/assistant/status",
           "/api/agent/status"}
RM_BY_ID = ("/api/customer/", "/api/trace/")    # allowed only for a customer in the RM's own branch


def in_branch(me, mid):
    """The queue row for this customer if it belongs to the RM's branch, otherwise None."""
    row = BY_ID.get(str(mid or ""))
    return row if row and row.get("home_branch") == me.get("branch") else None
RM_FIELDS = ["rank", "masked_id", "segment", "type", "action", "risk_band", "score", "confidence", "reason_1", "reason_2",
             "product_suggestion", "offer_status", "eligible", "blocked_reason", "native_currency",
             "balance_usd_est", "est_annual_revenue_usd", "revenue_pm_usd", "products", "alert", "churn_days",
             "churn_window", "days_quiet", "usual_gap_days", "txns_30d", "txns_90d", "last_txn_date", "signal", "kyc_status", "customer_status"]
_CONTACTS = None


def _cell(v):
    """An empty cell goes out as null; everything else as stored."""
    return None if v in (None, "") else v


def branch_rms(branch):
    """Approved Relationship Managers in a branch, by name. Sets the order customers are dealt in."""
    with db() as c:
        rows = c.execute("SELECT name FROM users WHERE role='rm' AND branch=? AND status='approved' "
                         "ORDER BY username", (branch,)).fetchall()
    return [r["name"] for r in rows]


def deal(branch_rows, rms, claims):
    """Deal the branch's customers out in rank order: RM 1 gets rank 1, RM 2 gets rank 2, and so on.
    A customer an RM has claimed stays with that RM and is skipped in the deal."""
    owner, unclaimed = {}, []
    for r in branch_rows:
        if r["masked_id"] in claims:
            owner[r["masked_id"]] = claims[r["masked_id"]]
        else:
            unclaimed.append(r)
    for i, r in enumerate(unclaimed):
        owner[r["masked_id"]] = rms[i % len(rms)] if rms else ""
    return owner


def rm_queue(me):
    """This RM's share of the branch, ranked. The branch's customers are dealt out between its RMs.
    Branch average (ARPU) and the branch total are for the whole branch. Revenue fields are estimates."""
    branch = sorted([r for r in Q if r.get("home_branch") == me["branch"]], key=lambda r: r["rank"])
    rms = branch_rms(me["branch"])
    with db() as c:
        claims = {r["masked_id"]: r["assignee"] for r in c.execute("SELECT masked_id, assignee FROM assignments")}
    owner = deal(branch, rms, claims)
    mine = [r for r in branch if owner.get(r["masked_id"]) == me["name"]]
    counts = {"all": len(mine), "branch_all": len(branch), "rms_in_branch": len(rms)}
    for t in ("save", "warm", "grow", "leave"):
        counts[t] = sum(1 for r in mine if r.get("type") == t)
    for a in ("30", "60", "90"):
        counts["a" + a] = sum(1 for r in mine if (r.get("alert") or "").split(".")[0] == a)
    revs = [float(r.get("revenue_pm_usd") or 0) for r in branch]
    at_risk = [r for r in mine if r.get("type") in ("save", "warm")]
    return {"branch": me["branch"], "asof": META["asof"], "counts": counts, "daily_limit": LIMIT,
            "arpu_usd_pm": round(sum(revs) / len(revs), 2) if revs else 0,
            "revenue_at_risk_usd_12m": round(sum(float(r.get("est_annual_revenue_usd") or 0) for r in at_risk), 0),
            "estimate_note": "Revenue figures are estimates",
            "rows": [{k: _cell(r.get(k)) for k in RM_FIELDS} for r in mine]}


REPORT_COLS = [("Customer", "masked_id"), ("Segment", "segment"), ("Call type", "type"), ("What to do", "action"),
               ("Days silent", "days_quiet"), ("Silent alert (days)", "alert"), ("Likely to leave", "churn_window"),
               ("Revenue a month USD (est.)", "revenue_pm_usd"), ("Revenue lost in a year if they leave USD (est.)",
               "est_annual_revenue_usd"), ("Products", "products"), ("Suggested product", "product_suggestion"),
               ("Currency", "native_currency")]


def rm_report(me):
    """My high-risk clients (Save now and Keep warm) as CSV, ranked. Masked IDs only, no names or numbers."""
    rows = [r for r in Q if r.get("home_branch") == me["branch"] and r.get("type") in ("save", "warm")]
    label = {"save": "Save now", "warm": "Keep warm"}
    buf = io.StringIO(); w = csv.writer(buf)
    w.writerow([h for h, _ in REPORT_COLS])
    for r in rows:
        w.writerow([label.get(r[k], r[k]) if k == "type" else (r.get(k) or "").split(".")[0] if k == "alert"
                    else r.get(k, "") for _, k in REPORT_COLS])
    return buf.getvalue(), len(rows)


def contacts():
    """Name and mobile only, keyed by masked ID. Read once from the private folder on this laptop."""
    global _CONTACTS
    if _CONTACTS is None:
        p = OUT / "private" / "contacts.csv"
        _CONTACTS = {r["masked_id"]: r for r in csv.DictReader(open(p, encoding="utf-8"))} if p.exists() else {}
    return _CONTACTS


def rm_feedback(me):
    """Everything the RMs in this branch have logged, newest first. Masked IDs only."""
    with db() as c:
        found = [dict(r) for r in c.execute(
            "SELECT id, masked_id, created_at, staff, competitor, influencer, tags, note FROM feedback "
            "WHERE branch = ? ORDER BY id DESC LIMIT 300", (me["branch"],))]
    for r in found:
        r["tags"] = [t for t in r["tags"].split(",") if t]
        r["segment"] = (BY_ID.get(r["masked_id"]) or {}).get("segment", "")
    return {"branch": me["branch"], "rows": found}


def rm_followups(me):
    """Follow-ups in this RM's branch: booked or waiting, with the date they come back. Due ones first."""
    cm = cases_map()
    out = []
    for mid, k in cm.items():
        row = BY_ID.get(mid)
        if not row or row.get("home_branch") != me["branch"]: continue
        if k["status"] not in ("follow_up", "waiting"): continue
        fdate = k.get("follow_up_date") or ""
        out.append({"masked_id": mid, "status": k["status"], "reason": k["reason"], "note": k["note"],
                    "follow_up_date": fdate, "due": fdate <= TODAY(), "segment": row.get("segment"),
                    "risk_band": row.get("risk_band"), "type": row.get("type")})
    out.sort(key=lambda x: (not x["due"], x["follow_up_date"]))
    return {"branch": me["branch"], "rows": out}


def rm_numbers(me):
    """This RM's week: calls logged, customers saved, the estimated revenue kept, and what customers told us.
    Revenue is an estimate. Save rate = saved / (saved + lost) among cases closed this week."""
    cm = cases_map()
    today = TODAY()
    day = datetime.date.fromisoformat(today)
    monday = (day - datetime.timedelta(days=day.weekday())).isoformat()
    mine = [(mid, k) for mid, k in cm.items() if k.get("staff") == me["name"]]
    week = [(mid, k) for mid, k in mine if (k.get("updated_at") or "")[:10] >= monday]
    saved = [(mid, k) for mid, k in week if k["status"] == "resolved" and k["reason"] == "Customer confirmed they are staying"]
    lost = [(mid, k) for mid, k in week if k["status"] == "resolved" and k["reason"] == LEFT_REASON]
    complaints = [(mid, k) for mid, k in week if k["reason"] == COMPLAINT_REASON]
    kept = sum(float(BY_ID[mid].get("est_annual_revenue_usd") or 0) for mid, _ in saved if mid in BY_ID)
    reasons = {}
    for _, k in lost:
        w = lost_reason_of(k)
        reasons[w] = reasons.get(w, 0) + 1
    closed = len(saved) + len(lost)
    return {"week_from": monday, "calls_logged": len(week), "saved": len(saved),
            "revenue_kept_usd_est": round(kept, 2), "estimate_note": "Revenue kept is an estimate",
            "calls_per_day": round(len(week) / (day.weekday() + 1), 1),
            "lost": len(lost), "save_rate_pct": round(100 * len(saved) / closed) if closed else None,
            "complaints": len(complaints), "lost_reasons": reasons}


def api_queue(qs):
    t = qs.get("type", ["all"])[0]
    if t != "all" and t not in TYPES:
        t = "all"
    done, cm = done_ids(), cases_map()
    shown = NONLEAVE[:LIMIT]  # the daily list: top N across all contact types
    counts = {"all": len(Q), **{k: len(v) for k, v in BY_TYPE.items()}}
    m = {**meta(), "list_size": len(shown),
         "done_today": sum(r["masked_id"] in done for r in shown),
         "follow_ups_open": sum(k["status"] in ("follow_up", "waiting") for k in cm.values()),
         "follow_ups_due": sum(is_due(k) for k in cm.values())}
    rows = [out_row(r, done, cm) for r in listing(t, LIMIT)]
    rows.sort(key=lambda d: 0 if d["due"] else 1)  # follow-ups that are due float to the top, rank order otherwise
    return {"meta": m, "counts": counts, "rows": rows}

def api_customers(qs):
    s = qs.get("q", [""])[0].strip().lower()
    done, cm = done_ids(), cases_map()
    rows = [r for r in Q if not s or s in r["masked_id"]][:100]
    return {"rows": [out_row(r, done, cm) for r in rows]}

def api_results():
    done, cm = done_ids(), cases_map()
    shown = NONLEAVE[:LIMIT]  # today's list
    bars, to_do = {}, 0
    for t in ("save", "warm", "grow"):
        ids = {r["masked_id"] for r in shown if r["type"] == t}
        d = len(ids & done)
        bars[t] = {"done": d, "total": len(ids)}
        to_do += len(ids) - d
    queue = {}
    for t in ("save", "warm", "grow"):
        ids = [r["masked_id"] for r in BY_TYPE[t]]
        queue[t] = {"total": len(ids),
                    "resolved": sum(i in done for i in ids),
                    "follow_up": sum(i in cm and cm[i]["status"] in ("follow_up", "waiting") for i in ids)}
    return {"closed": sum(r["masked_id"] in done for r in shown), "to_do": to_do, "bars": bars,
            "queue": queue, "blocked": sum(r["offer_status"] == "blocked" for r in shown)}

def api_actions():
    with db() as c:
        rows = [dict(r) for r in c.execute("SELECT * FROM actions ORDER BY id DESC LIMIT 200")]
    return {"rows": rows}

def save_action(r, body, staff=STAFF):
    """Validate and save one contact. Returns (code, body)."""
    status = str(body.get("status") or "open")
    reason = str(body.get("reason") or "").strip()[:80]
    note = str(body.get("note") or "").strip()[:200]
    fdate = str(body.get("follow_up_date") or "").strip()
    lost = ""

    if status not in ACTION_LABEL:
        return 400, {"error": "unknown status"}
    if status == "resolved":
        if reason not in RESOLVE_REASONS:
            return 400, {"error": "choose a reason to close the case"}
        fdate = ""
    elif status in ("follow_up", "waiting"):
        if reason not in KEEP_OPEN_REASONS:
            return 400, {"error": "choose what the next step is"}
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", fdate) or fdate < TODAY():
            return 400, {"error": "pick a follow-up date from today onwards"}
    else:  # reopen
        reason, note, fdate = "", "", ""
    if reason == "Other" and not note:
        return 400, {"error": "type what happened"}
    if reason == COMPLAINT_REASON and not note:
        return 400, {"error": "describe the complaint"}
    if status == "resolved" and reason == LEFT_REASON:
        lost = str(body.get("lost_reason") or "").strip()
        if lost not in LOST_REASONS:
            return 400, {"error": "choose why the customer is leaving"}
        if lost == "Other" and not note:
            return 400, {"error": "type what happened"}
        note = (lost + (NOTE_SEP + note if note else ""))[:200]

    now = time.strftime("%Y-%m-%d %H:%M:%S")
    with db() as c:
        if status == "open":
            c.execute("DELETE FROM cases WHERE masked_id=?", (r["masked_id"],))
        else:
            c.execute("""INSERT INTO cases (masked_id,status,reason,note,follow_up_date,updated_at,staff)
                         VALUES (?,?,?,?,?,?,?)
                         ON CONFLICT(masked_id) DO UPDATE SET status=excluded.status, reason=excluded.reason,
                         note=excluded.note, follow_up_date=excluded.follow_up_date,
                         updated_at=excluded.updated_at, staff=excluded.staff""",
                      (r["masked_id"], status, reason, note, fdate or None, now, staff))
        outcome = (reason + (f": {note}" if note else "")) or "Reopened"
        c.execute("""INSERT INTO actions (masked_id,type,action,outcome,staff,created_at,reason,lost_reason,follow_up_date)
                     VALUES (?,?,?,?,?,?,?,?,?)""",
                  (r["masked_id"], r["type"], ACTION_LABEL[status], outcome, staff, now,
                   reason or None, lost or None, fdate or None))
    return 200, {"ok": True, "status": status}

def feedback_summary():
    """Customer voice across the bank, for Marketing. Counts only, masked IDs never leave the server."""
    with db() as c:
        rows = [dict(r) for r in c.execute("SELECT masked_id, staff, competitor, influencer, tags FROM feedback")]
    def tally(key_fn):
        out = {}
        for r in rows:
            for k in key_fn(r):
                if k:
                    out[k] = out.get(k, 0) + 1
        return dict(sorted(out.items(), key=lambda kv: -kv[1]))
    def cross(a, b):   # e.g. influencer -> {competitor: count}
        out = {}
        for r in rows:
            for k in b(r):
                if r[a] and k:
                    out.setdefault(r[a], {})
                    out[r[a]][k] = out[r[a]].get(k, 0) + 1
        return out
    tags_of = lambda r: r["tags"].split(",")
    seg = lambda r: [BY_ID[r["masked_id"]].get("segment")] if r["masked_id"] in BY_ID else []
    cur = lambda r: [BY_ID[r["masked_id"]].get("native_currency")] if r["masked_id"] in BY_ID else []
    return {"total": len(rows),
            "by_competitor": tally(lambda r: [r["competitor"]]),
            "by_influencer": tally(lambda r: [r["influencer"]]),
            "by_tag": tally(lambda r: r["tags"].split(",")),
            "by_segment": tally(seg), "by_currency": tally(cur),
            "inf_x_comp": cross("influencer", lambda r: [r["competitor"]]),
            "inf_x_tag": cross("influencer", tags_of),
            "comp_x_tag": cross("competitor", tags_of),
            "demo_rows": sum(1 for r in rows if r.get("staff") == "DEMO"),
            "note": "Age bands need date of birth, which is not in the queue yet."}


def feedback_entries():
    """Every logged feedback line, newest first, for the Marketing HoD. Masked IDs only, never names."""
    with db() as c:
        rows = [dict(r) for r in c.execute(
            "SELECT id, masked_id, created_at, staff, branch, competitor, influencer, tags, note "
            "FROM feedback ORDER BY id DESC LIMIT 500")]
    for r in rows:
        r["tags"] = [t for t in r["tags"].split(",") if t]
        r["segment"] = (BY_ID.get(r["masked_id"]) or {}).get("segment", "")
    return {"rows": rows}


# ---- Marketing HoD: bank-wide, counts only. Audience files carry masked IDs, never names. ----
# The real BancABC products. Nothing outside this list is ever shown to Marketing.
REAL_PRODUCTS = ["Savings", "Current (Gold)", "Fixed Deposit", "Student", "Multi-Currency Visa", "Visa Travel",
                 "Salary-Based Loan", "School Fees Loan", "City Hopper", "Receiving remittances"]
# The model's own product labels, translated to what BancABC really sells. Edit here if the bank's mapping differs.
PRODUCT_MAP = {"Foreign Currency Account": "Multi-Currency Visa",
               "Fixed Deposit Account": "Fixed Deposit"}
# Products with no signal in the transaction data yet. "Receiving remittances" can only come from RM feedback.
AUDIENCES = [
    ("save", "Save now", "Customers most likely to go quiet. For retention campaigns and to back up RM calls."),
    ("warm", "Keep warm", "Customers starting to drift. A light, approved message to restart contact."),
    ("silent30", "Silent 30 days", "Reached the 30-day silent alert, not yet 60."),
    ("silent60", "Silent 60 days", "Reached the 60-day silent alert, not yet 90."),
    ("silent90", "Silent 90 days", "Reached the 90-day silent alert. Closest to lost."),
    ("valuable_at_risk", "High-value, at risk", "Save now and Keep warm customers in the top quarter by value score."),
    ("cross_sell", "Cross-sell, ready", "Stable customers with an eligible product. Blocked offers are left out."),
]
AUD_COLS = [("Customer", "masked_id"), ("Branch", "home_branch"), ("Segment", "segment"), ("Call type", "type"),
            ("Risk band", "risk_band"), ("Days silent", "days_quiet"), ("Silent alert (days)", "alert"),
            ("Likely to leave", "churn_window"), ("Currency", "native_currency"),
            ("Revenue a month USD (est.)", "revenue_pm_usd"),
            ("Revenue at risk in a year USD (est.)", "est_annual_revenue_usd"), ("Suggested product", "product")]
TYPE_LABEL = {"save": "Save now", "warm": "Keep warm", "grow": "Grow", "leave": "Leave alone"}


def _f(v):
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


def _alert(r):
    return (r.get("alert") or "").split(".")[0]


def mk_product(r):
    """The real BancABC product behind the model's suggestion, or '' if there is none."""
    x = (r.get("product_suggestion") or "").strip()
    return PRODUCT_MAP.get(x, x if x in REAL_PRODUCTS else "")


def mk_suppressed():
    """Never put these in a campaign: customers who asked to leave, and anyone with a complaint on file."""
    return {m for m, k in cases_map().items()
            if (k["status"] == "resolved" and k["reason"] == LEFT_REASON) or k["reason"] == COMPLAINT_REASON}


def mk_pick(kind, branch="", product=""):
    """The customers in one audience, or None for an unknown audience."""
    vals = sorted(r["value_score"] for r in Q)
    hi = vals[int(len(vals) * 0.75)] if vals else 0
    risky = ("save", "warm")
    rules = {
        "save": lambda r: r["type"] == "save",
        "warm": lambda r: r["type"] == "warm",
        "silent30": lambda r: r["type"] in risky and _alert(r) == "30",
        "silent60": lambda r: r["type"] in risky and _alert(r) == "60",
        "silent90": lambda r: r["type"] in risky and _alert(r) == "90",
        "valuable_at_risk": lambda r: r["type"] in risky and r["value_score"] >= hi,
        "cross_sell": lambda r: (r["type"] in ("save", "grow") and r.get("offer_status") != "blocked" and bool(mk_product(r))
                                 and (not product or mk_product(r) == product)),
    }
    rule = rules.get(kind)
    if not rule:
        return None
    skip = mk_suppressed()
    return [r for r in Q if rule(r) and r["masked_id"] not in skip and (not branch or r.get("home_branch") == branch)]


def mk_audience_list(branch=""):
    out = []
    for key, label, desc in AUDIENCES:
        rows = mk_pick(key, branch)
        out.append({"key": key, "label": label, "desc": desc, "customers": len(rows),
                    "revenue_usd_12m_est": round(sum(_f(r.get("est_annual_revenue_usd")) for r in rows))})
    return {"audiences": out, "suppressed": len(mk_suppressed()),
            "branches": sorted({r.get("home_branch") for r in Q if r.get("home_branch")}),
            "note": "Masked IDs only. Customers who asked to leave or raised a complaint are left out. Revenue figures are estimates."}


def mk_csv(rows):
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow([h for h, _ in AUD_COLS])
    for r in rows:
        d = dict(r, type=TYPE_LABEL.get(r["type"], r["type"]), alert=_alert(r), product=mk_product(r))
        w.writerow([d.get(k, "") if d.get(k) is not None else "" for _, k in AUD_COLS])
    return buf.getvalue()


def marketing_overview():
    """Every branch at once: where risk and revenue sit, how outcomes are going, what is working, who is leaving."""
    cm = cases_map()
    br, sg, band, types = {}, {}, {}, {}
    base = lambda: {"customers": 0, "save": 0, "warm": 0, "grow": 0, "leave": 0, "at_risk_rev": 0.0, "saved": 0, "lost": 0}
    for r in Q:
        b = r.get("home_branch") or "Unassigned"
        s = r.get("segment") or "Unknown"
        types[r["type"]] = types.get(r["type"], 0) + 1
        band[r.get("risk_band") or "Unknown"] = band.get(r.get("risk_band") or "Unknown", 0) + 1
        for d, k in ((br, b), (sg, s)):
            x = d.setdefault(k, base())
            x["customers"] += 1
            x[r["type"]] += 1
            if r["type"] in ("save", "warm"):
                x["at_risk_rev"] += _f(r.get("est_annual_revenue_usd"))
    o = {"saved": 0, "lost": 0, "fixed": 0, "no_response": 0, "follow_ups_open": 0, "follow_ups_due": 0,
         "complaints": 0, "revenue_kept_usd_est": 0.0, "revenue_lost_usd_est": 0.0}
    reasons, lost_by_branch = {}, {}
    for mid, k in cm.items():
        r = BY_ID.get(mid)
        if not r:
            continue
        b, s, rev = r.get("home_branch") or "Unassigned", r.get("segment") or "Unknown", _f(r.get("est_annual_revenue_usd"))
        if k["reason"] == COMPLAINT_REASON:
            o["complaints"] += 1
        if k["status"] in ("follow_up", "waiting"):
            o["follow_ups_open"] += 1
            o["follow_ups_due"] += 1 if is_due(k) else 0
        elif k["status"] == "resolved":
            if k["reason"] == "Customer confirmed they are staying":
                o["saved"] += 1; o["revenue_kept_usd_est"] += rev; br[b]["saved"] += 1; sg[s]["saved"] += 1
            elif k["reason"] == LEFT_REASON:
                o["lost"] += 1; o["revenue_lost_usd_est"] += rev; br[b]["lost"] += 1; sg[s]["lost"] += 1
                w = lost_reason_of(k)
                reasons[w] = reasons.get(w, 0) + 1
                lost_by_branch.setdefault(b, {})
                lost_by_branch[b][w] = lost_by_branch[b].get(w, 0) + 1
            elif k["reason"] == "Problem fixed":
                o["fixed"] += 1
            elif k["reason"] == "No response after 3 attempts":
                o["no_response"] += 1
    closed = o["saved"] + o["lost"]
    o["save_rate_pct"] = round(100 * o["saved"] / closed) if closed else None
    o["revenue_kept_usd_est"] = round(o["revenue_kept_usd_est"])
    o["revenue_lost_usd_est"] = round(o["revenue_lost_usd_est"])
    rate = lambda x: round(100 * x["saved"] / (x["saved"] + x["lost"])) if x["saved"] + x["lost"] else None
    def rows(d, label):
        out = [{label: k, **v, "at_risk_rev": round(v["at_risk_rev"]), "save_rate_pct": rate(v)} for k, v in d.items()]
        return sorted(out, key=lambda x: -x["at_risk_rev"])
    at_risk_rev = sum(v["at_risk_rev"] for v in br.values())
    return {"asof": META.get("asof"), "label": META.get("label"), "customers": len(Q), "by_type": types,
            "at_risk": types.get("save", 0) + types.get("warm", 0), "revenue_at_risk_usd_12m": round(at_risk_rev),
            "by_band": band,
            "alerts": {a: sum(1 for r in Q if _alert(r) == a and r["type"] in ("save", "warm")) for a in ("30", "60", "90")},
            "branches": rows(br, "branch"), "segments": rows(sg, "segment"), "outcomes": o,
            "leaving": {"total": o["lost"], "revenue_lost_usd_est": o["revenue_lost_usd_est"], "reasons": dict(sorted(reasons.items(), key=lambda kv: -kv[1])),
                        "by_branch": lost_by_branch, "reason_order": LOST_REASONS + ["Not recorded"]},
            "estimate_note": "Revenue figures are estimates. Save rate = saved / (saved + lost) among closed cases."}


def marketing_report():
    """Counts only, no money. At-risk rate = (Save now + Keep warm) / customers watched, per segment, currency and branch.
    This is the model's prediction for the as-of date, not recorded churn."""
    def tab(key, empty):
        d = {}
        for r in Q:
            x = d.setdefault(r.get(key) or empty, {"customers": 0, "save": 0, "warm": 0, "s30": 0, "s60": 0, "s90": 0})
            x["customers"] += 1
            if r["type"] in ("save", "warm"):
                x[r["type"]] += 1
                a = _alert(r)
                if a in ("30", "60", "90"):
                    x["s" + a] += 1
        out = [{"name": k, **v, "at_risk": v["save"] + v["warm"],
                "at_risk_pct": round(100 * (v["save"] + v["warm"]) / v["customers"], 1) if v["customers"] else None}
               for k, v in d.items()]
        return sorted(out, key=lambda x: -x["customers"])
    types = {t: len(BY_TYPE[t]) for t in TYPES}
    risk = types["save"] + types["warm"]
    return {"asof": META.get("asof"), "label": META.get("label"), "customers": len(Q), "by_type": types,
            "at_risk": risk, "at_risk_pct": round(100 * risk / len(Q), 1) if Q else None,
            "alerts": {a: sum(1 for r in Q if _alert(r) == a and r["type"] in ("save", "warm")) for a in ("30", "60", "90")},
            "segments": tab("segment", "Unknown"), "currencies": tab("native_currency", "Unknown"),
            "branches": tab("home_branch", "Unassigned"),
            "note": "Counts only. At-risk means Save now or Keep warm: the model's prediction as of the date shown, not recorded churn."}


def marketing_report_csv():
    rep = marketing_report()
    buf = io.StringIO(); w = csv.writer(buf)
    w.writerow(["Churn404 summary report"]); w.writerow(["As of", rep["asof"] or ""]); w.writerow(["Made on", TODAY()])
    w.writerow(["Customers watched", rep["customers"]]); w.writerow(["At risk (Save now + Keep warm)", rep["at_risk"]])
    w.writerow(["Silent 30 / 60 / 90 days (at risk)", " / ".join(str(rep["alerts"][a]) for a in ("30", "60", "90"))])
    w.writerow([rep["note"]]); w.writerow([])
    w.writerow(["Group", "Name", "Customers", "Save now", "Keep warm", "At risk", "At-risk %", "Silent 30", "Silent 60", "Silent 90"])
    for g, k in (("Segment", "segments"), ("Currency", "currencies"), ("Branch", "branches")):
        for x in rep[k]:
            w.writerow([g, x["name"], x["customers"], x["save"], x["warm"], x["at_risk"], x["at_risk_pct"], x["s30"], x["s60"], x["s90"]])
    return buf.getvalue()


# ===== REPORTS (merged from reports.py) =====
# Period reports for Marketing. Counts, rates and ESTIMATED revenue only. Reads output/activity.csv
# (built once by tools/build_activity.py: anonymous codes, no amounts) plus the queue and the action tables.
# pandas is needed for the activity reports only; the rest of the server stays standard library.
try:
    import pandas as pd
except ImportError:
    pd = None
RPT_KINDS = [
    {"id": "summary", "title": "Management summary", "about": "Key figures for the period, at a glance"},
    {"id": "activity", "title": "Customer activity", "about": "Transactions and active customers by type, currency, channel, branch and segment"},
    {"id": "silent", "title": "Silent customers (30/60/90) and trend", "about": "Who has gone quiet, by segment, currency and branch, with a 7-month trend"},
    {"id": "risk", "title": "At-risk customers and revenue", "about": "Save now and Keep warm by segment, currency and branch, with estimated revenue at risk"},
    {"id": "work", "title": "Staff work and campaigns", "about": "Calls made, outcomes recorded and campaign results"},
]
RPT_PERIODS = ["daily", "weekly", "monthly", "quarterly", "custom"]
rpt_cache = {"key": None, "df": None}


# ---------- helpers ----------
def rpt_num(x, d=0.0):
    try:
        return float(x)
    except (TypeError, ValueError):
        return d


def rpt_chg(a, b):
    return "" if not b else f"{(a - b) / b * 100:+.1f}%"


def rpt_pct(a, b):
    return "" if not b else f"{100 * a / b:.1f}%"


def rpt_d(ts):
    return pd.Timestamp(ts).strftime("%Y-%m-%d")


def rpt_assumptions():
    rv = CFG.get("revenue", {})
    return float(rv.get("margin_pct", 2.0)), float(rv.get("monthly_fee_usd", 1.0))


def rpt_activity():
    """Customer-initiated rows only (service fees are not customer activity), sorted by date."""
    p = OUT / "activity.csv"
    if not p.exists():
        return None
    key = (str(p), p.stat().st_mtime)
    if rpt_cache["key"] != key:
        df = pd.read_csv(p, parse_dates=["date"], low_memory=False)
        df = df[df["type"].astype(str).str.upper().str.strip() != "SERVICE FEE"]
        for c in df.columns:
            if df[c].dtype == object:
                df[c] = df[c].astype("category")
        rpt_cache["df"] = df.sort_values("date", kind="stable").reset_index(drop=True)
        rpt_cache["key"] = key
    return rpt_cache["df"]


def rpt_period(kind, anchor, start, end, asof):
    if kind == "custom" and start and end:
        s, e = pd.Timestamp(start), pd.Timestamp(end)
        if s > e:
            s, e = e, s
    else:
        a = pd.Timestamp(anchor) if anchor else None
        if kind == "daily":
            a = a or asof
            s = e = a
        elif kind == "weekly":
            a = a or asof
            e, s = a, a - pd.Timedelta(days=6)
        elif kind == "monthly":
            a = a or (asof.replace(day=1) - pd.Timedelta(days=1))
            s = a.replace(day=1)
            e = s + pd.offsets.MonthEnd(0)
        else:  # quarterly
            a = a or ((asof.replace(month=(asof.month - 1) // 3 * 3 + 1, day=1)) - pd.Timedelta(days=1))
            s = a.replace(month=(a.month - 1) // 3 * 3 + 1, day=1)
            e = s + pd.offsets.QuarterEnd(0)
    e = min(e, asof)                     # the demo never looks past the replay date
    s = min(s, e)
    n = (e - s).days + 1
    pe = s - pd.Timedelta(days=1)
    ps = pe - pd.Timedelta(days=n - 1)
    return s, e, ps, pe, n


# ---------- activity ----------
def rpt_slice(df, s, e):
    return df[(df["date"] >= s) & (df["date"] <= e)]


def rpt_by(df, dfp, col, label):
    if col not in df:
        return None
    a = df.groupby(col, observed=True).agg(tx=("customer", "size"), cu=("customer", "nunique"))
    b = dfp.groupby(col, observed=True).size().rename("ptx")
    t = a.join(b, how="left").fillna(0).sort_values("tx", ascending=False)
    rows = [[str(i), int(r.tx), int(r.cu), int(r.ptx), rpt_chg(r.tx, r.ptx)] for i, r in t.iterrows()]
    return {"title": f"By {label}", "columns": [label.capitalize(), "Transactions", "Active customers",
                                                "Previous period", "Change"], "rows": rows}


def rpt_activity_sections(df, s, e, ps, pe, full=True):
    cur, prev = rpt_slice(df, s, e), rpt_slice(df, ps, pe)
    tot = {"title": "Totals", "columns": ["Measure", "This period", "Previous period", "Change"], "rows": [
        ["Customer transactions", len(cur), len(prev), rpt_chg(len(cur), len(prev))],
        ["Active customers", cur["customer"].nunique(), prev["customer"].nunique(),
         rpt_chg(cur["customer"].nunique(), prev["customer"].nunique())],
        ["Active accounts", cur["account"].nunique(), prev["account"].nunique(),
         rpt_chg(cur["account"].nunique(), prev["account"].nunique())],
    ]}
    out = [tot]
    if full:
        for col, label in (("type", "transaction type"), ("currency", "currency"), ("channel", "channel"),
                           ("branch", "branch"), ("segment", "segment")):
            sec = rpt_by(cur, prev, col, label)
            if sec:
                out.append(sec)
    return out


# ---------- silent customers ----------
def rpt_last_rows(df, T):
    i = df["date"].searchsorted(T, side="right")
    return df.iloc[:i].drop_duplicates("customer", keep="last")


def rpt_silent_counts(last, T, window=180):
    days = (T - last["date"]).dt.days
    m = days <= window
    base, d = last[m], days[m]
    return base, d, [int((d >= n).sum()) for n in (30, 60, 90)]


def rpt_silent_sections(df, asof):
    out = []
    trend = []
    for k in range(6, -1, -1):
        m = asof.replace(day=1) - pd.DateOffset(months=k)
        T = min(m + pd.offsets.MonthEnd(0), asof)
        base, d, (a, b, c) = rpt_silent_counts(rpt_last_rows(df, T), T)
        trend.append([m.strftime("%b %Y"), rpt_d(T), len(base), a, b, c, rpt_pct(c, len(base))])
    out.append({"title": "Trend: silent customers at each month end",
                "note": "Base = customers with a transaction in the 180 days up to that date. "
                        "30+/60+/90+ = no customer transaction for at least that many days. "
                        "Counts are cumulative (90+ is also in 60+ and 30+).",
                "columns": ["Month", "As of", "Customers watched", "Silent 30+", "Silent 60+", "Silent 90+",
                            "Silent 90+ share"], "rows": trend})
    base, d, tot = rpt_silent_counts(rpt_last_rows(df, asof), asof)
    base = base.assign(_d=d.values)
    for col, label in (("segment", "Segment"), ("native_currency", "Currency"), ("branch", "Branch")):
        if col not in base:
            continue
        rows = []
        for k, g in base.groupby(col, observed=True):
            rows.append([str(k), len(g), int((g["_d"] >= 30).sum()), int((g["_d"] >= 60).sum()),
                         int((g["_d"] >= 90).sum()), rpt_pct(int((g["_d"] >= 90).sum()), len(g))])
        rows.sort(key=lambda r: -r[1])
        rows.append(["All", len(base), *tot, rpt_pct(tot[2], len(base))])
        out.append({"title": f"Silent customers by {label.lower()} as of {rpt_d(asof)}",
                    "columns": [label, "Customers watched", "Silent 30+", "Silent 60+", "Silent 90+",
                                "Silent 90+ share"], "rows": rows})
    return out


# ---------- at risk + estimated revenue (from the queue) ----------
def rpt_snap(Q, alert, key, empty, label):
    d = {}
    for r in Q:
        x = d.setdefault(r.get(key) or empty, dict(n=0, save=0, warm=0, s30=0, s60=0, s90=0, arpu=0.0, rr=0.0))
        x["n"] += 1
        x["arpu"] += rpt_num(r.get("revenue_pm_usd"))
        if r.get("type") in ("save", "warm"):
            x[r["type"]] += 1
            x["rr"] += rpt_num(r.get("est_annual_revenue_usd"))
            a = alert(r)
            if a in ("30", "60", "90"):
                x["s" + a] += 1

    def row(k, v):
        risk = v["save"] + v["warm"]
        return [k, v["n"], v["save"], v["warm"], risk, rpt_pct(risk, v["n"]),
                round(v["arpu"] / v["n"], 2) if v["n"] else 0, round(v["rr"]), v["s30"], v["s60"], v["s90"]]

    rows = sorted((row(k, v) for k, v in d.items()), key=lambda r: -r[7])
    tot = {k: sum(v[k] for v in d.values()) for k in ("n", "save", "warm", "s30", "s60", "s90", "arpu", "rr")}
    rows.append(row("All", tot))
    return {"title": f"By {label.lower()}",
            "columns": [label, "Customers", "Save now", "Keep warm", "At risk", "Share flagged",
                        "Avg revenue / customer / month (USD, est.)", "Revenue at risk / year (USD, est.)",
                        "Silent 30", "Silent 60", "Silent 90"], "rows": rows}


# ---------- staff work ----------
def rpt_work_sections(db, s, e):
    out, note = [], ""
    try:
        with db() as c:
            q = "SELECT type, action, outcome, COUNT(*) FROM actions {w} GROUP BY type, action, outcome ORDER BY 4 DESC"
            rows = c.execute(q.format(w="WHERE substr(created_at,1,10) BETWEEN ? AND ?"), (rpt_d(s), rpt_d(e))).fetchall()
            if not rows:
                rows = c.execute(q.format(w="")).fetchall()
                note = "No staff actions are dated inside this period, so all recorded actions are shown."
            out.append({"title": "Staff actions and outcomes", "note": note,
                        "columns": ["Customer type", "Action", "Outcome", "Count"],
                        "rows": [list(r) for r in rows]})
            q = ("SELECT cp.name, ct.outcome, COUNT(*) FROM campaign_tasks ct JOIN campaigns cp ON cp.id=ct.campaign_id "
                 "WHERE ct.status != 'open' {w} GROUP BY cp.name, ct.outcome ORDER BY 1, 3 DESC")
            rows = c.execute(q.format(w="AND substr(ct.done_at,1,10) BETWEEN ? AND ?"), (rpt_d(s), rpt_d(e))).fetchall()
            n2 = ""
            if not rows:
                rows = c.execute(q.format(w="")).fetchall()
                n2 = "No campaign calls are dated inside this period, so all completed campaign calls are shown."
            out.append({"title": "Campaign calls by outcome", "note": n2,
                        "columns": ["Campaign", "Outcome", "Count"], "rows": [list(r) for r in rows]})
    except Exception as ex:  # keep the page alive if a table is missing
        out.append({"title": "Staff work", "note": f"Could not read the action records: {ex}", "columns": [], "rows": []})
    return out


# ---------- main entry ----------
def rpt_build(params):
    if pd is None:
        return {"kind": "summary", "title": "Reports", "asof": "", "made": TODAY(), "period": {"type": "", "start": "", "end": "", "days": 0, "prev_start": "", "prev_end": ""},
                "notes": [], "kinds": RPT_KINDS, "periods": RPT_PERIODS,
                "sections": [{"title": "pandas is not installed", "columns": [], "rows": [],
                              "note": "Reports need pandas. Run: pip install pandas   then restart the server."}]}
    kind = params.get("kind", "summary")
    if kind not in {k["id"] for k in RPT_KINDS}:
        kind = "summary"
    per = params.get("period", "monthly")
    per = per if per in RPT_PERIODS else "monthly"
    asof = pd.Timestamp(META.get("asof") or rpt_d(pd.Timestamp.today()))
    s, e, ps, pe, n = rpt_period(per, params.get("anchor"), params.get("start"), params.get("end"), asof)
    title = next(k["title"] for k in RPT_KINDS if k["id"] == kind)
    margin, fee = rpt_assumptions()
    notes = [
        "Quiet means no customer transaction for the stated number of days. It does not mean the customer left the bank.",
        f"Revenue figures are ESTIMATES, not bank accounts: {margin:g}% margin on the customer's balance plus "
        f"USD {fee:g} per product per month. The supplied balances look computer-generated, so treat the dollar "
        "amounts as illustrative; the comparisons between groups are what matter.",
        f"The system is replaying {rpt_d(asof)}. Periods end on or before that date.",
    ]
    rep = {"kind": kind, "title": title, "asof": rpt_d(asof), "made": TODAY(),
           "period": {"type": per, "start": rpt_d(s), "end": rpt_d(e), "days": n, "prev_start": rpt_d(ps), "prev_end": rpt_d(pe)},
           "notes": notes, "sections": [], "kinds": RPT_KINDS, "periods": RPT_PERIODS}
    df = rpt_activity()
    need_df = kind in ("summary", "activity", "silent")
    if need_df and df is None:
        rep["sections"].append({"title": "Activity data not built yet", "columns": [], "rows": [],
                                "note": "Run: python3 tools/build_activity.py   (one time, about a minute)."})
        df = None
    S = rep["sections"]
    if kind == "summary":
        if df is not None:
            S += rpt_activity_sections(df, s, e, ps, pe, full=False)
            base, d, tot = rpt_silent_counts(rpt_last_rows(df, e), e)
            S.append({"title": f"Silent customers as of {rpt_d(e)}", "columns": ["Measure", "Customers"], "rows": [
                ["Customers watched (active in the last 180 days)", len(base)], ["Silent 30+ days", tot[0]],
                ["Silent 60+ days", tot[1]], ["Silent 90+ days", tot[2]]]})
        risk = [r for r in Q if r.get("type") in ("save", "warm")]
        S.append({"title": f"Today's flagged customers (model view as of {rpt_d(asof)})",
                  "columns": ["Measure", "Value"], "rows": [
                      ["Customers scored", len(Q)],
                      ["Save now", sum(1 for r in Q if r.get("type") == "save")],
                      ["Keep warm", sum(1 for r in Q if r.get("type") == "warm")],
                      ["Share flagged", rpt_pct(len(risk), len(Q))],
                      ["Estimated revenue at risk per year (USD)", round(sum(rpt_num(r.get("est_annual_revenue_usd")) for r in risk))],
                      ["Estimated average revenue per customer per month (USD)",
                       round(sum(rpt_num(r.get("revenue_pm_usd")) for r in Q) / len(Q), 2) if Q else 0]]})
    elif kind == "activity" and df is not None:
        S += rpt_activity_sections(df, s, e, ps, pe)
    elif kind == "silent" and df is not None:
        S += rpt_silent_sections(df, asof)
        rep["notes"].append("Every customer in this file has a capped history, so silence rises late in the year "
                            "mostly because histories end, not because behaviour changed.")
    elif kind == "risk":
        for key, empty, label in (("segment", "Unknown", "Segment"), ("native_currency", "Unknown", "Currency"),
                                  ("home_branch", "Unassigned", "Branch")):
            S.append(rpt_snap(Q, _alert, key, empty, label))
        rep["notes"].append("At risk = Save now plus Keep warm: the model's view as of the replay date, not recorded churn.")
    elif kind == "work":
        S += rpt_work_sections(db, s, e)
    return rep


def rpt_csv(rep):
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow([f"Churn404 report: {rep['title']}"])
    p = rep["period"]
    w.writerow(["Period", f"{p['start']} to {p['end']}", f"({p['days']} days)"])
    w.writerow(["As of", rep["asof"], "Made on", rep["made"]])
    for n in rep["notes"]:
        w.writerow(["Note", n])
    for sec in rep["sections"]:
        w.writerow([])
        w.writerow([sec["title"]])
        if sec.get("note"):
            w.writerow([sec["note"]])
        if sec["columns"]:
            w.writerow(sec["columns"])
        for r in sec["rows"]:
            w.writerow(r)
    return buf.getvalue()


def marketing_products():
    """Cross-sell, using only real BancABC products. Counts of eligible and blocked customers per product."""
    skip = mk_suppressed()
    rows = {p: {"product": p, "customers": 0, "blocked": 0, "value_sum": 0, "source": "none"} for p in REAL_PRODUCTS}
    for p in set(PRODUCT_MAP.values()):
        rows[p]["source"] = "transactions"
    rows["Receiving remittances"]["source"] = "rm_feedback"
    unmapped = 0
    for r in Q:
        if r["type"] not in ("save", "grow") or r["masked_id"] in skip:
            continue
        raw = (r.get("product_suggestion") or r.get("blocked_offer") or "").strip()
        p = PRODUCT_MAP.get(raw, raw if raw in REAL_PRODUCTS else None)
        if not p:
            unmapped += 1 if raw else 0
            continue
        if r.get("offer_status") == "blocked":
            rows[p]["blocked"] += 1
        else:
            rows[p]["customers"] += 1
            rows[p]["value_sum"] += r["value_score"]
    with db() as c:
        fb = [dict(x) for x in c.execute("SELECT influencer, tags FROM feedback")]
    remit = sum(1 for x in fb if "Remittances" in (x["tags"] or "").split(",") or x["influencer"] == "Family abroad")
    out = []
    for p in REAL_PRODUCTS:
        x = rows[p]
        x["avg_value"] = round(x.pop("value_sum") / x["customers"]) if x["customers"] else None
        if p == "Receiving remittances":
            x["feedback_entries"] = remit
        out.append(x)
    return {"products": out, "unmapped_suggestions": unmapped, "feedback_entries": len(fb),
            "note": "The transaction data cannot see who receives remittances. Only RM feedback can."}


def build_eod_html():
    """A printable end-of-day summary for today's list. Masked IDs only."""
    done, cm = done_ids(), cases_map()
    shown = NONLEAVE[:LIMIT]
    today = TODAY()
    label = {"save": "Save now", "warm": "Keep warm", "grow": "Grow", "leave": "Leave alone"}
    closed = [r for r in shown if r["masked_id"] in done]
    still_open = [r for r in shown if r["masked_id"] not in done]
    blocked = [r for r in shown if r["offer_status"] == "blocked"]
    fups = sorted(((m, k) for m, k in cm.items() if k["status"] in ("follow_up", "waiting")),
                  key=lambda x: x[1]["follow_up_date"] or "")
    due = [(m, k) for m, k in fups if (k["follow_up_date"] or "") <= today]
    coming = [(m, k) for m, k in fups if (k["follow_up_date"] or "") > today]
    with db() as c:
        logged = c.execute("SELECT COUNT(*) FROM actions WHERE created_at LIKE ?", (today + "%",)).fetchone()[0]
    E = lambda x: escape(str(x))
    note = lambda k: f" · {E(k['note'])}" if k["note"] else ""
    def ul(items, empty):
        return ("<ul>" + "".join(f"<li>{i}</li>" for i in items) + "</ul>") if items else f'<p class="empty">{empty}</p>'
    def fup_item(m, k):
        kind = "Waiting on customer" if k["status"] == "waiting" else "Follow-up"
        return f"<b>{E(m)}</b> · {E(k['follow_up_date'])} · {kind}{note(k)}"
    stats = [("Closed today", len(closed)), ("Still open", len(still_open)),
             ("Due now or overdue", len(due)), ("Coming up", len(coming)),
             ("Offers blocked", len(blocked)), ("Logged today", logged)]
    stat_html = "".join(f'<div class="stat"><b>{n}</b>{E(t)}</div>' for t, n in stats)
    parts = [
        "<!doctype html><html lang='en'><head><meta charset='utf-8'><title>End of day report</title><style>"
        "body{font-family:system-ui,sans-serif;max-width:760px;margin:32px auto;padding:0 20px;color:#1b2a4a}"
        "h1{font-weight:500;margin:0 0 4px}h2{font-size:15px;margin:26px 0 8px;color:#0b559f;font-weight:500}"
        ".stats{display:grid;grid-template-columns:repeat(3,1fr);gap:10px;margin-top:18px}"
        ".stat{border:1px solid #d6e0ee;border-radius:10px;padding:12px;font-size:13px;color:#4a5a72}"
        ".stat b{display:block;font-size:24px;color:#1b2a4a;font-weight:600}"
        "ul{padding-left:18px;font-size:14px;line-height:1.75;margin:0}"
        ".muted{color:#6b7a90;font-size:13px}.empty{color:#6b7a90;font-size:14px;margin:0}"
        "button{margin-top:12px;padding:8px 14px;border:0;border-radius:10px;background:#0b559f;color:#fff;font:inherit;font-size:13px;cursor:pointer}"
        "@media print{button{display:none}body{margin:0}}"
        "</style></head><body>",
        f"<h1>End of day report</h1><p class='muted'>{E(today)} · today's list · masked IDs only · made at {time.strftime('%H:%M')}</p>",
        "<button onclick='window.print()'>Print or save as PDF</button>",
        f"<div class='stats'>{stat_html}</div>",
        "<h2>Due now or overdue</h2>", ul([fup_item(m, k) for m, k in due], "Nothing due."),
        "<h2>Closed today</h2>",
        ul([f"<b>{E(r['masked_id'])}</b> · {label[r['type']]} · {E(cm[r['masked_id']]['reason'])}{note(cm[r['masked_id']])}" for r in closed],
           "Nothing closed yet."),
        "<h2>Still open on today's list</h2>",
        ul([f"<b>{E(r['masked_id'])}</b> · {label[r['type']]}" for r in still_open], "Everything on today's list is closed."),
        "<h2>Coming up</h2>", ul([fup_item(m, k) for m, k in coming], "No follow-ups scheduled after today."),
        "<h2>Offers blocked (service only)</h2>",
        ul([f"<b>{E(r['masked_id'])}</b> · {E(r['blocked_reason'] or 'offer blocked')}" for r in blocked],
           "No blocked offers on today's list."),
        "<p class='muted' style='margin-top:28px'>Every closed contact is recorded in the action log.</p></body></html>",
    ]
    return "".join(parts).encode()

ACCESS_MATRIX = [
    ["Users and roles", "Yes", "No", "No"],
    ["Approve sign-up requests", "Yes", "No", "No"],
    ["Audit log (read only)", "Yes", "No", "No"],
    ["System health: data, model, backup", "Yes", "No", "No"],
    ["Settings: daily list, quiet thresholds", "Yes", "No", "No"],
    ["Privacy panel", "Yes", "No", "No"],
    ["Today's call list", "No", "Own branch", "No"],
    ["Customer profiles, including balances", "No", "Own branch", "All branches, read only"],
    ["Revenue at risk, ARPU, trends, reports", "No", "No", "Yes"],
]

def settings_view():
    rt = json.load(open(RUNTIME)) if RUNTIME.exists() else {}
    backups = sorted((OUT / "backups").glob("*.db"), key=lambda f: f.stat().st_mtime) if (OUT / "backups").exists() else []
    return {"daily_limit": LIMIT, "quiet_days": rt.get("quiet_days", []),
            "last_backup": time.strftime("%Y-%m-%d %H:%M", time.localtime(backups[-1].stat().st_mtime)) if backups else None}

def _num(v, lo, hi, name):
    try:
        x = float(v)
    except (TypeError, ValueError):
        raise ValueError(f"{name} must be a number")
    if not lo <= x <= hi:
        raise ValueError(f"{name} must be from {lo:g} to {hi:g}")
    return x

def save_settings(body):
    """Validates everything first, then writes. Nothing is saved if any value is wrong."""
    global LIMIT
    rt = json.load(open(RUNTIME)) if RUNTIME.exists() else {}
    new_limit = None
    if "daily_limit" in body:
        new_limit = int(_num(body["daily_limit"], 5, 200, "Daily list size"))
    if "quiet_days" in body:
        q = sorted({int(_num(x, 7, 365, "Quiet thresholds")) for x in body["quiet_days"]})
        if len(q) != 3:
            raise ValueError("Enter three different quiet thresholds")
        rt["quiet_days"] = q
    if new_limit is not None:
        LIMIT = new_limit
        rt["daily_limit"] = new_limit
    RUNTIME.write_text(json.dumps(rt))
    return settings_view()

def make_backup():
    d = OUT / "backups"
    d.mkdir(exist_ok=True)
    path = d / time.strftime("churn404-%Y%m%d-%H%M%S.db")
    src, dst = sqlite3.connect(DB), sqlite3.connect(path)
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()
    return path

def privacy_view():
    return {"points": [
        "Customers are shown by a masked ID only. No customer name appears on any admin screen.",
        f"Masked IDs are a {CFG.get('mask_len', '?')}-character salted hash, so the real ID cannot be read back.",
        "The server listens on this laptop only (127.0.0.1). Nothing is sent to the internet.",
        "The assistant runs on this computer with a local model. Chat text stays here.",
        f"Sessions end after {accounts.SESSION_HOURS} hours. Every change is written to the audit log, which is add-only.",
        "IT Administrators see users, roles, the audit log and system health. They never see customer financials.",
    ], "records_db": DB.name}

def admin_health():
    """System facts for the IT Administrator. Nothing about customers."""
    backups = sorted((OUT / "backups").glob("*.db"), key=lambda f: f.stat().st_mtime) if (OUT / "backups").exists() else []
    try:
        urllib.request.urlopen(local_ai.OLLAMA + "/api/tags", timeout=0.6)
        ai = "running"
    except Exception:
        ai = "not running"
    q = OUT / "queue.csv"
    return {
        "data_refreshed": time.strftime("%Y-%m-%d %H:%M", time.localtime(q.stat().st_mtime)),
        "db_size_kb": round(DB.stat().st_size / 1024) if DB.exists() else 0,
        "last_backup": time.strftime("%Y-%m-%d %H:%M", time.localtime(backups[-1].stat().st_mtime)) if backups else None,
        "assistant": ai, "assistant_model": LOCAL_MODEL,
        "session_hours": accounts.SESSION_HOURS, "bound_to": "127.0.0.1 (this laptop only)",
    }

# ===== RM ACTIVITY REPORT (daily, weekly, monthly, quarterly, custom) =====
RPT_COLS = ["date", "time", "branch", "masked_id", "segment", "staff", "action", "reason", "lost_reason",
            "follow_up_date", "outcome"]

def rm_report_bounds(period, frm="", to=""):
    day = datetime.date.fromisoformat(TODAY())
    if period == "daily":
        start = day
    elif period == "weekly":
        start = day - datetime.timedelta(days=day.weekday())
    elif period == "monthly":
        start = day.replace(day=1)
    elif period == "quarterly":
        start = day.replace(month=((day.month - 1) // 3) * 3 + 1, day=1)
    elif period == "custom":
        try:
            start, day = datetime.date.fromisoformat(frm), datetime.date.fromisoformat(to)
        except ValueError:
            raise ValueError("choose a valid from and to date")
        if start > day:
            raise ValueError("the from date must be before the to date")
    else:
        raise ValueError("unknown period")
    return start.isoformat(), day.isoformat()

def rm_report_rows(c, branch, start, end):
    rows = []
    for a in c.execute("SELECT * FROM actions WHERE substr(created_at, 1, 10) BETWEEN ? AND ? ORDER BY created_at",
                       (start, end)).fetchall():
        a = dict(a)
        r = BY_ID.get(a["masked_id"]) or {}
        if r.get("home_branch") != branch:
            continue
        a["branch"] = branch
        a["segment"] = r.get("segment", "")
        rows.append(a)
    return rows

def rm_report_summary(rows):
    saved = sum(1 for a in rows if a.get("reason") == "Customer confirmed they are staying")
    left = [a for a in rows if a.get("reason") == LEFT_REASON]
    lost = {}
    for a in left:
        k = a.get("lost_reason") or "Not recorded"
        lost[k] = lost.get(k, 0) + 1
    closed = saved + len(left)
    return {"contacts": len(rows), "customers": len({a["masked_id"] for a in rows}), "saved": saved,
            "said_leave": len(left), "lost_reasons": lost,
            "follow_ups": sum(1 for a in rows if a.get("follow_up_date")),
            "complaints": sum(1 for a in rows if a.get("reason") == COMPLAINT_REASON),
            "save_rate": round(100 * saved / closed) if closed else None}

def rm_report_csv(rows):
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(RPT_COLS)
    for a in rows:
        ts = a.get("created_at") or ""
        w.writerow([ts[:10], ts[11:19], a["branch"], a["masked_id"], a["segment"], a.get("staff", ""),
                    a.get("action", ""), a.get("reason") or "", a.get("lost_reason") or "",
                    a.get("follow_up_date") or "", a.get("outcome") or ""])
    return buf.getvalue()

RPT_CSS = """body{font-family:Arial,sans-serif;color:#0f2746;margin:28px}h1{font-size:20px;margin:0}
.meta{color:#5a6b85;font-size:13px;margin:4px 0 18px}table{border-collapse:collapse;width:100%;font-size:12px;margin-bottom:18px}
th,td{border-bottom:1px solid #d7deea;padding:6px;text-align:left;vertical-align:top}th{background:#eef3fa}
.kpi td{font-size:15px;font-weight:bold}.note{font-size:12px;color:#5a6b85}
button{padding:8px 14px;background:#0b559f;color:#fff;border:0;border-radius:6px;cursor:pointer}
@media print{button{display:none}body{margin:12mm}}"""

def _voice_block(voice):
    if not voice:
        return ""
    return ("<h3>Customer voice</h3><div style=\"display:flex;gap:12px\">"
            + voice["trend"] + voice["influencer"] + voice["tags"] + "</div>")

def rm_report_html(me, branch, period, start, end, rows, voice=None):
    s = rm_report_summary(rows)
    rate = "–" if s["save_rate"] is None else f'{s["save_rate"]}%'
    lost = "".join(f"<li>{_esc(k)}: {v}</li>" for k, v in s["lost_reasons"].items()) or "<li>None recorded</li>"
    detail = "".join(
        "<tr>" + "".join(f"<td>{_esc(str(x))}</td>" for x in [
            (a.get("created_at") or "")[:10], (a.get("created_at") or "")[11:19], a["masked_id"],
            a["segment"], a.get("staff", ""), a.get("action", ""), a.get("reason") or "",
            a.get("lost_reason") or "", a.get("follow_up_date") or ""]) + "</tr>"
        for a in rows) or "<tr><td colspan=9>No outcomes in this period.</td></tr>"
    return (f'<!doctype html><html><head><meta charset="utf-8"><title>Churn404 activity report</title>'
            f"<style>{RPT_CSS}</style></head><body>"
            '<button onclick="window.print()">Print or save as PDF</button>'
            f"<h1>Activity report: {_esc(branch)}</h1>"
            f'<div class="meta">{_esc(period.title())}: {start} to {end} &middot; Prepared for '
            f'{_esc(me.get("name", ""))} &middot; Masked IDs only</div>'
            "<table class=\"kpi\"><tr><th>Contacts</th><th>Customers reached</th><th>Confirmed staying</th>"
            "<th>Said they wanted to leave</th><th>Follow-ups booked</th><th>Complaints</th><th>Save rate</th></tr>"
            f"<tr><td>{s['contacts']}</td><td>{s['customers']}</td><td>{s['saved']}</td><td>{s['said_leave']}</td>"
            f"<td>{s['follow_ups']}</td><td>{s['complaints']}</td><td>{rate}</td></tr></table>"
            f"<h3>Why customers said they wanted to leave</h3><ul>{lost}</ul>"
            + _voice_block(voice) + "<h3>Every outcome</h3><table><tr><th>Date</th><th>Time</th><th>Customer</th><th>Segment</th>"
            "<th>Staff</th><th>Action</th><th>Reason</th><th>Why leaving</th><th>Follow-up</th></tr>"
            f"{detail}</table>"
            "<p class=\"note\">'Said they wanted to leave' is what the RM recorded during a call. It is not a confirmed "
            "closure. Save rate is saved divided by saved plus said-they-wanted-to-leave, closed calls only. "
            "At-risk figures are model predictions, not recorded churn.</p></body></html>")

class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def send(self, code, body, ctype="application/json", headers=()):
        b = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype + ("; charset=utf-8" if "text" in ctype else ""))
        self.send_header("Content-Length", str(len(b)))
        self.send_header("Cache-Control", "no-store")
        for k, v in headers:
            self.send_header(k, v)
        self.end_headers(); self.wfile.write(b)

    def token(self):
        for part in self.headers.get("Cookie", "").split(";"):
            k, _, v = part.strip().partition("=")
            if k == "c404_session":
                return v
        return ""

    def who(self):
        with db() as c:
            return accounts.me(c, self.token())

    def ip(self):
        return self.client_address[0] if self.client_address else ""

    def log(self, actor, action, target="", detail=""):
        with db() as c:
            accounts.audit(c, actor, action, target, detail, self.ip())

    def require(self, roles):
        """The gate on every data and admin route. Returns the user, or sends 401/403 and returns None."""
        me = self.who()
        if not me:
            self.send(401, {"error": "Please sign in"})
            return None
        if me["role"] not in roles:
            self.log(me["username"], "denied", urlparse(self.path).path)
            self.send(403, {"error": "Your role does not have access to this"})
            return None
        return me

    def redirect(self, where):
        self.send(302, b"", "text/plain", headers=[("Location", where)])

    def home_for(self, me):
        if not me: return "/"
        return {"it_admin": "/admin", "rm": "/rm"}.get(me["role"], "/app")

    def rm_denied(self, me, what):
        """Record and refuse an RM reaching outside their branch."""
        self.log(me["username"], "denied", what, f"outside {me.get('branch') or 'their branch'}")
        return self.send(403, {"error": "That is outside your branch"})

    def session_cookie(self, token):
        return (f"c404_session={token}; Path=/; HttpOnly; SameSite=Strict; "
                f"Max-Age={accounts.SESSION_HOURS * 3600}")

    def do_GET(self):
        u = urlparse(self.path); qs = parse_qs(u.query); p = u.path
        try:
            if p in ("/", "/index.html"):
                return self.send(200, (HERE / "index.html").read_bytes(), "text/html")
            if p in ("/rm", "/rm.html"):
                me = self.who()
                if not me or me["role"] not in RM_ROLES:
                    return self.redirect(self.home_for(me))
                return self.send(200, (HERE / "rm.html").read_bytes(), "text/html")
            if p in ("/admin", "/admin.html"):
                me = self.who()
                if not me or me["role"] not in ADMIN_ROLES:
                    return self.redirect(self.home_for(me))
                return self.send(200, (HERE / "admin.html").read_bytes(), "text/html")
            if p in ("/voice", "/voice.html"):   # Customer Voice: Marketing only
                me = self.who()
                if not me or me["role"] != "marketing":
                    return self.redirect(self.home_for(me))
                return self.send(200, (HERE / "voice.html").read_bytes(), "text/html")
            if p in ("/app", "/app.html"):   # the bank-wide dashboard: Marketing only, RMs have /rm
                me = self.who()
                if not me or me["role"] not in DATA_ROLES or me["role"] in RM_ROLES:
                    return self.redirect(self.home_for(me))
                return self.send(200, (HERE / "app.html").read_bytes(), "text/html")
            if p.startswith("/assets/"):
                f = (HERE / "assets" / p[len("/assets/"):]).resolve()
                if f.is_file() and HERE / "assets" in f.parents:
                    return self.send(200, f.read_bytes(), CONTENT_TYPES.get(f.suffix[1:], "application/octet-stream"))
                return self.send(404, {"error": "not found"})
            if p.startswith("/static/"):   # fonts and icons
                f = (HERE / "static" / p[len("/static/"):]).resolve()
                if f.is_file() and HERE / "static" in f.parents:
                    return self.send(200, f.read_bytes(), CONTENT_TYPES.get(f.suffix[1:], "application/octet-stream"))
                return self.send(404, {"error": "not found"})
            if p.startswith("/charts/"):
                me = self.require(DATA_ROLES)
                if not me: return
                if me["role"] in RM_ROLES and not in_branch(me, p.rsplit("/", 1)[-1][:8]):
                    return self.rm_denied(me, p)
                name = p.rsplit("/", 1)[-1]
                f = OUT / "charts" / name
                if re.fullmatch(r"[0-9a-f]{8}_(timeline|contrib)\.svg", name) and f.exists():
                    return self.send(200, f.read_bytes(), "image/svg+xml")
                return self.send(404, {"error": "not found"})
            if p == "/api/auth/me": return self.send(200, {"user": self.who()})
            if p == "/api/auth/status":
                with db() as c:
                    return self.send(200, {"first_run": accounts.is_first_run(c)})
            # ---- IT Administrator only: accounts, audit, system health. No customer data here. ----
            if p.startswith("/api/admin/"):
                me = self.require(ADMIN_ROLES)
                if not me: return
                if p == "/api/admin/settings": return self.send(200, settings_view())
                if p == "/api/admin/access-matrix": return self.send(200, {"rows": ACCESS_MATRIX})
                if p == "/api/admin/privacy": return self.send(200, privacy_view())
                if p == "/api/admin/campaigns":   # IT admin: submitted campaigns and their wording. Counts only, no customer IDs.
                    with db() as c:
                        rows = [dict(r) for r in c.execute(
                            "SELECT * FROM campaigns WHERE status != 'draft' ORDER BY (status='awaiting_approval') DESC, id DESC")]
                        for r in rows:
                            r["log"] = [dict(x) for x in c.execute(
                                "SELECT at, actor, from_status, to_status, note FROM campaign_log WHERE campaign_id=? ORDER BY id",
                                (r["id"],))]
                            m_ = camp_MESSAGES.get(r["message_key"], {})
                            r["message_label"], r["message_text"] = m_.get("label", r["message_key"]), m_.get("text", "")
                            r["audience_size"] = (len(mk_pick(r["audience_kind"], r["branch"], r["product"]) or [])
                                                  if r["status"] in ("awaiting_approval", "approved") else None)
                            r["can_approve"] = r["status"] == "awaiting_approval" and r["created_by"] != me["username"]
                            r.pop("seed", None)
                    return self.send(200, {"campaigns": rows})
                if p == "/api/admin/users":
                    with db() as c:
                        return self.send(200, {"users": accounts.list_users(c, qs.get("status", ["pending"])[0])})
                if p == "/api/admin/overview":
                    with db() as c:
                        return self.send(200, {**accounts.overview(c), "health": admin_health(),
                                               "recent": accounts.list_audit(c, limit=10)})
                if p == "/api/admin/audit":
                    f = lambda k: qs.get(k, [""])[0]
                    with db() as c:
                        rows = accounts.list_audit(c, f("action"), f("q").strip(), f("limit") or 200)
                    if f("format") == "csv":
                        self.log(me["username"], "audit_export", "", f"{len(rows)} rows")
                        buf = io.StringIO(); w = csv.writer(buf)
                        w.writerow(["id", "time", "who", "action", "target", "detail", "ip"])
                        w.writerows([r["id"], r["at"], r["actor"], r["label"], r["target"], r["detail"], r["ip"]] for r in rows)
                        return self.send(200, buf.getvalue().encode(), "text/csv",
                                         headers=[("Content-Disposition", f'attachment; filename="churn404-audit-{TODAY()}.csv"')])
                    return self.send(200, {"rows": rows, "actions": accounts.AUDIT_ACTIONS})
                return self.send(404, {"error": "not found"})
            # ---- everything below is customer data: Relationship Managers and Marketing only ----
            if p.startswith("/api/"):
                me = self.require(DATA_ROLES)
                if not me: return
                # Branch lock: an RM only reaches their own branch, whatever URL they type
                if me["role"] in RM_ROLES and p not in RM_OPEN:
                    by_id = next((x for x in RM_BY_ID if p.startswith(x)), None)
                    if not by_id or not in_branch(me, p.rsplit("/", 1)[1]):
                        return self.rm_denied(me, p)
            if p == "/api/feedback/entries":   # Marketing only: the typed feedback lines, masked IDs only
                me = self.require(("marketing",))
                if not me: return
                return self.send(200, feedback_entries())
            if p == "/api/feedback/summary":   # Marketing only: aggregate customer voice, no customer rows
                me = self.require(("marketing",))
                if not me: return
                return self.send(200, feedback_summary())
            if p == "/api/marketing/overview":   # Marketing only: every branch, counts only
                me = self.require(("marketing",))
                if not me: return
                return self.send(200, {**marketing_overview(), "products": marketing_products()})
            if p in ("/api/marketing/report", "/api/marketing/report.csv"):   # Marketing only: counts by segment, currency, branch
                me = self.require(("marketing",))
                if not me: return
                if p.endswith(".csv"):
                    return self.send(200, marketing_report_csv().encode("utf-8-sig"), "text/csv",
                                     headers=[("Content-Disposition", f'attachment; filename="churn404-summary-{TODAY()}.csv"')])
                return self.send(200, marketing_report())
            if p in ("/api/marketing/reports", "/api/marketing/reports.csv"):   # Marketing only: period reports
                me = self.require(("marketing",))
                if not me: return
                rep = rpt_build({k: v[0] for k, v in qs.items()})
                if p.endswith(".csv"):
                    self.log(me["username"], "report_export", rep["kind"], f"Marketing report {rep['title']}, {rep['period']['start']} to {rep['period']['end']}")
                    return self.send(200, rpt_csv(rep).encode("utf-8-sig"), "text/csv",
                                     headers=[("Content-Disposition", f'attachment; filename="churn404-{rep["kind"]}-{rep["period"]["type"]}-{TODAY()}.csv"')])
                return self.send(200, rep)
            if p == "/api/marketing/campaigns":   # Marketing only: campaigns, their steps and the approved messages
                me = self.require(("marketing",))
                if not me: return
                with db() as c:
                    rows = [dict(r) for r in c.execute("SELECT * FROM campaigns ORDER BY id DESC")]
                    for r in rows:
                        r["log"] = [dict(x) for x in c.execute(
                            "SELECT at, actor, from_status, to_status, note FROM campaign_log WHERE campaign_id=? ORDER BY id",
                            (r["id"],))]
                return self.send(200, {"campaigns": rows, "messages": camp_MESSAGES})
            cm_ = re.fullmatch(r"/api/marketing/campaigns/(\d+)/(results|list\.csv)", p)
            if cm_:   # Marketing only: results (counts), or the send list (masked IDs, treatment group only)
                me = self.require(("marketing",))
                if not me: return
                cid = int(cm_.group(1))
                try:
                    with db() as c:
                        if cm_.group(2) == "results":
                            return self.send(200, camp_results(c, cid))
                        data = camp_send_list(c, cid, BY_ID).encode()
                except camp_CampaignError as e:
                    return self.send(400, {"error": str(e)})
                return self.send(200, data, "text/csv",
                                 headers=[("Content-Disposition", f'attachment; filename="campaign-{cid}-{TODAY()}.csv"')])
            pd_ = re.fullmatch(r"/api/marketing/product/(.+)", p)
            if pd_:   # Marketing only: what a product is, the rule, and the customers it suggests (masked IDs)
                me = self.require(("marketing",))
                if not me: return
                d = prod_product_detail(pd_.group(1), Q)
                if d is None: return self.send(404, {"error": "unknown product"})
                return self.send(200, d)
            if p == "/api/marketing/audience":   # Marketing only: audience counts, or one audience as CSV (masked IDs only)
                me = self.require(("marketing",))
                if not me: return
                f = lambda k: qs.get(k, [""])[0].strip()[:60]
                kind, branch, product = f("kind"), f("branch"), f("product")
                if not kind:
                    return self.send(200, mk_audience_list(branch))
                if product and product not in REAL_PRODUCTS:
                    return self.send(400, {"error": "unknown product"})
                rows = mk_pick(kind, branch, product)
                if rows is None:
                    return self.send(400, {"error": "unknown audience"})
                if f("format") != "csv":
                    return self.send(200, {"customers": len(rows)})
                self.log(me["username"], "report_export", kind, f"Marketing audience {kind}{' / ' + product if product else ''}, {len(rows)} rows")
                tag = re.sub(r"[^a-z0-9]+", "-", (kind + "-" + (product or "") + "-" + (branch or "all")).lower()).strip("-")
                return self.send(200, mk_csv(rows).encode(), "text/csv",
                                 headers=[("Content-Disposition", f'attachment; filename="churn404-{tag}-{TODAY()}.csv"')])
            if p == "/api/report/eod": return self.send(200, build_eod_html(), "text/html")
            if p == "/api/queue": return self.send(200, api_queue(qs))
            if p == "/api/rm/assistant/status":   # is the local model running, and is it installed?
                me = self.require(RM_ROLES)
                if not me: return
                return self.send(200, rm_ai.ollama_status(LOCAL_MODEL))
            if p == "/api/rm/campaign-tasks":   # RM: approved campaign calls in the RM's own branch
                me = self.require(RM_ROLES)
                if not me: return
                with db() as c:
                    rows = camp_rm_tasks(c, me.get("branch", ""))
                return self.send(200, {"rows": rows, "outcomes": list(camp_RM_OUTCOMES)})
            if p == "/api/rm/report/activity":   # RM: this branch's activity, CSV or printable page
                me = self.require(RM_ROLES)
                if not me: return
                q = dict(parse_qsl(urlsplit(self.path).query))
                try:
                    start, end = rm_report_bounds(q.get("period", "daily"), q.get("from", ""), q.get("to", ""))
                except ValueError as e:
                    return self.send(400, {"error": str(e)})
                branch = me.get("branch", "")
                with db() as c:
                    rows = rm_report_rows(c, branch, start, end)
                if q.get("format") == "csv":
                    return self.send(200, rm_report_csv(rows).encode(), "text/csv",
                                     headers=[("Content-Disposition",
                                               f'attachment; filename="churn404-activity-{start}-{end}.csv"')])
                with db() as c:
                    fb = [dict(r) for r in c.execute(
                        "SELECT created_at, influencer, tags FROM feedback WHERE branch = ? "
                        "AND substr(created_at, 1, 10) BETWEEN ? AND ?", (branch, start, end))]
                page = rm_report_html(me, branch, q.get("period", "daily"), start, end, rows,
                                      charts.voice_pack(fb)["charts"])
                return self.send(200, page.encode(), "text/html; charset=utf-8")
            if p == "/api/rm/voice":   # RM: charts of what customers said in this branch (counts only)
                me = self.require(RM_ROLES)
                if not me: return
                with db() as c:
                    rows = [dict(r) for r in c.execute(
                        "SELECT created_at, influencer, tags FROM feedback WHERE branch = ?", (me["branch"],))]
                return self.send(200, charts.voice_pack(rows))
            if p == "/api/rm/followups":
                me = self.require(RM_ROLES)
                if not me: return
                return self.send(200, rm_followups(me))
            if p == "/api/rm/feedback":
                me = self.require(RM_ROLES)
                if not me: return
                return self.send(200, rm_feedback(me))
            if p == "/api/rm/numbers":
                me = self.require(RM_ROLES)
                if not me: return
                return self.send(200, rm_numbers(me))
            if p == "/api/rm/queue":
                me = self.require(RM_ROLES)
                if not me: return
                return self.send(200, rm_queue(me))
            if p == "/api/rm/report":
                me = self.require(RM_ROLES)
                if not me: return
                body, n = rm_report(me)
                self.log(me["username"], "report_export", me["branch"], f"My high-risk clients, {n} rows")
                name = f"churn404-high-risk-{me['branch'].lower().replace(' ', '-')}-{TODAY()}.csv"
                return self.send(200, body.encode(), "text/csv",
                                 headers=[("Content-Disposition", f'attachment; filename="{name}"')])
            if p == "/api/customers": return self.send(200, api_customers(qs))
            if p.startswith("/api/customer/"):
                r = BY_ID.get(p.rsplit("/", 1)[1])
                return self.send(200, {"row": out_row(r, done_ids(), cases_map()) if r else None})
            if p.startswith("/api/trace/"):
                return self.send(200, {"trace": TRACE.get(p.rsplit("/", 1)[1])})
            if p == "/api/comparison": return self.send(200, COMPARE)
            if p == "/api/results": return self.send(200, api_results())
            if p == "/api/actions": return self.send(200, api_actions())
            if p == "/api/health": return self.send(200, {**HEALTH, "meta": meta()})
            if p == "/api/settings": return self.send(200, {"daily_limit": LIMIT, "revenue": {k: CFG.get("revenue", {}).get(k) for k in ("margin_pct", "monthly_fee_usd")}})
            if p == "/api/agent/status":
                return self.send(200, {"ready": True, "model": LOCAL_MODEL})
        except Exception as e:
            return self.send(500, {"error": str(e)})
        self.send(404, {"error": "not found"})

    def do_POST(self):
        global LIMIT
        origin = self.headers.get("Origin")
        if origin and origin not in (f"http://127.0.0.1:{args.port}", f"http://localhost:{args.port}"):
            return self.send(403, {"error": "request from another site refused"})
        try:
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
            if self.path == "/api/auth/signup":
                try:
                    with db() as c:
                        note, token, user = accounts.signup(c, body.get("name"), body.get("username"),
                                                            body.get("password"), body.get("requested_role"),
                                                            body.get("requested_branch"))
                except accounts.AccountError as e:
                    return self.send(400, {"error": str(e)})
                uname = str(body.get("username") or "").strip().lower()
                if token:   # first account ever: the IT Administrator, signed in straight away
                    self.log(uname, "setup", uname, "First account on this laptop")
                    return self.send(200, {"ok": True, "message": note, "user": user},
                                     headers=[("Set-Cookie", self.session_cookie(token))])
                self.log(uname, "signup", uname,
                         f"Asked for {accounts.ROLES.get(body.get('requested_role'), '-')} ({body.get('requested_branch')})")
                return self.send(200, {"ok": True, "message": note})
            if self.path == "/api/auth/login":
                uname = str(body.get("username") or "").strip().lower()[:40]
                try:
                    with db() as c:
                        token, user = accounts.login(c, body.get("username"), body.get("password"))
                except accounts.AccountError as e:
                    self.log(uname, "login_failed", uname, str(e))
                    return self.send(401, {"error": str(e)})
                self.log(user["username"], "login", "", user["role_label"])
                return self.send(200, {"ok": True, "user": user},
                                 headers=[("Set-Cookie", self.session_cookie(token))])
            if self.path == "/api/auth/logout":
                me = self.who()
                with db() as c:
                    accounts.logout(c, self.token())
                if me:
                    self.log(me["username"], "logout")
                return self.send(200, {"ok": True},
                                 headers=[("Set-Cookie", "c404_session=; Path=/; HttpOnly; SameSite=Strict; Max-Age=0")])
            m_ct = re.fullmatch(r"/api/rm/campaign-tasks/(\d+)/done", self.path)
            if m_ct:   # RM: record the outcome of one approved campaign call, own branch only
                me = self.require(RM_ROLES)
                if not me: return
                try:
                    with db() as c:
                        camp_task_done(c, int(m_ct.group(1)), me.get("branch", ""), body.get("outcome", ""),
                                            me["username"])
                except camp_CampaignError as e:
                    return self.send(400, {"error": str(e)})
                self.log(me["username"], "campaign task", "done", f"#{m_ct.group(1)}")
                return self.send(200, {"ok": True})
            if self.path.startswith("/api/marketing/campaigns"):   # Create (Marketing), then steps: approve (IT admin only)
                me = self.require(("marketing", "it_admin"))
                if not me: return
                m = re.fullmatch(r"/api/marketing/campaigns(?:/(\d+)/(submit|return|approve|send|close))?", self.path)
                if not m: return self.send(404, {"error": "not found"})
                if m.group(2) == "approve" and me["role"] != "it_admin":
                    return self.send(403, {"error": "Approval is done by the IT administrator"})
                if m.group(2) not in (None, "approve") and me["role"] != "marketing" \
                        and not (m.group(2) == "return" and me["role"] == "it_admin"):
                    return self.send(403, {"error": "Only Marketing can do that step"})
                note = str((body or {}).get("note", "")).strip()[:300] if m.group(2) == "return" else ""
                if m.group(2) == "return" and me["role"] == "it_admin" and not note:
                    return self.send(400, {"error": "Say why you are sending it back, so Marketing can fix it"})
                if m.group(2) is None and me["role"] != "marketing":
                    return self.send(403, {"error": "Only Marketing can create campaigns"})
                try:
                    with db() as c:
                        if not m.group(1):
                            cid = camp_create(c, me["username"], body,
                                                   {k for k, _, _ in AUDIENCES}, set(REAL_PRODUCTS),
                                                   {r.get("home_branch") for r in Q if r.get("home_branch")})
                            self.log(me["username"], "campaign", "created", f"#{cid}")
                            return self.send(200, {"ok": True, "id": cid})
                        cid, step = int(m.group(1)), m.group(2)
                        eligible = None
                        if step == "send":   # the customers who match the audience at the moment of sending
                            row = c.execute("SELECT audience_kind, branch, product FROM campaigns WHERE id=?",
                                            (cid,)).fetchone()
                            if row:
                                eligible = [r["masked_id"] for r in (mk_pick(row["audience_kind"], row["branch"],
                                                                             row["product"]) or [])]
                        new = camp_transition(c, cid, me["username"], step, eligible=eligible, note=note)
                        if step == "send":
                            camp_create_tasks(c, cid, BY_ID)
                        self.log(me["username"], "campaign", step, f"#{cid} -> {new}")
                        return self.send(200, {"ok": True, "status": new})
                except camp_CampaignError as e:
                    return self.send(400, {"error": str(e)})
            if self.path.startswith("/api/admin/"):
                me = self.require(ADMIN_ROLES)
                if not me: return
                if self.path == "/api/admin/settings":
                    try:
                        saved = save_settings(body)
                    except ValueError as e:
                        return self.send(400, {"error": str(e)})
                    self.log(me["name"], "settings", "saved", json.dumps(body, sort_keys=True))
                    return self.send(200, saved)
                if self.path == "/api/admin/backup":
                    path = make_backup()
                    self.log(me["name"], "backup", path.name, "records database copied")
                    return self.send(200, {"ok": True, "file": path.name})
                if self.path == "/api/admin/assistant":
                    with db() as c:
                        res = admin_ai.answer(c, me, str(body.get("text") or "")[:400], admin_health(), LOCAL_MODEL)
                    return self.send(200, res)
                if self.path == "/api/admin/assistant/cancel":
                    admin_ai.cancel(me, str(body.get("id") or ""))
                    return self.send(200, {"ok": True})
                if self.path == "/api/admin/assistant/confirm":
                    try:
                        with db() as c:
                            res = admin_ai.confirm(c, me, str(body.get("id") or ""), self.ip())
                    except accounts.AccountError as e:
                        return self.send(400, {"error": str(e)})
                    return self.send(200, res)
                try:
                    with db() as c:
                        if self.path == "/api/admin/decide":
                            target, action, detail = accounts.decide(c, me, int(body.get("user_id", 0)), body.get("status"),
                                                                     body.get("role"), body.get("branch"))
                        elif self.path == "/api/admin/access":
                            action, detail = str(body.get("do") or ""), ""
                            target = accounts.set_access(c, me, int(body.get("user_id", 0)), action)
                        else:
                            return self.send(404, {"error": "not found"})
                        if action:
                            accounts.audit(c, me["username"], action, target, detail, self.ip())
                except accounts.AccountError as e:
                    return self.send(400, {"error": str(e)})
                return self.send(200, {"ok": True})
            # ---- everything below is customer data: Relationship Managers and Marketing only ----
            me = self.require(DATA_ROLES)
            if not me: return
            if self.path == "/api/rm/reveal":
                me = self.require(RM_ROLES)
                if not me: return
                mid = str(body.get("masked_id", ""))
                row = BY_ID.get(mid)
                if not row or row.get("home_branch") != me["branch"]:
                    self.log(me["username"], "reveal_denied", mid, "customer is not in this branch")
                    return self.send(403, {"error": "That customer is not in your branch"})
                c = contacts().get(mid)
                if not c:
                    return self.send(404, {"error": "No contact details on file for this customer"})
                self.log(me["username"], "reveal", mid, "name and number shown to the relationship manager")
                return self.send(200, {"masked_id": mid, "legal_name": c["legal_name"],
                                       "mobile_number": c["mobile_number"]})
            if self.path == "/api/rm/feedback":   # what the customer said about competitors, family and topics
                me = self.require(RM_ROLES)
                if not me: return
                r = in_branch(me, body.get("masked_id"))
                if not r:
                    return self.rm_denied(me, f"feedback {body.get('masked_id')}")
                comp = str(body.get("competitor") or "")
                inf = str(body.get("influencer") or "")
                tags = [t for t in (body.get("tags") or []) if t in FEEDBACK_TAGS]
                if comp: comp = "Alternative bank"   # never store a bank name
                if inf and inf not in FEEDBACK_INFLUENCERS: return self.send(400, {"error": "unknown influencer"})
                fnote = str(body.get("note") or "").strip()[:300]
                if not (comp or inf or tags or fnote): return self.send(400, {"error": "choose at least one thing to record"})
                with db() as c:
                    c.execute("INSERT INTO feedback (masked_id, created_at, staff, branch, competitor, influencer, tags, note) "
                              "VALUES (?,?,?,?,?,?,?,?)",
                              (r["masked_id"], time.strftime("%Y-%m-%d %H:%M:%S"), me["name"], me["branch"],
                               comp, inf, ",".join(tags), fnote))
                self.log(me["username"], "feedback", r["masked_id"], f"competitor {comp or '-'}, influencer {inf or '-'}")
                return self.send(200, {"ok": True})
            if self.path == "/api/action":
                me = self.require(RM_ROLES)
                if not me: return
                r = in_branch(me, body.get("masked_id"))
                if not r and body.get("masked_id") in BY_ID:
                    return self.rm_denied(me, f"action {body.get('masked_id')}")
                if not r or r["type"] == "leave":
                    return self.send(400, {"error": "unknown customer or no contact needed"})
                code, res = save_action(r, body, me["name"])
                return self.send(code, res)
            if self.path == "/api/rm/assistant":
                # Abby for the RM: read-only, own branch only. Logs the kind of question, not the words
                me = self.require(RM_ROLES)
                if not me: return
                cid = str(body.get("customer") or "")
                share = rm_queue(me)
                cust = None
                if cid:
                    row = in_branch(me, cid)
                    if not row:
                        return self.rm_denied(me, f"assistant about {cid}")
                    cust = rm_ai.build_customer(row, TRACE.get(cid), cases_map().get(cid), actions_for(cid),
                                                MODEL_INFO, branch_avg=share.get("arpu_usd_pm"))
                res = rm_ai.answer(me["name"], share, rm_followups(me), str(body.get("text") or "")[:300],
                                   customer=cust, ask=rm_ai.ask_for(LOCAL_MODEL) if cust else None,
                                   model=LOCAL_MODEL)
                self.log(me["username"], "assistant", cid, res.pop("intent"))
                return self.send(200, res)
            if self.path == "/api/agent":
                if me["role"] in RM_ROLES:   # this assistant searches the whole bank; the RM gets a branch-only one
                    return self.rm_denied(me, "/api/agent")
                try:
                    res = local_ai.answer(AI_TOOLS, body.get("messages") or [], body.get("open_id"), LOCAL_MODEL)
                except Exception as e:
                    return self.send(200, {"error": f"The assistant hit a problem: {e}"})
                return self.send(200, res)
            if self.path == "/api/assign":
                r = BY_ID.get(body.get("masked_id"))
                if me["role"] in RM_ROLES and r and not in_branch(me, r["masked_id"]):
                    return self.rm_denied(me, f"assign {r['masked_id']}")
                if not r or r["type"] == "leave":
                    return self.send(400, {"error": "unknown customer or no contact needed"})
                name = str(body.get("assignee") or me["name"])[:60]
                with db() as c:
                    c.execute("INSERT INTO assignments (masked_id,assignee,updated_at) VALUES (?,?,?) "
                              "ON CONFLICT(masked_id) DO UPDATE SET assignee=excluded.assignee, updated_at=excluded.updated_at",
                              (r["masked_id"], name, time.strftime("%Y-%m-%d %H:%M:%S")))
                return self.send(200, {"ok": True, "assignee": name})
            if self.path == "/api/settings":
                me = self.require(ADMIN_ROLES)
                if not me: return
                try:
                    save_settings(body)
                except ValueError as e:
                    return self.send(400, {"error": str(e)})
                self.log(me["name"], "settings", "daily_limit", str(LIMIT))
                return self.send(200, {"daily_limit": LIMIT})
        except Exception as e:
            return self.send(500, {"error": str(e)})
        self.send(404, {"error": "not found"})

if __name__ == "__main__":
    print(f"Churn404 on http://127.0.0.1:{args.port}  ({len(Q):,} customers, {META['label']}, daily limit {LIMIT})")
    ThreadingHTTPServer(("127.0.0.1", args.port), H).serve_forever()