"""Add the Reports code to assets/js/rm.js only. Run from the churn404 folder:  python3 apply_rm_js.py
It prints how many times each anchor was found. It writes nothing unless every anchor is found exactly once.
Backup: ~/churn404_backup_rmjs/rm.js"""
import os
import shutil

PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", "js", "rm.js")
BACKUP = os.path.expanduser("~/churn404_backup_rmjs")

ANCHORS = [
    ('    campaigns: "#v-campaigns",', '    campaigns: "#v-campaigns",\n    reports: "#v-reports",'),
    ("  // ========== 7.0 Clicks ==========", None),  # the new functions go before this line
]

FUNCS = """  // ========== 8.0 Reports: this branch's activity, CSV or printable page ==========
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
  document.addEventListener("click", (e) => {
    if (e.target.closest && e.target.closest('[data-v="reports"]')) setTimeout(rpRefresh, 0);
  });
  document.addEventListener("change", (e) => {
    if (e.target.closest && e.target.closest("#v-reports")) rpRefresh();
  });

"""

text = open(PATH, encoding="utf-8").read()
counts = []
for old, new in ANCHORS:
    counts.append(text.count(old))
print("anchor counts (each must be 1):", counts)
if any(c != 1 for c in counts):
    raise SystemExit("STOPPED: an anchor was not found exactly once. Nothing was changed. Paste this output.")

text = text.replace(ANCHORS[0][0], ANCHORS[0][1])
text = text.replace(ANCHORS[1][0], FUNCS + ANCHORS[1][0])
if "rpRefresh" not in text:
    raise SystemExit("STOPPED: the change did not apply. Nothing was changed.")

os.makedirs(BACKUP, exist_ok=True)
shutil.copy2(PATH, os.path.join(BACKUP, "rm.js"))
open(PATH, "w", encoding="utf-8").write(text)
print("Updated assets/js/rm.js. Restart server.py and hard-refresh with Ctrl+Shift+R.")