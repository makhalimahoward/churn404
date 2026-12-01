"""Abby for the Relationship Manager. Read-only, branch-only. Standard library only.

How Abby answers
1. Branch questions (no customer selected): rule-based, from the RM's own share of the branch.
2. Customer questions (a customer is selected): first, Abby works out what is being asked (topics, synonyms,
   typos, follow-ups such as "and the weights?"). Known topics are answered from the customer's record, with the
   calculation shown step by step. This works whether or not the local model is running.
3. Anything else goes to the local model, with the record as its only source. Its figures are checked against
   the record. If the model is not running, Abby says what she can answer.

Privacy
- No names, phone numbers, emails or the hashing salt are loaded here. Masked IDs only.
- The replay outcome (went_quiet) is test data. It is always labelled as such.
"""
import difflib
import json
import math
import re
import urllib.request

import local_ai

LABEL = {"save": "Save now", "warm": "Keep warm", "grow": "Grow", "leave": "Leave alone"}

CHIPS = [
    {"label": "Who to call first?", "text": "who should i call first?"},
    {"label": "Quiet 90+ days", "text": "how many are quiet 90 days or more?"},
    {"label": "Follow-ups due", "text": "follow-ups due"},
    {"label": "Summary", "text": "give me a summary"},
]

CUSTOMER_CHIPS = [
    {"label": "What to say", "text": "what should i say to them?"},
    {"label": "Value score", "text": "how is the value score worked out?"},
    {"label": "Why on the list?", "text": "why is this customer on the list?"},
    {"label": "Risk working", "text": "show me how the risk score was worked out"},
    {"label": "Revenue", "text": "what is their revenue and what would we lose?"},
    {"label": "Offers", "text": "can we offer them a product?"},
    {"label": "Model", "text": "when was the model trained and tested?"},
]

HELP = ("I can tell you who to call first, how many customers are quiet, and what is due. "
        "Select a customer and I can explain them in detail: their value score, why they are on the list, "
        "their revenue, whether we can offer them anything, and how the model worked them out. "
        "I only read your own branch, and I change nothing.\n"
        "- **Who should I call first?**\n"
        "- **How many are quiet 90 days or more?**\n"
        "- **Follow-ups due**\n"
        "- **Summary**\n"
        "- **Why is 67191181 on the list?**")

# Greetings and small talk, however they are typed: "hiE", "hey", "bro", "thanks"
GREET = re.compile(r"(h+i+e*|hello+|hey+( there)?|hiya|yo+|sup|howdy|good (morning|afternoon|evening)|morning|bro|boss"
                   r"|thanks?( you)?|cheers|ok|okay)[ !.?]*")
THANKS = re.compile(r"thanks?( you)?|cheers")

# Words that mean "the whole list", even when a customer is selected
LIST_WORDS = re.compile(
    r"\b(who should|call first|summary|overview|follow-?ups? due|high.?risk|csv|export|download|my list|my branch)\b"
    r"|\bhow many\b.*\b(quiet|silent|alert)\b")

# Topics, with the words people use for them. Order below breaks ties
TOPIC_WORDS = {
    "value": ["value", "valuable", "worth", "value score", "high value", "weight", "weights", "points", "score breakdown"],
    "score": ["score", "probability", "likelihood", "chance", "model score", "risk score"],
    "offer": ["offer", "offers", "suggest", "suggestion", "recommend", "recommendation", "cross sell", "cross-sell",
              "upsell", "eligible", "eligibility", "blocked", "allowed", "gate", "gates", "kyc", "id check",
              "verified", "frozen", "restricted", "can we sell"],
    "churn": ["churn", "leave", "how soon", "when will", "likely to leave", "window", "alert"],
    "replay": ["went quiet", "did they go quiet", "replay", "test outcome", "actually", "actually happened", "outcome"],
    "case": ["follow", "callback", "case", "note", "notes", "contacted", "called", "logged", "actions", "history of contact"],
    "model": ["model", "train", "trained", "training", "tested", "test date", "features", "factor", "factors",
              "coefficient", "coefficients", "accuracy", "accurate", "auc", "logistic", "regression", "how good"],
    "revenue": ["revenue", "earn", "make", "monthly", "per month", "annual", "lose", "lost", "income from",
                "worth to the bank", "balance", "margin", "fee"],
    "silence": ["silent", "silence", "quiet", "gap", "usual", "rhythm", "ratio", "last transaction", "last active",
                "last activity", "inactive", "days since"],
    "transactions": ["transaction", "transactions", "how often", "txn", "txns", "activity", "spending"],
    "products": ["product", "products", "hold", "holds", "own", "have"],
    "why": ["why", "reason", "reasons", "flagged", "on the list", "why is this", "why are they"],
    "band": ["band", "risk level", "risk band", "how risky"],
    "type": ["type", "category", "action", "what to do", "call type", "save now", "keep warm", "grow", "leave alone"],
    "segment": ["segment", "retail", "sme", "corporate", "trust", "ngo"],
    "currency": ["currency", "banks in", "zwg", "gbp", "eur", "zar"],
    "next": ["what should i say", "what do i say", "what to say", "what can i say", "say to", "script", "talk to",
             "talking points", "approach", "next step", "next steps", "what next", "pitch", "conversation",
             "tell him", "tell her", "tell them", "call him", "call her", "call them", "how do i start", "opening", "do next", "what now", "what do i do"],
    "about": ["who is", "tell me about", "summary of", "about them", "about this customer", "profile", "overview"],
}
PRIORITY = ["next", "value", "score", "offer", "churn", "replay", "case", "model", "revenue", "silence",
            "transactions", "products", "band", "type", "why", "segment", "currency", "about"]

