"""Churn404 read-only tools over the scored queue.
Used by local_ai.py (the dashboard's chat panel) and mcp_server.py.
Everything here runs on this computer. Standard library only.
"""
import csv, json
from pathlib import Path

DEFAULT_MODEL = "qwen2.5:3b"          # kept only so older code that imports it still works
TYPES = ["save", "warm", "grow", "leave"]
GROUPS = ["type", "risk_band", "segment", "offer_status", "blocked_reason", "confidence",
          "customer_status", "kyc_status", "risk_rating", "product_suggestion", "signal"]
FIELDS = ["score", "value_score", "days_quiet", "usual_gap_days", "rhythm_ratio",
          "txns_30d", "txns_90d", "history_txns"]
NUM_INT = ("rank", "value_score", "days_quiet", "txns_30d", "txns_90d", "history_txns")
NUM_FLT = ("score", "usual_gap_days", "rhythm_ratio")

SYSTEM = """You are the Churn404 assistant inside a bank's customer-retention dashboard.
The reader may be anyone at the bank, not a data expert. Use plain everyday English and short sentences. Avoid jargon. If you must use a technical word, explain it in brackets.

Rules:
- Every number must come from a tool result. Never calculate or guess figures yourself, and never invent customers.
- Never show internal field or model names (like n30, usd90, mean_gap, rhythm_ratio, logit, z-score, coefficient). Say what they mean in plain words instead:
  - days_quiet / recency: days since the customer's last transaction
  - txns_30d / txns_90d: number of transactions in the last 30 / 90 days
  - usd90: total value of transactions in the last 90 days
  - usual_gap_days / mean_gap: how many days the customer usually waits between transactions
  - rhythm_ratio: how long they have been quiet compared with their usual wait (2x means twice as long as usual)
  - value_score: how valuable the customer is to the bank, out of 100 (60 or more is high value)
  - score: the model's estimate of the chance the customer goes quiet
  - risk band: High, Medium or Low chance of going quiet
- Answer only what was asked, in plain words, with the real numbers.
- For a step-by-step explanation, call get_working and walk through it in numbered steps.
- When asked how the value score was worked out, call get_working and show the income, spending and products parts, the points each gave, and the total out of 100.
- If get_working says there is no working, say so, give what get_customer returns, and suggest the manager ask the team to raise the trace limit in settings and re-run the pipeline.
- Charts: when asked for a chart, call chart_queue (whole queue) or show_chart (numbers you already have). If the manager names a chart type (bar, donut, histogram or line), use exactly that type.
- "Save now" = high chance of going quiet and high value, so call the customer personally. "Keep warm" = at risk but lower value, so send an approved message. "Grow" = not at risk, high value, with one product they do not have yet. "Leave alone" = no contact needed.
- Customers are masked IDs (8 characters). There are no names.
- You can only read. You cannot log actions or assign customers; tell the manager to do that in the dashboard.
"""

