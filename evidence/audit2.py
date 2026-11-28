import pandas as pd
from pathlib import Path

path = Path.home() / "Downloads/2026_BancABC_Hackathon_DataSet/BancABC_2026/BancABC_2026.csv"
cols = ["Date", "Customer ID", "Type", "Amount (USD)", "currency", "channel",
        "customer_segment", "customer_status", "account_status", "kyc_status",
        "risk_rating", "products_held", "loan_types", "card_types",
        "customer_last_transaction"]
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
p("DATE SAMPLE first/last:", df["Date"].head(4).tolist(), df["Date"].tail(4).tolist())
p("PARSED %:", round(df["d"].notna().mean() * 100, 1))
p("RANGE:", df["d"].min(), "to", df["d"].max(), "| distinct days:", df["d"].nunique())
p("SORTED BY DATE:", df["d"].is_monotonic_increasing)
p("\nROWS PER QUARTER")
p(df.groupby(df["d"].dt.to_period("Q")).size().to_string())

p("\nALL TXNS PER CUSTOMER")
p(df.groupby("Customer ID").size().describe().round(1).to_string())
act = df[df["Type"] != "SERVICE FEE"].copy()
p("\nCUSTOMER-INITIATED TXNS PER CUSTOMER")
p(act.groupby("Customer ID").size().describe().round(1).to_string())

act = act.sort_values(["Customer ID", "d"])
act["gap"] = act.groupby("Customer ID")["d"].diff().dt.days
mg = act.groupby("Customer ID")["gap"].max()
p("\nMAX GAP (days) between a customer's own transactions")
p(mg.describe().round(1).to_string())
p("customers with any gap > 90 days:", round((mg > 90).mean() * 100, 1), "%")

end = df["d"].max()
last = act.groupby("Customer ID")["d"].max()
for n in (90, 180):
    p(f"customers whose last customer-initiated txn is > {n} days before data end:",
      round(((end - last).dt.days > n).mean() * 100, 1), "%")

p("\nCANDIDATE LABEL: active in prior 180 days, then no customer-initiated txn in next 90 days")
for off in (90, 180):
    T = end - pd.Timedelta(days=off)
    past = act[(act["d"] > T - pd.Timedelta(days=180)) & (act["d"] <= T)]["Customer ID"].unique()
    fut = act[(act["d"] > T) & (act["d"] <= T + pd.Timedelta(days=90))]["Customer ID"].unique()
    quiet = len(set(past) - set(fut))
    p(f"snapshot {T.date()}: eligible {len(past)}, quiet next 90d {quiet} ({quiet / max(len(past), 1) * 100:.1f}%)")

cust = df.drop_duplicates("Customer ID")
for c in ["customer_segment", "customer_status", "account_status", "kyc_status", "risk_rating"]:
    p(f"\n{c} (per customer)")
    p(cust[c].value_counts(dropna=False).to_string())
for c in ["loan_types", "card_types"]:
    p(f"\n{c} (per customer, top 8)")
    p(cust[c].value_counts(dropna=False).head(8).to_string())
p("\nproducts_held (per customer, top 15)")
p(cust["products_held"].value_counts().head(15).to_string())

nun = df.groupby("Customer ID")[["customer_status", "kyc_status", "risk_rating", "products_held"]].nunique().max()
p("\nMAX DISTINCT VALUES PER CUSTOMER (1 = same on every row)")
p(nun.to_string())

c2 = df.drop_duplicates("Customer ID").set_index("Customer ID")
cl = parse(c2["customer_last_transaction"]).dt.normalize()
la = df.groupby("Customer ID")["d"].max().dt.normalize()
p("\ncustomer_last_transaction equals the real last row date:",
  round((cl.reindex(la.index) == la).mean() * 100, 1), "%")

Path("audit2_output.txt").write_text("\n".join(out))
