// theme toggle (remembered per browser)
const root = document.documentElement, tbtn = document.getElementById("theme");
const setTheme = t => { root.dataset.theme = t; tbtn.querySelector("i").className = t === "dark" ? "ri-sun-line" : "ri-moon-line"; };
try { setTheme(localStorage.getItem("c404-theme") || "light"); } catch (e) { setTheme("light"); }
tbtn.onclick = () => { const t = root.dataset.theme === "dark" ? "light" : "dark"; setTheme(t); try { localStorage.setItem("c404-theme", t); } catch (e) { } };

document.getElementById("req").onclick = () => document.getElementById("reqDlg").showModal();

// live counts for the mockup, if the server shares them
fetch("/api/queue").then(r => r.ok ? r.json() : null).then(d => {
  if (!d || !d.counts) return;
  document.querySelectorAll("[data-k]").forEach(el => {
    const v = d.counts[el.dataset.k]; if (v != null) el.textContent = v.toLocaleString();
  });
}).catch(() => { });
