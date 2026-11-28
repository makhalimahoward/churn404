import sys
from pathlib import Path

import pandas as pd

DEFAULT = Path.home() / "Downloads/2026_BancABC_Hackathon_DataSet/BancABC_2026/BancABC_2026.csv"
path = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT

cols = ["currency", "amount", "Amount (USD)", "exchange_rate_per_usd",
        "units_per_usd_mid_rate", "units_per_usd_sell_rate"]
df = pd.read_csv(path, usecols=cols, low_memory=False)

out = []
def p(*a):
    s = " ".join(str(x) for x in a)
    print(s)
    out.append(s)

TOL = 0.01
p(f"ROWS: {len(df)}")
p("\nPer currency: median rate, and the share of rows where each rule holds (within 1%)")
p("  rule A: amount = USD amount x exchange_rate_per_usd   (rate = units of local currency per USD)")
p("  rule B: amount = USD amount / exchange_rate_per_usd   (rate = USD per unit of local currency)")
p("  mid:    exchange_rate_per_usd equals units_per_usd_mid_rate")
rows = []
for cur, sub in df.groupby("currency"):
    a = sub["amount"].abs()
    rule_a = ((sub["amount"] - sub["Amount (USD)"] * sub["exchange_rate_per_usd"]).abs() <= TOL * a).mean()
    rule_b = ((sub["amount"] - sub["Amount (USD)"] / sub["exchange_rate_per_usd"]).abs() <= TOL * a).mean()
    mid = ((sub["exchange_rate_per_usd"] - sub["units_per_usd_mid_rate"]).abs() <= 1e-9).mean()
    spread = ((sub["units_per_usd_sell_rate"] / sub["units_per_usd_mid_rate"]) - 1).median() * 100
    rows.append({"currency": cur, "rows": len(sub),
                 "median_rate": round(sub["exchange_rate_per_usd"].median(), 4),
                 "rule_A_%": round(rule_a * 100, 1), "rule_B_%": round(rule_b * 100, 1),
                 "equals_mid_%": round(mid * 100, 1), "median_sell_spread_%": round(spread, 2)})
p(pd.DataFrame(rows).to_string(index=False))

p("\nHow to read this: the rule with about 100% is the direction the file uses.")
p("If neither rule is near 100% for a currency, report that currency as unverified.")

Path("fx_check_output.txt").write_text("\n".join(out))
print("\nSaved fx_check_output.txt")
