// Standing in the street in front of a match, with real photos all around. The page turns the pictures itself, without a library.
const stage = document.getElementById("street"), data = JSON.parse(document.getElementById("street-data").textContent);
const canvas = stage.querySelector(".street-photo"), signs = stage.querySelector(".city-signs.own"), ways = stage.querySelector(".street-ways"), say = (key) => stage.dataset[key];
const gl = canvas.getContext("webgl2", { antialias: false, powerPreference: "high-performance" });
const calm = () => matchMedia("(prefers-reduced-motion: reduce)").matches || "still" in document.documentElement.dataset;
const RAD = Math.PI / 180, EYES = 2.1, REACH = 90; // metres from the camera to the street, and how far away a sign can still be read
const short = (a) => ((((a + 180) % 360) + 360) % 360) - 180, mix = (a, b, t) => a + (b - a) * t, clamp = (v, a, b) => Math.max(a, Math.min(b, v));

// --- the world in metres around the first match: x to the east, y to the north ----------------------------------------------------------------------
const home = (data.matches.find((m) => m.id === data.at) || data.matches[0]).point, WIDE = 111320 * Math.cos(home[0] * RAD);
const spot = ([lat, lon]) => [(lon - home[1]) * WIDE, (lat - home[0]) * 110540], point = ([x, y]) => [home[0] + y / 110540, home[1] + x / WIDE];
const CELL = 2 ** 17, cellAt = ([lat, lon]) => [Math.floor(((lon + 180) / 360) * CELL), Math.floor(((1 - Math.asinh(Math.tan(lat * RAD)) / Math.PI) / 2) * CELL)];
const way = (a, b) => (Math.atan2(b[0] - a[0], b[1] - a[1]) / RAD + 360) % 360, far = (a, b) => Math.hypot(b[0] - a[0], b[1] - a[1]);
const stops = data.matches.map((m) => ({ ...m, at: spot(m.point) }));

// --- photos, one corner of the town after the other ---------------------------------------------------------------------------------------------------
const photos = new Map(), cells = new Map();
const corner = ([x, y], more = "") => { // 'more/': filmed from cars and bicycles, only where there is nothing better
  const key = `${x}/${y}`, what = more + key;
  if (!cells.has(what)) cells.set(what, fetch(`/api/street/${what}`).then((r) => (r.ok ? r.json() : Promise.reject(new Error(r.status)))).then((list) => {
    for (const p of list) if (!photos.has(p.id)) photos.set(p.id, { ...p, cell: key, xy: spot(p.at) });
    return list.length;
  }).catch((e) => { cells.delete(what); throw e; }));
  return cells.get(what);
};
const years = (p) => (Date.now() - Date.parse(p.day || "2015-01-01")) / 31557600000;
/** The best place to look at a house from: near, all around, not too old, and with a flat photo only a sharp one by day. */
const before = async (at, stand) => {
  const found = [];
  for (const p of photos.values()) {
    const d = far(p.xy, at);
    if (d > 60 || p.poor) continue;
    if (!p.round && Math.abs(short(way(p.xy, at) - p.turn)) > p.wide * 0.45) continue; // it looks somewhere else
    found.push([Math.abs(d - 9) + (stand ? far(p.xy, stand) * 0.7 : 0) + (p.round ? 0 : 45) + Math.min(years(p), 8) * 1.2, p]);
  }
  const best = found.sort((a, b) => a[0] - b[0]).slice(0, 5).map(([, p]) => p);
  if (!best[0] || best[0].round) return best[0];
  for (const p of best.slice(0, 3)) small(p).catch(() => {});
  for (const p of best) { try { await small(p); } catch { continue; } if (!p.poor) return p; }
  return null;
};
/** Nobody has been in front of the house: the nearest place somebody has been to. */
const nearest = (at, most, flat = 60) => {
  let best = null, least = most;
  for (const p of photos.values()) { const d = p.poor ? Infinity : far(p.xy, at) + (p.round ? 0 : flat); if (d < least) { least = d; best = p; } }
  return best;
};
/** Where one can go from here: at most one photo in every direction, about ten metres away. */
const onward = (p) => {
  const found = [];
  for (const q of photos.values()) {
    const d = far(p.xy, q.xy);
    if (q === p || d < 4 || d > 42 || q.round !== p.round) continue;
    found.push({ q, d, a: way(p.xy, q.xy), cost: Math.abs(d - 11) + (q.ride === p.ride ? 0 : 9) + (d > 25 ? 12 : 0) + (p.round ? 0 : Math.abs(short(q.turn - p.turn)) * 0.15) });
  }
  const kept = [];
  for (const f of found.sort((a, b) => a.cost - b.cost)) if (kept.every((k) => Math.abs(short(k.a - f.a)) > 48)) kept.push(f);
  return kept.slice(0, 5);
};

