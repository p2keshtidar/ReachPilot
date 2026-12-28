// The assistant: a conversation that goes along from page to page. It listens and speaks on this computer, or simply reads and writes.
import * as voice from "./voice.js";

const de = document.documentElement.lang === "de";
const say = (german, english) => (de ? german : english);
const lang = de ? "de" : "en";
const make = (tag, props = {}, ...children) => { const n = Object.assign(document.createElement(tag), props); n.append(...children); return n; };
const KEY = `reachpilot-talk${document.body.dataset.who || ""}`; // two people at one computer have two conversations
let memory = { open: false, log: [], ctx: {}, wait: 0, todo: [], loud: true };
try { memory = { ...memory, ...JSON.parse(sessionStorage.getItem(KEY)) }; } catch { /* a new conversation */ }
const keep = () => { memory.log = memory.log.slice(-40); try { sessionStorage.setItem(KEY, JSON.stringify(memory)); } catch { /* private window */ } };
const page = +document.body.dataset.campaign || 0, onList = Boolean(document.querySelector(".matches"));

// --- the panel ---------------------------------------------------------------------------------------------------------------------------------
const ICON = { mic: "M12 15a3.500 3.500 0 0 0 3.500-3.500v-5a3.500 3.500 0 1 0-7 0v5A3.500 3.500 0 0 0 12 15Zm6-3.500a6 6 0 0 1-12 0M12 17.500V21m-3.500 0h7", send: "M4 12h15m-6-6 6 6-6 6", loud: "M4 9.500v5h3.500L12 18.500v-13L7.500 9.500ZM15.500 9a4.200 4.200 0 0 1 0 6m2.500-8.500a8 8 0 0 1 0 11", mute: "M4 9.500v5h3.500L12 18.500v-13L7.500 9.500ZM16 9.500l5 5m0-5-5 5", close: "M6 6l12 12M18 6 6 18" };
const icon = (name) => { const s = document.createElementNS("http://www.w3.org/2000/svg", "svg"); s.setAttribute("viewBox", "0 0 24 24"); s.setAttribute("aria-hidden", "true"); s.innerHTML = `<path d="${ICON[name]}"/>`; return s; };
const key = (name, label, cls = "") => { const b = make("button", { type: "button", className: `talk-key ${cls}`, title: label }, icon(name)); b.setAttribute("aria-label", label); return b; };
const opener = make("button", { type: "button", className: "talk-open" }, icon("mic"), make("span", { textContent: say("Sag es mir", "Tell me") }));
const log = make("div", { className: "talk-log" }), chips = make("div", { className: "talk-chips" });
log.setAttribute("role", "log");
const input = make("input", { type: "text", maxLength: 600, autocomplete: "off", placeholder: say("Schreib oder sprich …", "Write or speak …") });
input.setAttribute("aria-label", say("Nachricht an den Assistenten", "Message to the assistant"));
const mic = key("mic", say("Sprechen", "Speak"), "mic"), sound = key("loud", "", "plain"), shut = key("close", say("Schließen", "Close"), "plain");
const form = make("form", { className: "talk-form" }, input, key("send", say("Senden", "Send")), mic);
form.children[1].type = "submit";
const panel = make("section", { className: "talk", hidden: true }, make("header", {}, make("strong", { textContent: say("Assistent", "Assistant") }), sound, shut), log, chips, form);
panel.setAttribute("aria-label", say("Assistent", "Assistant"));
document.body.append(opener, panel);

const bubble = (item) => {
  const b = make("div", { className: `bubble ${item.me ? "me" : "app"}` });
  if (item.html) b.innerHTML = item.html; else b.textContent = item.text; // html comes only from the texts of the app itself
  log.append(b);
  log.scrollTop = log.scrollHeight;
  return b;
};
const offer = (options = []) => { chips.replaceChildren(...options.map((o) => make("button", { type: "button", className: "chip", textContent: o.text, onclick: () => { hush(); spoken = false; send(o.say || o.text, o.text); } }))); log.scrollTop = log.scrollHeight; };
const add = (item) => { memory.log.push(item); keep(); bubble(item); };
const loudness = () => { sound.replaceChildren(icon(memory.loud ? "loud" : "mute")); sound.setAttribute("aria-label", memory.loud ? say("Vorlesen ausschalten", "Do not read aloud") : say("Vorlesen einschalten", "Read aloud")); sound.title = sound.ariaLabel; };
const open = (on, focus = true) => {
  memory.open = on;
  keep();
  panel.hidden = !on;
  opener.hidden = on;
  document.documentElement.classList.toggle("talking", on);
  if (on && !memory.log.length) send("", "", true);
  if (on && focus) input.focus({ preventScroll: true });
  if (!on) { hush(); voice.stopListening(false); if (focus) opener.focus({ preventScroll: true }); }
};

