// ========== 1.0 Relationship manager screen ==========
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

  // The four outcomes a relationship manager can log. Each maps to a reason the server already accepts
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
      label: "Customer asked for a callback",
      date: true,
    },
  };

  const FDEFS = [
    ["all", "All calls", "ri-stack-line", ""],
    ["save", "Save now", "ri-fire-line", "hot"],
    ["warm", "Keep warm", "ri-chat-1-line", ""],
    ["grow", "Grow", "ri-seedling-line", ""],
  ];
  let rows = [];
  let current = null;
  let filter = "all";
  let doneToday = 0;
  const shown = () =>
    filter === "all" ? rows : rows.filter((r) => r.type === filter);

  const say = (text, isError = false) => {
    $("#note").textContent = text;
    $("#note").style.color = isError ? "#B33A3A" : "";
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

  // ========== 2.0 Today's list ==========
  function renderTiles() {
    $("#filters").innerHTML = FDEFS.map(([k, label, icon, hot]) => {
      const n =
        k === "all" ? rows.length : rows.filter((r) => r.type === k).length;
      return `<button class="tile ${hot} ${filter === k ? "on" : ""}" data-f="${k}" type="button"><span class="ic"><i class="${icon}"></i></span><div><b>${n}</b><span>${label}</span></div></button>`;
    }).join("");
    $("#title").textContent = FDEFS.find((d) => d[0] === filter)[1];
    $("#prog").textContent = `${doneToday} done of ${doneToday + rows.length}`;
  }

  function renderList() {
    const list = shown();
    renderTiles();
    $("#count").textContent = list.length;
    $("#list").innerHTML = list.length
      ? list
          .map(
            (
              r,
            ) => `<button class="rm-item ${current && current.masked_id === r.masked_id ? "on" : ""}"
          data-id="${esc(r.masked_id)}">
          <span>${esc(r.masked_id)} · ${esc(r.segment)}<small>${esc(r.reason_1)}</small></span>
          <span class="rm-tag">${esc(r.risk_band)}</span>
        </button>`,
          )
          .join("")
      : `<p class="empty">Nobody on today's list for your branch.</p>`;
  }

  async function loadQueue() {
    const d = await api("/api/rm/queue");
    rows = d.rows;
    $("#branch").textContent = d.branch;
    renderList();
  }

  // ========== 3.0 The customer panel ==========
  function openCustomer(id) {
    current = rows.find((r) => r.masked_id === id);
    if (!current) return;
    renderList();
    const offer =
      current.product_suggestion && current.product_suggestion !== "None"
        ? `Suggested offer: ${esc(current.product_suggestion)}.`
        : "No product gap found.";
    $("#detail").innerHTML = `
      <header><h2>${esc(current.masked_id)}</h2><span class="count">${esc(current.risk_band)}</span></header>
      <p class="hint">${esc(current.segment)} · ${esc(current.native_currency || "")} ·
        estimated value USD ${esc(current.est_annual_revenue_usd ?? "n/a")} a year (estimate)</p>
      <p class="rm-section">Why they are drifting</p>
      <p>${esc(current.reason_1)}</p>
      ${current.reason_2 ? `<p>${esc(current.reason_2)}</p>` : ""}
      <p class="rm-section">What to say</p>
      <div class="rm-script">Hello, this is your Churn404 relationship manager at ${esc(current.branch || "your branch")}.
        We noticed a change in how you bank with us, and I'd like to understand how we can help. ${offer}</div>
      <button class="btn btn-ghost" id="copy" type="button"><i class="ri-file-copy-line"></i>Copy wording</button>
      <p class="rm-section">Contact</p>
      <div id="contact">
        <button class="btn btn-gold" id="reveal" type="button">Show name and number</button>
        <p class="hint">This is recorded in the audit log.</p>
      </div>
      <p class="rm-section">Log the outcome</p>
      <div class="rm-actions">
        ${Object.entries(OUTCOMES)
          .map(
            ([k, o]) =>
              `<button class="btn btn-ghost" data-outcome="${k}">${esc(o.label)}</button>`,
          )
          .join("")}
      </div>
      <input class="rm-date" id="fdate" type="date" min="${today()}" value="${today()}" aria-label="Follow-up date">
      <textarea id="fnote" rows="2" maxlength="200" placeholder="A short note (optional)" style="width:100%;margin-top:8px;border:1px solid var(--line);border-radius:10px;padding:8px;font:inherit"></textarea>
    `;
  }

  // ========== 4.0 Reveal the name and number, one customer at a time ==========
  document.addEventListener("click", async (e) => {
    const tile = e.target.closest(".tile[data-f]");
    if (tile) {
      filter = tile.dataset.f;
      current = null;
      $("#detail").innerHTML =
        `<p class="empty">Choose a customer to see the call.</p>`;
      return renderList();
    }
    if (e.target.closest("#copy")) {
      const t = document
        .querySelector(".rm-script")
        ?.textContent.trim()
        .replace(/\s+/g, " ");
      try {
        await navigator.clipboard.writeText(t);
        say("Wording copied");
      } catch {
        say("Could not copy. Select the text and copy it.", true);
      }
      return;
    }
    const item = e.target.closest("[data-id]");
    if (item) return openCustomer(item.dataset.id);

    if (e.target.closest("#reveal")) {
      try {
        const c = await api("/api/rm/reveal", { masked_id: current.masked_id });
        $("#contact").innerHTML =
          `<div class="rm-contact"><b>${esc(c.legal_name)}</b><br>${esc(c.mobile_number)}</div>
          <p class="hint">Shown and recorded in the audit log.</p>`;
      } catch (err) {
        say(err.message, true);
      }
      return;
    }

    const btn = e.target.closest("[data-outcome]");
    if (btn && current) {
      const o = OUTCOMES[btn.dataset.outcome];
      const fdate = $("#fdate").value;
      if (o.date && (!fdate || fdate < today()))
        return say("Pick a follow-up date from today onwards", true);
      try {
        await api("/api/action", {
          masked_id: current.masked_id,
          status: o.status,
          reason: o.reason,
          note: $("#fnote").value.trim(),
          follow_up_date: o.date ? fdate : "",
        });
        say(`Logged: ${o.label}`);
        if (o.status === "resolved") doneToday += 1;
        current = null;
        $("#detail").innerHTML =
          `<p class="empty">Choose a customer to see the call.</p>`;
        await loadQueue();
      } catch (err) {
        say(err.message, true);
      }
    }
  });

  // ========== 5.0 Only a relationship manager may open this page ==========
  (async () => {
    const { user } = await (await fetch("/api/auth/me")).json();
    if (!user || user.role !== "rm") return location.replace("/");
    $("#who").textContent = user.name;
    $("#date").textContent = new Date().toLocaleDateString(undefined, {
      weekday: "short",
      day: "numeric",
      month: "short",
    });
    $("#logout").addEventListener("click", async () => {
      await fetch("/api/auth/logout", { method: "POST" });
      location.replace("/");
    });
    loadQueue().catch((err) => say(err.message, true));
  })();
})();
