"""Churn404 assistant, kept entirely on this computer.

For each question, in order:
1. A local language model (Ollama, on 127.0.0.1), if it is running and answers within the time budget.
2. Otherwise fixed rules that read the same data through the same read-only tools.

Nothing is sent to an outside service. Standard library only.
"""
import json, re, time, urllib.request
from pathlib import Path

import agent_tools

OLLAMA = "http://127.0.0.1:11434"
BUDGET_S = 45        # total time the local model may use for one question (rules answer first)
MAX_ROUNDS = 3       # tool-call rounds before the local model gives up
TYPE_NAME = {"save": "Save now", "warm": "Keep warm", "grow": "Grow", "leave": "Leave alone"}
ACTION_NAME = {"Call personally": "call them personally", "Send approved text": "send an approved text",
               "Service follow-up only": "service follow-up only", "Review one product": "review one product",
               "No contact": "no contact needed"}
FEATURE_NAME = {
    "recency": "Days quiet", "n30": "Activity 30d", "n60": "Activity 60d", "n90": "Activity 90d",
    "usd90": "Spending 90d", "trend": "Trend", "mean_gap": "Usual gap", "rhythm_ratio": "Silence vs usual",
}
FEATURE_ORDER = ["recency", "n30", "n60", "n90", "usd90", "trend", "mean_gap", "rhythm_ratio"]
HELP = ("I can explain a customer, say what to do or tell them, draw charts, and answer questions about the whole queue.\n"
        "- explain this customer simply\n"
        "- what should I say to him?\n"
        "- why this action? / show the value score as a pie chart\n"
        "- compare dbd80419 and 1da82973\n"
        "- who should I call first? / top 5 keep warm\n"
        "- how many blocked customers, by reason?\n"
        "- how many high value customers per segment, as a bar chart?\n"
        "- what does Save now mean? / how does the model work?\n"
        "You can also type an 8-character customer ID.")


# ---------- small helpers ----------
def _n(x):
    try:
        return f"{int(x):,}"
    except (TypeError, ValueError):
        return str(x)


def _plural(n, word):
    return f"{n} {word}" + ("" if int(n) == 1 else "s")


def _offer_text(row):
    if row.get("offer_status") == "blocked":
        return f"Offer blocked: {row.get('blocked_reason') or 'an eligibility check failed'}. Service first."
    if row.get("offer_status") == "after_service":
        return "Offer only after the problem is fixed, and only if it fits."
    if row.get("type") == "grow" and row.get("product_suggestion"):
        return f"Offer allowed: {row['product_suggestion']}, if it fits the customer."
    return "No offer is suggested for this customer."


def _trace(tools, cid, ctx):
    res = tools.run("get_working", {"id": cid}, ctx)
    if not res or "error" in res:
        return None, ("I do not have the full working for this customer. Raise trace_limit in settings.json, "
                      "re-run pipeline.py, then ask again.")
    return res, None


def _ctype(t, default="bar"):
    """Chart type the person asked for: pie/donut, line or bar."""
    if re.search(r"\b(pie|donut|doughnut)\b", t):
        return "donut"
    if re.search(r"\bline\b", t):
        return "line"
    if re.search(r"\bbar", t):
        return "bar"
    return default


# ---------- answers built from fixed rules ----------
def _summary(row):
    lines = [f"- Risk: {row['risk_band']} band for going quiet in the next 90 days (a ranking against other customers, not a percentage).",
             f"- Silent for {row['days_quiet']} days. They usually transact about every {row['usual_gap_days']:.0f} days.",
             f"- Recent activity: {_plural(row['txns_30d'], 'transaction')} in the last 30 days, {row['txns_90d']} in the last 90.",
             f"- Value: {row['value_score']} out of 100 (60 or more is high value).",
             f"- Suggested action: {ACTION_NAME.get(row['action'], row['action'])}.",
             "- " + _offer_text(row)]
    if row.get("confidence") == "Not enough evidence":
        lines.append("- Not enough transaction history to judge this customer well. Treat the score as weak.")
    return f"Customer {row['masked_id']} in plain words:\n" + "\n".join(lines)


def _why(row):
    kind = {"save": "At risk of going quiet (High or Medium band) and high value.",
            "warm": "At risk but lower value.",
            "grow": "Stable and high value, with a product gap.",
            "leave": "Stable and lower value."}.get(row["type"], "")
    lines = [f"- Group: {TYPE_NAME.get(row['type'], row['type'])}. {kind}"]
    if row.get("offer_status") == "blocked":
        lines.append("- Action: service follow-up only, because an offer is blocked. Fix the problem first.")
    else:
        lines.append(f"- Action: {ACTION_NAME.get(row['action'], row['action'])}.")
    if row.get("reason_1"):
        lines.append("- " + row["reason_1"])
    if row.get("reason_2"):
        lines.append("- " + row["reason_2"])
    lines.append("- " + _offer_text(row))
    return f"Why customer {row['masked_id']} is in this group:\n" + "\n".join(lines)