// --- one turn ------------------------------------------------------------------------------------------------------------------------------------
let busy = false, spoken = false;
const context = () => ({ lang, page: page || memory.ctx.page || 0, org: +document.body.dataset.org || memory.ctx.org || 0, asking: memory.ctx.asking || "", wish: memory.ctx.wish || "", concept: memory.ctx.concept || "", queue: memory.ctx.queue || [] });
async function send(text, shown = text, quiet = false, extra = {}) {
  if (busy) return;
  busy = true;
  if (!quiet) add({ me: true, text: shown });
  offer();
  const dots = log.appendChild(make("div", { className: "bubble app dots" }, make("i"), make("i"), make("i")));
  log.scrollTop = log.scrollHeight;
  if (!page && text && window.scene) window.scene.set({ words: `${memory.ctx.wish || ""} ${text}` }); // the town listens too
  let a;
  const again = text.startsWith("__again ");
  try { a = await api("POST", again ? "/api/talk/again" : "/api/talk", { ...context(), ...extra, text: again ? text.slice(8) : text }); } catch (e) { a = { say: e.message || say("Das hat nicht geklappt.", "That did not work."), options: [], act: [], go: "" }; }
  dots.remove();
  busy = false;
  memory.ctx = { page: context().page, org: a.org || memory.ctx.org || 0, asking: a.asking || "", wish: a.wish || "", concept: a.concept || "", queue: a.queue || [] };
  memory.options = a.options || [];
  memory.hands = spoken; // whoever speaks wants to go on speaking
  add({ text: a.say, html: a.html || "" });
  offer(a.options);
  const talking = speak(a.say);
  const away = act(a.act || [], a.go);
  if (away) { keep(); await Promise.race([talking, new Promise((r) => setTimeout(r, memory.loud && spoken ? 2600 : 350))]); location.href = away; return; }
  await talking;
  if (spoken && !panel.hidden && (a.asking || a.options?.length)) listen();
}

