"""Add RM reports: daily, weekly, monthly, quarterly and custom dates, as CSV or a printable page (save as PDF).
Run from the churn404 folder:  python3 apply_rm_reports.py
Each file is checked first. If a line is missing, that file is skipped and nothing in it changes.
Backups go to ~/churn404_backup_reports."""
import os
import shutil
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
BACKUP = os.path.expanduser("~/churn404_backup_reports")

SERVER_FUNCS = r'''# ===== RM ACTIVITY REPORT (daily, weekly, monthly, quarterly, custom) =====
RPT_COLS = ["date", "time", "branch", "masked_id", "segment", "staff", "action", "reason", "lost_reason",
            "follow_up_date", "outcome"]

def rm_report_bounds(period, frm="", to=""):
    day = datetime.date.fromisoformat(TODAY())
    if period == "daily":
        start = day
    elif period == "weekly":
        start = day - datetime.timedelta(days=day.weekday())
    elif period == "monthly":
        start = day.replace(day=1)
    elif period == "quarterly":
        start = day.replace(month=((day.month - 1) // 3) * 3 + 1, day=1)
    elif period == "custom":
        try:
            start, day = datetime.date.fromisoformat(frm), datetime.date.fromisoformat(to)
        except ValueError:
            raise ValueError("choose a valid from and to date")
        if start > day:
            raise ValueError("the from date must be before the to date")
    else:
        raise ValueError("unknown period")
    return start.isoformat(), day.isoformat()

def rm_report_rows(c, branch, start, end):
    rows = []
    for a in c.execute("SELECT * FROM actions WHERE substr(created_at, 1, 10) BETWEEN ? AND ? ORDER BY created_at",
                       (start, end)).fetchall():
        a = dict(a)
        r = BY_ID.get(a["masked_id"]) or {}
        if r.get("home_branch") != branch:
            continue
        a["branch"] = branch
        a["segment"] = r.get("segment", "")
        rows.append(a)
    return rows

def rm_report_summary(rows):
    saved = sum(1 for a in rows if a.get("reason") == "Customer confirmed they are staying")
    left = [a for a in rows if a.get("reason") == LEFT_REASON]
    lost = {}
    for a in left:
        k = a.get("lost_reason") or "Not recorded"
        lost[k] = lost.get(k, 0) + 1
    closed = saved + len(left)
    return {"contacts": len(rows), "customers": len({a["masked_id"] for a in rows}), "saved": saved,
            "said_leave": len(left), "lost_reasons": lost,
            "follow_ups": sum(1 for a in rows if a.get("follow_up_date")),
            "complaints": sum(1 for a in rows if a.get("reason") == COMPLAINT_REASON),
            "save_rate": round(100 * saved / closed) if closed else None}

def rm_report_csv(rows):
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(RPT_COLS)
    for a in rows:
        ts = a.get("created_at") or ""
        w.writerow([ts[:10], ts[11:19], a["branch"], a["masked_id"], a["segment"], a.get("staff", ""),
                    a.get("action", ""), a.get("reason") or "", a.get("lost_reason") or "",
                    a.get("follow_up_date") or "", a.get("outcome") or ""])
    return buf.getvalue()

RPT_CSS = """body{font-family:Arial,sans-serif;color:#0f2746;margin:28px}h1{font-size:20px;margin:0}
.meta{color:#5a6b85;font-size:13px;margin:4px 0 18px}table{border-collapse:collapse;width:100%;font-size:12px;margin-bottom:18px}
th,td{border-bottom:1px solid #d7deea;padding:6px;text-align:left;vertical-align:top}th{background:#eef3fa}
.kpi td{font-size:15px;font-weight:bold}.note{font-size:12px;color:#5a6b85}
button{padding:8px 14px;background:#0b559f;color:#fff;border:0;border-radius:6px;cursor:pointer}
@media print{button{display:none}body{margin:12mm}}"""

def rm_report_html(me, branch, period, start, end, rows):
    s = rm_report_summary(rows)
    rate = "–" if s["save_rate"] is None else f'{s["save_rate"]}%'
    lost = "".join(f"<li>{_esc(k)}: {v}</li>" for k, v in s["lost_reasons"].items()) or "<li>None recorded</li>"
    detail = "".join(
        "<tr>" + "".join(f"<td>{_esc(str(x))}</td>" for x in [
            (a.get("created_at") or "")[:10], (a.get("created_at") or "")[11:19], a["masked_id"],
            a["segment"], a.get("staff", ""), a.get("action", ""), a.get("reason") or "",
            a.get("lost_reason") or "", a.get("follow_up_date") or ""]) + "</tr>"
        for a in rows) or "<tr><td colspan=9>No outcomes in this period.</td></tr>"
    return (f'<!doctype html><html><head><meta charset="utf-8"><title>Churn404 activity report</title>'
            f"<style>{RPT_CSS}</style></head><body>"
            '<button onclick="window.print()">Print or save as PDF</button>'
            f"<h1>Activity report: {_esc(branch)}</h1>"
            f'<div class="meta">{_esc(period.title())}: {start} to {end} &middot; Prepared for '
            f'{_esc(me.get("name", ""))} &middot; Masked IDs only</div>'
            "<table class=\"kpi\"><tr><th>Contacts</th><th>Customers reached</th><th>Confirmed staying</th>"
            "<th>Said they wanted to leave</th><th>Follow-ups booked</th><th>Complaints</th><th>Save rate</th></tr>"
            f"<tr><td>{s['contacts']}</td><td>{s['customers']}</td><td>{s['saved']}</td><td>{s['said_leave']}</td>"
            f"<td>{s['follow_ups']}</td><td>{s['complaints']}</td><td>{rate}</td></tr></table>"
            f"<h3>Why customers said they wanted to leave</h3><ul>{lost}</ul>"
            "<h3>Every outcome</h3><table><tr><th>Date</th><th>Time</th><th>Customer</th><th>Segment</th>"
            "<th>Staff</th><th>Action</th><th>Reason</th><th>Why leaving</th><th>Follow-up</th></tr>"
            f"{detail}</table>"
            "<p class=\"note\">'Said they wanted to leave' is what the RM recorded during a call. It is not a confirmed "
            "closure. Save rate is saved divided by saved plus said-they-wanted-to-leave, closed calls only. "
            "At-risk figures are model predictions, not recorded churn.</p></body></html>")

'''

