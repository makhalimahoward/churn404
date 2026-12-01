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
    numbers: "#v-numbers",
  };

  function show(name) {
    document
      .querySelectorAll("#nav [data-v]")
      .forEach((a) => a.classList.toggle("on", a.dataset.v === name));
    Object.entries(SECTIONS).forEach(([k, sel]) => {
      $(sel).hidden = k !== name;
    });
    if (name === "followups") loadFollowups();
    if (name === "numbers") loadNumbers();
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

  function fact(icon, label, value, sub) {
    return `<div class="fact"><i class="${icon}"></i><div><small>${label}</small><b>${value}</b>${sub ? `<span>${sub}</span>` : ""}</div></div>`;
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
    return `<div class="fact fact-wide"><i class="ri-money-dollar-circle-line"></i><div>
      <small>Revenue a month</small><b>${usd(pm)}</b>
      <div class="vsbar" aria-hidden="true"><span style="width:${mine}%"></span><em style="left:${avg}%"></em></div>
      <span>${note}${arpu ? ` · branch average ${usd(arpu)}` : ""}</span>
    </div></div>`;
  }

  function openCustomer(id) {
    current = rows.find((r) => r.masked_id === id);
    if (!current) return toast("That customer is not in your branch");
    show("calls");
    renderList();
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

      <div class="facts">
        ${fact("ri-time-line", "Last activity", silentLine(r), alertBadge(r))}
        ${fact("ri-run-line", "Likely to leave", at && r.churn_window ? esc(r.churn_window) : "Not at risk now", at ? "If nothing changes" : "")}
        ${revFact(pm)}
        ${fact("ri-funds-line", "Lost in a year if they leave", usd(r.est_annual_revenue_usd), "Estimate")}
      </div>

      <p class="sec"><i class="ri-wallet-3-line"></i>Products they hold</p>
      <div class="prods">${products.length ? products.map((p) => `<span>${esc(p)}</span>`).join("") : '<span class="none">None recorded</span>'}</div>

      <div class="offer ${offer ? "ok" : ""}"><i class="${offer ? "ri-gift-line" : "ri-information-line"}"></i>
        <div><b>${offer ? "Recommended BancABC product" : "No product to offer"}</b>${offer ? esc(offer) : r.blocked_reason ? esc(r.blocked_reason) : "Nothing missing for how they bank."}</div>
      </div>

      ${
        r.type === "leave"
          ? ""
          : `<p class="sec"><i class="ri-chat-quote-line"></i>What to say</p>
      <div class="script">${esc(script(r, offer))}</div>`
      }

      <p class="why">${plural(Number(r.txns_30d) || 0, "transaction")} in the last 30 days, ${Number(r.txns_90d) || 0} in the last 90. Last on ${esc(r.last_txn_date || "n/a")}.</p>

      <div class="contact" id="contact">
        <button class="btn ghost" id="contactBtn" type="button"><i class="ri-eye-line"></i>Show name and number</button>
      </div>

      <div class="foot"><i class="ri-bookmark-line"></i>Follow-up date</div>
      <input class="field" id="fdate" type="date" min="${today()}" value="${today()}" aria-label="Follow-up date">
      <select class="field" id="outcome" aria-label="Outcome">
        ${Object.entries(OUTCOMES)
          .map(([k, o]) => `<option value="${k}">${esc(o.label)}</option>`)
          .join("")}
      </select>
      <textarea class="field" id="fnote" rows="2" maxlength="200" placeholder="A short note (optional)"></textarea>

      ${r.type === "leave" ? "" : `<div class="btns"><button class="btn ghost" id="copyBtn" type="button"><i class="ri-file-copy-line"></i>Copy wording</button></div>`}
      <button class="btn go" id="saveBtn" type="button"><i class="ri-check-line"></i>Save</button>`;
  }

  // ========== 5.0 Follow-ups ==========
  async function loadFollowups() {
    const d = await api("/api/rm/followups");
    const due = d.rows.filter((r) => r.due).length;
    const badge = $("#fuCount");
    badge.textContent = due;
    badge.hidden = due === 0;
    $("#fuShown").textContent = `${d.rows.length} booked, ${due} due`;
    $("#fuRows").innerHTML = d.rows.length
      ? d.rows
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
    ]
      .map(
        ([icon, n, label]) =>
          `<div class="tile"><span class="ic"><i class="${icon}"></i></span><b>${n}</b><span>${label}</span></div>`,
      )
      .join("");
  }

  // ========== 7.0 Clicks ==========
  document.addEventListener("click", async (e) => {
    const sec = e.target.closest("#nav [data-v]");
    if (sec) return show(sec.dataset.v);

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
      try {
        await api("/api/action", {
          masked_id: current.masked_id,
          status: o.status,
          reason: o.reason,
          note: $("#fnote").value.trim(),
          follow_up_date: o.date ? fdate : "",
        });
        saved +=
          o.status === "resolved" && o.reason.startsWith("Customer confirmed")
            ? 1
            : 0;
        logged += 1;
        toast(`Saved: ${o.label}`);
        current = null;
        $("#detail").innerHTML =
          `<p class="empty">Choose a customer to see the call.</p>`;
        await loadQueue();
      } catch (err) {
        toast(err.message);
      }
    }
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
    loadQueue().catch((err) => toast(err.message));
    loadFollowups().catch(() => {});
  })();
})();
