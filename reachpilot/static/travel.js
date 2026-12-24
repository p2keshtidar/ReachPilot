// Loaded before the first paint: which light lies over the town, and how one page turns into the next one.
(() => {
  const html = document.documentElement;
  const dark = matchMedia("(prefers-color-scheme: dark)");
  const light = () => {
    const now = new Date(), hour = now.getHours() + now.getMinutes() / 60;
    const turn = Math.cos((2 * Math.PI * ((now - new Date(now.getFullYear(), 0, 0)) / 864e5 + 10)) / 365); // 1 at midwinter, -1 at midsummer
    const rise = 6.7 + 1.5 * turn, set = 18.9 - 2.6 * turn; // close enough for Germany, summer time included
    html.dataset.time = dark.matches || hour < rise - 0.7 || hour > set + 0.7 ? "night" : hour < rise + 0.9 ? "dawn" : hour > set - 0.9 ? "dusk" : "day";
    html.dataset.season = ["winter", "winter", "spring", "spring", "spring", "summer", "summer", "summer", "autumn", "autumn", "autumn", "winter"][now.getMonth()];
    html.style.setProperty("--sun", Math.max(0, Math.min(1, (hour - rise) / (set - rise))).toFixed(3));
  };
  // Whoever drags the sun decides about the time of day, until the tab is closed. part: 0 = left edge, 1 = right edge
  const own = light;
  let pulled = null;
  try { pulled = JSON.parse(sessionStorage.getItem("reachpilot-sun")); } catch { /* private window */ }
  const now = () => {
    own();
    if (pulled === null) return;
    html.dataset.time = pulled < 0.1 || pulled > 0.9 ? "night" : pulled < 0.26 ? "dawn" : pulled > 0.74 ? "dusk" : "day";
    html.style.setProperty("--sun", pulled);
  };
  window.daylight = (part) => {
    if (part !== undefined) {
      pulled = part;
      try { if (part === null) sessionStorage.removeItem("reachpilot-sun"); else sessionStorage.setItem("reachpilot-sun", part); } catch { /* private window */ }
      now();
    }
    return pulled;
  };
  addEventListener("DOMContentLoaded", () => {
    const button = document.querySelector("[data-light]");
    if (!button) return;
    button.hidden = false;
    button.addEventListener("click", () => {
      const to = html.dataset.time === "night" ? 0.5 : 0.02;
      window.daylight(null); // is the real light the wanted one? Then the clock may go on
      if ((html.dataset.time === "night") !== (to < 0.1)) window.daylight(to);
      dispatchEvent(new Event("daylight"));
    });
  });
  now();
  dark.addEventListener("change", now);
  setInterval(now, 60000);
  try { if (localStorage.getItem("reachpilot-still")) html.dataset.still = ""; } catch { /* private window */ }

  // From one page to the next the camera drives along the street. Into a running search it dives into the town, on the way back it turns round.
  const org = (url) => url?.match(/\/(?:orgs\/|match-)(\d+)/)?.[1];
  const row = (id) => id && document.querySelector(`#match-${id} .org > a`);
  const morph = (link) => { // the name in the list becomes the headline of the page
    if (!link) return;
    const head = document.querySelector("h1.page");
    if (head) head.style.viewTransitionName = "none";
    link.style.viewTransitionName = "headline";
  };
  addEventListener("pageswap", (e) => { if (e.viewTransition) morph(row(org(e.activation?.entry?.url))); });
  addEventListener("pagereveal", (e) => {
    if (!e.viewTransition) return;
    const go = window.navigation?.activation, from = go?.from?.url;
    const back = go?.navigationType === "traverse" && go.entry.index < go.from?.index;
    if (document.querySelector("[data-live]")) e.viewTransition.types?.add("dive");
    else if (back || (org(from) && row(org(from)))) e.viewTransition.types?.add("back");
    const link = row(org(from));
    if (!link) return;
    morph(link);
    e.viewTransition.finished.finally(() => { link.style.viewTransitionName = ""; });
  });
})();
