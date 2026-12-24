// The goal finder of reachpilot/intent.py, shrunk by scripts/small_model.py and calculated here in the browser.
const fold = (s) => s.toLowerCase().replaceAll("ä", "ae").replaceAll("ö", "oe").replaceAll("ü", "ue").replaceAll("ß", "ss").normalize("NFKD").replace(/[\u0300-\u036f]/g, "");

// The same words are ignored as in intent.py: "I am looking for" says nothing about the goal, only who is speaking.
function clean(model, text) {
  const words = fold(text).match(/[a-z0-9]+/g) || [];
  const [filler, one, many] = model.ignore;
  const left = words.filter((w) => !filler.includes(w) && !one.includes(w) && !many.includes(w));
  if (!left.length) return words.join(" ");
  const side = words.some((w) => many.includes(w)) ? ["wirwir"] : words.some((w) => one.includes(w)) ? ["ichich"] : [];
  return [...left, ...side].join(" ");
}

function features(text) {
  const words = text.split(" ");
  const count = {};
  const add = (key) => (count[key] = (count[key] || 0) + 1);
  words.forEach((w, i) => { add(`0${w}`); if (i) add(`0${words[i - 1]} ${w}`); });
  for (const w of words) { // groups of 2 to 5 letters, with a space at both ends of a word
    const padded = ` ${w} `;
    for (let n = 2; n <= 5; n++) {
      if (padded.length <= n) { add(`1${padded}`); break; }
      for (let i = 0; i + n <= padded.length; i++) add(`1${padded.slice(i, i + n)}`);
    }
  }
  return count;
}

function rankGoals(model, text) {
  const values = [...model.bias];
  const count = features(clean(model, text));
  for (const block of ["0", "1"]) {
    const here = Object.keys(count).filter((k) => k[0] === block && model.features[k]);
    const size = here.map((k) => (1 + Math.log(count[k])) * model.features[k][0]);
    const norm = Math.hypot(...size) || 1;
    here.forEach((k, i) => {
      const f = model.features[k];
      for (let j = 1; j < f.length; j += 2) values[f[j]] += (size[i] / norm) * f[j + 1];
    });
  }
  return values.map((value, i) => ({ id: model.goals[i], value })).sort((a, b) => b.value - a.value);
}
if (typeof module !== "undefined") module.exports = { rankGoals };
