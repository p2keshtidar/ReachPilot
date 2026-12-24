// Results: find, sort and compare in the list; a match and its dot on the radar belong together.
const matches = document.querySelector(".matches");
if (matches) {
  const filter = document.querySelector("[data-filter]");
  const state = document.querySelector("[data-filter-state]");
  const onlyOpen = document.querySelector("[data-open-only]"); // filled by open.js, which knows the time
  const sort = document.querySelector("[data-sort]");
  const rows = [...matches.children];
  const dot = (row) => document.querySelector(`[data-dot="${row.id.slice(6)}"]`);
  const apply = () => rows.forEach((row) => {
    row.hidden = !row.querySelector(".org").textContent.toLowerCase().includes(filter.value.toLowerCase()) || Boolean(state.value && row.dataset.state !== state.value)
      || Boolean(onlyOpen?.checked && row.querySelector("[data-week]")?.dataset.now !== "open");
    dot(row)?.toggleAttribute("hidden", row.hidden);
  });
  filter.addEventListener("input", apply);
  state.addEventListener("change", apply);
  onlyOpen?.addEventListener("change", apply);
  document.addEventListener("clock", apply);
  const order = {
    score: (a, b) => b.dataset.score - a.dataset.score,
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
    const first = new Map(rows.map((r, i) => [r, i + 1]));
    const weigh = () => {
      const value = (row) => sliders.reduce((sum, s) => sum + 0.45 * (s.value - 1) * row.dataset[s.name], Number(row.dataset.score));
      const sorted = rows.toSorted((a, b) => value(b) - value(a) || first.get(a) - first.get(b));
      sort.value = "score";
      arrange(sorted);
      sorted.forEach((row, i) => {
        row.querySelector(".rank").textContent = i + 1;
        row.classList.toggle("up", i + 1 < first.get(row));
        const number = dot(row)?.querySelector("text");
        if (number) number.textContent = i + 1;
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