TOOL_SCHEMAS = [
    {"name": "get_customer",
     "description": "The queue row for one customer: type, action, risk band, score, value score, quiet days, usual gap, reasons, offer status.",
     "input_schema": {"type": "object", "properties": {"id": {"type": "string", "description": "masked customer id"}}, "required": ["id"]}},
    {"name": "get_working",
     "description": "The full calculation behind one customer's decision: recent transactions, gap history, each model feature (value, z-score, coefficient, contribution), intercept, logit, probability, band cut-offs, value-score parts, eligibility checks and the final branch. Only exists for customers inside trace_limit.",
     "input_schema": {"type": "object", "properties": {"id": {"type": "string", "description": "masked customer id"}}, "required": ["id"]}},
    {"name": "explain_model",
     "description": "How the model works: features, means, scales, coefficients, intercept, band thresholds and the replay AUC.",
     "input_schema": {"type": "object", "properties": {}}},
    {"name": "query_queue",
     "description": "Counts, average score and average value for the scored queue, optionally grouped and filtered. Can also list the top customers by rank.",
     "input_schema": {"type": "object", "properties": {
         "group_by": {"type": "string", "enum": GROUPS, "description": "count customers per value of this field"},
         "type": {"type": "string", "enum": TYPES}, "risk_band": {"type": "string"}, "segment": {"type": "string"},
         "offer_status": {"type": "string"}, "blocked_reason": {"type": "string"}, "confidence": {"type": "string"},
         "daily_list_only": {"type": "boolean", "description": "only customers in today's daily list"},
         "top": {"type": "integer", "description": "also list the top N matching customers by rank (max 15)"}}}},
    {"name": "get_comparison", "description": "The model comparison (four ways of ranking the same customers).",
     "input_schema": {"type": "object", "properties": {}}},
    {"name": "get_health", "description": "The data-quality report for the loaded file.",
     "input_schema": {"type": "object", "properties": {}}},
    {"name": "chart_queue",
     "description": "Draw a chart in the chat from the whole scored queue. Use chart='bar' or 'donut' with group_by (counts per category), or chart='histogram' with field (distribution of a number). Optional filters narrow the customers.",
     "input_schema": {"type": "object", "properties": {
         "chart": {"type": "string", "enum": ["bar", "donut", "histogram"]},
         "group_by": {"type": "string", "enum": GROUPS}, "field": {"type": "string", "enum": FIELDS},
         "bins": {"type": "integer", "description": "histogram bins, default 10"},
         "title": {"type": "string"},
         "type": {"type": "string", "enum": TYPES}, "risk_band": {"type": "string"}, "segment": {"type": "string"},
         "offer_status": {"type": "string"}, "daily_list_only": {"type": "boolean"}},
         "required": ["chart"]}},
    {"name": "show_chart",
     "description": "Draw a chart from numbers you already obtained from other tools (for example a customer's model contributions). Labels and values must be the same length.",
     "input_schema": {"type": "object", "properties": {
         "chart": {"type": "string", "enum": ["bar", "donut", "line"]}, "title": {"type": "string"},
         "labels": {"type": "array", "items": {"type": "string"}},
         "values": {"type": "array", "items": {"type": "number"}}},
         "required": ["chart", "title", "labels", "values"]}},
]


def _num(r):
    for k in NUM_INT:
        r[k] = int(float(r[k]))
    for k in NUM_FLT:
        r[k] = float(r[k])
    r["eligible"] = r["eligible"] == "True"
    r["in_daily_list"] = r["in_daily_list"] == "True"
    return r


def load(out):
    out = Path(out)
    def j(n, d):
        return json.load(open(out / n)) if (out / n).exists() else d
    with open(out / "queue.csv", newline="") as f:
        Q = sorted((_num(r) for r in csv.DictReader(f)), key=lambda r: r["rank"])
    return Tools(Q, j("trace.json", {}), j("queue_meta.json", {}), j("comparison.json", {}),
                 j("data_health.json", {}), j("model_params.json", {}))


