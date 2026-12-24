// The little town above every search. It is drawn from what the user types: which buildings stand there, whose name is on the town sign,
// what the plane tows behind it. Nothing is loaded and nothing is sent; screen readers get the same facts from the page itself.
const plainText = (s) => String(s || "").toLowerCase().replaceAll("ä", "ae").replaceAll("ö", "oe").replaceAll("ü", "ue").replaceAll("ß", "ss");
const escapeText = (s) => String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);

const WORDS = [ // beginnings of words -> building; the order decides when several fit equally well
  ["townhall", "ausschreib|oeffentlich|behoerd|rathaus|gemeinde|kommun|vergabe|stadtverwalt"],
  ["cafe", "restaurant|gastro|gastst|cafe|bistro|imbiss|cater|kantine|kaffee|roester|weihnachtsfeier|essen|koch|baecker"],
  ["hotel", "hotel|pension|uebernacht|ferien|tagung"],
  ["lab", "forsch|labor|foerder|innovation|wissenschaft|biotech|medizintech|zuschuss"],
  ["site", "bau|architekt|sanier|dach|geruest|nachuntern|statik|zimmer(?:er|ei|mann)|neubau"],
  ["workshop", "handwerk|elektr|klempn|heizung|maler|tischler|schreiner|fliesen|repar|wasserhahn|werkstatt|kfz|autohaus|monteur|install|glaser|schlosser|metallbau"],
  ["clinic", "arzt|aerzt|praxis|klinik|pflege|gesund|therap|apothek|zahn|kranken|hebamme|psycho"],
  ["school", "schul|kita|kinder|nachhilf|unterricht|kurs|weiterbild|studi|hochschul|universit|ausbild|akademie|lern|werkstudent"],
  ["law", "anwalt|anwael|steuer|recht|notar|bank|kredit|finanz|versicher|buergschaft|invest|stiftung|kanzlei"],
  ["stage", "musik|konzert|band|chor|buehne|theater|kultur|event|veranstalt|feier|hochzeit|foto|proberaum|probenraum|fest|kuenstl|kino|museum|escape|ausflug|besichtig"],
  ["club", "verein|sport|fussball|mitglied|ehrenamt|sponsor|spende|turn|tanz|fitness|yoga|kletter|kampfsport|bowling|schwimm|training"],
  ["garden", "garten|landschaft|gaertn|blume|bauern|landwirt|baum|winzer|zoo|tier|hund|katze|reit|camping|bestatt|friedhof|grab|freizeitpark"],
  ["depot", "spedition|umzug|transport|liefer|logist|kurier|grosshandel|material|verleih|leih|autoverm|fahrradv|bootsv|entruempel|entsorg|wertstoff|sperrmuell"],
  ["factory", "herstell|fabrik|industrie|produktion|maschinen|fertigung|energie|photovoltaik"],
  ["shop", "laden|laeden|fahrradl|geschaeft|einzelhandel|shop|boutique|friseur|buchhand|kosmetik|kleinanzeig|haendler|moebel|mode|kleidung|secondhand|baumarkt|juwelier|spielzeug|wein|waescher|reinigung|automat"],
  ["flats", "wohnung|miet|wohn|immobil|hausverwalt|wg|makler|nachbar"],
  ["office", "software|it|ki|informatik|daten|beratung|agentur|werbe|marketing|buero|stelle|job|praktik|bewerb|buchhalt|startup|firm|unternehm|kunden|partner|vertrieb"],
].map(([kind, words]) => [kind, new RegExp(`\\b(?:${words})\\w*`, "g")]);

function kindsIn(text) {
  const low = plainText(text).replace(/[^a-z0-9]+/g, " ");
  const found = WORDS.map(([kind, re], i) => [kind, (low.match(re) || []).length, i]).filter((x) => x[1]);
  found.sort((a, b) => b[1] - a[1] || a[2] - b[2]);
  const best = found.map((x) => x[0]);
  return (best.length > 1 ? best.filter((k) => k !== "office") : best).slice(0, 3); // "Firma" stands in almost every sentence
}

// --- drawing: x to the right, y upwards from the street ---------------------------------------------------------------------------------
const box = (x, y, w, h, c, r = 0) => `<rect x="${x}" y="${-y - h}" width="${w}" height="${h}" rx="${r}" class="${c}"/>`;
const path = (d, c) => `<path d="${d}" class="${c}"/>`;
const disc = (x, y, r, c) => `<circle cx="${x}" cy="${-y}" r="${r}" class="${c}"/>`;
const panes = (x, y, cols, rows, w, h, gx, gy) => Array.from({ length: cols * rows }, (_, i) => box(x + (i % cols) * (w + gx), y + Math.floor(i / cols) * (h + gy), w, h, "win", 1)).join("");
const awning = (x, y, w, n) => Array.from({ length: n }, (_, i) => path(`M${x + (i * w) / n} ${-y - 14}h${w / n}v12a${w / n / 2} 6 0 0 1-${w / n} 0Z`, i % 2 ? "paper" : "roof")).join("");
const sign = (x, y, inner) => disc(x, y, 13, "paper") + `<g transform="translate(${x} ${-y})">${inner}</g>`;
const label = (x, y, text, size = 14) => `<text x="${x}" y="${-y}" font-size="${size}" class="mark">${text}</text>`;
const smoke = (x, y) => `<g class="smoke" transform="translate(${x} ${-y})"><circle r="5"/><circle r="7"/><circle r="6"/></g>`;
const flag = (x, y) => box(x, y, 2, 20, "dark") + path(`M${x + 2} ${-y - 20}q8-4 14 0t10 0v11q-4 4-10 0t-14 0Z`, "roof flag");
const CUP = '<path d="M-6-2h10v5a4 4 0 0 1-4 4h-2a4 4 0 0 1-4-4ZM4-1h2a2 2 0 0 1 0 5H4" class="line"/>';
const GEAR = '<circle r="4" class="line"/><path d="M0-8v3M0 5v3M-8 0h3M5 0h3M-5.600-5.600l2 2M3.600 3.600l2 2M5.600-5.600l-2 2M-3.600 3.600l-2 2" class="line"/>';
const FLASK = '<path d="M-2.500-7h5M-1.500-7v5L-6 5a1.500 1.500 0 0 0 1.500 2h9A1.500 1.500 0 0 0 6 5L1.500-2v-5M-4 2h8" class="line"/>';
const NOTE = '<path d="M-3 5V-6l8-2V3" class="line"/><circle cx="-5" cy="5" r="2.400" class="mark"/><circle cx="3" cy="3" r="2.400" class="mark"/>';