MODEL_NAMES = {
    "recency": "days since their last transaction",
    "n30": "transactions in the last 30 days",
    "n60": "transactions in the last 60 days",
    "n90": "transactions in the last 90 days",
    "usd90": "USD spent in the last 90 days",
    "trend": "activity trend (falling activity raises risk)",
    "mean_gap": "their usual gap between transactions",
    "rhythm_ratio": "silence compared with their own rhythm",
}

SYSTEM = (
    "You are Abby, a read-only assistant for a BancABC relationship manager. You are looking at ONE customer, "
    "identified only by a masked ID. Answer the question using ONLY the RECORD given. If the answer is not in the "
    "record, say so plainly and do not guess. Quote numbers exactly as they appear in the record. When you explain "
    "a calculation, show the steps using the record's own fields. The model score ranks customers, it is not a "
    "probability. The field replay_outcome_went_quiet is from the test data, so say that it is the test outcome and "
    "never present it as something that happened live. Eligibility and offers come from the gates in the record. "
    "Never invent names, phone numbers or emails; you do not have them. Keep answers short and plain, in a friendly "
    "tone. Write for a bank employee who is not a data scientist."
)


def _plural(n, word):
    return f"{n} {word}{'' if n == 1 else 's'}"


def _f(x, nd=1):
    try:
        return f"{float(x):,.{nd}f}"
    except (TypeError, ValueError):
        return str(x)


def _alert(r):
    return str(r.get("alert") or "").split(".")[0]


def _reply(text, chips=CHIPS, intent="help"):
    return {"reply": text, "chips": chips, "intent": intent}


# ---------------------------------------------------------------- the record for one customer

FIELDS = ["masked_id", "rank", "segment", "type", "action", "risk_band", "score", "confidence", "signal",
          "value_score", "days_quiet", "usual_gap_days", "rhythm_ratio", "txns_30d", "txns_90d", "history_txns",
          "last_txn_date", "customer_status", "kyc_status", "risk_rating", "eligible", "blocked_reason",
          "offer_status", "product_suggestion", "blocked_offer", "reason_1", "reason_2", "in_daily_list",
          "home_branch", "native_currency", "balance_usd_est", "est_annual_revenue_usd", "revenue_pm_usd",
          "products", "alert", "churn_days", "churn_window"]


def _truth(v):
    if isinstance(v, str):
        return v.strip().lower() in ("true", "1", "yes")
    return bool(v)


def build_customer(row, trace, case, actions, model_info, branch_avg=None):
    """Everything Abby may know about one customer. Built by the server from the RM's own branch only."""
    rec = {k: row.get(k) for k in FIELDS}
    rec["eligible"] = _truth(row.get("eligible"))
    rec["in_daily_list"] = _truth(row.get("in_daily_list"))
    rec["replay_outcome_went_quiet"] = row.get("went_quiet")   # test data, not known live
    rec["open_case"] = case or None
    rec["recent_actions"] = actions or []
    rec["branch_avg_revenue_pm_usd"] = branch_avg
    if trace:
        tx = trace.get("transactions_90d") or []
        rec["transactions_90d"] = tx[-20:]
        rec["transactions_90d_total"] = len(tx)
        rec["measures"] = trace.get("measures")
        rec["value_detail"] = trace.get("value")
        rec["gates_detail"] = trace.get("gates")
        rec["working"] = trace.get("working")
    else:
        rec["working"] = None
        rec["working_note"] = ("No detailed working is stored for this customer. The pipeline keeps working "
                               "for the top customers of each type only (trace_limit in settings).")
    return {"record": rec, "model": model_info or {}}


def _record_summary(customer, note):
    r = customer["record"]
    lines = [f"**{r['masked_id']}** is {LABEL.get(r.get('type'), r.get('type'))}. "
             f"What to do: {r.get('action') or 'nothing'}."]
    for k in ("reason_1", "reason_2"):
        if r.get(k):
            lines.append(f"- {r[k]}")
    lines.append(f"- Value score {r.get('value_score')}, risk band {r.get('risk_band')}")
    lines.append(f"- Silent {r.get('days_quiet')} days, usually every {r.get('usual_gap_days')} days")
    lines.append(f"- Revenue a month USD {r.get('revenue_pm_usd')}")
    lines.append(f"- Offer: {r.get('product_suggestion') or r.get('blocked_reason') or 'none'}")
    if note:
        lines.append("The local model is not running, so I can only answer the questions I know how to work out. "
                     "Ask about the value score, why they are on the list, revenue, offers, silence, transactions, "
                     "when they might leave, or how the model was trained.")
    return "\n".join(lines)


