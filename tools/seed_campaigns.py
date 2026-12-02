"""Seed two DEMO campaigns, so the approval and RM campaign-call flow can be seen straight away.
Demo data only. It writes to the campaign tables in the local database, never to the BancABC file.
Run from the churn404 folder, after pipeline.py, with the server stopped:
    python3 tools/seed_campaigns.py
Running it again does nothing if the demo campaigns already exist."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import server                       # loads output/queue.csv and the database helpers
from server import db, BY_ID

KINDS = {k for k, _, _ in server.AUDIENCES}
BRANCHES = {r.get("home_branch") for r in server.Q if r.get("home_branch")}
PRODUCTS = set(server.REAL_PRODUCTS)


def make(c, name, **kw):
    body = {"name": name, "audience_kind": "save", "control_pct": 10, "message_key": "check_in", **kw}
    return server.camp_create(c, "dorothy", body, KINDS, PRODUCTS, BRANCHES)


with db() as c:
    server.camp_init(c)
    if c.execute("SELECT COUNT(*) FROM campaigns WHERE name LIKE 'DEMO%'").fetchone()[0]:
        print("Demo campaigns already exist. Nothing changed.")
        sys.exit(0)

    # 1. Waiting for the IT administrator to approve
    cid1 = make(c, "DEMO · Save now check-in, Harare Main", branch="Harare Main", message_key="check_in")
    server.camp_transition(c, cid1, "dorothy", "submit")

    # 2. Approved by the IT administrator and sent: its Save now calls appear in Bulawayo Main
    cid2 = make(c, "DEMO · Fixed Deposit offer, Bulawayo Main", branch="Bulawayo Main",
                product="Fixed Deposit", message_key="fees")
    server.camp_transition(c, cid2, "dorothy", "submit")
    server.camp_transition(c, cid2, "it_admin", "approve")
    eligible = [r["masked_id"] for r in (server.mk_pick("save", "Bulawayo Main", "Fixed Deposit") or [])]
    server.camp_transition(c, cid2, "dorothy", "send", eligible=eligible)
    server.camp_create_tasks(c, cid2, BY_ID)
    n = c.execute("SELECT COUNT(*) FROM campaign_tasks WHERE campaign_id=?", (cid2,)).fetchone()[0]
    print(f"Seeded 2 demo campaigns: #{cid1} waiting for approval; #{cid2} sent, with {n} RM calls in Bulawayo Main.")
