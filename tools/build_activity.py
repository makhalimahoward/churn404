"""Build output/activity.csv: slim, money-free, ID-free extract of the bank CSV for period reports.

Run from the churn404 folder:  python3 tools/build_activity.py [BancABC_2026.csv]
Dates are day/month/year. IDs are replaced by anonymous codes. No amounts are kept.
"""
import sys
from pathlib import Path

import pandas as pd

src = sys.argv[1] if len(sys.argv) > 1 else "BancABC_2026.csv"
out = Path("output")
out.mkdir(exist_ok=True)

want = ["Date", "Account ID", "Customer ID", "branch_name", "Type", "Status",
        "currency", "channel", "customer_segment", "account_currency"]
head = pd.read_csv(src, nrows=0).columns
use = [c for c in want if c in head]
print("Columns not found, skipped:", [c for c in want if c not in head] or "none")

d = pd.read_csv(src, usecols=use, low_memory=False)
total = len(d)
d["Date"] = pd.to_datetime(d["Date"].astype(str).str.strip(), format="%d/%m/%Y", errors="coerce")
bad = int(d["Date"].isna().sum())
d = d.dropna(subset=["Date"])
d["Date"] = d["Date"].dt.strftime("%Y-%m-%d")
for c in ("Account ID", "Customer ID"):          # anonymous codes, not real IDs
    if c in d:
        d[c] = pd.factorize(d[c])[0]
d = d.rename(columns={"Date": "date", "Account ID": "account", "Customer ID": "customer",
                      "branch_name": "branch", "Type": "type", "Status": "status",
                      "customer_segment": "segment", "account_currency": "native_currency"})
d.to_csv(out / "activity.csv", index=False)

fees = int((d["type"].astype(str).str.upper().str.strip() == "SERVICE FEE").sum())
print(f"Wrote output/activity.csv: {len(d):,} of {total:,} rows, {bad} bad dates")
print(f"Date range: {d['date'].min()} to {d['date'].max()}")
print(f"Service fees: {fees:,}   Customer-initiated: {len(d) - fees:,}")
print("Paper says: 1,048,575 rows | 2022-10-01 to 2026-10-30 | 174,763 fees | 873,812 customer-initiated")