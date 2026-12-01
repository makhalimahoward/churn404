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
        <div class="modal-b" id="mBody"></div></section>`;
      document.body.appendChild(modalEl);
      modalEl.addEventListener("click", (e) => {
        if (e.target === modalEl || e.target.closest("#mClose")) closeModal();
      });
    }
    const t = T[current.type] || T.leave;
    $("#mTitle").textContent = current.masked_id;
    $("#mChip").innerHTML =
      `<span class="chip ${esc(current.type)}"><i class="${t.icon}"></i>${t.label}</span>`;
    $("#mBody").innerHTML = detailsHTML(current);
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
        abAbout();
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