// What the page has to do. Returns the address of another page if it has to be done there.
function act(list, go) {
  let away = go || "";
  for (const a of list) {
    const here = a.page === undefined || a.page === page;
    if (a.do === "wait") { memory.wait = a.page; continue; }
    if (a.do === "city") {
      const i = window.city?.stops.findIndex((s) => s.id === a.id) ?? -1;
      if (i >= 0) window.city.show(i); else away = `/campaigns/${a.page}/city?at=${a.id}`;
    } else if (a.do === "cheer") window.scene?.cheer(8);
    else if (a.do === "reload") { if (!away) setTimeout(() => { keep(); location.reload(); }, 1500); }
    else if (onList && here) perform(a);
    else if (window.city && a.ids?.length) { const i = window.city.stops.findIndex((s) => s.id === a.ids[0]); if (i >= 0) window.city.show(i); }
    else { memory.todo.push(a); away ||= `/campaigns/${a.page || context().page}`; }
  }
  return away && new URL(away, location.href).href !== location.href ? away : "";
}
function perform(a) {
  if (a.do === "only") document.dispatchEvent(new CustomEvent("talk-only", { detail: a.ids }));
  if (a.do === "deck") document.querySelector("[data-deck]")?.click();
  const first = a.ids?.length ? document.getElementById(`match-${a.ids[0]}`) : null;
  if (first) {
    first.scrollIntoView({ block: "center", behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
    first.classList.add("told");
    setTimeout(() => first.classList.remove("told"), 2600);
  } else if (a.do === "only") document.querySelector(".matches")?.scrollIntoView({ block: "start", behavior: "smooth" });
}

// --- hearing and speaking, see voice.js --------------------------------------------------------------------------------------------------------------------
const hush = () => { voice.hush(); panel.classList.remove("speaking"); };
async function speak(text) {
  if (!memory.loud || !spoken || !text) return;
  panel.classList.add("speaking");
  await voice.speak(text, { lang });
  panel.classList.remove("speaking");
}
async function listen() {
  if (voice.listening()) { voice.stopListening(true); return; }
  hush();
  const v = await voice.abilities(lang);
  if (!v.hear) { setUp(v); return; }
  const usual = say("Schreib oder sprich …", "Write or speak …");
  const heard = await voice.listen({
    lang, page: context().page,
    started: () => { mic.classList.add("on"); panel.classList.add("listening"); input.placeholder = say("Ich höre zu …", "I am listening …"); },
    level: (x) => mic.style.setProperty("--level", x.toFixed(2)),
    ended: () => { mic.classList.remove("on"); panel.classList.remove("listening"); input.placeholder = say("Einen Moment …", "One moment …"); },
    refused: () => add({ text: say("Ich darf das Mikrofon nicht benutzen. Erlaube es bitte im Browser, oder schreib mir.", "I may not use the microphone. Please allow it in the browser, or write to me.") }),
  }).catch(() => ({ text: "" }));
  input.placeholder = usual;
  if (!heard) return;
  spoken = true;
  if (heard.text) await send(heard.text); else add({ text: say("Ich habe nichts verstanden. Versuch es bitte noch einmal.", "I did not catch that. Please try again.") });
}
function setUp(v) { // the first time: what is missing, and one button that gets it
  if (!v.installed?.hear) { add({ text: say("Zum Zuhören fehlt noch ein Paket: pip install -e \".[voice]\". Bis dahin schreib mir einfach.", "A package is missing for listening: pip install -e \".[voice]\". Until then just write to me.") }); return; }
  const wait = async () => {
    for (;;) {
      await new Promise((r) => setTimeout(r, 2500));
      const now = await voice.abilities(lang, true);
      if (now.state === "loading") continue;
      add({ text: now.hear ? say("Fertig. Jetzt höre ich dich. Drück auf das Mikrofon.", "Done. Now I can hear you. Press the microphone.") : say("Das Laden hat nicht geklappt. Prüfe die Internetverbindung.", "Loading did not work. Check the internet connection.") });
      return;
    }
  };
  if (v.state === "loading") { add({ text: say("Die Sprachmodelle laden noch.", "The voice models are still loading.") }); wait(); return; }
  add({ text: say("Damit ich dich verstehe, lade ich einmalig Sprachmodelle, etwa 600 MB. Danach bleibt alles, was du sagst, auf diesem Computer.", "To understand you I load voice models once, about 600 MB. After that everything you say stays on this computer.") });
  chips.replaceChildren(make("button", { type: "button", className: "chip", textContent: say("Jetzt laden", "Load now"), onclick: async () => { offer(); await api("POST", "/api/voice"); voice.forget(); add({ text: say("Ich lade. Das dauert ein paar Minuten, du kannst weiterarbeiten.", "Loading. This takes a few minutes, you can go on working.") }); wait(); } }));
}

// --- hands ---------------------------------------------------------------------------------------------------------------------------------------------------
opener.addEventListener("click", () => open(true));
shut.addEventListener("click", () => open(false));
sound.addEventListener("click", () => { memory.loud = !memory.loud; if (!memory.loud) hush(); loudness(); keep(); });
mic.addEventListener("click", listen);
form.addEventListener("submit", (e) => { e.preventDefault(); const text = input.value.trim(); if (!text) return; input.value = ""; spoken = false; hush(); send(text); });
document.addEventListener("keydown", (e) => {
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") { e.preventDefault(); open(panel.hidden); }
  if (e.key === "Escape" && !panel.hidden && panel.contains(document.activeElement)) open(false);
});
const find = document.getElementById("find");
if (find) { // on the start page the field for the sentence has a microphone too
  const b = key("mic", say("Sag es mir", "Tell me"), "find-mic");
  find.after(b);
  b.addEventListener("click", () => { open(true, false); listen(); });
}

// --- the conversation goes on on the new page ------------------------------------------------------------------------------------------------------------------
loudness();
memory.log.forEach(bubble);
offer(memory.options);
spoken = Boolean(memory.hands);
if (memory.open) open(true, false);
log.scrollTop = log.scrollHeight;
const todo = memory.todo;
memory.todo = [];
if (onList) todo.forEach(perform);
if (memory.wait && memory.wait === page && !document.querySelector("[data-live], [data-poll]")) {
  memory.wait = 0;
  setTimeout(() => send("", "", true, { arrived: true, asking: "", org: 0 }), 600);
}
keep();
window.talk = { open, send, get memory() { return memory; } };
