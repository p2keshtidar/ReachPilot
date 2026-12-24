// A conversation to practise: a face that listens and speaks, and a review made of what was really said.
import * as voice from "./voice.js";

const root = document.getElementById("train"), data = JSON.parse(document.getElementById("train-data").textContent), W = data.words;
const lang = document.documentElement.lang === "de" ? "de" : "en";
const make = (tag, props = {}, ...children) => { const n = Object.assign(document.createElement(tag), props); n.append(...children); return n; };
const pick = root.querySelector("[data-pick]"), stage = root.querySelector("[data-stage]"), after = root.querySelector("[data-review]");
const lines = stage.querySelector(".train-lines"), form = stage.querySelector("[data-say]"), field = form.querySelector("input"), mic = form.querySelector("[data-mic]"), state = stage.querySelector("[data-state]");
let scene, mood, talk = [], round = 0, over = false;

// --- the face -------------------------------------------------------------------------------------------------------------------------------------
const LOOKS = [ // skin, hair, jacket, haircut
  ["#f0c3a0", "#5a3a26", "#2350c8", "M52 78C44 30 76 18 104 20c34 0 52 20 46 60-4-16-12-26-26-30-22 8-46 6-58 2-8 6-12 14-14 26Z"],
  ["#d9a27c", "#1f1a22", "#7a2f5d", "M48 92C36 36 70 14 102 16c36 2 58 26 50 78 6 26 2 44-6 52 0-30-2-60-14-78-26 4-50-2-64-10-12 20-14 50-14 82-10-12-12-30-6-48Z"],
  ["#8a5a3c", "#15110f", "#17734a", "M52 72c-4-34 20-52 50-52s54 18 48 52c-6-14-14-22-24-26-18 4-34 4-50 0-10 4-18 12-24 26Z"],
  ["#f3cdb0", "#c9803a", "#8a5a00", "M46 96C36 40 66 14 100 14s64 24 54 82c-4 10-6 14-10 18 0-24-4-42-14-52-20 2-40-2-54-12-10 14-16 34-16 62-6-4-10-8-14-16Z"],
];
const face = (n, how) => {
  const [skin, hair, coat, cut] = LOOKS[n % LOOKS.length], brow = { friendly: [0, -2], busy: [4, 1], critical: [9, 3] }[how];
  return `<svg viewBox="0 0 200 230"><g class="body"><path d="M18 230c2-46 34-62 82-62s80 16 82 62Z" fill="${coat}"/><path d="M82 150h36v26c-8 12-28 12-36 0Z" fill="${skin}" style="filter:brightness(.9)"/><path d="M76 170l24 22 24-22 10 8-34 40-34-40Z" fill="#fff"/></g>
    <g class="head"><ellipse cx="50" cy="104" rx="8" ry="13" fill="${skin}"/><ellipse cx="150" cy="104" rx="8" ry="13" fill="${skin}"/><path d="M52 84c0-34 20-52 48-52s48 18 48 52c0 46-20 82-48 82S52 130 52 84Z" fill="${skin}"/>
    <path d="${cut}" fill="${hair}"/>
    <g class="eyes"><ellipse cx="80" cy="98" rx="5.500" ry="7"/><ellipse cx="120" cy="98" rx="5.500" ry="7"/></g>
    <g fill="none" stroke="${hair}" stroke-width="4.500" stroke-linecap="round"><path d="M70 83q10-6 20 0" transform="rotate(${brow[0]} 80 83) translate(0 ${brow[1]})"/><path d="M110 83q10-6 20 0" transform="rotate(${-brow[0]} 120 83) translate(0 ${brow[1]})"/></g>
    <path d="M100 102q-7 16 2 18" fill="none" stroke="#000" stroke-opacity=".22" stroke-width="3" stroke-linecap="round"/>
    <g class="mouth" transform="translate(100 138)"><path class="lips" d="${how === "friendly" ? "M-16-3q16 11 32 0" : how === "busy" ? "M-13 0h26" : "M-14 3q14-8 28 0"}" fill="none" stroke="#7a2b2b" stroke-width="4" stroke-linecap="round"/><ellipse class="open" rx="13" ry="10" fill="#5b1a1f"/></g></g></svg>`;
};
const mouth = (x) => stage.style.setProperty("--open", x.toFixed(2));

