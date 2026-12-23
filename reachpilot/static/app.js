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
    if (b.dataset.confirm && !confirm(b.dataset.confirm)) return;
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
    const written = c.organisations.filter((o) => o.message).length;
    if (c.status === "running" && c.progress.includes("Prüfung fertig") && (poll.dataset.checked === "0" || written > Number(poll.dataset.seen))) {
      location.reload();
      return;
    }
    if (c.status === "running" || c.status === "drafting") setTimeout(tick, 2000); else location.reload();
  };
  setTimeout(tick, 1500);
}

// Intake form: suggestions from the model. A click adds one to its field; nothing is added on its own.
const box = document.querySelector("[data-assist]");
if (box) {
  const form = document.querySelector("form.intake");
  const text = box.querySelector("[data-text]").dataset;
  const state = box.querySelector("[data-state]");
  const again = box.querySelector("[data-again]");
  const list = (name, sep = /[,;\n]/) => (form.elements[name]?.value || "").split(sep).map((x) => x.trim()).filter(Boolean);
  const load = async () => {
    state.textContent = text.wait;
    again.hidden = true;
    box.querySelector("[data-chips]").replaceChildren();
    box.querySelector("[data-warnings]").replaceChildren();
    let r;
    try {
      r = await api("POST", box.dataset.assist, {
        offer_summary: form.elements.offer_summary.value, job_titles: list("job_titles"), industries: list("industries"), regions: list("regions"),
        must_have: list("must_have", /\n/), nice_to_have: list("nice_to_have"), keywords: list("keywords"),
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
        const input = form.elements[s.field];
        input.value = [...list(s.field), s.value].join(", ");
        chip.remove();
      });
      groups[s.field].append(chip);
    }
  };
  again.addEventListener("click", load);
  load();
}

// Posting plan: count characters while typing, save changed texts.
document.querySelectorAll("[data-post]").forEach((card) => {
  const area = card.querySelector("textarea");
  const save = card.querySelector("[data-save-post]");
  area.addEventListener("input", () => (card.querySelector("[data-count]").textContent = area.value.length));
  save.addEventListener("click", async () => {
    const old = save.textContent;
    try { await api("PATCH", `/api/posts/${card.dataset.post}`, { text: area.value }); save.textContent = "✓"; } catch (err) { alert(err.message); }
    setTimeout(() => (save.textContent = old), 1500);
  });
});

// Start page: the example follows the chosen concept.
document.querySelectorAll('[name="concept"]').forEach((c) => c.addEventListener("change", () => {
  const box = document.getElementById("description");
  box.placeholder = c.dataset.example;
  document.querySelector(".describe details.csv").hidden = !!c.closest(".people");
}));
document.querySelector("[data-use-example]")?.addEventListener("click", () => {
  const box = document.getElementById("description");
  box.value = document.querySelector('[name="concept"]:checked').dataset.example;
  box.focus();
});
document.querySelector('[name="concept"]:checked')?.dispatchEvent(new Event("change"));

// Results: find in the list, remember where you stand with each organisation.
const filter = document.querySelector("[data-filter]");
if (filter) {
  const state = document.querySelector("[data-filter-state]");
  const apply = () => document.querySelectorAll(".results tbody tr").forEach((row) => {
    row.hidden = !row.querySelector(".org").textContent.toLowerCase().includes(filter.value.toLowerCase()) || (state.value && row.dataset.state !== state.value);
  });
  filter.addEventListener("input", apply);
  state.addEventListener("change", apply);
}
document.addEventListener("change", async (e) => {
  const s = e.target.closest("select[data-track]");
  if (!s) return;
  await api("PUT", `/api/orgs/${s.dataset.track}/track`, { state: s.value });
  const row = s.closest("tr");
  if (row) row.dataset.state = s.value;
});
document.getElementById("save-msg")?.addEventListener("click", async (e) => {
  e.preventDefault();
  await api("PATCH", `/api/messages/${e.target.dataset.id}`, { subject: document.getElementById("subject").value, body: document.getElementById("body").value });
  e.target.textContent = "✓";
});