// --- drawing ---------------------------------------------------------------------------------------------------------------------------------------------
const program = () => {
  const p = gl.createProgram();
  const vertex = `out vec2 vAt; void main(){ vAt = vec2((gl_VertexID << 1) & 2, gl_VertexID & 2) * 2. - 1.; gl_Position = vec4(vAt, 0., 1.); }`;
  const fragment = `in vec2 vAt; out vec4 o;
  uniform vec2 uLens; uniform mat3 uLook; uniform float uMixed, uZoom;
  uniform sampler2D uSmall[2]; uniform sampler2D uLarge; uniform sampler2D uHave; uniform vec2 uGrid;
  uniform vec4 uKind[2]; uniform mat3 uTurn[2]; // round or flat, half the width and height of a flat one; from the world into the picture
  const float PI = 3.14159265;
  vec3 seen(int n, sampler2D small, vec3 way, bool sharp){
    vec3 d = uTurn[n] * way; vec4 kind = uKind[n];
    if (kind.x > .5) {
      vec2 uv = vec2(.5 + atan(d.x, d.y) / (2. * PI), .5 - asin(clamp(d.z, -1., 1.)) / PI);
      vec3 c = texture(small, uv).rgb;
      if (sharp && uGrid.x > 0.) c = mix(c, texture(uLarge, uv).rgb, texelFetch(uHave, ivec2(min(uv, .99999) * uGrid), 0).r);
      return c;
    }
    vec2 q = d.y > .01 ? vec2(d.x, d.z) / d.y / kind.yz : vec2(9.), k = clamp(q, -1., 1.);
    float out_ = max(abs(q.x), abs(q.y));
    vec3 blur = textureLod(small, vec2(.5 + k.x * .46, .5 - k.y * .46), 6.).rgb * .34;
    return out_ < 1. ? mix(texture(small, vec2(.5 + .5 * q.x, .5 - .5 * q.y)).rgb, blur, smoothstep(.985, 1., out_)) : blur;
  }
  void main(){
    vec3 a = normalize(uLook * vec3(vAt * uLens * (1. - .32 * uZoom), 1.));
    vec3 c = seen(0, uSmall[0], a, true);
    if (uMixed > 0.) { vec3 b = normalize(uLook * vec3(vAt * uLens * (1. + .22 * (1. - uMixed)), 1.)); c = mix(c, seen(1, uSmall[1], b, false), uMixed); }
    o = vec4(c, 1.);
  }`;
  for (const [kind, code] of [[gl.VERTEX_SHADER, vertex], [gl.FRAGMENT_SHADER, fragment]]) {
    const s = gl.createShader(kind);
    gl.shaderSource(s, `#version 300 es\nprecision highp float;\n${code}`);
    gl.compileShader(s);
    if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(s));
    gl.attachShader(p, s);
  }
  gl.linkProgram(p);
  gl.useProgram(p);
  const u = {};
  for (let i = 0; i < gl.getProgramParameter(p, gl.ACTIVE_UNIFORMS); i++) { const { name } = gl.getActiveUniform(p, i); u[name.replace("[0]", "")] = gl.getUniformLocation(p, name); }
  gl.uniform1iv(u.uSmall, [0, 1]); gl.uniform1i(u.uLarge, 2); gl.uniform1i(u.uHave, 3);
  gl.bindVertexArray(gl.createVertexArray());
  return u;
};
const texture = (place, how = {}) => {
  const t = gl.createTexture();
  gl.activeTexture(gl.TEXTURE0 + place);
  gl.bindTexture(gl.TEXTURE_2D, t);
  for (const [k, v] of [[gl.TEXTURE_MIN_FILTER, how.min || gl.LINEAR], [gl.TEXTURE_MAG_FILTER, how.mag || gl.LINEAR], [gl.TEXTURE_WRAP_S, how.wrap || gl.CLAMP_TO_EDGE], [gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE]]) gl.texParameteri(gl.TEXTURE_2D, k, v);
  return t;
};
const U = gl && program(), MOST = gl && Math.min(gl.getParameter(gl.MAX_TEXTURE_SIZE), (navigator.deviceMemory || 8) >= 8 && innerWidth > 760 ? 8192 : 4096);

const load = async (p, part) => { const r = await fetch(`/api/street/${p.cell}/${p.id}/${part}`); if (!r.ok) throw new Error(r.status); return r.blob(); };
const image = async (p, part, size) => createImageBitmap(await load(p, part), size ? { resizeWidth: size[0], resizeHeight: size[1], resizeQuality: "high" } : undefined);
/** Every photo is looked at before it is shown: the upright walls tell how much the camera leaned, the edges whether a flat one is shaken. */
const helper = new Worker(new URL(`street-worker.js?v=${data.v}`, import.meta.url)), asked = new Map();
helper.onmessage = ({ data: found }) => { asked.get(found.id)?.(found); asked.delete(found.id); };
const judge = async (p, blob) => {
  const found = await new Promise((done) => { asked.set(p.id, done); helper.postMessage({ id: p.id, blob, flat: !p.round }); setTimeout(done, 1500); });
  if (found?.lean) p.lean = p.lean.map((v, i) => mix(v, found.lean[i], found.sure));
  if (found?.clear) p.poor = found.clear < 0.55 || found.bright < 80;
};
/** The small picture, once for every photo. The last ones are kept, so that going back takes no time. */
const kept = [];
const small = (p) => {
  p.small ??= load(p, "small").then((blob) => Promise.all([createImageBitmap(blob), judge(p, blob)])).then(([b]) => {
    kept.push(p);
    while (kept.length > 12) { const old = kept.findIndex((k) => k !== now.p && k !== next?.p); if (old < 0) break; const [q] = kept.splice(old, 1); if (q.picture) gl.deleteTexture(q.picture); q.picture = q.small = null; q.sharp = false; }
    p.ratio = b.width / b.height;
    p.picture = texture(4, p.round ? { wrap: gl.REPEAT } : { min: gl.LINEAR_MIPMAP_LINEAR });
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA8, gl.RGBA, gl.UNSIGNED_BYTE, b);
    if (!p.round) gl.generateMipmap(gl.TEXTURE_2D);
    b.close();
    return p;
  }).catch((e) => { p.small = null; throw e; });
  return p.small;
};