def _value(tools, res, ctx, chart=False, kind="bar"):
    v, parts = res["value"], res["working"]["value_parts"]
    lines = [f"- Value score: {v['score']} out of 100. Customers scoring 60 or more are high value.",
             f"- Income ({parts['income']['weight'] * 100:.0f}%): estimated USD {_n(v['income_usd_pm'])} a month, "
             f"ranked above {parts['income']['pct']:.0f}% of customers.",
             f"- Spending over the last 90 days ({parts['usd']['weight'] * 100:.0f}%): USD {_n(v['usd_90d'])}, "
             f"ranked above {parts['usd']['pct']:.0f}% of customers.",
             f"- Products held ({parts['products']['weight'] * 100:.0f}%): {len(v.get('products', []))}, "
             f"ranked above {parts['products']['pct']:.0f}% of customers.",
             "Each part is a rank among all customers, so the score shows where this customer sits, "
             "not an absolute amount."]
    if chart:
        pts = [round(parts[k]["weight"] * parts[k]["pct"], 1) for k in ("income", "usd", "products")]
        tools.run("show_chart", {"chart": kind, "title": "Points each part adds to the value score",
                                 "labels": ["Income", "Spending 90d", "Products"], "values": pts}, ctx)
        lines.insert(1, f"- The chart shows the points each part adds. Together they make {v['score']} out of 100.")
    return "\n".join(lines)


def _drove(tools, res, ctx, kind="bar"):
    model = res["working"]["model"]
    labels, values = [], []
    for f in FEATURE_ORDER:
        if f in model:
            labels.append(FEATURE_NAME[f])
            values.append(round(float(model[f]["contrib"]), 2))
    base = res["working"].get("intercept")
    if base is not None:
        labels.insert(0, "Starting point")
        values.insert(0, round(float(base), 2))
    note = ""
    if kind == "donut":
        kind, note = "bar", " A pie cannot show bars that pull risk down, so I used a bar chart."
    out = tools.run("show_chart", {"chart": kind, "title": "What pushed this customer's risk up or down",
                                   "labels": labels, "values": values}, ctx)
    if "error" in out:
        return "I could not draw that chart for this customer."
    return ("This chart shows what pushed this customer's risk up or down. Blue bars push the risk up, "
            "red bars pull it down. The starting point is where a typical customer begins, and "
            "adding all the bars gives this customer's final risk." + note)


def _steps(res, row):
    m, gates = res["measures"], res["gates"]
    checks = "; ".join(("passed" if g["pass"] else "failed") + f": {g['check']}" for g in gates)
    lines = [
        f"1. Recent activity: {m['txns_90d']} transactions in the last 90 days, and the last one was "
        f"{m['days_since_last']} days ago.",
        f"2. Usual rhythm: about one transaction every {m['usual_gap_days']:.1f} days. The current silence is "
        f"{m['rhythm_ratio']:.2f} times that.",
        f"3. Risk: the model puts them in the {row['risk_band']} band (ranked against other customers for going quiet in the next 90 days).",
        f"4. Value: {res['value']['score']} out of 100 (60 or more is high value).",
        f"5. Eligibility checks: {checks}.",
        f"6. Decision: {res['working']['branch']}.",
    ]
    return f"Step by step for customer {row['masked_id']}:\n" + "\n".join(lines)


def _model_text(res):
    auc = res.get("replay_roc_auc")
    lines = ["The model estimates how likely a customer is to go quiet in the next 90 days, using:",
             "- days since the last transaction",
             "- transactions in the last 30, 60 and 90 days",
             "- spending in the last 90 days",
             "- whether activity is falling",
             "- the customer's usual gap between transactions, and how long they have been silent compared with it.",
             "The measures are combined with fixed weights into one score, and each customer is placed in a High, Medium or Low risk band."]
    if auc is not None:
        lines.append(f"- Replay accuracy (ROC-AUC): {auc}. 0.5 is a coin flip and 1.0 is perfect.")
    if res.get("train_rows"):
        lines.append(f"- Training rows used: {_n(res['train_rows'])}.")
    return "\n".join(lines)


# ---------- understanding the question ----------
SMALLTALK = (r"\s*(hi+e?|hie+|hello+|hey+|hiya|yo|sup|howzit|mhoro|salibonani|sawubona|good (morning|afternoon|evening|day)|"
             r"how are you|how are you doing|how r u|how's it going|what'?s up|hello there|hi there)[ !.?]*")

