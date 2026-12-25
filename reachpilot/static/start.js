// Start page: two ways to a goal, one sentence or one question after the other.
const finder = document.querySelector("[data-finder]");
const { entries, chosen, text } = JSON.parse(document.getElementById("tree").textContent);
const byId = Object.fromEntries(entries.map((e) => [e.id, e]));
const hiddenId = finder.querySelector('input[type="hidden"][name="concept"]');
const step = (name) => finder.querySelector(`[data-step="${name}"]`);
const crumbs = finder.querySelector(".crumbs");
const level = step("level");
const box = document.getElementById("description");
const ORDER = ["door", "who", "area", "goal", "micro"];
let way = {}; // e.g. {door: "firms", who: "person", area: "Recht und Geld", goal: "Anwalt finden", micro: "Mietrecht"}

const node = (tag, props = {}, ...children) => {
  const n = Object.assign(document.createElement(tag), props);
  n.append(...children);
  return n;
};
const here = () => entries.filter((e) => ORDER.every((k) => way[k] === undefined || e[k] === way[k]));
const label = (key, value) => (key === "door" ? text.door[value] : key === "who" ? text.who[value] : value || text.any);
const card = (title, hint, onclick) => node("button", { type: "button", className: "concept", onclick }, node("strong", { textContent: title }), node("span", { textContent: hint }));

const hello = document.querySelector("[data-scene]")?.dataset.banner || "";
const picture = (next) => window.scene?.set(next); // the town above, see scene.js
const show = (focus = true) => {
  const next = ORDER.find((k) => way[k] === undefined);
  const only = next === "micro" && !here().some((e) => e.micro);
  if (only) way.micro = "";
  const open = only ? undefined : next;
  if (way.door) finder.dataset.door = way.door; else delete finder.dataset.door;
  step("door").hidden = open !== "door";
  finder.querySelector(".search").hidden = open === undefined;
  level.hidden = open === undefined || open === "door";
  step("describe").hidden = open !== undefined;
  crumbs.hidden = open === "door";
  const back = (n) => { way = Object.fromEntries(ORDER.slice(0, n).filter((k) => way[k] !== undefined).map((k) => [k, way[k]])); show(); };
  const steps = ORDER.filter((k) => way[k] !== undefined && !(k === "micro" && !way[k]));
  crumbs.replaceChildren(
    node("button", { type: "button", textContent: text.start, onclick: () => back(0) }),
    ...steps.map((k) => node("button", { type: "button", textContent: label(k, way[k]), onclick: () => back(ORDER.indexOf(k) + (k === steps.at(-1) && open !== undefined ? 1 : 0)) })),
  );
  if (!level.hidden) {
    level.querySelector("h2").textContent = text[`ask_${open}`];
    const values = [...new Set(here().map((e) => e[open]))];
    level.querySelector(".concept-list").replaceChildren(...values.map((v) => {
      const inside = here().filter((e) => e[open] === v);
      const names = [...new Set(inside.map((e) => (open === "who" ? e.area : open === "area" ? e.goal : e.micro)).filter(Boolean))];
      const hint = open === "micro" ? (v ? "" : text.any_hint) : names.slice(0, 3).join(", ") + (names.length > 3 ? " …" : "");
      return card(label(open, v), hint, () => { way[open] = v; show(); });
    }));
    if (focus) level.querySelector("h2").focus({ preventScroll: true });
  }
  const entry = open === undefined ? here()[0] : undefined;
  picture({ door: way.door || "firms", words: entry ? `${entry.words}` : [way.area, way.goal].filter(Boolean).join(" ") });
  window.scene?.fly(entry ? label("micro", entry.micro || entry.goal) : way.goal || way.area || hello);
  hiddenId.value = entry?.id || "";
  hiddenId.disabled = !entry;
  if (entry) {
    box.placeholder = entry.example;
    finder.querySelector("[data-use-example]").hidden = !entry.example;
    finder.querySelector("details.csv").hidden = !entry.map;
    if (focus) { box.focus(); box.setSelectionRange(box.value.length, box.value.length); }
  }
};
step("door").addEventListener("click", (e) => {
  const door = e.target.closest("[data-pick]");
  if (door) { way = { door: door.dataset.pick }; show(); }
});
step("door").addEventListener("pointerover", (e) => { const door = e.target.closest("[data-pick]"); if (door) picture({ door: door.dataset.pick }); });
step("door").addEventListener("pointerleave", () => { if (!way.door && !found.children.length) picture({ door: "firms" }); });