const eye = { yaw: 0, pitch: 0, wide: 88 }, goal = { ...eye };
let now = { p: null, sharp: null }, next = null, dirty = true, chosen = null;
/** The large picture comes in tiles, and only those that are looked at. */
const sharpen = () => {
  const { p } = now;
  if (!p?.round || !p.tiles || next) return;
  const [columns, rows, w, h] = p.tiles;
  if (!now.sharp) {
    const part = Math.min(1, MOST / (columns * w)), size = [Math.floor(w * part), Math.floor(h * part)];
    now.sharp = { size, large: texture(2, { wrap: gl.REPEAT }), have: null, got: new Uint8Array(columns * rows), asked: new Set(), busy: 0 };
    gl.texStorage2D(gl.TEXTURE_2D, 1, gl.RGBA8, columns * size[0], rows * size[1]);
    now.sharp.have = texture(3, { min: gl.NEAREST, mag: gl.NEAREST });
    gl.pixelStorei(gl.UNPACK_ALIGNMENT, 1);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.R8, columns, rows, 0, gl.RED, gl.UNSIGNED_BYTE, now.sharp.got);
  }
  const { sharp } = now, wanted = new Map(), turn = turned(p);
  for (let i = -4; i <= 4; i++) for (let j = -3; j <= 3; j++) {
    const d = apply(turn, ray(i / 4, j / 3)), u = 0.5 + Math.atan2(d[0], d[1]) / (2 * Math.PI), v = 0.5 - Math.asin(clamp(d[2], -1, 1)) / Math.PI;
    const key = `${Math.min(columns - 1, Math.floor(u * columns))}_${Math.min(rows - 1, Math.floor(v * rows))}`;
    if (!sharp.asked.has(key)) wanted.set(key, Math.min(wanted.get(key) ?? 9, Math.hypot(i / 4, j / 3)));
  }
  wanted.delete("NaN_NaN");
  for (const [key] of [...wanted].sort((a, b) => a[1] - b[1])) {
    if (sharp.busy >= 6) break;
    sharp.busy++; sharp.asked.add(key);
    image(p, key, sharp.size).then((b) => {
      if (now.p === p && now.sharp === sharp) {
        const [c, r] = key.split("_").map(Number);
        gl.activeTexture(gl.TEXTURE2); gl.bindTexture(gl.TEXTURE_2D, sharp.large);
        gl.texSubImage2D(gl.TEXTURE_2D, 0, c * sharp.size[0], r * sharp.size[1], gl.RGBA, gl.UNSIGNED_BYTE, b);
        sharp.got[r * columns + c] = 255;
        gl.activeTexture(gl.TEXTURE3); gl.bindTexture(gl.TEXTURE_2D, sharp.have); gl.pixelStorei(gl.UNPACK_ALIGNMENT, 1);
        gl.texSubImage2D(gl.TEXTURE_2D, 0, 0, 0, columns, rows, gl.RED, gl.UNSIGNED_BYTE, sharp.got);
        dirty = true;
      }
      b.close();
    }).catch(() => {}).finally(() => { sharp.busy--; dirty = true; });
  }
};
const blunt = () => { if (now.sharp) { gl.deleteTexture(now.sharp.large); gl.deleteTexture(now.sharp.have); now.sharp = null; } };

// right, up and ahead of the camera, in the world: x east, y north, z up. A heading runs clockwise from the north, as on a compass
let look, lens = [1, 1], W = 0, H = 0;
const aim = () => {
  const a = eye.yaw * RAD, b = eye.pitch * RAD, sa = Math.sin(a), ca = Math.cos(a), sb = Math.sin(b), cb = Math.cos(b);
  look = [[ca, -sa, 0], [-sa * sb, -ca * sb, cb], [sa * cb, ca * cb, sb]];
  const half = Math.tan((eye.wide * RAD) / 2); // across the longer side, so that a phone held upright shows as much of the street
  lens = W >= H ? [half, (half * H) / W] : [(half * W) / H * 1.25, half * 1.25];
};
const ray = (x, y) => { const v = [0, 1, 2].map((k) => look[0][k] * x * lens[0] + look[1][k] * y * lens[1] + look[2][k]), l = Math.hypot(...v); return v.map((c) => c / l); };
const apply = (m, v) => [0, 1, 2].map((r) => m[r][0] * v[0] + m[r][1] * v[1] + m[r][2] * v[2]);
const turned = (p) => { // rows: right, ahead and up of the picture
  const a = p.turn * RAD, tilt = (p.lean?.[0] || 0) * RAD, roll = (p.lean?.[1] || 0) * RAD, s = Math.sin(a), c = Math.cos(a);
  let right = [c, -s, 0], ahead = [s, c, 0], up = [0, 0, 1];
  const spin = (u, v, t) => [u.map((x, i) => x * Math.cos(t) + v[i] * Math.sin(t)), v.map((x, i) => x * Math.cos(t) - u[i] * Math.sin(t))];
  if (tilt) [ahead, up] = spin(ahead, up, tilt);
  if (roll) [right, up] = spin(right, up, -roll);
  return [right, ahead, up];
};
/** Where a direction lies on the screen, in pixels, and whether it is ahead at all. */
const seenAt = (bearing, low) => {
  const a = bearing * RAD, b = low * RAD, d = [Math.sin(a) * Math.cos(b), Math.cos(a) * Math.cos(b), Math.sin(b)];
  const [x, y, z] = look.map((k) => k[0] * d[0] + k[1] * d[1] + k[2] * d[2]);
  return z > 0.05 ? [(x / z / lens[0] + 1) * W / 2, (1 - y / z / lens[1]) * H / 2, z] : null;
};