const BUILDINGS = { // width and drawing
  house: [70, box(5, 0, 60, 44, "wall") + path("M0-42 35-74 70-42Z", "roof") + box(14, 0, 13, 25, "dark", 1) + box(38, 19, 17, 15, "win", 1)],
  cottage: [58, box(4, 0, 50, 34, "wall") + path("M0-32 14-56H44L58-32Z", "roof") + box(9, 10, 12, 13, "win", 1) + box(30, 0, 12, 22, "dark", 1)],
  tall: [54, box(4, 0, 46, 92, "wall") + path("M0-90 27-112 54-90Z", "roof") + panes(11, 26, 2, 3, 12, 13, 8, 8) + box(21, 0, 12, 19, "dark", 1)],
  tree: [34, box(15, 0, 4, 18, "dark") + disc(17, 32, 16, "leaf")],
  fir: [30, box(13, 0, 4, 10, "dark") + path("M15-58 2-10H28Z", "leaf")],
  flats: [84, box(5, 0, 74, 122, "wall") + box(0, 120, 84, 6, "roof") + panes(13, 28, 3, 4, 14, 14, 9, 9) + [28, 51, 74, 97].map((y) => box(11, y - 4, 62, 3, "roof")).join("") + box(34, 0, 16, 20, "dark", 1)],
  office: [78, box(5, 0, 68, 150, "wall") + box(24, 150, 30, 8, "roof") + box(38, 158, 2, 16, "dark") + panes(12, 26, 4, 6, 10, 12, 5, 8) + box(28, 0, 22, 18, "dark", 1)],
  shop: [100, box(5, 0, 90, 66, "wall") + box(2, 64, 96, 7, "roof") + awning(8, 36, 84, 7) + box(13, 7, 46, 25, "win", 1) + box(67, 0, 17, 33, "dark", 1)],
  cafe: [112, box(5, 0, 84, 78, "wall") + box(1, 76, 92, 7, "roof") + awning(8, 36, 78, 6) + panes(16, 52, 3, 1, 15, 14, 9, 0) + box(13, 7, 36, 25, "win", 1) + box(60, 0, 16, 33, "dark", 1)
    + box(100, 0, 2, 16, "dark") + box(93, 16, 16, 3, "roof", 1) + sign(90, 88, CUP)],
  hotel: [90, box(5, 0, 80, 124, "wall") + box(0, 122, 90, 6, "roof") + box(27, 128, 36, 21, "paper", 3) + label(45, 133, "H", 17) + panes(13, 34, 4, 4, 11, 13, 7, 8) + awning(27, 16, 36, 4) + box(36, 0, 18, 18, "dark", 1)],
  workshop: [116, box(5, 0, 106, 58, "wall") + path("M0-56 58-88 116-56Z", "roof") + box(14, 0, 54, 42, "metal", 1) + [9, 18, 27, 36].map((y) => box(14, y, 54, 1.5, "wall")).join("") + box(80, 0, 17, 32, "dark", 1) + sign(58, 66, GEAR)],
  factory: [140, box(5, 0, 130, 54, "wall") + path("M5-53V-80L37-53V-80L69-53V-80L101-53Z", "roof") + box(110, 50, 15, 62, "wall") + box(108, 110, 19, 5, "roof") + panes(16, 26, 5, 1, 13, 14, 8, 0) + box(112, 0, 16, 28, "dark", 1) + smoke(117, 120)],
  lab: [112, box(5, 0, 102, 66, "wall") + path("M30-65a26 26 0 0 1 52 0Z", "roof") + box(1, 64, 110, 5, "roof") + [22, 90].map((x) => disc(x, 42, 9, "win")).join("") + box(46, 0, 20, 30, "dark", 1) + sign(56, 48, FLASK)],
  townhall: [128, box(5, 0, 118, 60, "wall") + path("M-1-58 64-84 129-58Z", "roof") + box(48, 56, 32, 66, "wall") + path("M43-120 64-150 85-120Z", "roof") + disc(64, 104, 10, "paper") + path("M64-104v-6M64-104l4 3", "line")
    + [16, 36, 86, 106].map((x) => box(x, 0, 7, 50, "paper")).join("") + box(54, 0, 20, 34, "dark", 9) + flag(63, 148)],
  school: [132, box(5, 0, 122, 56, "wall") + box(47, 0, 38, 76, "wall") + path("M41-74 66-98 91-74Z", "roof") + box(1, 54, 44, 5, "roof") + box(87, 54, 44, 5, "roof") + disc(66, 60, 8, "paper") + path("M66-60v-5M66-60l3 2", "line")
    + panes(12, 20, 2, 1, 12, 16, 6, 0) + panes(93, 20, 2, 1, 12, 16, 6, 0) + box(57, 0, 18, 32, "dark", 2) + flag(66, 98)],
  clinic: [100, box(5, 0, 90, 88, "wall") + box(1, 86, 98, 6, "roof") + box(36, 56, 28, 28, "paper", 5) + path("M50-79v18M41-70h18", "line fat") + panes(12, 34, 2, 2, 9, 13, 6, 12) + panes(70, 34, 2, 2, 7, 13, 5, 12) + box(38, 0, 24, 30, "win", 2)],
  law: [120, box(0, 0, 120, 6, "roof") + box(8, 6, 104, 48, "wall") + [12, 33, 54, 75, 96].map((x) => box(x, 6, 10, 48, "paper", 2)).join("") + box(3, 54, 114, 7, "roof") + path("M0-61 60-92 120-61Z", "roof") + label(60, 67, "§", 18)],
  stage: [130, path("M5 0V-46a60 48 0 0 1 120 0V0Z", "wall") + path("M22 0V-40a43 35 0 0 1 86 0V0Z", "dark") + path("M65-72 34 0H60Z", "beam") + path("M65-72 72 0H98Z", "beam two") + box(30, 0, 70, 6, "roof") + sign(65, 84, NOTE)],
  club: [116, path("M5 0V-42q53-38 106 0V0Z", "wall") + path("M0-41q58-46 116 0l-5 6q-53-40-106 0Z", "roof") + panes(18, 20, 5, 1, 11, 13, 6, 0) + box(50, 0, 17, 17, "dark", 1) + '<g class="ball"><circle cx="98" cy="-8" r="8" class="paper"/><path d="M98-13l4 3-1.500 5h-5L94-10Z" class="mark"/></g>'],
  garden: [120, path("M4 0V-34L34-56 64-34V0Z", "win") + path("M4-34 34-56 64-34M4 0V-34H64V0M34-56V0M4-17H64", "line") + box(83, 0, 4, 22, "dark") + disc(85, 38, 19, "leaf") + [72, 104, 112].map((x) => box(x, 0, 2, 9, "leaf") + disc(x + 1, 11, 4, "roof")).join("")],
  depot: [136, box(5, 0, 92, 58, "wall") + box(1, 56, 100, 6, "roof") + box(14, 0, 32, 38, "metal", 1) + box(54, 0, 32, 38, "metal", 1) + '<g class="truck">' + box(84, 6, 34, 24, "paper", 2) + box(119, 6, 14, 17, "roof", 3) + disc(94, 6, 5, "dark") + disc(125, 6, 5, "dark") + "</g>"],
  site: [150, box(22, 0, 6, 158, "metal") + box(-8, 156, 112, 5, "metal") + box(-10, 146, 16, 14, "dark", 1) + path("M25-176-6-160M25-176 98-160", "line") + box(22, 160, 6, 16, "metal")
    + '<g class="hook">' + box(83, 112, 1.5, 44, "dark") + box(74, 98, 20, 14, "roof", 1) + "</g>" + [0, 26, 52].map((y) => box(50, y + 22, 88, 5, "wall")).join("") + [54, 92, 130].map((x) => box(x, 0, 6, 74, "wall")).join("") + box(66, 27, 20, 14, "win", 1)],
};
const FILLERS = ["house", "tree", "tall", "cottage", "fir", "house", "tree", "cottage", "tall"];
const EVERYDAY = ["cafe", "townhall", "workshop", "school", "shop", "office"]; // before anything is known: a bit of everything