SERVER_ROUTE = r'''            if p == "/api/rm/report/activity":   # RM: this branch's activity, CSV or printable page
                me = self.require(RM_ROLES)
                if not me: return
                q = dict(parse_qsl(urlsplit(self.path).query))
                try:
                    start, end = rm_report_bounds(q.get("period", "daily"), q.get("from", ""), q.get("to", ""))
                except ValueError as e:
                    return self.send(400, {"error": str(e)})
                branch = me.get("branch", "")
                with db() as c:
                    rows = rm_report_rows(c, branch, start, end)
                if q.get("format") == "csv":
                    return self.send(200, rm_report_csv(rows).encode(), "text/csv",
                                     headers=[("Content-Disposition",
                                               f'attachment; filename="churn404-activity-{start}-{end}.csv"')])
                page = rm_report_html(me, branch, q.get("period", "daily"), start, end, rows)
                return self.send(200, page.encode(), "text/html; charset=utf-8")
'''

RM_JS_FUNCS = """  // ========== 8.0 Reports: this branch's activity, CSV or printable page ==========
  function rpUrl(format) {
    const p = $("#rpPeriod").value;
    let q = `period=${p}&format=${format}`;
    if (p === "custom") q += `&from=${$("#rpFrom").value}&to=${$("#rpTo").value}`;
    return `/api/rm/report/activity?${q}`;
  }
  function rpRefresh() {
    const custom = $("#rpPeriod").value === "custom";
    $("#rpCustom").hidden = !custom;
    $("#rpCustomTo").hidden = !custom;
    const missing = custom && (!$("#rpFrom").value || !$("#rpTo").value);
    $("#rpStatus").textContent = missing ? "Choose both dates" : "";
    $("#rpCsv").href = missing ? "#" : rpUrl("csv");
    $("#rpPdf").href = missing ? "#" : rpUrl("html");
  }
  document.addEventListener("change", (e) => {
    if (e.target.closest && e.target.closest("#v-reports")) rpRefresh();
  });

"""

