// The audience finder: how many places there are nearby, one question after the other, because the map answers slowly the first time.
const asked = new Map();
for (const box of document.querySelectorAll(".aud-near")) for (const tag of box.querySelectorAll("[data-kind]")) {
  const key = tag.dataset.kind;
  if (!asked.has(key)) asked.set(key, []);
  asked.get(key).push(tag);
}
const place = document.querySelector(".aud-near")?.dataset.place;
for (const [kind, tags] of asked) {
  tags.forEach((t) => t.classList.add("counting"));
  try {
    const { many } = await api("GET", `/api/audience/near?kind=${encodeURIComponent(kind)}&place=${encodeURIComponent(place)}`);
    tags.forEach((t) => { t.replaceChildren(Object.assign(document.createElement("b"), { textContent: many.toLocaleString(document.documentElement.lang) }), ` ${kind}`); });
  } catch { tags.forEach((t) => { t.title = t.parentElement.dataset.none; }); }
  tags.forEach((t) => t.classList.remove("counting"));
}
// Not more than three audiences at once: every one gets a search of its own, and those take time.
const boxes = [...document.querySelectorAll('.aud input[name="who"]')];
const limit = () => { const full = boxes.filter((b) => b.checked).length >= 3; boxes.forEach((b) => { b.disabled = full && !b.checked; b.closest(".aud").classList.toggle("on", b.checked); }); };
boxes.forEach((b) => b.addEventListener("change", limit));
limit();
document.getElementById("aud-start")?.addEventListener("submit", (e) => { const go = e.target.querySelector("button.go"); go.disabled = true; });