// One sentence: words are compared at once, the small model on the server (intent.py) answers a moment later and goes first.
const plain = (s) => s.toLowerCase().replaceAll("ä", "ae").replaceAll("ö", "oe").replaceAll("ü", "ue").replaceAll("ß", "ss").normalize("NFKD").replace(/[\u0300-\u036f]/g, "");
const index = entries.map((e) => ({ e, words: plain(e.words).split(/[^a-z0-9]+/), title: plain(`${e.goal} ${e.micro}`) }));
const SKIP = new Set("ich wir suche suchen brauche brauchen einen eine ein der die das den fuer finden will wollen moechte moechten mein meine unser unsere in im und gute neue neuen looking for find we are need want the my our to".split(" "));
const byWords = (query) => {
  const typed = plain(query).split(/[^a-z0-9]+/).filter((w) => w.length > 1 && !SKIP.has(w));
  if (!typed.length || typed.length > 3) return []; // for a whole sentence single words mislead
  return index
    .map(({ e, words, title }) => {
      let score = 0;
      for (const w of typed) {
        const hit = words.some((x) => x === w) ? 3 : words.some((x) => x.startsWith(w)) ? 2 : 0;
        score += hit + (hit && title.includes(w) ? 1 : 0);
      }
      return { e, score: score - (e.micro ? 0.1 : 0) };
    })
    .filter((x) => x.score >= typed.length)
    .sort((a, b) => b.score - a.score)
    .map((x) => x.e);
};
const input = document.getElementById("find");
const found = document.getElementById("found");
const hint = document.getElementById("find-notice");
const choose = (e, focus = true) => {
  way = Object.fromEntries(ORDER.map((k) => [k, e[k]]));
  if (input.value.trim().split(/\s+/).length >= 3 && !box.value.trim()) box.value = input.value.trim(); // a whole sentence is already a description
  input.value = "";
  found.replaceChildren();
  hint.hidden = true;
  show(focus);
};
const list = (hits, sure = false, special = false) => {
  const typed = input.value.trim();
  document.getElementById("find-state").textContent = typed ? (hits.length ? `${hits.length} ${text.found}` : text.none) : "";
  found.replaceChildren(...hits.map((e, i) => {
    const b = node("button", { type: "button", onclick: () => choose(e) }, node("strong", { textContent: e.micro ? `${e.goal}: ${e.micro}` : e.goal }),
      node("span", { className: "muted", textContent: [text.door[e.door], text.who[e.who], e.area].join(" › ") }));
    if (i === 0 && sure) b.append(node("span", { className: "best", textContent: text.best }));
    b.dataset.door = e.door;
    return node("li", {}, b);
  }));
  if (hits.length) picture({ words: `${hits[0].words} ${typed}`, door: hits[0].door });
  if (typed.length > 2 && !hits.length && !special && big.hidden) found.append(node("li", { className: "muted", textContent: text.none }));
};
const big = document.getElementById("found-project");
const offer = (project, typed) => { // "Wir heiraten in Potsdam": several searches at once
  big.hidden = !project;
  if (!project) return;
  const i = document.documentElement.lang === "en" ? 1 : 0;
  big.href = `/projects/new?kind=${project.id}&text=${encodeURIComponent(typed)}`;
  big.querySelector("strong").textContent = project.title[i];
  picture({ words: project.parts.map((p) => p[0]).join(" ") + " Restaurant Musik", door: "firms" });
  big.querySelector("span").textContent = `${text.together}: ${project.parts.map((p) => p[i]).join(", ")}`;
};
// A town in the sentence: the real one grows behind it.
const behind = document.getElementById("behind"), hero = behind?.parentElement;
let real = null, name = "";
const build = async (town) => {
  if (!behind || (town?.name || "") === name) return;
  name = town?.name || "";
  hero.classList.remove("real");
  real?.stop();
  real = null;
  behind.classList.remove("ready");
  behind.hidden = !name;
  if (!name) return;
  const fresh = behind.querySelector("canvas").cloneNode(); // a stopped canvas cannot draw again
  behind.querySelector("canvas").replaceWith(fresh);
  const { openCity } = await import(`./city.js${new URL(import.meta.url).search}`);
  if (town.name !== name) return;
  real = openCity(behind, { start: town.point, matches: [], far: 820, part: true, url: town.url || "/api/city/{x}/{y}?d=8", v: new URL(import.meta.url).searchParams.get("v") || "", only: town.only || null });
  if (!real) { behind.hidden = true; name = ""; }
};
behind?.addEventListener("city-ready", () => hero.classList.add("real"));

