// The running search as a radar screen. Every dot is a real organisation, every change something the search has just done.
const stage = document.querySelector("[data-live]");
if (stage) {
  const canvas = stage.querySelector("canvas");
  const g = canvas.getContext("2d");
  const list = stage.querySelector("ol");
  const line = stage.querySelector("[data-line]");
  const left = stage.querySelector("[data-left]");
  const counts = Object.fromEntries([...stage.querySelectorAll("[data-count]")].map((x) => [x.dataset.count, x]));
  const calm = matchMedia("(prefers-reduced-motion: reduce)").matches;
  const style = getComputedStyle(stage);
  const colour = (name) => style.getPropertyValue(name).trim();
  const C = { ring: colour("--ring"), text: colour("--dim"), dot: colour("--dot"), hit: colour("--hit"), fit: colour("--fit"), ink: colour("--night"), beam: colour("--beam") };
  const dots = new Map();
  const TURN = 2600; // one turn of the beam in milliseconds
  const born = performance.now();
  let version = -1, radius = 25, size = 0, ended = false;

  const fitCanvas = () => {
    const w = canvas.clientWidth, d = Math.min(devicePixelRatio || 1, 2);
    if (w === size) return;
    size = w;
    canvas.width = canvas.height = Math.round(w * d);
    g.setTransform(d, 0, 0, d, 0, 0);
  };

  const spot = (d) => {
    const r = (size / 2 - 16) * Math.sqrt(Math.min(d.km / radius, 1)); // the root gives the crowded centre more room
    const a = (d.deg * Math.PI) / 180;
    return [size / 2 + r * Math.sin(a), size / 2 - r * Math.cos(a)];
  };

  const draw = (now) => {
    fitCanvas();
    const m = size / 2, outer = m - 16, beam = ((now - born) / TURN) * Math.PI * 2;
    g.clearRect(0, 0, size, size);
    g.lineWidth = 1;
    g.font = `11px ${style.fontFamily}`;
    g.textAlign = "center";
    for (const part of [0.2, 0.4, 1]) {
      const r = outer * Math.sqrt(part);
      g.strokeStyle = C.ring;
      g.beginPath(); g.arc(m, m, r, 0, 7); g.stroke();
      g.fillStyle = C.text;
      g.fillText(`${Number((radius * part).toPrecision(2)).toLocaleString(document.documentElement.lang)} km`, m, m + r - 6);
    }
    if (!calm && g.createConicGradient) {
      const light = g.createConicGradient(beam - Math.PI / 2 - 1.2, m, m);
      light.addColorStop(0, "transparent");
      light.addColorStop(1.2 / (Math.PI * 2), C.beam);
      light.addColorStop(1.2 / (Math.PI * 2) + 0.001, "transparent");
      g.fillStyle = light;
      g.beginPath(); g.arc(m, m, outer, 0, 7); g.fill();
    }
    g.fillStyle = C.fit;
    g.beginPath(); g.arc(m, m, 4, 0, 7); g.fill();
    let moving = false;
    for (const d of dots.values()) {
      const [x, y] = spot(d);
      const grown = calm ? 1 : Math.min(1, Math.max(0, (now - d.at) / 420));
      const since = calm ? 1 : Math.min(1, (now - d.changed) / 500);
      if (grown < 1 || since < 1) moving = true;
      // afterglow: a dot is brightest right after the beam has passed it
      const behind = calm ? 0.5 : (((beam - (d.deg * Math.PI) / 180) % (Math.PI * 2)) + Math.PI * 2) % (Math.PI * 2);
      const glow = calm ? 0.6 : Math.max(0.35, 1 - behind / 3.2);
      const to = { found: 2, read: 2.6, names: 4, chosen: 5, fits: 9, out: 2.4 }[d.state];
      const from = { found: 0, read: 2, names: 2.4, chosen: 4, fits: 5, out: 5 }[d.state];
      const r = (from + (to - from) * since) * grown;
      g.globalAlpha = { found: 0.55 * glow, read: 0.75 * glow, names: Math.max(0.6, glow), chosen: 1, fits: 1, out: 0.3 }[d.state];
      g.fillStyle = { found: C.dot, read: C.dot, names: C.hit, chosen: C.hit, fits: C.fit, out: C.dot }[d.state];
      g.beginPath(); g.arc(x, y, Math.max(r, 0), 0, 7); g.fill();
      if (since < 1 && ["names", "chosen", "fits"].includes(d.state)) { // a ring runs outwards whenever something good happens
        g.globalAlpha = 1 - since;
        g.strokeStyle = d.state === "fits" ? C.fit : C.hit;
        g.lineWidth = 1.5;
        g.beginPath(); g.arc(x, y, r + 18 * Math.max(since, 0), 0, 7); g.stroke();
      }
      g.globalAlpha = 1;
      if (d.state === "fits" && d.rank) {
        g.fillStyle = C.ink;
        g.font = `700 10px ${style.fontFamily}`;
        g.fillText(d.rank, x, y + 3.5);
      }
    }
    if (!ended && (!calm || moving)) requestAnimationFrame(draw);
  };

  // the best matches so far, moving up and down while more are judged
  const rank = () => {
    const best = [...dots.values()].filter((d) => d.state === "fits").sort((a, b) => b.score - a.score);
    best.forEach((d, i) => (d.rank = i + 1));
    const before = new Map([...list.children].map((li) => [li.dataset.k, li.getBoundingClientRect().top]));
    const shown = best.slice(0, Number(list.dataset.most));
    for (const d of shown) {
      if (!d.li) {
        d.li = document.createElement("li");
        d.li.dataset.k = d.k;
        const name = document.createElement("a");
        name.href = `/orgs/${d.org}`;
        name.textContent = d.name;
        const about = Object.assign(document.createElement("span"), { textContent: d.title || d.reason || d.city || "" });
        const met = Object.assign(document.createElement("b"), { textContent: d.asked ? `${d.met}/${d.asked}` : "" });
        if (d.asked) met.title = list.dataset.met.replace("%s", `${d.met}/${d.asked}`);
        d.li.append(name, met, about);
      }
    }
    list.replaceChildren(...shown.map((d) => d.li));
    if (calm) return;
    for (const li of list.children) {
      const old = before.get(li.dataset.k), top = li.getBoundingClientRect().top;
      if (old === undefined) li.animate([{ opacity: 0, transform: "translateX(1.5rem)" }, { opacity: 1, transform: "none" }], { duration: 260, easing: "ease-out" });
      else if (old !== top) li.animate([{ transform: `translateY(${old - top}px)` }, { transform: "none" }], { duration: 260, easing: "ease-out" });
    }
  };

  const ORDER = ["found", "read", "names", "chosen", "fits"];
  const take = (news) => {
    version = news.version;
    radius = news.radius;
    stage.querySelector("[data-spread]").hidden = news.true_direction || !news.dots.length;
    const now = performance.now();
    let judged = false;
    for (const d of news.dots) {
      const old = dots.get(d.k);
      if (!old) dots.set(d.k, { ...d, at: now + (calm ? 0 : Math.min(d.km / radius, 1) * 380), changed: now });
      else if (old.state !== d.state) { Object.assign(old, d, { changed: now }); judged ||= d.state === "fits"; }
      else Object.assign(old, d);
    }
    const all = [...dots.values()];
    const past = (state) => all.filter((d) => ORDER.indexOf(d.state) >= ORDER.indexOf(state)).length;
    counts.found.textContent = all.length;
    counts.read.textContent = Math.max(past("read"), +counts.read.textContent); // what was sorted out has been read too
    counts.fits.textContent = past("fits");
    window.scene?.search(all.length, past("read"), past("fits"), stage.dataset); // the town above takes part
    if (judged || (!list.children.length && past("fits"))) rank();
    // only the thorough search takes long enough for an estimate
    const done = past("fits") + all.filter((d) => d.state === "out").length, open = all.filter((d) => d.state === "chosen").length;
    if (news.seconds > 15 && done > 1 && open) {
      take.since ||= { done, at: news.seconds };
      const rest = ((news.seconds - take.since.at) / Math.max(done - take.since.done, 1)) * open;
      if (done > take.since.done) left.textContent = `${left.dataset.text} ${rest > 90 ? `${Math.round(rest / 60)} ${left.dataset.minutes}` : `${Math.max(10, Math.round(rest / 10) * 10)} ${left.dataset.seconds}`}`;
    }
    if (calm) requestAnimationFrame(draw);
  };

  // the finished page takes the radar over from here, see results.js
  const arrive = () => {
    ended = true;
    const r = canvas.getBoundingClientRect();
    const next = stage.dataset.next ? new URL(stage.dataset.next, location.href) : null; // the online demo goes on to another page
    try { sessionStorage.setItem("reachpilot-arrive", JSON.stringify([(next || location).pathname, r.left, r.top, r.width])); } catch { /* private window */ }
    if (next) location.href = next; else location.reload();
  };

  const look = async () => {
    let news;
    try { news = await api("GET", `${stage.dataset.live}?since=${version}`); } catch { setTimeout(look, 2000); return; }
    if (news.line && line.textContent !== news.line) line.textContent = news.line;
    if (news.dots) take(news);
    const working = news.status === "running" || news.status === "drafting";
    if (!working || (stage.dataset.thorough && news.checked)) { setTimeout(arrive, news.dots && !calm ? 350 : 0); return; }
    setTimeout(look, dots.size ? 180 : 120);
  };
  requestAnimationFrame(draw);
  look();
}
