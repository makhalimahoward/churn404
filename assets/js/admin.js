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
    `<span class="sel"><select class="${cls}"${disabled ? " disabled" : ""}>` +
    items
      .map(
        ([v, l]) =>
          `<option value="${esc(v)}"${v === selected ? " selected" : ""}>${esc(l)}</option>`,
      )
      .join("") +
    `</select><i class="ri-arrow-down-s-line" aria-hidden="true"></i></span>`;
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
    campaigns: [
      "Campaign approvals",
      "Check the wording, then approve or send back. Customer details never appear here.",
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
    if (v === "campaigns") refreshCamp().catch((e) => say(e.message));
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
    const campWait = CAMP.filter(
      (c) => c.status === "awaiting_approval",
    ).length;
    if (campWait)
      items.push([
        "high",
        "ri-megaphone-line",
        `${campWait} campaign${campWait > 1 ? "s" : ""} waiting for approval`,
        "Check the wording, then approve or send back",
        "campaigns",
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
      .map(([k, v]) => `<div class="tile"><dt>${k}</dt><dd>${v}</dd></div>`)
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

  // ========== 5.5 Campaigns: read the wording, then approve or send back ==========
  // Counts only: this page never shows which customers a campaign reaches.
  let CAMP = [];
  const CAMP_ST = {
    draft: ["Draft", ""],
    awaiting_approval: ["Awaiting approval", "warn"],
    approved: ["Approved", "good"],
    sent: ["Sent", "good"],
    closed: ["Closed", ""],
  };
  const AUD = {
    save: "Save now",
    warm: "Keep warm",
    grow: "Grow",
    leave: "Leave alone",
  };
  function campCard(c) {
    const [stLabel, stCls] = CAMP_ST[c.status] || [c.status, ""];
    const draft = String(c.message_text).includes("[DRAFT WORDING]");
    const ctrl =
      c.audience_size != null
        ? Math.round((c.audience_size * c.control_pct) / 100)
        : null;
    const meta = [
      AUD[c.audience_kind] || c.audience_kind,
      c.branch || "All branches",
      c.product || "No product, message only",
      `${c.control_pct}% control group`,
    ]
      .map(esc)
      .join(" · ");
    const hist = (c.log || [])
      .map(
        (l) =>
          `<li>${esc(when(l.at))} · ${esc(l.actor)} · ${esc(String(l.to_status || "").replace("_", " "))}${l.note && l.note !== "created" ? " · " + esc(l.note) : ""}</li>`,
      )
      .join("");
    const acts =
      c.status !== "awaiting_approval"
        ? ""
        : c.can_approve
          ? `<div class="cmp-acts">
               <button class="btn btn-amber" type="button" data-camp="approve" data-id="${c.id}"><i class="ri-check-line"></i>Approve</button>
               <button class="btn btn-ghost" type="button" data-camp="askback" data-id="${c.id}">Send back</button>
             </div>
             <div class="cmp-back" hidden>
               <label>Why are you sending it back?
                 <textarea rows="2" maxlength="300" placeholder="For example: wording not yet approved by Compliance"></textarea>
               </label>
               <div class="cmp-acts"><button class="btn btn-ghost" type="button" data-camp="return" data-id="${c.id}">Send back to Marketing</button></div>
             </div>`
          : `<p class="hint">You created this campaign, so another administrator must approve it.</p>`;
    return `<article class="cmp neu neu-card neu-glass" data-cid="${c.id}">
      <div class="cmp-top"><b>${esc(c.name)}</b><span class="chip ${stCls}">${esc(stLabel)}</span></div>
      <small>${meta}</small>
      <small>Made by ${esc(c.created_by)} · ${esc(when(c.created_at))}${c.approved_by ? " · approved by " + esc(c.approved_by) : ""}</small>
      <blockquote class="cmp-msg"><small>Wording: ${esc(c.message_label)}</small>${esc(c.message_text)}</blockquote>
      ${draft ? `<p class="cmp-warn"><i class="ri-error-warning-line"></i>This wording is a placeholder. Compliance has not approved the final text yet.</p>` : ""}
      ${c.audience_size != null ? `<small>Reaches ${esc(c.audience_size)} customers today${ctrl != null ? `, of whom about ${esc(ctrl)} are held back as the control group and get no message` : ""}.</small>` : ""}
      ${acts}
      <details class="cmp-hist"><summary>History</summary><ul class="cmp-log">${hist}</ul></details>
    </article>`;
  }
  async function refreshCamp() {
    CAMP = (await api("/api/admin/campaigns")).campaigns;
    renderCamp();
    attention(OV);
  }
  function renderCamp() {
    const wait = CAMP.filter((c) => c.status === "awaiting_approval"),
      done = CAMP.filter((c) => c.status !== "awaiting_approval");
    $("#campCount").textContent = wait.length;
    $("#campPending").innerHTML = wait.length
      ? wait.map(campCard).join("")
      : `<p class="empty">No campaigns are waiting for approval.</p>`;
    $("#campDone").innerHTML = done.length
      ? done.map(campCard).join("")
      : `<p class="empty">Nothing decided yet.</p>`;
    const nav = $("#navCamp");
    nav.hidden = !wait.length;
    nav.textContent = wait.length;
  }
  document.addEventListener("click", async (e) => {
    const btn = e.target.closest("[data-camp]");
    if (!btn) return;
    const card = btn.closest("[data-cid]"),
      id = Number(btn.dataset.id),
      name = card.querySelector(".cmp-top b").textContent;
    if (btn.dataset.camp === "askback") {
      const box = card.querySelector(".cmp-back");
      box.hidden = !box.hidden;
      if (!box.hidden) box.querySelector("textarea").focus();
      return;
    }
    let body = {},
      msg = `${name} approved. Marketing can now send it. Recorded in the audit log.`;
    if (btn.dataset.camp === "approve") {
      if (
        !confirm(`Approve "${name}"? Marketing will then be able to send it.`)
      )
        return;
    } else {
      const note = card.querySelector(".cmp-back textarea").value.trim();
      if (!note)
        return say("Say why you are sending it back, so Marketing can fix it.");
      body = { note };
      msg = `${name} sent back to Marketing. Recorded in the audit log.`;
    }
    btn.disabled = true;
    say("Saving…", true);
    try {
      await api(`/api/marketing/campaigns/${id}/${btn.dataset.camp}`, body);
      say(msg, true);
      await load();
      if (!$("#v-audit").hidden) await loadAudit();
    } catch (err) {
      say(err.message);
      btn.disabled = false;
    }
  });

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
    const [o, waiting, team, camp] = await Promise.all([
      api("/api/admin/overview"),
      api("/api/admin/users?status=pending"),
      api("/api/admin/users?status=team"),
      api("/api/admin/campaigns").catch(() => ({ campaigns: [] })),
    ]);
    OV = o;
    CAMP = camp.campaigns;
    renderCamp();
    tiles(o);
    attention(o);
    nudgeUpdate(o);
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

  // ========== 7.9 Dropdown arrows: flip while a dropdown is open ==========
  // A native dropdown has no "open" state CSS can see, so we track it here. Delegated, so dropdowns that are
  // drawn later (Requests, Team) work without any extra code.
  const setOpen = (sel, on) => sel && sel.classList.toggle("open", on);
  const closeDrops = (except) =>
    document
      .querySelectorAll(".sel.open")
      .forEach((w) => w !== except && w.classList.remove("open"));
  // mousedown only closes the OTHER dropdowns. The open/close toggle happens on click, because the browser also
  // sends a click when an option is chosen or the list is dismissed by clicking the box again. That is what
  // brings the arrow back, even when the same option is picked again (no change event in that case).
  document.addEventListener("mousedown", (e) =>
    closeDrops(e.target.closest(".sel")),
  );
  document.addEventListener("click", (e) => {
    const sel = e.target.closest(".sel");
    if (sel && e.button === 0 && !sel.querySelector("select").disabled)
      setOpen(sel, !sel.classList.contains("open"));
  });
  document.addEventListener("input", (e) =>
    setOpen(e.target.closest && e.target.closest(".sel"), false),
  );
  document.addEventListener("keydown", (e) => {
    const sel = e.target.closest && e.target.closest(".sel");
    if (!sel) return;
    if (e.key === "Escape" || e.key === "Tab") setOpen(sel, false);
    else if (
      e.key === " " ||
      e.key === "Enter" ||
      (e.altKey && /^Arrow(Up|Down)$/.test(e.key))
    )
      setOpen(sel, !sel.classList.contains("open"));
  });
  document.addEventListener("change", (e) =>
    setOpen(e.target.closest && e.target.closest(".sel"), false),
  );
  document.addEventListener("focusout", (e) =>
    setOpen(e.target.closest && e.target.closest(".sel"), false),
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
        "Hi, I'm **Abby**. Ask me about access, or tell me what to do, for example **approve Tinashe**. I will ask you to confirm before anything changes.",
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
      "ai-m a ai-typing",
      "<span></span><span></span><span></span>",
    );
    // Abby always 'thinks' for at least THINK_MS, even when the answer is instant
    const THINK_MS = 3000;
    const started = Date.now();
    let r = null;
    let failure = null;
    try {
      r = await api("/api/admin/assistant", { text });
    } catch (err) {
      failure = err;
    }
    const left = THINK_MS - (Date.now() - started);
    if (left > 0) await new Promise((res) => setTimeout(res, left));
    wait.remove();
    if (failure) {
      aiAdd("ai-m a err", `<p>${esc(failure.message)}</p>`);
    } else {
      aiAdd("ai-m a", fmt(r.reply));
      (r.proposals || []).forEach(aiCard);
      aiChips(r.chips);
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
    if (on) {
      $("#aiBubble").hidden = true;
      $("#aiDots").hidden = true;
    }
    fab.classList.toggle("open", on);
    fab.setAttribute("aria-expanded", String(on));
    fab.setAttribute("aria-label", on ? "Close Abby" : "Open Abby");
    fab.querySelector("i").className = on
      ? "ri-close-line"
      : "ri-sparkling-2-fill";
    if (on) {
      if (!ai.started) {
        aiReset();
        ai.started = true;
      }
      ai.input.focus();
    } else {
      aiExpand(false);
    }
  }
  // Expand: the panel grows to the middle and the page behind is blurred. Shrink reverses it
  function aiExpand(on) {
    const panel = $("#aiPanel");
    panel.classList.toggle("ai-expanded", on);
    $("#aiScrim").classList.toggle("on", on);
    const b = $("#aiExpand");
    b.setAttribute("aria-pressed", String(on));
    b.setAttribute("aria-label", on ? "Shrink" : "Expand");
    b.title = on ? "Shrink" : "Expand";
    b.querySelector("i").className = on
      ? "ri-fullscreen-exit-line"
      : "ri-fullscreen-line";
    if (on) ai.input.focus();
  }
  $("#aiExpand").addEventListener("click", () =>
    aiExpand(!$("#aiPanel").classList.contains("ai-expanded")),
  );
  $("#aiScrim").addEventListener("click", () => aiExpand(false));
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
      aiKey();
  });
  // Escape shrinks an expanded panel first, then closes it
  function aiKey() {
    if ($("#aiPanel").classList.contains("ai-expanded")) aiExpand(false);
    else aiOpen(false);
  }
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

  // ========== 8.8 Assistant nudges: a speech bubble above the button ==========
  // Built from the same live numbers as "Needs attention". It only ever opens the chat;
  // any change still goes through the Confirm card.
  const nudgeUI = {
    box: $("#aiBubble"),
    text: $("#aiBubbleT span"),
  };
  const nudge = {
    list: [],
    seen: new Set(),
    known: new Set(),
    now: null,
    timer: null,
    muted: false,
    first: false,
    offT: null,
    round: 0,
  };
  const SHOW_MS = 7000,
    REST_MS = 3500,
    LOOP_MS = 14000; // pause between rounds of messages

  // Abby talks like a person: several ways to say each thing (she rotates them each round),
  // and a message can be two bubbles in a row, like a real chat.
  function nudgesFrom(o) {
    const L = [],
      me = ((ME && ME.name) || "").split(" ")[0],
      n = (k, v, ask, urgent = false) => L.push({ k, v, ask, urgent }),
      nm = (x) =>
        String(x).length > 24 ? String(x).slice(0, 23) + "…" : String(x),
      s = (c, one, many) => (c > 1 ? many : one);
    if (!introDone()) {
      n("intro1", ["Hi, I'm Abby! {ri-sparkling-2-fill}"]);
      n("intro2", [
        "I keep an eye on access and security here. Click me any time you want to ask something.",
      ]);
      L.forEach((x) => (x.intro = true));
    }
    if (o.pending) {
      const p = o.pending;
      n(
        "pending:" + p,
        [
          [
            `Hey${me ? " " + me : ""}, ${s(p, "someone is", p + " people are")} waiting for you to let them in! {ri-user-add-line}`,
            "Want me to show you who? {ri-eye-line}",
          ],
          `Psst {ri-eye-line} ${s(p, "there's a person", p + " people")} at the door. Shall we have a look together?`,
          `Quick one: ${s(p, "there's an access request", "there are " + p + " access requests")} waiting on you. I can pull ${s(p, "it", "them")} up if you like {ri-emotion-happy-line}`,
        ],
        "what's pending?",
        true,
      );
    }
    if (o.failed_24h >= 5) {
      const f = o.failed_24h;
      n(
        "failed:" + f,
        [
          [
            "Okay, this one caught my eye {ri-eye-line}",
            `There have been ${f} failed sign-ins in the last day. Could be a forgotten password, could be someone guessing {ri-question-line}`,
          ],
          `Heads up! ${f} sign-ins have failed in the last day. Want me to show you what happened? {ri-error-warning-line}`,
          [
            `${f} failed sign-ins in the last day {ri-emotion-normal-line}`,
            "Probably fat fingers, but I'd still take a look. Shall I pull up the activity?",
          ],
        ],
        "recent activity",
        true,
      );
    }
    if (o.denied_24h) {
      const d = o.denied_24h;
      n(
        "denied:" + d,
        [
          [
            `The system stopped ${s(d, "someone", d + " attempts")} from opening a page outside their role.`,
            "Nothing got through! Curious who it was? {ri-search-eye-line}",
          ],
          `FYI, ${s(d, "one person tried", d + " attempts were made")} to open a page they're not allowed to. It was blocked. Want the details? {ri-shield-check-line}`,
        ],
        "recent activity",
      );
    }
    (o.dormant || []).forEach((u) =>
      n(
        "dormant:" + u.id,
        [
          `${nm(u.name)} hasn't signed in for ${o.dormant_days}+ days. Do they still need their account? {ri-zzz-line}`,
          [
            `Hey, ${nm(u.name)} has gone quiet {ri-zzz-line}`,
            "If they've moved on, it's safer to switch the account off. Want a hand? {ri-thumb-up-line}",
          ],
        ],
        "give me a summary",
      ),
    );
    if (!o.health.last_backup)
      n(
        "backup",
        [
          [
            "Small thing, but I can't find a backup of the records {ri-database-2-line}",
            "Worth copying the database into the backups folder before something goes wrong.",
          ],
          "Friendly reminder: there's no backup of the records yet. Future you will be grateful. {ri-emotion-happy-line}",
        ],
        "give me a summary",
      );
    if (o.admins < 2)
      n(
        "admins",
        [
          "You're the only IT Administrator right now. If you ever get locked out, nobody can step in. Maybe add a second one for cover? {ri-team-line}",
          [
            "Just thinking out loud {ri-lightbulb-line}",
            "a second IT Administrator would give you cover when you're away. Worth a thought?",
          ],
        ],
        "give me a summary",
      );
    return L;
  }

  // pop in / pop out: the class restarts the cartoon animation each time
  function bubbleOn() {
    clearTimeout(nudge.offT);
    const parts = [nudgeUI.box, $("#aiDots")];
    parts.forEach((p) => {
      p.classList.remove("out", "pop");
      p.hidden = false;
    });
    void nudgeUI.box.offsetWidth; // restart the animations
    parts.forEach((p) => p.classList.add("pop"));
    const dock = nudgeUI.box.parentElement;
    dock.classList.add("talk"); // Abby does a happy squash
    setTimeout(() => dock.classList.remove("talk"), 600);
  }
  function bubbleOff() {
    const b = nudgeUI.box;
    if (b.hidden) return;
    const parts = [b, $("#aiDots")];
    parts.forEach((p) => {
      p.classList.remove("pop");
      p.classList.add("out");
    });
    clearTimeout(nudge.offT);
    nudge.offT = setTimeout(() => parts.forEach((p) => (p.hidden = true)), 230);
  }
  // true: Abby says hello once per browser session. false: every time the page loads.
  const INTRO_ONCE_PER_SESSION = false;
  let metAbby = false;
  const introDone = () => {
    if (metAbby) return true;
    if (!INTRO_ONCE_PER_SESSION) return false;
    try {
      return sessionStorage.getItem("abby-met") === "1";
    } catch {
      return false;
    }
  };
  const markIntro = () => {
    metAbby = true;
    if (!INTRO_ONCE_PER_SESSION) return;
    try {
      sessionStorage.setItem("abby-met", "1");
    } catch {}
  };

  function nudgeHide(mute = false) {
    clearTimeout(nudge.timer);
    nudge.timer = null;
    if (nudge.now && nudge.now.intro) markIntro();
    bubbleOff();
    nudge.now = null;
    if (mute) nudge.muted = true; // X: stay quiet until something new happens
  }

  // reading time grows with the length of the bubble: about 4.5 s for a short line,
  // about 11 s for a long one. Raise READ_PER_CHAR to give people longer.
  const READ_BASE = 1800,
    READ_PER_CHAR = 80,
    READ_MIN = 4500,
    READ_MAX = 16000;
  const readMs = (t) =>
    Math.min(
      READ_MAX,
      Math.max(
        READ_MIN,
        READ_BASE + t.replace(/\{[^}]*\}/g, "").length * READ_PER_CHAR,
      ),
    );

  function nudgeStep() {
    clearTimeout(nudge.timer);
    nudge.timer = null;
    if (nudge.muted || !$("#aiPanel").hidden || document.hidden) return;
    // the intro is only ever said once; everything else loops for as long as it is true
    const pool = nudge.list.filter((x) => !x.intro || !introDone());
    if (!pool.length) return nudgeHide();
    const next = pool.find((x) => !nudge.seen.has(x.k));
    if (!next) {
      // a full round is done: wait a little, then start again with fresh wording
      nudge.seen.clear();
      nudge.round++;
      nudge.timer = setTimeout(nudgeStep, LOOP_MS);
      return;
    }
    nudge.seen.add(next.k);
    const parts = [].concat(next.v[nudge.round % next.v.length]);
    const say = (i) => {
      if (!nudge.list.some((x) => x.k === next.k)) return nudgeStep(); // fixed meanwhile
      const last = i === parts.length - 1;
      nudge.now = next;
      nudgeUI.text.innerHTML = esc(parts[i]).replace(
        /\{(ri-[a-z0-9-]+)\}/g,
        '<i class="$1" aria-hidden="true"></i>',
      ); // escaped first: names are never read as HTML
      nudgeUI.box.classList.toggle("high", next.urgent);
      bubbleOn();
      nudge.timer = setTimeout(() => {
        if (last && next.k === "intro2") markIntro(); // she has said hello
        bubbleOff();
        nudge.now = null;
        nudge.timer = setTimeout(
          last ? nudgeStep : () => say(i + 1),
          last ? REST_MS : 900,
        );
      }, readMs(parts[i]));
    };
    say(0);
  }

  function nudgeUpdate(o) {
    // urgent first, then the rest in their usual order
    nudge.list = nudgesFrom(o).sort(
      (a, b) => !!b.intro - !!a.intro || b.urgent - a.urgent,
    ); // hello first, then urgent, then the rest
    const live = new Set(nudge.list.map((x) => x.k));
    // a problem that was fixed disappears at once and is forgotten
    [nudge.seen, nudge.known].forEach((set) =>
      set.forEach((k) => live.has(k) || set.delete(k)),
    );
    if (nudge.now && !live.has(nudge.now.k)) nudgeHide();
    if (nudge.list.some((x) => !nudge.known.has(x.k))) nudge.muted = false;
    nudge.list.forEach((x) => nudge.known.add(x.k));
    if (nudge.now || nudge.timer) return; // already showing, or resting between messages
    nudge.timer = setTimeout(nudgeStep, nudge.first ? 600 : 2500);
    nudge.first = true;
  }

  $("#aiBubbleT").addEventListener("click", () => {
    const ask = nudge.now && nudge.now.ask;
    nudgeHide(true);
    aiOpen(true);
    if (ask) aiAsk(ask);
  });
  $("#aiFab").addEventListener("click", () => {
    if (!$("#aiPanel").hidden) nudgeHide();
  });
  document.addEventListener("visibilitychange", () => {
    if (!document.hidden && !nudge.now && !nudge.timer) nudgeStep();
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
    setInterval(() => load().catch(() => {}), 10000); // keep tiles and the assistant bubble fresh
  })();
  // ========== 25.0 Settings, access matrix, privacy, backup ==========
  async function loadSettings() {
    const s = await api("/api/admin/settings");
    const q = s.quiet_days.length === 3 ? s.quiet_days : [30, 60, 90];
    $("#setLimit").value = s.daily_limit;
    $("#setQ1").value = q[0];
    $("#setQ2").value = q[1];
    $("#setQ3").value = q[2];
    $("#lastBackup").textContent = s.last_backup || "none";
    $("#setMsg").textContent = "";
  }

  async function loadAccess() {
    const { rows } = await api("/api/admin/access-matrix");
    $("#accessTbl").innerHTML =
      "<tr><th>Who can see</th><th>IT Administrator</th><th>Relationship Manager</th><th>Marketing Head</th></tr>" +
      rows
        .map(
          (r) =>
            `<tr><td>${esc(r[0])}</td>${r
              .slice(1)
              .map((v) => `<td>${esc(v)}</td>`)
              .join("")}</tr>`,
        )
        .join("");
  }

  async function loadPrivacy() {
    const p = await api("/api/admin/privacy");
    $("#privacyList").innerHTML = p.points
      .map((t) => `<li>${esc(t)}</li>`)
      .join("");
    $("#privacyDb").textContent = p.records_db;
  }

  // Settings has three tabs. Opening Settings always starts on the first one
  function showPane(name) {
    document
      .querySelectorAll(".tabs [data-pane]")
      .forEach((x) => x.classList.toggle("on", x.dataset.pane === name));
    document
      .querySelectorAll(".pane")
      .forEach((p) => (p.hidden = p.id !== "pane-" + name));
  }
  $("#nav").addEventListener("click", (e) => {
    const a = e.target.closest("[data-v]");
    if (a && a.dataset.v === "settings") {
      showPane("limits");
      loadSettings().catch((err) => ($("#setMsg").textContent = err.message));
    }
  });
  document.querySelectorAll(".tabs [data-pane]").forEach((b) =>
    b.addEventListener("click", () => {
      showPane(b.dataset.pane);
      if (b.dataset.pane === "access")
        loadAccess().catch(
          (err) => ($("#accessErr").textContent = err.message),
        );
      if (b.dataset.pane === "privacy")
        loadPrivacy().catch(
          (err) => ($("#privacyErr").textContent = err.message),
        );
    }),
  );

  $("#setForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const msg = $("#setMsg");
    msg.textContent = "Saving…";
    try {
      await api("/api/admin/settings", {
        daily_limit: Number($("#setLimit").value),
        quiet_days: [
          $("#setQ1").value,
          $("#setQ2").value,
          $("#setQ3").value,
        ].map(Number),
      });
      msg.textContent = "Saved.";
    } catch (err) {
      msg.textContent = err.message;
    }
  });

  $("#backupBtn").addEventListener("click", async () => {
    const msg = $("#backupMsg");
    msg.textContent = "Copying…";
    try {
      const r = await api("/api/admin/backup", {});
      msg.textContent = `Backed up to ${r.file}`;
      $("#lastBackup").textContent = new Date().toLocaleString();
    } catch (err) {
      msg.textContent = err.message;
    }
  });
})();
