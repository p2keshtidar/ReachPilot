// Shared by all pages: calls to the API, short messages, tabs, copy buttons, small forms.
async function api(method, url, body) {
  const r = await fetch(url, { method, headers: body ? { "Content-Type": "application/json" } : {}, body: body ? JSON.stringify(body) : undefined });
  const data = r.headers.get("content-type")?.includes("json") ? await r.json() : await r.text();
  if (r.status === 401) location.href = `/login?next=${encodeURIComponent(location.pathname + location.search)}`; // the login has ended
  if (!r.ok) throw new Error(typeof data === "string" ? data : typeof data.detail === "string" ? data.detail : "Das hat nicht geklappt. Prüfe deine Eingabe.");
  return data;
}

function toast(message, bad = false) {
  document.querySelector(".toast")?.remove();
  const t = Object.assign(document.createElement("div"), { className: bad ? "toast bad" : "toast", textContent: message });
  t.setAttribute("role", bad ? "alert" : "status");
  document.body.append(t);
  setTimeout(() => t.remove(), bad ? 6000 : 2500);
}

document.addEventListener("click", async (e) => {
  const b = e.target.closest("[data-api]");
  if (b) {
    e.preventDefault();
    if (b.dataset.confirm && !confirm(b.dataset.confirm)) return;
    b.disabled = true;
    try {
      const body = b.dataset.body ? JSON.parse(b.dataset.body) : undefined;
      const res = await api(b.dataset.method || "POST", b.dataset.api, body);
      if (b.dataset.report && res) {
        const out = document.querySelector(b.dataset.report);
        out.textContent = Object.entries(res).map(([k, v]) => `${k}: ${v}`).join("   ");
      }
      if (b.dataset.said) toast(b.dataset.said);
      if (b.dataset.go) location.href = b.dataset.go;
      else if (!b.dataset.stay) { keepPlace(b); location.reload(); }
    } catch (err) { toast(err.message, true); } finally { b.disabled = false; }
  }
  const tab = e.target.closest("[role=tab]");
  if (tab) {
    const list = tab.closest("[role=tablist]");
    list.querySelectorAll("[role=tab]").forEach((t) => t.setAttribute("aria-selected", t === tab));
    document.querySelectorAll(".tabpanel").forEach((p) => (p.hidden = p.id !== tab.getAttribute("aria-controls")));
  }
  const copy = e.target.closest("[data-copy]");
  if (copy) {
    const el = document.querySelector(copy.dataset.copy);
    await navigator.clipboard.writeText(el.value ?? el.textContent);
    const old = copy.textContent;
    copy.textContent = copy.dataset.done || "✓";
    setTimeout(() => (copy.textContent = old), 1500);
  }
});

// Places to fill in, right in the text: a click marks the whole place, and once something else stands there it looks like the rest.
document.addEventListener("focusin", (e) => { if (e.target.matches?.(".gap")) getSelection().selectAllChildren(e.target); });
document.addEventListener("input", (e) => { if (e.target.matches?.(".gap")) e.target.classList.toggle("filled", !/^\[.*\]$/.test(e.target.textContent)); });

document.addEventListener("change", async (e) => {
  const s = e.target.closest("select[data-contact]");
  if (s) {
    await api("PATCH", `/api/contacts/${s.dataset.contact}`, { legal_basis: s.value });
    location.reload();
  }
});

