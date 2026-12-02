"""Checks the revenue-at-risk figure in queue.csv before anyone uses it.
Usage: python3 check_revenue.py output/queue.csv [annual_bank_income_usd]
Read-only. Prints the checks and what each one means. Masked IDs only; names are never read."""
import csv
import statistics
import sys

path = sys.argv[1]
bank_income = float(sys.argv[2]) if len(sys.argv) > 2 else None
rows = list(csv.DictReader(open(path, newline="", encoding="utf-8")))
money = lambda x: "US$" + f"{x:,.0f}"
f = lambda r, k: float(r.get(k) or 0)
at_risk = [r for r in rows if r.get("type") in ("save", "warm")]
annual = [f(r, "est_annual_revenue_usd") for r in rows]
print(f"Customers in file: {len(rows):,}   at risk (save or warm): {len(at_risk):,}")
total = sum(f(r, "est_annual_revenue_usd") for r in at_risk)
print(f"Revenue at risk, 12 months (sum of est_annual_revenue_usd): {money(total)}")
print(f"Average per at-risk customer: {money(total / max(1, len(at_risk)))}")

print("\n1. Spread of values (should be skewed, but not extreme)")
vals = sorted(f(r, "est_annual_revenue_usd") for r in at_risk)
if vals:
    for q in (50, 90, 99):
        print(f"   {q}th percentile: {money(vals[int(len(vals) * q / 100) - 1 if q < 100 else -1])}")
    print(f"   largest single customer: {money(vals[-1])}")
    top_share = sum(vals[-10:]) / max(1, total)
    print(f"   ten largest customers make up {top_share:.0%} of the total")
    if top_share > 0.5:
        print("   FLAG: a handful of customers drive most of the figure. Check their balances and currency.")

print("\n2. Formula check: annual should equal 12 x monthly revenue")
bad = [r for r in rows if abs(f(r, "est_annual_revenue_usd") - 12 * f(r, "revenue_pm_usd")) > 1]
print(f"   rows where annual != 12 x monthly: {len(bad):,}")
if bad:
    print("   FLAG: the two columns disagree. Fix the formula before using either.")

print("\n3. Revenue against balance (a yearly return above 100% of the balance is not credible)")
over = [r for r in rows if f(r, "balance_usd_est") > 0 and f(r, "est_annual_revenue_usd") > f(r, "balance_usd_est")]
print(f"   rows where annual revenue is more than the balance: {len(over):,}")
if over:
    print("   FLAG: revenue is larger than the money the customer holds. Look for currency or unit errors.")

print("\n3b. Average per at-risk customer (retail accounts are usually thousands of US$ a year, not millions)")
avg = total / max(1, len(at_risk))
high_avg = avg > 5000
if high_avg:
    print("   FLAG: the average is far above what retail customers hold. A scale or unit error across the whole file is likely.")

print("\n4. Currency mix (balances must be in one currency before adding them up)")
cur = {}
for r in rows:
    cur[r.get("native_currency") or "?"] = cur.get(r.get("native_currency") or "?", 0) + 1
print("   " + ", ".join(f"{k}: {v:,}" for k, v in sorted(cur.items(), key=lambda kv: -kv[1])))
if any(k not in ("USD", "?") for k in cur):
    print("   NOTE: non-USD accounts are present. Confirm every amount was converted to US$ before summing.")

print("\n5. Against the bank's own size")
print("   Published: BancABC's profit after tax for the half year to 30 June 2025 was ZiG146.6 million.")
if bank_income:
    print(f"   Annual bank income you supplied: {money(bank_income)}")
    ratio = total / bank_income
    print(f"   Revenue at risk is {ratio:.1f} times the bank's annual income.")
    if ratio > 0.25:
        print("   FLAG: at-risk revenue should be a small share of the bank's income, not a large multiple of it.")
else:
    print("   Pass the bank's annual income in US$ as the second argument to run this comparison.")
print("\nVerdict: " + ("needs fixing before use" if (bad or over or high_avg or (bank_income and total / bank_income > 0.25))
                      else "passes these checks; still confirm the balance and currency sources"))