const place = (n, p) => {
  gl.activeTexture(gl.TEXTURE0 + n);
  gl.bindTexture(gl.TEXTURE_2D, p.picture);
  const half = Math.tan((p.wide * RAD) / 2);
  gl.uniform4fv(gl.getUniformLocation(gl.getParameter(gl.CURRENT_PROGRAM), `uKind[${n}]`), [p.round ? 1 : 0, half, half / (p.ratio || 1.33), 0]);
  const m = turned(p);
  gl.uniformMatrix3fv(gl.getUniformLocation(gl.getParameter(gl.CURRENT_PROGRAM), `uTurn[${n}]`), false, [m[0][0], m[1][0], m[2][0], m[0][1], m[1][1], m[2][1], m[0][2], m[1][2], m[2][2]]);
};
let last = performance.now(), drift = [0, 0], held = null;
const draw = (t) => {
  requestAnimationFrame(draw);
  const dt = Math.min(0.05, (t - last) / 1000);
  last = t;
  if (document.hidden || !now.p || stage.classList.contains("google")) return;
  const w = canvas.clientWidth, h = canvas.clientHeight, dense = Math.min(devicePixelRatio || 1, 2);
  if (!w || !h) return;
  if (w !== W || h !== H) { W = w; H = h; canvas.width = w * dense; canvas.height = h * dense; dirty = true; }
  if (!held && Math.hypot(...drift) > 0.5) { goal.yaw += drift[0] * dt; goal.pitch = clamp(goal.pitch + drift[1] * dt, -58, 75); drift = drift.map((v) => v * Math.exp(-dt * 5)); }
  const k = held || calm() ? 1 : 1 - Math.exp(-dt * 9), off = short(goal.yaw - eye.yaw);
  if (Math.abs(off) + Math.abs(goal.pitch - eye.pitch) + Math.abs(goal.wide - eye.wide) > 0.01) { eye.yaw += off * k; eye.pitch = mix(eye.pitch, goal.pitch, k); eye.wide = mix(eye.wide, goal.wide, k); dirty = true; }
  if (next?.ready) {
    next.t = Math.min(1, next.t + dt / (calm() ? 0.01 : next.far ? 0.5 : 0.75));
    dirty = true;
    if (next.t === 1) { const { p } = next; blunt(); now = { p, sharp: null }; next = null; arrived(p); }
  }
  if (!dirty) return;
  dirty = false;
  aim();
  gl.viewport(0, 0, canvas.width, canvas.height);
  gl.uniform2fv(U.uLens, lens);
  gl.uniformMatrix3fv(U.uLook, false, look.flat());
  place(0, now.p);
  const s = next?.ready ? next.t * next.t * (3 - 2 * next.t) : 0;
  if (next?.ready) place(1, next.p);
  gl.uniform1f(U.uMixed, s); gl.uniform1f(U.uZoom, next?.ready && !next.far ? s : 0);
  const { sharp } = now;
  gl.uniform2fv(U.uGrid, sharp ? now.p.tiles.slice(0, 2) : [0, 0]);
  gl.activeTexture(gl.TEXTURE2); gl.bindTexture(gl.TEXTURE_2D, sharp?.large || null);
  gl.activeTexture(gl.TEXTURE3); gl.bindTexture(gl.TEXTURE_2D, sharp?.have || null);
  gl.drawArrays(gl.TRIANGLES, 0, 3);
  sharpen();
  put();
};

