import pandas as pd
from pathlib import Path

path = Path.home() / "Downloads/2026_BancABC_Hackathon_DataSet/BancABC_2026/BancABC_2026.csv"
cols = ["Date", "Customer ID", "Type", "customer_segment", "customer_status", "customer_last_transaction"]
df = pd.read_csv(path, usecols=cols, low_memory=False)
out = []
def p(*a):
    s = " ".join(str(x) for x in a)
    print(s); out.append(s)

def parse(s):
    d = pd.to_datetime(s, format="%d/%m/%Y", errors="coerce")
    m = d.isna()
    if m.any():
        d[m] = pd.to_datetime(s[m], format="ISO8601", errors="coerce")
    m = d.isna()
    if m.any():
        d[m] = pd.to_datetime(s[m].str.slice(0, 10), format="%d/%m/%Y", errors="coerce")
    return d

df["d"] = parse(df["Date"])
act = df[df["Type"] != "SERVICE FEE"]
base = pd.Timestamp("2022-01-01")

cust = df.drop_duplicates("Customer ID").set_index("Customer ID")[["customer_segment", "customer_status", "customer_last_transaction"]]
info = cust.join(df.groupby("Customer ID")["d"].agg(first="min", last="max")).join(act.groupby("Customer ID")["d"].agg(last_act="max"))
info["span"] = (info["last"] - info["first"]).dt.days
for c in ["first", "last", "last_act"]:
    info[c + "_n"] = (info[c] - base).dt.days

p("TXN COUNT PER CUSTOMER")
p(df.groupby("Customer ID").size().value_counts().to_string())
p("\nSTATUS x SEGMENT")
p(pd.crosstab(info["customer_status"], info["customer_segment"]).to_string())

for k in ["customer_status", "customer_segment"]:
    for c in ["first", "last", "last_act"]:
        t = info.groupby(k)[c + "_n"].agg(["min", "median", "max"])
        for x in t.columns:
            t[x] = base + pd.to_timedelta(t[x], unit="D")
        p(f"\n{c.upper()} TXN DATE BY {k}")
        p(t.to_string())

p("\nDAYS BETWEEN FIRST AND LAST TXN, BY STATUS")
p(info.groupby("customer_status")["span"].describe().round(0).to_string())

end = df["d"].max()
T = end - pd.Timedelta(days=180)
past = set(act[(act["d"] > T - pd.Timedelta(days=180)) & (act["d"] <= T)]["Customer ID"])
fut = set(act[(act["d"] > T) & (act["d"] <= T + pd.Timedelta(days=90))]["Customer ID"])
lab = info.loc[list(past)].copy()
lab["quiet"] = ~lab.index.isin(fut)
p(f"\nLABEL AT SNAPSHOT {T.date()}: quiet in next 90 days, by status")
p(pd.crosstab(lab["customer_status"], lab["quiet"]).to_string())
p("by segment")
p(pd.crosstab(lab["customer_segment"], lab["quiet"]).to_string())

p("\nCUSTOMERS WITH >=1 CUSTOMER-INITIATED TXN, PER QUARTER")
p(act.groupby(act["d"].dt.to_period("Q"))["Customer ID"].nunique().to_string())

cl = parse(info["customer_last_transaction"]).dt.normalize()
p("\ncustomer_last_transaction minus real last row date (days)")
p((cl - info["last"].dt.normalize()).dt.days.describe().round(0).to_string())

Path("audit3_output.txt").write_text("\n".join(out))
