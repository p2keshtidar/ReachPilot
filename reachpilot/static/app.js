// Small progressive enhancement: API actions, polling while a campaign runs, tabs, copy buttons.
async function api(method, url, body) {
  const r = await fetch(url, { method, headers: body ? { "Content-Type": "application/json" } : {}, body: body ? JSON.stringify(body) : undefined });
  if (!r.ok) { const t = await r.text(); throw new Error(t); }
  return r.headers.get("content-type")?.includes("json") ? r.json() : r.text();
}

document.addEventListener("click", async (e) => {
  const b = e.target.closest("[data-api]");
  if (b) {
    e.preventDefault();
    b.disabled = true;
    try {
      const body = b.dataset.body ? JSON.parse(b.dataset.body) : undefined;
      const res = await api(b.dataset.method || "POST", b.dataset.api, body);
      if (b.dataset.report && res) {
        const out = document.querySelector(b.dataset.report);
        out.textContent = Object.entries(res).map(([k, v]) => `${k}: ${v}`).join("   ");
      }
      if (!b.dataset.stay) location.reload();
    } catch (err) { alert(err.message); } finally { b.disabled = false; }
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

document.addEventListener("change", async (e) => {
  const s = e.target.closest("select[data-contact]");
  if (s) {
    await api("PATCH", `/api/contacts/${s.dataset.contact}`, { legal_basis: s.value });
    location.reload();
  }
});

const poll = document.querySelector("[data-poll]");
if (poll) {
  const tick = async () => {
    const c = await api("GET", poll.dataset.poll);
    poll.textContent = c.progress;
    poll.scrollTop = poll.scrollHeight;
    if (c.status === "running" || c.status === "drafting") setTimeout(tick, 2000); else location.reload();
  };
  setTimeout(tick, 1500);
}