GLOSSARY = [
    (r"save now", "Save now: the customer is likely to go quiet and is high value (value score 60 or more), so a relationship manager calls them personally."),
    (r"keep warm", "Keep warm: the customer may go quiet but is lower value, so send an approved text message instead of a call."),
    (r"\bgrow\b", "Grow: the customer is not at risk and is high value, and has one product gap. Offer that product if it fits them."),
    (r"leave alone|no contact", "Leave alone: no risk worth acting on and no clear opportunity, so no contact is needed."),
    (r"value score|high value|low value", "Value score: how valuable the customer is to the bank, out of 100. It combines income (40%), spending over 90 days (40%) and products held (20%). Each part is a rank among all customers. 60 or more is high value."),
    (r"risk band|high risk|medium risk|low risk|\brisk\b", "Risk band: High, Medium or Low. The model ranks every customer by how likely they are to go quiet in the next 90 days, using their recent activity and usual rhythm. High is the top of that ranking, then Medium, then Low. It is a ranking, not a percentage chance."),
    (r"rhythm|silence|usual gap", "Silence compared with usual: how long the customer has been quiet divided by how long they normally wait between transactions. 2.0 means twice as long as usual."),
    (r"blocked|offer", "Offer blocked: the customer cannot be offered a product yet, because a check failed (for example an ID check is pending, or the bank risk rating is High). Fix the problem first."),
    (r"evidence|confidence|artefact|artifact", "Evidence: how much transaction history we have. With little history the score is weak, so treat it as a prompt to check in, not a firm call."),
    (r"roc|auc|accura", "Replay accuracy (ROC-AUC): how well the model ranked customers who really went quiet in a replay of past data. 0.5 is a coin flip and 1.0 is perfect."),
]
CUSTOMER_REF = r"\b(him|her|his|hers|he|she|they|them|their|this customer|this one|that customer|the customer|customer)\b"
CHART_WORDS = r"chart|graph|plot|\bpie\b|donut|doughnut|\bbars?\b|visual|draw|diagram|histogram"


def _ids(tools, t, open_id, prior):
    """-> (ids typed in the question that exist, unknown id-like words, customer being discussed)."""
    found = re.findall(r"\b[0-9a-f]{8}\b", t)
    known = [i for i in found if i in tools.by_id]
    unknown = [i for i in found if i not in tools.by_id and re.search(r"\d", i)]
    cid = known[0] if known else None
    if not cid and open_id and str(open_id).lower() in tools.by_id:
        cid = str(open_id).lower()
    if not cid:
        for m in reversed(prior):
            for i in reversed(re.findall(r"\b[0-9a-f]{8}\b", str(m.get("content", "")).lower())):
                if i in tools.by_id:
                    return known, unknown, i
    return known, unknown, cid


def _filters(tools, t):
    """Pull type / band / segment / offer / evidence filters out of the question."""
    f = {}
    if re.search(r"save now|\bsaves?\b|call(ing)? personally", t): f["type"] = "save"
    elif re.search(r"keep warm|\bwarm\b", t): f["type"] = "warm"
    elif re.search(r"\bgrow\b|growth", t): f["type"] = "grow"
    elif re.search(r"leave alone|no contact", t): f["type"] = "leave"
    if re.search(r"high[- ]risk|high band|risk is high", t): f["risk_band"] = "High"
    elif re.search(r"medium[- ]risk|medium band", t): f["risk_band"] = "Medium"
    elif re.search(r"low[- ]risk|low band", t): f["risk_band"] = "Low"
    segs = {r["segment"] for r in tools.Q}
    for sg in segs:
        toks = [x for x in re.split(r"[/ ]", sg.lower()) if len(x) >= 3]
        if any(re.search(r"\b" + re.escape(x) + r"\b", t) for x in toks):
            f["segment"] = sg
            break
    statuses = {r["offer_status"] for r in tools.Q}
    if re.search(r"after service|after_service", t) and "after_service" in statuses: f["offer_status"] = "after_service"
    elif re.search(r"\bblocked\b", t) and "blocked" in statuses: f["offer_status"] = "blocked"
    if re.search(r"not enough evidence|little history|weak evidence", t): f["confidence"] = "Not enough evidence"
    if re.search(r"daily list|today'?s list|for today|today", t): f["daily_list_only"] = True
    if re.search(r"high[- ]value|valuable", t): f["_value"] = "high"
    elif re.search(r"low[- ]value", t): f["_value"] = "low"
    return f


