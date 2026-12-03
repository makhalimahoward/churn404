/* Churn404 · Marketing HoD page (app.html). Bank-wide counts only. No customer names, no calls. */
const $ = (s) => document.querySelector(s);
const n0 = (x) => Number(x || 0).toLocaleString("en-GB");
const usd = (x) => "US$" + n0(Math.round(x || 0));
const esc = (s) =>
  String(s ?? "").replace(
    /[&<>"]/g,
    (m) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[m],
  );
const api = (u, o) =>
  fetch(u, o).then((r) => {
    if (r.status === 401) location.replace("/");
    if (!r.ok) throw new Error(u);
    return r.json();
  });
const OFFLINE = `<div class="empty"><i class="ri-wifi-off-line"></i><p style="margin-top:8px">Cannot reach the Churn404 server. Start it with <b>python server.py</b> and reload this page.</p></div>`;

/* signed-in person; the server refuses this page without a Marketing session */
fetch("/api/auth/me")
  .then((r) => r.json())
  .then(({ user }) => {
    if (!user) return location.replace("/");
    $("#staffName").textContent = user.name.split(" ")[0];
    $("#staff").title = `${user.name} · ${user.role_label}`;
  });
$("#logout").addEventListener("click", async () => {
  await fetch("/api/auth/logout", { method: "POST" });
  location.replace("/");
});

const VIEWS = {
  overview: [
    "Overview",
    "Where risk and revenue sit, how outcomes are going, and what is working.",
  ],
  audiences: [
    "Audiences",
    "Download a campaign list. Masked IDs only, no names.",
  ],
  campaigns: [
    "Campaigns",
    "Draft, approve and send campaigns. Each one holds back a control group, so results show what the message changed.",
  ],
  products: [
    "Products",
    "Cross-sell opportunities across BancABC's real products.",
  ],
  reports: [
    "Reports",
    "Choose a report and a period. View it here, download it as CSV, or print it. Revenue figures are estimates.",
  ],
  voice: [
    "Customer voice",
    "What customers told relationship managers about who they compare us with, and who advises them.",
  ],
  leaving: [
    "Leaving",
    "Why customers left, as recorded by relationship managers.",
  ],
};
let view = "overview",
  OV = null,
  AUD = null,
  AUD_BRANCH = "";
const pct = (x) => (x == null ? "–" : x + "%");
/* Revenue is shown as an ESTIMATE (margin and fee assumptions in settings.json). check_revenue.py passed on the real queue. */
const SHOW_REVENUE = true;
const REV = (x) => (SHOW_REVENUE ? usd(x) : "not yet verified");
const enc = encodeURIComponent;

/* ---- building blocks: small cards, one number each, one action ---- */
const note = (t) =>
  `<p class="mk-note"><i class="ri-information-line"></i> ${t}</p>`;
const hbars = (rows, top = 6) => {
  const list = rows.slice(0, top);
  if (!list.length) return `<p class="mk-muted">No data yet.</p>`;
  const mx = Math.max(1, ...list.map((r) => r.v));
  return list
    .map(
      (r) =>
        `<div class="hb"><span class="hb-k" title="${esc(r.k)}">${esc(r.k)}</span><div class="hb-t"><i style="width:${(r.v / mx) * 100}%"></i></div><b>${r.label ?? n0(r.v)}</b></div>`,
    )
    .join("");
};
const card = (
  c,
) => `<article class="mk-card${c.wide ? " mk-wide" : ""}${c.hot ? " hot" : ""}"${c.attrs ? " " + c.attrs : ""}>
  <header><i class="${c.icon}"></i><h3>${c.title}</h3></header>
  ${c.big != null ? `<div class="mk-big">${c.big}</div>` : ""}
  ${c.sub ? `<p class="mk-sub">${c.sub}</p>` : ""}
  ${c.body || ""}
  ${c.action ? `<footer>${c.action}</footer>` : ""}
</article>`;
const btn = (href, label) =>
  `<a class="mk-btn" href="${href}" download><i class="ri-download-2-line"></i>${label}</a>`;
const btnOff = (label) => `<span class="mk-btn off">${label}</span>`;
const go = (v, label) =>
  `<button class="mk-btn ghost" type="button" data-go="${v}">${label}</button>`;

/* the server builds each CSV: masked IDs only, held-back customers already removed */
const dl = (kind, branch = AUD_BRANCH, product = "") =>
  `/api/marketing/audience?kind=${enc(kind)}&format=csv` +
  (branch ? `&branch=${enc(branch)}` : "") +
  (product ? `&product=${enc(product)}` : "");

/* ---- Overview: where risk sits, silent alerts, outcomes, what is working ---- */
function vOverview() {
  const o = OV.outcomes,
    a = OV.alerts;
  const silent = a["30"] + a["60"] + a["90"];
  return `<div class="mk-grid">
    ${card({ icon: "ri-money-dollar-circle-line", title: "Revenue at risk (est.)", big: REV(OV.revenue_at_risk_usd_12m), sub: "Next 12 months, from save-now and keep-warm customers, all branches", wide: true, hot: true })}
    ${card({
      icon: "ri-map-pin-2-line",
      title: "Where the risk sits",
      sub: "Revenue at risk by branch, next 12 months (est.)",
      body: hbars(
        OV.branches.map((b) => ({
          k: b.branch,
          v: b.at_risk_rev,
          label: SHOW_REVENUE ? usd(b.at_risk_rev) : "",
        })),
      ),
      action: btn(dl("save", ""), "Save-now list, all branches"),
    })}
    ${card({
      icon: "ri-alarm-warning-line",
      title: "Gone quiet",
      big: n0(silent),
      sub: "At-risk customers past a silent alert",
      body: `<div class="mk-chips">${["30", "60", "90"].map((d) => `<span class="mk-chip">${d} days<b>${n0(a[d])}</b></span>`).join("")}</div>`,
      action:
        btn(dl("silent90", ""), "90-day list") + go("audiences", "All lists"),
      hot: a["90"] > 0,
    })}
    ${card({
      icon: "ri-flag-2-line",
      title: "How outcomes are going",
      big: pct(o.save_rate_pct),
      sub: "Save rate, closed cases",
      body: hbars([
        { k: "Saved", v: o.saved },
        { k: "Said they wanted to leave", v: o.lost },
        { k: "Problem fixed", v: o.fixed },
        { k: "No response", v: o.no_response },
      ]),
      action: `<span class="mk-muted">${n0(o.follow_ups_open)} follow-ups open · ${n0(o.follow_ups_due)} due</span>`,
    })}
    ${card({
      icon: "ri-thumb-up-line",
      title: "What is working",
      sub: "Save rate by segment",
      body: hbars(
        OV.segments.map((s) => ({
          k: s.segment,
          v: s.save_rate_pct ?? 0,
          label: pct(s.save_rate_pct),
        })),
      ),
      action: go("products", "See cross-sell"),
    })}
  </div>
  ${note(esc(OV.estimate_note))}`;
}

/* ---- Audiences: campaign lists to download ---- */
const AUD_ICON = {
  save: "ri-fire-line",
  warm: "ri-chat-1-line",
  silent30: "ri-time-line",
  silent60: "ri-timer-line",
  silent90: "ri-alarm-warning-line",
  valuable_at_risk: "ri-vip-diamond-line",
  cross_sell: "ri-hand-coin-line",
};
async function vAudiences() {
  AUD = await api(
    "/api/marketing/audience" +
      (AUD_BRANCH ? "?branch=" + enc(AUD_BRANCH) : ""),
  );
  const CAP = (await api("/api/settings")).daily_limit || 25;
  return `<div class="mk-tools">
      <span>Branch</span>
      <span class="sel"><select class="mini" id="audBranch" aria-label="Branch">
        <option value="">All branches</option>${AUD.branches
          .map(
            (b) =>
              `<option ${b === AUD_BRANCH ? "selected" : ""}>${esc(b)}</option>`,
          )
          .join("")}
      </select><i class="ri-arrow-down-s-line" aria-hidden="true"></i></span>
      <span>${n0(AUD.suppressed)} held back: asked to leave or raised a complaint</span>
    </div>
    <div class="mk-grid">${AUD.audiences
      .map((x) =>
        card({
          icon: AUD_ICON[x.key] || "ri-group-line",
          title: esc(x.label),
          big: n0(x.customers),
          sub: esc(x.desc),
          body:
            `<p class="mk-muted">${SHOW_REVENUE ? usd(x.revenue_usd_12m_est) + " revenue, 12 months (est.)" : "Revenue not yet verified"}</p>` +
            `<p class="mk-muted">${n0(Math.ceil(x.customers / CAP))} RM working days at ${CAP} a day</p>`,
          action: x.customers
            ? btn(dl(x.key), "Download CSV")
            : btnOff("Empty"),
          hot: x.key === "save" && x.customers > 0,
        }),
      )
      .join("")}</div>
    ${note(esc(AUD.note))}`;
}

/* ---- Products: real BancABC products only ---- */
let PROD_SHOW_ALL = false;
function vProducts() {
  const P = OV.products;
  const NEEDS = {
    Student: "Needs a student flag or date of birth. Neither is in the queue.",
    "School Fees Loan": "Needs school fee payment history. Not in the queue.",
    "City Hopper": "Needs the product definition from the product team.",
    "Salary-Based Loan":
      "Loans are for staff review only, per the concept paper.",
    "Visa Travel": "Not one of the concept paper's product rules.",
  };
  const items = P.products.map((p) => {
    const remit = p.product === "Receiving remittances";
    const live = remit ? p.feedback_entries > 0 : p.customers > 0;
    const big = remit ? n0(p.feedback_entries) : n0(p.customers);
    const sub = remit
      ? "RM feedback entries that mention remittances or family abroad"
      : `Eligible customers · ${n0(p.blocked)} blocked`;
    const main = remit
      ? btnOff("RM feedback only")
      : p.customers
        ? btn(dl("cross_sell", "", p.product), "Download CSV")
        : btnOff(
            NEEDS[p.product]
              ? NEEDS[p.product].startsWith("Needs")
                ? "Needs data"
                : "Not scored"
              : "No suggestion yet",
          );
    const details = remit
      ? ""
      : `<button class="mk-btn ghost" type="button" data-open="${esc(p.product)}"><i class="ri-information-line"></i>Details</button>`;
    const html = card({
      icon: "ri-shopping-bag-3-line",
      title: esc(p.product),
      big,
      sub,
      body: p.avg_value
        ? `<p class="mk-muted">Average value score ${p.avg_value}</p>`
        : NEEDS[p.product]
          ? `<p class="mk-muted">${NEEDS[p.product]}</p>`
          : "",
      action: main + details,
    });
    return { live, html };
  });
  const shown = items.filter((x) => x.live).map((x) => x.html);
  const hidden = items.filter((x) => !x.live).map((x) => x.html);
  const toggle = hidden.length
    ? `<div class="mk-tools"><button class="mk-btn ghost" type="button" data-toggle-products>${PROD_SHOW_ALL ? "Hide" : "Show"} ${hidden.length} products with no suggestions</button></div>`
    : "";
  return `<div class="mk-grid">${shown.join("")}${PROD_SHOW_ALL ? hidden.join("") : ""}</div>
    ${toggle}
    ${note(esc(P.note))}
    ${P.unmapped_suggestions ? note(`${n0(P.unmapped_suggestions)} model suggestions do not map to a real product, so they are left out.`) : ""}`;
}

/* ---- Customer voice: RM feedback, counts only ---- */
function vVoice(f, E) {
  const total = f.total || 0;
  const inf = f.by_influencer || {},
    tag = f.by_tag || {},
    comp = f.by_competitor || {};
  const top = (o) => Object.entries(o).map(([k, v]) => ({ k, v }));
  const family = (inf["Family locally"] || 0) + (inf["Family abroad"] || 0);
  const share = total ? Math.round((100 * family) / total) + "%" : "–";
  const altN = Object.values(comp).reduce((a, b) => a + b, 0);
  const altTags = (f.comp_x_tag || {})["Alternative bank"] || {};
  const rows = (E && E.rows) || [];
  const voiceRow = (r) => `<div class="vo-row">
    <div class="vo-top"><b>${esc(r.masked_id)}</b><span>${esc(r.segment)} · ${esc(String(r.created_at).slice(0, 10))} · ${esc(r.branch)} · ${esc(r.staff)}</span></div>
    <div class="fbchips">${[
      r.competitor && `<span class="fbchip comp">${esc(r.competitor)}</span>`,
      r.influencer && `<span class="fbchip inf"><i class="ri-team-line"></i>${esc(r.influencer)}</span>`,
      ...(r.tags || []).map((t) => `<span class="fbchip">${esc(t)}</span>`),
    ].filter(Boolean).join("")}</div>
    ${r.note ? `<p class="fbnote">${esc(r.note)}</p>` : ""}
  </div>`;
  return `<div class="mk-grid">
    ${card({
      icon: "ri-chat-quote-line",
      title: "Feedback entries",
      big: n0(total),
      sub: "From relationship manager calls. Masked IDs only.",
    })}
    ${card({
      icon: "ri-store-3-line",
      title: "Found a better alternative",
      big: n0(altN),
      sub: "Customers who said another bank offers it better. No bank is named.",
      body: hbars(top(altTags)),
    })}
    ${card({
      icon: "ri-user-heart-line",
      title: "Family-advised customers",
      big: share,
      sub: "of feedback says family advised the decision",
      body: hbars(top(inf)),
      action: go("audiences", "Keep-warm lists"),
      hot: family > 0,
    })}
    ${card({
      icon: "ri-global-line",
      title: "Diaspora senders",
      big: n0(inf["Family abroad"] || 0),
      sub: "Customers whose family abroad advised them",
      body: `<p class="mk-sub">Remittances: US$2.45bn in 2025. 2026 is on track to pass US$3bn.</p>
        ${note("The transaction data cannot see who receives remittances. Only RM feedback can.")}`,
      action: go("products", "See Receiving remittances"),
    })}
    ${card({
      icon: "ri-price-tag-3-line",
      title: "What customers raise",
      wide: true,
      body: hbars(top(tag)),
    })}
    ${card({
      icon: "ri-chat-quote-line",
      title: "What customers said",
      wide: true,
      sub: `${n0(rows.length)} entries, newest first. Masked IDs only.`,
      body: `<div class="vo-list">${rows.length ? rows.map(voiceRow).join("") : '<p class="mk-muted">Nothing logged yet.</p>'}</div>`,
    })}
  </div>`;
}

/* ---- Leaving: why customers left, from RM feedback ---- */
/* ---- Reports: pick a report and a period, view it, download CSV, print ---- */
(() => {
  const st = document.createElement("style");
  st.textContent = `
  .rp-bar{display:flex;flex-wrap:wrap;gap:10px 18px;align-items:center;margin:0 0 6px}
  .rp-group{display:flex;flex-wrap:wrap;gap:6px;align-items:center}
  .rp-label{font-size:12px;opacity:.65;margin-right:2px;text-transform:uppercase;letter-spacing:.04em}
  .rp-pill{border:1px solid rgba(120,130,150,.35);background:rgba(255,255,255,.6);color:inherit;padding:8px 14px;border-radius:999px;font:inherit;font-size:13px;cursor:pointer;transition:background .15s}
  .rp-pill:hover{background:rgba(255,255,255,.95)}
  .rp-pill.on{background:#1c2f7a;border-color:#1c2f7a;color:#fff}
  .rp-in{border:1px solid rgba(120,130,150,.35);background:rgba(255,255,255,.7);color:inherit;padding:7px 10px;border-radius:10px;font:inherit;font-size:13px}
  .rp-actions{margin-left:auto;display:flex;gap:8px;flex-wrap:wrap}
  .rp-meta{font-size:13px;opacity:.8;margin:6px 0 14px}
  .rp-wrap{overflow-x:auto}
  .rp-wrap .mk-table{min-width:100%}
  .rp-all td{font-weight:700;border-top:1px solid rgba(120,130,150,.35)}
  .rp-loading,.rp-err{padding:40px 10px;text-align:center;opacity:.75}
  .rp-loading i{display:inline-block;animation:rpspin 1s linear infinite;margin-right:6px}
  @keyframes rpspin{to{transform:rotate(360deg)}}`;
  document.head.appendChild(st);
})();

let RP = { kind: "summary", period: "monthly", anchor: "", start: "", end: "" },
  RP_LAST = null,
  RP_SEQ = 0;
const RP_LABEL = {
  summary: "Summary",
  activity: "Activity",
  silent: "Silent customers",
  risk: "At risk and revenue",
  work: "Staff work",
};
const RP_PERIODS = [
  ["daily", "Day"],
  ["weekly", "Week"],
  ["monthly", "Month"],
  ["quarterly", "Quarter"],
  ["custom", "Custom"],
];
const RP_SNAPSHOT = ["silent", "risk"]; /* as-of snapshots: no period to pick */
const rpQuery = () => {
  const q = new URLSearchParams({ kind: RP.kind, period: RP.period });
  for (const k of ["anchor", "start", "end"]) if (RP[k]) q.set(k, RP[k]);
  return q.toString();
};
const rpFmt = (v) =>
  typeof v === "number"
    ? v.toLocaleString("en-GB", { maximumFractionDigits: 2 })
    : String(v ?? "");
const rpIsNum = (v) =>
  typeof v === "number" || v === "" || /^[+-]?\d[\d,.]*%?$/.test(String(v));
const rpNums = (s) =>
  s.columns.map(
    (_, i) => s.rows.length > 0 && s.rows.every((r) => rpIsNum(r[i])),
  );
const rpDate = (iso) =>
  new Date(iso + "T00:00:00Z").toLocaleDateString("en-GB", {
    day: "numeric",
    month: "short",
    year: "numeric",
    timeZone: "UTC",
  });
const rpIcon = (t) => {
  t = t.toLowerCase();
  return t.startsWith("trend")
    ? "ri-line-chart-line"
    : t.includes("segment")
      ? "ri-user-star-line"
      : t.includes("currency")
        ? "ri-exchange-dollar-line"
        : t.includes("branch")
          ? "ri-map-pin-line"
          : t.includes("channel")
            ? "ri-smartphone-line"
            : t.includes("type")
              ? "ri-list-check-2"
              : t.includes("silent")
                ? "ri-time-line"
                : t.includes("flagged")
                  ? "ri-alarm-warning-line"
                  : t.includes("campaign")
                    ? "ri-megaphone-line"
                    : t.includes("staff")
                      ? "ri-phone-line"
                      : "ri-table-line";
};
function rpTable(s) {
  if (!s.columns.length) return "";
  const num = rpNums(s);
  const th = s.columns
    .map((c, i) => `<th${num[i] ? ' class="n"' : ""}>${esc(c)}</th>`)
    .join("");
  const body = s.rows.length
    ? s.rows
        .map(
          (r) =>
            `<tr${String(r[0]) === "All" ? ' class="rp-all"' : ""}>${r
              .map(
                (c, i) =>
                  `<td${num[i] ? ' class="n"' : ""}>${esc(rpFmt(c))}</td>`,
              )
              .join("")}</tr>`,
        )
        .join("")
    : `<tr><td colspan="${s.columns.length}"><span class="mk-muted">No data in this period.</span></td></tr>`;
  const chart =
    s.title.startsWith("Trend") && s.rows.length
      ? hbars(
          s.rows.map((r) => ({
            k: r[0],
            v: parseFloat(r[6]) || 0,
            label: r[6] || "–",
          })),
          8,
        )
      : "";
  return `${chart ? `<p class="mk-muted" style="margin:0 0 6px">Silent 90+ share of customers watched</p>${chart}<div style="height:12px"></div>` : ""}<div class="rp-wrap"><table class="mk-table"><tr>${th}</tr>${body}</table></div>`;
}
const rpCell = (R, part, label, col = 1) => {
  const s = R.sections.find((x) => x.title.startsWith(part));
  const r = s && s.rows.find((x) => String(x[0]).startsWith(label));
  return r ? r[col] : null;
};
function rpKpis(R) {
  if (R.kind !== "summary") return "";
  const tx = rpCell(R, "Totals", "Customer transactions");
  if (tx == null) return "";
  const vs = (label) =>
    `vs ${rpFmt(rpCell(R, "Totals", label, 2))} before ${rpCell(R, "Totals", label, 3) ? "(" + rpCell(R, "Totals", label, 3) + ")" : ""}`;
  const risk = rpCell(R, "Today's flagged", "Estimated revenue at risk");
  return [
    card({
      icon: "ri-exchange-funds-line",
      title: "Customer transactions",
      big: rpFmt(tx),
      sub: vs("Customer transactions"),
    }),
    card({
      icon: "ri-group-line",
      title: "Active customers",
      big: rpFmt(rpCell(R, "Totals", "Active customers")),
      sub: vs("Active customers"),
    }),
    card({
      icon: "ri-alarm-warning-line",
      title: "Share flagged today",
      big: esc(rpCell(R, "Today's flagged", "Share flagged") || "–"),
      sub: "Save now plus Keep warm",
      hot: true,
    }),
    card({
      icon: "ri-money-dollar-circle-line",
      title: "Revenue at risk, per year",
      big: risk == null ? "–" : REV(risk),
      sub: "Estimate, US dollars",
    }),
  ].join("");
}
function rpBar(R) {
  const snap = RP_SNAPSHOT.includes(RP.kind);
  const kinds = R.kinds
    .map(
      (k) =>
        `<button type="button" class="rp-pill${k.id === RP.kind ? " on" : ""}" data-rp-kind="${esc(k.id)}" title="${esc(k.about)}">${esc(RP_LABEL[k.id] || k.title)}</button>`,
    )
    .join("");
  const per = snap
    ? ""
    : `<div class="rp-group"><span class="rp-label">Period</span>${RP_PERIODS.map(
        ([id, l]) =>
          `<button type="button" class="rp-pill${id === RP.period ? " on" : ""}" data-rp-period="${id}">${l}</button>`,
      ).join("")}${
        RP.period === "custom"
          ? `<input class="rp-in" type="date" data-rp-in="start" value="${esc(RP.start)}" max="${esc(R.asof)}" aria-label="From"><span class="rp-label">to</span><input class="rp-in" type="date" data-rp-in="end" value="${esc(RP.end)}" max="${esc(R.asof)}" aria-label="To">`
          : RP.period === "monthly"
            ? `<input class="rp-in" type="month" data-rp-in="month" value="${esc((RP.anchor || R.period.start).slice(0, 7))}" max="${esc(R.asof.slice(0, 7))}" aria-label="Month">`
            : `<input class="rp-in" type="date" data-rp-in="anchor" value="${esc(RP.anchor || R.period.end)}" max="${esc(R.asof)}" aria-label="Date" title="${RP.period === "weekly" ? "Week ending on this date" : RP.period === "quarterly" ? "Any day in the quarter" : "Day"}">`
      }</div>`;
  const meta = snap
    ? `Snapshot as of ${rpDate(R.asof)}. The system is replaying this date.`
    : R.kind === "work"
      ? `${rpDate(R.period.start)} to ${rpDate(R.period.end)} (${R.period.days} days)`
      : `${rpDate(R.period.start)} to ${rpDate(R.period.end)} (${R.period.days} days), compared with ${rpDate(R.period.prev_start)} to ${rpDate(R.period.prev_end)}`;
  return `<div class="rp-bar"><div class="rp-group"><span class="rp-label">Report</span>${kinds}</div>${per}<div class="rp-actions"><a class="mk-btn" href="/api/marketing/reports.csv?${rpQuery()}" download><i class="ri-download-2-line"></i>Download CSV</a><button class="mk-btn ghost" type="button" data-rp-print="1"><i class="ri-printer-line"></i>Print or save as PDF</button></div></div><p class="rp-meta"><b>${esc(R.title)}</b> · ${esc(meta)}</p>`;
}
async function vReports() {
  const el = $("#view");
  const my = ++RP_SEQ;
  el.innerHTML = `<div class="rp-loading"><i class="ri-loader-4-line"></i> Building the report…</div>`;
  let R;
  try {
    R = await api("/api/marketing/reports?" + rpQuery());
  } catch (e) {
    return my !== RP_SEQ
      ? el.innerHTML
      : `<div class="rp-err"><i class="ri-error-warning-line"></i><p>This report could not be built. Check the server window for the error, then try again.</p></div>`;
  }
  if (my !== RP_SEQ) return el.innerHTML;
  RP_LAST = R;
  const secs = R.sections
    .map((s) =>
      card({
        icon: rpIcon(s.title),
        title: esc(s.title),
        wide: true,
        sub: s.note ? esc(s.note) : "",
        body: rpTable(s),
      }),
    )
    .join("");
  return `${rpBar(R)}<div class="mk-grid">${rpKpis(R)}${secs}</div>${R.notes.map((n) => note(esc(n))).join("")}`;
}
function rpPrint() {
  const R = RP_LAST;
  if (!R) return;
  const w = window.open("", "_blank");
  if (!w) return;
  const secs = R.sections
    .map((s) => {
      const num = rpNums(s);
      return `<h2>${esc(s.title)}</h2>${s.note ? `<p class="m">${esc(s.note)}</p>` : ""}${
        s.columns.length
          ? `<table><tr>${s.columns.map((c, i) => `<th${num[i] ? ' class="n"' : ""}>${esc(c)}</th>`).join("")}</tr>${s.rows
              .map(
                (r) =>
                  `<tr>${r.map((c, i) => `<td${num[i] ? ' class="n"' : ""}>${esc(rpFmt(c))}</td>`).join("")}</tr>`,
              )
              .join("")}</table>`
          : ""
      }`;
    })
    .join("");
  w.document
    .write(`<!doctype html><html><head><meta charset="utf-8"><title>${esc(R.title)}</title><style>
  body{font:13px/1.45 Arial,Helvetica,sans-serif;color:#1b2233;margin:28px}
  h1{font-size:20px;margin:0 0 2px;color:#1c2f7a} h2{font-size:15px;margin:22px 0 6px}
  .m{color:#5b6475;margin:0 0 6px} .top{color:#5b6475;margin:0 0 14px}
  table{border-collapse:collapse;width:100%;margin-bottom:6px} th,td{border:1px solid #cfd5e3;padding:5px 8px;text-align:left}
  th{background:#eef1f9} .n{text-align:right} .notes{margin-top:22px;color:#5b6475;font-size:12px}
  @media print{body{margin:12mm}}
  </style></head><body><h1>BancABC · Churn404 · ${esc(R.title)}</h1>
  <p class="top">${esc(rpDate(R.period.start))} to ${esc(rpDate(R.period.end))} · as of ${esc(rpDate(R.asof))} · made ${esc(R.made)}</p>
  ${secs}<div class="notes">${R.notes.map((n) => `<p>${esc(n)}</p>`).join("")}</div></body></html>`);
  w.document.close();
  w.focus();
  setTimeout(() => w.print(), 300);
}
$("#view").addEventListener("click", (e) => {
  const k = e.target.closest("[data-rp-kind]");
  const p = e.target.closest("[data-rp-period]");
  if (k) {
    RP.kind = k.dataset.rpKind;
    render();
  } else if (p) {
    RP.period = p.dataset.rpPeriod;
    RP.anchor = "";
    if (RP.period === "custom" && !(RP.start && RP.end) && RP_LAST) {
      const d = new Date(RP_LAST.asof + "T00:00:00Z");
      d.setUTCDate(d.getUTCDate() - 29);
      RP.end = RP_LAST.asof;
      RP.start = d.toISOString().slice(0, 10);
    }
    render();
  } else if (e.target.closest("[data-rp-print]")) rpPrint();
});
$("#view").addEventListener("change", (e) => {
  const i = e.target.closest("[data-rp-in]");
  if (!i) return;
  const f = i.dataset.rpIn;
  if (f === "month") RP.anchor = i.value ? i.value + "-01" : "";
  else RP[f] = i.value;
  render();
});

function vLeaving() {
  const L = OV.leaving;
  const reasons = Object.entries(L.reasons).map(([k, v]) => ({ k, v }));
  const branches = Object.entries(L.by_branch)
    .map(([b, rs]) => ({
      b,
      rs,
      total: Object.values(rs).reduce((s, x) => s + x, 0),
    }))
    .sort((x, y) => y.total - x.total);
  const rows = branches
    .map(
      (x) =>
        `<tr><td>${esc(x.b)}</td><td class="n">${n0(x.total)}</td><td>${Object.entries(
          x.rs,
        )
          .map(([k, v]) => `${esc(k)} ${n0(v)}`)
          .join(" · ")}</td></tr>`,
    )
    .join("");
  return `<div class="mk-grid">
    ${card({
      icon: "ri-door-open-line",
      title: "Asked to leave",
      big: n0(L.total),
      sub: `${SHOW_REVENUE ? usd(L.revenue_lost_usd_est) + " revenue lost (est.)" : "Revenue not yet verified"}`,
      action: go("audiences", "See the lists"),
    })}
    ${card({ icon: "ri-question-line", title: "Why they asked to leave", wide: true, body: hbars(reasons) })}
    ${card({
      icon: "ri-map-pin-line",
      title: "By branch",
      wide: true,
      body: rows
        ? `<table class="mk-table"><tr><th>Branch</th><th class="n">Left</th><th>Reasons</th></tr>${rows}</table>`
        : `<p class="mk-muted">No leavers recorded yet.</p>`,
    })}
  </div>
  ${note(`${n0(L.reasons["Not recorded"] || 0)} older cases have no reason recorded.`)}
  ${note(esc(OV.estimate_note))}`;
}

/* ---- shell ---- */
async function render() {
  const el = $("#view");
  document
    .querySelectorAll("#nav a")
    .forEach((a) => a.classList.toggle("on", a.dataset.v === view));
  $("#h1").textContent = VIEWS[view][0];
  $("#sub").textContent = VIEWS[view][1];
  try {
    if (!OV || view === "overview") OV = await api("/api/marketing/overview");
    tiles();
    el.innerHTML =
      view === "overview"
        ? vOverview()
        : view === "audiences"
          ? await vAudiences()
          : view === "reports"
            ? await vReports()
            : view === "products"
              ? vProducts()
              : view === "campaigns"
                ? await vCampaigns()
                : view === "voice"
                  ? vVoice(...(await Promise.all([api("/api/feedback/summary"), api("/api/feedback/entries")])))
                  : vLeaving();
  } catch (e) {
    el.innerHTML = OFFLINE;
  }
  el.scrollTop = 0;
}
async function setView(v) {
  if (!VIEWS[v]) return;
  view = v;
  await render();
}
$("#nav").addEventListener("click", (e) => {
  const a = e.target.closest("a[data-v]");
  if (a) setView(a.dataset.v);
});
$("#kpis").addEventListener("click", (e) => {
  const b = e.target.closest(".tile");
  if (b) setView(b.dataset.v);
});
$("#view").addEventListener("click", (e) => {
  const g = e.target.closest("[data-go]");
  if (g) setView(g.dataset.go);
  if (e.target.closest("[data-print]")) window.print();
});
$("#view").addEventListener("change", (e) => {
  if (e.target.id === "audBranch") {
    AUD_BRANCH = e.target.value;
    render();
  }
});

function tiles() {
  const bt = OV.by_type || {};
  const t = [
    ["ri-team-line", OV.customers, "Customers watched", "", "overview"],
    ["ri-fire-line", bt.save, "Save now", "hot", "audiences"],
    ["ri-chat-1-line", bt.warm, "Keep warm", "", "audiences"],
    ["ri-seedling-line", bt.grow, "Grow", "", "products"],
    ["ri-moon-line", bt.leave, "Leave alone", "", "leaving"],
  ];
  $("#kpis").innerHTML = t
    .map(
      ([ic, v, label, hot, go]) =>
        `<button class="tile ${hot}" type="button" data-v="${go}"><span class="ic"><i class="${ic}"></i></span><b>${n0(v)}</b><span>${label}</span></button>`,
    )
    .join("");
  const asof = OV.asof || "2026-08-01";
  $("#date").textContent =
    "Replay · " +
    new Date(asof + "T00:00:00Z").toLocaleDateString("en-GB", {
      day: "numeric",
      month: "short",
      year: "numeric",
      timeZone: "UTC",
    });
}
/* ---- Campaigns: draft, approval, send, control group, results ---- */
let CAMP_SEL = null;
/* ---- Campaign rows: let neu / neu-glass draw the card (camp-item has no background, border or shadow of its own) ---- */
(() => {
  const st = document.createElement("style");
  st.textContent = `
  .camp-list{padding:6px 14px 16px 6px;gap:12px}
  .camp-item{appearance:none;width:100%;box-sizing:border-box;display:flex;flex-direction:column;align-items:flex-start;gap:6px;
    padding:14px 16px;text-align:left;font:inherit;color:var(--ink);cursor:pointer}
  .camp-item:hover{transform:translateY(-1px)}
  .camp-item.on{background-color:color-mix(in srgb,var(--glass-card) 40%,transparent);
    background-image:linear-gradient(rgba(28,47,122,.08),rgba(28,47,122,.08));
    border-color:rgba(28,47,122,.28)}
  .camp-item:focus-visible{outline:2px solid var(--blue);outline-offset:2px}
  .camp-item .camp-name{font-size:14px;font-weight:600;line-height:1.3}
  .camp-item .camp-st[data-st="draft"],.camp-item .camp-st[data-st="closed"]{background:rgba(120,130,150,.16);color:inherit;opacity:.85}
  .camp-item .camp-st[data-st="approved"]{background:rgba(28,47,122,.13);color:#1c2f7a}
  .camp-item .camp-st[data-st="sent"]{background:rgba(10,122,61,.14);color:#0a7a3d}`;
  document.head.appendChild(st);
})();
const STATUS_LABEL = {
  draft: "Draft",
  awaiting_approval: "Awaiting approval",
  approved: "Approved",
  sent: "Sent",
  closed: "Closed",
};
const NEXT_STEPS = {
  draft: [["submit", "Send for approval"]],
  awaiting_approval: [
    ["approve", "Approve"],
    ["return", "Send back to draft"],
  ],
  approved: [["send", "Send and download list"]],
  sent: [["close", "Close campaign"]],
};
const post = (u, body = {}) =>
  fetch(u, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  }).then(async (r) => {
    const j = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(j.error || "Could not save");
    return j;
  });
