"""Marketing campaigns: draft, approval, send, control group, results. Logic only; the server supplies the database
connection, the eligible customers and the role checks. Masked IDs only, never names."""
import csv
import hashlib
import io
import time

STATUSES = ("draft", "awaiting_approval", "approved", "sent", "closed")
MOVES = {                       # step -> (must currently be, becomes)
    "submit": ("draft", "awaiting_approval"),
    "return": ("awaiting_approval", "draft"),
    "approve": ("awaiting_approval", "approved"),
    "send": ("approved", "sent"),
    "close": ("sent", "closed"),
}
# Approved wording comes from Compliance. Until it arrives these are placeholders, marked DRAFT on purpose.
MESSAGES = {
    "check_in": {"label": "Check-in", "text": "[DRAFT WORDING] We would like to check how your banking is going. Visit any BancABC branch or reply to us."},
    "fees": {"label": "Fees review", "text": "[DRAFT WORDING] Let us review the fees on your account with you. Visit any BancABC branch or reply to us."},
    "app": {"label": "App help", "text": "[DRAFT WORDING] Need help with the BancABC app? Visit any branch or reply to us and we will help."},
}
THEME_MESSAGE = {"Fees": "fees", "App": "app", "Service": "check_in", "Branch distance": "check_in", "Remittances": "check_in"}
RETAINED = "Customer confirmed they are staying"
MAX_CONTROL = 20                # the control group can never be more than 20% of a campaign


class CampaignError(Exception):
    pass


def _now():
    return time.strftime("%Y-%m-%d %H:%M:%S")


def init(c):
    c.execute("""CREATE TABLE IF NOT EXISTS campaigns (
        id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, audience_kind TEXT NOT NULL,
        branch TEXT NOT NULL DEFAULT '', product TEXT NOT NULL DEFAULT '', message_key TEXT NOT NULL,
        control_pct INTEGER NOT NULL, status TEXT NOT NULL, created_by TEXT NOT NULL, created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL, approved_by TEXT, sent_at TEXT, seed TEXT NOT NULL DEFAULT '')""")
    c.execute("""CREATE TABLE IF NOT EXISTS campaign_log (
        id INTEGER PRIMARY KEY AUTOINCREMENT, campaign_id INTEGER NOT NULL, at TEXT NOT NULL,
        actor TEXT NOT NULL, from_status TEXT, to_status TEXT NOT NULL, note TEXT NOT NULL DEFAULT '')""")
    c.execute("""CREATE TABLE IF NOT EXISTS campaign_members (
        campaign_id INTEGER NOT NULL, masked_id TEXT NOT NULL, grp TEXT NOT NULL,
        PRIMARY KEY (campaign_id, masked_id))""")


def group_of(seed, mid, pct):
    """Control or treatment. Fixed by the campaign's seed, so the same customer always lands in the same group."""
    h = int(hashlib.sha256(f"{seed}|{mid}".encode()).hexdigest()[:8], 16) % 100
    return "control" if h < pct else "treatment"


def _log(c, cid, actor, frm, to, note, now):
    c.execute("INSERT INTO campaign_log (campaign_id, at, actor, from_status, to_status, note) VALUES (?,?,?,?,?,?)",
              (cid, now, actor, frm, to, note))


def create(c, actor, body, audience_kinds, products, branches, now=None):
    """Save a new campaign as a draft. Every field is checked here, not trusted from the page."""
    now = now or _now()
    name = str(body.get("name") or "").strip()
    kind = str(body.get("audience_kind") or "")
    branch = str(body.get("branch") or "").strip()
    product = str(body.get("product") or "").strip()
    msg = str(body.get("message_key") or "")
    try:
        pct = int(body.get("control_pct", 10))
    except (TypeError, ValueError):
        raise CampaignError("the control group must be a whole number")
    if not 3 <= len(name) <= 80:
        raise CampaignError("name the campaign (3 to 80 characters)")
    if kind not in audience_kinds:
        raise CampaignError("unknown audience")
    if branch and branch not in branches:
        raise CampaignError("unknown branch")
    if product and product not in products:
        raise CampaignError("only BancABC's real products can be offered")
    if msg not in MESSAGES:
        raise CampaignError("unknown message")
    if not 0 <= pct <= MAX_CONTROL:
        raise CampaignError(f"the control group must be between 0 and {MAX_CONTROL} percent")
    cur = c.execute("""INSERT INTO campaigns (name, audience_kind, branch, product, message_key, control_pct,
                       status, created_by, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?)""",
                    (name, kind, branch, product, msg, pct, "draft", actor, now, now))
    cid = cur.lastrowid
    c.execute("UPDATE campaigns SET seed=? WHERE id=?", (f"{cid}:{now}", cid))
    _log(c, cid, actor, None, "draft", "created", now)
    return cid