function person(x, i) {
  const talk = i % 3 === 1 ? `<g class="talk" style="--n:${i}"><path d="M4-46h22a5 5 0 0 1 5 5v9a5 5 0 0 1-5 5H13l-6 6v-6H4a5 5 0 0 1-5-5v-9a5 5 0 0 1 5-5Z" class="paper"/><path d="M15-31l-5-5a3 3 0 0 1 5-4 3 3 0 0 1 5 4Z" class="mark"/></g>` : "";
  return `<g transform="translate(${x} 0)"><g class="person p${i % 4}" style="--n:${i}"><circle cy="-22" r="6"/><path d="M-8 0v-7a8 8 0 0 1 16 0v7Z"/>${talk}</g></g>`;
}

function town({ kinds, door, km, alone, matches }, middleAt, low, from) {
  const many = Math.max(2, Math.min(5, Math.round(1.6 + Math.log2(Math.max(km || 25, 5) / 6))));
  const known = kinds.length > 0 || Boolean(matches);
  const middle = matches ? matches.map((m) => m.kind) : known ? Array.from({ length: alone ? 1 : Math.max(many, kinds.length) }, (_, i) => kinds[i % kinds.length]) : EVERYDAY;
  const row = [];
  middle.forEach((kind, i) => { if (i) row.push([matches ? (i % 2 ? "tree" : "fir") : FILLERS[(i * 4) % FILLERS.length], false]); row.push([kind, known, i]); });
  const wide = (list) => list.reduce((sum, [kind]) => sum + BUILDINGS[kind][0] + 9, 0);
  for (let i = 0; wide(row) < 2300; i++) { // the rest of the town on both sides
    const left = FILLERS[(i * 5 + 1) % FILLERS.length];
    row.unshift([low && left === "tall" ? "cottage" : left, false]); // the headline stands above them
    row.push([FILLERS[(i * 7 + 3) % FILLERS.length], false]);
  }
  const centre = row.findIndex((x) => x[1]);
  let x = middleAt - wide(row) / 2;
  if (centre >= 0) { // what the user looks for stands in the middle, also on a phone
    const before = wide(row.slice(0, centre)), own = wide(row.slice(centre, row.length - [...row].reverse().findIndex((y) => y[1])));
    x = Math.max(middleAt - own / 2, from) - before;
  }
  const winter = document.documentElement.dataset.season === "winter";
  const out = row.map(([kind, mine, nr], i) => {
    const [width, drawing] = BUILDINGS[kind], at = x;
    x += width + 9;
    if (at > 1560 || at + width < -360) return "";
    return `<g transform="translate(${Math.round(at)} 0)"><g class="b${mine ? " mine" : ""}" data-kind="${kind}"${nr === undefined ? "" : ` data-nr="${nr}"`} style="--d:${Math.round(Math.abs(at + width / 2 - middleAt) / 2.6)}ms;--n:${i % 7}">${winter ? `<g class="snow" transform="translate(0 -4)">${drawing}</g>` : ""}${drawing}</g></g>`;
  });
  const crowd = door === "people" ? Array.from({ length: 11 }, (_, i) => person(334 + i * 53 + ((i * 17) % 13), i)).join("") : "";
  return out.join("") + `<g class="crowd">${crowd}</g>`;
}