const campMsg = (t, bad) => {
  const el = $("#campMsg");
  if (el) {
    el.textContent = t;
    el.style.color = bad ? "var(--high)" : "";
  }
};

async function vCampaigns() {
  const [L, A] = await Promise.all([
    api("/api/marketing/campaigns"),
    api("/api/marketing/audience"),
  ]);
  const sel = L.campaigns.find((c) => c.id === CAMP_SEL) || null;
  const opt = (pairs) =>
    pairs
      .map(([v, l]) => `<option value="${esc(v)}">${esc(l)}</option>`)
      .join("");
  const form = `<section class="mk-card">
      <header><i class="ri-add-circle-line"></i><h3>New campaign</h3></header>
      <div class="camp-grid">
        <label>Name<input id="cName" class="mini" maxlength="80" placeholder="e.g. Fees review, Mutare, March"></label>
        <label>Audience<span class="sel"><select id="cKind" class="mini">${opt(A.audiences.map((a) => [a.key, `${a.label} (${n0(a.customers)})`]))}</select><i class="ri-arrow-down-s-line" aria-hidden="true"></i></span></label>
        <label>Branch<span class="sel"><select id="cBranch" class="mini"><option value="">All branches</option>${opt(A.branches.map((b) => [b, b]))}</select><i class="ri-arrow-down-s-line" aria-hidden="true"></i></span></label>
        <label>Offer product<span class="sel"><select id="cProd" class="mini"><option value="">No product, message only</option>${opt(OV.products.products.map((p) => [p.product, p.product]))}</select><i class="ri-arrow-down-s-line" aria-hidden="true"></i></span></label>
        <label>Message<span class="sel"><select id="cMsg" class="mini">${opt(Object.entries(L.messages).map(([k, m]) => [k, m.label]))}</select><i class="ri-arrow-down-s-line" aria-hidden="true"></i></span></label>
        <label>Control group, %<input id="cPct" class="mini" type="number" min="0" max="20" value="10"></label>
      </div>
      <footer><button class="mk-btn" type="button" data-camp-act="new">Save as draft</button></footer>
    </section>`;
  const rows = L.campaigns.length
    ? L.campaigns
        .map(
          (
            c,
          ) => `<button class="camp-item neu neu-card neu-glass${sel && sel.id === c.id ? " on" : ""}" type="button" data-camp-sel="${c.id}">
        <span class="camp-name">${esc(c.name)}</span>
        <span class="camp-st" data-st="${esc(c.status)}">${STATUS_LABEL[c.status] || esc(c.status)}</span>
        <span class="mk-muted">${esc(c.audience_kind)}${c.branch ? " · " + esc(c.branch) : ""}${c.product ? " · " + esc(c.product) : ""} · ${c.control_pct}% control</span>
      </button>`,
        )
        .join("")
    : `<p class="mk-muted">No campaigns yet. Save a draft to start.</p>`;
  let detail = `<p class="mk-muted">Choose a campaign to see its steps and results.</p>`;
  if (sel) {
    const steps = (NEXT_STEPS[sel.status] || [])
      .map(
        ([s, label]) =>
          `<button class="mk-btn${s === "approve" || s === "send" ? "" : " ghost"}" type="button" data-camp-act="${s}" data-id="${sel.id}">${label}</button>`,
      )
      .join("");
    const R = sel.sent_at
      ? await api(`/api/marketing/campaigns/${sel.id}/results`)
      : null;
    const g = R && R.groups;
    const res = R
      ? `<table class="mk-table"><tr><th></th><th class="n">Customers</th><th class="n">Contacted</th><th class="n">Saved</th><th class="n">Save rate</th></tr>
          <tr><td>Got the message</td><td class="n">${n0(g.treatment.customers)}</td><td class="n">${n0(g.treatment.contacted)}</td><td class="n">${n0(g.treatment.saved)}</td><td class="n">${pct(g.treatment.save_rate_pct)}</td></tr>
          <tr><td>Control, no message</td><td class="n">${n0(g.control.customers)}</td><td class="n">${n0(g.control.contacted)}</td><td class="n">${n0(g.control.saved)}</td><td class="n">${pct(g.control.save_rate_pct)}</td></tr></table>
          <p class="mk-note">${R.lift_pts == null ? "" : `Gap: ${R.lift_pts > 0 ? "+" : ""}${R.lift_pts} points. `}${esc(R.note)}</p>`
      : `<p class="mk-muted">Results appear once the campaign is sent.</p>`;
    detail = `<div class="camp-steps">${steps || `<span class="mk-muted">No steps left.</span>`}</div>
      <p class="mk-sub">Status: ${STATUS_LABEL[sel.status]} · Created by ${esc(sel.created_by)} · Approved by ${esc(sel.approved_by || "not yet")}</p>
      ${res}
      <h4 class="sect">History</h4>
      ${sel.log.map((l) => `<p class="mk-muted">${esc(l.at)} · ${esc(l.actor)} · ${esc(l.to_status.replace("_", " "))}${l.note && l.note !== "created" ? " · " + esc(l.note) : ""}</p>`).join("")}`;
  }
  return `<div class="camp-wrap">
      ${form}
      <div class="camp-cols">
        <section class="mk-card"><header><i class="ri-megaphone-line"></i><h3>Campaigns</h3></header><div class="camp-list">${rows}</div></section>
        <section class="mk-card"><header><i class="ri-send-plane-line"></i><h3>${sel ? esc(sel.name) : "Details"}</h3></header>${detail}</section>
      </div>
      <p class="mk-note" id="campMsg"></p>
      ${note("Message wording is a draft until Compliance approves it. Control customers never receive the message.")}
    </div>`;
}

