// ========== 1.0 Setup ==========
// IT Administrator page. Accounts, access, audit and system health only: no customer data reaches this page.
(() => {
  const ROLES = [
    ["rm", "Account Relationship Manager"],
    ["marketing", "Marketing Head of Department"],
    ["it_admin", "IT Administrator"],
  ];
  const BRANCHES = [
    "Bulawayo Main",
    "Harare Main",
    "Borrowdale",
    "Gweru",
    "Mutare",
    "Samora Machel",
  ];
  const BRANCH_OPTS = [["", "All branches"], ...BRANCHES.map((b) => [b, b])];
  const $ = (s) => document.querySelector(s);
  const note = $("#note");
  let ME = null,
    OV = null,
    ACTIONS = {};

  // ========== 2.0 Helpers ==========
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
  const roleLabel = (v) => (ROLES.find((r) => r[0] === v) || [, ""])[1];
  const select = (cls, items, selected, disabled = false) =>
    `<select class="${cls}"${disabled ? " disabled" : ""}>` +
    items
      .map(
        ([v, l]) =>
          `<option value="${esc(v)}"${v === selected ? " selected" : ""}>${esc(l)}</option>`,
      )
      .join("") +
    `</select>`;
  const when = (t) => {
    // "2026-11-28 14:05:00" -> "14:05" today, "26 Nov" otherwise
    if (!t) return "Never";
    const d = new Date(t.replace(" ", "T"));
    return d.toDateString() === new Date().toDateString()
      ? d.toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" })
      : d.toLocaleDateString("en-GB", { day: "numeric", month: "short" });
  };
  const say = (msg, ok = false) => {
    note.textContent = msg;
    note.classList.toggle("ok", ok);
  };
  async function api(url, body) {
    const r = await fetch(
      url,
      body
        ? {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(body),
          }
        : undefined,
    );
    if (r.status === 401) {
      location.replace("/");
      throw new Error("Signed out");
    }
    const data = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(data.error || "Something went wrong");
    return data;
  }

  // ========== 3.0 Views (sidebar) ==========
  const TITLES = {
    overview: [
      "Access and security",
      "You decide who gets in. Customer data stays with the business teams.",
    ],
    requests: [
      "Access requests",
      "Approve with the least access each person needs.",
    ],
    team: [
      "Team",
      "Review access regularly. Disable accounts that are no longer needed.",
    ],
    audit: [
      "Audit log",
      "Every sign-in and access change, kept and never edited.",
    ],
  };
  function show(v) {
    document
      .querySelectorAll("#nav a")
      .forEach((a) => a.classList.toggle("on", a.dataset.v === v));
    document
      .querySelectorAll(".view")
      .forEach((el) => (el.hidden = el.id !== "v-" + v));
    [$("#h1").textContent, $("#sub").textContent] = TITLES[v];
    if (v === "audit") loadAudit().catch((e) => say(e.message));
  }
  document.addEventListener("click", (e) => {
    const go = e.target.closest("[data-v], [data-go]");
    if (go) {
      show(go.dataset.v || go.dataset.go);
      const m = $("#attnModal");
      if (m.open) m.close();
    }
  });

  // ========== 4.0 Overview: tiles, needs attention, health ==========
  function tiles(o) {
    const h = o.health;
    const T = [
      [
        "requests",
        "ri-user-add-line",
        o.pending,
        "Waiting for approval",
        o.pending > 0,
      ],
      ["team", "ri-shield-user-line", o.active, "Active users", false],
      [
        "audit",
        "ri-error-warning-line",
        o.failed_24h,
        "Failed sign-ins (24h)",
        o.failed_24h >= 5,
      ],
      [
        "team",
        "ri-zzz-line",
        o.dormant.length,
        `Unused ${o.dormant_days}+ days`,
        o.dormant.length > 0,
      ],
      [
        "overview",
        "ri-database-2-line",
        h.last_backup ? when(h.last_backup) : "None",
        "Last backup",
        !h.last_backup,
      ],
    ];
    $("#tiles").innerHTML = T.map(
      ([v, ic, n, label, warn]) =>
        `<button class="tile${warn ? " warn" : ""}" data-v="${v}"><span class="ic"><i class="${ic}"></i></span>
       <div><b>${esc(n)}</b><span>${esc(label)}</span></div></button>`,
    ).join("");
  }

  function attention(o) {
    const h = o.health,
      items = [];
    if (o.pending)
      items.push([
        "high",
        "ri-user-add-line",
        `${o.pending} access request${o.pending > 1 ? "s" : ""} waiting`,
        "Approve or reject them",
        "requests",
      ]);
    if (o.failed_24h >= 5)
      items.push([
        "high",
        "ri-alarm-warning-line",
        `${o.failed_24h} failed sign-ins in 24 hours`,
        "Check the audit log for guessing",
        "audit",
      ]);
    if (o.denied_24h)
      items.push([
        "",
        "ri-forbid-line",
        `${o.denied_24h} blocked attempt${o.denied_24h > 1 ? "s" : ""} to open pages outside a role`,
        "Shown in the audit log",
        "audit",
      ]);
    o.dormant.forEach((u) =>
      items.push([
        "",
        "ri-zzz-line",
        `${u.name} has not signed in for ${o.dormant_days}+ days`,
        "Disable the account if it is no longer needed",
        "team",
      ]),
    );
    if (!h.last_backup)
      items.push([
        "",
        "ri-database-2-line",
        "No backup of the records found",
        "Copy output/churn404.db to output/backups/",
        "",
      ]);
    if (o.admins < 2)
      items.push([
        "",
        "ri-user-star-line",
        "Only one IT Administrator",
        "Add a named second admin as cover",
        "requests",
      ]);
    if (h.assistant !== "running")
      items.push([
        "",
        "ri-robot-2-line",
        "Offline assistant is not running",
        "Start Ollama on this laptop",
        "",
      ]);
    const row = ([
      cls,
      ic,
      t,
      s,
      v,
    ]) => `<li class="${cls}"><i class="${ic}"></i><div><b>${esc(t)}</b><small>${esc(s)}</small></div>
          ${v ? `<button class="go" type="button" data-go="${v}">Open<i class="ri-arrow-right-line"></i></button>` : "<span></span>"}</li>`;
    if (!items.length)
      items.push([
        "ok",
        "ri-checkbox-circle-line",
        "All clear",
        "Nothing needs you right now",
        "",
      ]);
    // the card shows the first three; the rest open in a modal
    $("#attn").innerHTML = items.slice(0, 3).map(row).join("");
    $("#attnAll").innerHTML = items.map(row).join("");
    const more = $("#attnMore");
    more.hidden = items.length <= 3;
    more.textContent = `Show ${items.length - 3} more`;
    if (items.length <= 3 && $("#attnModal").open) $("#attnModal").close();
  }

  const dotClass = (a) =>
    ["login_failed", "denied", "disabled", "rejected"].includes(a)
      ? "bad"
      : [
            "approved",
            "role_changed",
            "reinstated",
            "sessions_ended",
            "settings",
            "setup",
          ].includes(a)
        ? "amber"
        : "";
  function health(h) {
    const chip = (ok, good, bad) =>
      `<span class="chip ${ok ? "good" : "bad"}">${ok ? good : bad}</span>`;
    $("#health").innerHTML = [
      ["Runs on", esc(h.bound_to)],
      ["Data last refreshed", esc(h.data_refreshed)],
      ["Records database", `${esc(h.db_size_kb)} KB`],
      [
        "Last backup",
        h.last_backup ? esc(h.last_backup) : chip(false, "", "None found"),
      ],
      [
        "Offline assistant",
        chip(h.assistant === "running", "Running", "Not running") +
          `<small class="hint"> ${esc(h.assistant_model)}</small>`,
      ],
      ["Session timeout", `${esc(h.session_hours)} hours`],
      ["Audit log", '<span class="chip good">Append only</span>'],
    ]
      .map(([k, v]) => `<dt>${k}</dt><dd>${v}</dd>`)
      .join("");
    $("#sessH").textContent = `Sessions end after ${h.session_hours}h`;
  }

  // ========== 5.0 Requests ==========
  function requestRow(u) {
    return `<article class="row" data-id="${u.id}">
      <div><b>${esc(u.name)}</b><small>@${esc(u.username)} · asked for ${esc(roleLabel(u.requested_role))} · ${esc(u.requested_branch)} · ${when(u.created_at)}</small></div>
      <div class="controls">
        ${select("role", ROLES, u.requested_role)}
        ${select("branch", BRANCH_OPTS, u.requested_role === "rm" ? u.requested_branch : "", u.requested_role !== "rm")}
        <button class="btn btn-amber" data-decide="approved"><i class="ri-check-line"></i>Approve</button>
        <button class="btn btn-ghost" data-decide="rejected">Reject</button>
      </div></article>`;
  }

  // ========== 6.0 Team ==========
  function teamRow(u, online, dormant) {
    const self = u.id === ME.id,
      off = u.status === "disabled";
    const status = off
      ? '<span class="chip bad">Disabled</span>'
      : dormant.has(u.id)
        ? '<span class="chip warn">Unused</span>'
        : '<span class="chip good">Active</span>';
    return `<tr class="row-u${off ? " off" : ""}" data-id="${u.id}">
      <td><b>${esc(u.name)}</b>${online.has(u.id) ? '<span class="online" title="Signed in now"></span>' : ""}<small>@${esc(u.username)}${self ? " · you" : ""}</small></td>
      <td>${select("role", ROLES, u.role, self)}</td>
      <td>${select("branch", BRANCH_OPTS, u.branch || "", u.role !== "rm")}</td>
      <td>${status}</td>
      <td>${when(u.last_login)}</td>
      <td><div class="acts">
        ${self ? "" : `<button class="btn btn-ghost" data-decide="approved" title="Save role and branch">Save</button>`}
        ${online.has(u.id) && !self ? `<button class="btn btn-ghost" data-access="sessions_ended" title="Sign this person out everywhere">End session</button>` : ""}
        ${
          self
            ? ""
            : off
              ? `<button class="btn btn-amber" data-access="reinstated">Reinstate</button>`
              : `<button class="btn btn-danger" data-access="disabled">Disable</button>`
        }
      </div></td></tr>`;
  }
  const TEAM_HEAD =
    "<tr><th>Person</th><th>Role</th><th>Branch</th><th>Status</th><th>Last sign-in</th><th></th></tr>";

  // ========== 7.0 Load everything ==========
  async function load() {
    const [o, waiting, team] = await Promise.all([
      api("/api/admin/overview"),
      api("/api/admin/users?status=pending"),
      api("/api/admin/users?status=team"),
    ]);
    OV = o;
    tiles(o);
    attention(o);
    health(o.health);
    const nav = $("#navPending");
    nav.hidden = !o.pending;
    nav.textContent = o.pending;
    $("#pendingCount").textContent = waiting.users.length;
    $("#pending").innerHTML = waiting.users.length
      ? waiting.users.map(requestRow).join("")
      : `<p class="empty">Nobody is waiting for approval.</p>`;
    const online = new Set(o.online),
      dormant = new Set(o.dormant.map((u) => u.id));
    $("#team").innerHTML =
      TEAM_HEAD + team.users.map((u) => teamRow(u, online, dormant)).join("");
    $("#dormantHint").textContent =
      `"Unused" means no sign-in for ${o.dormant_days} days.`;
    $("#teamMini").innerHTML = team.users.length
      ? `<table class="tbl">${team.users
          .slice(0, 6)
          .map(
            (u) =>
              `<tr><td><b>${esc(u.name)}</b>${online.has(u.id) ? '<span class="online"></span>' : ""}<small>${esc(u.role_label)}${u.branch ? " · " + esc(u.branch) : ""}</small></td>
       <td>${u.status === "disabled" ? '<span class="chip bad">Disabled</span>' : '<span class="chip good">Active</span>'}</td>
       <td>${when(u.last_login)}</td></tr>`,
          )
          .join("")}</table>`
      : `<p class="empty">No one yet.</p>`;
  }

  async function loadAudit() {
    const q = new URLSearchParams({
      q: $("#aq").value.trim(),
      action: $("#aAction").value,
      limit: 300,
    });
    const { rows, actions } = await api("/api/admin/audit?" + q);
    if (!Object.keys(ACTIONS).length) {
      ACTIONS = actions;
      $("#aAction").innerHTML += Object.entries(actions)
        .map(([k, l]) => `<option value="${esc(k)}">${esc(l)}</option>`)
        .join("");
    }
    $("#aCsv").href =
      "/api/admin/audit?format=csv&limit=5000&" +
      new URLSearchParams({
        q: $("#aq").value.trim(),
        action: $("#aAction").value,
      });
    $("#audit").innerHTML =
      "<tr><th>Time</th><th>Who</th><th>Action</th><th>Target</th><th>Detail</th><th>From</th></tr>" +
      (rows.length
        ? rows
            .map(
              (r) => `<tr><td>${esc(r.at)}</td><td><b>${esc(r.actor)}</b></td>
        <td><span class="chip ${dotClass(r.action) === "bad" ? "bad" : dotClass(r.action) ? "warn" : ""}">${esc(r.label)}</span></td>
        <td>${esc(r.target)}</td><td>${esc(r.detail)}</td><td>${esc(r.ip)}</td></tr>`,
            )
            .join("")
        : `<tr><td colspan="6" class="empty">No matching records.</td></tr>`);
  }
  let t;
  $("#aq").addEventListener("input", () => {
    clearTimeout(t);
    t = setTimeout(() => loadAudit().catch((e) => say(e.message)), 250);
  });
  $("#aAction").addEventListener("change", () =>
    loadAudit().catch((e) => say(e.message)),
  );

  // ========== 8.0 Actions: approve, reject, save, disable, reinstate, end session ==========
  document.addEventListener("change", (e) => {
    if (!e.target.classList.contains("role")) return;
    const b = e.target.closest("[data-id]").querySelector(".branch");
    b.disabled = e.target.value !== "rm";
    if (b.disabled) b.value = "";
  });

  document.addEventListener("click", async (e) => {
    const btn = e.target.closest("[data-decide], [data-access]");
    if (!btn) return;
    const row = btn.closest("[data-id]"),
      id = Number(row.dataset.id);
    const name = row.querySelector("b").textContent;
    const what = btn.dataset.access;
    if (
      what === "disabled" &&
      !confirm(
        `Disable ${name}? They are signed out now and cannot sign in until reinstated.`,
      )
    )
      return;
    btn.disabled = true;
    say("Saving…", true);
    try {
      if (what) await api("/api/admin/access", { user_id: id, do: what });
      else
        await api("/api/admin/decide", {
          user_id: id,
          status: btn.dataset.decide,
          role: row.querySelector(".role").value,
          branch: row.querySelector(".branch").value,
        });
      const done = {
        disabled: "disabled",
        reinstated: "reinstated",
        sessions_ended: "signed out",
        rejected: "rejected",
        approved: "saved",
      }[what || btn.dataset.decide];
      say(`${name} ${done}. Recorded in the audit log.`, true);
      await load();
      if (!$("#v-audit").hidden) await loadAudit();
    } catch (err) {
      say(err.message);
      btn.disabled = false;
    }
  });

  // ========== 8.5 Needs attention modal ==========
  $("#attnMore").addEventListener("click", () => $("#attnModal").showModal());
  $("#attnClose").addEventListener("click", () => $("#attnModal").close());
  $("#attnModal").addEventListener("click", (e) => {
    if (e.target.id === "attnModal") e.target.close();
  }); // click on the backdrop

  // ========== 8.7 Assistant: questions, and instructions that wait for your Confirm ==========
  const ai = {
    box: $("#aiMsgs"),
    chips: $("#aiChips"),
    input: $("#aiIn"),
    send: $("#aiSend"),
    busy: false,
    started: false,
  };
  const AI_START = [
    { label: "What's pending?", text: "what's pending?" },
    { label: "Summary", text: "give me a summary" },
    { label: "Who's online?", text: "who is signed in?" },
    { label: "Recent activity", text: "recent activity" },
  ];
  // text from the server: escape first, then turn **bold** and "- " lines into markup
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
  const aiAdd = (cls, html) => {
    const d = document.createElement("div");
    d.className = cls;
    d.innerHTML = html;
    ai.box.appendChild(d);
    ai.box.scrollTop = ai.box.scrollHeight;
    return d;
  };
  const aiChips = (items = []) => {
    ai.chips.innerHTML = items
      .map(
        (c) =>
          `<button class="ai-chip" type="button" data-say="${esc(c.text)}">${esc(c.label)}</button>`,
      )
      .join("");
  };
  const aiCard = (p) =>
    aiAdd(
      "ai-card",
      `${p.elevated ? '<span class="flag">Full admin access</span>' : ""}${fmt(p.summary)}
       <div class="acts">
         <button class="go" type="button" data-confirm="${esc(p.id)}">${esc(p.label)}<i class="ri-check-line"></i></button>
         <button class="btn btn-ghost" type="button" data-cancel="${esc(p.id)}">Cancel</button>
       </div>`,
    );
  function aiReset() {
    ai.box.innerHTML = "";
    aiAdd(
      "ai-m a",
      fmt(
        "Hi. Ask me about access, or tell me what to do, for example **approve Tinashe**. I will ask you to confirm before anything changes.",
      ),
    );
    aiChips(AI_START);
  }
  async function aiAsk(text) {
    text = String(text || "").trim();
    if (!text || ai.busy) return;
    ai.busy = true;
    ai.send.disabled = true;
    ai.input.value = "";
    aiGrow();
    aiAdd("ai-m u", `<p>${esc(text)}</p>`);
    aiChips();
    const wait = aiAdd(
      "ai-m a ai-dots",
      "<span></span><span></span><span></span>",
    );
    try {
      const r = await api("/api/admin/assistant", { text });
      wait.remove();
      aiAdd("ai-m a", fmt(r.reply));
      (r.proposals || []).forEach(aiCard);
      aiChips(r.chips);
    } catch (err) {
      wait.remove();
      aiAdd("ai-m a err", `<p>${esc(err.message)}</p>`);
    }
    ai.busy = false;
    ai.send.disabled = false;
    ai.input.focus();
  }
  function aiGrow() {
    ai.input.style.height = "auto";
    ai.input.style.height = Math.min(ai.input.scrollHeight, 90) + "px";
  }
  function aiOpen(on) {
    const fab = $("#aiFab");
    $("#aiPanel").hidden = !on;
    fab.classList.toggle("open", on);
    fab.setAttribute("aria-expanded", String(on));
    fab.setAttribute(
      "aria-label",
      on ? "Close the assistant" : "Open the assistant",
    );
    fab.querySelector("i").className = on
      ? "ri-close-line"
      : "ri-sparkling-2-fill";
    if (on) {
      if (!ai.started) {
        aiReset();
        ai.started = true;
      }
      ai.input.focus();
    }
  }
  $("#aiFab").addEventListener("click", () => aiOpen($("#aiPanel").hidden));
  $("#aiClose").addEventListener("click", () => aiOpen(false));
  $("#aiClear").addEventListener("click", aiReset);
  $("#aiSend").addEventListener("click", () => aiAsk(ai.input.value));
  ai.input.addEventListener("input", aiGrow);
  ai.input.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey && !e.isComposing) {
      e.preventDefault();
      aiAsk(ai.input.value);
    }
  });
  ai.chips.addEventListener("click", (e) => {
    const b = e.target.closest("[data-say]");
    if (b) aiAsk(b.dataset.say);
  });
  document.addEventListener("keydown", (e) => {
    if (
      e.key === "Escape" &&
      !$("#aiPanel").hidden &&
      !document.querySelector("dialog[open]")
    )
      aiOpen(false);
  });
  // Confirm / Cancel on an action card. Only these buttons ever change anything.
  ai.box.addEventListener("click", async (e) => {
    const ok = e.target.closest("[data-confirm]"),
      no = e.target.closest("[data-cancel]");
    if (!ok && !no) return;
    const card = (ok || no).closest(".ai-card");
    card.querySelectorAll("button").forEach((b) => (b.disabled = true));
    const finish = (msg, cls = "", icon = "ri-check-line") => {
      card.classList.add("done");
      card.insertAdjacentHTML(
        "beforeend",
        `<div class="res ${cls}"><i class="${icon}"></i>${esc(msg)}</div>`,
      );
      ai.box.scrollTop = ai.box.scrollHeight;
    };
    if (no) {
      api("/api/admin/assistant/cancel", { id: no.dataset.cancel }).catch(
        () => {},
      );
      return finish("Cancelled. Nothing changed.", "muted", "ri-close-line");
    }
    try {
      const r = await api("/api/admin/assistant/confirm", {
        id: ok.dataset.confirm,
      });
      finish(r.message);
      await load();
      if (!$("#v-audit").hidden) await loadAudit();
    } catch (err) {
      finish(err.message, "bad", "ri-error-warning-line");
    }
  });

  // ========== 9.0 Theme (same switch and memory as the landing page) ==========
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

  // ========== 10.0 Start: only the IT Administrator gets this far (the server checks too) ==========
  (async () => {
    const { user } = await (await fetch("/api/auth/me")).json();
    if (!user || user.role !== "it_admin") return location.replace("/");
    ME = user;
    $("#date").textContent = new Date().toLocaleDateString("en-GB", {
      weekday: "short",
      day: "numeric",
      month: "short",
    });
    $("#logout").addEventListener("click", async () => {
      await fetch("/api/auth/logout", { method: "POST" });
      location.replace("/");
    });
    load().catch((err) => say(err.message));
    setInterval(() => load().catch(() => {}), 30000); // keep the tiles fresh
  })();
})();