def _select(tools, f):
    rows = tools._filter({k: v for k, v in f.items() if not k.startswith("_")})
    if f.get("_value") == "high":
        rows = [r for r in rows if r["value_score"] >= 60]
    elif f.get("_value") == "low":
        rows = [r for r in rows if r["value_score"] < 60]
    return rows


def _describe(f):
    bits = []
    if f.get("type"): bits.append(f"in the {TYPE_NAME[f['type']]} group")
    if f.get("risk_band"): bits.append(f"with {f['risk_band']} risk")
    if f.get("_value"): bits.append(f"with {f['_value']} value")
    if f.get("segment"): bits.append(f"in the {f['segment']} segment")
    if f.get("offer_status"): bits.append("with offers " + f["offer_status"].replace("_", " "))
    if f.get("confidence"): bits.append(f"with '{f['confidence'].lower()}'")
    if f.get("daily_list_only"): bits.append("on today's daily list")
    return " ".join(bits)


def _group_field(t, f):
    if re.search(r"segment", t): return "segment"
    if re.search(r"risk band|by risk|per risk|risk level", t): return "risk_band"
    if re.search(r"reason", t) and f.get("offer_status") == "blocked": return "blocked_reason"
    if re.search(r"offer", t): return "offer_status"
    if re.search(r"product", t): return "product_suggestion"
    if re.search(r"evidence|confidence", t): return "confidence"
    if re.search(r"\b(by|per|each|every) (action )?(type|group)|per type|by type|action type", t): return "type"
    if re.search(r"reason", t): return "blocked_reason"
    return None


def _scalars(d, limit=8):
    out = []
    for k, v in (d or {}).items():
        if isinstance(v, (int, float, str)) and not isinstance(v, bool):
            out.append(f"- {k.replace('_', ' ').capitalize()}: {v}")
        if len(out) >= limit:
            break
    return "\n".join(out)


# ---------- customer answers added in v2 ----------
def _script(row):
    t, blocked = row["type"], row.get("offer_status") == "blocked"
    reason = row.get("blocked_reason") or ""
    if t == "leave":
        return f"Customer {row['masked_id']}: no contact needed. Churn404 will check again as new transactions arrive."
    todo, say = [], ""
    if blocked:
        todo = [f"Fix the problem first: {reason or 'an eligibility check failed'}.",
                "Do not offer any product yet.",
                "Book a follow-up once it is sorted, and log the outcome in the dashboard."]
        say = ("Good morning, this is [your name] from BancABC. I am calling to help sort out your account so everything "
               "works smoothly for you. " + ("Could we agree a time to complete your ID check?" if "ID" in reason
                                              else "What do you need from us to get this resolved?"))
    elif t == "save":
        todo = [f"Call personally. They have been silent for {row['days_quiet']} days against a usual gap of about {row['usual_gap_days']:.0f}.",
                "Open with how they are getting on, not with a sale.",
                "Ask if anything could be better: fees, the card or the app.",
                "Log what happened in the dashboard."]
        say = ("Good morning, this is [your name] from BancABC. I noticed you have been using your account less than usual "
               "and wanted to check everything is working well for you. Is there anything we could do better, such as fees, "
               "your card or the app?")
    elif t == "warm":
        todo = ["Send the approved text. No call is needed unless they reply.",
                "If they reply HELP, a team member calls them."]
        say = ("Hello, BancABC here. We have not seen you for a while and want to make sure your account works for you. "
               "Reply HELP and a team member will call you.")
    else:
        prod = row.get("product_suggestion") or "product"
        todo = [f"Not at risk, so this is a chance to help, not to rescue. Suggested product: {prod}.",
                "Only offer it if it fits what they do with the bank."]
        say = f"Hello, BancABC here. A {prod} could suit you. Would you like me to explain how it works?"
    notes = []
    if row.get("confidence") == "Not enough evidence":
        notes.append("Not enough history on this customer, so treat the score as a prompt to check in, not a firm call.")
    elif row.get("history_txns", 0) >= 20:
        notes.append("The file holds at most 20 transactions per customer, so part of this score may come from where the file ends.")
    out = f"What to do for customer {row['masked_id']} ({TYPE_NAME.get(t, t)}):\n" + "\n".join("- " + x for x in todo)
    out += f"\n\nSuggested wording (the dashboard's approved text):\n\"{say}\""
    if notes:
        out += "\n\n- " + notes[0]
    return out


