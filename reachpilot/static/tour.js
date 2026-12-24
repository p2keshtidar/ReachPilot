// The round of visits: a stop and its number on the drawing belong together.
document.querySelectorAll("[data-stop], [data-spot]").forEach((el) => {
  const nr = el.dataset.stop || el.dataset.spot;
  const mark = (on) => document.querySelectorAll(`[data-stop="${nr}"], [data-spot="${nr}"]`).forEach((x) => x.classList.toggle("lit", on));
  for (const [name, on] of [["pointerenter", true], ["pointerleave", false], ["focusin", true], ["focusout", false]]) el.addEventListener(name, () => mark(on));
});