async function campClick(e) {
  const pick = e.target.closest("[data-camp-sel]");
  if (pick) {
    CAMP_SEL = Number(pick.dataset.campSel);
    return render();
  }
  const act = e.target.closest("[data-camp-act]");
  if (!act) return;
  try {
    if (act.dataset.campAct === "new") {
      const r = await post("/api/marketing/campaigns", {
        name: $("#cName").value,
        audience_kind: $("#cKind").value,
        branch: $("#cBranch").value,
        product: $("#cProd").value,
        message_key: $("#cMsg").value,
        control_pct: $("#cPct").value,
      });
      CAMP_SEL = r.id;
    } else {
      const step = act.dataset.campAct,
        id = Number(act.dataset.id);
      await post(`/api/marketing/campaigns/${id}/${step}`);
      if (step === "send")
        location.href = `/api/marketing/campaigns/${id}/list.csv`;
    }
    await render();
  } catch (err) {
    campMsg(err.message, true);
  }
}
$("#view").addEventListener("click", campClick);

/* ---- Product modal: what the product is, the rule, and the customers it suggests ---- */
const prodModal = () => {
  let m = document.getElementById("prodModal");
  if (!m) {
    m = document.createElement("div");
    m.id = "prodModal";
    m.className = "mk-modal";
    m.hidden = true;
    m.innerHTML = `<div class="mk-sheet" role="dialog" aria-modal="true"></div>`;
    m.addEventListener("click", (e) => {
      if (e.target === m || e.target.closest("[data-close]")) m.hidden = true;
    });
    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape") m.hidden = true;
    });
    document.body.appendChild(m);
  }
  return m;
};
const sheetNum = (x) => (x == null ? "not in queue yet" : n0(x));
function renderProduct(d) {
  const rows = d.sample
    .map(
      (s) =>
        `<tr><td>${esc(s.masked_id)}</td><td>${esc(s.branch)}</td><td>${esc(s.reason)}</td>` +
        `<td class="n">${sheetNum(s.cash_deposits)}</td><td class="n">${sheetNum(s.card_spends)}</td>` +
        `<td class="n">${sheetNum(s.forex_buys)}</td><td class="n">${s.income_usd_pm == null ? "not in queue yet" : usd(s.income_usd_pm)}</td></tr>`,
    )
    .join("");
  return (
    `<div class="mk-sheet-h"><b>${esc(d.product)}</b>` +
    `<button class="mk-x" type="button" data-close aria-label="Close"><i class="ri-close-line"></i></button></div>` +
    `<p class="mk-sub"><b>What it is.</b> ${esc(d.what)}</p>` +
    `<p class="mk-sub"><b>Who it is suggested to.</b> ${esc(d.rule)}</p>` +
    `<p class="mk-big">${n0(d.count)} <span class="mk-muted">customers</span></p>` +
    (d.count
      ? `<div class="mk-tools"><span>Top ${d.sample.length} by value. IDs are masked.</span>${btn(dl("cross_sell", "", d.product), "Download all CSV")}</div>` +
        `<div class="mk-scroll"><table class="mk-table"><tr><th>Customer</th><th>Branch</th><th>Why</th>` +
        `<th class="n">Cash deposits</th><th class="n">Card spends</th><th class="n">Forex buys</th><th class="n">Income/month</th></tr>${rows}</table></div>`
      : "") +
    `<p class="mk-note"><i class="ri-information-line"></i> Counts cover the recent window set in settings. ` +
    `"not in queue yet" means the pipeline has not been rerun since these columns were added.</p>`
  );
}
async function openProduct(name) {
  const m = prodModal();
  m.querySelector(".mk-sheet").innerHTML = `<p class="mk-muted">Loading…</p>`;
  m.hidden = false;
  try {
    const d = await api(`/api/marketing/product/${enc(name)}`);
    m.querySelector(".mk-sheet").innerHTML = renderProduct(d);
  } catch (err) {
    m.querySelector(".mk-sheet").innerHTML =
      `<p class="mk-muted">Could not load ${esc(name)}.</p>`;
  }
}
$("#view").addEventListener("click", (e) => {
  const pr = e.target.closest("[data-open]");
  if (pr) openProduct(pr.dataset.open);
});
$("#view").addEventListener("keydown", (e) => {
  if (e.key === "Enter" && e.target.matches("[data-open]"))
    openProduct(e.target.dataset.open);
});