// --- depth: every layer is a picture of its own, so that the camera only has to move them ------------------------------------------------
const calm = () => matchMedia("(prefers-reduced-motion: reduce)").matches || "still" in document.documentElement.dataset;
const some = (seed) => { const x = Math.sin(seed * 127.1) * 43758.5453; return x - Math.floor(x); }; // always the same town
const skyline = (base, low, high, c) => { // houses far away, only shapes and a few windows
  let x = -700, out = "", lights = "";
  for (let i = 1; x < 1950; i++) {
    const w = 26 + some(i + base) * 44, h = low + some(i * 3 + base) * (high - low) * (some(i * 7) > 0.8 ? 1.5 : 1);
    out += box(x, base, w + 1, h, c) + (some(i * 5) > 0.72 ? path(`M${x} ${-base - h}l${w / 2}-16 ${w / 2} 16Z`, c) : "");
    for (let k = 0; k < 3; k++) if (some(i * 11 + k) > 0.45) lights += box(x + 5 + some(i + k * 5) * (w - 14), base + h * (0.35 + 0.5 * some(i * 2 + k)), 4, 5, "far-win");
    x += w;
  }
  return out + lights;
};
const post = (x) => `<g transform="translate(${x} 0)">${box(-1.5, 0, 3, 62, "iron")}<path d="M0-60q0-12 14-12" class="iron-line"/><path d="M8-72h13l4 7H5Z" class="iron"/><path d="M5-65H25L46 0H-16Z" class="glow"/><circle cx="15" cy="-65" r="4" class="bulb"/></g>`;
const near = (x, size) => `<g transform="translate(${x} 16) scale(${size})">${box(-4, 0, 8, 46, "bark")}${disc(0, 74, 38, "bush")}${disc(-24, 56, 24, "bush")}${disc(25, 58, 26, "bush")}</g>`;
const LAYERS = [ // name, share of the camera's way, drawing with the street at y = 262
  ["heaven", 0.04, () => `<g class="stars">${Array.from({ length: 70 }, (_, i) => `<circle cx="${Math.round(-250 + some(i + 1) * 1700)}" cy="${Math.round(190 - some(i * 2 + 9) * 520)}" r="${(0.7 + some(i * 5) * 1.3).toFixed(1)}" style="--n:${i % 9}"/>`).join("")}</g>
    <g class="orb"><circle class="halo" r="70"/><circle class="halo in" r="46"/><circle class="sun" r="27"/><g class="craters"><circle cx="-8" cy="-7" r="5"/><circle cx="9" cy="4" r="7"/><circle cx="-6" cy="12" r="3.500"/></g></g>`],
  ["clouds", 0.12, () => `<g class="cloud"><path d="M150 72a17 17 0 0 1 3-34 25 25 0 0 1 47-6 20 20 0 0 1 21 40Z"/></g><g class="cloud far"><path d="M860 108a12 12 0 0 1 2-24 18 18 0 0 1 34-4 14 14 0 0 1 14 28Z"/></g>
    <g class="cloud slow"><path d="M690 -46a24 24 0 0 1 4-47 36 36 0 0 1 67-8 28 28 0 0 1 29 55Z"/></g>`],
  ["distant", 0.22, () => `<path class="hill back" d="M-900 262V176q240-60 470-24t380-14 420 22 420-34 460 30 400-20v126Z"/><g transform="translate(0 262)" class="skyline">${skyline(44, 34, 112, "far-wall")}</g>`],
  ["hills", 0.42, () => '<path class="hill" d="M-900 262V214q200 30 400-6t300-2 300-18 300 6 300-18 400 14 300-6v78Z"/>'],
  ["ground", 0.72, () => `<g class="towns" transform="translate(0 262)"></g><rect class="street" x="-900" y="262" width="3200" height="60"/><path class="snowline" d="M-900 262q60-5 120 0t140 0 160 0 120 0 160 0 140 0 120 0 160 0 140 0 160 0 120 0 140 0 160 0 140 0 160 0 140 0 160 0 140 0 160 0 140 0 160 0v5H-900Z"/><path class="dashes" d="M-900 277H2300"/>
    <g class="car" transform="translate(0 281)"><g><path class="headlight" d="M38-9l88-9v20l-88-5Z"/><path d="M0-4v-7a3 3 0 0 1 3-3h4l5-7h14l7 7h4a4 4 0 0 1 4 4v6Z" class="roof"/><path d="M11-14l3-4h4v4ZM20-18h4l4 4h-8Z" class="paper"/><circle cx="10" cy="-4" r="4" class="dark"/><circle cx="32" cy="-4" r="4" class="dark"/></g></g>
    <g class="board" transform="translate(276 262)"></g>`],
  ["air", 0.9, () => '<g class="flight"><g class="steer"><g class="bob"><path class="spot" d="M34 6-70 196H138Z"/><g class="tow"></g><path d="M0 0c8-9 24-11 42-11l10-13h7l-4 14c12 1 20 4 24 9-6 6-18 8-34 8l-12 13h-8l5-14C18 6 6 5 0 0Z" class="plane"/><path d="M58-6h9l5 4H58Z" class="paper"/><circle class="prop" cx="80" cy="0" r="9"/><circle class="blink" cx="52" cy="-24" r="2.500"/></g></g></g>'],
  ["front", 1.35, () => `<defs><linearGradient id="lamplight" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#ffe7a0" stop-opacity=".75"/><stop offset="1" stop-color="#ffe7a0" stop-opacity="0"/></linearGradient><linearGradient id="headlight"><stop offset="0" stop-color="#fff3c4" stop-opacity=".8"/><stop offset="1" stop-color="#fff3c4" stop-opacity="0"/></linearGradient></defs><g transform="translate(0 290)">${[-420, -130, 160, 450, 1010, 1300, 1590].map(post).join("")}${near(-190, 1.3)}${near(1405, 1.5)}${near(-560, 1.7)}${near(1760, 1.2)}</g>`],
];