def _risk(row):
    lines = [f"- {row['risk_band']} risk band for going quiet in the next 90 days (a ranking, not a percentage).",
             f"- Last transaction was {row['days_quiet']} days ago. They usually wait about {row['usual_gap_days']:.0f} days, "
             f"so the current silence is {row['rhythm_ratio']:.1f} times their usual.",
             f"- Activity: {_plural(row['txns_30d'], 'transaction')} in 30 days, {row['txns_90d']} in 90."]
    if row.get("reason_1"):
        lines.append("- " + row["reason_1"])
    lines.append(f"- Evidence level: {row.get('confidence', 'unknown')} ({row['history_txns']} transactions of history).")
    return f"Risk for customer {row['masked_id']}:\n" + "\n".join(lines)


def _compare(rows):
    a, b = rows[0], rows[1]
    def line(label, fa, fb):
        return f"- {label}: {a['masked_id']} = {fa}; {b['masked_id']} = {fb}"
    out = [line("Group", TYPE_NAME.get(a["type"], a["type"]), TYPE_NAME.get(b["type"], b["type"])),
           line("Risk", a["risk_band"], b["risk_band"]),
           line("Value", f"{a['value_score']}/100", f"{b['value_score']}/100"),
           line("Days silent (usual gap)", f"{a['days_quiet']} ({a['usual_gap_days']:.0f})", f"{b['days_quiet']} ({b['usual_gap_days']:.0f})"),
           line("Action", ACTION_NAME.get(a["action"], a["action"]), ACTION_NAME.get(b["action"], b["action"]))]
    first = a if (a["rank"] <= b["rank"]) else b
    return (f"Comparing {a['masked_id']} and {b['masked_id']}:\n" + "\n".join(out) +
            f"\n\nIn the queue, {first['masked_id']} comes first (rank {first['rank']}).")


def _facts(row):
    """Compact facts handed to the small local model so it needs no tool calls."""
    keys = ("masked_id", "segment", "type", "action", "risk_band", "value_score", "days_quiet", "usual_gap_days",
            "rhythm_ratio", "txns_30d", "txns_90d", "history_txns", "confidence", "offer_status", "blocked_reason",
            "product_suggestion", "reason_1", "reason_2")
    return "Facts about the customer on screen (use only these numbers): " + json.dumps({k: row.get(k) for k in keys})