// Intake form: suggestions from the model. A click adds one to its field; nothing is added on its own.
const box = document.querySelector("[data-assist]:not([hidden])");
if (box) {
  const form = document.querySelector("form.intake");
  const text = box.querySelector("[data-text]").dataset;
  const state = box.querySelector("[data-state]");
  const again = box.querySelector("[data-again]");
  const list = (name, sep = /[,;\n]/) => (form.elements[name]?.value || "").split(sep).map((x) => x.trim()).filter(Boolean);
  const HOW = { industries: ["kind"], nice_to_have: ["nice"], must_have: ["any", "all", "one"] };
  const picks = (name) => [...form.querySelectorAll(".asks[data-how] .choice input")].filter((x) => HOW[name]?.includes(x.closest(".asks").dataset.how));
  const both = (name, sep) => [...picks(name).filter((x) => x.checked && x.value).map((x) => x.value), ...list(name, sep)];
  const load = async () => {
    state.textContent = text.wait;
    again.hidden = true;
    box.querySelector("[data-chips]").replaceChildren();
    box.querySelector("[data-warnings]").replaceChildren();
    let r;
    try {
      r = await api("POST", box.dataset.assist, {
        offer_summary: form.elements.offer_summary.value, job_titles: list("job_titles"), industries: both("industries"), regions: list("regions"),
        must_have: both("must_have", /\n/), nice_to_have: both("nice_to_have"), keywords: list("keywords"),
        employment_type: form.elements.employment_type?.value || "", radius_km: parseInt(form.elements.radius_km.value) || 25, details: form.elements.details.value,
      });
    } catch { state.textContent = text.failed; again.hidden = false; return; }
    again.hidden = false;
    state.textContent = r.suggestions.length || r.warnings.length ? text.done : text.none;
    for (const w of r.warnings) box.querySelector("[data-warnings]").append(Object.assign(document.createElement("li"), { textContent: w }));
    const groups = {};
    for (const s of r.suggestions) {
      if (!groups[s.field]) {
        groups[s.field] = Object.assign(document.createElement("div"), { className: "group" });
        groups[s.field].append(Object.assign(document.createElement("div"), { className: "small muted", textContent: text[s.field] || s.field }));
        box.querySelector("[data-chips]").append(groups[s.field]);
      }
      const chip = Object.assign(document.createElement("button"), { type: "button", className: "chip", textContent: "+ " + s.value + " " });
      if (s.note) chip.append(Object.assign(document.createElement("small"), { textContent: s.note }));
      chip.addEventListener("click", () => {
        const button = picks(s.field).find((x) => x.value === s.value), input = button || form.elements[s.field];
        if (button) button.checked = true;
        else input.value = [...list(s.field), s.value].join(", ");
        input.dispatchEvent(new Event("input", { bubbles: true })); // the route above shows the new answer
        const near = chip.nextElementSibling || (chip.previousElementSibling?.matches("button") ? chip.previousElementSibling : again); // the keyboard stays where it is
        chip.remove();
        near.focus();
      });
      groups[s.field].append(chip);
    }
  };
  again.addEventListener("click", load);
  load();
}

// How many companies the open data hold for the form as it is: counted again after every change.
const counting = document.querySelector("form[data-places]");
if (counting) {
  const split = (name) => (counting.elements[name]?.value || "").split(/[,;\n]/).map((x) => x.trim()).filter(Boolean);
  const kinds = () => [...[...counting.querySelectorAll('.asks[data-how="kind"] input:checked')].map((x) => x.value), ...split("industries")];
  let timer, tries = 0;
  const ask = async () => {
    let r;
    try {
      r = await api("POST", counting.dataset.places, { industries: kinds(), regions: split("regions"),
        radius_km: Math.min(Math.max(parseInt(counting.elements.radius_km.value) || 50, 1), 200), small_only: !!counting.elements.small_only?.checked });
    } catch { return; }
    for (const out of counting.querySelectorAll("[data-many]")) {
      const n = r[out.dataset.many];
      out.textContent = n === null || n === undefined ? "" : counting.dataset.one.replace("%s", n.toLocaleString(document.documentElement.lang));
    }
    if (Object.values(r).includes(null) && tries++ < 12) timer = setTimeout(ask, 1500); // the archives are still being loaded
  };
  counting.addEventListener("input", (e) => {
    if (!["industries", "regions", "radius_km", "small_only"].includes(e.target.name) && !e.target.closest('.asks[data-how="kind"]')) return;
    clearTimeout(timer);
    timer = setTimeout(ask, 350);
  });
  ask();
}

// Shorter, friendlier, more formal: the new text replaces the old one, one click brings it back.
document.querySelectorAll("[data-rewrite]").forEach((bar) => {
  const area = document.querySelector(bar.dataset.rewrite);
  const undo = bar.querySelector("[data-undo]");
  let before = "";
  const put = (text) => { area.value = text; area.dispatchEvent(new Event("input")); };
  bar.querySelectorAll("button[value]").forEach((b) => b.addEventListener("click", async () => {
    bar.classList.add("busy");
    bar.querySelectorAll("button").forEach((x) => (x.disabled = true));
    try {
      const r = await api("POST", "/api/rewrite", { text: area.value, style: b.value, address: bar.dataset.address });
      if (r.text) { before = area.value; put(r.text); undo.hidden = false; }
    } catch (err) { toast(err.message, true); }
    bar.classList.remove("busy");
    bar.querySelectorAll("button").forEach((x) => (x.disabled = false));
  }));
  undo.addEventListener("click", () => { put(before); undo.hidden = true; });
});