RM_HTML_SECTION = """        <!-- Reports: this branch's activity, daily to custom dates, as CSV or a printable page -->
        <section class="card" id="v-reports" hidden>
            <div class="list-h"><b style="font-weight:400">Reports</b><span id="rpStatus"></span></div>
            <div class="rp-controls">
                <label>Period
                    <span class="sel"><select id="rpPeriod" class="mini">
                        <option value="daily">Today</option>
                        <option value="weekly">This week</option>
                        <option value="monthly">This month</option>
                        <option value="quarterly">This quarter</option>
                        <option value="custom">Custom dates</option>
                    </select><i class="ri-arrow-down-s-line" aria-hidden="true"></i></span>
                </label>
                <label id="rpCustom" hidden>From <input type="date" id="rpFrom" class="mini"></label>
                <label id="rpCustomTo" hidden>To <input type="date" id="rpTo" class="mini"></label>
            </div>
            <div class="btns">
                <a class="btn" id="rpCsv" href="#" download>Download CSV</a>
                <a class="btn btn-ghost" id="rpPdf" href="#" target="_blank" rel="noopener">Printable report (save as PDF)</a>
            </div>
            <p class="hint">This branch only, with masked IDs. Counts come from the call log. Nothing is sent.</p>
        </section>

"""

RM_CSS = """
/* Reports controls */
.rp-controls { display: flex; gap: 14px; flex-wrap: wrap; align-items: flex-end; margin: 12px 0; }
.rp-controls label { display: flex; flex-direction: column; gap: 4px; font-size: 12.5px; color: var(--muted); }
.sel { position: relative; display: flex; width: 100%; }
.sel select { appearance: none; -webkit-appearance: none; padding-right: 34px; width: 100%; }
.sel i { position: absolute; right: 10px; top: 50%; transform: translateY(-50%); pointer-events: none; color: var(--blue); font-size: 16px; }
"""

def patch(path, edits, label):
    if not os.path.exists(path):
        print(f"SKIPPED {label}: file not found"); return None
    text = open(path, encoding="utf-8").read()
    for old, new in edits:
        n = text.count(old)
        if n != 1:
            print(f"STOPPED {label}: expected one match, found {n}, for {old[:60]!r}. Nothing changed in this file.")
            return None
        text = text.replace(old, new)
    return text

plans = {}
plans["server.py"] = patch(os.path.join(ROOT, "server.py"), [
    ("from urllib.parse import unquote\n", "from urllib.parse import unquote, parse_qsl, urlsplit\nfrom html import escape as _esc\n"),
    ('RM_OPEN = {"/api/rm/queue", "/api/rm/followups", "/api/rm/campaign-tasks",',
     'RM_OPEN = {"/api/rm/queue", "/api/rm/followups", "/api/rm/campaign-tasks", "/api/rm/report/activity",'),
    ("class H(BaseHTTPRequestHandler):", SERVER_FUNCS + "class H(BaseHTTPRequestHandler):"),
    ('            if p == "/api/rm/followups":', SERVER_ROUTE + '            if p == "/api/rm/followups":'),
], "server.py")

plans["rm.html"] = patch(os.path.join(ROOT, "rm.html"), [
    ('        <a data-v="campaigns">',
     '        <a data-v="reports"><i class="ri-file-chart-line"></i>Reports</a>\n        <a data-v="campaigns">'),
    ("        <!-- Campaigns: approved campaign calls in this branch.", RM_HTML_SECTION +
     "        <!-- Campaigns: approved campaign calls in this branch."),
], "rm.html")

plans["assets/js/rm.js"] = patch(os.path.join(ROOT, "assets/js/rm.js"), [
    ('    campaigns: "#v-campaigns",', '    campaigns: "#v-campaigns",\n    reports: "#v-reports",'),
    ('    if (name === "campaigns") loadCampaignTasks().catch((e) => toast(e.message));',
     '    if (name === "campaigns") loadCampaignTasks().catch((e) => toast(e.message));\n    if (name === "reports") rpRefresh();'),
    ("  // ========== 7.0 Clicks ==========", RM_JS_FUNCS + "  // ========== 7.0 Clicks =========="),
], "assets/js/rm.js")

plans["assets/css/rm.css"] = patch(os.path.join(ROOT, "assets/css/rm.css"), [], "assets/css/rm.css")
if plans["assets/css/rm.css"] is None and os.path.exists(os.path.join(ROOT, "assets/css/rm.css")):
    plans["assets/css/rm.css"] = open(os.path.join(ROOT, "assets/css/rm.css"), encoding="utf-8").read() + RM_CSS

done = {k: v for k, v in plans.items() if v is not None}
if not done:
    sys.exit("No file was changed.")
os.makedirs(BACKUP, exist_ok=True)
for rel, text in done.items():
    src = os.path.join(ROOT, rel)
    shutil.copy2(src, os.path.join(BACKUP, os.path.basename(rel)))
    open(src, "w", encoding="utf-8").write(text)
    print(f"Updated {rel}")
print(f"Done. Backups in {BACKUP}. Restart server.py, then hard-refresh with Ctrl+Shift+R.")