# ---------- the rules engine ----------
def _rules(tools, question, open_id, ctx, prior=()):
    t = " ".join(question.lower().split())
    known, unknown, cid = _ids(tools, t, open_id, prior)
    kind = _ctype(t)
    wants_chart = bool(re.search(CHART_WORDS, t))
    refers = bool(re.search(CUSTOMER_REF, t))
    f = _filters(tools, t)

    # small talk
    if re.fullmatch(SMALLTALK, t):
        return "Hello. Open a customer and ask me to explain them or say what to do, or ask about the whole queue."
    if re.fullmatch(r"\s*(thanks|thank you|thx|cool|ok|okay|nice|great)[ !.]*", t):
        return "You're welcome. Ask me anything else about the queue or a customer."
    if unknown and not known:
        return f"I could not find a customer with ID {unknown[0]}. Check the ID or open the customer on the screen."

    # what do the words mean?
    if not known and not refers and re.search(r"what (is|are|does|do)|\bmean|define|meaning|difference", t):
        for pat, text in GLOSSARY:
            if re.search(pat, t):
                return text

    # model, data quality, comparison of models
    if not known and re.search(r"how does the model|how the model|model work|explain the model|how accurate|can i trust|trust the model|accuracy", t):
        return _model_text(tools.run("explain_model", {}, ctx))
    if not known and re.search(r"data (health|quality)|missing data|data problem|data issue", t):
        s = _scalars(tools.run("get_health", {}, ctx))
        return ("Data check for the loaded file:\n" + s) if s else "There is no data-quality report for this file."
    if not known and re.search(r"model comparison|compare (the )?models|baseline|ways of ranking", t):
        s = _scalars(tools.run("get_comparison", {}, ctx))
        return ("Model comparison:\n" + s) if s else "There is no model comparison for this file."

    # two customers
    if len(known) >= 2 or (len(known) == 1 and re.search(r"compare|versus|\bvs\b|difference between", t)
                           and len(set(re.findall(r"\b[0-9a-f]{8}\b", t))) >= 2):
        return _compare([tools.by_id[i] for i in dict.fromkeys(known)][:2])

    # distribution of one number across the queue
    if not known and re.search(r"distribution|histogram|spread|how are .* spread", t):
        field = ("value_score" if re.search(r"value", t) else "days_quiet" if re.search(r"quiet|silent|days", t)
                 else "txns_90d" if re.search(r"transaction|activity", t) else "score")
        nice = {"score": "risk scores", "value_score": "value scores", "days_quiet": "days of silence", "txns_90d": "transactions in 90 days"}[field]
        res = tools.run("chart_queue", {"chart": "histogram", "field": field, "title": f"How {nice} are spread", **{k: v for k, v in f.items() if k in ("type", "risk_band", "segment", "offer_status", "daily_list_only")}}, ctx)
        if "error" in res:
            return "No customers match, so there is nothing to chart."
        return (f"Here is how the {nice} are spread. Taller bars mean more customers fall in that range.\n"
                f"- Customers counted: {_n(res.get('customers', 0))}")

    # questions about the whole queue
    customer_only = refers and cid and not re.search(r"customers|queue|everyone|all of them", t)
    counting = re.search(r"how many|count|number of|total|percent|share of|breakdown|average|avg", t)
    list_q = None if counting else re.search(r"top \d+|first \d+|\blist\b|who (should|do|to|are)|which customers|priorit|biggest|most urgent|call first|call today|next to call", t)
    count_q = counting or re.search(r"\bper\b|\bby\b|\beach\b|\bsplit\b", t)
    queue_words = re.search(r"customers|queue|everyone|\ball\b|how many|count|number of|\bper\b|\bby\b|each|top \d+|first \d+|"
                            r"who (should|do|to)|priorit|which customers|percent|breakdown|average|total|daily list|call first", t)
    if not known and not customer_only and (queue_words or not cid) and (list_q or count_q or f or _group_field(t, f)):
        rows = _select(tools, f)
        desc = _describe(f)
        if list_q and not _group_field(t, f):
            m = re.search(r"(?:top|first)\s+(\d+)|(\d+)\s+(?:customers|people)", t)
            n = min(int(next(g for g in m.groups() if g)) if m else 5, 15)
            if not f.get("type") and re.search(r"call", t):
                rows = [r for r in rows if r["type"] == "save"]
                desc = "in the Save now group"
            if not rows:
                return "No customers match that."
            lines = [f"- {r['masked_id']} (rank {r['rank']}): {TYPE_NAME.get(r['type'], r['type'])}, value {r['value_score']}/100, "
                     f"silent {r['days_quiet']} days, {ACTION_NAME.get(r['action'], r['action'])}" for r in rows[:n]]
            k = min(n, len(rows))
            return ((f"Top {k} {'customer' if k == 1 else 'customers'} {desc}".strip() + ", in priority order:\n") + "\n".join(lines) +
                    "\nType any ID to hear the full story.")
        g = _group_field(t, f)
        if not g and not f and not wants_chart and not re.search(r"how many|count|number of|total", t):
            pass  # fall through to the customer / model sections below
        else:
            n = len(rows)
            word = "customer" if n == 1 else "customers"
            head = f"{_n(n)} {word} {desc}".strip() if desc else f"{_n(n)} {word} in the queue"
            if not n:
                return "No customers match that."
            avg = round(sum(r["value_score"] for r in rows) / n, 1)
            if g:
                grp = dict(list(tools._group(rows, g).items())[:12])
                lines = [f"- {TYPE_NAME.get(k, k) if g == 'type' else k}: {_n(v)} ({v / n * 100:.0f}%)" for k, v in grp.items()]
                if wants_chart:
                    ct = kind if kind in ("bar", "donut", "line") else ("donut" if len(grp) <= 5 else "bar")
                    tools.run("show_chart", {"chart": ct, "title": f"Customers by {g.replace('_', ' ')}" + (f" ({desc})" if desc else ""),
                                             "labels": [TYPE_NAME.get(k, k) if g == "type" else k for k in grp], "values": list(grp.values())}, ctx)
                return f"{head}, split by {g.replace('_', ' ')}:\n" + "\n".join(lines)
            if wants_chart:
                by = tools._group(rows, "type")
                ct = kind if kind in ("bar", "donut", "line") else "donut"
                tools.run("show_chart", {"chart": ct, "title": "Customers by action type" + (f" ({desc})" if desc else ""),
                                         "labels": [TYPE_NAME.get(k, k) for k in by], "values": list(by.values())}, ctx)
            return f"{head}.\n- Average value score: {avg} out of 100."

    # questions about one customer
    customer_words = re.search(r"customer|explain|why|value|worth|score|chart|graph|step|detail|working|action|reason|decision|"
                               r"drove|contribut|summary|next|say|tell|call|text|message|script|wording|offer|product|risk|"
                               r"chance|about|overview|more|simply|mean|do ", t) or refers
    if not cid:
        about_one = refers or re.search(r"explain|why (is|this|did)|this one|what should i (do|say)|value score|step by step", t)
        return ("Open a customer on the screen first, or type their 8-character ID, then ask again.\n" + HELP) if about_one else None
    row = tools.by_id[cid]

    if re.search(r"what (should|do|can|shall|would) (i|we)\b.*\b(do|say|tell|ask|offer)|what to (say|tell|do|ask)|tell (him|her|them)|"
                 r"\bscript\b|wording|talk to|speak to|how (do|should|can) i (approach|handle|call|talk|speak)|call (him|her|them)|"
                 r"next step|what now|what next|advice|recommend", t):
        return _script(row)
    if re.search(r"value|worth|valuable", t):
        res, err = _trace(tools, cid, ctx)
        return err or _value(tools, res, ctx, wants_chart, _ctype(t))
    if wants_chart or re.search(r"drove|contribut|push|pull|factor|influence|what made|what caused", t):
        res, err = _trace(tools, cid, ctx)
        return err or _drove(tools, res, ctx, _ctype(t))
    if re.search(r"step|detail|working|walk|calculat|how was|how did|break ?down|in depth|elaborate|expand|go on|tell me more|\bmore\b|everything|full", t):
        res, err = _trace(tools, cid, ctx)
        return err or _steps(res, row)
    if re.search(r"offer|product|cross.?sell|sell|blocked", t):
        return f"Offers for customer {cid}:\n- " + _offer_text(row)
    if re.search(r"\brisk|chance|likely|churn|leaving|going quiet|quiet|silent|how long", t):
        return _risk(row)
    if re.search(r"why|reason|action|decision|because|justify", t):
        return _why(row)
    if re.search(r"summar|simply|overview|about|explain|who is (he|she|this)|how is (he|she|this)|how are they|tell me (about|more)|status|what is (he|she|this|it)\b|describe|^him$|^her$|^(and )?(he|she|they)\??$", t):
        return _summary(row)
    return None



