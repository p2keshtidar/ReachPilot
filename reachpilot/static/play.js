// The town can be touched: houses, plane, sun, clouds, car and town sign. Everything here is extra; every way to a result also exists as a link, a button or a field.
const scene = window.scene;
const de = document.documentElement.lang === "de";
const say = (german, english) => (de ? german : english);
if (scene) {
  const root = scene.root, hero = root.parentElement;
  const still = () => matchMedia("(prefers-reduced-motion: reduce)").matches || "still" in document.documentElement.dataset;
  const part = (selector) => root.querySelector(selector);
  const inside = (el, e) => new DOMPoint(e.clientX, e.clientY).matrixTransform(el.getScreenCTM().inverse());
  const place = (e) => { const r = root.getBoundingClientRect(); return [e.clientX - r.left, e.clientY - r.top]; };

  // --- a small sign that says what will happen -------------------------------------------------------------------------------------------
  const tip = Object.assign(document.createElement("div"), { className: "scene-tip", hidden: true });
  tip.append(document.createElement("strong"), document.createElement("span"));
  hero.append(tip);
  const hint = (el, title, more = "") => {
    const b = el.getBoundingClientRect(), h = hero.getBoundingClientRect();
    tip.firstChild.textContent = title;
    tip.lastChild.textContent = more;
    tip.hidden = false;
    const half = tip.offsetWidth / 2 + 8;
    tip.style.left = `${Math.max(half, Math.min(h.width - half, b.left + b.width / 2 - h.left))}px`;
    tip.style.top = `${Math.max(tip.offsetHeight + 6, b.top - h.top - 6)}px`;
  };
  const hush = () => { tip.hidden = true; };

  // --- houses ----------------------------------------------------------------------------------------------------------------------------
  const WISHES = { // on the start page every house knows a sentence
    cafe: ["Restaurant für meinen runden Geburtstag", "Restaurant for my 50th birthday"], townhall: ["Wir suchen öffentliche Aufträge", "We are looking for public contracts"],
    workshop: ["Unser Wasserhahn tropft", "Our tap is dripping"], school: ["Ich suche einen Sprachkurs am Abend", "I am looking for a language course"],
    shop: ["Wir suchen Läden, die unsere Produkte verkaufen", "We need shops that sell our products"], office: ["Ich suche eine Stelle im Büro", "I am looking for an office job"],
    flats: ["Wir suchen eine Wohnung mit drei Zimmern", "We are looking for a flat with three rooms"], tall: ["Ich ziehe um und brauche Hilfe", "I am moving house"],
    house: ["Ich bin neu hier und suche Leute", "I am new here and want to make friends"], cottage: ["Wir suchen einen Babysitter", "We need a babysitter"],
    hotel: ["Unterkunft für vier Personen am See", "A place to stay for four people"], clinic: ["Ich brauche einen Termin beim Zahnarzt", "I need a dentist"], law: ["Ich brauche einen Anwalt für Mietrecht", "I need a lawyer for tenancy law"],
    stage: ["Unsere Band sucht Auftritte", "Our band is looking for gigs"], club: ["Unser Verein sucht Sponsoren", "Our club is looking for sponsors"], garden: ["Wer schneidet unsere Hecke", "Who can cut our hedge"],
    depot: ["Wir brauchen einen Transporter für einen Tag", "Rent a van for one day"], factory: ["Hersteller gesucht, der für uns produziert", "We need a manufacturer"], lab: ["Unsere Firma braucht einen Zuschuss für die Entwicklung", "Grants for our research"], site: ["Wir wollen unser Haus umbauen", "We want to extend our house"],
  };
  const find = document.getElementById("find");
  let writing;
  const type = (text) => { // letter by letter, so that the town can grow with the sentence
    clearInterval(writing);
    let n = still() ? text.length : 0;
    find.focus({ preventScroll: true });
    const step = () => { find.value = text.slice(0, n); find.dispatchEvent(new Event("input", { bubbles: true })); if (n >= text.length) clearInterval(writing); n += 2; };
    step();
    writing = setInterval(step, 34);
  };
  find?.addEventListener("keydown", () => clearInterval(writing));
  const hop = (g, high = 16) => { if (!still()) g.animate([{ transform: "none" }, { transform: `translateY(${-high}px) scale(1.02, 1.05)`, offset: 0.4 }, { transform: "translateY(0) scale(1.04, .94)", offset: 0.75 }, { transform: "none" }], { duration: 430, easing: "ease-out" }); };
  const matchOf = (g) => (g?.dataset.nr !== undefined ? scene.state.matches?.[g.dataset.nr] : undefined);
  const wishOf = (g) => (find && !find.closest("[hidden]") ? WISHES[g.dataset.kind]?.[de ? 0 : 1] : undefined);
  const towns = part(".towns");
  towns.addEventListener("pointerover", (e) => {
    const g = e.target.closest(".b");
    if (!g || g.contains(e.relatedTarget)) return;
    const match = matchOf(g), wish = wishOf(g);
    if (match) { hint(g, `${+g.dataset.nr + 1}. ${match.name}`, match.sub); match.row.classList.add("lit"); } else if (wish) hint(g, wish, say("Klick mich an", "Click me"));
  });
  towns.addEventListener("pointerout", (e) => {
    const g = e.target.closest(".b");
    if (!g || g.contains(e.relatedTarget)) return;
    matchOf(g)?.row.classList.remove("lit");
    hush();
  });
  towns.addEventListener("click", (e) => {
    const g = e.target.closest(".b");
    if (!g) return;
    hop(g);
    const match = matchOf(g), wish = wishOf(g);
    if (match) { match.row.scrollIntoView({ block: "nearest" }); setTimeout(() => match.link.click(), still() ? 0 : 260); return; }
    if (wish) { hush(); type(wish); return; }
    g.querySelectorAll(":scope > .win, :scope > :not(.snow) .win").forEach((w) => { if (Math.random() < 0.6) w.classList.toggle("dimmed"); }); // somebody comes home, somebody goes to bed
  });
  scene.state.matches?.forEach((m, i) => { // the row in the list wakes its house
    const house = () => towns.lastElementChild.querySelector(`[data-nr="${i}"]`);
    m.row.addEventListener("pointerenter", () => { const g = house(); if (g) { g.classList.add("lit"); hop(g, 10); } });
    m.row.addEventListener("pointerleave", () => house()?.classList.remove("lit"));
    new MutationObserver(() => house()?.classList.toggle("shut", m.row.hidden)).observe(m.row, { attributes: true, attributeFilter: ["hidden"] });
  });

  if (find && !still()) setTimeout(() => { if (!find.value && !document.querySelector(".crumbs:not([hidden])")) scene.fly(say("Klick auf ein Haus!", "Click on a house!")); }, 6000);

  // --- the plane flies where it is sent ----------------------------------------------------------------------------------------------------
  const flight = part(".flight"), steer = part(".steer");
  const p = { x: 0, y: 0, vx: 0, vy: 0, tx: 0, ty: 0, held: false, on: false, tour: [] };
  const wanted = (e) => { const at = inside(flight, e); return [at.x - 35, at.y + 2]; };
  const flying = () => {
    const pull = p.held ? 0.16 : 0.018, brake = p.held ? 0.62 : 0.88;
    p.vx = (p.vx + (p.tx - p.x) * pull) * brake;
    p.vy = (p.vy + (p.ty - p.y) * pull) * brake;
    p.x += p.vx; p.y += p.vy;
    steer.setAttribute("transform", `translate(${p.x.toFixed(1)} ${p.y.toFixed(1)}) rotate(${Math.max(-24, Math.min(24, p.vy * 2.2)).toFixed(1)} 35 0)`);
    if (p.tour.length && Math.hypot(p.tx - p.x, p.ty - p.y) < 90) { const next = p.tour.shift(); if (next.jump) { p.x = next.x; p.y = next.y; } else { [p.tx, p.ty] = [next.x, next.y]; } }
    if (Math.hypot(p.vx, p.vy) > 5 && !p.trail) { p.trail = true; scene.air.trail(flight, 400); setTimeout(() => { p.trail = false; }, 420); }
    if (p.held || p.tour.length || Math.hypot(p.vx, p.vy) > 0.04 || Math.hypot(p.tx - p.x, p.ty - p.y) > 0.3) requestAnimationFrame(flying); else p.on = false;
  };
  const start = () => { if (!p.on) { p.on = true; requestAnimationFrame(flying); } };
  const plane = part(".bob");
  plane.addEventListener("pointerdown", (e) => { e.preventDefault(); e.stopPropagation(); plane.setPointerCapture(e.pointerId); p.held = true; p.tour = []; [p.tx, p.ty] = wanted(e); hush(); start(); });
  plane.addEventListener("pointermove", (e) => { if (p.held) [p.tx, p.ty] = wanted(e); });
  const letGo = (e) => { if (!p.held) return; e.stopPropagation(); p.held = false; p.tx += p.vx * 9; p.ty = Math.min(p.ty + p.vy * 9, 90); }; // thrown, it glides on
  plane.addEventListener("pointerup", letGo);
  plane.addEventListener("pointercancel", letGo);
  plane.addEventListener("pointerenter", () => { if (!p.held) hint(part(".plane"), say("Zieh mich", "Drag me"), say("oder klick in den Himmel", "or click into the sky")); });
  plane.addEventListener("pointerleave", hush);
  root.addEventListener("click", (e) => { // a click into the sky
    if (e.target !== root || root.classList.contains("searching") || still()) return;
    const [x, y] = wanted(e);
    if (y > 130) return;
    if (x < p.x - 120) { p.tour = [{ jump: true, x: x - 1300, y: y + 40 }, { x, y }]; [p.tx, p.ty] = [p.x + 1300, p.y - 120]; } else { p.tour = []; [p.tx, p.ty] = [x, y]; } // nobody flies backwards
    start();
  });
  const banner = scene.fly.bind(scene);
  scene.fly = (text) => { p.tour = []; p.tx = p.ty = 0; start(); banner(text); }; // with a new banner it goes back to its place

  // --- sun and moon --------------------------------------------------------------------------------------------------------------------------
  const orb = part(".orb"), sky = part(".heaven svg");
  const hang = () => {
    const f = window.daylight?.();
    if (f === null || f === undefined) { orb.style.transform = ""; return; }
    const { x, y, width, height } = sky.viewBox.baseVal;
    orb.style.transform = `translate(${x + 30 + f * (width - 60)}px, ${y + height * 0.62 - Math.sin(f * Math.PI) * height * 0.42}px)`;
  };
  hang();
  addEventListener("daylight", hang);
  let pulling = false;
  orb.addEventListener("pointerdown", (e) => { e.preventDefault(); e.stopPropagation(); orb.setPointerCapture(e.pointerId); pulling = true; hush(); });
  orb.addEventListener("pointermove", (e) => {
    if (!pulling) return;
    window.daylight(+Math.max(0, Math.min(1, place(e)[0] / root.clientWidth)).toFixed(3));
    hang();
  });
  for (const end of ["pointerup", "pointercancel"]) orb.addEventListener(end, () => { pulling = false; });
  orb.addEventListener("dblclick", () => { window.daylight(null); hang(); });
  orb.addEventListener("pointerenter", () => { if (!pulling) hint(orb.querySelector(".sun"), say("Zieh mich über den Himmel", "Drag me across the sky"), window.daylight?.() === null ? "" : say("Doppelklick: echte Uhrzeit", "Double click: real time")); });
  orb.addEventListener("pointerleave", hush);
  new ResizeObserver(hang).observe(root);

  // --- clouds, car, town sign ----------------------------------------------------------------------------------------------------------------
  root.querySelectorAll(".cloud").forEach((c) => c.addEventListener("click", (e) => {
    e.stopPropagation();
    const b = c.getBoundingClientRect(), r = root.getBoundingClientRect();
    if (!still()) { scene.air.shower(b.left + b.width / 2 - r.left, b.bottom - r.top - 8, b.width * 0.8); c.animate([{ scale: 1 }, { scale: 0.93 }, { scale: 1 }], { duration: 300 }); }
  }));
  const car = part(".car g");
  car.addEventListener("click", (e) => {
    e.stopPropagation();
    for (const a of car.getAnimations()) { a.updatePlaybackRate(5); setTimeout(() => a.updatePlaybackRate(1), 2200); }
  });
  const board = part(".board"), radius = document.querySelector("form.intake")?.elements.radius_km;
  if (radius) { // in the form the sign is a handle for the distance
    root.classList.add("sign-pull");
    let from = null;
    const more = () => hint(board, `${radius.value} km`, say("nach links oder rechts ziehen", "drag to the left or right"));
    board.addEventListener("pointerenter", more);
    board.addEventListener("pointerleave", () => { if (!from) hush(); });
    board.addEventListener("pointerdown", (e) => { e.preventDefault(); e.stopPropagation(); board.setPointerCapture(e.pointerId); from = [e.clientX, +radius.value || 25]; });
    board.addEventListener("pointermove", (e) => {
      if (!from) return;
      const km = Math.max(1, Math.min(+radius.max || 200, Math.round(from[1] * Math.exp((e.clientX - from[0]) / 160))));
      if (km === +radius.value) return;
      radius.value = km;
      radius.dispatchEvent(new Event("input", { bubbles: true }));
      more();
    });
    for (const end of ["pointerup", "pointercancel"]) board.addEventListener(end, () => { from = null; radius.dispatchEvent(new Event("change", { bubbles: true })); });
  }
}

// The two big doors lean towards the pointer.
document.querySelectorAll(".door").forEach((door) => {
  door.addEventListener("pointermove", (e) => {
    if (e.pointerType === "touch" || matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    const r = door.getBoundingClientRect();
    door.style.transform = `perspective(900px) rotateY(${(((e.clientX - r.left) / r.width - 0.5) * 9).toFixed(2)}deg) rotateX(${((0.5 - (e.clientY - r.top) / r.height) * 9).toFixed(2)}deg) translateZ(8px)`;
  });
  door.addEventListener("pointerleave", () => { door.style.transform = ""; });
});
