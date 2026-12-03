"""Change 'left' and 'lost' wording to what we actually record, and hide revenue on the RM Numbers screen.
Run from the churn404 folder:  python3 apply_wording.py
Each file is checked first. If any expected line is missing, that file is skipped and nothing in it changes.
Backups go to ~/churn404_backup_wording."""
import os
import re
import shutil
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
BACKUP = os.path.expanduser("~/churn404_backup_wording")

EDITS = {
    "rm.html": [
        ("Why customers left this week", "Why customers said they wanted to leave this week"),
        ("Revenue kept is an estimate, from the margin and fee in settings.", ""),
    ],
    "assets/js/rm.js": [
        ("Nobody lost this week.", "Nobody asked to leave this week."),
        ("customers lost", "said they wanted to leave"),
    ],
    "assets/js/app.js": [
        ('title: "Customers who left"', 'title: "Asked to leave"'),
        ('title: "Why they left"', 'title: "Why they asked to leave"'),
        ('{ k: "Lost", v: o.lost }', '{ k: "Said they wanted to leave", v: o.lost }'),
    ],
    "app.html": [
        ('>Leaving</a>', '>Leave requests</a>'),
    ],
}

HIDE_REVENUE = """
/* Revenue is hidden until it is verified. Hide any Revenue tile on the Numbers screen. */
(() => {
  const hide = () => document.querySelectorAll("#numTiles .tile").forEach((t) => {
    if (/revenue/i.test(t.textContent)) t.style.display = "none";
  });
  document.addEventListener("DOMContentLoaded", () => {
    const el = document.getElementById("numTiles");
    if (el) new MutationObserver(hide).observe(el, { childList: true, subtree: true });
  });
})();
"""

plans = {}
for rel, pairs in EDITS.items():
    path = os.path.join(ROOT, rel)
    if not os.path.exists(path):
        print(f"SKIPPED {rel}: file not found"); continue
    text = open(path, encoding="utf-8").read()
    missing = [old for old, _ in pairs if text.count(old) == 0]
    if missing:
        print(f"STOPPED {rel}: could not find {missing[0]!r}. Nothing changed in this file.")
        continue
    for old, new in pairs:
        text = text.replace(old, new)
    plans[rel] = text

rm_path = os.path.join(ROOT, "assets/js/rm.js")
if "assets/js/rm.js" in plans and "Revenue is hidden until it is verified" not in plans["assets/js/rm.js"]:
    plans["assets/js/rm.js"] += HIDE_REVENUE

if not plans:
    sys.exit("No file was changed.")
os.makedirs(BACKUP, exist_ok=True)
for rel, text in plans.items():
    src = os.path.join(ROOT, rel)
    shutil.copy2(src, os.path.join(BACKUP, os.path.basename(rel)))
    open(src, "w", encoding="utf-8").write(text)
    print(f"Updated {rel}")
print(f"Done. Backups in {BACKUP}. Hard-refresh the pages with Ctrl+Shift+R.")