// --- what lies over the picture: signs at the houses, arrows on the street --------------------------------------------------------------------------------
const labels = stops.map((m) => {
  const b = document.createElement("button");
  b.type = "button"; b.className = "city-sign"; b.hidden = true;
  b.append(Object.assign(document.createElement("b"), { textContent: m.rank }), Object.assign(document.createElement("span"), { textContent: m.name }), Object.assign(document.createElement("small"), {}));
  b.onclick = () => (m === chosen ? turnTo(m) : pick(m));
  signs.append(b);
  return b;
});
let arrows = [];
const put = () => {
  const at = (next?.ready && next.t > 0.5 ? next.p : now.p).xy;
  stops.forEach((m, i) => {
    const d = far(at, m.at), p = d < REACH && d > 1 ? seenAt(way(at, m.at), Math.atan(clamp(3.4 / Math.max(d, 6), 0.03, 0.5)) / RAD) : null, b = labels[i];
    b.hidden = !p || p[0] < -80 || p[0] > W + 80;
    if (b.hidden) return;
    b.classList.toggle("on", m === chosen);
    b.lastChild.textContent = `${Math.round(d)} m`;
    b.style.transform = `translate(${p[0].toFixed(1)}px, ${clamp(p[1], 70, H - 190).toFixed(1)}px) translate(-50%, -100%)`;
    b.style.zIndex = Math.round(999 - d);
  });
  // the ways to go lie in a ring on the ground before one's feet: whoever looks at a house at the side still sees them all
  const wide = clamp(W * 0.1, 76, 132), feet = card.offsetTop - wide * 0.42 - 46 + clamp(eye.pitch, -25, 12) * 2.4;
  for (const { a, b } of arrows) {
    const turn = (a - eye.yaw) * RAD, size = 0.68 - 0.12 * Math.cos(turn);
    b.hidden = Boolean(next);
    b.style.transform = `translate(${(W / 2 + Math.sin(turn) * wide).toFixed(1)}px, ${(feet - Math.cos(turn) * wide * 0.42).toFixed(1)}px) translate(-50%, -50%) scale(${size.toFixed(2)}, ${(size * 0.58).toFixed(2)}) rotate(${(turn / RAD).toFixed(1)}deg)`;
  }
  stage.style.setProperty("--north", `${(-eye.yaw).toFixed(1)}deg`);
  plan();
};

