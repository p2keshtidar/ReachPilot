// Stands in for the server in the static online demo. Nothing is stored or sent.
const en = document.documentElement.lang === "en";
const say = (text) => {
  document.querySelector(".toast")?.remove();
  const t = Object.assign(document.createElement("div"), { className: "toast", textContent: text });
  t.setAttribute("role", "status");
  document.body.append(t);
  setTimeout(() => t.remove(), 3500);
};
const note = en ? "Online demo: nothing is stored or sent here." : "Online-Demo: Hier wird nichts gespeichert oder verschickt.";

const realFetch = window.fetch.bind(window);
window.fetch = async (url, options = {}) => {
  if ((options.method || "GET") === "GET") return realFetch(url, options);
  if (String(url).endsWith(".json")) {
    await new Promise((r) => setTimeout(r, 1200)); // the real model needs a few seconds here
    return realFetch(url);
  }
  return new Response("{}", { headers: { "content-type": "application/json" } });
};

document.addEventListener("click", (e) => {
  const b = e.target.closest("[data-api], #save-msg, [data-save-post]");
  if (!b) return;
  e.preventDefault();
  e.stopImmediatePropagation();
  if (b.hasAttribute("aria-pressed")) {
    b.parentElement.querySelectorAll("[aria-pressed]").forEach((x) => x.setAttribute("aria-pressed", x === b));
  }
  say(note);
}, true);
document.addEventListener("change", (e) => {
  if (e.target.matches("select[data-contact]")) { e.stopImmediatePropagation(); say(note); }
}, true);

const form = document.querySelector("form.intake");
form?.addEventListener("submit", async (e) => {
  e.preventDefault();
  const lines = JSON.parse(document.getElementById("demo-progress").textContent);
  const box = Object.assign(document.createElement("div"), { className: "progress" });
  box.setAttribute("aria-live", "polite");
  const title = Object.assign(document.createElement("h2"), { textContent: en ? "Running (sped up) …" : "Läuft (im Zeitraffer) …" });
  document.querySelector("main").replaceChildren(title, box);
  scrollTo(0, 0);
  for (const line of lines) {
    box.textContent += line + "\n";
    box.scrollTop = box.scrollHeight;
    await new Promise((r) => setTimeout(r, line.startsWith("KI-") ? 900 : 260));
  }
  location.href = form.dataset.result;
});

document.querySelectorAll("form[data-off]").forEach((f) => f.addEventListener("submit", (e) => { e.preventDefault(); say(note); }));
document.querySelectorAll("a[data-invented]").forEach((a) => a.addEventListener("click", (e) => {
  e.preventDefault();
  say(en ? "This website is invented, like all businesses in the demo." : "Diese Website ist erfunden, wie alle Firmen in der Demo.");
}));
