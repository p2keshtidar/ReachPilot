// The matches as a pile of cards: to the right means it fits, to the left it does not. Every answer teaches the ranking, as the thumbs do.
const deck = document.getElementById("deck"), open = document.querySelector("[data-deck]");
if (deck && open) {
  const table = deck.querySelector(".deck-table"), count = deck.querySelector("[data-count]"), buttons = deck.querySelector(".deck-buttons"), help = deck.lastElementChild;
  const calm = () => matchMedia("(prefers-reduced-motion: reduce)").matches || "still" in document.documentElement.dataset;
  let pile = [], tally = [0, 0], saving = Promise.resolve();

  const card = (row) => {
    const c = document.createElement("article");
    c.className = "deck-card";
    c.dataset.id = row.id.slice(6);
    const lot = row.querySelector(".lot").cloneNode(true), org = row.querySelector(".org").cloneNode(true), fit = row.querySelector(".fit").cloneNode(true);
    for (const link of org.querySelectorAll("a")) { link.target = "_blank"; link.draggable = false; }
    c.append(lot, fit, org, Object.assign(document.createElement("b"), { className: "stamp yes", textContent: "👍" }), Object.assign(document.createElement("b"), { className: "stamp no", textContent: "👎" }));
    return c;
  };
  const lay = () => { // the first three lie on top of each other
    [...table.children].forEach((c, i) => { c.style.setProperty("--i", i); c.inert = i > 0; c.hidden = i > 2; });
    count.textContent = pile.length ? deck.dataset.left.replace("%s", pile.length) : deck.dataset.done.replace("%s", tally[1]).replace("%s", tally[0]);
    buttons.hidden = help.hidden = !pile.length;
    if (!pile.length) window.scene?.cheer(4);
  };
  const answer = (go) => {
    const c = table.firstElementChild;
    if (!c || c.dataset.gone) return;
    c.dataset.gone = "1";
    pile.shift();
    if (go !== "skip") {
      tally[go]++;
      saving = saving.then(() => api("POST", `/api/orgs/${c.dataset.id}/feedback`, { label: +go })).catch((err) => toast(err.message, true));
    }
    const x = { 1: 130, 0: -130, skip: 0 }[go];
    const done = () => { c.remove(); lay(); };
    if (calm()) { done(); return; }
    c.dataset.lean = go;
    c.animate([{ transform: getComputedStyle(c).transform }, { transform: `translate(${x}%, ${go === "skip" ? "-140%" : "-12%"}) rotate(${x / 7}deg)`, opacity: 0 }], { duration: 300, easing: "cubic-bezier(.4, 0, .9, .6)", fill: "forwards" }).finished.then(done);
  };

  let from = null;
  table.addEventListener("pointerdown", (e) => {
    const c = e.target.closest(".deck-card");
    if (!c || c.dataset.gone || e.target.closest("a") || e.button) return;
    from = { x: e.clientX, y: e.clientY, at: performance.now(), c };
    c.setPointerCapture(e.pointerId);
    c.classList.add("held");
  });
  table.addEventListener("pointermove", (e) => {
    if (!from) return;
    const dx = e.clientX - from.x, dy = e.clientY - from.y;
    from.c.style.transform = `translate(${dx}px, ${dy * 0.4}px) rotate(${dx / 22}deg)`;
    from.c.style.setProperty("--lean", Math.max(-1, Math.min(1, dx / 110)));
  });
  const drop = (e) => {
    if (!from) return;
    const { c, x, at } = from, dx = e.clientX - x, fast = Math.abs(dx) / Math.max(1, performance.now() - at) > 0.6 && Math.abs(dx) > 40;
    from = null;
    c.classList.remove("held");
    if (e.type === "pointerup" && (Math.abs(dx) > 110 || fast)) answer(dx > 0 ? 1 : 0);
    else { c.style.transform = ""; c.style.setProperty("--lean", 0); }
  };
  table.addEventListener("pointerup", drop);
  table.addEventListener("pointercancel", drop);

  buttons.addEventListener("click", (e) => { const go = e.target.closest("[data-go]")?.dataset.go; if (go) answer(go); });
  deck.addEventListener("keydown", (e) => {
    const go = { ArrowRight: 1, ArrowLeft: 0, ArrowUp: "skip" }[e.key];
    if (go !== undefined) { e.preventDefault(); answer(go); }
  });
  open.addEventListener("click", () => {
    const rows = [...document.querySelectorAll(".match")].filter((r) => !r.hidden);
    const fresh = rows.filter((r) => !r.querySelector('.thumbs [aria-pressed="true"]')); // whoever has been judged already does not come again
    pile = fresh.length ? fresh : rows;
    tally = [0, 0];
    table.replaceChildren(...pile.map(card));
    deck.showModal();
    lay();
  });
  deck.querySelector("[data-close]").addEventListener("click", () => deck.close());
  deck.addEventListener("close", async () => { if (tally[0] + tally[1]) { await saving; location.reload(); } });
}
