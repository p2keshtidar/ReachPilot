// Stands in for the server in the static online demo. Nothing is stored or sent.
const en = document.documentElement.lang === "en";
const root = document.currentScript.src.replace(/static\/demo\.js.*$/, "");
const note = en ? "Online demo: nothing is stored or sent here." : "Online-Demo: Hier wird nichts gespeichert oder verschickt.";
const say = (text) => (window.toast ? window.toast(text) : alert(text));
const json = (data) => new Response(JSON.stringify(data), { headers: { "content-type": "application/json" } });
const realFetch = window.fetch.bind(window);

// The hand-made comments of agent/comment.py. The version of the language model needs the real thing.
function comment({ post, model }) {
  if (model) return json({ texts: [] });
  const parts = post.split(/(?<=[.!?])\s+|\n+/).map((x) => x.trim().replace(/[ .!]+$/, "")).filter((x) => x.split(/\s+/).length > 4 && x.split(/\s+/).length < 19 && !/[#@?]|http/.test(x));
  const best = parts.sort((a, b) => /\d/.test(b) - /\d/.test(a) || b.length - a.length)[0];
  const number = post.match(/\b(\d[\d.,]*\s+(?:[a-zäöüß]+\s+)?[A-ZÄÖÜ][a-zäöüß]+)/);
  const texts = best ? [`„${best}“: An diesem Punkt bin ich hängen geblieben. Was war dabei die größte Hürde?`] : [];
  if (number) texts.push(`${number[1]}: Hätten Sie das am Anfang gedacht, und was würden Sie heute anders machen?`);
  return json({ texts: [...texts, "Wie sind Sie dabei vorgegangen, und was ist Ihr nächster Schritt bei dem Thema?"] });
}

let goalData;
async function findGoals(text) {
  goalData ??= realFetch(`${root}static/goals.json`).then((r) => r.json());
  const data = await goalData;
  const words = (fold(text).match(/[a-z0-9]+/g) || []).join(" ");
  const special = Object.keys(data.notices).find((k) => new RegExp(data.notices[k]).test(words)) || "";
  const ranked = rankGoals(data, text);
  const best = ranked[0].value;
  if (special || best < data.unsure) return { goals: [], notice: special };
  const sure = best - ranked[1].value > data.sure;
  const good = ranked.slice(0, 4).filter((g) => !sure || g.value >= best - data.close);
  return { goals: good.map((g, i) => ({ id: g.id, sure: i === 0 && sure })), notice: "" };
}

// The recorded search again, in about five seconds: the same organisations, distances and verdicts as in the real run.
let play;
function replay() {
  const t = performance.now() - play.at;
  const { dots, lines } = play;
  const judged = dots.filter((d) => d.org !== undefined);
  const state = (d, i) => {
    if (t < 250 + 500 * Math.min(d.km / play.radius, 1)) return null;
    const read = 900 + (1300 * i) / dots.length;
    if (t < read) return "found";
    if (t < 2400) return d.org === undefined ? "read" : "names";
    if (d.org === undefined) return "read";
    return t < 2700 + (1700 * judged.indexOf(d)) / judged.length ? "chosen" : d.state;
  };
  const now = dots.map((d, i) => ({ ...d, state: state(d, i) })).filter((d) => d.state);
  return { ...play, at: undefined, lines: undefined, version: Math.round(t), dots: now, status: t < 4800 ? "running" : "ready", line: lines[Math.min(lines.length - 1, Math.floor((t / 4800) * lines.length))] };
}

window.fetch = async (url, options = {}) => {
  const to = String(url);
  if (to.includes("/live?")) return json(replay());
  if (to.endsWith("/api/goals")) {
    const { text } = JSON.parse(options.body);
    const town = /frankfurt/i.test(text) ? { town: { name: "Frankfurt", point: [50.1109, 8.6821], url: `${root}city/{x}-{y}.json`, only: window.demoSquares } } : {}; // the only town this demo brings
    return json({ ...(await findGoals(text)), ...town });
  }
  if (to.endsWith("/api/goals/think")) return json({ goals: [] }); // no language model in the browser
  if (to.endsWith("/api/status")) return json({ ok: true, model: "Demo", help: "" });
  if (to.endsWith("/api/comment")) return comment(JSON.parse(options.body));
  if (/places-\d+\.json$/.test(to)) return realFetch(to); // counted when the demo was recorded
  if (to.endsWith("/reply")) return realFetch(`${root}reply-${document.getElementById("reply-form").dataset.mode}.json`);
  if ((options.method || "GET") === "GET") return realFetch(url, options);
  if (to.endsWith(".json")) {
    await new Promise((r) => setTimeout(r, 1200)); // the real model needs a few seconds here
    return realFetch(url);
  }
  say(note);
  return json({});
};

document.addEventListener("submit", (e) => { // the demo knows one town
  if (!e.target.matches(".spot-form")) return;
  e.preventDefault();
  location.href = `spot-${e.target.elements.trade.value}.html`;
});
document.addEventListener("DOMContentLoaded", () => document.querySelectorAll('.spot-form [name="place"]').forEach((x) => { x.value = "Frankfurt am Main"; x.readOnly = true; }));

document.addEventListener("click", (e) => {
  const link = e.target.closest("a[href]");
  if (link && (link.dataset.invented || link.getAttribute("href").startsWith("/api/"))) {
    e.preventDefault();
    say(link.dataset.invented ? (en ? "This website is invented, like all businesses in the demo." : "Diese Website ist erfunden, wie alle Firmen in der Demo.") : note);
    return;
  }
  const b = e.target.closest("[data-api], #save-msg, [data-save-post]");
  if (!b) return;
  e.preventDefault();
  e.stopImmediatePropagation();
  if (b.hasAttribute("aria-pressed")) b.parentElement.querySelectorAll("[aria-pressed]").forEach((x) => x.setAttribute("aria-pressed", x === b));
  say(note);
}, true);
document.addEventListener("change", (e) => {
  if (e.target.matches("select[data-contact]")) { e.stopImmediatePropagation(); say(note); }
}, true);

document.addEventListener("DOMContentLoaded", () => {
  document.querySelectorAll("form[data-json], #firm-form, #call-form, form[data-off], form[data-ask]").forEach((f) =>
    f.addEventListener("submit", (e) => { e.preventDefault(); e.stopImmediatePropagation(); say(note); }, true));

  // own searches need the real thing: show the recorded example that is closest to the chosen goal
  const start = document.querySelector("form.start");
  start?.addEventListener("submit", (e) => {
    e.preventDefault();
    const { pages, modes } = JSON.parse(document.getElementById("demo-pages").textContent);
    const id = start.querySelector('input[type="hidden"][name="concept"]').value;
    location.href = `${pages[modes[id]] || pages.sales}?own`;
  });
  if (location.search === "?own") {
    const p = Object.assign(document.createElement("div"), { className: "notice", textContent: en
      ? "Your own search runs on your computer. Here is the recorded example that comes closest."
      : "Deine eigene Suche läuft auf deinem Rechner. Hier siehst du das aufgezeichnete Beispiel, das ihr am nächsten kommt." });
    document.querySelector("main h1").after(p);
  }

  // every offer of the invented company leads to the recorded search, or to the recorded posts
  document.querySelector("form.offers")?.addEventListener("submit", (e) => {
    e.preventDefault();
    const search = e.target.getAttribute("action");
    location.href = e.target.elements.way.value === "people" ? search.replace(/\d+/, (n) => +n + 1) : search;
  });

  const form = document.querySelector("form.intake");
  form?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const lines = JSON.parse(document.getElementById("demo-progress").textContent);
    const stage = document.getElementById("demo-stage");
    if (stage) {
      play = { ...JSON.parse(document.getElementById("demo-live").textContent), lines: lines.filter((x) => !/^[✓✗✉]/.test(x)), at: performance.now() };
      const title = document.querySelector("main h1");
      title.textContent = form.elements.offer_summary?.value || title.textContent;
      document.querySelector("main").replaceChildren(...document.querySelectorAll("main > .hero"), title, stage.content.cloneNode(true)); // the town stays
      document.querySelector(".stage").dataset.next = form.dataset.result;
      scrollTo(0, 0);
      document.body.append(Object.assign(document.createElement("script"), { type: "module", src: `${root}static/live.js` }));
      return;
    }
    const box = Object.assign(document.createElement("div"), { className: "progress" });
    const bar = Object.assign(document.createElement("progress"), { max: lines.length, value: 0 });
    const live = Object.assign(document.createElement("section"), { className: "panel live" });
    box.setAttribute("aria-live", "polite");
    live.append(Object.assign(document.createElement("h2"), { textContent: en ? "Running (sped up) …" : "Läuft (im Zeitraffer) …" }), bar, box);
    document.querySelector("main").replaceChildren(live);
    scrollTo(0, 0);
    for (const line of lines) {
      box.textContent += `${line}\n`;
      box.scrollTop = box.scrollHeight;
      bar.value += 1;
      await new Promise((r) => setTimeout(r, /^(KI|AI)[- ]/.test(line) ? 900 : 200));
    }
    location.href = form.dataset.result;
  });

  // the comparison page holds all matches, the address says which ones to show
  const chosen = new URLSearchParams(location.search).getAll("id");
  if (chosen.length) document.querySelectorAll("[data-col]").forEach((cell) => (cell.hidden = !chosen.includes(cell.dataset.col)));
});
document.addEventListener("submit", (e) => { // the audience finder compares meanings on the server, the demo shows one example
  if (!e.target.matches(".aud-ask")) return;
  e.preventDefault();
  say(en ? "The online demo shows this one example. The app on your computer answers any sentence." : "Die Online-Demo zeigt nur dieses Beispiel. Die App auf deinem Computer beantwortet jeden Satz.");
}, true);
