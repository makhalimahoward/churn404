import pandas as pd
from pathlib import Path

path = Path.home() / "Downloads/2026_BancABC_Hackathon_DataSet/BancABC_2026/BancABC_2026.csv"
df = pd.read_csv(path, low_memory=False)

out = []
def p(*a):
    s = " ".join(str(x) for x in a)
    print(s); out.append(s)

def is_id(c):
    c = c.lower()
    return c.endswith("id") or "_id" in c or any(k in c for k in ("name", "phone", "mobile", "email", "address", "national"))

p("ROWS, COLUMNS:", df.shape)
p("FULLY DUPLICATE ROWS:", int(df.duplicated().sum()))

p("\nCOLUMNS (name | dtype | % missing | distinct values)")
for c in df.columns:
    p(f"{c} | {df[c].dtype} | {df[c].isna().mean()*100:.1f}% | {df[c].nunique()}")

p("\nSMALL-CATEGORY COLUMNS (values and counts)")
for c in df.columns:
    n = df[c].nunique()
    if 1 < n <= 25 and not is_id(c):
        p(f"\n{c}")
        p(df[c].value_counts(dropna=False).to_string())

p("\nDATE-LIKE COLUMNS (earliest, latest, % parseable)")
for c in df.columns:
    if "date" in c.lower() or "time" in c.lower():
        d = pd.to_datetime(df[c], errors="coerce")
        p(f"{c}: {d.min()} to {d.max()} ({d.notna().mean()*100:.0f}%)")

p("\nNUMERIC COLUMNS (min | median | max)")
for c in df.select_dtypes("number").columns:
    if not is_id(c):
        p(f"{c}: {df[c].min()} | {df[c].median()} | {df[c].max()}")

Path("audit_output.txt").write_text("\n".join(out))