# ---------- the local model (Ollama) ----------
def _ollama_has(model):
    try:
        with urllib.request.urlopen(OLLAMA + "/api/tags", timeout=2) as r:
            names = [m.get("name", "") for m in json.load(r).get("models", [])]
    except Exception:
        return False
    return model in names


def _post(url, body, timeout):
    req = urllib.request.Request(url, json.dumps(body).encode(), {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


def _chat_local(tools, msgs, open_id, model, ctx, deadline, facts=None, use_tools=False):
    specs = [{"type": "function", "function": {"name": t["name"], "description": t["description"],
                                               "parameters": t["input_schema"]}} for t in agent_tools.TOOL_SCHEMAS]
    if facts or use_tools:
        sysmsg = agent_tools._system(open_id) + ("\n" + facts if facts else "")
    else:
        sysmsg = ("You are the Churn404 assistant inside a bank's customer-retention dashboard. Answer briefly in plain, "
                  "friendly English. If asked about customer data, say you can explain customers, show charts and count the queue.")
    convo = [{"role": "system", "content": sysmsg}] + msgs
    for _ in range(MAX_ROUNDS + 1):
        left = deadline - time.time()
        if left <= 0:
            raise TimeoutError("time budget used up")
        body = {"model": model, "messages": convo, "stream": False, "keep_alive": "30m",
                "options": {"temperature": 0.2, "num_predict": 220}}
        if use_tools:           # tools only for data questions; facts or general chat need none (much faster)
            body["tools"] = specs
        res = _post(OLLAMA + "/api/chat", body, timeout=left)
        m = res.get("message") or {}
        calls = m.get("tool_calls") or []
        if not calls:
            text = (m.get("content") or "").strip()
            if not text:
                raise ValueError("empty answer")
            return text
        convo.append({"role": "assistant", "content": m.get("content", ""), "tool_calls": calls})
        for c in calls:
            f = c.get("function") or {}
            args = f.get("arguments") or {}
            if isinstance(args, str):
                try:
                    args = json.loads(args)
                except ValueError:
                    args = {}
            out = tools.run(f.get("name"), args, ctx)
            convo.append({"role": "tool", "content": json.dumps(out)[:6000]})
    raise ValueError("too many tool steps")



def _mode():
    """settings.json -> "ai_mode": "fast" (default) or "smart". Read each time, so no restart is needed."""
    try:
        return json.load(open(Path(__file__).resolve().parent / "settings.json")).get("ai_mode", "fast")
    except Exception:
        return "fast"


def _rephrase(text, question, model, deadline):
    """Ask the local model to reword a rules answer. Returns None if it is slow, empty or changes any number."""
    left = deadline - time.time()
    if left <= 0:
        return None
    system = ("Rewrite the answer below in warm, plain, friendly English for a bank relationship manager. "
              "Keep EVERY number, ID and fact exactly as given. Do not add or remove facts. "
              "Do not add questions, offers, advice or new topics. Keep lists as lines starting with '- '. Be brief.")
    res = _post(OLLAMA + "/api/chat", {"model": model, "stream": False,
                                       "messages": [{"role": "system", "content": system},
                                                    {"role": "user", "content": f"Question: {question}\n\nAnswer to rewrite:\n{text}"}],
                                       "keep_alive": "30m", "options": {"temperature": 0.2, "num_predict": 350}}, timeout=left)
    out = ((res.get("message") or {}).get("content") or "").strip()
    if not out or any(n.rstrip(".,") not in out for n in set(re.findall(r"\d[\d,.]*", text))):
        return None
    if ("?" in out and "?" not in text) or len(out) > 1.5 * len(text) + 60:     # the model added questions or padding
        return None
    return out



def _chat_smalltalk(question, model, deadline):
    """A short, friendly reply from the local model. Returns None if it is slow, long, or strays off topic."""
    left = deadline - time.time()
    if left <= 0:
        return None
    system = ("You are the Churn404 assistant in a bank's customer-retention dashboard. Reply to the greeting in ONE short, "
              "friendly sentence, then in a second sentence say you can explain a customer, say what to do or tell them, "
              "draw charts, or count the queue. Do not mention accounts, loans, cards or products. Do not ask more than one question.")
    res = _post(OLLAMA + "/api/chat", {"model": model, "stream": False, "keep_alive": "30m",
                                       "messages": [{"role": "system", "content": system}, {"role": "user", "content": question}],
                                       "options": {"temperature": 0.3, "num_predict": 70}}, timeout=left)
    out = ((res.get("message") or {}).get("content") or "").strip()
    if not out or len(out) > 260 or re.search(r"account|loan|card|mortgage|invest|savings|open(ing)? a", out, re.I):
        return None
    return out


def _warm():
    """Load the local model into memory in the background, so the first real question is not slow."""
    try:
        cfg = json.load(open(Path(__file__).resolve().parent / "settings.json"))
        model = cfg.get("local_model", "qwen2.5:3b")
        if _ollama_has(model):
            _post(OLLAMA + "/api/generate", {"model": model, "prompt": "hi", "stream": False, "keep_alive": "30m",
                                             "options": {"num_predict": 1}}, timeout=120)
    except Exception:
        pass


import threading
threading.Thread(target=_warm, daemon=True).start()

# ---------- entry point ----------
def answer(tools, messages, open_id, model):
    msgs = [{"role": "assistant" if m.get("role") == "assistant" else "user",
             "content": str(m.get("content", ""))[:2000]} for m in messages[-6:] if m.get("content")]
    if not msgs or msgs[-1]["role"] != "user":
        raise ValueError("Nothing to answer.")
    question = msgs[-1]["content"]

    # 0. Smart mode: let the local model say hello (checked, and falls back to the fixed hello).
    if _mode() == "smart" and re.fullmatch(SMALLTALK, " ".join(question.lower().split())) and _ollama_has(model):
        try:
            hi = _chat_smalltalk(question, model, time.time() + 15)
            if hi:
                return {"reply": hi, "charts": [], "model": f"local:{model}"}
        except Exception:
            pass

    # 1. Fixed rules first: instant, and they read the dashboard's own data.
    ctx = {"charts": []}
    prior = msgs[:-1]
    text = _rules(tools, question, open_id, ctx, prior)
    if text is not None:
        # Smart mode: the rules found the facts; the local model only rewords them (never the approved call wording).
        if (_mode() == "smart" and len(text) > 90 and re.search(r"\d", text) and "Suggested wording" not in text
                and "I can explain a customer" not in text and not text.startswith(("Hello", "You're welcome", "I could not"))
                and _ollama_has(model)):
            try:
                nice = _rephrase(text, question, model, time.time() + 25)
                if nice:
                    return {"reply": nice, "charts": ctx["charts"], "model": f"local:{model}+rules"}
            except Exception:
                pass
        return {"reply": text, "charts": ctx["charts"], "model": "rules"}

    # 2. Questions the rules do not recognise: try the local model, briefly.
    if _ollama_has(model):
        ctx = {"charts": []}
        try:
            _, _, cid = _ids(tools, question.lower(), open_id, prior)
            facts = _facts(tools.by_id[cid]) if cid else None
            data_q = bool(re.search(r"customer|queue|how many|chart|graph|score|segment|risk|value|transaction|churn|offer|blocked", question.lower()))
            text = _chat_local(tools, msgs, open_id, model, ctx, time.time() + BUDGET_S, facts, use_tools=data_q and not facts)
            return {"reply": text, "charts": ctx["charts"], "model": f"local:{model}"}
        except Exception:
            pass

    # 3. Nothing matched: say what can be asked.
    return {"reply": HELP, "charts": [], "model": "rules"}