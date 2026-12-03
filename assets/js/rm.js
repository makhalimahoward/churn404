// ========== 1.0 Relationship manager: calls, follow-ups and my numbers ==========
(() => {
  const $ = (s) => document.querySelector(s);
  const esc = (s) =>
    String(s ?? "").replace(
      /[&<>"']/g,
      (c) =>
        ({
          "&": "&amp;",
          "<": "&lt;",
          ">": "&gt;",
          '"': "&quot;",
          "'": "&#39;",
        })[c],
    );
  const today = () => new Date().toISOString().slice(0, 10);
  const usd = (n) =>
    "USD " + Math.round(Number(n) || 0).toLocaleString("en-GB");
  const plural = (n, word) => `${n} ${word}${n === 1 ? "" : "s"}`;
  const initials = (n) =>
    String(n || "")
      .split(/\s+/)
      .filter(Boolean)
      .slice(0, 2)
      .map((w) => w[0].toUpperCase())
      .join("") || "?";

  // Call types, as on the old dashboard
  const T = {
    save: {
      label: "Save now",
      icon: "ri-fire-line",
      act: "Call personally",
      icon2: "ri-phone-line",
    },
    warm: {
      label: "Keep warm",
      icon: "ri-chat-1-line",
      act: "Send approved text",
      icon2: "ri-message-3-line",
    },
    grow: {
      label: "Grow",
      icon: "ri-seedling-line",
      act: "Review one product",
      icon2: "ri-gift-line",
    },
    leave: {
      label: "Leave alone",
      icon: "ri-moon-line",
      act: "No contact",
      icon2: "ri-pause-circle-line",
    },
  };

  // Outcomes an RM can save. Each maps to a reason the server already accepts
  // What the customer said, recorded next to the outcome. Feeds the Customer Voice page
  const FB_COMP = ["Alternative bank"];
  const FB_INF = [
    "Self",
    "Family locally",
    "Family abroad",
    "Employer",
    "Friend",
  ];
  const FB_TAG = ["Fees", "Service", "App", "Remittances", "Branch distance"];
  const pick = (id, label, list) =>
    `<span class="sel"><select class="field" id="${id}" aria-label="${label}"><option value="">${label}</option>${list
      .map((x) => `<option value="${esc(x)}">${esc(x)}</option>`)
      .join(
        "",
      )}</select><i class="ri-arrow-down-s-line" aria-hidden="true"></i></span>`;

  const OUTCOMES = {
    saved: {
      status: "resolved",
      reason: "Customer confirmed they are staying",
      label: "Saved",
    },
    lost: {
      status: "resolved",
      reason: "Customer asked to leave",
      label: "Lost",
      why: true, // also asks why they are leaving
    },
    complaint: {
      status: "follow_up",
      reason: "Raised a complaint",
      label: "Raised a complaint",
      date: true,
      needNote: true,
    },
    noanswer: {
      status: "follow_up",
      reason: "Needs another call",
      label: "No answer, call again",
      date: true,
    },
    callback: {
      status: "waiting",
      reason: "Waiting on customer",
      label: "Callback requested",
      date: true,
    },
  };

  // Why a customer is leaving. Must match LOST_REASONS in server.py
  const LOST_WHY = ["Fees", "Service", "Competitor", "Moved", "Other"];
  // Account issues, read from the bank's own blocked reason on each customer
  const ACC = [
    ["all", "All"],
    ["kyc", "ID check", /ID (check|review)/i],
    ["frozen", "Frozen", /frozen/i],
    ["dormant", "Dormant", /dormant/i],
    ["restricted", "Restricted", /restricted/i],
    ["risk", "High risk rating", /risk rating/i],
  ];
  const accIssues = (r) =>
    String(r.blocked_reason || "")
      ? ACC.filter(([k, , re]) => re && re.test(r.blocked_reason)).map(
          (a) => a[0],
        )
      : [];
  let accF = "all";

  let rows = [];
  let counts = {};
  let limit = 25;
  let current = null;
  let filter = "all";
  let alertF = ""; // "", "30", "60" or "90"
  let query = "";
  let me = {};
  let arpu = 0;
  let saved = 0;
  let logged = 0;

  const toast = (text) => {
    const t = $("#toast");
    t.textContent = text;
    t.classList.add("show");
    clearTimeout(toast.timer);
    toast.timer = setTimeout(() => t.classList.remove("show"), 2600);
  };

  async function api(url, data) {
    const r = await fetch(
      url,
      data
        ? {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(data),
          }
        : undefined,
    );
    const body = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(body.error || "Something went wrong");
    return body;
  }

  // ========== 2.0 Sections: switch between Calls, Follow-ups and My numbers ==========
  const SECTIONS = {
    calls: "#v-calls",
    followups: "#v-followups",
    accounts: "#v-accounts",
    feedback: "#v-feedback",
    numbers: "#v-numbers",
    campaigns: "#v-campaigns",
    reports: "#v-reports",
  };

  function show(name) {
    document
      .querySelectorAll("#nav [data-v]")
      .forEach((a) => a.classList.toggle("on", a.dataset.v === name));
    Object.entries(SECTIONS).forEach(([k, sel]) => {
      $(sel).hidden = k !== name;
    });
    if (name === "followups") loadFollowups();
    if (name === "accounts") renderAccounts();
    if (name === "feedback") loadFeedback().catch((e) => toast(e.message));
    if (name === "numbers") loadNumbers();
    if (name === "campaigns")
      loadCampaignTasks().catch((e) => toast(e.message));
  }

  // ========== 3.0 Calls: tiles and the list ==========
  // Search and alert filters look across the whole branch. Otherwise the list is today's top N
  const alertOf = (r) => String(r.alert || "").split(".")[0];
  const matches = () =>
    rows.filter(
      (r) =>
        (filter === "all" || r.type === filter) &&
        (!alertF || alertOf(r) === alertF) &&
        (!query ||
          [r.masked_id, r.segment, r.products, r.product_suggestion]
            .join(" ")
            .toLowerCase()
            .includes(query)),
    );
  const visible = () => matches().slice(0, query || alertF ? 200 : limit);

  // Plain English: "Silent 22 days · usually every 3 days"
  const silentLine = (r) => {
    const gap = Math.max(1, Math.round(Number(r.usual_gap_days) || 1));
    return `Silent ${plural(Number(r.days_quiet) || 0, "day")} · usually every ${plural(gap, "day")}`;
  };
  const alertBadge = (r) =>
    alertOf(r)
      ? `<span class="badge a${alertOf(r)}"><i class="ri-alarm-warning-line"></i>${alertOf(r)}-day alert</span>`
      : "";
  const leaveLine = (r) =>
    r.churn_window ? `Likely to leave ${esc(r.churn_window)}` : "";

  function renderTiles() {
    const tiles = [
      ["all", "ri-team-line", counts.all || 0, "All customers", ""],
      ["save", T.save.icon, counts.save || 0, T.save.label, "hot"],
      ["warm", T.warm.icon, counts.warm || 0, T.warm.label, ""],
      ["grow", T.grow.icon, counts.grow || 0, T.grow.label, ""],
      ["leave", T.leave.icon, counts.leave || 0, T.leave.label, ""],
    ];
    $("#tiles").innerHTML = tiles
      .map(
        ([key, icon, count, label, cls]) =>
          `<button class="tile ${cls} ${filter === key ? "on" : ""}" data-filter="${key}">
         <span class="ic"><i class="${icon}"></i></span><b>${count}</b><span>${label}</span>
       </button>`,
      )
      .join("");
  }

  function renderAlerts() {
    const a = [
      ["", "All"],
      ["30", `30 days silent (${counts.a30 || 0})`],
      ["60", `60 days silent (${counts.a60 || 0})`],
      ["90", `90 days or more (${counts.a90 || 0})`],
    ];
    $("#alerts").innerHTML = a
      .map(
        ([k, label]) =>
          `<button type="button" class="af ${alertF === k ? "on" : ""}" data-alert="${k}">${label}</button>`,
      )
      .join("");
  }

  function renderList() {
    const list = visible();
    const total = matches().length;
    $("#shown").textContent =
      query || alertF
        ? `${total} ${total === 1 ? "match" : "matches"}${total > list.length ? `, first ${list.length}` : ""}`
        : `Top ${list.length} by priority`;
    $("#prog").textContent = `${saved} saved today`;
    $("#rows").innerHTML = list.length
      ? list
          .map((r) => {
            const t = T[r.type] || T.leave;
            return `<button class="row ${current && current.masked_id === r.masked_id ? "on" : ""}" data-id="${esc(r.masked_id)}">
            <div class="who"><b>${esc(r.masked_id)}</b><span>${esc(r.segment)} · ${silentLine(r)}</span>
              ${leaveLine(r) ? `<span class="soon">${leaveLine(r)}</span>` : ""}</div>
            <div class="tags">${alertBadge(r)}<span class="chip ${esc(r.type)}"><i class="${t.icon}"></i>${t.label}</span></div>
          </button>`;
          })
          .join("")
      : `<p class="empty" style="padding:30px 0">Nobody in this view for your branch.</p>`;
  }

  async function loadQueue() {
    const d = await api("/api/rm/queue");
    rows = d.rows;
    counts = d.counts;
    limit = d.daily_limit || 25;
    arpu = d.arpu_usd_pm || 0;
    $("#branch").textContent = d.branch;
    // Show the replay date the scores were made on, not the laptop's clock
    const [y, m, dd] = d.asof.split("-");
    $("#today").textContent =
      "Data as of " +
      new Date(y, m - 1, dd).toLocaleDateString("en-GB", {
        day: "numeric",
        month: "short",
        year: "numeric",
      });
    renderTiles();
    renderAlerts();
    renderList();
    renderAccounts();
  }

  // ========== 4.0 The customer card ==========
  // What to say, in BancABC's voice. Grow is a thank-you call, the rest are check-ins
  function script(r, offer) {
    const hi = `Good day, this is ${me.name || "your relationship manager"} from BancABC ${r.branch || me.branch || ""} branch.`;
    if (r.type === "grow")
      return offer
        ? `${hi} Thank you for banking with us. Looking at how you bank, I think our ${offer} could suit you. May I tell you about it?`
        : `${hi} Thank you for banking with us. I wanted to check that our services still suit you.`;
    const ask = `We noticed you have not used your account for a while, and I wanted to check that everything is fine and see how we can help.`;
    return `${hi} ${ask}${offer ? ` When it suits you, I would also like to tell you about our ${offer}.` : ""}`;
  }

  function fact(icon, label, value, sub, wide) {
    return `<div class="fact${wide ? " fact-wide" : ""}"><i class="${icon}"></i><div><small>${label}</small><b>${value}</b>${sub ? `<span>${sub}</span>` : ""}</div></div>`;
  }

  // Revenue a month, with the branch average marked on the same bar
  function revFact(pm) {
    const top = Math.max(pm, arpu) * 1.15 || 1;
    const mine = Math.min(100, (pm / top) * 100);
    const avg = Math.min(100, (arpu / top) * 100);
    const note = arpu
      ? pm >= arpu
        ? `${(pm / arpu).toFixed(1)} times the branch average`
        : "Below the branch average"
      : "";
    const cap = arpu ? `${note} (${usd(arpu)})` : "";
    return `<div class="fact fact-wide"><i class="ri-money-dollar-circle-line"></i><div>
      <small>Revenue a month</small><b>${usd(pm)}</b>
      <div class="vsbar" aria-hidden="true"><span style="width:${mine}%"></span><em style="left:${avg}%"></em></div>
      <span class="cap">${cap}</span>
    </div></div>`;
  }

  // The full picture lives in a modal, so the card itself stays short
  function detailsHTML(r) {
    const t = T[r.type] || T.leave;
    const offer =
      r.product_suggestion && r.product_suggestion !== "None"
        ? r.product_suggestion
        : "";
    const pm = Number(r.revenue_pm_usd) || 0;
    const products = String(r.products || "")
      .split("|")
      .map((x) => x.trim())
      .filter(Boolean);
    const at = r.type === "save" || r.type === "warm";
    return `
      <div class="facts">
        ${fact("ri-time-line", "Last activity", silentLine(r), alertBadge(r), true)}
        ${revFact(pm)}
        ${fact("ri-run-line", "Likely to leave", at && r.churn_window ? esc(r.churn_window) : "Not at risk now", at ? "If nothing changes" : "")}
        ${fact("ri-funds-line", "Lost in a year", usd(r.est_annual_revenue_usd), "Estimate, if they leave")}
      </div>
      <p class="sec"><i class="ri-wallet-3-line"></i>Products they hold</p>
      <div class="prods">${products.length ? products.map((p) => `<span>${esc(p)}</span>`).join("") : '<span class="none">None recorded</span>'}</div>
      <div class="offer ${offer ? "ok" : ""}"><i class="${offer ? "ri-gift-line" : "ri-information-line"}"></i>
        <div><b>${offer ? "Recommended BancABC product" : "No product to offer"}</b>${offer ? esc(offer) : r.blocked_reason ? esc(r.blocked_reason) : "Nothing missing for how they bank."}</div>
      </div>
      <p class="why">${plural(Number(r.txns_30d) || 0, "transaction")} in the last 30 days, ${Number(r.txns_90d) || 0} in the last 90. Last on ${esc(r.last_txn_date || "n/a")}.</p>`;
  }

  // ========== 4.1 How we got here: the full working, loaded only when the RM asks ==========
  const fx = (x, d = 2) => (x == null || isNaN(x) ? "–" : Number(x).toFixed(d));
  const sum = (a) => a.reduce((s, x) => s + x, 0);
  const FEAT = {
    recency: "Days since last transaction",
    n30: "Transactions, last 30 days",
    n60: "Transactions, last 60 days",
    n90: "Transactions, last 90 days",
    usd90: "USD moved, last 90 days",
    trend: "Activity trend",
    mean_gap: "Usual gap (days)",
    rhythm_ratio: "Silence ÷ usual gap",
  };
  let revCfg = null; // margin and monthly fee, read once from /api/settings
  const traceCache = {};

  function wk(title, lead, body) {
    return `<section class="wk"><h4>${title}</h4>${lead ? `<p class="wk-lead">${lead}</p>` : ""}${body}</section>`;
  }

  function workingHTML(r, t) {
    const w = t.working,
      m = t.measures;
    const feats = Object.keys(w.model);
    const sumC = sum(feats.map((k) => w.model[k].contrib));
    const p = w.sigmoid;
    const bandCut = w.band;
    const rows = feats
      .map((k) => {
        const f = w.model[k];
        const up = f.contrib >= 0;
        return `<tr><td>${esc(FEAT[k] || k)}</td><td>${fx(f.value, 2)}</td><td>${f.z >= 0 ? "+" : "−"}${fx(Math.abs(f.z), 2)}</td>
          <td class="${up ? "up" : "down"}">${up ? "+" : "−"}${fx(Math.abs(f.contrib), 2)}</td></tr>`;
      })
      .join("");

    const risk = wk(
      "1. Churn risk",
      `Silent ${plural(w.days_since_last, "day")} against a usual gap of ${fx(w.gap_used, 1)} days, so the silence is ${fx(w.ratio, 2)} times their rhythm.`,
      `<div class="wk-scroll"><table class="wk-t"><thead><tr><th>Measure</th><th>This customer</th><th>Against typical (+ above, − below)</th><th>Effect on risk</th></tr></thead><tbody>${rows}</tbody></table></div>
       <p class="wk-sum">Effects add up to ${fx(sumC, 2)}. With the model's base value ${fx(w.intercept, 2)}, that gives ${fx(w.logit, 2)}, which converts to a model score of <b>${fx(p, 3)}</b> (0 to 1). It is used to rank customers, so read it as a ranking more than a promise.</p>
       <p class="wk-sum">Customers are ranked by that chance. This one sits ${fx(bandCut.position * 100, 0)}% of the way down the list, and the first ${fx(bandCut.high_below * 100, 0)}% are High, the next ${fx((bandCut.medium_below - bandCut.high_below) * 100, 0)}% Medium. So the band is <b>${esc(m.risk_band)}</b> (${esc(m.signal)} signal).</p>`,
    );

    const vp = w.value_parts;
    const part = (name, o) =>
      `<tr><td>${name}</td><td>${fx(o.pct, 0)}</td><td>× ${o.weight}</td><td>${fx(o.pct * o.weight, 1)}</td></tr>`;
    const value = wk(
      "2. Value score",
      `Each input is turned into a percentile (how this customer ranks against everyone), then weighted.`,
      `<div class="wk-scroll"><table class="wk-t"><thead><tr><th>Input</th><th>Percentile</th><th>Weight</th><th>Points</th></tr></thead><tbody>
        ${part(`Income (USD ${Math.round(t.value.income_usd_pm).toLocaleString("en-GB")} a month)`, vp.income)}
        ${part(`USD moved, last 90 days (${usd(t.value.usd_90d)})`, vp.usd)}
        ${part(`Products held (${t.value.products.length})`, vp.products)}
      </tbody></table></div>
      <p class="wk-sum">Total <b>${w.value_score}</b> out of 100. The high-value line is ${w.value_threshold}, so this customer is <b>${w.value_score >= w.value_threshold ? "high value" : "lower value"}</b>.</p>`,
    );

    const bal = Number(r.balance_usd_est) || 0;
    const nProd = t.value.products.length;
    const annual = Number(r.est_annual_revenue_usd) || 0;
    const margin =
      revCfg && revCfg.margin_pct != null ? Number(revCfg.margin_pct) : null;
    const fee =
      revCfg && revCfg.monthly_fee_usd != null
        ? Number(revCfg.monthly_fee_usd)
        : null;
    const profit = wk(
      "3. Revenue and profit (estimates)",
      `Bank figures are not used here. This is an estimate from the balance and the products held.`,
      margin != null && fee != null
        ? `<table class="wk-t"><tbody>
            <tr><td>Balance, converted to USD</td><td>${usd(bal)}</td></tr>
            <tr><td>Earned on the balance (${fx(margin, 1)}% margin)</td><td>${usd((bal * margin) / 100)}</td></tr>
            <tr><td>Product fees (${nProd} × USD ${fx(fee, 2)} × 12 months)</td><td>${usd(nProd * fee * 12)}</td></tr>
            <tr class="tot"><td>Estimated revenue in a year</td><td>${usd(annual)}</td></tr>
            <tr class="tot"><td>Divided by 12: revenue a month</td><td>${usd(annual / 12)}</td></tr>
          </tbody></table>
          <p class="wk-sum">If they leave, this is the revenue the branch loses in a year. The branch average is ${usd(arpu)} a month.</p>`
        : `<table class="wk-t"><tbody>
            <tr><td>Balance, converted to USD</td><td>${usd(bal)}</td></tr>
            <tr><td>Products held</td><td>${nProd}</td></tr>
            <tr class="tot"><td>Estimated revenue in a year</td><td>${usd(annual)}</td></tr>
            <tr class="tot"><td>Revenue a month</td><td>${usd(annual / 12)}</td></tr>
          </tbody></table>`,
    );

    const atRisk = r.type === "save" || r.type === "warm";
    const when = wk(
      "4. How soon they may leave",
      atRisk
        ? `The model score of ${fx(p, 3)} is turned into a time, assuming they keep drifting at the same rate.`
        : `Not at risk now, so no leaving date is worked out.`,
      atRisk
        ? `<p class="wk-sum">Estimate: about <b>${plural(Number(r.churn_days) || 0, "day")}</b>, which is shown to the RM as <b>${esc(r.churn_window || "")}</b>.</p>`
        : "",
    );

    const gates = t.gates
      .map(
        (g) =>
          `<li><b class="${g.pass ? "ok" : "no"}">${g.pass ? "Pass" : "Fail"}</b> ${esc(g.check)}</li>`,
      )
      .join("");
    const res = t.result;
    const rules = wk(
      "5. Rules and result",
      esc(w.branch),
      `<ul class="wk-gates">${gates}</ul>
       <p class="wk-sum">Result: <b>${esc((T[res.type] || T.leave).label)}</b>, ${esc(res.action)}.${res.blocked_reason ? ` Offer held back: ${esc(res.blocked_reason)}.` : ""}</p>`,
    );

    const tx = t.transactions_90d || [];
    const txBody = tx.length
      ? `<div class="wk-scroll wk-tall"><table class="wk-t"><thead><tr><th>Date</th><th>Type</th><th>USD</th></tr></thead><tbody>${tx
          .map(
            (x) =>
              `<tr><td>${esc(x.date)}</td><td>${esc(x.type)}</td><td>${fx(x.usd, 2)}</td></tr>`,
          )
          .join("")}</tbody></table></div>`
      : `<p class="wk-sum">No transactions in the 90 days before ${esc(t.asof)}.</p>`;
    const raw = `<details class="wk-raw"><summary>Raw transactions, last 90 days (${tx.length})</summary>${txBody}</details>`;

    return `<p class="wk-top">Replay as of ${esc(t.asof)}. Names are never shown here.</p>${risk}${value}${profit}${when}${rules}${raw}`;
  }

  async function loadWorking(r) {
    const box = $("#mWork");
    if (!box) return;
    box.innerHTML = `<p class="wk-lead">Loading the working…</p>`;
    try {
      if (!revCfg) {
        const s = await api("/api/settings").catch(() => ({}));
        revCfg = s.revenue || {};
      }
      if (!(r.masked_id in traceCache)) {
        const d = await api("/api/trace/" + encodeURIComponent(r.masked_id));
        traceCache[r.masked_id] = d.trace || null;
      }
      if (!current || current.masked_id !== r.masked_id) return;
      const t = traceCache[r.masked_id];
      box.innerHTML =
        t && t.working
          ? workingHTML(r, t)
          : `<p class="wk-lead">No working was saved for this customer. Ask the IT Administrator to raise trace_limit in settings.json and re-run pipeline.py.</p>`;
    } catch (e) {
      box.innerHTML = `<p class="wk-lead">Could not load the working. ${esc(e.message)}</p>`;
    }
  }

  function setTab(name) {
    modalEl.querySelectorAll("[data-tab]").forEach((b) => {
      const on = b.dataset.tab === name;
      b.classList.toggle("on", on);
      b.setAttribute("aria-selected", on ? "true" : "false");
    });
    modalEl.querySelector(".modal").classList.toggle("wide", name === "work");
    $("#mSum").hidden = name !== "sum";
    $("#mWork").hidden = name !== "work";
    $("#mBody").scrollTop = 0;
    if (name === "work" && current) loadWorking(current);
  }

  let modalEl = null;
  function closeModal() {
    if (!modalEl || modalEl.hidden) return;
    modalEl.hidden = true;
    document.body.classList.remove("modal-open");
    const b = $("#moreBtn");
    if (b) b.focus();
  }
  function openModal() {
    if (!current) return;
    if (!modalEl) {
      modalEl = document.createElement("div");
      modalEl.className = "modal-scrim";
      modalEl.hidden = true;
      modalEl.innerHTML = `<section class="modal" role="dialog" aria-modal="true" aria-labelledby="mTitle">
        <header class="modal-h"><h2 id="mTitle"></h2><span id="mChip"></span>
          <button class="modal-x" id="mClose" type="button" aria-label="Close"><i class="ri-close-line"></i></button></header>
        <nav class="modal-tabs" role="tablist">
          <button type="button" class="on" role="tab" aria-selected="true" data-tab="sum">Summary</button>
          <button type="button" role="tab" aria-selected="false" data-tab="work"><i class="ri-calculator-line"></i>How we got here</button>
        </nav>
        <div class="modal-b" id="mBody"><div id="mSum"></div><div id="mWork" hidden></div></div></section>`;
      document.body.appendChild(modalEl);
      modalEl.addEventListener("click", (e) => {
        if (e.target === modalEl || e.target.closest("#mClose"))
          return closeModal();
        const tab = e.target.closest("[data-tab]");
        if (tab) setTab(tab.dataset.tab);
      });
    }
    const t = T[current.type] || T.leave;
    $("#mTitle").textContent = current.masked_id;
    $("#mChip").innerHTML =
      `<span class="chip ${esc(current.type)}"><i class="${t.icon}"></i>${t.label}</span>`;
    $("#mSum").innerHTML = detailsHTML(current);
    $("#mWork").innerHTML = "";
    setTab("sum");
    modalEl.hidden = false;
    document.body.classList.add("modal-open");
    $("#mClose").focus();
  }
  document.addEventListener("click", (e) => {
    if (e.target.closest("#moreBtn")) openModal();
  });

  // Dropdown arrow flips while the list is open (same approach as admin.js)
  const setOpen = (sel, on) => sel && sel.classList.toggle("open", on);
  document.addEventListener("click", (e) => {
    const sel = e.target.closest(".sel");
    if (sel && e.button === 0) setOpen(sel, !sel.classList.contains("open"));
  });
  ["change", "focusout"].forEach((ev) =>
    document.addEventListener(ev, (e) =>
      setOpen(e.target.closest && e.target.closest(".sel"), false),
    ),
  );
  document.addEventListener("keydown", (e) => {
    const sel = e.target.closest && e.target.closest(".sel");
    if (sel && (e.key === "Escape" || e.key === "Tab")) setOpen(sel, false);
  });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") closeModal();
  });

  function openCustomer(id) {
    if (modalEl) modalEl.hidden = true;
    document.body.classList.remove("modal-open");
    current = rows.find((r) => r.masked_id === id);
    if (!current) return toast("That customer is not in your branch");
    show("calls");
    renderList();
    abAbout();
    const r = current;
    const t = T[r.type] || T.leave;
    const offer =
      r.product_suggestion && r.product_suggestion !== "None"
        ? r.product_suggestion
        : "";
    const pm = Number(r.revenue_pm_usd) || 0;
    const products = String(r.products || "")
      .split("|")
      .map((x) => x.trim())
      .filter(Boolean);
    const at = r.type === "save" || r.type === "warm";

    $("#detail").innerHTML = `
      <div class="card-h">
        <h2>${esc(r.masked_id)}</h2>
        <span class="chip ${esc(r.type)}"><i class="${t.icon}"></i>${t.label}</span>
      </div>
      <p class="hint">${esc(r.segment)} · banks in ${esc(r.native_currency || "USD")}</p>

      <div class="todo"><i class="${t.icon2}"></i><div><small>What to do</small><b>${esc(r.action || t.act)}</b></div></div>

      ${
        r.type === "leave"
          ? ""
          : `<p class="sec"><i class="ri-chat-quote-line"></i>What to say</p>
      <div class="script">${esc(script(r, offer))}</div>
      <div class="btns"><button class="btn ghost neu neu-pill neu-glass" id="copyBtn" type="button"><i class="ri-file-copy-line"></i>Copy wording</button></div>`
      }

      <div class="btns two">
        <button class="btn ghost neu neu-pill neu-glass" id="contactBtn" type="button"><i class="ri-eye-line"></i>Show contact</button>
        <button class="btn ghost neu neu-pill neu-glass" id="moreBtn" type="button"><i class="ri-information-line"></i>More details</button>
      </div>
      <div class="contact" id="contact"></div>

      <div class="foot"><i class="ri-bookmark-line"></i>After the call</div>
      <div class="pair">
        <input class="field" id="fdate" type="date" min="${today()}" value="${today()}" aria-label="Follow-up date">
        <span class="sel"><select class="field" id="outcome" aria-label="Outcome">
          ${Object.entries(OUTCOMES)
            .map(([k, o]) => `<option value="${k}">${esc(o.label)}</option>`)
            .join("")}
        </select><i class="ri-arrow-down-s-line" aria-hidden="true"></i></span>
      </div>
      <span class="sel" id="whyWrap" hidden><select class="field" id="lostWhy" aria-label="Why are they leaving">
        <option value="">Why are they leaving?</option>
        ${LOST_WHY.map((w) => `<option value="${esc(w)}">${esc(w)}</option>`).join("")}
      </select><i class="ri-arrow-down-s-line" aria-hidden="true"></i></span>
      <button class="btn btn-ghost" id="fbOpen" type="button"><i class="ri-chat-quote-line"></i>Log what they said</button>
      <textarea class="field" id="fnote" rows="1" maxlength="200" placeholder="A short note (optional)"></textarea>
      <button class="btn go" id="saveBtn" type="button"><i class="ri-check-line"></i>Save</button>`;
  }

  // ========== 5.0 Follow-ups ==========
  async function loadFollowups() {
    const d = await api("/api/rm/followups");
    const due = d.rows.filter((r) => r.due).length;
    const badge = $("#fuCount");
    badge.textContent = due;
    badge.hidden = due === 0;
    const fuList = d.rows.slice(0, limit);
    $("#fuShown").textContent = `${d.rows.length} booked, ${due} due${d.rows.length > limit ? `, showing ${limit} a day` : ""}`;
    $("#fuRows").innerHTML = fuList.length
      ? fuList
          .map((r) => {
            const t = T[r.type] || T.leave;
            return `<button class="row" data-id="${esc(r.masked_id)}">
            <div class="who"><b>${esc(r.masked_id)}</b><span>${esc(r.segment)} · ${esc(r.reason)}</span></div>
            <div><span class="chip ${esc(r.type)}"><i class="${t.icon}"></i>${r.due ? "Due " : ""}${esc(r.follow_up_date)}</span></div>
          </button>`;
          })
          .join("")
      : `<p class="empty" style="padding:30px 0">No follow-ups booked for your branch.</p>`;
  }

  // ========== 5.3 Feedback: what customers told the RMs ==========
  let fbRows = [],
    fbF = "all";
  const fbWhen = (s) => String(s || "").slice(0, 10);
  const fbMeta = (r) =>
    [
      r.competitor && `<span class="fbchip comp">${esc(r.competitor)}</span>`,
      r.influencer &&
        `<span class="fbchip inf"><i class="ri-team-line"></i>${esc(r.influencer)}</span>`,
      ...r.tags.map((t) => `<span class="fbchip">${esc(t)}</span>`),
    ]
      .filter(Boolean)
      .join("");

  function renderFeedback() {
    const key = (r) => r.competitor || "";
    const comps = [...new Set(fbRows.map(key).filter(Boolean))];
    const filters = [["all", "All"], ...comps.map((c) => [c, c])];
    $("#fbFilters").innerHTML = filters
      .map(
        ([k, label]) =>
          `<button type="button" class="af ${fbF === k ? "on" : ""}" data-fbf="${esc(k)}">${esc(label)} (${k === "all" ? fbRows.length : fbRows.filter((r) => key(r) === k).length})</button>`,
      )
      .join("");
    const list = fbRows.filter((r) => fbF === "all" || key(r) === fbF);
    $("#fbShown").textContent = `${list.length} logged`;
    $("#fbRows").innerHTML = list.length
      ? list
          .map(
            (r) => `<button class="row fbrow" data-id="${esc(r.masked_id)}">
            <div class="who"><b>${esc(r.masked_id)}</b><span>${esc(r.segment)} · ${esc(fbWhen(r.created_at))} · ${esc(r.staff)}</span>
              <div class="fbchips">${fbMeta(r)}</div>
              ${r.note ? `<p class="fbnote">${esc(r.note)}</p>` : ""}
            </div>
          </button>`,
          )
          .join("")
      : `<p class="empty" style="padding:30px 0">Nothing logged yet. Open a customer from Calls and tap "Log what they said".</p>`;
  }

  async function loadFeedback() {
    const d = await api("/api/rm/feedback");
    fbRows = d.rows;
    renderFeedback();
  }

  // A small card over the page: tap chips, add a line, save. Competitor and influencer pick one, topics pick several
  const fbChips = (group, list, multi) =>
    list
      .map(
        (v) =>
          `<button type="button" class="af" data-fbg="${group}" data-multi="${multi ? 1 : 0}" data-v="${esc(v)}">${esc(v)}</button>`,
      )
      .join("");

  function openFeedback() {
    if (!current) return;
    closeFeedback();
    const box = document.createElement("div");
    box.className = "fbm";
    box.id = "fbm";
    box.innerHTML = `<div class="fbm-card" role="dialog" aria-label="Log what the customer said">
      <div class="fbm-h"><b>What did ${esc(current.masked_id)} say?</b>
        <button type="button" id="fbClose" aria-label="Close"><i class="ri-close-line"></i></button></div>
      <p class="fbm-l">Found an alternative bank that offers it better?</p><div class="alerts" id="fbComp">${fbChips("comp", FB_COMP, false)}</div>
      <p class="fbm-l">Who influenced them</p><div class="alerts" id="fbInf">${fbChips("inf", FB_INF, false)}</div>
      <p class="fbm-l">Topics</p><div class="alerts" id="fbTag">${fbChips("tag", FB_TAG, true)}</div>
      <textarea class="field" id="fbText" rows="2" maxlength="300" placeholder="In their words (optional)"></textarea>
      <button class="btn go" id="fbSave" type="button"><i class="ri-check-line"></i>Save feedback</button>
    </div>`;
    document.body.appendChild(box);
  }
  const closeFeedback = () => {
    const b = $("#fbm");
    if (b) b.remove();
  };
  const fbPicked = (group) =>
    [...document.querySelectorAll(`#fbm [data-fbg="${group}"].on`)].map(
      (b) => b.dataset.v,
    );

  document.addEventListener("click", async (e) => {
    if (e.target.closest("#fbOpen")) return openFeedback();
    if (e.target.closest("#fbClose") || e.target.id === "fbm")
      return closeFeedback();
    const fbf = e.target.closest("[data-fbf]");
    if (fbf) {
      fbF = fbf.dataset.fbf;
      return renderFeedback();
    }
    const chip = e.target.closest("#fbm [data-fbg]");
    if (chip) {
      const on = !chip.classList.contains("on");
      if (chip.dataset.multi !== "1")
        document
          .querySelectorAll(`#fbm [data-fbg="${chip.dataset.fbg}"]`)
          .forEach((b) => b.classList.remove("on"));
      return chip.classList.toggle("on", on);
    }
    if (e.target.closest("#fbSave") && current) {
      const comp = fbPicked("comp")[0] || "",
        inf = fbPicked("inf")[0] || "",
        tags = fbPicked("tag"),
        note = $("#fbText").value.trim();
      if (!comp && !inf && !tags.length && !note)
        return toast("Pick something, or type a line");
      try {
        await api("/api/rm/feedback", {
          masked_id: current.masked_id,
          competitor: comp,
          influencer: inf,
          tags,
          note,
        });
        closeFeedback();
        toast("Feedback saved");
        if (!$("#v-feedback").hidden) loadFeedback().catch(() => {});
      } catch (err) {
        toast(err.message);
      }
    }
  });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") closeFeedback();
  });

  // ========== 5.5 Accounts: ID checks and account problems ==========
  function renderAccounts() {
    const flagged = rows.filter((r) => accIssues(r).length);
    const n = (k) =>
      flagged.filter((r) => k === "all" || accIssues(r).includes(k)).length;
    $("#acFilters").innerHTML = ACC.map(
      ([k, label]) =>
        `<button type="button" class="af ${accF === k ? "on" : ""}" data-acc="${k}">${label} (${n(k)})</button>`,
    ).join("");
    const list = flagged.filter(
      (r) => accF === "all" || accIssues(r).includes(accF),
    );
    const accAll = list.length;
    list.length = Math.min(list.length, limit);
    $("#acShown").textContent = `${accAll} of ${flagged.length} flagged${accAll > limit ? `, first ${limit} today` : ""}`;
    const badge = $("#acCount");
    badge.textContent = flagged.length;
    badge.hidden = flagged.length === 0;
    $("#acRows").innerHTML = list.length
      ? list
          .map((r) => {
            const t = T[r.type] || T.leave;
            return `<button class="row" data-id="${esc(r.masked_id)}">
            <div class="who"><b>${esc(r.masked_id)}</b><span>${esc(r.segment)} · ${esc(r.blocked_reason)}</span></div>
            <div><span class="chip ${esc(r.type)}"><i class="${t.icon}"></i>${t.label}</span></div>
          </button>`;
          })
          .join("")
      : `<p class="empty" style="padding:30px 0">No accounts need attention here.</p>`;
  }

  // ========== 6.0 My numbers ==========
  async function loadNumbers() {
    const d = await api("/api/rm/numbers");
    $("#numFrom").textContent = `Week from ${d.week_from}`;
    $("#numTiles").innerHTML = [
      ["ri-phone-line", d.calls_logged, "Calls logged"],
      ["ri-checkbox-circle-line", d.saved, "Customers saved"],
      [
        "ri-money-dollar-circle-line",
        `USD ${d.revenue_kept_usd_est.toLocaleString("en-GB")}`,
        "Revenue kept (estimate)",
      ],
      ["ri-speed-line", d.calls_per_day, "Calls per day"],
      [
        "ri-percent-line",
        d.save_rate_pct == null ? "-" : `${d.save_rate_pct}%`,
        "Save rate (saved of saved + lost)",
      ],
      ["ri-customer-service-2-line", d.complaints, "Complaints raised"],
    ]
      .map(
        ([icon, n, label]) =>
          `<div class="tile"><span class="ic"><i class="${icon}"></i></span><b>${n}</b><span>${label}</span></div>`,
      )
      .join("");
    const reasons = Object.entries(d.lost_reasons || {}).sort(
      (a, b) => b[1] - a[1],
    );
    const top = reasons.length ? reasons[0][1] : 1;
    $("#numLost").textContent = d.lost
      ? plural(d.lost, "customer") + " lost"
      : "";
    $("#numReasons").innerHTML = reasons.length
      ? reasons
          .map(
            ([w, c]) =>
              `<div class="bar"><span>${esc(w)}</span><i style="width:${Math.round((100 * c) / top)}%"></i><b>${c}</b></div>`,
          )
          .join("")
      : `<p class="empty" style="padding:14px 0">Nobody lost this week.</p>`;
  }

  // ========== 6.0 Campaign calls: approved campaigns, Save now customers in this branch ==========
  const CT_OUTCOMES = [
    "Reached, agreed to stay",
    "Reached, not interested",
    "Not reached",
  ];
  async function loadCampaignTasks() {
    const d = await api("/api/rm/campaign-tasks");
    ctData = d.rows;
    const open = d.rows.filter((r) => r.status === "open").length;
    const badge = $("#ctCount");
    badge.textContent = open;
    badge.hidden = open === 0;
    const ctList = d.rows.slice(0, limit);
    $("#ctShown").textContent = `${open} open, ${d.rows.length - open} done${d.rows.length > limit ? `, showing ${limit} a day` : ""}`;
    $("#ctRows").innerHTML = ctList.length
      ? ctList
          .map(
            (r) => `
          <div class="ct">
            <div class="ct-top" data-ct-open="${r.id}" title="Open customer"><b>${esc(r.masked_id)}</b><span class="chip grow">${esc(r.campaign)}</span><span class="ct-act">${esc(r.action)}</span></div>
            <p class="ct-script">${esc(r.script)}</p>
            ${
              r.status === "open"
                ? `<div class="btns">${CT_OUTCOMES.map((o, i) => `<button class="btn ${i === 0 ? "go" : "ghost"}" type="button" data-ct-done="${r.id}" data-outcome="${esc(o)}">${esc(o)}</button>`).join("")}</div>`
                : `<p class="ct-done"><i class="ri-check-line"></i> Done: ${esc(r.outcome)}</p>`
            }
          </div>`,
          )
          .join("")
      : `<p class="empty">No approved campaign calls in your branch.</p>`;
  }
  async function markCampaignTask(id, outcome) {
    const res = await fetch(`/api/rm/campaign-tasks/${id}/done`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ outcome }),
    });
    const j = await res.json().catch(() => ({}));
    if (!res.ok) return toast(j.error || "Could not save");
    toast("Saved");
    ctClose();
    loadCampaignTasks();
  }

  // Side panel for one campaign customer: text them (or call), then record the outcome
  let ctData = [];
  let ctPanel = null;
  function ctClose() {
    if (ctPanel) ctPanel.hidden = true;
  }
  function ctOpen(id) {
    const r = ctData.find((x) => String(x.id) === String(id));
    if (!r) return;
    if (!ctPanel) {
      ctPanel = document.createElement("aside");
      ctPanel.className = "ct-drawer";
      document.body.appendChild(ctPanel);
    }
    ctPanel.dataset.mid = r.masked_id;
    ctPanel.innerHTML = `
      <div class="ct-dh"><h2>${esc(r.masked_id)}</h2><span class="chip grow">${esc(r.campaign)}</span>
        <button class="modal-x" type="button" data-ct-close aria-label="Close"><i class="ri-close-line"></i></button></div>
      <p class="hint">Reach them the way they prefer. A text is often easier than a call.</p>
      <p class="sec"><i class="ri-chat-quote-line"></i>What to say</p>
      <textarea class="field" id="ctMsg" rows="5" maxlength="400">${esc(r.script)}</textarea>
      <div class="btns two">
        <button class="btn ghost" type="button" data-ct-copy><i class="ri-file-copy-line"></i>Copy wording</button>
        <button class="btn ghost" type="button" data-ct-reveal><i class="ri-eye-line"></i>Show contact</button>
      </div>
      <div class="contact" id="ctContact"></div>
      ${
        r.status === "open"
          ? `<div class="foot"><i class="ri-bookmark-line"></i>How did it go?</div>
             <div class="btns">${CT_OUTCOMES.map((o, i) => `<button class="btn ${i === 0 ? "go" : "ghost"}" type="button" data-ct-done="${r.id}" data-outcome="${esc(o)}">${esc(o)}</button>`).join("")}</div>`
          : `<p class="ct-done"><i class="ri-check-line"></i> Done: ${esc(r.outcome)}</p>`
      }`;
    ctPanel.hidden = false;
  }
  async function ctReveal() {
    try {
      const c = await api("/api/rm/reveal", { masked_id: ctPanel.dataset.mid });
      const tel = String(c.mobile_number || "").replace(/[^\d+]/g, "");
      const msg = encodeURIComponent($("#ctMsg").value);
      $("#ctContact").innerHTML =
        `<div class="contact-card"><b>${esc(c.legal_name)}</b><br>${esc(c.mobile_number)}</div>
         <div class="btns two"><a class="btn go" href="sms:${tel}?body=${msg}"><i class="ri-message-3-line"></i>Open in Messages</a>
         <a class="btn ghost" href="tel:${tel}"><i class="ri-phone-line"></i>Call</a></div>
         <p class="hint">Shown and recorded in the audit log.</p>`;
    } catch (err) {
      toast(err.message);
    }
  }

  // ========== 8.0 Reports: this branch's activity, CSV or printable page ==========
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

  // ========== 6.5 Today tabs: one place for calls, account issues and my numbers ==========
  function syncTodayTabs() {
    const bar = document.getElementById("todayTabs");
    if (!bar) return;
    const on = document.querySelector("#nav a.on");
    const view = on ? on.dataset.v : "";
    bar.hidden = !["calls", "accounts", "numbers"].includes(view);
    bar.querySelectorAll("[data-tab]").forEach((b) => b.classList.toggle("on", b.dataset.tab === view));
    const ac = document.getElementById("acCount"), tac = document.getElementById("tabAcCount");
    if (tac && ac) tac.textContent = ac.hidden ? "" : ac.textContent;
  }
  document.addEventListener("click", () => setTimeout(syncTodayTabs, 0));
  document.addEventListener("DOMContentLoaded", syncTodayTabs);

  // ========== 6.8 What customers are saying: charts from this branch's feedback ==========
  async function loadVoiceCharts() {
    const box = document.getElementById("voiceCharts");
    if (!box) return;
    try {
      const d = await api("/api/rm/voice");
      box.innerHTML = `<p class="vc-total">${d.total} conversations logged in this branch.</p>
        <div class="vc-grid">
          <div class="vc-card">${d.charts.trend}</div>
          <div class="vc-card">${d.charts.influencer}</div>
          <div class="vc-card">${d.charts.tags}</div>
        </div>`;
    } catch (e) {
      box.innerHTML = `<p class="hint">Could not load the charts.</p>`;
    }
  }
  document.addEventListener("click", (e) => {
    if (e.target.closest && e.target.closest('[data-v="feedback"]')) setTimeout(loadVoiceCharts, 50);
  });

  // ========== 6.9 Feedback charts: view in a modal, print the ones you pick ==========
  const VOICE_CHARTS = [["trend", "Conversations over time"], ["influencer", "Who advised the customer"], ["tags", "What customers raised"]];
  async function openVoiceModal() {
    let m = document.getElementById("voiceModal");
    if (!m) {
      m = document.createElement("div");
      m.id = "voiceModal";
      m.className = "vm-scrim";
      m.hidden = true;
      m.innerHTML = '<div class="vm-sheet" role="dialog" aria-modal="true" aria-label="Feedback charts"></div>';
      m.addEventListener("click", (e) => {
        if (e.target === m || e.target.closest("[data-vm-close]")) m.hidden = true;
        if (e.target.closest("[data-vm-print]")) {
          const picks = [...m.querySelectorAll(".vm-pick:checked")].map((x) => x.value);
          if (!picks.length) return toast("Pick at least one chart");
          window.open(`/api/rm/voice/report?charts=${picks.join(",")}`, "_blank");
        }
      });
      document.addEventListener("keydown", (e) => { if (e.key === "Escape") m.hidden = true; });
      document.body.appendChild(m);
    }
    m.hidden = false;
    const sheet = m.querySelector(".vm-sheet");
    sheet.innerHTML = '<p class="hint">Loading…</p>';
    try {
      const d = await api("/api/rm/voice");
      sheet.innerHTML = `
        <div class="vm-head"><b style="font-weight:400">Feedback charts</b>
          <button class="btn btn-ghost" type="button" data-vm-close>Close</button></div>
        <p class="hint">${d.total} conversations logged in this branch. Tick the charts you want in the printed report.</p>
        <div class="vm-picks">${VOICE_CHARTS.map(([k, l]) =>
          `<label><input type="checkbox" class="vm-pick" value="${k}" checked> ${l}</label>`).join("")}</div>
        <div class="vm-grid">${VOICE_CHARTS.map(([k]) => `<div class="vm-card">${d.charts[k]}</div>`).join("")}</div>
        <div class="btns"><button class="btn" type="button" data-vm-print>Print selected charts (save as PDF)</button></div>`;
    } catch (e) {
      sheet.innerHTML = '<p class="hint">Could not load the charts.</p>';
    }
  }
  document.addEventListener("click", (e) => {
    if (e.target.closest("[data-voice-open]")) openVoiceModal();
  });

  // ========== 7.0 Clicks ==========
  document.addEventListener("click", async (e) => {
    const sec = e.target.closest("#nav [data-v]");
    if (sec) return show(sec.dataset.v);

    const cto = e.target.closest("[data-ct-open]");
    if (cto) return ctOpen(cto.dataset.ctOpen);
    if (e.target.closest("[data-ct-close]")) return ctClose();
    if (e.target.closest("[data-ct-copy]")) {
      await navigator.clipboard.writeText($("#ctMsg").value);
      return toast("Wording copied");
    }
    if (e.target.closest("[data-ct-reveal]")) return ctReveal();

    const tab = e.target.closest("[data-tab]");
    if (tab) return document.querySelector('#nav a[data-v="' + tab.dataset.tab + '"]').click();
    if (e.target.closest("[data-open-numbers]")) return document.querySelector('#nav a[data-v="numbers"]').click();
    if (e.target.closest("[data-back-today]")) return document.querySelector('#nav a[data-v="calls"]').click();
    const ct = e.target.closest("[data-ct-done]");
    if (ct) return markCampaignTask(ct.dataset.ctDone, ct.dataset.outcome);

    const ac = e.target.closest("[data-acc]");
    if (ac) {
      accF = ac.dataset.acc;
      return renderAccounts();
    }

    const af = e.target.closest("[data-alert]");
    if (af) {
      alertF = af.dataset.alert;
      renderAlerts();
      return renderList();
    }

    const f = e.target.closest("[data-filter]");
    if (f) {
      filter = f.dataset.filter;
      renderTiles();
      return renderList();
    }

    const item = e.target.closest("[data-id]");
    if (item) return openCustomer(item.dataset.id);

    if (e.target.closest("#contactBtn") && current) {
      try {
        const c = await api("/api/rm/reveal", { masked_id: current.masked_id });
        $("#contact").innerHTML =
          `<div class="contact-card"><b>${esc(c.legal_name)}</b><br>${esc(c.mobile_number)}</div>
          <p class="hint">Shown and recorded in the audit log.</p>`;
      } catch (err) {
        toast(err.message);
      }
      return;
    }

    if (e.target.closest("#copyBtn") && current) {
      await navigator.clipboard.writeText(
        document.querySelector(".script").textContent.trim(),
      );
      return toast("Wording copied");
    }

    if (e.target.closest("#saveBtn") && current) {
      const o = OUTCOMES[$("#outcome").value];
      const fdate = $("#fdate").value;
      if (o.date && (!fdate || fdate < today()))
        return toast("Pick a follow-up date from today onwards");
      const why = o.why ? $("#lostWhy").value : "";
      if (o.why && !why) return toast("Choose why they are leaving");
      if (o.needNote && !$("#fnote").value.trim())
        return toast("Describe the complaint in the note");
      if (why === "Other" && !$("#fnote").value.trim())
        return toast("Type what happened in the note");
      try {
        await api("/api/action", {
          masked_id: current.masked_id,
          status: o.status,
          reason: o.reason,
          note: $("#fnote").value.trim(),
          follow_up_date: o.date ? fdate : "",
          lost_reason: why,
        });
        saved +=
          o.status === "resolved" && o.reason.startsWith("Customer confirmed")
            ? 1
            : 0;
        logged += 1;
        toast(`Saved: ${o.label}`);
        current = null;
        abAbout();
        $("#detail").innerHTML =
          `<p class="empty">Choose a customer to see the call.</p>`;
        await loadQueue();
      } catch (err) {
        toast(err.message);
      }
    }
  });

  // Show the "why are they leaving" choice only for Lost
  document.addEventListener("change", (e) => {
    if (e.target.id !== "outcome") return;
    const o = OUTCOMES[e.target.value];
    $("#whyWrap").hidden = !(o && o.why);
    $("#fnote").placeholder =
      o && o.needNote
        ? "Describe the complaint (required)"
        : "A short note (optional)";
  });

  // Search as you type
  $("#q").addEventListener("input", (e) => {
    query = e.target.value.trim().toLowerCase();
    renderList();
  });

  // ========== 8.0 Theme (same switch and memory as the other pages) ==========
  const root = document.documentElement;
  const setTheme = (th) => {
    root.dataset.theme = th;
    $("#theme i").className = th === "dark" ? "ri-sun-line" : "ri-moon-line";
  };
  try {
    setTheme(localStorage.getItem("c404-theme") || "light");
  } catch {
    setTheme("light");
  }
  $("#theme").addEventListener("click", () => {
    const th = root.dataset.theme === "dark" ? "light" : "dark";
    setTheme(th);
    try {
      localStorage.setItem("c404-theme", th);
    } catch {}
  });

  // ========== 10.0 Abby: read-only help, and speech bubbles built from this RM's own numbers ==========
  const ab = {
    box: $("#aiMsgs"),
    chips: $("#aiChips"),
    input: $("#aiIn"),
    send: $("#aiSend"),
    busy: false,
    started: false,
  };
  const AB_START = [
    { label: "Who to call first?", text: "who should i call first?" },
    { label: "Quiet 90+ days", text: "how many are quiet 90 days or more?" },
    { label: "Follow-ups due", text: "follow-ups due" },
    { label: "Summary", text: "give me a summary" },
  ];

  const AB_CUST = [
    { label: "Why on the list?", text: "why is this customer on the list?" },
    {
      label: "How was the score worked out?",
      text: "show me how the score was calculated",
    },
    {
      label: "When was the model trained?",
      text: "when was the model trained and tested?",
    },
    { label: "Revenue", text: "what is their revenue and what would we lose?" },
  ];

  // Text from the server: escape first, then turn **bold** and "- " lines into markup
  const fmt = (text) => {
    const bold = (s) => esc(s).replace(/\*\*(.+?)\*\*/g, "<b>$1</b>");
    let out = "",
      list = [];
    const flush = () => {
      if (list.length)
        out +=
          "<ul>" + list.map((l) => `<li>${bold(l)}</li>`).join("") + "</ul>";
      list = [];
    };
    String(text)
      .split("\n")
      .forEach((line) => {
        if (line.startsWith("- ")) list.push(line.slice(2));
        else {
          flush();
          if (line.trim()) out += `<p>${bold(line)}</p>`;
        }
      });
    flush();
    return out;
  };

  const abAdd = (cls, html) => {
    const d = document.createElement("div");
    d.className = cls;
    d.innerHTML = html;
    ab.box.appendChild(d);
    ab.box.scrollTop = ab.box.scrollHeight;
    return d;
  };
  const abChips = (items = []) => {
    ab.chips.innerHTML = items
      .map(
        (c) =>
          `<button class="ai-chip" type="button" data-say="${esc(c.text)}">${esc(c.label)}</button>`,
      )
      .join("");
  };
  function abReset() {
    ab.box.innerHTML = "";
    abAdd(
      "ai-m a",
      fmt(
        "Hi, I'm **Abby**. I can tell you who to call first, how many customers are quiet, and what is due. I only read your own share of the branch, and I change nothing.",
      ),
    );
    abChips(current ? AB_CUST : AB_START);
  }
  // Tells Abby which customer is open on the page, so questions go to that customer
  function abAbout() {
    const el = $("#aiAbout");
    el.hidden = !current;
    el.innerHTML = current ? `Looking at <b>${esc(current.masked_id)}</b>` : "";
    if (ab.started && !ab.busy) abChips(current ? AB_CUST : AB_START);
  }
  async function abAsk(text) {
    text = String(text || "").trim();
    if (!text || ab.busy) return;
    ab.busy = true;
    ab.send.disabled = true;
    ab.input.value = "";
    abAdd("ai-m u", `<p>${esc(text)}</p>`);
    abChips();
    const wait = abAdd(
      "ai-m a ai-typing",
      "<span></span><span></span><span></span>",
    );
    // A short pause so the answer does not look like a glitch. Kept brief: the RM is on a call
    const started = Date.now();
    let r = null;
    let failure = null;
    try {
      r = await api("/api/rm/assistant", {
        text,
        customer: current ? current.masked_id : "",
      });
    } catch (err) {
      failure = err;
    }
    const left = 800 - (Date.now() - started);
    if (left > 0) await new Promise((res) => setTimeout(res, left));
    wait.remove();
    if (failure) {
      abAdd("ai-m a err", `<p>${esc(failure.message)}</p>`);
    } else {
      abAdd("ai-m a", fmt(r.reply));
      abChips(r.chips);
    }
    ab.busy = false;
    ab.send.disabled = false;
    ab.input.focus();
  }
  function abOpen(on) {
    abAbout();
    const fab = $("#aiFab");
    $("#aiPanel").hidden = !on;
    if (on) {
      bubbleOff();
    }
    fab.classList.toggle("open", on);
    fab.setAttribute("aria-expanded", String(on));
    fab.setAttribute("aria-label", on ? "Close Abby" : "Open Abby");
    fab.querySelector("i").className = on
      ? "ri-close-line"
      : "ri-sparkling-2-fill";
    if (on) {
      if (!ab.started) {
        abReset();
        ab.started = true;
      }
      ab.input.focus();
    }
  }

  $("#aiFab").addEventListener("click", () => abOpen($("#aiPanel").hidden));
  $("#aiClose").addEventListener("click", () => abOpen(false));
  $("#aiClear").addEventListener("click", abReset);
  $("#aiSend").addEventListener("click", () => abAsk(ab.input.value));
  ab.input.addEventListener("input", () => {
    ab.input.style.height = "auto";
    ab.input.style.height = Math.min(ab.input.scrollHeight, 90) + "px";
  });
  ab.input.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey && !e.isComposing) {
      e.preventDefault();
      abAsk(ab.input.value);
    }
  });
  ab.chips.addEventListener("click", (e) => {
    const b = e.target.closest("[data-say]");
    if (b) abAsk(b.dataset.say);
  });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && !$("#aiPanel").hidden) abOpen(false);
  });

  // ---- speech bubbles: one tip at a time. 6 seconds on, 6 seconds off, then the next tip ----
  const TIP_MS = 6000;
  const dock = document.querySelector(".ai-dock");
  const bub = {
    box: $("#aiBubble"),
    dots: $("#aiDots"),
    text: $("#aiBubbleT span"),
    key: "",
    act: null,
    timer: null,
    offT: null,
    tips: [],
    i: 0,
  };
  // Same pop in and pop out as the admin page, so the bubble and its trail animate the same way
  function bubbleOn() {
    clearTimeout(bub.offT);
    [bub.box, bub.dots].forEach((p) => {
      p.classList.remove("out", "pop");
      p.hidden = false;
    });
    void bub.box.offsetWidth; // restart the animations
    [bub.box, bub.dots].forEach((p) => p.classList.add("pop"));
    dock.classList.add("talk");
    setTimeout(() => dock.classList.remove("talk"), 600);
  }
  function bubbleOff() {
    if (bub.box.hidden) return;
    [bub.box, bub.dots].forEach((p) => {
      p.classList.remove("pop");
      p.classList.add("out");
    });
    clearTimeout(bub.offT);
    bub.offT = setTimeout(
      () => [bub.box, bub.dots].forEach((p) => (p.hidden = true)),
      230,
    );
  }
  // Tips for this RM, in order. The numbers are the same ones the list shows
  function tipsFor(due, quiet90, greeted) {
    const first = (me.name || "").split(" ")[0];
    const t = [];
    if (due > 0)
      t.push({
        key: "due",
        text: `You have ${plural(due, "follow-up")} due today.`,
        act: () => show("followups"),
      });
    if (quiet90 > 0)
      t.push({
        key: "q90",
        text: `${plural(quiet90, "customer")} ${quiet90 === 1 ? "has" : "have"} been silent 90 days or more.`,
        act: () => {
          alertF = "90";
          renderAlerts();
          show("calls");
          renderList();
        },
      });
    if (!greeted)
      t.push({
        key: "hi",
        text: `Hi ${first}, I'm Abby. Ask me who to call first.`,
        act: () => abOpen(true),
      });
    return t;
  }
  // Show the next tip for 6 seconds, hide it for 6 seconds, then the one after.
  // While the chat is open no tip shows, but the rotation keeps going
  function runTips() {
    clearTimeout(bub.timer);
    if (!bub.tips.length) return bubbleOff();
    const tip = bub.tips[bub.i % bub.tips.length];
    bub.i++;
    if (!$("#aiPanel").hidden) {
      bubbleOff();
      bub.timer = setTimeout(runTips, TIP_MS);
      return;
    }
    bub.key = tip.key;
    bub.act = tip.act;
    bub.text.textContent = tip.text;
    bubbleOn();
    if (tip.key === "hi") {
      try {
        sessionStorage.setItem("c404-rm-greeted", "1");
      } catch {}
      bub.tips = bub.tips.filter((x) => x.key !== "hi"); // the greeting is once per session
    }
    bub.timer = setTimeout(() => {
      bubbleOff();
      bub.timer = setTimeout(runTips, TIP_MS);
    }, TIP_MS);
  }
  // Clicking the text opens the view the tip is about. The rotation then waits, as after any tip
  $("#aiBubbleT").addEventListener("click", () => {
    const act = bub.act;
    clearTimeout(bub.timer);
    bubbleOff();
    bub.timer = setTimeout(runTips, TIP_MS);
    if (act) act();
  });

  async function startAbby() {
    // Tell the RM whether the local model is running, so they know why Abby may be brief
    api("/api/rm/assistant/status")
      .then((st) => {
        if (!st.running)
          $("#aiStatus").textContent =
            "The local model is not running. Start Ollama to chat freely. Until then I answer the questions I know.";
        else if (!st.has_model)
          $("#aiStatus").textContent =
            `The model "${st.model}" is not installed. Check local_model in settings.json.`;
      })
      .catch(() => {});
    const d = await api("/api/rm/followups").catch(() => ({ rows: [] }));
    const due = d.rows.filter((r) => r.due).length;
    let greeted = false;
    try {
      greeted = sessionStorage.getItem("c404-rm-greeted") === "1";
    } catch {}
    bub.tips = tipsFor(due, counts.a90 || 0, greeted);
    bub.timer = setTimeout(runTips, 1000); // let the page settle first
  }

  // ========== 9.0 Only a relationship manager may open this page ==========
  (async () => {
    const { user } = await (await fetch("/api/auth/me")).json();
    if (!user || user.role !== "rm") return location.replace("/");
    me = user;
    $("#staff").textContent = user.name;
    $("#logout").addEventListener("click", async () => {
      await fetch("/api/auth/logout", { method: "POST" });
      location.replace("/");
    });
    loadQueue()
      .then(startAbby)
      .catch((err) => toast(err.message));
    loadFollowups().catch(() => {});
  })();
})();