// --- the small map from above: the streets, where photos are, the matches, and which way one looks ------------------------------------------------------
const paper = stage.querySelector(".street-plan"), pen = paper.getContext("2d"), SPAN = 300, squares = new Map(); // metres from side to side
let middle = [0, 0];
const streets = ([lat, lon]) => {
  const n = 2 ** 14, x = ((lon + 180) / 360) * n, y = ((1 - Math.asinh(Math.tan(lat * RAD)) / Math.PI) / 2) * n;
  for (const key of new Set([-0.12, 0.12].flatMap((a) => [-0.12, 0.12].map((b) => `${Math.floor(x + a)}/${Math.floor(y + b)}`)))) {
    if (squares.has(key)) continue;
    const [i, j] = key.split("/").map(Number), at = (px, py) => spot([Math.atan(Math.sinh(Math.PI * (1 - (2 * (j + py / 4096)) / n))) / RAD, ((i + px / 4096) / n) * 360 - 180]);
    squares.set(key, []);
    fetch(`/api/street/lines/${key}`).then((r) => (r.ok ? r.json() : Promise.reject(new Error(r.status)))).then((found) => {
      squares.set(key, found.map(([driven, ...line]) => {
        const dots = Array.from({ length: line.length / 2 }, (_, k) => at(line[2 * k], line[2 * k + 1])), [xs, ys] = [0, 1].map((k) => dots.map((d) => d[k]));
        return { driven, dots, box: [Math.min(...xs), Math.min(...ys), Math.max(...xs), Math.max(...ys)] };
      }));
      plan();
    }).catch(() => squares.delete(key));
  }
};
const plan = () => {
  const w = paper.clientWidth, dense = Math.min(devicePixelRatio || 1, 2), k = w / SPAN, half = SPAN / 2, me = next?.ready && next.t > 0.5 ? next.p : now.p;
  if (!w || !chosen) return;
  if (paper.width !== Math.round(w * dense)) paper.width = paper.height = Math.round(w * dense);
  middle = me?.xy || chosen.at;
  const [mx, my] = middle, X = (x) => w / 2 + (x - mx) * k, Y = (y) => w / 2 - (y - my) * k, seen = ([x, y]) => Math.abs(x - mx) < half + 9 && Math.abs(y - my) < half + 9;
  pen.setTransform(dense, 0, 0, dense, 0, 0);
  pen.clearRect(0, 0, w, w);
  pen.lineCap = pen.lineJoin = "round";
  for (const driven of [0, 1]) {
    pen.beginPath();
    for (const lines of squares.values()) for (const { driven: d, dots, box } of lines) if (d === driven && box[0] < mx + half && box[2] > mx - half && box[1] < my + half && box[3] > my - half) dots.forEach(([x, y], i) => (i ? pen.lineTo(X(x), Y(y)) : pen.moveTo(X(x), Y(y))));
    pen.strokeStyle = driven ? "#6b7fa8" : "#43557c"; pen.lineWidth = driven ? 5 : 2;
    pen.stroke();
  }
  pen.beginPath();
  for (const p of photos.values()) if (seen(p.xy)) { const r = p.round ? 2.2 : 1.3; pen.moveTo(X(p.xy[0]) + r, Y(p.xy[1])); pen.arc(X(p.xy[0]), Y(p.xy[1]), r, 0, 7); }
  pen.fillStyle = "#7fc4ff"; pen.fill();
  if (me && lens[0]) { // the part of the street that is on the screen
    const a = eye.yaw * RAD - Math.PI / 2, wide = Math.atan(lens[0]);
    pen.beginPath(); pen.moveTo(w / 2, w / 2); pen.arc(w / 2, w / 2, w * 0.24, a - wide, a + wide); pen.closePath(); pen.fillStyle = "rgb(255 211 92 / .42)"; pen.fill();
    pen.beginPath(); pen.arc(w / 2, w / 2, 5, 0, 7); pen.fillStyle = "#ffd35c"; pen.fill(); pen.strokeStyle = "#10223d"; pen.lineWidth = 2; pen.stroke();
  }
  pen.font = "600 10px system-ui, sans-serif"; pen.textAlign = "center"; pen.textBaseline = "middle";
  for (const m of stops) if (m !== chosen && seen(m.at)) pin(X(m.at[0]), Y(m.at[1]), m.rank, 7, "#dbe6ff");
  const r = w / 2 - 11; // where one wants to go stays on the map, at its edge if it is farther away
  pin(clamp(X(chosen.at[0]), w / 2 - r, w / 2 + r), clamp(Y(chosen.at[1]), w / 2 - r, w / 2 + r), chosen.rank, 9, "#fff");
};
const pin = (x, y, text, r, tint) => { pen.beginPath(); pen.arc(x, y, r, 0, 7); pen.fillStyle = tint; pen.fill(); pen.strokeStyle = "#10223d"; pen.lineWidth = 1.5; pen.stroke(); pen.fillStyle = "#10223d"; pen.fillText(text, x, y + 0.5); };
paper.addEventListener("click", (e) => {
  const w = paper.clientWidth, k = w / SPAN, to = [middle[0] + (e.offsetX - w / 2) / k, middle[1] - (e.offsetY - w / 2) / k], m = stops.find((o) => o !== chosen && far(o.at, to) < 9 / k);
  if (m) pick(m); else { const p = nearest(to, 45, 15); if (p) walk(p, now.p ? undefined : way(p.xy, chosen.at)); }
});
const NAMES = say("winds").split("|");
const arrived = (p) => {
  dirty = true;
  arrows.forEach((a) => a.b.remove());
  arrows = onward(p).map((f) => {
    const b = document.createElement("button");
    b.type = "button"; b.className = "street-way"; b.title = b.ariaLabel = say("go").replace("%s", NAMES[Math.round(f.a / 45) % 8]).replace("%s", Math.round(f.d));
    b.innerHTML = '<svg viewBox="0 0 64 64" aria-hidden="true"><path d="M10 44 32 20l22 24"/></svg>';
    b.onclick = () => walk(f.q);
    ways.append(b);
    return { ...f, b };
  });
  const day = p.day ? new Date(`${p.day}T12:00`).toLocaleDateString(document.documentElement.lang, { day: "numeric", month: "long", year: "numeric" }) : "";
  stage.querySelector("[data-by]").textContent = [say("photo").replace("%s", p.by || "Panoramax"), day].filter(Boolean).join(", ");
  const licence = stage.querySelector("[data-licence]"), from = stage.querySelector("[data-from]");
  licence.textContent = p.licence; licence.href = p.seen || `https://api.panoramax.xyz/#focus=pic&pic=${p.id}`;
  from.textContent = p.seen ? "KartaView" : "Panoramax"; from.href = p.seen ? "https://kartaview.org" : "https://panoramax.fr";
  if (p.large && !p.sharp) image(p, "large").then((b) => { // a flat photo as sharp as the camera took it
    p.sharp = true;
    if (p.picture) { const wide = Math.min(b.width, MOST), whole = wide === b.width ? Promise.resolve(b) : createImageBitmap(b, { resizeWidth: wide, resizeHeight: Math.round((wide * b.height) / b.width), resizeQuality: "high" }); whole.then((c) => { if (!p.picture) return; gl.activeTexture(gl.TEXTURE4); gl.bindTexture(gl.TEXTURE_2D, p.picture); gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA8, gl.RGBA, gl.UNSIGNED_BYTE, c); gl.generateMipmap(gl.TEXTURE_2D); c.close(); dirty = true; }); }
  }).catch(() => {});
  for (const f of arrows.slice(0, 3)) small(f.q).catch(() => {}); // the next step takes no time
  const [x, y] = cellAt(p.at), key = `${x}/${y}`;
  streets(p.at);
  const more = p.seen ? "more/" : "";
  if (key !== p.cell && !cells.has(more + key)) corner([x, y], more).then(() => now.p === p && arrived(p)).catch(() => {});
  open();
};
/** Turns to where one wants to look. A flat photo shows only a part of the street: not past its edge. */
const face = (p, toward) => {
  const shape = stage.clientWidth / stage.clientHeight, half = Math.tan((p.wide * RAD) / 2), high = half / (p.ratio || 1.33);
  const wide = p.round ? 88 : clamp((2 * Math.atan(shape >= 1 ? Math.min(half, high * shape) : high * 1.1)) / RAD * 0.94, 40, 88);
  const seen = shape >= 1 ? wide / 2 : Math.atan(Math.tan((wide * RAD) / 2) * shape * 1.25) / RAD, edge = Math.max(0, p.wide / 2 - seen);
  goal.yaw = eye.yaw + short((p.round ? toward : p.turn + clamp(short(toward - p.turn), -edge, edge)) - eye.yaw);
  goal.wide = wide;
  goal.pitch = p.round ? goal.pitch : 0;
};
const walk = (p, toward) => {
  if (!p || next || p === now.p) return;
  stage.classList.remove("no-photo");
  if (toward !== undefined || !p.round || !now.p?.round) face(p, toward ?? eye.yaw);
  const jump = !now.p || far(p.xy, now.p.xy) > 45, was = (next = { p, t: 0, far: jump, ready: false });
  small(p).then(() => {
    if (next !== was) return;
    if (!now.p) { Object.assign(eye, goal); now = { p, sharp: null }; next = null; stage.classList.add("there"); arrived(p); return; }
    if (jump && toward !== undefined && !calm()) eye.yaw = goal.yaw; // another part of the town: nobody has to watch the turn
    next.ready = true;
  }).catch(() => { if (next === was) next = null; dirty = true; if (!now.p) none("failed"); });
};
const turnTo = (m) => { goal.pitch = 2; face(now.p, way(now.p.xy, m.at)); };

