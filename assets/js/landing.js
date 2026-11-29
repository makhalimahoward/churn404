// theme toggle (remembered per browser)
const root = document.documentElement,
  tbtn = document.getElementById("theme");
const setTheme = (t) => {
  root.dataset.theme = t;
  tbtn.querySelector("i").className =
    t === "dark" ? "ri-sun-line" : "ri-moon-line";
};
try {
  setTheme(localStorage.getItem("c404-theme") || "light");
} catch (e) {
  setTheme("light");
}
tbtn.onclick = () => {
  const t = root.dataset.theme === "dark" ? "light" : "dark";
  setTheme(t);
  try {
    localStorage.setItem("c404-theme", t);
  } catch (e) {}
};

// live counts for the mockup, if the server shares them
fetch("/api/queue")
  .then((r) => (r.ok ? r.json() : null))
  .then((d) => {
    if (!d || !d.counts) return;
    document.querySelectorAll("[data-k]").forEach((el) => {
      const v = d.counts[el.dataset.k];
      if (v != null) el.textContent = v.toLocaleString();
    });
  })
  .catch(() => {});

// sidebar pill: dark glass once the pill covers 13% of a .dark (blue) section's height
(() => {
  const nav = document.querySelector(".nav");
  if (!nav) return;
  const THRESHOLD = 0.13; // change this to move the switch point
  const check = () => {
    const r = nav.getBoundingClientRect();
    const over = [...document.querySelectorAll(".dark")].some((s) => {
      const b = s.getBoundingClientRect();
      const overlap = Math.max(
        0,
        Math.min(r.bottom, b.bottom) - Math.max(r.top, b.top),
      );
      return overlap / b.height >= THRESHOLD;
    });
    nav.classList.toggle("on-dark", over);
  };
  addEventListener("scroll", check, { passive: true });
  addEventListener("resize", check);
  check();
})();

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
  const setMode = (mode) => {
    modal.classList.toggle("signup", mode === "signup");
    say(msgLogin, "");
    say(msgSignup, "");
  };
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

  // The eye button shows the password as text, or hides it again
  function wireEye(button, input) {
    button.addEventListener("click", () => {
      const show = input.type === "password";
      input.type = show ? "text" : "password";
      button.querySelector("i").className = show
        ? "ri-eye-off-line"
        : "ri-eye-line";
      button.setAttribute("aria-pressed", String(show));
      button.setAttribute(
        "aria-label",
        show ? "Hide password" : "Show password",
      );
    });
  }
  wireEye(
    document.getElementById("togglePw"),
    document.getElementById("loginPassword"),
  );
  wireEye(
    document.getElementById("togglePwSignup"),
    document.getElementById("signupPassword"),
  );

  // ========== 3.0 Open, switch and close ==========
  document
    .querySelectorAll("[data-open]")
    .forEach((b) => b.addEventListener("click", () => open(b.dataset.open)));
  // Covers the side panel buttons and the 'Request access' link under the form
  document
    .querySelectorAll("[data-mode]")
    .forEach((b) => b.addEventListener("click", () => setMode(b.dataset.mode)));
  document.getElementById("closeAuth").addEventListener("click", close);
  auth.addEventListener("click", (e) => {
    if (e.target === auth) close();
  });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") close();
  });

  // Forgot PIN: there is no self-service reset yet, so say who can help
  document
    .getElementById("forgotPin")
    .addEventListener("click", () =>
      say(msgLogin, "Ask your IT Administrator to reset your access."),
    );

  // ========== 4.0 Log in ==========
  loginForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    say(msgLogin, "Logging in…");
    const { ok, body } = await post("/api/auth/login", {
      username: document.getElementById("loginUser").value.trim(),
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
      name: document.getElementById("signupName").value.trim(),
      username: document.getElementById("signupUser").value.trim(),
      password: document.getElementById("signupPassword").value,
      requested_role: document.getElementById("signupRole").value,
      requested_branch: document.getElementById("signupBranch").value,
    });
    if (!ok) return say(msgSignup, body.error || "Something went wrong", true);
    if (body.user) {
      // The very first account on this laptop is the IT Administrator, signed in straight away
      window.location.replace("/admin");
      return;
    }
    signupForm.reset();
    say(msgSignup, body.message);
    setTimeout(() => {
      setMode("login");
      say(
        msgLogin,
        "Request sent. You can log in once your IT Administrator approves it.",
      );
    }, 1600);
  });
})();