class Scene {
  constructor(root) {
    this.root = root;
    this.big = Boolean(root.closest(".start-hero"));
    this.state = { kinds: [], door: "firms", place: "", km: 0, banner: "" };
    root.innerHTML = `${LAYERS.map(([name, , draw]) => `<div class="layer ${name}"><svg aria-hidden="true">${draw()}</svg></div>`).join("")}<canvas aria-hidden="true"></canvas>`;
    this.svg = root; // every part is found by its class, whatever layer it is in
    this.layers = [...root.querySelectorAll(".layer")];
    this.frame();
    new ResizeObserver(() => this.frame()).observe(root);
    const d = root.dataset;
    this.set({ door: d.door, words: d.words, place: d.place, km: +d.km || 0, banner: d.banner }, true);
    if (d.lit !== undefined) { root.classList.add("lamps"); this.light(+d.lit); } // on "Today": one more window for everything that is done
    this.camera();
    this.air = new Weather(root.querySelector("canvas"), root);
    try {
      if (this.big && !sessionStorage.getItem("reachpilot-seen")) { root.parentElement.classList.add("first"); sessionStorage.setItem("reachpilot-seen", "1"); }
      if ((JSON.parse(sessionStorage.getItem("reachpilot-arrive")) || [])[0] === location.pathname && document.querySelector(".match")) this.cheer();
    } catch { /* private window */ }
  }

  frame() { // all layers show the same part of the world, the street always at the bottom
    const { clientWidth: w, clientHeight: h } = this.root;
    if (!w || !h) return;
    const scale = Math.max(w / 1520, h / (this.big ? 400 : 330)), wide = w / scale, high = h / scale;
    for (const layer of this.layers) layer.firstElementChild.setAttribute("viewBox", `${(600 - wide / 2).toFixed(1)} ${(290 - high).toFixed(1)} ${wide.toFixed(1)} ${high.toFixed(1)}`);
    this.air?.size();
  }

  camera() { // follows the pointer and the scrolling with some inertia, and rests as soon as it has arrived
    const at = { x: 0, y: 0, tilt: 0 }, to = { x: 0, y: 0, tilt: 0 };
    let running = false;
    const step = () => {
      for (const k of ["x", "y", "tilt"]) at[k] += (to[k] - at[k]) * 0.075;
      this.layers.forEach((layer, i) => {
        const share = LAYERS[i][1];
        layer.style.transform = `translate3d(${(-at.x * share).toFixed(2)}px, ${(at.y * (1 - share) * 0.5 + at.tilt * (0.75 - share * 0.5)).toFixed(2)}px, 0)`;
      });
      running = ["x", "y", "tilt"].some((k) => Math.abs(to[k] - at[k]) > 0.05);
      if (running) requestAnimationFrame(step);
    };
    const wake = () => { if (!running && !calm()) { running = true; requestAnimationFrame(step); } };
    addEventListener("pointermove", (e) => {
      if (e.pointerType === "touch") return;
      to.x = (e.clientX / innerWidth - 0.5) * 56;
      to.y = -(e.clientY / innerHeight - 0.5) * 16;
      wake();
    }, { passive: true });
    addEventListener("scroll", () => { to.tilt = Math.min(scrollY, this.root.clientHeight * 1.2) * 0.42; wake(); }, { passive: true });
  }

