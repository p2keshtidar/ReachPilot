// The page of a company: start from an offer, filter offers, edit the profile.
const start = document.querySelector(".offers");
start?.addEventListener("click", (e) => {
  const b = e.target.closest("[data-offer]");
  if (!b) return;
  start.elements.offer.value = b.dataset.offer;
  start.elements.way.value = b.dataset.way;
});
const plain = (s) => s.toLowerCase().replaceAll("ä", "ae").replaceAll("ö", "oe").replaceAll("ü", "ue").replaceAll("ß", "ss");
document.querySelector("[data-offers]")?.addEventListener("input", (e) => {
  const words = plain(e.target.value).split(/\s+/).filter(Boolean);
  for (const li of document.querySelectorAll(".offer")) li.hidden = !words.every((w) => plain(li.textContent).includes(w));
  for (const group of document.querySelectorAll(".offer-group")) group.hidden = !group.querySelector(".offer:not([hidden])");
});
document.querySelector("[data-offers]")?.addEventListener("keydown", (e) => { if (e.key === "Enter") e.preventDefault(); });

const form = document.getElementById("firm-form");
document.querySelector("[data-add-offer]")?.addEventListener("click", () => {
  const list = document.querySelector(".edit-offers");
  const first = list.querySelector("[data-edit-offer]");
  if (!first) return;
  const copy = first.cloneNode(true);
  copy.querySelectorAll("[data-key]").forEach((x) => { if (x.type === "checkbox") x.checked = true; else if (x.tagName !== "SELECT") x.value = ""; });
  list.append(copy);
  copy.querySelector('[data-key="name"]').focus();
});
form?.addEventListener("submit", async (e) => {
  e.preventDefault();
  const data = Object.fromEntries(new FormData(form));
  data.facts = data.facts.split("\n").map((x) => x.trim()).filter(Boolean).slice(0, 40);
  data.offers = [...form.querySelectorAll("[data-edit-offer]")].map((li) =>
    Object.fromEntries([...li.querySelectorAll("[data-key]")].map((x) => [x.dataset.key, x.type === "checkbox" ? x.checked : x.value.trim()])));
  try { await api("PUT", `/api/firms/${form.dataset.firm}`, data); location.reload(); } catch (err) { toast(err.message, true); }
});
