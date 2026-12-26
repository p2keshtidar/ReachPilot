// The picture above the questions: whatever somebody chooses lies in it, whatever they could choose next waits in it as a pale thing to tap.
// The form underneath stays the truth. The picture only ticks its boxes, so without JavaScript or with a screen reader nothing is missing.
const root = document.querySelector(".world"), form = root?.closest("form");
const calm = () => matchMedia("(prefers-reduced-motion: reduce)").matches || "still" in document.documentElement.dataset;
const NS = "http://www.w3.org/2000/svg";
const made = (tag, props = {}, ...inside) => { const x = Object.assign(document.createElement(tag), props); x.append(...inside); return x; };
const changed = (field) => { field.dispatchEvent(new Event("input", { bubbles: true })); field.dispatchEvent(new Event("change", { bubbles: true })); };

if (root) {
  const things = root.querySelector(".things"), rest = root.querySelector(".world-rest"), hint = made("p", { className: "world-hint" }), drawing = root.querySelector(".drawing");
  const spots = root.dataset.spots.split(",").map((x) => x.split(" ").map(Number));
  const picks = [...form.querySelectorAll(".choice[data-word]")].map((label) => ({ label, input: label.querySelector("input"), unwanted: label.closest(".asks").dataset.how === "not", own: label.dataset.at?.split(" ").map(Number) }));
  const lies = new Map(); // answer -> [x, y]: what lies somewhere stays there
  let part = "what", order = picks.filter((p) => p.input.checked), touched = false;
  const near = (a, b) => Math.abs(a[0] - b[0]) < 11 && Math.abs(a[1] - b[1]) < 22;
  const free = (pick, taken) => (pick.own && !taken.some((t) => near(t, pick.own)) ? pick.own : spots.find((s) => !taken.some((t) => near(t, s))));

  hint.setAttribute("aria-hidden", "true");
  root.after(hint);

  function thing(pick, at, chosen) {
    const button = made("button", { type: "button", tabIndex: -1, className: !chosen ? "thing ghost" : pick.unwanted ? "thing unwanted" : "thing" });
    const face = pick.label.querySelector(".pic, .hi")?.cloneNode(true);
    if (face) button.append(face);
    button.append(made("span", { textContent: pick.label.querySelector("em").textContent }));
    button.style.cssText = `left:${at[0]}%;top:${at[1]}%`;
    button.addEventListener("click", () => { pick.input.checked = !pick.input.checked; changed(pick.input); });
    pick.thing = button;
    return button;
  }

  function lay() {
    const taken = [], shown = [];
    order = [...order.filter((p) => p.input.checked), ...picks.filter((p) => p.input.checked && !order.includes(p))];
    for (const pick of [...lies.keys()]) if (!pick.input.checked) lies.delete(pick);
    for (const pick of order) { if (lies.has(pick)) taken.push(lies.get(pick)); }
    for (const pick of order) {
      const at = lies.get(pick) || free(pick, taken);
      if (!at) continue;
      if (!lies.has(pick)) taken.push(at);
      lies.set(pick, at);
      shown.push(thing(pick, at, true));
    }
    const waiting = (name) => picks.filter((p) => !p.input.checked && p.input.type === "checkbox" && !p.unwanted && p.label.closest("[data-part]")?.dataset.part === name && p.label.querySelector(".pic, .hi") && !p.label.classList.contains("nobody"));
    let open = waiting(part);
    if (!open.length && part === "what") open = waiting("matter"); // nothing to choose yet: the picture is a step ahead
    const rows = [...Map.groupBy ? Map.groupBy(open, (p) => p.input.name).values() : [open]];
    const mixed = [...open.filter((p) => p.own), ...Array.from({ length: 8 }, (_, i) => rows.map((r) => r[i])).flat().filter((p) => p && !p.own)]; // a little of every question
    for (const pick of mixed) {
      const at = free(pick, taken);
      if (!at || taken.length >= 9) break;
      taken.push(at);
      shown.push(thing(pick, at, false));
    }
    things.replaceChildren(...shown);
    const more = order.length - lies.size;
    rest.textContent = more > 0 ? root.dataset.more.replace("%s", more) : "";
    hint.textContent = touched || !shown.length ? "" : root.dataset.hint;
  }

  function fly(pick) { // from the answer in the list into the picture
    const from = pick.label.querySelector(".pic, .hi"), to = pick.thing?.isConnected && pick.thing.firstElementChild;
    if (!from || !to || calm()) return;
    const a = from.getBoundingClientRect(), b = to.getBoundingClientRect();
    if (a.bottom < 0 || a.top > innerHeight) return;
    const copy = from.cloneNode(true);
    copy.classList.add("flying");
    copy.style.cssText = `left:${a.left}px;top:${a.top}px;width:${a.width}px;height:${a.height}px`;
    document.body.append(copy);
    to.style.visibility = "hidden";
    const x = b.left - a.left, y = b.top - a.top, size = b.width / a.width || 1;
    copy.animate([{ transform: "none" }, { transform: `translate(${x * 0.5}px, ${y * 0.5 - 46}px) scale(${(1 + size) / 2 + 0.25})`, offset: 0.55 }, { transform: `translate(${x}px, ${y}px) scale(${size})` }], { duration: 460, easing: "cubic-bezier(.3, .1, .3, 1)" })
      .finished.catch(() => {}).then(() => { copy.remove(); to.style.visibility = ""; pick.thing.classList.add("landed"); });
  }

  // --- who sits at the table, what time it is, where it is, what the message says -----------------------------------------------------------
  const svg = (inside) => { const g = document.createElementNS(NS, "g"); g.innerHTML = inside; return g; };
  let seats = drawing.querySelector(".seats");
  if (!seats) { seats = svg(""); seats.setAttribute("class", "seats"); seats.dataset.rows = "300 296"; drawing.append(seats); }
  const body = (x, y, size, i) => `<g transform="translate(${x.toFixed(1)} ${y.toFixed(1)}) scale(${size})" class="p${i % 4}"><path d="M-17 0v-12a17 17 0 0 1 34 0v12Z"/><circle cy="-38" r="12"/></g>`;
  function people(n) {
    if (seats.dataset.ring) { // along the far side of the table
      const [x, y, a, b] = seats.dataset.ring.split(" ").map(Number), many = Math.min(n, 16), size = many > 9 ? 0.72 : 1;
      seats.innerHTML = Array.from({ length: many }, (_, i) => { const w = Math.PI * (1 + (i + 0.5) / many); return body(x + a * Math.cos(w), y + b * Math.sin(w) + 14, size, i); }).join("");
    } else {
      const [x, y] = seats.dataset.rows.split(" ").map(Number), many = Math.min(n, 44), row = Math.min(many, 22), wide = Math.min(38, 560 / row);
      seats.innerHTML = Array.from({ length: many }, (_, i) => { const back = i >= row, inRow = back ? many - row : row; return [back, body(x + ((i % row) - (inRow - 1) / 2) * wide, y - (back ? 20 : 0) + 8, 0.62, i)]; }).sort((p, q) => q[0] - p[0]).map((p) => p[1]).join("");
    }
  }
  const light = (h) => (h === null ? "" : h < 6 || h >= 21 ? "night" : h < 9 ? "dawn" : h >= 18 ? "dusk" : "day");
  const HOURS = { morgens: 8, mittags: 12, abends: 19, nachts: 23 };
  const sign = made("div", { className: "sign", hidden: true }, made("strong"), made("span")), letter = made("div", { className: "note-card", hidden: true });
  const rings = made("div", { className: "rings", hidden: true }, ...[1, 2, 3].map(() => made("i")));
  root.append(rings, sign, letter);
  function around() {
    const count = form.querySelector("input[data-seats]");
    if (count) people(Math.max(0, parseInt(count.value) || 0));
    const hour = form.querySelector('select[data-dial="hour"]')?.value || "", h = HOURS[hour] ?? (/\d+/.test(hour) ? +hour.match(/\d+/)[0] : null);
    root.dataset.light = light(h);
    root.style.setProperty("--sun", h === null ? 0.5 : Math.max(0, Math.min(1, (h - 6) / 15)));
    const place = (form.elements.regions?.value || "").split(",")[0].trim(), km = parseInt(form.elements.radius_km?.value) || 0;
    sign.hidden = rings.hidden = part !== "where";
    sign.firstChild.textContent = place || "?";
    sign.lastChild.textContent = km ? `${km} km` : "";
    rings.style.setProperty("--reach", Math.min(1, 0.22 + Math.log10(Math.max(km, 1)) / 2.9));
    const said = [...form.querySelectorAll('[data-part="more"] input[name^="q-"], #details')].map((x) => x.value.trim()).filter(Boolean);
    letter.hidden = part !== "more";
    letter.replaceChildren(...(said.length ? said.slice(0, 4).map((x) => made("p", { textContent: x })) : [made("p", { className: "blank" }), made("p", { className: "blank" }), made("p", { className: "blank" })]));
    root.classList.toggle("aside", part === "where" || part === "more");
  }

  form.addEventListener("input", (e) => {
    const pick = picks.find((p) => p.input === e.target);
    if (pick) { const byHand = pick.thing?.matches(":hover, :active"); touched = true; lay(); if (pick.input.checked && !byHand) fly(pick); else if (pick.input.checked) pick.thing?.classList.add("landed"); }
    around();
  });
  form.addEventListener("part", (e) => { part = e.detail; lay(); around(); });
  form.addEventListener("counted", () => { if (!order.length) lay(); }); // what nobody has near here is not offered in the picture
  lay();
  around();
}

