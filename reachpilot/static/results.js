// Results: find, sort and compare in the list; a match and its dot on the radar belong together.
const matches = document.querySelector(".matches");
if (matches) {
  const filter = document.querySelector("[data-filter]");
  const state = document.querySelector("[data-filter-state]");
  const onlyOpen = document.querySelector("[data-open-only]"); // filled by open.js, which knows the time
  const sort = document.querySelector("[data-sort]");
  const rows = [...matches.children];
  const dot = (row) => document.querySelector(`[data-dot="${row.id.slice(6)}"]`);
  let asked = null; // the matches the assistant talks about
  document.addEventListener("talk-only", (e) => { asked = e.detail && new Set(e.detail.map(String)); apply(); });
  const first = document.querySelector("[data-quick][aria-pressed=true]"); // what does not show the wishes stays out of sight at first
  let quick = first?.dataset.quick || ""; // one of the chips above the list
  let reach = Infinity; // how far the circle on the radar has been pulled, in km
  const apply = () => (rows.forEach((row) => {
    row.hidden = !row.querySelector(".org").textContent.toLowerCase().includes(filter.value.toLowerCase()) || Boolean(state.value && row.dataset.state !== state.value)
      || Boolean(onlyOpen?.checked && row.querySelector("[data-week]")?.dataset.now !== "open")
      || (quick === "best" ? row.dataset.score < 0.7 : quick === "proven" ? row.dataset.proof < first.dataset.least : quick === "fresh" ? row.dataset.state !== "open" : Boolean(quick) && !row.dataset.has.split(" ").includes(quick))
      || Number(row.dataset.km) > reach || Boolean(asked && !asked.has(row.id.slice(6)));
    dot(row)?.toggleAttribute("hidden", row.hidden);
  }), window.city?.only(new Set(rows.filter((r) => !r.hidden).map((r) => r.id.slice(6)))));
  filter.addEventListener("input", apply);
  state.addEventListener("change", apply);
  const chips = [...document.querySelectorAll("[data-quick]")];
  const all = document.querySelector("[data-show-all]"), words = [all?.textContent, all?.dataset.showAll]; // the sentence about the proof has a switch too
  chips.forEach((b) => b.addEventListener("click", () => {
    quick = quick === b.dataset.quick ? "" : b.dataset.quick;
    chips.forEach((x) => x.setAttribute("aria-pressed", x.dataset.quick === quick));
    if (all) all.textContent = words[quick === "proven" ? 0 : 1];
    apply();
  }));
  all?.addEventListener("click", () => first.click());
  if (quick) apply();
  // One question to all of them: the answers arrive one by one and stand at their match, with the sentence from its website.
  const ask = document.querySelector("[data-ask]");
  ask?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const question = ask.elements.question.value.trim(), go = ask.querySelector("button"), told = ask.querySelector("[role=status]"), say = ask.dataset.say.split("|");
    const fill = (text, ...values) => values.reduce((t, v) => t.replace("%s", v), text), count = { yes: 0, no: 0, told: 0, unknown: 0, unread: 0 }, all = Math.min(40, rows.length);
    const put = (a) => {
      count[a.verdict]++;
      const row = document.getElementById(`match-${a.id}`);
      if (!row || !a.quote) return;
      const p = Object.assign(document.createElement("p"), { className: `asked fresh ${a.verdict}` }), link = Object.assign(document.createElement("a"), { href: a.url, target: "_blank", rel: "noopener", textContent: ask.dataset.source });
      p.append(Object.assign(document.createElement("b"), { textContent: say[["yes", "no", "told"].indexOf(a.verdict)] }), " ", Object.assign(document.createElement("q"), { textContent: a.quote }), " ", link);
      row.querySelector(".org").append(p);
      row.dataset.asked = a.verdict;
    };
    go.disabled = true;
    rows.forEach((r) => { r.querySelectorAll(".asked.fresh").forEach((p) => p.classList.remove("fresh")); delete r.dataset.asked; });
    ask.querySelector(".only-asked")?.remove();
    told.textContent = fill(ask.dataset.working, 0, all);
    try {
      const r = await fetch(ask.dataset.ask, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ question }) });
      if (!r.ok || !r.body) throw new Error((await r.json().catch(() => ({}))).detail || r.statusText);
      const reader = r.body.pipeThrough(new TextDecoderStream()).getReader();
      let rest = "", n = 0;
      for (let part = await reader.read(); !part.done; part = await reader.read()) {
        const lines = (rest + part.value).split("\n");
        rest = lines.pop();
        for (const line of lines) { put(JSON.parse(line)); told.textContent = fill(ask.dataset.working, ++n, all); }
      }
      told.textContent = fill(ask.dataset.done, count.yes, count.no, count.told, count.unknown, all - count.yes - count.no - count.told - count.unknown);
      if (count.yes + count.no + count.told) {
        const only = Object.assign(document.createElement("button"), { type: "button", className: "chip only-asked", textContent: ask.dataset.only });
        only.setAttribute("aria-pressed", "false");
        only.addEventListener("click", () => { const on = only.getAttribute("aria-pressed") !== "true"; only.setAttribute("aria-pressed", on); asked = on ? new Set(rows.filter((x) => x.dataset.asked).map((x) => x.id.slice(6))) : null; apply(); });
        ask.append(only);
      }
    } catch (err) { told.textContent = ""; toast(err.message, true); }
    go.disabled = false;
  });
  // J and K walk through the list, Enter opens: whoever checks forty matches does not want to aim at each one
  addEventListener("keydown", (e) => {
    if (e.ctrlKey || e.metaKey || e.altKey || e.target.closest?.("input, textarea, select, [contenteditable]") || !["j", "k"].includes(e.key)) return;
    const seen = [...matches.children].filter((r) => !r.hidden), at = seen.findIndex((r) => r.contains(document.activeElement));
    const next = seen[Math.max(0, Math.min(seen.length - 1, at + (e.key === "j" ? 1 : at < 0 ? 1 : -1)))];
    if (!next) return;
    e.preventDefault();
    next.querySelector(".org > a").focus({ preventScroll: true });
    next.scrollIntoView({ block: "center", behavior: "smooth" });
  });
  onlyOpen?.addEventListener("change", apply);
  document.addEventListener("clock", apply);
  const around = document.querySelector(".radar svg[data-far]"), said = document.getElementById("far-state");
  if (around) {
    const middle = around.viewBox.baseVal.width / 2, outer = +around.dataset.outer, far = +around.dataset.far;
    const make = (tag, set) => { const n = document.createElementNS("http://www.w3.org/2000/svg", tag); for (const k in set) n.setAttribute(k, set[k]); return n; };
    const shade = make("path", { class: "beyond", "fill-rule": "evenodd" }), circle = make("circle", { class: "reach", cx: middle, cy: middle });
    const knob = make("g", { class: "knob", tabindex: 0, role: "slider", "aria-label": "km", "aria-valuemin": 0, "aria-valuemax": far });
    knob.append(make("circle", { r: 11 }), make("path", { d: "M-3-4-7 0l4 4M3-4 7 0 3 4" }));
    around.prepend(shade); around.append(circle, knob);
    const nice = (km) => km.toLocaleString(document.documentElement.lang, { maximumFractionDigits: km < 10 ? 1 : 0 });
    const pull = (r) => {
      r = Math.max(14, Math.min(outer, r));
      const km = far * (r / outer) ** 2, all = r > outer - 2;
      reach = all ? Infinity : km;
      circle.setAttribute("r", r);
      knob.setAttribute("transform", `translate(${middle + r} ${middle})`);
      knob.setAttribute("aria-valuenow", km.toFixed(1)); knob.setAttribute("aria-valuetext", `${nice(km)} km`);
      shade.setAttribute("d", all ? "" : `M0 0H${2 * middle}V${2 * middle}H0ZM${middle - r} ${middle}a${r} ${r} 0 1 0 ${2 * r} 0a${r} ${r} 0 1 0 ${-2 * r} 0Z`);
      apply();
      said.hidden = all;
      const count = rows.filter((x) => !x.hidden).length;
      said.firstElementChild.textContent = said.dataset.text.replace("%s", nice(km)).replace("%s", count);
      return r;
    };
    let now = pull(outer);
    const at = (e) => { const p = new DOMPoint(e.clientX, e.clientY).matrixTransform(around.getScreenCTM().inverse()); return Math.hypot(p.x - middle, p.y - middle); };
    knob.addEventListener("pointerdown", (e) => { e.preventDefault(); knob.setPointerCapture(e.pointerId); knob.focus({ preventScroll: true }); });
    knob.addEventListener("pointermove", (e) => { if (knob.hasPointerCapture(e.pointerId)) now = pull(at(e)); });
    knob.addEventListener("keydown", (e) => {
      const by = { ArrowLeft: -6, ArrowDown: -6, ArrowRight: 6, ArrowUp: 6 }[e.key];
      if (by) { e.preventDefault(); now = pull(now + by); }
    });
    said.querySelector("button").addEventListener("click", () => { now = pull(outer); knob.focus({ preventScroll: true }); });
  }
  const order = {
    score: (a, b) => b.dataset.proof - a.dataset.proof || b.dataset.score - a.dataset.score,
    km: (a, b) => a.dataset.km - b.dataset.km,
    name: (a, b) => a.dataset.name.localeCompare(b.dataset.name, "de"),
  };
  sort.addEventListener("change", () => arrange(rows.toSorted(order[sort.value])));
  for (const row of rows) {
    const mark = (on) => dot(row)?.classList.toggle("lit", on);
    row.addEventListener("pointerenter", () => mark(true));
    row.addEventListener("pointerleave", () => mark(false));
    row.addEventListener("focusin", () => mark(true));
    row.addEventListener("focusout", () => mark(false));
  }
  // dot to row, not only row to dot
  document.querySelectorAll("[data-dot]").forEach((d) => {
    const row = document.getElementById(`match-${d.dataset.dot}`);
    const mark = (on) => row?.classList.toggle("lit", on);
    d.addEventListener("pointerenter", () => mark(true));
    d.addEventListener("pointerleave", () => mark(false));
    d.addEventListener("focus", () => { mark(true); row?.scrollIntoView({ block: "nearest" }); });
    d.addEventListener("blur", () => mark(false));
  });

  // Moves rows to a new order so that the eye can follow where each one went.
  const calm = matchMedia("(prefers-reduced-motion: reduce)").matches;
  const arrange = (sorted) => {
    const before = new Map(rows.map((r) => [r, r.getBoundingClientRect().top]));
    matches.append(...sorted);
    if (calm) return;
    for (const row of sorted) {
      const by = before.get(row) - row.getBoundingClientRect().top;
      if (by && !row.hidden) row.animate([{ transform: `translateY(${by}px)` }, { transform: "none" }], { duration: 320, easing: "cubic-bezier(.2, .8, .2, 1)" });
    }
  };

  // What matters to you: the sliders change the order at once. The score of the match itself stays what it is.
  const tune = document.querySelector("[data-tune]");
  if (tune) {
    const sliders = [...tune.querySelectorAll("input")];
    const reset = tune.querySelector("button");
    const rank = new Map(rows.map((r, i) => [r, i + 1]));
    const weigh = () => {
      const value = (row) => sliders.reduce((sum, s) => sum + 0.45 * (s.value - 1) * row.dataset[s.name], Number(row.dataset.score));
      const sorted = rows.toSorted((a, b) => b.dataset.proof - a.dataset.proof || value(b) - value(a) || rank.get(a) - rank.get(b));
      sort.value = "score";
      arrange(sorted);
      sorted.forEach((row, i) => {
        row.querySelector(".rank").textContent = i + 1;
        row.classList.toggle("up", i + 1 < rank.get(row));
        const number = dot(row)?.querySelector("text");
        if (number) number.textContent = i + 1;
        window.city?.rank(row.id.slice(6), i + 1);
      });
      reset.hidden = sliders.every((s) => Number(s.value) === 1);
    };
    for (const s of sliders) {
      const words = s.dataset.words.split("|");
      s.addEventListener("input", () => {
        s.setAttribute("aria-valuetext", words[Math.round(s.value * 2)]);
        weigh();
      });
    }
    reset.addEventListener("click", () => { sliders.forEach((s) => { s.value = 1; s.setAttribute("aria-valuetext", s.dataset.words.split("|")[2]); }); weigh(); sliders[0].focus(); });
  }

  // The real town beside the list: whatever the hand or the page rests on, the camera flies there. A click on a sign leads back to the row.
  const town = document.getElementById("town");
  const flat = () => { document.querySelector(".with-town")?.classList.remove("with-town"); };
  if (town && matchMedia("(min-width: 1001px)").matches) import(`./city.js${new URL(import.meta.url).search}`).then(({ openCity }) => {
    const city = openCity(town, JSON.parse(document.getElementById("town-data").textContent));
    if (!city) { flat(); return; } // without 3D the page looks as it did before
    window.city = city;
    const at = (row) => city.find(row.id.slice(6));
    let timer, from = false; // from: the wish came from the town, so the camera already knows
    const go = (row, after) => { clearTimeout(timer); const i = at(row); if (i >= 0 && i !== city.pick) timer = setTimeout(() => { from = true; city.show(i); from = false; }, after); };
    const mark = (id) => rows.forEach((r) => r.classList.toggle("here", r.id === `match-${id}`));
    town.addEventListener("city-pick", (e) => {
      mark(e.detail);
      if (!from) document.getElementById(`match-${e.detail}`)?.scrollIntoView({ block: "center", behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
    });
    mark(city.stops[city.pick]?.id);
    for (const row of rows) { row.addEventListener("pointerenter", (e) => { if (e.pointerType === "mouse") go(row, 260); }); row.addEventListener("pointerleave", () => clearTimeout(timer)); row.addEventListener("focusin", () => go(row, 120)); }
    town.addEventListener("click", (e) => { const by = e.target.closest("[data-near]"); if (by) city.nearer(+by.dataset.near); });
    let rest;
    addEventListener("scroll", () => { // nobody points at anything: the row in the middle of the window
      clearTimeout(rest);
      rest = setTimeout(() => {
        if (from || matches.matches(":hover, :focus-within") || town.matches(":hover")) return;
        const row = rows.find((r) => !r.hidden && r.getBoundingClientRect().bottom > innerHeight * 0.4);
        if (row && row.getBoundingClientRect().top < innerHeight) go(row, 0);
      }, 260);
    }, { passive: true });
    apply();
  }).catch(flat);

  // Straight from the running search: its radar moves to its place in the margin, the matches follow one after the other.
  try {
    const [path, x, y, width] = JSON.parse(sessionStorage.getItem("reachpilot-arrive")) || [];
    sessionStorage.removeItem("reachpilot-arrive");
    if (path === location.pathname && !calm) {
      const radar = document.querySelector(".radar svg");
      const to = radar?.getBoundingClientRect();
      if (to?.width) radar.animate(
        [{ transformOrigin: "0 0", transform: `translate(${x - to.left}px, ${y - to.top}px) scale(${width / to.width})` }, { transformOrigin: "0 0", transform: "none" }],
        { duration: 520, easing: "cubic-bezier(.2, .8, .2, 1)" });
      rows.slice(0, 8).forEach((row, i) => row.animate([{ opacity: 0, transform: "translateY(1.2rem)" }, { opacity: 1, transform: "none" }], { duration: 300, delay: 45 * i, fill: "backwards", easing: "ease-out" }));
    }
  } catch { /* nothing stored */ }
  const dock = document.getElementById("dock");
  const picks = [...matches.querySelectorAll('.pick input')];
  const count = () => {
    const chosen = picks.filter((p) => p.checked).length;
    dock.hidden = chosen === 0;
    dock.querySelector("button").disabled = chosen < 2;
    dock.querySelector("span").textContent = chosen < 2 ? dock.dataset.help : dock.dataset.count.replace("%s", chosen);
    picks.forEach((p) => (p.disabled = !p.checked && chosen >= 4));
  };
  matches.addEventListener("change", (e) => { if (e.target.closest(".pick")) count(); });
  count();
}

// While a search is running: how far it is, in one line
const poll = document.querySelector("[data-poll]");
if (poll) {
  const bar = document.getElementById("live-bar");
  const line = document.getElementById("live-line");
  const left = document.getElementById("live-left");
  let since = null; // when this page saw the first finished step, to estimate the rest from the real speed
  const estimate = (done, all) => {
    if (!left) return;
    if (!since) { since = { at: Date.now(), done }; return; }
    if (done - since.done < 2 || all <= done) { if (all <= done) left.textContent = ""; return; }
    const rest = ((Date.now() - since.at) / 1000 / (done - since.done)) * (all - done);
    const [n, unit] = rest > 90 ? [Math.round(rest / 60), left.dataset.minutes] : [Math.max(10, Math.round(rest / 10) * 10), left.dataset.seconds];
    left.textContent = `${left.dataset.text} ${n} ${unit}`;
  };
  const draw = (c) => {
    poll.textContent = c.log;
    poll.scrollTop = poll.scrollHeight;
    const lines = c.progress.trim().split("\n");
    if (line) line.textContent = c.log.trim().split("\n").at(-1);
    const planned = Number(c.progress.match(/(\d+) neue Organisationen/)?.[1]) || Number(poll.dataset.total) || 0;
    const checked = lines.filter((x) => /^[✓✗]/.test(x)).length;
    const toWrite = Number(c.progress.match(/Nachrichten \((\d+)\)/)?.[1]) || 0;
    const written = lines.filter((x) => x.startsWith("✉")).length;
    const power = document.getElementById("live-power");
    if (power) power.hidden = !c.progress.includes("läuft auf Akku");
    const drafts = toWrite || Math.min(Number(left?.dataset.drafts) || 0, planned);
    if (c.status === "running" && checked) estimate(checked + 1.7 * written, planned + 1.7 * drafts); // writing takes about 1.7 times as long as checking
    if (bar && c.status === "running" && planned) bar.value = Math.min(99, toWrite ? 60 + (40 * written) / toWrite : 5 + (55 * checked) / planned);
  };
  const tick = async () => {
    let c;
    try { c = await api("GET", poll.dataset.poll); } catch { setTimeout(tick, 4000); return; }
    draw(c);
    const written = (c.organisations || []).filter((o) => o.message).length;
    const news = c.progress.includes("Prüfung fertig") && (poll.dataset.checked === "0" || written > Number(poll.dataset.seen));
    if (c.status === "running" && news) { location.reload(); return; }
    if (c.status === "running" || c.status === "drafting") setTimeout(tick, 1500); else location.reload();
  };
  setTimeout(tick, 400);
}

// After a quick search the AI improves the texts in the background: say when they are ready, never reload by itself
const polish = document.querySelector("[data-polish]");
if (polish) {
  let tries = 0;
  const look = async () => {
    try {
      const c = await api("GET", polish.dataset.polish);
      if (c.progress.includes("Die KI ist fertig")) {
        const again = Object.assign(document.createElement("button"), { type: "button", className: "quiet", textContent: polish.dataset.reloadText });
        again.addEventListener("click", () => location.reload());
        polish.replaceChildren(`${polish.dataset.done} `, again);
        return;
      }
    } catch { /* try again */ }
    if (++tries < 120) setTimeout(look, 5000);
    else polish.hidden = true;
  };
  setTimeout(look, 5000);
}
