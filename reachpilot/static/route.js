// A long form becomes a short route: one question at a time, every stop shows its answer, and the search can start from anywhere.
// Without JavaScript the whole form simply stands below each other.
const form = document.querySelector("form.intake");
const parts = form ? [...form.querySelectorAll("[data-part]")] : [];
if (parts.length > 1) {
  const value = (name) => (form.elements[name]?.value ?? "").trim();
  const first = (text) => text.split(/[\n,]/).map((x) => x.trim()).filter(Boolean);
  const several = (items) => (items.length > 1 ? `${items[0]} +${items.length - 1}` : items[0] || "");
  const picked = (name) => [...form.querySelectorAll(`input[name="${name}"]:checked`)].map((x) => x.value);
  const ANSWERS = {
    what: () => several(first(value("job_titles") || value("industries"))) || value("offer_summary"),
    where: () => (value("regions") ? [several(first(value("regions"))), value("radius_km") && `${value("radius_km")} km`].filter(Boolean).join(", ") : form.dataset.open),
    matter: () => several(value("must_have").split("\n").map((x) => x.trim()).filter(Boolean)) || form.dataset.open,
    more: () => form.dataset.optional,
    about: () => value("subject") || value("goal"),
    who: () => [value("audience"), several(picked("platforms"))].filter(Boolean).join(", "),
    facts: () => several(value("facts").split("\n").map((x) => x.trim()).filter(Boolean)) || form.dataset.open,
    when: () => (value("per_week") ? `${value("per_week")} × ${value("weeks")}` : value("event_date") || value("tone")),
  };
  const route = Object.assign(document.createElement("ol"), { className: "route" });
  route.style.setProperty("--n", parts.length);
  route.innerHTML = '<svg class="pilot" viewBox="-14 -34 104 62" aria-hidden="true"><path d="M0 0c8-9 24-11 42-11l10-13h7l-4 14c12 1 20 4 24 9-6 6-18 8-34 8l-12 13h-8l5-14C18 6 6 5 0 0Z"/></svg>';
  const stops = parts.map((part, i) => {
    const li = document.createElement("li"), button = Object.assign(document.createElement("button"), { type: "button" });
    button.append(Object.assign(document.createElement("strong"), { textContent: part.dataset.title }), document.createElement("span"));
    button.addEventListener("click", () => go(i, true));
    li.append(button);
    route.append(li);
    part.setAttribute("role", "group"); // read aloud as soon as the focus moves into it: which question this is about
    part.setAttribute("aria-label", part.dataset.ask || part.dataset.title);
    return button;
  });
  const next = Object.assign(document.createElement("button"), { type: "button", className: "secondary" });
  const actions = form.querySelector(":scope > .actions");
  let at = 0;
  const tell = () => stops.forEach((s, i) => { s.lastChild.textContent = ANSWERS[parts[i].dataset.part]?.() || "…"; s.setAttribute("aria-label", `${i + 1}/${parts.length} ${s.firstChild.textContent}: ${s.lastChild.textContent}`); });
  const go = (to, focus = false) => {
    at = Math.max(0, Math.min(to, parts.length - 1));
    parts.forEach((p, i) => { p.hidden = i !== at; });
    stops.forEach((s, i) => { s.toggleAttribute("aria-current", i === at); if (i === at) s.setAttribute("aria-current", "step"); s.parentElement.classList.toggle("past", i < at); });
    route.style.setProperty("--at", at);
    next.hidden = at === parts.length - 1;
    if (!next.hidden) next.textContent = `${form.dataset.next}: ${parts[at + 1].dataset.title}`;
    tell();
    if (window.scene) { window.scene.rest = parts[at].dataset.ask; window.scene.fly(window.scene.rest); }
    if (focus) parts[at].querySelector("input:not([type=hidden], [type=checkbox]), textarea, select")?.focus({ preventScroll: true });
  };
  next.addEventListener("click", () => go(at + 1, true));
  actions.prepend(next);
  form.prepend(route);
  const help = document.querySelector("[data-assist]");
  document.querySelectorAll("main > .notice").forEach((n) => parts[0].prepend(n)); // a tip about the first question
  if (help) parts[0].append(help); // the suggestions belong to the words they are about
  form.querySelectorAll("[data-part] details.extra").forEach((d) => { d.open = true; d.classList.add("plain-extra"); });
  form.addEventListener("input", tell);
  form.addEventListener("keydown", (e) => { // Enter leads to the next question; the search starts from the last one, or with the button
    if (e.key === "Enter" && e.target.matches("input:not([type=checkbox])") && at < parts.length - 1) { e.preventDefault(); go(at + 1, true); }
  });
  form.addEventListener("invalid", (e) => { const i = parts.findIndex((p) => p.contains(e.target)); if (i >= 0 && i !== at) go(i); }, true);
  const wrong = parts.findIndex((p) => p.querySelector(".error, .need"));
  go(Math.max(wrong, 0));
}
