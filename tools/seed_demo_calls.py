"""Seed DEMO case outcomes for one RM, so Follow-ups, My numbers and Results have something to show.
It saves through the server's own save function, so the cases table and the action log both update.
Demo data only. Every seeded action is tagged 'DEMO:' so it is easy to find and remove.
Run from the churn404 folder, after pipeline.py, with the server stopped:
    python3 tools/seed_demo_calls.py <login_username> "<branch>" ["<display name>"]
The display name is the name shown in the RM's header. It defaults to the login username.
Example:  python3 tools/seed_demo_calls.py tinashe "Bulawayo Main" "Tinashe Sundire"
Running it again does nothing if demo outcomes already exist for that name."""
import os
import sys

# Read the arguments first, then hide them from server.py, which parses its own arguments on import.
ARGS = sys.argv[1:]
sys.argv = sys.argv[:1]
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import server  # loads output/queue.csv and the database helpers
sys.argv = [sys.argv[0]] + ARGS

if len(sys.argv) not in (3, 4):
    sys.exit('usage: python3 tools/seed_demo_calls.py <login_username> "<branch>" ["<display name>"]')
login, branch = sys.argv[1], sys.argv[2]
name = sys.argv[3] if len(sys.argv) == 4 else login

pool = [r for r in server.Q if r.get("home_branch") == branch and r.get("type") == "save"]
if len(pool) < 10:
    sys.exit(f"Only {len(pool)} save-now customers in {branch}. Pick a branch with more.")

with server.db() as c:
    if c.execute("SELECT COUNT(*) FROM actions WHERE staff=? AND outcome LIKE 'DEMO:%'", (name,)).fetchone()[0]:
        print(f"Demo outcomes already exist for {name}. Nothing changed.")
        sys.exit(0)

stay = "Customer confirmed they are staying"
leave = server.LEFT_REASON
lost = [x for x in ("Fees", "Service", "Moved") if x in server.LOST_REASONS]
callback = "Needs another call"
today = server.TODAY()

# (status, reason, note, follow_up_date, lost_reason) for each seeded customer
plan = (
    [("resolved", stay, "", "", "")] * 5
    + [("resolved", leave, "", "", lost[i % len(lost)]) for i in range(3)]
    + [("follow_up", callback, "", today, ""), ("waiting", "Waiting on customer", "", today, "")]
)
assert all(p[1] in server.RESOLVE_REASONS or p[1] in server.KEEP_OPEN_REASONS for p in plan)

seeded = []
for (status, reason, note, fdate, lost_reason), r in zip(plan, pool):
    code, out = server.save_action(r, {"status": status, "reason": reason, "note": note,
                                       "follow_up_date": fdate, "lost_reason": lost_reason}, staff=name)
    if code != 200:
        sys.exit(f"Save refused for one customer: {out.get('error')}")
    seeded.append(r["masked_id"])

with server.db() as c:
    marks = ",".join("?" * len(seeded))
    c.execute(f"UPDATE actions SET outcome = 'DEMO: ' || outcome "
              f"WHERE staff=? AND outcome NOT LIKE 'DEMO:%' AND masked_id IN ({marks})", (name, *seeded))
print(f"Seeded {len(seeded)} DEMO outcomes for {name} in {branch}. Refresh Follow-ups and My numbers.")