let asked = 0;
let timer, builder;
const thinking = document.getElementById("find-think");
const precise = (best) => { // the more precise goals below a clear answer, those with words from the sentence first
  const said = plain(input.value).split(/[^a-z0-9]+/).filter((w) => w.length > 2 && !SKIP.has(w) && !["und", "oder", "sucht"].includes(w));
  const same = (a, b) => a === b || (Math.min(a.length, b.length) >= 4 && Math.abs(a.length - b.length) <= 3 && (a.startsWith(b) || b.startsWith(a)));
  const general = new Set(index.find((x) => x.e === best).words);
  return index.filter((x) => x.e.micro && x.e.id.startsWith(`${best.id}--`))
    .map((x) => ({ e: x.e, fit: said.filter((w) => x.words.some((y) => y.length > 2 && (!general.has(y) || plain(x.e.micro).split(/[^a-z0-9]+/).includes(y)) && same(w, y))).length }))
    .sort((a, b) => b.fit - a.fit);
};
const known = (answer) => (answer.goals || []).map((g) => byId[g.id]).filter(Boolean);
const think = async (typed, mine) => { // the local language model reads along when the small one is unsure
  thinking.hidden = false;
  let answer = {};
  try { answer = await api("POST", "/api/goals/think", { text: typed }); } catch { /* it was only a second opinion */ }
  if (mine !== asked) return;
  thinking.hidden = true;
  if (known(answer).length && !found.matches(":hover, :focus-within")) list(known(answer)); // never move what somebody is about to click
};
const search = () => {
  const typed = input.value.trim().slice(0, 600);
  const mine = ++asked;
  const words = byWords(typed);
  picture(typed ? { banner: typed.length > 29 ? `… ${typed.slice(-28).replace(/^\S*\s(?=.{8})/, "")}` : typed } : { banner: hello, words: "", door: "firms" });
  clearTimeout(timer);
  hint.hidden = thinking.hidden = true;
  if (typed.length < 2) offer();
  clearTimeout(builder);
  if (typed.length < 2) { build(null); list([]); return; }
  if (words.length) list(words.slice(0, 6));
  timer = setTimeout(async () => {
    let answer = {};
    try { answer = await api("POST", "/api/goals", { text: typed }); } catch { /* without the server the words have to do */ }
    if (mine !== asked) return; // somebody kept typing
    const best = known(answer);
    const sure = Boolean(answer.goals?.[0]?.sure);
    if (sure && !best[0].micro) {
      const below = precise(best[0]);
      best.splice(below[0]?.fit ? 0 : 1, 0, ...below.slice(0, 5).map((x) => x.e));
    }
    builder = setTimeout(() => build(answer.town), 350);
    offer(answer.project, typed);
    list(answer.goals ? best.slice(0, 6) : words.slice(0, 6), sure, Boolean(answer.notice));
    hint.hidden = !answer.notice;
    if (answer.notice) hint.innerHTML = document.querySelector(`template[data-notice="${answer.notice}"]`).innerHTML;
    if (best.length && !sure && typed.split(/\s+/).length > 1) timer = setTimeout(() => think(typed, mine), 800);
  }, 130);
};
input.addEventListener("input", search);
input.addEventListener("keydown", (e) => {
  const all = [...found.querySelectorAll("button")];
  if (e.key === "Enter") { e.preventDefault(); all[0]?.click(); }
  if (e.key === "ArrowDown" && all.length) { e.preventDefault(); all[0].focus(); }
});
found.addEventListener("keydown", (e) => {
  const all = [...found.querySelectorAll("button")];
  const to = all.indexOf(document.activeElement) + (e.key === "ArrowDown" ? 1 : e.key === "ArrowUp" ? -1 : NaN);
  if (Number.isNaN(to)) return;
  e.preventDefault();
  (to < 0 ? input : all[Math.min(to, all.length - 1)]).focus();
});
finder.querySelectorAll("[data-try]").forEach((b) => b.addEventListener("click", () => { input.value = b.textContent; input.focus(); search(); }));
finder.querySelector("[data-use-example]").addEventListener("click", () => { box.value = box.placeholder; box.focus(); });

const before = byId[chosen];
if (before) choose(before, false); else show(false);