// Posting plan: count characters while typing, save changed texts, move posts to another day.
document.querySelectorAll("[data-day]").forEach((field) => field.addEventListener("change", async () => {
  if (!field.value) return;
  try { await api("PATCH", `/api/posts/${field.dataset.day}`, { day: field.value }); location.reload(); } catch (err) { toast(err.message, true); }
}));
document.querySelectorAll("[data-post]").forEach((card) => {
  const area = card.querySelector("textarea");
  const save = card.querySelector("[data-save-post]");
  const grow = () => { // browsers without field-sizing
    if (CSS.supports("field-sizing", "content")) return;
    area.style.height = "auto";
    area.style.height = `${area.scrollHeight + 4}px`;
  };
  grow();
  area.addEventListener("input", () => { card.querySelector("[data-count]").textContent = area.value.length; grow(); });
  save.addEventListener("click", async () => {
    const old = save.textContent;
    try { await api("PATCH", `/api/posts/${card.dataset.post}`, { text: area.value }); save.textContent = "✓"; } catch (err) { toast(err.message, true); }
    setTimeout(() => (save.textContent = old), 1500);
  });
});

// Where the user stands with an organisation, on every page
document.addEventListener("change", async (e) => {
  const s = e.target.closest("select[data-track]");
  if (!s) return;
  try {
    await api("PUT", `/api/orgs/${s.dataset.track}/track`, { state: s.value });
    s.dataset.value = s.value;
    const row = s.closest("[data-state]");
    if (row) row.dataset.state = s.value;
    if (s.value === "won") { window.scene?.cheer(8); if (s.dataset.reload) await new Promise((r) => setTimeout(r, window.scene ? 2600 : 0)); } // a yes is worth a firework
    if (s.dataset.reload) location.reload(); else toast("✓");
  } catch (err) { s.value = s.dataset.value; toast(err.message, true); }
});
document.getElementById("save-msg")?.addEventListener("click", async (e) => {
  e.preventDefault();
  const old = e.target.textContent;
  try {
    await api("PATCH", `/api/messages/${e.target.dataset.id}`, { subject: document.getElementById("subject").value, body: document.getElementById("body").value });
    e.target.textContent = e.target.dataset.done;
    setTimeout(() => (e.target.textContent = old), 1500);
  } catch (err) { toast(err.message, true); }
});

// Small forms that go to the API: the names of the fields are the names of the values.
document.querySelectorAll("form[data-json]").forEach((form) => form.addEventListener("submit", async (e) => {
  e.preventDefault();
  try {
    const made = await api(form.dataset.method || "POST", form.dataset.json, Object.fromEntries(new FormData(form)));
    if (form.dataset.open) location.href = form.dataset.open + made.id;
    else if (form.dataset.done) toast(form.dataset.done); else location.reload();
  } catch (err) { toast(err.message, true); }
}));

// A company sets itself up: its website is read once, then its page opens.
document.querySelectorAll("form[data-firm-site]").forEach((form) => form.addEventListener("submit", async (e) => {
  e.preventDefault();
  const state = form.querySelector("[data-firm-state]"), before = state.textContent;
  const button = form.querySelector("button");
  state.textContent = form.dataset.busy;
  button.disabled = true;
  try { location.href = `/firm/${(await api("POST", "/api/firms", { website: form.elements.website.value })).id}`; }
  catch (err) { toast(err.message, true); state.textContent = before; button.disabled = false; }
}));

// Comments on a post the user copied: hand-made ones at once, the version of the language model a little later. All stay editable.
document.querySelectorAll("form[data-comment]").forEach((form) => form.addEventListener("submit", async (e) => {
  e.preventDefault();
  const post = form.querySelector("textarea").value, list = form.querySelector("[data-answers]"), wait = form.querySelector("[data-wait]");
  const add = (text) => {
    const area = Object.assign(document.createElement("textarea"), { className: "short", value: text });
    area.setAttribute("aria-label", list.dataset.label);
    const copy = Object.assign(document.createElement("button"), { type: "button", className: "secondary", textContent: list.dataset.copyText });
    copy.addEventListener("click", async () => { await navigator.clipboard.writeText(area.value); copy.textContent = list.dataset.done; setTimeout(() => (copy.textContent = list.dataset.copyText), 1500); });
    const item = document.createElement("li");
    item.append(area, copy);
    list.append(item);
  };
  try {
    const first = await api("POST", "/api/comment", { post });
    if (!first.texts) return;
    list.replaceChildren();
    first.texts.forEach(add);
    wait.hidden = false;
    const more = await api("POST", "/api/comment", { post, model: true });
    more.texts.forEach(add);
  } catch (err) { toast(err.message, true); }
  wait.hidden = true;
}));