  set(next, first = false) {
    const old = this.state, now = { ...old, ...next };
    if (next.words !== undefined) now.kinds = kindsIn(next.words);
    const own = first && this.root.dataset.name && kindOfName(this.root.dataset.name); // one company, one building
    if (own) Object.assign(now, { kinds: [own], alone: true });
    this.state = now;
    if (now.door !== old.door || first) document.body.dataset.door = this.root.dataset.door = now.door || "firms";
    if (first || now.door !== old.door || now.km !== old.km || String(now.kinds) !== String(old.kinds) || now.matches !== old.matches) this.build();
    if (first || now.place !== old.place || now.km !== old.km) this.post();
    if (first || now.banner !== old.banner) this.tow(first || !now.again);
  }

  build() {
    const place = this.svg.querySelector(".towns");
    if (this.state.matches) place.replaceChildren();
    for (const g of place.children) { g.classList.add("gone"); setTimeout(() => g.remove(), 420); }
    const g = document.createElementNS("http://www.w3.org/2000/svg", "g");
    const beside = this.big && matchMedia("(min-width: 56rem)").matches; // next to the headline, not below it
    const start = this.big ? -400 : 470; // room for the town sign
    g.innerHTML = town(this.state, beside ? 800 : this.big ? 600 : 760, beside, start);
    place.append(g);
    if (this.state.matches) g.querySelectorAll(".b[data-nr]").forEach((b) => { // the number of the match hangs above its house
      const own = b.getBBox(), tag = document.createElementNS("http://www.w3.org/2000/svg", "g");
      tag.setAttribute("class", "nr-tag");
      tag.innerHTML = `<circle cx="${own.x + own.width / 2}" cy="${own.y - 13}" r="11"/><text x="${own.x + own.width / 2}" y="${own.y - 8.500}">${+b.dataset.nr + 1}</text>`;
      b.append(tag);
    });
  }

  post() { // the yellow sign at the entrance of every German town
    const { place, km } = this.state, g = this.svg.querySelector(".board");
    if (!place) { g.innerHTML = ""; return; }
    const name = place.length > 20 ? `${place.slice(0, 19)}…` : place, w = Math.max(96, name.length * 9.200 + 26);
    g.setAttribute("transform", `translate(${276 + w / 2} 262)`);
    g.innerHTML = `<g class="up">${box(-w / 2 + 12, 0, 4, 40, "dark")}${box(w / 2 - 16, 0, 4, 40, "dark")}<rect x="${-w / 2}" y="${km ? -82 : -72}" width="${w}" height="${km ? 48 : 34}" rx="5" class="plate"/>
      <text y="${km ? -60 : -49}" class="town-name">${escapeText(name)}</text>${km ? `<text y="-43" class="town-km">${km} km</text>` : ""}</g>`;
  }

  tow() {
    const g = this.svg.querySelector(".tow"), text = (this.state.banner || "").trim();
    if (!text) { g.innerHTML = ""; return; }
    const short = text.length > 30 ? `${text.slice(0, 29).trimEnd()}…` : text, w = Math.max(70, short.length * 10.400 + 30);
    g.innerHTML = `<path d="M0 0H-26" class="line rope"/><g class="wave"><path d="M-26-17H${-26 - w}l9 17-9 17H-26Z" class="cloth"/><text x="${-26 - w / 2 + 4}" y="6" class="cloth-text">${escapeText(short)}</text></g>`;
  }

  search(found, read, fits, words) { // the plane looks around, and a window lights up for every website that has been read
    this.root.classList.add("searching");
    this.light(found ? read / found : 0);
    const banner = fits ? `${fits} ${words.fits}` : read ? `${read} ${words.read}` : found ? `${found} ${words.found}` : "";
    if (banner) this.set({ banner });
  }

  light(share) {
    this.svg.querySelectorAll(".towns > g:not(.gone) .mine .win").forEach((w, i) => w.classList.toggle("lamp", (((i * 37) % 101) + 1) / 101 <= share));
  }

  fly(banner) { // off to the right with the old banner, back from the left with the new one
    if (this.state.banner === banner) return;
    const flight = this.svg.querySelector(".flight");
    clearTimeout(this.turn);
    if (calm()) { this.set({ banner }); return; }
    flight.classList.add("off");
    this.air.trail(flight, 1500);
    this.turn = setTimeout(() => { this.set({ banner }); flight.classList.remove("off"); flight.classList.add("in"); setTimeout(() => flight.classList.remove("in"), 900); }, 520);
  }
}

// Snow in winter, petals in spring, leaves in autumn, fireflies on summer nights; the vapour trail and the fireworks. One canvas, asleep when nobody sees it.
class Weather {
  constructor(canvas, root) {
    Object.assign(this, { canvas, root, g: canvas.getContext("2d"), flakes: [], sparks: [], wind: 0, seen: true, last: 0 });
    this.size();
    new IntersectionObserver(([e]) => { this.seen = e.isIntersecting; root.classList.toggle("asleep", !this.seen); this.wake(); }).observe(canvas);
    document.addEventListener("visibilitychange", () => this.wake());
    addEventListener("pointermove", (e) => { this.wind += Math.max(-1.2, Math.min(1.2, e.movementX / 40)); }, { passive: true });
    this.wake();
  }

