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
  const visible = () =>
    rows.filter((r) => filter === "all" || r.type === filter).slice(0, limit);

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

  function renderList() {
    const list = visible();
    $("#shown").textContent = `Top ${list.length} by priority`;
    $("#prog").textContent = `${saved} saved today`;
    $("#rows").innerHTML = list.length
      ? list
          .map((r) => {
            const t = T[r.type] || T.leave;
            return `<button class="row ${current && current.masked_id === r.masked_id ? "on" : ""}" data-id="${esc(r.masked_id)}">
            <div class="who"><b>${esc(r.masked_id)}</b><span>${esc(r.segment)} · ${esc(r.reason_1)}</span></div>
            <div><span class="chip ${esc(r.type)}"><i class="${t.icon}"></i>${t.label}</span></div>
            <div class="act"><i class="${t.icon2}"></i> ${esc(r.action || t.act)}</div>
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
    $("#branch").textContent = d.branch;
    $("#today").textContent = new Date().toLocaleDateString("en-GB", {
      weekday: "short",
      day: "numeric",
      month: "short",
    });
    renderTiles();
    renderList();
  }

  // ========== 4.0 The call card ==========
  function openCustomer(id) {
    current = rows.find((r) => r.masked_id === id);
    if (!current) return toast("That customer is not on today's list");
    show("calls");
    renderList();
    const t = T[current.type] || T.leave;
    const hasOffer =
      current.product_suggestion && current.product_suggestion !== "None";
    $("#detail").innerHTML = `
      <div style="display:flex;justify-content:space-between;align-items:center;gap:10px">
        <h2 style="font-family:Manrope,sans-serif;font-size:20px;margin:0">${esc(current.masked_id)}</h2>
        <span class="chip ${esc(current.type)}"><i class="${t.icon}"></i>${t.label}</span>
      </div>
      <p class="hint">${esc(current.segment)} · ${esc(current.native_currency || "")} · rank ${esc(current.rank)}</p>

      <div class="todo"><i class="${t.icon2}"></i><div><small>What to do</small><b>${esc(current.action || t.act)}</b></div></div>

      <p class="sec"><i class="ri-chat-quote-line"></i>What to say</p>
      <div class="script">Hello, this is your Churn404 relationship manager at ${esc(current.branch || "your branch")}.
        We noticed a change in how you bank with us, and I would like to understand how we can help.</div>

      <div class="offer ${hasOffer ? "ok" : ""}"><i class="${hasOffer ? "ri-gift-line" : "ri-information-line"}"></i>
        <div><b>${hasOffer ? "Suggested offer" : "No offer"}</b>${hasOffer ? esc(current.product_suggestion) : "No product gap found for this customer."}</div>
      </div>

      <p class="why">${esc(current.reason_1)}${current.reason_2 ? "<br>" + esc(current.reason_2) : ""}</p>
      <p class="hint">Estimated value USD ${esc(current.est_annual_revenue_usd ?? "n/a")} a year (estimate)</p>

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

      <div class="btns"><button class="btn ghost" id="copyBtn" type="button"><i class="ri-file-copy-line"></i>Copy wording</button></div>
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

  // ========== 8.0 Only a relationship manager may open this page ==========
  (async () => {
    const { user } = await (await fetch("/api/auth/me")).json();
    if (!user || user.role !== "rm") return location.replace("/");
    $("#staff").textContent = user.name;
    $("#logout").addEventListener("click", async () => {
      await fetch("/api/auth/logout", { method: "POST" });
      location.replace("/");
    });
    loadQueue().catch((err) => toast(err.message));
    loadFollowups().catch(() => {});
  })();
})();