def _record_numbers(obj):
    out = []
    if isinstance(obj, dict):
        for v in obj.values():
            out += _record_numbers(v)
    elif isinstance(obj, list):
        for v in obj:
            out += _record_numbers(v)
    elif isinstance(obj, bool) or obj is None:
        pass
    elif isinstance(obj, (int, float)):
        out.append(float(obj))
    elif isinstance(obj, str):
        out += [float(x) for x in re.findall(r"\d+(?:\.\d+)?", obj)]
    return out


def _check_numbers(reply, customer):
    """Flag any figure in a model answer that is not in the record, so staff check it on the card."""
    known = _record_numbers(customer)
    missing = set()
    for s in re.findall(r"\d+(?:\.\d+)?", reply):
        x = float(s)
        dec = len(s.split(".")[1]) if "." in s else 0
        if not any(round(k, dec) == x for k in known):
            missing.add(s)
    if missing:
        reply += ("\n\nPlease check these figures on the card, as they are not in the record: "
                  + ", ".join(sorted(missing, key=float)) + ".")
    return reply


def _chat(model, system, user_text, timeout=25, options=None):
    """One chat turn with the local model. Raises if the model is not reachable."""
    body = {"model": model, "stream": False, "keep_alive": "30m",
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user_text}],
            "options": options or {"temperature": 0.3, "num_predict": 400}}
    req = urllib.request.Request(local_ai.OLLAMA + "/api/chat", json.dumps(body).encode(),
                                 {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        out = json.load(r)["message"]["content"].strip()
    return out or None


def ask_local(model, question, customer, timeout=25):
    """Ask the local model about one customer. The record is its only source."""
    record = json.dumps(customer, default=str, separators=(",", ":"))
    return _chat(model, SYSTEM, f"RECORD: {record}\n\nQUESTION: {question}", timeout,
                 {"temperature": 0.1, "num_predict": 400})


def ollama_status(model):
    """Is the local model running, and is the chosen model installed? Tells the RM what Abby can do."""
    try:
        with urllib.request.urlopen(local_ai.OLLAMA + "/api/tags", timeout=2) as r:
            names = [m.get("name", "") for m in json.load(r).get("models", [])]
    except Exception:
        return {"running": False, "model": model, "has_model": False}
    return {"running": True, "model": model, "has_model": model in names}


def ask_for(model):
    return lambda question, customer: ask_local(model, question, customer)


BRANCH_SYSTEM = (
    "You are Abby, a friendly, read-only assistant for a BancABC relationship manager. You can chat normally and "
    "answer questions about the branch. Use ONLY the CONTEXT for facts and numbers. Customers appear only as masked "
    "IDs, and you must never invent names or numbers. Keep answers short and warm. If asked to change anything, "
    "say you cannot change anything, you only read the list."
)


def branch_context(share, followups):
    """The branch picture for open questions. Masked IDs only, and only the top of the list."""
    rows = [r for r in share.get("rows") or [] if r.get("type") != "leave"][:5]
    due = sum(1 for f in followups.get("rows") or [] if f.get("due"))
    return {"counts": share.get("counts"),
            "branch_average_revenue_pm_usd": share.get("arpu_usd_pm"),
            "revenue_at_risk_usd_12m": share.get("revenue_at_risk_usd_12m"),
            "follow_ups_due": due,
            "top_of_list": [{"masked_id": r.get("masked_id"), "type": r.get("type"),
                             "days_quiet": r.get("days_quiet"), "alert": _alert(r),
                             "reason": r.get("reason_1")} for r in rows]}


# ---------------------------------------------------------------- understanding the question

def _clean(text):
    t = re.sub(r"\s+", " ", (text or "").lower()).strip()
    t = re.sub(r"\b(abby|please|pls|hey|hi|hello|can you|could you|would you|tell me|just)\b", " ", t)
    return re.sub(r"\s+", " ", t).strip(" ?!.,")


def _topic(t, last=None):
    """The topic the question is about. Synonyms count, a close misspelling counts, and a short follow-up
    such as 'and the weights?' or 'why?' continues the previous topic."""
    scores, covered = {}, set()
    for topic, kws in TOPIC_WORDS.items():
        for kw in kws:
            if re.search(r"\b" + re.escape(kw) + r"\b", t):
                scores[topic] = scores.get(topic, 0) + 1
                covered.update(kw.split())
    singles = {kw: topic for topic, kws in TOPIC_WORDS.items() for kw in kws if " " not in kw}
    for w in re.findall(r"[a-z]{4,}", t):
        if w in covered:
            continue
        m = difflib.get_close_matches(w, list(singles), n=1, cutoff=0.82)
        if m:
            scores[singles[m[0]]] = scores.get(singles[m[0]], 0) + 1
    if scores:
        best = max(scores.values())
        for p in PRIORITY:
            if scores.get(p) == best:
                return p
    if last and len(t.split()) <= 4:
        return last
    return None


# ---------------------------------------------------------------- answers worked from the record

def _value_answer(c):
    r = c["record"]
    w = r.get("working") or {}
    vd = r.get("value_detail") or {}
    vs = r.get("value_score")
    thr = w.get("value_threshold", (c["model"].get("value") or {}).get("high_threshold"))
    verdict = "high value" if thr is not None and vs is not None and vs >= thr else "not high value"
    head = (f"**{r['masked_id']}** has a value score of **{vs}** out of 100. That is {verdict}; "
            f"the line is {thr}.")
    parts = w.get("value_parts")
    if not parts:
        return head + ("\nThe working behind this score is not stored for this customer, so I cannot show the parts. "
                       "The score combines income, spending over the last 90 days and products held, each ranked "
                       "against the other scored customers.")
    inputs = {"income": f"estimated income USD {_f(vd.get('income_usd_pm'), 0)} a month",
              "usd": f"USD {_f(vd.get('usd_90d'), 0)} spent in the last 90 days",
              "products": f"{len(vd.get('products') or [])} products held"}
    names = {"income": "Income", "usd": "Spending", "products": "Products"}
    lines, total = [], 0.0
    for k in ("income", "usd", "products"):
        p = parts[k]
        pts = p["pct"] * p["weight"]
        total += pts
        lines.append(f"- {names[k]}: {inputs[k]}. Higher than {p['pct']:.0f}% of scored customers, "
                     f"so {p['pct']:.0f} × {p['weight']} = {_f(pts)} points")
    lines.append(f"Add those up: {_f(total)}, which rounds to {round(total)}.")
    if vs is not None and abs(round(total) - float(vs)) > 0.5:
        lines.append(f"Note: the parts add up to {round(total)}, but the stored score is {vs}. "
                     "Check the pipeline before quoting either.")
    return head + "\nHere is how it is built:\n" + "\n".join(lines)


FEATURE_WORDS = [   # checked in this order, so "USD in 90 days" is not mistaken for "transactions in 90 days"
    ("usd90", [r"\busd\b", r"money", r"amount", r"moved"]),
    ("trend", [r"trend"]),
    ("mean_gap", [r"usual gap", r"mean gap", r"average gap"]),
    ("rhythm_ratio", [r"rhythm", r"ratio", r"silence (÷|/|divided)"]),
    ("recency", [r"days since", r"since (their |the )?last", r"recency", r"days silent"]),
    ("n30", [r"\b30\b"]),
    ("n60", [r"\b60\b"]),
    ("n90", [r"\b90\b"]),
]
FEATURE_ASK = re.compile(r"contribut|effect|push|z.?score|standard|calculat|worked out|work out|how did you get|"
                         r"how do you get|working|show me the (math|maths|sum)|step")


def _feature_in(t):
    for key, pats in FEATURE_WORDS:
        if any(re.search(p, t) for p in pats):
            return key
    return None


def _feature_line(k, f):
    up = f["contrib"] >= 0
    nm = MODEL_NAMES.get(k, k)
    nm = nm[0].upper() + nm[1:]
    return (f"- {nm}: this customer {_f(f['value'], 2)}. "
            f"A typical customer is {_f(f['mean'], 2)} (spread {_f(f['scale'], 2)}), so they are "
            f"({_f(f['value'], 2)} − {_f(f['mean'], 2)}) ÷ {_f(f['scale'], 2)} = {f['z']:+.2f}. "
            f"The model weight is {f['coef']:+.2f}, so {f['z']:+.2f} × {f['coef']:+.2f} = **{f['contrib']:+.2f}** "
            f"({'raises' if up else 'lowers'} risk)")


def _feature_answer(c, k):
    r = c["record"]
    w = r.get("working") or {}
    f = (w.get("model") or {}).get(k)
    if not f:
        return _score_answer(c)
    return (f"Here is the working for **{MODEL_NAMES.get(k, k)}** on **{r['masked_id']}**:\n" + _feature_line(k, f) +
            "\nIn plain words: we compare the customer with a typical one, multiply by how much the model "
            "cares about that measure, and the result is how far it pushes the risk up or down. "
            "Ask for the full risk working to see all eight measures added together.")


def _score_answer(c):
    r = c["record"]
    w = r.get("working") or {}
    model = w.get("model") or {}
    if not model:
        return (f"The model score for **{r['masked_id']}** is {r.get('score')}. It is used to rank customers by how "
                "likely they are to go quiet in the next 90 days, so read it as a ranking more than a promise. "
                f"Their risk band is {r.get('risk_band')}. The step-by-step working is not stored for this customer.")
    lines = [f"Here is how the risk score for **{r['masked_id']}** is worked out, step by step.",
             "For each of 8 measures: compare the customer with a typical one, then multiply by the model's weight.",
             ]
    for k, f in model.items():
        lines.append(_feature_line(k, f))
    total = sum(f["contrib"] for f in model.values())
    lines.append(f"Add the eight effects: **{total:+.2f}**. Add the model's starting value {_f(w.get('intercept'), 2)}: "
                 f"**{_f(w.get('logit'), 2)}**.")
    lines.append(f"The model turns that into a score between 0 and 1 using 1 ÷ (1 + e^−{_f(w.get('logit'), 2)}) = "
                 f"**{_f(w.get('sigmoid'), 3)}**. The pipeline stores {r.get('score')}.")
    lines.append("Customers are ranked by this score, so treat it as a ranking more than a promise. "
                 "Ask about the risk band to see how the ranking becomes High, Medium or Low.")
    return "\n".join(lines)


def _band_answer(c):
    r = c["record"]
    b = (r.get("working") or {}).get("band")
    if not b:
        return _type_answer(c)
    hi, md = b["high_below"], b["medium_below"]
    return (f"**{r['masked_id']}** is in the **{r.get('risk_band')}** band.\n"
            f"All scored customers are ranked from highest score to lowest. This customer sits "
            f"{b['position'] * 100:.0f}% of the way down that list.\n"
            f"The first {hi * 100:.0f}% are High, the next {(md - hi) * 100:.0f}% are Medium, and the rest are Low. "
            f"{b['position'] * 100:.0f}% falls in "
            f"{'the High group' if b['position'] < hi else 'the Medium group' if b['position'] < md else 'the Low group'}, "
            "so that is the band.")


def _churn_answer(c):
    r = c["record"]
    qd = c["model"].get("quiet_days") or 90
    p = min(max(float(r.get("score") or 0.01), 0.01), 0.99)
    raw = min(max(qd * math.log(2) / -math.log(1 - p), 7), 365)
    alert = _alert(r)
    alert_text = f"a {alert}-day silence alert" if alert else "no silence alert yet"
    lines = [f"**{r['masked_id']}** is silent {r.get('days_quiet')} days, which gives {alert_text}.",
             f"Likely to leave: **{r.get('churn_window')}**, about {r.get('churn_days')} days on the card.",
             f"How the card gets there: the model gives a {p:.2f} chance of no activity in the next {qd} days. "
             f"If activity keeps fading at a steady rate, the halfway point to fully quiet is "
             f"{qd} × ln 2 ÷ −ln(1 − {p:.2f}) = {_f(raw, 0)} days."]
    if r.get("churn_days") not in (None, "") and abs(float(r["churn_days"]) - round(raw)) > 1:
        lines.append(f"Note: the stored figure ({r.get('churn_days')} days) does not match this calculation "
                     f"({_f(raw, 0)} days). Check the pipeline before quoting either.")
    return "\n".join(lines)


def _why_answer(c):
    r = c["record"]
    w = r.get("working") or {}
    model = w.get("model") or {}
    lines = [f"**{r['masked_id']}** is {LABEL.get(r.get('type'), r.get('type'))}, "
             f"in the {r.get('risk_band')} risk band."]
    for k in ("reason_1", "reason_2"):
        if r.get(k):
            lines.append(f"- {r[k]}")
    if model:
        top = sorted(model.items(), key=lambda kv: kv[1].get("contrib", 0), reverse=True)[:3]
        lines.append("The biggest factors in the model, pushing risk up:")
        for k, v in top:
            lines.append(f"- {MODEL_NAMES.get(k, k)}: their value {_f(v.get('value'), 2)}, "
                         f"contribution {v.get('contrib', 0):+.2f}")
    return "\n".join(lines)


def _silence_answer(c):
    r = c["record"]
    w = r.get("working") or {}
    gaps = w.get("gaps_days") or []
    gap = r.get("usual_gap_days")
    lines = [f"**{r['masked_id']}** has been silent **{r.get('days_quiet')} days**. "
             f"Their usual gap between transactions is {gap} days, so the rhythm ratio is "
             f"{r.get('days_quiet')} ÷ {gap} = {_f(r.get('rhythm_ratio'), 2)}."]
    if gaps:
        recent = gaps[-6:]
        lines.append(f"Their last {len(recent)} gaps were " + ", ".join(str(g) for g in recent) +
                     f" days (median {w.get('median_gap')}).")
    lines.append(f"Last transaction: {r.get('last_txn_date') or 'not recorded'}.")
    return "\n".join(lines)


def _transactions_answer(c):
    r = c["record"]
    tx = r.get("transactions_90d") or []
    lines = [f"**{r['masked_id']}** made **{r.get('txns_30d')}** transactions in the last 30 days and "
             f"**{r.get('txns_90d')}** in the last 90. Their full history has {r.get('history_txns')} transactions."]
    if tx:
        lines.append("The most recent ones:")
        for t in tx[-5:]:
            lines.append(f"- {t.get('date')} · {t.get('type')} · USD {_f(t.get('usd'), 2)}")
    return "\n".join(lines)


def _revenue_answer(c):
    r = c["record"]
    rv = c["model"].get("revenue") or {}
    margin = float(rv.get("margin_pct", 2.0)) / 100
    fee = float(rv.get("monthly_fee_usd", 1.0))
    bal = float(r.get("balance_usd_est") or 0)
    n = len([x for x in str(r.get("products") or "").split("|") if x.strip()])
    annual = bal * margin + n * fee * 12
    stored = float(r.get("est_annual_revenue_usd") or 0)
    check = ""
    if stored and abs(annual - stored) > max(1.0, 0.01 * stored):
        check = (f"\nNote: the settings give USD {_f(annual, 0)} a year, but the stored figure is "
                 f"USD {_f(stored, 0)}. Check the revenue settings before quoting either.")
    avg = r.get("branch_avg_revenue_pm_usd")
    compare = ""
    if avg:
        pm = float(r.get("revenue_pm_usd") or 0)
        compare = (f" That is {pm / float(avg):.1f} times the branch average of USD {_f(avg, 0)}."
                   if pm >= float(avg) else f" That is below the branch average of USD {_f(avg, 0)}.")
    return (f"**{r['masked_id']}** earns the bank about **USD {_f(r.get('revenue_pm_usd'), 0)} a month** "
            f"(estimate).{compare}\n"
            f"How it is worked out: balance USD {_f(bal, 0)} × {margin * 100:g}% margin = "
            f"USD {_f(bal * margin, 0)} a year, plus {n} product{'' if n == 1 else 's'} × "
            f"USD {fee:g} a month × 12 = USD {_f(n * fee * 12, 0)} a year. Total USD {_f(annual, 0)} a year.\n"
            f"If they leave, we would lose about **USD {_f(r.get('est_annual_revenue_usd'), 0)} a year** "
            "(estimate). The margin and fee are assumptions in settings, not bank figures." + check)


def _offer_answer(c):
    r = c["record"]
    gates = r.get("gates_detail") or []
    lines = [f"**{r['masked_id']}**: " + ("eligible for an offer." if r.get("eligible") else
                                          "not eligible for an offer right now.")]
    for g in gates:
        lines.append(f"- {'Pass' if g.get('pass') else 'Blocked'}: {g.get('check')}")
    if r.get("product_suggestion"):
        lines.append(f"Suggested product: **{r['product_suggestion']}**.")
    elif r.get("blocked_offer"):
        lines.append(f"We would suggest {r['blocked_offer']}, but the offer is blocked until the checks pass.")
    else:
        lines.append("No product gap was found for this customer.")
    return "\n".join(lines)


def _model_answer(c):
    m = c["model"]
    feats = m.get("features") or []
    coef = m.get("coef") or []
    lines = [
        f"The model was trained on {', '.join(m.get('train_dates') or ['n/a'])}"
        + (f" ({_f(m.get('train_rows'), 0)} customer rows)" if m.get("train_rows") else "") + ".",
        f"It was tested on {m.get('test_date')}, a date it never saw. A customer counts as quiet if they made a "
        f"transaction in the 90 days before that date and none in the 90 days after it.",
        f"Replay ROC-AUC: {m.get('replay_roc_auc')}. A score of 0.5 is a coin flip and 1.0 is perfect.",
        "The method is logistic regression. The factors and their weights (coefficients) are:",
    ]
    for f, cf in zip(feats, coef):
        lines.append(f"- {MODEL_NAMES.get(f, f)}: {cf:+.3f}")
    lines.append("Limit: the data looks computer-generated, so the score shows the method works on this data. "
                 "It is not a forecast of real customers.")
    return "\n".join(lines)


def _case_answer(c):
    r = c["record"]
    case = r.get("open_case")
    acts = r.get("recent_actions") or []
    if case:
        head = (f"**{r['masked_id']}** has an open case: {case.get('status')}, {case.get('reason')}"
                + (f", follow up on {case.get('follow_up_date')}" if case.get("follow_up_date") else "") + ".")
    else:
        head = f"**{r['masked_id']}** has no open case."
    if not acts:
        return head + "\nNo contacts are logged for this customer yet."
    lines = [head, "Recent contacts:"]
    for a in acts[:5]:
        lines.append(f"- {str(a.get('created_at'))[:16]} · {a.get('action')} · {a.get('outcome')} · {a.get('staff')}")
    return "\n".join(lines)


def _replay_answer(c):
    r = c["record"]
    v = r.get("replay_outcome_went_quiet")
    if v in (None, ""):
        status = "has no replay outcome recorded"
    elif int(float(v)) == 1:
        status = "did go quiet"
    else:
        status = "did not go quiet"
    return (f"In the test replay, **{r['masked_id']}** {status}. That comes from the test data, "
            "not from anything that happened live.")


def _type_answer(c):
    r = c["record"]
    return (f"**{r['masked_id']}** is **{LABEL.get(r.get('type'), r.get('type'))}**, risk band "
            f"{r.get('risk_band')}. What to do: {r.get('action')}.")


def _products_answer(c):
    r = c["record"]
    prods = [p.strip() for p in str(r.get("products") or "").split("|") if p.strip()]
    head = (f"**{r['masked_id']}** holds {len(prods)} product{'' if len(prods) == 1 else 's'}: "
            + (", ".join(prods) if prods else "none recorded") + ".")
    if r.get("product_suggestion"):
        return head + f"\nThe product we would suggest is **{r['product_suggestion']}**."
    return head + "\n" + (f"A product is blocked for now: {r.get('blocked_offer')}." if r.get("blocked_offer")
                          else "No product gap was found.")


def _segment_answer(c):
    r = c["record"]
    return f"**{r['masked_id']}** is in the {r.get('segment')} segment, banks in {r.get('native_currency')}, " \
           f"and is at {r.get('home_branch')}."


def _next_answer(c):
    """What to say and do on the call. Built only from fields in the record, in the same wording as the call card."""
    r = c["record"]
    typ = r.get("type")
    if typ == "leave":
        return (f"**{r['masked_id']}** is Leave alone, so no call is needed. "
                f"{r.get('action') or 'Nothing to do for now.'}")
    offer = r.get("product_suggestion")
    offer = offer if offer and offer != "None" else ""
    hi = f"Good day, this is [your name] from BancABC {r.get('home_branch') or ''} branch."
    if typ == "grow":
        say = (f"{hi} Thank you for banking with us. Looking at how you bank, I think our {offer} could suit you. "
               "May I tell you about it?") if offer else \
              f"{hi} Thank you for banking with us. I wanted to check that our services still suit you."
    else:
        say = (f"{hi} We noticed you have not used your account for a while, and I wanted to check that "
               "everything is fine and see how we can help."
               + (f" When it suits you, I would also like to tell you about our {offer}." if offer else ""))
    lines = [f"**{r['masked_id']}** is {LABEL.get(typ, typ)}. What to do: {r.get('action') or 'follow the call card'}."]
    why = [r[k] for k in ("reason_1", "reason_2") if r.get(k)]
    if why:
        lines.append("Why you are calling:")
        lines += [f"- {w}" for w in why]
    lines.append("What you could say:")
    lines.append(f"> {say}")
    if offer:
        lines.append(f"Offer: {offer}.")
    elif r.get("blocked_offer"):
        lines.append(f"Do not offer {r['blocked_offer']} yet: {r.get('blocked_reason') or 'it is blocked'}.")
    case = r.get("open_case")
    if case:
        lines.append("There is an open follow-up on this customer. Check it before you call.")
    return "\n".join(lines)


def _about_answer(c, note):
    return _record_summary(c, note)


ANSWERS = {
    "value": _value_answer, "score": _score_answer, "churn": _churn_answer, "why": _why_answer,
    "silence": _silence_answer, "transactions": _transactions_answer, "revenue": _revenue_answer,
    "offer": _offer_answer, "model": _model_answer, "case": _case_answer, "replay": _replay_answer,
    "type": _type_answer, "products": _products_answer, "band": _band_answer,
    "segment": _segment_answer, "currency": _segment_answer, "next": _next_answer,
}

LAST = {}     # (RM name, masked ID) -> the last topic asked, so follow-ups make sense


def _customer_reply(customer, text, name, ask):
    rec = customer["record"]
    key = (name, rec["masked_id"])
    t = _clean(text)
    if not t or GREET.fullmatch(t) or t in ("help", "?", "what can you do", "commands"):
        return _reply(f"Hi. What would you like to know about **{rec['masked_id']}**? You can ask about the "
                      "value score, why they are on the list, their revenue, whether we can offer them anything, "
                      "or how the model worked them out.", chips=CUSTOMER_CHIPS, intent="customer")

    feat = _feature_in(t)
    if feat and FEATURE_ASK.search(t) and (rec.get("working") or {}).get("model"):
        LAST[key] = "score"
        return _reply(_feature_answer(customer, feat), chips=CUSTOMER_CHIPS, intent="customer")

    topic = _topic(t, LAST.get(key))
    if topic == "about":
        return _reply(_record_summary(customer, note=False), chips=CUSTOMER_CHIPS, intent="customer")
    if topic in ANSWERS:
        LAST[key] = topic
        return _reply(ANSWERS[topic](customer), chips=CUSTOMER_CHIPS, intent="customer")

    # Something Abby does not work out from the record alone: the local model, if it is running
    if ask is not None:
        try:
            raw = ask(text, customer)
            if raw:
                return _reply(_check_numbers(raw, customer), chips=CUSTOMER_CHIPS, intent="customer")
        except Exception:
            pass
    return _reply("I did not catch what you want to know about this customer. "
                  + _record_summary(customer, note=True), chips=CUSTOMER_CHIPS, intent="customer")


# ---------------------------------------------------------------- the branch, as before

def _branch_answer(share, followups, t):
    rows = share.get("rows") or []
    counts = share.get("counts") or {}
    fups = followups.get("rows") or []

    if re.search(r"\b(first|next|who|call|priority|top|start)\b", t) and not re.search(r"\bquiet|follow", t):
        pick = [r for r in rows if r.get("type") != "leave"][:3]
        if not pick:
            return _reply("Nobody on your list needs a call right now.", intent="first")
        lines = [f"- **{r['masked_id']}** · {LABEL.get(r['type'], r['type'])} · silent {r.get('days_quiet')} days"
                 + (f" · {r['action']}" if r.get("action") else "") for r in pick]
        return _reply("Start at the top of your list:\n" + "\n".join(lines) +
                      "\nOpen one from the list to see the full call card.", intent="first")

    if re.search(r"\b(quiet|silent|alert|inactive|no transactions?)\b", t):
        b30 = sum(1 for r in rows if _alert(r) == "30")
        b60 = sum(1 for r in rows if _alert(r) == "60")
        b90 = sum(1 for r in rows if _alert(r) == "90")
        want = re.search(r"\b(30|60|90)\b", t)
        if want:
            n = {"30": b30, "60": b60, "90": b90}[want.group(1)]
            label = {"30": "silent 30 to 59 days", "60": "silent 60 to 89 days",
                     "90": "silent 90 days or more"}[want.group(1)]
            return _reply(f"On your list, **{n}** {'customer is' if n == 1 else 'customers are'} {label}.\n"
                          "Use the silent filters above the list to see them.", intent="quiet")
        return _reply("On your list:\n"
                      f"- **{b30}** silent 30 to 59 days\n"
                      f"- **{b60}** silent 60 to 89 days\n"
                      f"- **{b90}** silent 90 days or more\n"
                      "Use the silent filters above the list to see them.", intent="quiet")

    if re.search(r"\b(follow|callback|due|booked|waiting)\b", t):
        if not fups:
            return _reply("You have no follow-ups booked.", intent="followups")
        due = [f for f in fups if f.get("due")]
        later = [f for f in fups if not f.get("due")]
        head = (f"You have **{len(due)}** {'follow-up' if len(due) == 1 else 'follow-ups'} due today or overdue."
                if due else "No follow-ups are due today.")
        lines = [f"- **{f['masked_id']}** · due {f['follow_up_date']} · {f['reason']}" for f in due[:5]]
        tail = f"\n**{len(later)}** more {'is' if len(later) == 1 else 'are'} booked for later." if later else ""
        return _reply(head + ("\n" + "\n".join(lines) if lines else "") + tail +
                      "\nOpen the Follow-ups section to work through them.", intent="followups")

    if re.search(r"\b(summary|overview|how are we|status|totals?)\b", t):
        at_risk = counts.get("save", 0) + counts.get("warm", 0)
        rev = share.get("revenue_at_risk_usd_12m")
        lines = [f"- **{counts.get('all', 0)}** customers on your share",
                 f"- **{counts.get('save', 0)}** Save now, **{counts.get('warm', 0)}** Keep warm, "
                 f"**{counts.get('grow', 0)}** Grow, **{counts.get('leave', 0)}** Leave alone",
                 f"- **{at_risk}** at risk of going quiet"]
        if rev is not None:
            lines.append(f"- About **USD {int(rev):,}** a year at risk (estimate)")
        return _reply("Your branch, today:\n" + "\n".join(lines), intent="summary")

    if re.search(r"\b(high.?risk|download|csv|export|report)\b", t):
        return _reply("Use **My high-risk clients** above the list to download a CSV of your Save now and "
                      "Keep warm customers. It has codes only, no names.", intent="report")
    return None


SMALL_TALK = re.compile(r"^(how are you|how r u|how are u|how's it going|hows it going|how is it going|you good|"
                        r"what's up|whats up|are you there|you there|who are you|what are you|what is your name|"
                        r"what's your name|whats your name)\b")


def _small_talk(t, customer):
    if not SMALL_TALK.match(t):
        return None
    if t.startswith(("who are you", "what are you", "what is your name", "what's your name", "whats your name")):
        return ("I'm Abby, your read-only assistant. I help you work through your branch list and explain each "
                "customer. I never change anything.")
    if t.startswith(("are you there", "you there")):
        return "Yes, I'm here."
    tail = "What would you like to know about this customer?" if customer else "Who should we look at first?"
    return "I'm doing well, thanks for asking. Ready when you are. " + tail


def answer(name, share, followups, text, customer=None, ask=None, model=None):
    """share: rm_queue output. followups: rm_followups output. customer: build_customer output, or None.
    ask(question, customer): the local model, for questions about the selected customer.
    model: the local model's name, for open questions about the branch. Returns the reply dict."""
    t = re.sub(r"\s+", " ", (text or "").lower()).strip()

    small = _small_talk(t, customer)
    if small:
        # With the local model running, small talk is answered in its own words. Otherwise a fixed reply
        if model:
            try:
                if customer and ask is not None:
                    raw = ask(text, customer)
                else:
                    raw = _chat(model, BRANCH_SYSTEM, f"CONTEXT: {json.dumps(branch_context(share, followups), default=str)}"
                                                      f"\n\nQUESTION: {text}", 25)
                if raw:
                    return _reply(raw, chips=CUSTOMER_CHIPS if customer else CHIPS, intent="smalltalk")
            except Exception:
                pass
        return _reply(small, chips=CUSTOMER_CHIPS if customer else CHIPS, intent="smalltalk")

    if not t or GREET.fullmatch(t) or t in ("help", "?", "what can you do", "commands"):
        if t and THANKS.fullmatch(t):
            return _reply("You're welcome. Anything else you want to know?")
        if customer and t and t not in ("help", "?", "commands", "what can you do"):
            return _customer_reply(customer, text, name, ask)
        if t and GREET.fullmatch(t):
            return _reply("Hi! Here is what I can help with.\n" + HELP)
        return _reply(HELP)

    if customer and not LIST_WORDS.search(t):
        return _customer_reply(customer, text, name, ask)

    res = _branch_answer(share, followups, t)
    if res is not None:
        return res

    m = re.search(r"\b([0-9a-f]{6,12})\b", t)
    if m and re.search(r"\b(why|reason|on the list|what|explain)\b", t):
        row = next((r for r in share.get("rows") or [] if r.get("masked_id") == m.group(1)), None)
        if not row:
            return _reply(f"**{m.group(1)}** is not on your share of the branch, so I cannot see it.", intent="why")
        parts = [row.get("reason_1") or "", row.get("reason_2") or ""]
        return _reply(f"**{row['masked_id']}** is {LABEL.get(row['type'], row['type'])}.\n" +
                      "\n".join(p for p in parts if p), intent="why")

    # Anything else about the branch: the local model, with the branch picture as its only source
    if model:
        ctx = branch_context(share, followups)
        try:
            raw = _chat(model, BRANCH_SYSTEM, f"CONTEXT: {json.dumps(ctx, default=str)}\n\nQUESTION: {text}", 25)
            if raw:
                return _reply(_check_numbers(raw, {"context": ctx}), intent="branch_model")
        except Exception:
            pass
    return _reply("Sorry, I did not quite get that. Here is what I can help with.\n" + HELP, intent="unknown")