  size() {
    const d = Math.min(devicePixelRatio || 1, 1.5), { clientWidth: w, clientHeight: h } = this.root;
    if (w === this.w && h === this.h) return;
    Object.assign(this, { w, h });
    this.canvas.width = w * d; this.canvas.height = h * d;
    this.g.setTransform(d, 0, 0, d, 0, 0);
    const { season, time } = document.documentElement.dataset;
    this.kind = season === "summer" ? (time === "night" ? "fly" : "") : { winter: "snow", spring: "petal", autumn: "leaf" }[season];
    const many = this.kind ? Math.round(Math.min(130, (w * h) / 4200) * { snow: 1, petal: 0.16, leaf: 0.2, fly: 0.22 }[this.kind]) : 0;
    this.flakes = Array.from({ length: many }, () => ({ x: Math.random() * w, y: Math.random() * h, z: 0.35 + Math.random() * 0.65, a: Math.random() * 7, v: 0.6 + Math.random() }));
  }

  wake() {
    if (this.busy || !this.seen || document.hidden || calm() || !(this.flakes.length || this.sparks.length)) return;
    this.busy = true;
    this.last = performance.now();
    requestAnimationFrame((t) => this.draw(t));
  }

  draw(now) {
    const { g, w, h } = this, dt = Math.min(50, now - this.last) / 16.7;
    this.last = now;
    g.clearRect(0, 0, w, h);
    this.wind *= 0.965 ** dt;
    for (const f of this.flakes) {
      f.a += 0.02 * f.v * dt;
      if (this.kind === "fly") { f.x += Math.sin(f.a * 1.7) * 0.5 * dt; f.y += Math.cos(f.a) * 0.4 * dt; } else {
        f.x += (Math.sin(f.a) * 0.35 + this.wind * f.z * 1.6 + (this.kind === "leaf" ? 0.5 : 0.12)) * dt;
        f.y += f.z * (this.kind === "snow" ? 0.75 : 0.6) * dt;
      }
      if (f.y > h) { f.y = -6; f.x = Math.random() * w; }
      if (f.y < -8) f.y = h * 0.8;
      f.x = (f.x + w + 20) % (w + 20);
      g.globalAlpha = this.kind === "fly" ? Math.max(0, Math.sin(f.a * 2)) * 0.9 : 0.35 + f.z * 0.6;
      g.fillStyle = { snow: "#fff", petal: "#ffc2d9", leaf: ["#d9812e", "#c2512b", "#e0a93b"][Math.floor(f.v * 3) % 3], fly: "#ffe98a" }[this.kind];
      g.beginPath();
      if (this.kind === "petal" || this.kind === "leaf") g.ellipse(f.x, f.y, 3 + f.z * 3, 1.4 + f.z * 1.6, f.a * 1.4, 0, 7); else g.arc(f.x, f.y, this.kind === "snow" ? 0.8 + f.z * 2.1 : 1.8, 0, 7);
      g.fill();
    }
    this.sparks = this.sparks.filter((p) => (p.life -= dt) > 0);
    for (const p of this.sparks) {
      p.x += p.vx * dt; p.y += p.vy * dt; p.vy += p.fall * dt; p.vx *= p.drag ** dt; p.vy *= p.drag ** dt;
      g.globalAlpha = Math.min(1, p.life / p.full) * p.strong;
      g.fillStyle = p.colour;
      g.beginPath(); g.arc(p.x, p.y, Math.max(0.1, p.r + p.grow * (1 - p.life / p.full)), 0, 7); g.fill();
    }
    g.globalAlpha = 1;
    this.busy = false;
    this.wake();
  }

  trail(plane, ms) { // white puffs behind the plane while it crosses the sky
    if (calm()) return;
    const end = performance.now() + ms;
    const puff = () => {
      const box = plane.querySelector(".plane").getBoundingClientRect(), own = this.root.getBoundingClientRect();
      const x = box.left - own.left, y = box.top - own.top + box.height * 0.55;
      if (x > -40 && x < this.w + 40) this.sparks.push({ x, y, vx: -0.15, vy: 0.02, fall: 0, drag: 1, r: 2.5, grow: 9, life: 70, full: 70, strong: 0.32, colour: "#fff" });
      if (performance.now() < end) requestAnimationFrame(puff);
      this.wake();
    };
    puff();
  }

  shower(x, y, wide) { // whoever pokes a cloud gets wet, or snowed on
    const snow = this.kind === "snow";
    for (let i = 0; i < 70; i++) {
      const life = 60 + Math.random() * 60;
      this.sparks.push({ x: x + (Math.random() - 0.5) * wide, y: y + Math.random() * 12, vx: (Math.random() - 0.5) * 0.6, vy: snow ? 0.6 + Math.random() : 3 + Math.random() * 2, fall: snow ? 0.01 : 0.12, drag: 1, r: snow ? 2.4 : 1.4, grow: 0, life, full: life, strong: 0.95, colour: snow ? "#fff" : "#9fc4ff" });
    }
    this.wake();
  }

  burst(x, y, colours, many = 72) {
    for (let i = 0; i < many; i++) {
      const a = (i / many) * Math.PI * 2 + Math.random() * 0.2, v = 2.8 + Math.random() * 3.4, life = 48 + Math.random() * 34;
      this.sparks.push({ x, y, vx: Math.cos(a) * v, vy: Math.sin(a) * v, fall: 0.035, drag: 0.965, r: 2.5, grow: -1.6, life, full: life, strong: 1, colour: colours[i % colours.length] });
    }
    this.wake();
  }
}
Scene.prototype.cheer = function cheer(times = 5) { // for matches that have just arrived, and for every yes
  if (calm()) return;
  const accent = getComputedStyle(document.body).getPropertyValue("--accent").trim();
  for (let i = 0; i < times; i++) setTimeout(() => this.air.burst(this.air.w * (0.42 + Math.random() * 0.5), this.air.h * (0.16 + Math.random() * 0.34), [["#ffd35c", "#fff"], [accent, "#fff"], ["#ff8fb3", "#ffd35c"]][i % 3]), 260 + i * 330);
};

