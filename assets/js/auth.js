// ========== 1.0 Log in and Request access (sliding modal) ==========
(() => {
  const auth = document.getElementById("auth");
  const modal = document.getElementById("modal");
  const loginForm = document.getElementById("loginForm");
  const signupForm = document.getElementById("signupForm");
  const msgLogin = document.getElementById("authMsgLogin");
  const msgSignup = document.getElementById("authMsgSignup");

  // ========== 2.0 Helpers ==========
  const say = (box, text, isError = false) => {
    box.textContent = text;
    box.classList.toggle("error", isError);
  };
  const setMode = (mode) => modal.classList.toggle("signup", mode === "signup");
  const open = (mode) => {
    setMode(mode);
    auth.classList.add("open");
  };
  const close = () => auth.classList.remove("open");

  async function post(url, data) {
    const r = await fetch(url, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(data),
    });
    return { ok: r.ok, body: await r.json().catch(() => ({})) };
  }

  // ========== 3.0 Open, switch and close ==========
  document.querySelectorAll("[data-open]").forEach((b) =>
    b.addEventListener("click", () => open(b.dataset.open)));
  document.querySelectorAll(".side-btn").forEach((b) =>
    b.addEventListener("click", () => setMode(b.dataset.mode)));
  document.getElementById("closeAuth").addEventListener("click", close);
  auth.addEventListener("click", (e) => { if (e.target === auth) close(); });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") close(); });

  // ========== 4.0 Log in ==========
  loginForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    say(msgLogin, "Logging in…");
    const { ok, body } = await post("/api/auth/login", {
      email: document.getElementById("loginEmail").value,
      password: document.getElementById("loginPassword").value,
    });
    if (!ok) return say(msgLogin, body.error || "Something went wrong", true);
    window.location.replace(body.user.role === "it_admin" ? "/admin" : "/app");
  });

  // ========== 5.0 Request access ==========
  signupForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    say(msgSignup, "Sending your request…");
    const { ok, body } = await post("/api/auth/signup", {
      name: document.getElementById("signupName").value,
      email: document.getElementById("signupEmail").value,
      password: document.getElementById("signupPassword").value,
      requested_role: document.getElementById("signupRole").value,
      requested_branch: document.getElementById("signupBranch").value,
    });
    if (!ok) return say(msgSignup, body.error || "Something went wrong", true);
    signupForm.reset();
    say(msgSignup, body.message);
    // The panel slides back to the login side after a short pause, with a note there
    setTimeout(() => {
      setMode("login");
      say(msgLogin, "Request sent. You can log in once your IT Administrator approves it.");
    }, 1600);
  });
})();