// Is the language model there? Asked once per page, only where it matters.
const ai = document.querySelector("[data-ai]");
if (ai) {
  api("GET", "/api/status").then((s) => {
    ai.hidden = s.ok && ai.dataset.ai === "start";
    ai.classList.toggle("ok", s.ok);
    const line = ai.querySelector("[data-ai-line]");
    if (line) line.textContent = `${s.ok ? ai.dataset.ok : ai.dataset.off}: ${s.model}`;
    ai.querySelector("[data-ai-help]").textContent = s.help;
  }).catch(() => {});
}

// After a reload the keyboard focus would be back at the top of the page: put it back on the same button.
const PLACE = "reachpilot-place";
function keepPlace(b) {
  const same = [...document.querySelectorAll("[data-api]")].filter((x) => x.dataset.api === b.dataset.api);
  try { sessionStorage.setItem(PLACE, JSON.stringify([location.pathname, b.dataset.api, same.indexOf(b)])); } catch { /* private window */ }
}
try {
  const [path, target, nr] = JSON.parse(sessionStorage.getItem(PLACE)) || [];
  sessionStorage.removeItem(PLACE);
  if (path === location.pathname) [...document.querySelectorAll("[data-api]")].filter((x) => x.dataset.api === target)[nr]?.focus({ preventScroll: true });
} catch { /* nothing stored */ }

// A choice that fills a text field, as long as nobody has written in it
document.querySelectorAll("select[data-fills]").forEach((choice) => {
  const box = document.getElementById(choice.dataset.fills);
  box.addEventListener("input", () => { box.dataset.own = "1"; });
  choice.addEventListener("change", () => { if (!box.dataset.own) box.value = choice.selectedOptions[0].dataset.text; });
});

// Tabs: arrow keys move between them, the Tab key goes on to the content
document.querySelectorAll("[role=tablist]").forEach((list) => {
  const tabs = [...list.querySelectorAll("[role=tab]")];
  const reach = () => tabs.forEach((t) => (t.tabIndex = t.getAttribute("aria-selected") === "true" ? 0 : -1));
  if (!tabs.some((t) => t.getAttribute("aria-selected") === "true")) return;
  reach();
  list.addEventListener("click", () => setTimeout(reach));
  list.addEventListener("keydown", (e) => {
    const at = tabs.indexOf(document.activeElement);
    const to = { ArrowRight: at + 1, ArrowLeft: at - 1, Home: 0, End: tabs.length - 1 }[e.key];
    if (to === undefined || at < 0) return;
    e.preventDefault();
    const next = tabs[(to + tabs.length) % tabs.length];
    next.focus();
    next.click();
  });
});

// "/" jumps to the first search field, as on many websites
document.addEventListener("keydown", (e) => {
  if (e.key !== "/" || e.ctrlKey || e.metaKey || e.altKey || e.target.closest("input, textarea, select")) return;
  const field = document.querySelector('input[type="search"]');
  if (field) { e.preventDefault(); field.focus(); }
});

// An undertaking with several searches: the page renews itself whenever a part is finished.
const undertaking = document.querySelector("[data-project]");
if (undertaking) {
  const before = [...undertaking.querySelectorAll("[data-status]")].map((x) => x.dataset.status).join();
  const look = setInterval(async () => {
    try {
      const now = await api("GET", undertaking.dataset.project);
      if (now.parts.map((x) => x.status).join() !== before) { clearInterval(look); location.reload(); }
    } catch { /* the next look will tell */ }
  }, 1500);
}

// Somebody has logged in or out in another tab: what stands here belongs to somebody else, and a click would reach the wrong account.
if ("guest" in document.body.dataset) { try { sessionStorage.clear(); } catch { /* private window */ } }
const me = document.body.dataset.who || "", tabs = "BroadcastChannel" in window && (me || "guest" in document.body.dataset) && new BroadcastChannel("reachpilot-who");
if (tabs) {
  tabs.addEventListener("message", (e) => { if (e.data !== me) location.reload(); });
  tabs.postMessage(me);
}
