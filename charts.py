"""Churn404 local server. Serves the dashboard and a small JSON API over output/queue.csv.
Staff actions are saved in a local SQLite database (output/churn404.db).

Run:  python server.py [--out output] [--port 8000]   then open http://127.0.0.1:8000
Binds to 127.0.0.1 only: nothing leaves this computer. Standard library only.
"""
import argparse, csv, json, re, sqlite3, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

HERE = Path(__file__).resolve().parent
ap = argparse.ArgumentParser()
ap.add_argument("--out", default=str(HERE / "output"))
ap.add_argument("--port", type=int, default=8000)
args = ap.parse_args()
OUT = Path(args.out)
CFG = json.load(open(HERE / "settings.json"))
STAFF = CFG.get("staff_name", "Relationship manager")
TYPES = ["save", "warm", "grow", "leave"]

# ---- load the scored queue once ----
def conv(r):
    for k in ("rank", "value_score", "days_quiet", "txns_30d", "txns_90d", "history_txns"):
        r[k] = int(r[k])
    for k in ("score", "usual_gap_days", "rhythm_ratio"):
        r[k] = float(r[k])
    for k in ("eligible", "in_daily_list"):
        r[k] = r[k] == "True"
    r["went_quiet"] = int(float(r["went_quiet"])) if r["went_quiet"] not in ("", None) else None
    return r

with open(OUT / "queue.csv", newline="") as f:
    Q = sorted((conv(r) for r in csv.DictReader(f)), key=lambda r: r["rank"])
BY_ID = {r["masked_id"]: r for r in Q}
BY_TYPE = {t: [r for r in Q if r["type"] == t] for t in TYPES}
NONLEAVE = [r for r in Q if r["type"] != "leave"]
META = json.load(open(OUT / "queue_meta.json"))
TRACE = json.load(open(OUT / "trace.json")) if (OUT / "trace.json").exists() else {}
COMPARE = json.load(open(OUT / "comparison.json")) if (OUT / "comparison.json").exists() else {}
HEALTH = json.load(open(OUT / "data_health.json"))
RUNTIME = OUT / "runtime.json"
LIMIT = CFG["daily_limit"]
if RUNTIME.exists():
    LIMIT = json.load(open(RUNTIME)).get("daily_limit", LIMIT)

# ---- local action record (schema is Postgres-compatible) ----
DB = OUT / "churn404.db"
def db():
    c = sqlite3.connect(DB)
    c.row_factory = sqlite3.Row
    return c
with db() as c:
    c.execute("""CREATE TABLE IF NOT EXISTS actions (
        id INTEGER PRIMARY KEY AUTOINCREMENT, masked_id TEXT NOT NULL, type TEXT NOT NULL,
        action TEXT NOT NULL, outcome TEXT NOT NULL, staff TEXT NOT NULL, created_at TEXT NOT NULL)""")
    c.execute("""CREATE TABLE IF NOT EXISTS assignments (
        masked_id TEXT PRIMARY KEY, assignee TEXT NOT NULL, updated_at TEXT NOT NULL)""")

def done_ids():
    with db() as c:
        return {r[0] for r in c.execute("SELECT DISTINCT masked_id FROM actions")}

def assignee_of(mid):
    with db() as c:
        r = c.execute("SELECT assignee FROM assignments WHERE masked_id=?", (mid,)).fetchone()
    return r["assignee"] if r else ""

def out_row(r, done):
    d = dict(r); d["done"] = r["masked_id"] in done; d["assignee"] = assignee_of(r["masked_id"]); return d

def meta():
    return {**META, "daily_limit": LIMIT}

def listing(t, limit):
    return NONLEAVE[:limit] if t == "all" else BY_TYPE[t][:limit]

def api_queue(qs):
    t = qs.get("type", ["all"])[0]
    if t != "all" and t not in TYPES:
        t = "all"
    done = done_ids()
    shown = NONLEAVE[:LIMIT]  # the daily list: top N across all contact types
    counts = {"all": len(Q), **{k: len(v) for k, v in BY_TYPE.items()}}
    m = {**meta(), "list_size": len(shown), "done_today": sum(r["masked_id"] in done for r in shown)}
    return {"meta": m, "counts": counts, "rows": [out_row(r, done) for r in listing(t, LIMIT)]}

def api_customers(qs):
    s = qs.get("q", [""])[0].strip().lower()
    done = done_ids()
    rows = [r for r in Q if not s or s in r["masked_id"]][:100]
    return {"rows": [out_row(r, done) for r in rows]}

