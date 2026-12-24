// Who is open at this moment? The server reads the opening hours (hours.py), this page keeps the answer right while it stays open.
const words = JSON.parse(document.getElementById("open-words").textContent);
const DAY = 24 * 60;
const pad = (n) => String(n).padStart(2, "0");
const clock = (m) => (m === DAY ? "24:00" : `${pad(Math.floor(m / 60) % 24)}:${pad(m % 60)}`);
const fill = (text, ...values) => values.reduce((t, v) => t.replace("%s", v), text);
const shifted = (now, days) => new Date(now.getFullYear(), now.getMonth(), now.getDate() + days);
const key = (d) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;

// The times of one day, or null if nobody knows them: a holiday the map says nothing about, Christmas Eve
const spansOn = (week, d) => (key(d) in words.odd ? (words.odd[key(d)] ? week.h : null) : week.d[(d.getDay() + 6) % 7]);

export function stateOf(week, now) {
  const minute = now.getHours() * 60 + now.getMinutes();
  const late = (spansOn(week, shifted(now, -1)) || []).find(([, end]) => minute + DAY < end);
  if (late) return ["open", fill(words.open, clock(late[1] - DAY))];
  const today = spansOn(week, now);
  if (!today) return ["", words.odd[key(now)] ? words.holiday : words.eve];
  const here = today.find(([a, b]) => a <= minute && minute < b);
  if (here) return ["open", fill(words.open, clock(here[1]))];
  const soon = today.find(([a]) => a > minute);
  if (soon) return ["shut", fill(words.today, clock(soon[0]))];
  for (let i = 1; i <= 7; i++) {
    const day = shifted(now, i), spans = spansOn(week, day);
    if (!spans) break; // no promise across a holiday
    if (spans.length) return ["shut", i === 1 ? fill(words.tomorrow, clock(spans[0][0])) : fill(words.later, words.days[(day.getDay() + 6) % 7], clock(spans[0][0]))];
  }
  return ["shut", words.shut];
}

function show() {
  const now = new Date();
  const all = [...document.querySelectorAll("[data-week]")];
  for (const el of all) {
    const [state, text] = stateOf(JSON.parse(el.dataset.week), now);
    el.dataset.now = state;
    el.textContent = text;
    el.hidden = false;
  }
  const count = document.querySelector("[data-open-count]");
  if (count) count.textContent = `(${all.filter((x) => x.dataset.now === "open").length})`;
  document.dispatchEvent(new Event("clock"));
}
show();
setInterval(show, 30000);
document.addEventListener("visibilitychange", () => { if (!document.hidden) show(); });