// --- the matches, one after the other -----------------------------------------------------------------------------------------------------------------------
const card = stage.querySelector(".city-card"), frame = stage.querySelector("iframe");
const none = (why) => {
  stage.classList.add("no-photo");
  stage.classList.remove("there");
  stage.querySelector(".street-none strong").textContent = say(why);
  blunt();
  now = { p: null, sharp: null }; next = null;
  arrows.forEach((a) => a.b.remove()); arrows = [];
  labels.forEach((b) => { b.hidden = true; });
  near = why === "none" ? nearest(chosen.at, 320) : null;
  const go = stage.querySelector('[data-act="near"]');
  go.hidden = !near;
  if (near) go.textContent = say("near").replace("%s", Math.round(far(near.xy, chosen.at)));
  plan();
  if (gl && data.url) above(chosen);
};
const open = () => { // the same view at Google: from here and in this direction
  const at = now.p ? point(now.p.xy) : chosen.here?.stand || chosen.point, turn = now.p ? Math.round((eye.yaw % 360 + 360) % 360) : chosen.here?.turn;
  for (const a of stage.querySelectorAll("[data-google]")) a.href = `https://www.google.com/maps/@?api=1&map_action=pano&viewpoint=${at[0].toFixed(6)}%2C${at[1].toFixed(6)}${turn === null || turn === undefined ? "" : `&heading=${turn}&pitch=0&fov=80`}`;
};
// Whoever has put in a key wants to see Google. The free photos are one click away, and the choice is remembered.
let wish = data.key ? "google" : "free";
try { if (data.key) wish = localStorage.getItem("reachpilot-street") || wish; } catch { /* a private window */ }
const mode = (google) => { stage.classList.toggle("google", google); stage.querySelectorAll("[data-mode]").forEach((b) => { b.ariaPressed = String((b.dataset.mode === "google") === google); }); if (google && chosen.here?.frame && frame.src !== chosen.here.frame) frame.src = chosen.here.frame; dirty = true; };
// Nobody has taken a photo here: then the house is seen from above, with the photos of the land survey on the ground and the roofs
let town = null, wanted = null;
const above = async (m) => {
  wanted = m;
  if (!town) {
    town = import(`./city.js${new URL(import.meta.url).search}`).then(({ openCity }) => openCity(stage.querySelector(".street-above"), { start: m.point, matches: data.matches, first: stops.indexOf(m), url: data.url, air: data.air, v: data.v })).catch(() => null);
  }
  const city = await town;
  if (!city || wanted !== m || !stage.classList.contains("no-photo")) return;
  stage.classList.add("above");
  city.show(stops.indexOf(m));
};
let near = null;
const pick = async (m, quiet) => {
  chosen = m;
  card.querySelector("[data-rank]").textContent = m.rank;
  card.querySelector("strong").textContent = m.name;
  card.querySelector("[data-count]").textContent = stops.length > 1 ? `${stops.indexOf(m) + 1} / ${stops.length}` : "";
  card.querySelector("[data-sub]").textContent = [m.sub, m.why].filter(Boolean).join(". ");
  card.querySelector("a.go").href = m.href;
  if (!quiet) history.replaceState(null, "", `?at=${m.id}`);
  stage.classList.remove("no-photo");
  if (!now.p) stage.classList.remove("there");
  open();
  try { m.here ??= await fetch(`/api/street/at/${m.point[0]}/${m.point[1]}`).then((r) => r.json()); } catch { m.here = null; }
  if (chosen !== m) return;
  open();
  if (wish === "google") { mode(true); return; }
  streets(m.point);
  if (!gl) { none("weak"); if (data.key) mode(true); return; } // without a graphics card nothing can be turned here
  try { await corner(m.here?.cell || cellAt(m.point)); } catch { if (chosen === m) { none("failed"); if (data.key) mode(true); } return; }
  if (chosen !== m) return;
  const stand = m.here?.turn === null || !m.here ? null : spot(m.here.stand);
  let p = await before(m.at, stand);
  if (!p) {
    try { await corner(m.here?.cell || cellAt(m.point), "more/"); } catch { /* then there is Google */ }
    if (chosen !== m) return;
    p = await before(m.at, stand);
  }
  if (chosen !== m) return;
  mode(!p && data.key);
  if (!p) { none("none"); return; }
  goal.pitch = 2;
  next = null;
  if (p === now.p) turnTo(m); else walk(p, way(p.xy, m.at));
};
const step = (n) => pick(stops[(stops.indexOf(chosen) + n + stops.length) % stops.length]);
stage.addEventListener("click", (e) => {
  const act = e.target.closest("[data-act]")?.dataset.act, to = e.target.closest("[data-mode]")?.dataset.mode;
  if (act === "near") walk(near, way(near.xy, chosen.at)); else if (act === "next") step(1); else if (act === "back") step(-1); else if (act === "in") goal.wide = clamp(goal.wide * 0.72, 22, 100); else if (act === "out") goal.wide = clamp(goal.wide / 0.72, 22, 100); else if (act === "north") goal.yaw = eye.yaw + short(-eye.yaw);
  if (to) { wish = to; try { localStorage.setItem("reachpilot-street", to); } catch { /* then only for this page */ } pick(chosen, true); }
});