class Tools:
    def __init__(self, Q, TRACE, META, COMPARE, HEALTH, PARAMS):
        self.Q, self.TRACE, self.META = Q, TRACE, META
        self.COMPARE, self.HEALTH, self.PARAMS = COMPARE, HEALTH, PARAMS
        self.by_id = {r["masked_id"]: r for r in Q}

    def run(self, name, args, ctx):
        fn = getattr(self, "t_" + str(name), None)
        if not fn or name not in {t["name"] for t in TOOL_SCHEMAS}:
            return {"error": f"unknown tool {name}"}
        return fn(args or {}, ctx)

    # ---- helpers ----
    def _filter(self, a):
        rows = self.Q
        for k in ("type", "risk_band", "segment", "offer_status", "blocked_reason", "confidence"):
            if a.get(k):
                rows = [r for r in rows if str(r.get(k, "")).lower() == str(a[k]).lower()]
        if a.get("daily_list_only"):
            rows = [r for r in rows if r["in_daily_list"]]
        return rows

    @staticmethod
    def _label(v):
        return str(v) if str(v) != "" else "(none)"

    def _group(self, rows, g):
        out = {}
        for r in rows:
            out[self._label(r.get(g, ""))] = out.get(self._label(r.get(g, "")), 0) + 1
        return dict(sorted(out.items(), key=lambda kv: -kv[1]))

    # ---- tools ----
    def t_get_customer(self, a, ctx):
        r = self.by_id.get(str(a.get("id", "")).strip().lower())
        if not r:
            return {"error": "No customer with that id."}
        return {**r, "last_txn_date": str(r["last_txn_date"]),
                "has_working": str(r["masked_id"]) in self.TRACE}

    def t_get_working(self, a, ctx):
        cid = str(a.get("id", "")).strip().lower()
        t = self.TRACE.get(cid)
        if not t:
            return {"error": "No working stored for this customer. Workings are written per contact type up to trace_limit in settings.json; "
                             "raise it (0 = everyone) and re-run pipeline.py."}
        t = json.loads(json.dumps(t))
        tx = t.get("transactions_90d", [])
        if len(tx) > 15:
            t["transactions_90d"] = tx[-15:]
            t["transactions_note"] = f"showing latest 15 of {len(tx)} transactions in the last 90 days"
        g = t.get("working", {}).get("gaps_days", [])
        if len(g) > 30:
            t["working"]["gaps_days"] = g[-30:]
            t["working"]["gaps_note"] = f"showing latest 30 of {len(g)} gaps"
        return t

    def t_explain_model(self, a, ctx):
        return {"model": "logistic regression on standardised features -> probability the customer goes quiet",
                "params": self.PARAMS, "replay_roc_auc": self.META.get("replay_roc_auc"),
                "quiet_days": self.META.get("quiet_days"), "train_rows": self.META.get("train_rows"),
                "asof": self.META.get("asof")}

    def t_get_comparison(self, a, ctx):
        return self.COMPARE or {"error": "no comparison file"}

    def t_get_health(self, a, ctx):
        return self.HEALTH or {"error": "no health file"}

    def t_query_queue(self, a, ctx):
        rows = self._filter(a)
        n = len(rows)
        out = {"matching_customers": n,
               "avg_score": round(sum(r["score"] for r in rows) / n, 4) if n else None,
               "avg_value_score": round(sum(r["value_score"] for r in rows) / n, 1) if n else None}
        if a.get("group_by") in GROUPS:
            out["grouped_by"] = a["group_by"]
            out["counts"] = self._group(rows, a["group_by"])
        top = min(int(a.get("top") or 0), 15)
        if top:
            keys = ("masked_id", "rank", "type", "risk_band", "score", "value_score", "days_quiet", "action", "reason_1", "offer_status")
            out["top"] = [{k: r[k] for k in keys} for r in rows[:top]]
        return out

    def t_chart_queue(self, a, ctx):
        rows = self._filter(a)
        kind = a.get("chart")
        if kind == "histogram":
            f = a.get("field") if a.get("field") in FIELDS else "score"
            vals = [r[f] for r in rows]
            if not vals:
                return {"error": "no customers match"}
            bins = max(3, min(int(a.get("bins") or 10), 20))
            lo, hi = min(vals), max(vals)
            w = (hi - lo) / bins or 1
            counts = [0] * bins
            for v in vals:
                counts[min(int((v - lo) / w), bins - 1)] += 1
            fmt = (lambda x: f"{x:.2f}") if f in ("score", "rhythm_ratio", "usual_gap_days") else (lambda x: f"{x:.0f}")
            labels = [f"{fmt(lo + i * w)}-{fmt(lo + (i + 1) * w)}" for i in range(bins)]
            spec = {"type": "histogram", "title": a.get("title") or f"Distribution of {f.replace('_', ' ')}",
                    "labels": labels, "values": counts}
        else:
            g = a.get("group_by") if a.get("group_by") in GROUPS else "type"
            grp = dict(list(self._group(rows, g).items())[:12])
            spec = {"type": "donut" if kind == "donut" else "bar",
                    "title": a.get("title") or f"Customers by {g.replace('_', ' ')}",
                    "labels": list(grp), "values": list(grp.values())}
        ctx["charts"].append(spec)
        return {"chart_shown": True, "labels": spec["labels"], "values": spec["values"], "customers": len(rows)}

    def t_show_chart(self, a, ctx):
        labels, values = a.get("labels") or [], a.get("values") or []
        if not labels or len(labels) != len(values):
            return {"error": "labels and values must be the same non-zero length"}
        ctx["charts"].append({"type": a.get("chart") if a.get("chart") in ("bar", "donut", "line") else "bar",
                              "title": str(a.get("title", ""))[:80], "labels": [str(x)[:40] for x in labels][:30],
                              "values": [float(x) for x in values][:30]})
        return {"chart_shown": True}


def _system(open_id):
    s = SYSTEM
    if open_id:
        s += f"\nThe manager currently has customer {open_id} open on screen. 'him', 'her', 'this customer' mean {open_id}."
    return s