// --- the conversation --------------------------------------------------------------------------------------------------------------------------------
const show = (me, text) => {
  lines.append(make("div", { className: `bubble ${me ? "me" : "app"}`, textContent: text }));
  lines.scrollTop = lines.scrollHeight;
};
const theirs = async (text, turn) => {
  talk.push({ me: false, text });
  show(false, text);
  stage.classList.add("speaking");
  const spoke = await voice.speak(text, { lang, pace: data.pace[mood], level: mouth });
  if (!spoke) for (let i = 0; i < Math.min(26, text.length / 5) && turn === round; i++) { mouth(0.25 + Math.random() * 0.6); await new Promise((r) => setTimeout(r, 90)); } // no voice: the mouth moves all the same
  mouth(0);
  stage.classList.remove("speaking");
};
const mine = async (text, seconds = 0) => {
  if (!text || over || stage.classList.contains("thinking")) return;
  const turn = round;
  voice.hush();
  talk.push({ me: true, text, seconds });
  show(true, text);
  stage.classList.add("thinking");
  state.textContent = W.wait;
  let r;
  try { r = await api("POST", "/api/train/line", { scene, mood, org: data.org, lang, lines: talk }); } catch (e) { toast(e.message, true); r = null; }
  stage.classList.remove("thinking");
  state.textContent = "";
  if (!r || turn !== round) return;
  over = r.over;
  await theirs(r.say, turn);
  if (turn !== round) return;
  if (over) { state.textContent = W.over; setTimeout(() => turn === round && finish(), 900); } else if (seconds) hear(); // whoever speaks goes on speaking
};
const hear = async () => {
  if (voice.listening()) { voice.stopListening(true); return; }
  const v = await voice.abilities(lang), turn = round;
  if (!v.hear) { state.textContent = W.novoice; field.focus(); return; }
  voice.hush();
  const heard = await voice.listen({
    lang, patience: 12, pause: 1.4,
    started: () => { stage.classList.add("listening"); mic.textContent = W.stop; state.textContent = W.listen; },
    level: (x) => mic.style.setProperty("--level", x.toFixed(2)),
    ended: () => { stage.classList.remove("listening"); mic.textContent = W.speak; state.textContent = W.wait; },
    refused: () => { state.textContent = W.novoice; },
  }).catch(() => null);
  if (turn !== round) return;
  state.textContent = heard && !heard.text ? W.none : "";
  if (heard?.text) mine(heard.text, heard.seconds);
};
const begin = async () => {
  round++;
  voice.hush();
  voice.stopListening(false);
  Object.assign(stage.dataset, { mood });
  talk = [];
  over = false;
  lines.replaceChildren();
  state.textContent = "";
  pick.hidden = after.hidden = true;
  stage.hidden = false;
  document.documentElement.classList.add("training");
  scrollTo(0, 0);
  stage.querySelector(".train-face").innerHTML = face(data.scenes[scene].face, mood);
  stage.querySelector(".train-who strong").textContent = data.scenes[scene].title;
  stage.querySelector("[data-mood]").textContent = data.moods[mood];
  field.focus({ preventScroll: true });
  const turn = round;
  voice.audio().resume();
  await theirs(data.scenes[scene].open[mood], turn);
};

// --- the review ---------------------------------------------------------------------------------------------------------------------------------------
async function finish() {
  round++;
  voice.hush();
  voice.stopListening(false);
  let r;
  try { r = await api("POST", "/api/train/review", { scene, mood, org: data.org, lang, lines: talk }); } catch (e) { toast(e.message, true); return; }
  stage.hidden = true;
  after.hidden = false;
  document.documentElement.classList.remove("training");
  after.querySelector(".train-points").replaceChildren(...r.points.map((p) => make("li", { className: p.met ? "yes" : "no" }, make("strong", { textContent: p.said }), make("span", { textContent: p.met ? `„${p.quote}“` : p.tip }))));
  after.querySelector(".train-numbers").replaceChildren(...r.numbers.flatMap(([name, value]) => [make("div", {}, make("dd", { textContent: value }), make("dt", { textContent: name }))]));
  const words = Object.entries(r.fillers).sort((a, b) => b[1] - a[1]);
  after.querySelector("[data-fillers]").replaceChildren(...(words.length ? [make("h3", { textContent: W.fillers }), make("p", { textContent: words.map(([w, n]) => `${w.replace("aehm", "ähm").replace("aeh", "äh").replace("oeh", "öh")} (${n})`).join(", ") })] : []));
  after.querySelector("[data-better]").replaceChildren(...(r.better.length ? [make("h3", { textContent: W.better }), ...r.better.map(([old, now]) => make("div", { className: "train-better" }, make("p", { className: "muted", textContent: `„${old}“` }), make("p", { textContent: `„${now}“` })))] : []));
  after.focus({ preventScroll: true });
  after.scrollIntoView({ block: "start" });
  if (r.points.every((p) => p.met)) toast("✓");
}

pick.addEventListener("submit", (e) => { e.preventDefault(); scene = pick.elements.scene.value; mood = pick.elements.mood.value; begin(); });
form.addEventListener("submit", (e) => { e.preventDefault(); const text = field.value.trim(); field.value = ""; mine(text); });
mic.addEventListener("click", hear);
stage.querySelector("[data-end]").addEventListener("click", () => { if (talk.some((x) => x.me)) finish(); else { round++; voice.hush(); stage.hidden = true; pick.hidden = false; document.documentElement.classList.remove("training"); } });
after.querySelector("[data-again]").addEventListener("click", begin);
after.querySelector("[data-other]").addEventListener("click", () => { after.hidden = true; pick.hidden = false; });
