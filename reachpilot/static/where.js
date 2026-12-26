// The sites where these people or companies are: the links follow the words and the town in the two fields above them. The same rules as in where.py.
const box = document.getElementById("doors");
const [was, wo] = ["doors-was", "doors-wo"].map((id) => document.getElementById(id));
const tidy = (text) => text.trim().replace(/\s+/g, " ");
const link = (url, words, town) => {
  if (!url.includes("{was}")) return url.replace("{wo}", encodeURIComponent(town));
  return words ? url.replace("{was}", () => encodeURIComponent(words)).replace("{wo}", () => encodeURIComponent(town)) : new URL("/", url).href;
};
const refresh = () => {
  for (const li of box.querySelectorAll("[data-url]")) {
    const words = tidy(li.dataset.words.replace("{was}", () => was.value));
    li.querySelector("a").href = link(li.dataset.url, words, tidy(wo.value));
    const typed = li.querySelector("[data-type]");
    if (typed) { typed.hidden = !words; typed.querySelector("[data-shown]").textContent = words; }
  }
};
for (const field of [was, wo]) field.addEventListener("input", refresh);
