"""Artefact check: does "went quiet" just mean "the customer's fixed sequence of
transactions had already ended"?

For each snapshot date T (same ones as model1/model2):
  eligible  = customer-initiated transaction in the 90 days up to T
  quiet     = no customer-initiated transaction in the 90 days after T
  finished  = the customer has NO rows of any type after T (sequence already over)

If every quiet customer is "finished" and no mid-sequence customer is quiet, then
"quiet" here is just the end of each customer's history.

Run:  python artefact_check.py            (default path below)
      python artefact_check.py path/to/BancABC_2026.csv
Writes artefact_check_output.txt
"""
import sys
from pathlib import Path

import pandas as pd

DEFAULT = Path.home() / "Downloads/2026_BancABC_Hackathon_DataSet/BancABC_2026/BancABC_2026.csv"
path = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT

df = pd.read_csv(path, usecols=["Date", "Customer ID", "Type"], low_memory=False)
df["d"] = pd.to_datetime(df["Date"], format="%d/%m/%Y")
act = df[df["Type"] != "SERVICE FEE"]

out = []
def p(*a):
    s = " ".join(str(x) for x in a)
    print(s)
    out.append(s)

DAY = pd.Timedelta(days=1)
last_all = df.groupby("Customer ID")["d"].max()   # last row of any type

p(f"ROWS: {len(df)} | CUSTOMERS: {last_all.size} | DATA ENDS: {df['d'].max().date()}")

for T in ["2026-02-01", "2026-05-03", "2026-08-01"]:
    T = pd.Timestamp(T)
    elig = set(act[(act["d"] > T - 90 * DAY) & (act["d"] <= T)]["Customer ID"])
    fut = set(act[(act["d"] > T) & (act["d"] <= T + 90 * DAY)]["Customer ID"])

    ids = pd.Index(sorted(elig))
    quiet = ~ids.isin(fut)
    finished = (last_all.reindex(ids) <= T).to_numpy()

    n = len(ids)
    n_quiet = int(quiet.sum())
    n_fin = int(finished.sum())
    mid = ~finished
    n_mid = int(mid.sum())
    mid_quiet = int((mid & quiet).sum())
    fin_quiet = int((finished & quiet).sum())
    fin_active = int((finished & ~quiet).sum())

    p(f"\nSNAPSHOT {T.date()}  (window ends {(T + 90 * DAY).date()})")
    p(f"eligible customers: {n}")
    p(f"went quiet in next 90 days: {n_quiet} ({n_quiet / n * 100:.1f}%)")
    p(f"customers whose sequence is finished (no rows after T): {n_fin}")
    p(f"customers still mid-sequence: {n_mid}; of these went quiet: {mid_quiet}")
    p(f"finished AND quiet: {fin_quiet} | finished but NOT quiet: {fin_active}")

    if mid_quiet:
        # Why did mid-sequence customers go quiet? Next purchase beyond the window,
        # or only service-fee rows inside it.
        mq = ids[mid & quiet]
        nxt = (act[(act["Customer ID"].isin(mq)) & (act["d"] > T)]
               .groupby("Customer ID")["d"].min())
        beyond = int(nxt.size)
        p(f"  of the {mid_quiet}: next customer-initiated txn comes after the window: {beyond}; "
          f"no later customer-initiated txn at all: {mid_quiet - beyond}")
        gap = (nxt - T).dt.days
        if len(gap):
            p(f"  days from T to that next txn: min {gap.min()}, median {gap.median():.0f}, max {gap.max()}")

p("\nHOW TO READ THIS")
p("If 'still mid-sequence ... went quiet' is 0 or tiny, and 'finished but NOT quiet' is tiny,")
p("then 'quiet' on this data is essentially 'the customer's history had ended'.")
p("If the mid-sequence quiet count is large, do NOT add the sentence to section 5.6.")

Path("artefact_check_output.txt").write_text("\n".join(out))
print("\nSaved artefact_check_output.txt")