// The name of a company says what it does, often at the end of a long word: Holzbau, Gebäudereinigung, Metallbau.
const IN_NAMES = [["townhall", "stadt |gemeinde|landkreis|bundes|landesamt|behoerd"], ["cafe", "restaurant|trattoria|pizz|cafe|bistro|gasthaus|gasthof|wirtshaus|stube|ramen|burger|baeckerei|kueche"], ["hotel", "hotel|pension"],
  ["clinic", "praxis|klinik|zahn|aerzt|apothek|pflege|medi|therap"], ["school", "schule|akademie|kita|universi|institut"], ["law", "anwael|anwalt|kanzlei|steuerber|notar|bank|versicher"],
  ["garden", "garten|gaertner|landschaft|gruen|baumschul"], ["workshop", "elektr|metallbau|schloss|sanitaer|heizung|klempn|maler|tischler|schreiner|haustechnik|fliesen|glas|kfz|autohaus|werkstatt"],
  ["site", "bau |hochbau|tiefbau|holzbau|dach|geruest|architekt|zimmerei|abbruch"], ["lab", "photon|labs|bio|robot|pharma|forschung|laser|sensor|quant"], ["depot", "logist|spedition|transport|umzug|handel"],
  ["factory", "werke|energie|speicher|maschinen|fabrik|kunststoff|stahl|anlagen"], ["stage", "theater|musik|event|konzert|studio"], ["club", "verein |sport|e v "], ["office", "software|digital|systems|solutions|consult|beratung|ingenieur|service|reinigung|technolog"],
].map(([kind, words]) => [kind, new RegExp(words)]);
const kindOfName = (name) => { const low = `${plainText(name).replace(/[^a-z0-9]+/g, " ")} `; return IN_NAMES.find((x) => x[1].test(low))?.[0]; };

// A small building next to every match: what kind of place it is, at a glance.
document.querySelectorAll("[data-lot]").forEach((lot) => {
  const kind = kindOfName(lot.dataset.lot) || kindsIn(lot.dataset.usual)[0] || "office";
  lot.dataset.kind = kind;
  lot.innerHTML = `<svg><g class="mine">${BUILDINGS[kind][1]}</g></svg>`;
  const b = lot.querySelector("g").getBBox();
  if (b.width) lot.firstChild.setAttribute("viewBox", `${b.x - 3} ${b.y - 3} ${b.width + 6} ${b.height + 3}`);
});

const sceneRoot = document.querySelector("[data-scene]");
if (sceneRoot) window.scene = new Scene(sceneRoot);
const listed = [...document.querySelectorAll(".match")].slice(0, innerWidth < 760 ? 4 : 8);
if (window.scene && listed.length) { // the best matches stand in the town, each as a house of its own
  window.scene.set({ matches: listed.map((row) => {
    const link = row.querySelector(".org > a");
    return { kind: row.querySelector("[data-lot]")?.dataset.kind || "office", name: link.textContent, sub: row.querySelector(".sub")?.textContent.trim() || "", link, row };
  }) });
}
if (sceneRoot) {
  const html = document.documentElement, de = html.lang === "de";
  const stop = Object.assign(document.createElement("button"), { type: "button", className: "still-switch" });
  const show = () => { const still = "still" in html.dataset; stop.setAttribute("aria-label", still ? (de ? "Bewegung wieder starten" : "Start the motion") : (de ? "Bewegung anhalten" : "Pause the motion")); stop.title = stop.ariaLabel; };
  stop.addEventListener("click", () => {
    if ("still" in html.dataset) delete html.dataset.still; else html.dataset.still = "";
    try { if ("still" in html.dataset) localStorage.setItem("reachpilot-still", "1"); else localStorage.removeItem("reachpilot-still"); } catch { /* private window */ }
    show();
    window.scene.air.wake();
  });
  show();
  sceneRoot.after(stop);
}

// The form: every field changes the town.
const details = document.querySelector("form.intake");
if (window.scene && details) {
  const field = (name) => details.elements[name];
  const value = (name) => (field(name)?.value || "").trim();
  const usual = sceneRoot.dataset.words, goal = sceneRoot.dataset.banner;
  const look = () => {
    const own = ["industries", "job_titles", "subject"].map(value).filter(Boolean).join(" ");
    const from = [...details.querySelectorAll('input[name="sources"]:checked')].map((x) => ({ awards: "oeffentlich", calls: "ausschreibung", research: "forschung" })[x.value] || "").join(" ");
    window.scene.set({ words: kindsIn(own).length ? `${own} ${own} ${from}` : `${usual} ${from}`, place: value("regions").split(",")[0].trim(), km: Math.min(+value("radius_km") || 0, 200) });
  };
  details.addEventListener("input", (e) => {
    look();
    const line = { industries: 1, job_titles: 1, subject: 1, audience: 1, must_have: 1, keywords: 1 }[e.target.name] && e.target.value.split("\n").pop().trim();
    if (line) window.scene.set({ banner: line });
  });
  details.addEventListener("focusout", () => { window.scene.fly(window.scene.rest || goal); });
  look();
}
