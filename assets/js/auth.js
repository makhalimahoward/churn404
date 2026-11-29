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
  let firstRun = false; // true until the first account exists
  const setMode = (mode) => modal.classList.toggle("signup", mode === "signup");
  // Chrome ignores autocomplete="off" for logins it has saved, so it would still fill these in.
  // It never fills a read-only field, so each field stays read-only until it is clicked or tabbed into,
  // and every field is emptied whenever the modal opens.
  const fields = [
    ...document.querySelectorAll("#loginForm input, #signupForm input"),
  ];
  const lockFields = () =>
    fields.forEach((i) => {
      i.value = "";
      i.readOnly = true;
    });
  fields.forEach((i) =>
    i.addEventListener("focus", () => (i.readOnly = false)),
  );
  lockFields();
  const open = (mode) => {
    lockFields();
    eyes.forEach(([button, input]) => setEye(button, input, false)); // always open with the password hidden
    setMode(firstRun ? "signup" : mode);
    auth.classList.add("open");
  };

  // First run: nobody has an account yet, so the form creates the IT Administrator
  fetch("/api/auth/status")
    .then((r) => r.json())
    .then((s) => {
      if (!s.first_run) return;
      firstRun = true;
      document.getElementById("signupTitle").textContent = "Set up Churn404";
      document.getElementById("signupSub").textContent =
        "Create the IT Administrator account. You will approve everyone else.";
      document.getElementById("signupBtn").textContent =
        "Create administrator account";
      document.getElementById("signupExtras").style.display = "none";
      document.querySelector("#sideSignup p").textContent =
        "The first account becomes the IT Administrator.";
      document.querySelector("#sideSignup .side-btn").style.display = "none";
      document
        .querySelectorAll('[data-open="signup"]')
        .forEach((b) => (b.textContent = "Set up Churn404"));
    })
    .catch(() => {});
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
  document
    .querySelectorAll("[data-open]")
    .forEach((b) => b.addEventListener("click", () => open(b.dataset.open)));
  // Side panel buttons and the switch links under each form
  document
    .querySelectorAll("[data-mode]")
    .forEach((b) => b.addEventListener("click", () => setMode(b.dataset.mode)));

  // The eye button: crossed-out eye while the password is dots, open eye while it shows as text
  const setEye = (button, input, show) => {
    input.type = show ? "text" : "password";
    button.querySelector("i").className = show
      ? "ri-eye-line"
      : "ri-eye-off-line";
    button.setAttribute("aria-pressed", String(show));
    button.setAttribute("aria-label", show ? "Hide password" : "Show password");
  };
  const eyes = [];
  const wireEye = (button, input) => {
    eyes.push([button, input]);
    button.addEventListener("click", () =>
      setEye(button, input, input.type === "password"),
    );
  };
  wireEye(
    document.getElementById("togglePw"),
    document.getElementById("loginPassword"),
  );
  wireEye(
    document.getElementById("togglePwSignup"),
    document.getElementById("signupPassword"),
  );

  // No self-service password reset yet, so say who can help
  document
    .getElementById("forgotPin")
    .addEventListener("click", () =>
      say(msgLogin, "Ask your IT Administrator to reset your password."),
    );
  document.getElementById("closeAuth").addEventListener("click", close);
  auth.addEventListener("click", (e) => {
    if (e.target === auth) close();
  });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") close();
  });

  // ========== 4.0 Log in ==========
  loginForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    say(msgLogin, "Logging in…");
    const { ok, body } = await post("/api/auth/login", {
      username: document.getElementById("loginUsername").value,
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
      username: document.getElementById("signupUsername").value,
      password: document.getElementById("signupPassword").value,
      requested_role: document.getElementById("signupRole").value,
      requested_branch: document.getElementById("signupBranch").value,
    });
    if (!ok) return say(msgSignup, body.error || "Something went wrong", true);
    if (body.user) return window.location.replace("/admin"); // first account: signed in, straight to the dashboard
    signupForm.reset();
    say(msgSignup, body.message);
    // The panel slides back to the login side after a short pause, with a note there
    setTimeout(() => {
      setMode("login");
      say(
        msgLogin,
        "Request sent. You can log in once your IT Administrator approves it.",
      );
    }, 1600);
  });
})();