// --- controls that fit what they ask for ------------------------------------------------------------------------------------------------------
if (form) {
  // people are counted with plus and minus
  form.querySelectorAll("input[data-seats]").forEach((field) => {
    const step = (by) => { const now = parseInt(field.value) || 0; const jump = now + (by < 0 ? -1 : 0) >= 50 ? 10 : now + (by < 0 ? -1 : 0) >= 20 ? 5 : 1; field.value = Math.max(0, now + by * jump) || ""; changed(field); };
    const less = made("button", { type: "button", className: "round", textContent: "−" }), more = made("button", { type: "button", className: "round", textContent: "+" });
    less.setAttribute("aria-label", field.dataset.less);
    more.setAttribute("aria-label", field.dataset.more);
    less.addEventListener("click", () => step(-1));
    more.addEventListener("click", () => step(1));
    const box = made("div", { className: "stepper" });
    field.before(box);
    box.append(less, field, more);
  });

  // the day as a row of buttons, the hour as the way of the sun; both write into the lists they replace
  form.querySelectorAll("select[data-dial]").forEach((list) => {
    const at = (o) => o.value.match(/^um (\d+) Uhr$/)?.[1], options = [...list.options];
    const row = made("div", { className: `dial ${list.dataset.dial}`, role: "group", ariaLabel: list.getAttribute("aria-label") });
    row.setAttribute("aria-label", list.getAttribute("aria-label"));
    const names = options.filter((o) => !at(o)).map((o) => {
      const whole = o.value ? o.textContent.trim() : o.textContent.split(":").pop().trim();
      const button = made("button", { type: "button", value: o.value, textContent: list.dataset.dial === "day" && /(tags|days|wochs)$/i.test(whole) && !/ /.test(whole) ? whole.replace(/^on /, "")[0].toUpperCase() + whole.slice(1, 2) : whole });
      button.setAttribute("aria-label", whole);
      button.addEventListener("click", () => { list.value = o.value; changed(list); });
      return button;
    });
    row.append(...names);
    list.before(row);
    const hours = options.filter(at);
    let sun, said;
    if (hours.length) {
      sun = made("input", { type: "range", className: "sun-way", min: at(hours[0]), max: at(hours.at(-1)), step: 1 });
      sun.setAttribute("aria-label", list.getAttribute("aria-label"));
      said = made("output", { className: "sun-said" });
      sun.addEventListener("input", (e) => { e.stopPropagation(); list.value = `um ${sun.value} Uhr`; changed(list); });
      row.after(made("div", { className: "sun-line" }, sun, said));
    }
    const show = () => {
      const hour = list.value.match(/^um (\d+) Uhr$/)?.[1];
      names.forEach((b) => b.setAttribute("aria-pressed", b.value === list.value));
      if (!sun) return;
      sun.value = hour ?? { morgens: 8, mittags: 12, abends: 19, nachts: 23 }[list.value] ?? 14;
      sun.classList.toggle("unset", !list.value);
      said.textContent = hour ? list.selectedOptions[0].textContent.trim() : "";
      sun.setAttribute("aria-valuetext", list.selectedOptions[0].textContent.trim());
    };
    list.addEventListener("change", show);
    list.hidden = true;
    list.closest(".pair").classList.add("dials");
    show();
  });

  // how far: small steps near home, large ones far away
  const far = form.elements.radius_km;
  if (far) {
    const STEPS = [1, 2, 3, 5, 7, 10, 15, 20, 25, 30, 40, 50, 75, 100, 150, 200];
    const slider = made("input", { type: "range", min: 0, max: STEPS.length - 1, step: 1, className: "far" });
    slider.setAttribute("aria-label", form.querySelector('label[for="radius_km"]').textContent);
    const base = form.querySelector(".world").dataset.pictures;
    const ways = made("div", { className: "far-ways" });
    ways.innerHTML = [["person-walking", 0], ["bicycle", 3], ["automobile", 7], ["high-speed-train", 13]].map(([name, i]) => `<svg class="pic" style="--at:${i / (STEPS.length - 1)}" aria-hidden="true"><use href="${base}#${name}"/></svg>`).join("");
    const show = () => {
      const km = parseInt(far.value) || 25, i = STEPS.reduce((best, x, k) => (Math.abs(x - km) < Math.abs(STEPS[best] - km) ? k : best), 0);
      slider.value = i;
      slider.setAttribute("aria-valuetext", `${km} km`);
      const now = i < 3 ? 0 : i < 7 ? 1 : i < 13 ? 2 : 3;
      [...ways.children].forEach((x, k) => x.classList.toggle("on", k === now));
    };
    slider.addEventListener("input", (e) => { e.stopPropagation(); far.value = STEPS[slider.value]; changed(far); });
    far.addEventListener("input", show);
    far.closest(".pair").after(made("div", { className: "far-line" }, ways, slider));
    show();
  }

  // ready answers: a tap writes them into the field, a second tap takes them out again
  const language = document.documentElement.lang;
  form.querySelectorAll(".ready").forEach((row) => {
    const field = form.elements[row.dataset.for], several = "many" in row.dataset, buttons = [...row.querySelectorAll("button")];
    const has = (text) => ` ${field.value},`.includes(` ${text},`); // an answer may have a comma of its own
    const without = (text) => { field.value = `${field.value},`.replace(`${text},`, "").replace(/^[, ]+|[, ]+$/g, "").replace(/, *,/g, ","); };
    const put = (text) => { field.value = [field.value.trim().replace(/,$/, ""), text].filter(Boolean).join(", "); changed(field); };
    let day = "";
    const show = () => buttons.forEach((b) => b.setAttribute("aria-pressed", has(b.value)));
    const clear = () => { buttons.forEach((b) => { if (has(b.value)) without(b.value); }); if (day && has(day)) without(day); };
    buttons.forEach((b) => b.addEventListener("click", () => {
      const was = has(b.value);
      if (was) without(b.value); else if (!several) clear();
      if (was) changed(field); else put(b.value);
    }));
    if (row.dataset.date) {
      const date = made("input", { type: "date", min: new Date().toISOString().slice(0, 10) });
      date.setAttribute("aria-label", row.dataset.date);
      const box = made("label", { className: "pick-day" }, made("span", { textContent: row.dataset.date }), date);
      date.addEventListener("click", () => { try { date.showPicker(); } catch { /* the field itself still works */ } });
      date.addEventListener("input", (e) => e.stopPropagation());
      date.addEventListener("change", (e) => {
        e.stopPropagation();
        if (!date.value) return;
        clear();
        day = new Date(`${date.value}T12:00`).toLocaleDateString("de-DE", { day: "numeric", month: "long", year: "numeric" }); // the message is German
        box.firstChild.textContent = new Date(`${date.value}T12:00`).toLocaleDateString(language, { weekday: "short", day: "numeric", month: "short" });
        put(day);
      });
      field.addEventListener("input", () => { if (day && !has(day)) { box.firstChild.textContent = row.dataset.date; day = date.value = ""; } box.classList.toggle("on", Boolean(day)); });
      row.append(box);
    }
    field.addEventListener("input", show);
    row.hidden = false;
    show();
  });
}
