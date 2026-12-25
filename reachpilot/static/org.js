// One organisation: reminders, reading a reply, and filing the result of a call.
const make = (tag, props = {}, ...children) => {
  const n = Object.assign(document.createElement(tag), props);
  n.append(...children);
  return n;
};
document.querySelector("[data-due]")?.addEventListener("change", async (e) => {
  try { await api("PUT", `/api/orgs/${e.target.dataset.due}/track`, { due: e.target.value }); toast("✓"); } catch (err) { toast(err.message, true); }
});

const replyForm = document.getElementById("reply-form");
replyForm?.addEventListener("submit", async (e) => {
  e.preventDefault();
  const id = replyForm.dataset.org;
  const words = JSON.parse(document.getElementById("reply-words").textContent);
  const out = document.getElementById("reply-result");
  let r;
  try { r = await api("POST", `/api/orgs/${id}/reply`, { text: document.getElementById("reply").value }); } catch (err) { toast(err.message, true); return; }
  if (!r.kind) return;
  const parts = [make("h3", { textContent: r.label })];
  if (!r.sure) parts.push(make("p", { className: "muted", textContent: words.unsure }));
  const facts = make("dl", { className: "facts" });
  const fact = (name, ...values) => values.length && facts.append(make("dt", { textContent: name }), make("dd", {}, ...values));
  fact(words.dates, ...r.dates.flatMap((at, i) => [make("span", { textContent: `${r.date_words[i]} ` }),
    make("a", { href: `/api/orgs/${id}/appointment.ics?at=${encodeURIComponent(at)}`, textContent: words.calendar }), make("br")]));
  fact(words.money, ...(r.money.length ? [r.money.join(", ")] : []));
  fact(words.questions, ...r.questions.map((q) => make("div", { textContent: q })));
  fact(words.wants, ...(r.wants.length ? [r.wants.join(", ")] : []));
  if (facts.children.length) parts.push(facts);
  for (const a of r.answers) {
    const area = make("textarea", { value: a.text, className: "tall" });
    area.setAttribute("aria-label", a.title);
    const copy = make("button", { type: "button", className: "secondary", textContent: words.copy });
    copy.addEventListener("click", async () => { await navigator.clipboard.writeText(area.value); copy.textContent = words.copied; setTimeout(() => (copy.textContent = words.copy), 1500); });
    parts.push(make("details", { open: a === r.answers[0] }, make("summary", { textContent: a.title }), area, copy));
  }
  if (r.kind === "stop") {
    parts.push(make("button", { type: "button", className: "go", textContent: words.block, onclick: async () => { await api("POST", `/api/orgs/${id}/block`); location.reload(); } }));
  } else if (r.state) {
    parts.push(make("button", { type: "button", className: "go", textContent: `${words.set}: ${words[r.state]}`,
      onclick: async () => { await api("PUT", `/api/orgs/${id}/track`, { state: r.state }); location.reload(); } }));
  }
  out.replaceChildren(...parts);
  out.hidden = false;
});

const callForm = document.getElementById("call-form");
callForm?.addEventListener("submit", async (e) => {
  e.preventDefault();
  try {
    await api("POST", `/api/orgs/${callForm.dataset.org}/call`, { outcome: e.submitter.value, note: document.getElementById("call-note").value });
    location.href = callForm.dataset.next;
  } catch (err) { toast(err.message, true); }
});

// "/orgs/7#way-7-postkarte": the way somebody was sent to is open already
const wanted = location.hash.startsWith("#way-") && document.getElementById(location.hash.slice(1));
if (wanted) {
  for (let d = wanted.closest("details"); d; d = d.parentElement.closest("details")) d.open = true;
  wanted.closest(".idea-way").scrollIntoView({ block: "center" });
}
