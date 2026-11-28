// theme toggle (remembered per browser)
const root = document.documentElement, tbtn = document.getElementById("theme");
const setTheme = t => { root.dataset.theme = t; tbtn.querySelector("i").className = t === "dark" ? "ri-sun-line" : "ri-moon-line"; };
try { setTheme(localStorage.getItem("c404-theme") || "light"); } catch (e) { setTheme("light"); }
tbtn.onclick = () => { const t = root.dataset.theme === "dark" ? "light" : "dark"; setTheme(t); try { localStorage.setItem("c404-theme", t); } catch (e) { } };


// live counts for the mockup, if the server shares them
fetch("/api/queue").then(r => r.ok ? r.json() : null).then(d => {
  if (!d || !d.counts) return;
  document.querySelectorAll("[data-k]").forEach(el => {
    const v = d.counts[el.dataset.k]; if (v != null) el.textContent = v.toLocaleString();
  });
}).catch(() => { });

// sidebar pill: dark glass once the pill covers 13% of a .dark (blue) section's height
(() => {
  const nav = document.querySelector(".nav");
  if (!nav) return;
  const THRESHOLD = 0.13;   // change this to move the switch point
  const check = () => {
    const r = nav.getBoundingClientRect();
    const over = [...document.querySelectorAll(".dark")].some(s => {
      const b = s.getBoundingClientRect();
      const overlap = Math.max(0, Math.min(r.bottom, b.bottom) - Math.max(r.top, b.top));
      return overlap / b.height >= THRESHOLD;
    });
    nav.classList.toggle("on-dark", over);
  };
  addEventListener("scroll", check, { passive: true });
  addEventListener("resize", check);
  check();
})();