def _freeze(c, cid, row, eligible):
    """Fix the customer list when the campaign is sent: each customer is either treatment or control, for good."""
    if c.execute("SELECT 1 FROM campaign_members WHERE campaign_id=? LIMIT 1", (cid,)).fetchone():
        raise CampaignError("this campaign already has a frozen list")
    ids = list(dict.fromkeys(eligible))
    if not ids:
        raise CampaignError("no customers match this audience right now")
    for mid in ids:
        c.execute("INSERT INTO campaign_members (campaign_id, masked_id, grp) VALUES (?,?,?)",
                  (cid, mid, group_of(row["seed"], mid, row["control_pct"])))


def transition(c, cid, actor, step, now=None, eligible=None):
    """Move a campaign one step along: submit, return, approve, send, close. Each step is checked and logged."""
    now = now or _now()
    row = c.execute("SELECT * FROM campaigns WHERE id=?", (cid,)).fetchone()
    if not row:
        raise CampaignError("campaign not found")
    if step not in MOVES:
        raise CampaignError("unknown step")
    frm, to = MOVES[step]
    if row["status"] != frm:
        raise CampaignError(f"this campaign is {row['status'].replace('_', ' ')}, so it cannot {step} yet")
    if step == "approve" and actor == row["created_by"]:
        raise CampaignError("the person who made the campaign cannot approve it")
    if step == "send":
        if eligible is None:
            raise CampaignError("no customer list supplied")
        _freeze(c, cid, row, eligible)
        c.execute("UPDATE campaigns SET sent_at=? WHERE id=?", (now, cid))
    if step == "approve":
        c.execute("UPDATE campaigns SET approved_by=? WHERE id=?", (actor, cid))
    c.execute("UPDATE campaigns SET status=?, updated_at=? WHERE id=?", (to, now, cid))
    _log(c, cid, actor, frm, to, "", now)
    return to


def send_list(c, cid, by_id):
    """CSV for the channel team: treatment customers only, masked IDs, the approved message. Never control customers."""
    row = c.execute("SELECT * FROM campaigns WHERE id=?", (cid,)).fetchone()
    if not row:
        raise CampaignError("campaign not found")
    if row["status"] not in ("sent", "closed"):
        raise CampaignError("the list is available once the campaign has been sent")
    msg = MESSAGES[row["message_key"]]["text"]
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["Campaign", "Customer", "Branch", "Product", "Message"])
    for m in c.execute("SELECT masked_id FROM campaign_members WHERE campaign_id=? AND grp='treatment' ORDER BY masked_id",
                       (cid,)):
        r = by_id.get(m["masked_id"], {})
        w.writerow([row["name"], m["masked_id"], r.get("home_branch", ""), row["product"], msg])
    return buf.getvalue()


def results(c, cid):
    """Treatment against control. 'Contacted' means any logged contact after sending, by an RM or by the channel.
    Those contacts are not caused by the message alone, so the gap is an indication, not proof."""
    row = c.execute("SELECT * FROM campaigns WHERE id=?", (cid,)).fetchone()
    if not row:
        raise CampaignError("campaign not found")
    out = {"status": row["status"], "sent_at": row["sent_at"], "groups": {}, "lift_pts": None,
           "note": "Contacts include RM calls, so they are not caused by the message alone. Read the gap as a signal."}
    if not row["sent_at"]:
        return out
    members = [dict(m) for m in c.execute("SELECT masked_id, grp FROM campaign_members WHERE campaign_id=?", (cid,))]
    acts = [dict(a) for a in c.execute("SELECT masked_id, reason FROM actions WHERE created_at >= ?", (row["sent_at"],))]
    for g in ("treatment", "control"):
        ids = {m["masked_id"] for m in members if m["grp"] == g}
        contacted = {a["masked_id"] for a in acts if a["masked_id"] in ids}
        saved = {a["masked_id"] for a in acts if a["masked_id"] in ids and a.get("reason") == RETAINED}
        n = len(ids)
        out["groups"][g] = {"customers": n, "contacted": len(contacted), "saved": len(saved),
                            "contact_rate_pct": round(100 * len(contacted) / n) if n else None,
                            "save_rate_pct": round(100 * len(saved) / n) if n else None}
    t, k = out["groups"]["treatment"]["save_rate_pct"], out["groups"]["control"]["save_rate_pct"]
    out["lift_pts"] = t - k if t is not None and k is not None else None
    return out
