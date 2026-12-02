"""Churn404: add or remove DEMO customer feedback, so the Feedback page is not empty on the day.

    python3 seed_demo_feedback.py            add sample entries (6 per branch)
    python3 seed_demo_feedback.py --clear    remove every DEMO entry (real ones are never touched)

Sample entries only. Attached to real masked IDs from output/queue.csv so a click opens the call card.
Signed DEMO, so the Marketing summary can count them apart. Say "illustrative demo data" on stage.
"""
import argparse, csv, random, sqlite3, time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ap = argparse.ArgumentParser()
ap.add_argument("--out", default=str(HERE / "output"))
ap.add_argument("--per-branch", type=int, default=6)
ap.add_argument("--clear", action="store_true")
args = ap.parse_args()
OUT = Path(args.out)
DB = OUT / "churn404.db"

db = sqlite3.connect(DB)
db.execute("""CREATE TABLE IF NOT EXISTS feedback (
    id INTEGER PRIMARY KEY AUTOINCREMENT, masked_id TEXT NOT NULL, created_at TEXT NOT NULL,
    staff TEXT NOT NULL, branch TEXT NOT NULL, competitor TEXT NOT NULL DEFAULT '',
    influencer TEXT NOT NULL DEFAULT '', tags TEXT NOT NULL DEFAULT '')""")
try:
    db.execute("ALTER TABLE feedback ADD COLUMN note TEXT NOT NULL DEFAULT ''")
except sqlite3.OperationalError:
    pass

if args.clear:
    n = db.execute("DELETE FROM feedback WHERE staff = 'DEMO'").rowcount
    db.commit()
    print(f"Removed {n} demo entries.")
    raise SystemExit

# (competitor, influencer, topics, what the customer said). All made up
SAMPLES = [
    ("NMB", "Family abroad", ["Remittances"], "Her son in the UK told her to receive his money through NMB."),
    ("NMB", "Family abroad", ["Remittances", "Service"], "Daughter in South Africa says NMB pays out faster."),
    ("", "Family abroad", ["Remittances"], "Receives money from the UK every month. Asked how to get it into this account."),
    ("CBZ", "Employer", ["Fees"], "Employer moved salaries to CBZ. Says our monthly charges are higher."),
    ("CBZ", "Family locally", ["Fees"], "Brother says CBZ charges less on transfers."),
    ("Stanbic", "Friend", ["App"], "A friend showed him the Stanbic app. Finds ours slow to log in."),
    ("Stanbic", "Employer", ["App", "Service"], "Company pays through Stanbic and he prefers one app for everything."),
    ("EcoCash", "Self", ["Fees", "Remittances"], "Keeps most of his money in EcoCash. Says cash-out is cheaper."),
    ("EcoCash", "Friend", ["Remittances"], "Friend sends money to her EcoCash wallet, so she does not need the bank."),
    ("FBC", "Family locally", ["Branch distance"], "Grandson lives next to an FBC branch. Ours is a long trip."),
    ("", "Self", ["Service"], "Waited a long time at the branch last week. Not planning to leave, but annoyed."),
    ("", "Self", ["Fees"], "Asked why there is a charge on a small balance. Happy once it was explained."),
]

with open(OUT / "queue.csv", newline="") as f:
    rows = list(csv.DictReader(f))
by_branch = {}
for r in rows:
    if r.get("home_branch") and r.get("masked_id"):
        by_branch.setdefault(r["home_branch"], []).append(r)

rnd = random.Random(404)   # same demo every time
now = time.time()
made = 0
for branch, custs in sorted(by_branch.items()):
    # prefer customers the RM would actually be calling about
    custs = sorted(custs, key=lambda r: r.get("type") not in ("save", "warm"))[:60]
    for r in rnd.sample(custs, min(args.per_branch, len(custs))):
        comp, inf, tags, note = rnd.choice(SAMPLES)
        when = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(now - rnd.randint(0, 13 * 86400)))
        db.execute("INSERT INTO feedback (masked_id, created_at, staff, branch, competitor, influencer, tags, note) "
                   "VALUES (?,?,?,?,?,?,?,?)", (r["masked_id"], when, "DEMO", branch, comp, inf, ",".join(tags), note))
        made += 1
db.commit()
print(f"Added {made} demo entries across {len(by_branch)} branches. Remove them with --clear.")
