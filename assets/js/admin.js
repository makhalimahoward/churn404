// ========== 1.0 Setup ==========
(() => {
  const ROLES = [["rm", "Account Relationship Manager"], ["marketing", "Marketing Head of Department"],
                 ["it_admin", "IT Administrator"]];
  const BRANCHES = ["Bulawayo Main", "Harare Main", "Borrowdale", "Gweru", "Mutare", "Samora Machel"];
  const main = document.querySelector("main");
  const pending = document.getElementById("pending");
  const team = document.getElementById("team");
  const note = document.getElementById("note");

  // ========== 2.0 Helpers ==========
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
  const roleLabel = (v) => (ROLES.find((r) => r[0] === v) || [, ""])[1];
  const select = (cls, items, selected, disabled = false) =>
    `<select class="${cls}"${disabled ? " disabled" : ""}>` +
    items.map(([v, l]) => `<option value="${esc(v)}"${v === selected ? " selected" : ""}>${esc(l)}</option>`).join("") +
    `</select>`;

  function card(u, isPending) {
    const role = isPending ? u.requested_role : u.role;
    const branch = isPending ? u.requested_branch : u.branch;
    const meta = isPending
      ? `Asked for ${esc(roleLabel(u.requested_role))} · ${esc(u.requested_branch)} · ${esc(u.created_at)}`
      : `${esc(u.role_label)}${u.branch ? " · " + esc(u.branch) : ""}`;
    const buttons = isPending
      ? `<button class="btn btn-gold" data-do="approved">Approve</button>
         <button class="btn btn-ghost" data-do="rejected">Reject</button>`
      : `<button class="btn btn-gold" data-do="approved">Save</button>`;
    return `<article class="row" data-id="${u.id}">
      <div><b>${esc(u.name)}</b><small>@${esc(u.username)}</small><small>${meta}</small></div>
      <div class="controls">
        ${select("role", ROLES, role)}
        ${select("branch", BRANCHES.map((b) => [b, b]), branch, role !== "rm")}
        ${buttons}
      </div>
    </article>`;
  }

  // ========== 3.0 Load the two lists ==========
  async function get(status) {
    const r = await fetch(`/api/admin/users?status=${status}`);
    if (!r.ok) throw new Error((await r.json().catch(() => ({}))).error || "Could not load the list");
    return (await r.json()).users;
  }

  async function load() {
    const [waiting, approved] = await Promise.all([get("pending"), get("approved")]);
    document.getElementById("pendingCount").textContent = waiting.length;
    pending.innerHTML = waiting.length
      ? waiting.map((u) => card(u, true)).join("")
      : `<p class="empty">Nobody is waiting for approval.</p>`;
    team.innerHTML = approved.length
      ? approved.map((u) => card(u, false)).join("")
      : `<p class="empty">No approved users yet.</p>`;
  }

  // ========== 4.0 Role picker: branch only applies to Relationship Managers ==========
  main.addEventListener("change", (e) => {
    if (!e.target.classList.contains("role")) return;
    e.target.closest(".row").querySelector(".branch").disabled = e.target.value !== "rm";
  });

  // ========== 5.0 Approve, save or reject ==========
  main.addEventListener("click", async (e) => {
    const btn = e.target.closest("[data-do]");
    if (!btn) return;
    const row = btn.closest(".row");
    note.textContent = "Saving…";
    const r = await fetch("/api/admin/decide", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        user_id: Number(row.dataset.id),
        status: btn.dataset.do,
        role: row.querySelector(".role").value,
        branch: row.querySelector(".branch").value,
      }),
    });
    const data = await r.json().catch(() => ({}));
    if (!r.ok) {
      note.textContent = data.error || "Could not save";
      return;
    }
    note.textContent = btn.dataset.do === "rejected" ? "Request rejected" : "Saved";
    load().catch((err) => (note.textContent = err.message));
  });

  // ========== 6.0 Only the IT Administrator may open this page ==========
  (async () => {
    const { user } = await (await fetch("/api/auth/me")).json();
    if (!user || user.role !== "it_admin") return location.replace("/");
    document.getElementById("who").textContent = user.name;
    document.getElementById("logout").addEventListener("click", async () => {
      await fetch("/api/auth/logout", { method: "POST" });
      location.replace("/");
    });
    load().catch((err) => (note.textContent = err.message));
  })();
})();
