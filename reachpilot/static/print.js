// Letters and notices: print, and change the text of a notice while looking at it. Nothing typed here is stored.
document.querySelector("[data-print]").addEventListener("click", () => window.print());
document.querySelectorAll("[data-into]").forEach((field) => {
  const write = () => document.querySelectorAll(field.dataset.into).forEach((n) => (n.textContent = field.value));
  field.addEventListener("input", write);
});