def api_results():
    done = done_ids()
    shown = NONLEAVE[:LIMIT]
    bars, to_do = {}, 0
    for t in ("save", "warm", "grow"):
        ids = {r["masked_id"] for r in shown if r["type"] == t}
        d = len(ids & done)
        bars[t] = {"done": d, "total": len(ids)}
        to_do += len(ids) - d
    return {"closed": len(done), "to_do": to_do, "bars": bars,
            "blocked": sum(r["offer_status"] == "blocked" for r in shown)}

def api_actions():
    with db() as c:
        rows = [dict(r) for r in c.execute("SELECT * FROM actions ORDER BY id DESC LIMIT 200")]
    return {"rows": rows}

class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def send(self, code, body, ctype="application/json"):
        b = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype + ("; charset=utf-8" if "text" in ctype else ""))
        self.send_header("Content-Length", str(len(b)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers(); self.wfile.write(b)

    def do_GET(self):
        u = urlparse(self.path); qs = parse_qs(u.query); p = u.path
        try:
            if p in ("/", "/index.html"):
                return self.send(200, (HERE / "index.html").read_bytes(), "text/html")
            if p.startswith("/charts/"):
                name = p.rsplit("/", 1)[-1]
                f = OUT / "charts" / name
                if re.fullmatch(r"[0-9a-f]{8}_(timeline|contrib)\.svg", name) and f.exists():
                    return self.send(200, f.read_bytes(), "image/svg+xml")
                return self.send(404, {"error": "not found"})
            if p == "/api/queue": return self.send(200, api_queue(qs))
            if p == "/api/customers": return self.send(200, api_customers(qs))
            if p.startswith("/api/customer/"):
                r = BY_ID.get(p.rsplit("/", 1)[1])
                return self.send(200, {"row": out_row(r, done_ids()) if r else None})
            if p.startswith("/api/trace/"):
                return self.send(200, {"trace": TRACE.get(p.rsplit("/", 1)[1])})
            if p == "/api/comparison": return self.send(200, COMPARE)
            if p == "/api/results": return self.send(200, api_results())
            if p == "/api/actions": return self.send(200, api_actions())
            if p == "/api/health": return self.send(200, {**HEALTH, "meta": meta()})
            if p == "/api/settings": return self.send(200, {"daily_limit": LIMIT})
        except Exception as e:
            return self.send(500, {"error": str(e)})
        self.send(404, {"error": "not found"})

    def do_POST(self):
        global LIMIT
        try:
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
            if self.path == "/api/action":
                r = BY_ID.get(body.get("masked_id"))
                if not r or r["type"] == "leave":
                    return self.send(400, {"error": "unknown customer or no contact needed"})
                with db() as c:
                    c.execute("INSERT INTO actions (masked_id,type,action,outcome,staff,created_at) VALUES (?,?,?,?,?,?)",
                              (r["masked_id"], r["type"], r["action"], str(body.get("outcome", ""))[:80] or "Done",
                               STAFF, time.strftime("%Y-%m-%d %H:%M:%S")))
                return self.send(200, {"ok": True})
            if self.path == "/api/assign":
                r = BY_ID.get(body.get("masked_id"))
                if not r or r["type"] == "leave":
                    return self.send(400, {"error": "unknown customer or no contact needed"})
                name = str(body.get("assignee") or STAFF)[:60]
                with db() as c:
                    c.execute("INSERT INTO assignments (masked_id,assignee,updated_at) VALUES (?,?,?) "
                              "ON CONFLICT(masked_id) DO UPDATE SET assignee=excluded.assignee, updated_at=excluded.updated_at",
                              (r["masked_id"], name, time.strftime("%Y-%m-%d %H:%M:%S")))
                return self.send(200, {"ok": True, "assignee": name})
            if self.path == "/api/settings":
                n = int(body.get("daily_limit", LIMIT))
                if not 5 <= n <= 200:
                    return self.send(400, {"error": "daily_limit must be 5 to 200"})
                LIMIT = n
                RUNTIME.write_text(json.dumps({"daily_limit": LIMIT}))
                return self.send(200, {"daily_limit": LIMIT})
        except Exception as e:
            return self.send(500, {"error": str(e)})
        self.send(404, {"error": "not found"})

if __name__ == "__main__":
    print(f"Churn404 on http://127.0.0.1:{args.port}  ({len(Q):,} customers, {META['label']}, daily limit {LIMIT})")
    ThreadingHTTPServer(("127.0.0.1", args.port), H).serve_forever()