// --- hands and keys --------------------------------------------------------------------------------------------------------------------------------------------
const fingers = new Map();
canvas.addEventListener("pointerdown", (e) => { canvas.setPointerCapture(e.pointerId); fingers.set(e.pointerId, [e.offsetX, e.offsetY]); held = { x: e.offsetX, y: e.offsetY, t: performance.now(), way: 0, gap: 0 }; drift = [0, 0]; });
canvas.addEventListener("pointermove", (e) => {
  canvas.style.cursor = "";
  if (!held || !fingers.has(e.pointerId)) return;
  const [x, y] = fingers.get(e.pointerId), dx = e.offsetX - x, dy = e.offsetY - y;
  fingers.set(e.pointerId, [e.offsetX, e.offsetY]);
  if (fingers.size === 2) { const [a, b] = [...fingers.values()], gap = Math.hypot(a[0] - b[0], a[1] - b[1]); if (held.gap) goal.wide = clamp(goal.wide * (held.gap / gap), 22, 100); held.gap = gap; return; }
  const turn = (2 * Math.atan(lens[0]) / RAD) / W; // the picture stays under the finger
  goal.yaw -= dx * turn; goal.pitch = clamp(goal.pitch + dy * turn, -58, 75);
  held.way += Math.abs(dx) + Math.abs(dy);
  const span = Math.max(1, performance.now() - (held.at || held.t)); held.at = performance.now();
  drift = [mix(drift[0], (-dx * turn * 1000) / span, 0.4), mix(drift[1], (dy * turn * 1000) / span, 0.4)];
});
const lift = (e) => {
  fingers.delete(e.pointerId);
  if (!held || fingers.size) return;
  const { way: moved, t, at } = held;
  held = null;
  if (performance.now() - (at || 0) > 90) drift = [0, 0]; // it rested before it was let go
  if (moved < 6 && performance.now() - t < 400 && now.p && e.type === "pointerup") { // a click on the street goes there
    const d = ray((e.offsetX / W) * 2 - 1, 1 - (e.offsetY / H) * 2), low = Math.asin(d[2]);
    const reach = low < -0.03 ? Math.min(40, EYES / Math.tan(-low)) : 40, bearing = (Math.atan2(d[0], d[1]) / RAD + 360) % 360, goalAt = [now.p.xy[0] + Math.sin(bearing * RAD) * reach, now.p.xy[1] + Math.cos(bearing * RAD) * reach];
    let best = null, least = Infinity;
    for (const q of photos.values()) {
      const gone = far(now.p.xy, q.xy);
      if (q === now.p || gone < 3 || gone > 60 || q.round !== now.p.round || Math.abs(short(way(now.p.xy, q.xy) - bearing)) > 30) continue;
      const cost = far(q.xy, goalAt) + (q.ride === now.p.ride ? 0 : 6);
      if (cost < least) { least = cost; best = q; }
    }
    if (best) walk(best);
  }
};
canvas.addEventListener("pointerup", lift);
canvas.addEventListener("pointercancel", lift);
canvas.addEventListener("wheel", (e) => { e.preventDefault(); goal.wide = clamp(goal.wide * Math.exp(e.deltaY * 0.0012), 22, 100); }, { passive: false });
stage.addEventListener("keydown", (e) => {
  if (e.target.closest("a, button, input") && !e.key.startsWith("Arrow")) return;
  const ahead = (back) => arrows.map((a) => [Math.abs(short(a.a - goal.yaw - (back ? 180 : 0))), a]).sort((a, b) => a[0] - b[0])[0];
  const keys = { ArrowLeft: () => { goal.yaw -= 24; }, ArrowRight: () => { goal.yaw += 24; }, ArrowUp: () => { const f = ahead(false); if (f && f[0] < 70) walk(f[1].q); }, ArrowDown: () => { const f = ahead(true); if (f && f[0] < 70) walk(f[1].q); }, "+": () => { goal.wide = clamp(goal.wide * 0.8, 22, 100); }, "-": () => { goal.wide = clamp(goal.wide / 0.8, 22, 100); }, n: () => step(1), p: () => step(-1) };
  if (keys[e.key]) { e.preventDefault(); keys[e.key](); }
});

if (gl) requestAnimationFrame(draw);
pick(stops.find((m) => m.id === data.at) || stops[0], true);
window.street = { eye, goal, now: () => now, photos, arrows: () => arrows, walk, pick, stops, corner, cellAt };