$("#view").addEventListener("click", (e) => {
  if (e.target.closest("[data-toggle-products]")) {
    PROD_SHOW_ALL = !PROD_SHOW_ALL;
    render();
  }
});

/* ---- AI assistant. The server (server.py) holds the tools; this is only the chat UI. ---- */
(() => {
  const fab = $("#aiFab"),
    panel = $("#aiPanel"),
    box = $("#aiMsgs"),
    inp = $("#aiIn"),
    send = $("#aiSend");
  const PAL = [
    "#0b559f",
    "#f5a300",
    "#1b2a8a",
    "#e2231a",
    "#2f9e77",
    "#7a5cc7",
    "#5f6f8a",
    "#c9a227",
  ];
  let hist = [],
    busy = false,
    status = null;

  const fmt = (t) => {
    const lines = esc(t).split("\n");
    let h = "",
      list = false;
    for (const l of lines) {
      const m = l.match(/^\s*[-*•]\s+(.*)/);
      if (m) {
        if (!list) {
          h += "<ul>";
          list = true;
        }
        h += `<li>${inl(m[1])}</li>`;
        continue;
      }
      if (list) {
        h += "</ul>";
        list = false;
      }
      if (l.trim()) h += `<p>${inl(l)}</p>`;
    }
    return h + (list ? "</ul>" : "");
  };
  const inl = (s) =>
    s
      .replace(/\*\*(.+?)\*\*/g, '<b style="font-weight:600">$1</b>')
      .replace(/`(.+?)`/g, "<code>$1</code>");
  const num = (x) =>
    Math.abs(x) >= 100 || Number.isInteger(x)
      ? n0(Math.round(x))
      : String(Math.round(x * 100) / 100);

  function chart(c) {
    const L = c.labels || [],
      V = c.values || [],
      max = Math.max(...V.map(Math.abs), 1e-9);
    let body = "";
    if (c.type === "bar") {
      body = L.map(
        (l, i) =>
          `<div class="ai-hb"><span title="${esc(l)}">${esc(l)}</span><div class="t"><i style="width:${Math.max(2, (Math.abs(V[i]) / max) * 100)}%${V[i] < 0 ? ";background:var(--red)" : ""}"></i></div><b>${num(V[i])}</b></div>`,
      ).join("");
    } else if (c.type === "histogram") {
      const W = 320,
        H = 130,
        bw = W / V.length;
      body =
        `<svg viewBox="0 0 ${W} ${H + 26}" role="img" aria-label="${esc(c.title)}">` +
        V.map((v, i) => {
          const h = (v / max) * H;
          return `<rect x="${i * bw + 1}" y="${H - h}" width="${bw - 2}" height="${h}" rx="3" fill="var(--blue)"><title>${esc(L[i])}: ${v}</title></rect>`;
        }).join("") +
        `<text x="0" y="${H + 16}" font-size="10" fill="var(--muted)">${esc((L[0] || "").split("-")[0])}</text><text x="${W}" y="${H + 16}" font-size="10" text-anchor="end" fill="var(--muted)">${esc((L[L.length - 1] || "").split("-").pop())}</text><text x="${W / 2}" y="${H + 16}" font-size="10" text-anchor="middle" fill="var(--muted)">peak ${num(max)} customers</text></svg>`;
    } else if (c.type === "donut") {
      const tot = V.reduce((a, b) => a + Math.max(b, 0), 0) || 1,
        R = 46,
        C = 2 * Math.PI * R;
      let off = 0;
      body =
        `<svg viewBox="0 0 120 120" style="max-width:150px;margin:auto" role="img" aria-label="${esc(c.title)}"><g transform="rotate(-90 60 60)">` +
        V.map((v, i) => {
          const d = (Math.max(v, 0) / tot) * C,
            s = `<circle cx="60" cy="60" r="${R}" fill="none" stroke="${PAL[i % PAL.length]}" stroke-width="20" stroke-dasharray="${d} ${C - d}" stroke-dashoffset="${-off}"><title>${esc(L[i])}: ${v}</title></circle>`;
          off += d;
          return s;
        }).join("") +
        `</g><text x="60" y="64" text-anchor="middle" font-size="13" fill="var(--ink)">${num(tot)}</text></svg><div class="ai-leg">` +
        L.map(
          (l, i) =>
            `<span><i style="background:${PAL[i % PAL.length]}"></i>${esc(l)} ${num(V[i])} (${Math.round((Math.max(V[i], 0) / tot) * 100)}%)</span>`,
        ).join("") +
        "</div>";
    } else if (c.type === "line") {
      const W = 320,
        H = 120,
        lo = Math.min(...V, 0),
        hi = Math.max(...V, 1e-9),
        sx = (i) =>
          V.length > 1 ? (i / (V.length - 1)) * (W - 10) + 5 : W / 2,
        sy = (v) => H - ((v - lo) / (hi - lo || 1)) * (H - 10) - 5;
      body =
        `<svg viewBox="0 0 ${W} ${H + 22}" role="img" aria-label="${esc(c.title)}"><polyline fill="none" stroke="var(--blue)" stroke-width="2.5" stroke-linejoin="round" points="${V.map((v, i) => sx(i) + "," + sy(v)).join(" ")}"/>` +
        V.map(
          (v, i) =>
            `<circle cx="${sx(i)}" cy="${sy(v)}" r="3.5" fill="var(--gold)"><title>${esc(L[i])}: ${v}</title></circle>`,
        ).join("") +
        `<text x="0" y="${H + 16}" font-size="10" fill="var(--muted)">${esc(L[0] || "")}</text><text x="${W}" y="${H + 16}" font-size="10" text-anchor="end" fill="var(--muted)">${esc(L[L.length - 1] || "")}</text></svg>`;
    }
    return `<div class="ai-chart"><h4>${esc(c.title || "")}</h4>${body}</div>`;
  }

  function add(cls, html) {
    const d = document.createElement("div");
    d.className = "ai-m " + cls;
    d.innerHTML = html;
    box.appendChild(d);
    box.scrollTop = box.scrollHeight;
    return d;
  }

  function context() {
    $("#aiCtx").className = "ai-ctx";
    $("#aiCtx").innerHTML = "";
    const q = [
      "Where is revenue at risk by branch?",
      "Which segment saves best?",
      "How does the model work?",
    ];
    $("#aiChips").innerHTML = hist.length
      ? ""
      : q.map((t) => `<button class="ai-chip">${esc(t)}</button>`).join("");
  }

  async function checkStatus() {
    try {
      status = await api("/api/agent/status");
    } catch {
      status = { ready: false };
    }
    if (!status.ready && !hist.length && !box.querySelector(".setup")) {
      add(
        "a setup",
        `<p><b style="font-weight:600">The local assistant is not running.</b> Start Ollama on this laptop (<code>ollama serve</code>), then reload this page.</p>`,
      );
    }
  }

  function open(on) {
    panel.hidden = !on;
    fab.classList.toggle("open", on);
    fab.setAttribute("aria-expanded", on);
    fab.querySelector("i").className = on
      ? "ri-close-line"
      : "ri-sparkling-2-fill";
    if (on) {
      if (!box.children.length)
        add(
          "a",
          `<p>Hi. Ask me about the bank-wide numbers, how a score works, or ask for a chart. I read your live data, so the numbers are never guessed.</p>`,
        );
      context();
      if (status === null) checkStatus();
      setTimeout(() => inp.focus(), 50);
    }
  }

  async function ask(text) {
    text = text.trim();
    if (!text || busy) return;
    busy = true;
    send.disabled = true;
    inp.value = "";
    inp.style.height = "";
    hist.push({ role: "user", content: text });
    add("u", esc(text));
    context();
    const wait = add(
      "a",
      `<span class="ai-dots"><span></span><span></span><span></span></span>`,
    );
    const ctl = new AbortController(),
      tm = setTimeout(() => ctl.abort(), 120000);
    try {
      const r = await api("/api/agent", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ messages: hist, open_id: null }),
        signal: ctl.signal,
      });
      wait.remove();
      if (r.error) {
        add("a err", esc(r.error));
        hist.pop();
      } else {
        hist.push({ role: "assistant", content: r.reply });
        add("a", fmt(r.reply) + (r.charts || []).map(chart).join(""));
      }
    } catch (e) {
      wait.remove();
      add(
        "a err",
        e.name === "AbortError"
          ? "No reply after 2 minutes. Check the terminal running server.py."
          : "The server returned an error. Check the terminal running server.py.",
      );
      hist.pop();
    } finally {
      clearTimeout(tm);
    }
    busy = false;
    send.disabled = false;
    inp.focus();
  }

  fab.addEventListener("click", () => open(panel.hidden));
  $("#aiClose").addEventListener("click", () => {
    open(false);
    fab.focus();
  });
  $("#aiClear").addEventListener("click", () => {
    hist = [];
    box.innerHTML = "";
    open(true);
  });
  send.addEventListener("click", () => ask(inp.value));
  inp.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      ask(inp.value);
    }
  });
  inp.addEventListener("input", () => {
    inp.style.height = "auto";
    inp.style.height = Math.min(inp.scrollHeight, 90) + "px";
  });
  $("#aiChips").addEventListener("click", (e) => {
    const b = e.target.closest(".ai-chip");
    if (b) ask(b.textContent);
  });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && !panel.hidden) open(false);
  });
})();

/* Theme: the same switch and memory as the RM and IT Administrator pages */
(() => {
  const root = document.documentElement;
  const setTheme = (th) => {
    root.dataset.theme = th;
    document.querySelector("#theme i").className =
      th === "dark" ? "ri-sun-line" : "ri-moon-line";
  };
  try {
    setTheme(localStorage.getItem("c404-theme") || "light");
  } catch {
    setTheme("light");
  }
  document.querySelector("#theme").addEventListener("click", () => {
    const th = root.dataset.theme === "dark" ? "light" : "dark";
    setTheme(th);
    try {
      localStorage.setItem("c404-theme", th);
    } catch {}
  });
})();
render();
