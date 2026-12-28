// A flight over the real town. Houses, streets and heights are those of OpenStreetMap; the page draws them itself, without a library. The ground and
// the roofs can wear aerial photos, see city-air.js.
const { openAir, READ } = await import(`./city-air.js${new URL(import.meta.url).search}`);
export const openCity = (stage, data) => {
  const canvas = stage.querySelector("canvas");
  const gl = canvas.getContext("webgl2", { stencil: true, antialias: true, powerPreference: "high-performance" });
  const calm = () => matchMedia("(prefers-reduced-motion: reduce)").matches || "still" in document.documentElement.dataset;
  if (!gl) { stage.classList.add("no-3d"); return null; }
  const part = Boolean(data.part); // a window in a page that itself has to scroll

  // --- the world in metres: x to the east, y to the north, z upwards --------------------------------------------------------------------------
  const N = 2 ** 14;
  const square = ([lat, lon]) => { const a = (lat * Math.PI) / 180; return [((lon + 180) / 360) * N, ((1 - Math.asinh(Math.tan(a)) / Math.PI) / 2) * N]; };
  const home = square(data.start), SIDE = (40075016.7 * Math.cos((data.start[0] * Math.PI) / 180)) / N;
  const spot = (point) => { const s = square(point); return [(s[0] - home[0]) * SIDE, -(s[1] - home[1]) * SIDE]; };
  const stops = data.matches.map((m, i) => ({ ...m, i, at: spot(m.point), tall: 12 }));
  const tell = (name, detail) => stage.dispatchEvent(new CustomEvent(name, { detail }));

  const mul = (a, b) => { const o = new Float32Array(16); for (let c = 0; c < 4; c++) for (let r = 0; r < 4; r++) o[c * 4 + r] = a[r] * b[c * 4] + a[4 + r] * b[c * 4 + 1] + a[8 + r] * b[c * 4 + 2] + a[12 + r] * b[c * 4 + 3]; return o; };
  const sub = (a, b) => [a[0] - b[0], a[1] - b[1], a[2] - b[2]], cross = (a, b) => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
  const dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2], unit = (a) => { const l = Math.hypot(...a) || 1; return a.map((v) => v / l); };
  const mix = (a, b, t) => a + (b - a) * t;

  // --- the drawing can wear the photo of the land survey ---------------------------------------------------------------------------------------------
  let photo = Boolean(data.air && window.OffscreenCanvas), shown = 0; // wished for, and how much of it is to be seen
  try { photo &&= localStorage.getItem("reachpilot-photo") !== "off"; } catch { /* a private window */ }
  const credit = stage.querySelector("[data-air]");
  const air = data.air && window.OffscreenCanvas ? openAir(gl, { url: data.air.url, home, side: SIDE, changed: (offices) => { if (credit) credit.textContent = `${offices.map((o) => data.air.by[o]).join(", ")}, `; } }) : null;

  // --- programs ---------------------------------------------------------------------------------------------------------------------------------
  const LIGHT = `uniform vec3 uSun, uSunColour, uSky, uFog, uEye; uniform float uNight, uFar, uTime, uSnow;
  vec3 foggy(vec3 c, vec3 p){ float d = length(p - uEye); return mix(c, uFog, smoothstep(uFar * .22, uFar, d)); }
  uniform sampler2D uHeat; uniform vec4 uHeatBox; // x, y of the north-western corner, side in metres, strength
  vec3 warm(float v){ return v < .5 ? mix(vec3(.16,.24,.46), vec3(.70,.20,.52), v * 2.) : mix(vec3(.70,.20,.52), vec3(1.,.80,.25), v * 2. - 1.); }
  float heat(vec2 p){ vec2 q = vec2(p.x - uHeatBox.x, uHeatBox.y - p.y) / uHeatBox.z; return any(lessThan(q, vec2(0.))) || any(greaterThan(q, vec2(1.))) ? -1. : texture(uHeat, q).r; }
  float hash(vec2 p){ p = fract(p * vec2(123.34, 456.21)); p += dot(p, p + 45.32); return fract(p.x * p.y); }`;
  const program = (vertex, fragment) => {
    const p = gl.createProgram();
    for (const [kind, code] of [[gl.VERTEX_SHADER, vertex], [gl.FRAGMENT_SHADER, fragment]]) {
      const s = gl.createShader(kind);
      gl.shaderSource(s, `#version 300 es\nprecision highp float;\n${code}`);
      gl.compileShader(s);
      if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(s));
      gl.attachShader(p, s);
    }
    gl.linkProgram(p);
    const u = {};
    for (let i = 0; i < gl.getProgramParameter(p, gl.ACTIVE_UNIFORMS); i++) { const { name } = gl.getActiveUniform(p, i); u[name.replace("[0]", "")] = gl.getUniformLocation(p, name); }
    return { p, u };
  };
  // A front as it stands in a German street: storeys and windows that fit onto the wall, a door, sometimes a shop, a darker foot, shadow below the roof
  const FRONT = `vec3 front(vec3 wall, vec2 at, float wide, float high, float seed, vec3 light){
    float a = fract(seed * 37.), b = fract(seed * 61.), d = fract(seed * 97.), px = max(fwidth(at.x), fwidth(at.y)), sharp = 1. - smoothstep(.22, .8, px);
    bool tower = high > 38.; // glass from top to bottom
    if (tower) wall = mix(mix(vec3(.50,.54,.57), vec3(.72,.72,.69), a), wall, .12);
    float floors = max(1., floor((high + .5) / 3.1)), tall = high / floors, many = floor(wide / mix(2.2, 3.2, a) + .3);
    vec3 c = wall * mix(.80, 1., smoothstep(.35, .6, at.y)) * mix(1., .74, smoothstep(high - .9, high, at.y)) * (.97 + .06 * hash(floor(at * vec2(.7, .35)) + seed));
    if (high < 2.3 || many < 1.) return c * light;
    vec2 cell = vec2(at.x / wide * many, at.y / tall), id = floor(cell), f = fract(cell);
    float room = wide / many, chance = hash(id + floor(seed * 911.)), low = step(id.y, .5);
    bool shop = low > .5 && d > .62 && wide > 5. && high > 5., door = low > .5 && !shop && id.x == floor(hash(vec2(seed, 3.)) * many);
    vec2 size = shop ? vec2(room * .84, tall * .72) : door ? vec2(1.1, 2.15) : vec2(min(mix(.95, 1.35, b), room * .62), min(mix(1.3, 1.65, d), tall * .56));
    float sill = shop ? .3 : door ? 0. : tall * .27;
    if (tower) { shop = door = false; size = vec2(room * mix(.62, .9, b), tall * .72); sill = tall * .16; }
    vec2 p = vec2((f.x - .5) * room, f.y * tall - sill - size.y * .5), q = abs(p) - size * .5;
    float edge = max(q.x, q.y), open = smoothstep(px * .7, -px * .7, edge), glass = smoothstep(px * .7, -px * .7, edge + .08) * (door ? 0. : 1.);
    if (!shop && size.x > 1. && sharp > .5) glass *= smoothstep(.02, .02 + px, abs(p.x) - .02); // the bar in the middle
    vec3 frame = tower ? wall * .9 : door ? mix(vec3(.24, .17, .12), vec3(.20, .27, .24), a) : b > .8 ? vec3(.26, .27, .29) : vec3(.90, .90, .88);
    vec3 pane = mix(vec3(.10, .13, .17), vec3(.40, .48, .56), chance * chance * .8 + .15 * f.y); // the sky in some of them, a dark room in the others
    if (tower) pane = mix(vec3(.16, .21, .27), vec3(.46, .56, .66), .25 + .35 * chance + .4 * at.y / high); // the higher, the more sky
    else if (chance > .86 && !shop) pane = vec3(.62, .60, .56); // curtains
    if (!shop && low < .5 && d < .4) c *= 1. + .12 * smoothstep(px, 0., abs(at.y - floor(cell.y + .5) * tall) - .06); // a ledge between the storeys
    c *= light;
    vec3 fine = mix(mix(c, frame * light * mix(1., .8, step(0., p.y - size.y * .5 + .1)), open), pane * (.55 + .45 * light), glass);
    return mix(mix(c, (tower ? mix(vec3(.25, .31, .37), vec3(.42, .51, .60), at.y / high) : vec3(.27, .31, .36)) * light, size.x * size.y / (room * tall) * .8), fine, sharp);
  }`;
  const HOUSE = program(`layout(location=0) in vec3 aPos; layout(location=1) in vec4 aWall; layout(location=2) in float aLong; uniform mat4 uView; uniform vec2 uMove; uniform float uGrow; out vec3 vPos; out vec4 vWall; flat out float vLong;
  void main(){ vPos = vec3(aPos.xy + uMove, aPos.z * uGrow); vWall = aWall; vLong = aLong; gl_Position = uView * vec4(vPos, 1.); }`, `${LIGHT} ${READ} in vec3 vPos; in vec4 vWall; flat in float vLong; uniform float uPick, uFlat; out vec4 o; ${FRONT}
  void main(){
    if (uFlat > .5 && vWall.y > -.5) discard; // from straight above no wall can be seen
    vec4 seen = air(vPos.xy);
    vec3 n = normalize(cross(dFdx(vPos), dFdy(vPos))); if (dot(n, uEye - vPos) < 0.) n = -n;
    bool church = vWall.z > 5.; float seed = church ? vWall.z - 10. : vWall.z, roof = step(vWall.y, -.5), tiled = step(vWall.y, -1.5); bool match = vWall.w > -.5;
    vec3 wall = mix(mix(vec3(.93,.89,.82), vec3(.86,.78,.68), fract(seed * 7.)), mix(vec3(.80,.84,.90), vec3(.95,.93,.90), fract(seed * 13.)), step(.55, seed));
    vec3 top = mix(vec3(.50,.28,.21), mix(vec3(.42,.44,.47), vec3(.46,.29,.24), fract(seed * 17.)), step(.45, fract(seed * 5.)));
    if (tiled > .5) { // clay tiles in rows, every roof with its own shade
      top = mix(mix(vec3(.47,.21,.14), vec3(.60,.33,.22), fract(seed * 31.)), mix(vec3(.29,.26,.27), vec3(.39,.25,.20), fract(seed * 41.)), step(.7, fract(seed * 5.)));
      float near = 1. - smoothstep(60., 260., length(vPos - uEye)); top *= 1. - near * .16 * smoothstep(.55, .95, fract(vPos.z * 3.4));
    }
    if (uAirOn > .5) { // the colours of a street: most houses nearly white, some yellow or grey, a few of brick
      float a = fract(seed * 29.), b = fract(seed * 7.);
      wall = a < .5 ? mix(vec3(.80,.78,.73), vec3(.91,.89,.85), b) : a < .7 ? mix(vec3(.84,.76,.60), vec3(.90,.84,.71), b) : a < .8 ? mix(vec3(.78,.64,.54), vec3(.85,.74,.66), b) : a < .91 ? mix(vec3(.60,.61,.62), vec3(.76,.76,.75), b) : mix(vec3(.50,.31,.25), vec3(.60,.41,.33), b);
    }
    if (church) { wall = uAirOn > .5 ? mix(vec3(.60,.47,.41), vec3(.74,.69,.61), fract(seed * 7.)) * (.94 + .1 * hash(floor(vWall.xy * vec2(.9, 1.6)) + seed)) : mix(vec3(.80,.62,.52), vec3(.86,.78,.66), fract(seed * 7.)); top = mix(vec3(.33,.37,.43), vec3(.36,.50,.47), step(.7, fract(seed * 3.))); } // sandstone under slate or copper
    top = mix(top, vec3(.93,.95,.99), uSnow * (tiled > .5 ? .22 + .25 * fract(seed * 23.) : .36 + .2 * fract(seed * 23.)));
    vec3 c = mix(wall, top, roof);
    if (match) c = uAirOn > .5 ? mix(c, vec3(.30,.52,1.), .55) : mix(vec3(.16,.36,.86), vec3(.35,.55,1.), roof);
    float sun = max(dot(n, uSun), 0.);
    vec3 light = uSky * (.86 + .34 * n.z) + uSunColour * sun;
    if (roof < .5 && uAirOn > .5 && !church) c = front(match ? mix(wall, vec3(.30,.52,1.), .55) : wall, vWall.xy, vLong, fract(vWall.w + 1.) * 1000., seed, light);
    else c *= light;
    if (roof < .5 && (uAirOn < .5 || church)) {
      c *= mix(.72, 1., smoothstep(0., 9., vPos.z)); // darker towards the street
      c += vec3(1.,.62,.28) * uNight * .17 * exp(-vPos.z * .16); // and warmed by the street lamps
      vec2 cell = church ? vec2(vWall.x / vLong * max(1., floor(vLong / 5.2 + .4)), vWall.y / 11.) : vec2(vWall.x / 2.7, vWall.y / 3.1), f = fract(cell), id = floor(cell);
      if (church) f.x = .5 + (f.x - .5) * 1.9; // few windows, tall and narrow
      float w = fwidth(cell.x) + fwidth(cell.y), sharp = 1. - smoothstep(.2, .75, w);
      float pane = smoothstep(.24, .24 + w, f.x) * smoothstep(.76 + w, .76, f.x) * smoothstep(.3, .3 + w, f.y) * smoothstep(.82 + w, .82, f.y) * step(.1, vWall.y) * (church ? step(2.6, vLong) : 1.);
      float lit = step(match ? .12 : .66, hash(id + floor(seed * 911.)));
      vec3 glass = mix(vec3(.30,.38,.50) * light, mix(vec3(.045,.06,.11), mix(vec3(1.,.72,.33), vec3(1.,.9,.66), hash(id.yx + seed)), lit), uNight);
      c = mix(c, glass, mix(.28 * (.4 + .6 * lit), pane, sharp) * (match ? .95 : .9));
    }
    if (roof > .5) c = mix(c, (match ? mix(seen.rgb, vec3(.30,.52,1.), .5) : seen.rgb) * (.86 + .2 * sun), seen.a); // the photo has its own sun
    float worth = uHeatBox.w > 0. ? heat(vPos.xy) : -1.;
    if (worth >= 0. && !match) { vec3 tint = warm(smoothstep(.15, .97, worth)); c = mix(c, tint * (light * .75 + .35 + .3 * worth), .78 * uHeatBox.w * (roof > .5 ? 1. : .72)); }
    if (match) { float me = 1. - step(.5, abs(vWall.w - uPick)); c += vec3(.28,.42,.95) * (.10 + .22 * me * (.6 + .4 * sin(uTime * 3.))) + vec3(1.,.8,.35) * uNight * .05; }
    o = vec4(foggy(c, vPos), 1.);
  }`);
  const FLAT = program(`layout(location=0) in vec3 aPos; uniform mat4 uView; uniform vec2 uMove; out vec3 vPos; flat out float vKind; void main(){ vPos = vec3(aPos.xy + uMove, 0.); vKind = aPos.z; gl_Position = uView * vec4(vPos, 1.); }`, `${LIGHT} ${READ} in vec3 vPos; flat in float vKind; uniform vec3 uWorld; out vec4 o;
  void main(){
    vec3 c = vec3(.78,.80,.80);
    if (vKind < -.5) c = vec3(.70,.72,.64); else if (vKind < .5) c = vec3(.56,.72,.48); else if (vKind < 1.5) c = vec3(.38,.56,.38); else if (vKind < 2.5) c = vec3(.80,.78,.60);
    else if (vKind < 3.5) c = vec3(.36,.58,.80); else if (vKind < 4.5) c = vec3(.50,.53,.60); else if (vKind < 5.5) c = vec3(.74,.70,.62); else if (vKind < 6.5) c = vec3(.42,.38,.38); else if (vKind < 7.5) c = vec3(.80,.79,.76); else if (vKind < 8.5) c = vec3(.95,.95,.92);
    else { // slabs of stone
      c = vec3(.86,.82,.75); vec2 slab = vPos.xy / 1.6; slab.x += .5 * mod(floor(slab.y), 2.); vec2 q = abs(fract(slab) - .5);
      float near = 1. - smoothstep(60., 220., length(vPos - uEye)); c *= 1. - near * (.10 * smoothstep(.44, .49, max(q.x, q.y)) + .05 * hash(floor(slab)));
    }
    bool water = vKind > 2.5 && vKind < 3.5;
    if (!water) c = mix(c, vec3(.90,.93,.98), uSnow * (vKind > 7.5 ? (vKind > 8.5 ? .10 : 0.) : vKind > 3.5 && vKind < 4.5 ? .03 : vKind > 1.5 ? .22 : vKind < -.5 ? .26 : .24)) * mix(1., .66, uNight);
    c *= uSky + uSunColour * max(uSun.z, 0.);
    if (water) {
      float wave = sin(vPos.x * .21 + uTime * 1.1) * sin(vPos.y * .17 - uTime * .8) + .5 * sin((vPos.x + vPos.y) * .43 + uTime * 1.9);
      vec3 look = normalize(vPos - uEye), n = normalize(vec3(wave * .05, wave * .04, 1.));
      c = mix(c, uFog, .35) + uSunColour * pow(max(dot(reflect(look, n), uSun), 0.), 60.) * .9;
    }
    if (vKind > 3.5 && vKind < 4.5) c += vec3(1.,.66,.30) * uNight * .30; // the street lamps
    float worth = uHeatBox.w > 0. && !water ? heat(vPos.xy) : -1.;
    if (worth >= 0.) c = mix(c, warm(smoothstep(.15, .97, worth)) * (uSky + uSunColour * .5 + .1), .3 * uHeatBox.w);
    vec4 seen = air(vPos.xy * uWorld.x + uWorld.yz);
    c = mix(c, seen.rgb, seen.a);
    o = vec4(foggy(c, vPos), 1.);
  }`);
  const SHADE = program(`layout(location=0) in vec3 aPos; uniform mat4 uView; uniform vec2 uMove; uniform float uGrow; uniform vec3 uFall; out vec3 vPos; void main(){ vPos = vec3(aPos.xy + uMove - uFall.xy * aPos.z * uGrow, 0.); gl_Position = uView * vec4(vPos, 1.); }`, `${LIGHT} in vec3 vPos; uniform float uDark; out vec4 o; void main(){ float d = length(vPos - uEye); o = vec4(.03,.06,.16, uDark * (1. - smoothstep(uFar * .2, uFar * .8, d))); }`);
  const TREE = program(`layout(location=0) in vec4 aPos; layout(location=1) in vec4 aTree; uniform mat4 uView; uniform vec2 uMove; uniform float uGrow; out vec3 vPos; out float vSeed; out float vHigh;
  void main(){ vec3 p = aPos.xyz * vec3(.36, .36, 1.) * aTree.z * uGrow; vPos = vec3(aTree.xy + uMove, 0.) + p; vSeed = aTree.w; vHigh = aPos.z; gl_Position = uView * vec4(vPos, 1.); }`, `${LIGHT} in vec3 vPos; in float vSeed; in float vHigh; uniform vec3 uLeaf; out vec4 o;
  void main(){ vec3 n = normalize(cross(dFdx(vPos), dFdy(vPos))); if (dot(n, uEye - vPos) < 0.) n = -n;
    vec3 c = uLeaf * (.8 + .4 * vSeed); c = mix(c, vec3(.93,.95,.99), uSnow * smoothstep(.1, .6, n.z) * .85); c *= uSky * (.6 + .4 * n.z) + uSunColour * max(dot(n, uSun), 0.); o = vec4(foggy(c * mix(.7, 1., vHigh), vPos), 1.); }`);
  const HEAVEN = program(`out vec2 vAt; void main(){ vAt = vec2((gl_VertexID << 1) & 2, gl_VertexID & 2) * 2. - 1.; gl_Position = vec4(vAt, 1., 1.); }`, `${LIGHT} in vec2 vAt; uniform vec3 uRight, uUp, uAhead, uHigh; uniform vec2 uLens; uniform float uAside, uAbove; out vec4 o;
  void main(){ vec3 d = normalize(uAhead + uRight * (vAt.x - uAside) * uLens.x + uUp * (vAt.y - uAbove) * uLens.y); vec3 c = mix(uFog, uHigh, pow(clamp((d.z - .03) * 2.2, 0., 1.), .75));
    float s = dot(d, uSun); c += uSunColour * (.10 * pow(max(s, 0.), 6.) + .25 * pow(max(s, 0.), 90.)); c = mix(c, mix(vec3(1.,.95,.75), vec3(.96,.95,.87), uNight), smoothstep(.9994, .99955, s));
    vec2 g = vec2(atan(d.y, d.x) * 70., d.z * 95.); vec2 id = floor(g); float h = hash(id); vec2 q = fract(g) - .5 - (vec2(hash(id + 3.), hash(id + 7.)) - .5) * .6;
    c += uNight * step(.86, h) * smoothstep(.09, .0, length(q)) * smoothstep(.02, .2, d.z) * (.5 + .5 * sin(uTime * 2. + h * 90.)); o = vec4(c, 1.); }`);
  const GLOW = program(`layout(location=0) in vec4 aPos; layout(location=1) in vec4 aColour; uniform mat4 uView; uniform float uPixel; out vec4 vColour; void main(){ vColour = aColour; gl_Position = uView * vec4(aPos.xyz, 1.); gl_PointSize = clamp(aPos.w * uPixel / gl_Position.w, 1., 60.); }`, `in vec4 vColour; uniform float uRound; out vec4 o; void main(){ float a = uRound > .5 ? smoothstep(.5, .12, length(gl_PointCoord - .5)) : 1.; o = vec4(vColour.rgb, 1.) * vColour.a * a; }`);
  const PLANE = program(`layout(location=0) in vec3 aPos; layout(location=1) in float aKind; uniform mat4 uView, uModel; out vec3 vPos; flat out float vKind; void main(){ vPos = (uModel * vec4(aPos, 1.)).xyz; vKind = aKind; gl_Position = uView * vec4(vPos, 1.); }`, `${LIGHT} in vec3 vPos; flat in float vKind; out vec4 o; void main(){ vec3 n = normalize(cross(dFdx(vPos), dFdy(vPos))); if (dot(n, uEye - vPos) < 0.) n = -n;
    vec3 c = vKind < .5 ? vec3(.30,.50,1.) : vec3(.96); o = vec4(c * (max(uSky, vec3(.42)) * 1.25 + uSunColour * max(dot(n, uSun), 0.)), 1.); }`);

  // --- shapes ------------------------------------------------------------------------------------------------------------------------------------
  const buffer = (kind, array, how = gl.STATIC_DRAW) => { const b = gl.createBuffer(); gl.bindBuffer(kind, b); gl.bufferData(kind, array, how); return b; };
  const shape = (parts, index) => {
    const a = gl.createVertexArray();
    gl.bindVertexArray(a);
    const made = parts.map(([array, stride, slots, each]) => {
      const b = array instanceof WebGLBuffer ? array : buffer(gl.ARRAY_BUFFER, array);
      gl.bindBuffer(gl.ARRAY_BUFFER, b);
      for (const [slot, size, at] of slots) { gl.enableVertexAttribArray(slot); gl.vertexAttribPointer(slot, size, gl.FLOAT, false, stride, at); if (each) gl.vertexAttribDivisor(slot, 1); }
      return b;
    });
    if (index) made.push(buffer(gl.ELEMENT_ARRAY_BUFFER, index));
    gl.bindVertexArray(null);
    return { a, made, n: index?.length || 0 };
  };
  const crown = []; // a tree: trunkless, two cones on top of each other
  for (const [low, high, wide] of [[0.12, 0.72, 0.62], [0.45, 1, 0.42]]) for (let i = 0; i < 6; i++) { const a = (i / 6) * 6.2832, b = ((i + 1) / 6) * 6.2832; crown.push(Math.cos(a) * wide, Math.sin(a) * wide, low, 1, Math.cos(b) * wide, Math.sin(b) * wide, low, 1, 0, 0, high, 1); }
  const crownBuffer = buffer(gl.ARRAY_BUFFER, new Float32Array(crown));
  const hull = []; // the plane, nose towards +x, about 14 metres long
  {
    const tri = (k, ...p) => p.forEach((q) => hull.push(...q, k)), quad = (k, a, b, c, d) => { tri(k, a, b, c); tri(k, a, c, d); };
    const ring = (x, r, z = 0) => Array.from({ length: 6 }, (_, i) => [x, Math.cos((i / 6) * 6.2832) * r, Math.sin((i / 6) * 6.2832) * r + z]);
    const body = [ring(7, 0.35), ring(4.6, 1.15), ring(-1, 1.2), ring(-7, 0.35, 0.5)];
    for (let s = 0; s < 3; s++) for (let i = 0; i < 6; i++) quad(0, body[s][i], body[s][(i + 1) % 6], body[s + 1][(i + 1) % 6], body[s + 1][i]);
    for (const y of [1, -1]) { quad(0, [2.4, 0.9 * y, 0], [0.4, 8.5 * y, 0.5], [-1.1, 8.5 * y, 0.5], [-1.4, 0.9 * y, 0]); quad(0, [-5.4, 0.2 * y, 0.6], [-6.7, 3.1 * y, 0.8], [-7.4, 3.1 * y, 0.8], [-7.2, 0.2 * y, 0.6]); }
    quad(0, [-5, 0, 0.8], [-6.7, 0, 3.4], [-7.6, 0, 3.4], [-7.3, 0, 0.6]);
    quad(1, [5.2, 0.7, 0.95], [5.2, -0.7, 0.95], [3.6, -0.75, 1.3], [3.6, 0.75, 1.3]);
  }
  const planeShape = shape([[new Float32Array(hull), 16, [[0, 3, 0], [1, 1, 12]]]]);
  const ground = shape([[new Float32Array([-1, -1, -1, 1, -1, -1, -1, 1, -1, 1, 1, -1]), 12, [[0, 3, 0]]]]);
  const heatMap = data.heat ? gl.createTexture() : null, rivals = (data.rivals || []).map((r) => ({ ...r, at: spot(r.point) }));
  if (heatMap) {
    gl.bindTexture(gl.TEXTURE_2D, heatMap);
    gl.pixelStorei(gl.UNPACK_ALIGNMENT, 1);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.R8, 128, 128, 0, gl.RED, gl.UNSIGNED_BYTE, Uint8Array.from(atob(data.heat), (c) => c.charCodeAt(0)));
    for (const [k, v] of [[gl.TEXTURE_MIN_FILTER, gl.LINEAR], [gl.TEXTURE_MAG_FILTER, gl.LINEAR], [gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE], [gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE]]) gl.texParameteri(gl.TEXTURE_2D, k, v);
  }
  const glowBuffer = gl.createBuffer(), glowShape = shape([[glowBuffer, 32, [[0, 4, 0], [1, 4, 16]]]]), empty = gl.createVertexArray();

  // --- the light of the hour, the same as above every other page ----------------------------------------------------------------------------------
  const HOURS = {
    day: { sun: [0.45, -0.55, 0.72], colour: [0.72, 0.66, 0.56], sky: [0.52, 0.57, 0.66], fog: [0.80, 0.88, 0.97], high: [0.30, 0.55, 0.95], night: 0 },
    dawn: { sun: [0.85, -0.2, 0.22], colour: [0.95, 0.58, 0.36], sky: [0.46, 0.45, 0.56], fog: [0.98, 0.80, 0.66], high: [0.42, 0.55, 0.88], night: 0.25 },
    dusk: { sun: [-0.86, -0.3, 0.17], colour: [1.0, 0.45, 0.25], sky: [0.36, 0.34, 0.52], fog: [0.96, 0.56, 0.42], high: [0.20, 0.18, 0.46], night: 0.62 },
    night: { sun: [-0.35, 0.75, 0.42], colour: [0.24, 0.30, 0.46], sky: [0.15, 0.19, 0.31], fog: [0.075, 0.125, 0.26], high: [0.012, 0.025, 0.075], night: 1 },
    photo: { sun: [0.38, -0.72, 0.78], colour: [0.60, 0.57, 0.50], sky: [0.50, 0.54, 0.60], fog: [0.78, 0.84, 0.90], high: [0.36, 0.56, 0.86], night: 0 }, // photographed around noon
  };
  const hourOf = () => (photo ? HOURS.photo : HOURS[document.documentElement.dataset.time] || HOURS.night);
  const now = structuredClone(hourOf());
  const drift = (t) => { const goal = hourOf(); for (const k in goal) { if (Array.isArray(goal[k])) goal[k].forEach((v, i) => { now[k][i] = mix(now[k][i], v, t); }); else now[k] = mix(now[k], goal[k], t); } };
  const winter = document.documentElement.dataset.season === "winter" ? 1 : 0;
  const LEAF = { winter: [0.42, 0.50, 0.46], spring: [0.66, 0.78, 0.42], summer: [0.32, 0.56, 0.30], autumn: [0.80, 0.48, 0.20] }[document.documentElement.dataset.season || "summer"];

  // --- squares come and go with the camera ---------------------------------------------------------------------------------------------------------
  const squares = new Map(), workers = Array.from({ length: Math.min(3, Math.max(1, (navigator.hardwareConcurrency || 2) - 1)) }, () => new Worker(new URL(`city-worker.js?v=${data.v}`, import.meta.url)));
  let turnOf = 0, waiting = 0, first = true;
  const free = (s) => { for (const part of [s.house, s.flat, s.tree]) if (part) { part.made.forEach((b) => b !== crownBuffer && gl.deleteBuffer(b)); gl.deleteVertexArray(part.a); } };
  for (const w of workers) w.onmessage = ({ data: d }) => {
    waiting--;
    const s = squares.get(d.key);
    if (!s) return;
    if (d.failed) { s.failed = performance.now(); return; }
    s.house = shape([[d.v, 32, [[0, 3, 0], [1, 4, 12], [2, 1, 28]]]], d.i);
    s.flat = shape([[d.flat, 12, [[0, 3, 0]]]], d.fi);
    s.tree = shape([[crownBuffer, 16, [[0, 4, 0]]], [d.trees, 16, [[1, 4, 0]], true]]);
    s.trees = d.trees.length / 4;
    s.names = d.names || []; s.numbers = d.numbers || []; s.sights = d.sights || [];
    s.born = performance.now();
    s.cars = d.roads.flatMap(([wide, long, line], r) => Array.from({ length: Math.min(5, Math.ceil(long / (wide > 8 ? 130 : 330))) }, (_, i) => ({ line, long, way: (i + r) % 2 ? 1 : -1, s: Math.random() * long, v: 7 + Math.random() * 7, wide })));
    for (const [id, tall] of d.found) stops[id].tall = tall;
    if (first) { first = false; stage.classList.add("ready"); tell("city-ready"); }
  };
  const need = (x, y, reach) => {
    const tx = home[0] + x / SIDE, ty = home[1] - y / SIDE, r = Math.ceil(reach / SIDE), wanted = [];
    for (let i = -r; i <= r; i++) for (let j = -r; j <= r; j++) {
      const X = Math.floor(tx) + i, Y = Math.floor(ty) + j, far = Math.hypot(X + 0.5 - tx, Y + 0.5 - ty) * SIDE;
      if (far < reach + SIDE * 0.4) wanted.push([far, X, Y]);
    }
    wanted.sort((a, b) => a[0] - b[0]);
    for (const [far, X, Y] of wanted) {
      const key = `${X}-${Y}`, old = squares.get(key);
      if (old && !(old.failed && performance.now() - old.failed > 8000)) continue;
      if (waiting >= 6) break;
      if (data.only && !data.only.includes(key)) continue; // the online demo has only the middle of the town
      waiting++;
      squares.set(key, { X, Y, move: [(X - home[0]) * SIDE, -(Y - home[1]) * SIDE], far });
      const marks = stops.filter((m) => { const s = square(m.point); return Math.floor(s[0]) === X && Math.floor(s[1]) === Y; }).map((m) => { const s = square(m.point); return [(s[0] - X) * 4096, (s[1] - Y) * 4096, m.i]; });
      workers[turnOf++ % workers.length].postMessage({ key, url: new URL(data.url.replace("{x}", X).replace("{y}", Y), location.href).href, size: SIDE, marks });
    }
    for (const [key, s] of squares) if (Math.hypot(s.X + 0.5 - tx, s.Y + 0.5 - ty) * SIDE > reach + SIDE * 2.2 && s.born) { free(s); squares.delete(key); }
  };

  // --- the camera -----------------------------------------------------------------------------------------------------------------------------------
  const eye = { x: stops[0]?.at[0] || 0, y: stops[0]?.at[1] || 0, far: 1500, yaw: 0.6, pitch: 0.5 }, goal = { ...eye, far: 460 };
  let level = false, tele = 1; // seen from straight above, north at the top, like a map on paper: through a long lens, so that no house leans over
  let flight = null, pick = -1, touched = performance.now(), touring = false, wait = 0;
  const plane = { on: false, x: 0, y: 0, z: 90, a: 0, roll: 0 };
  const short = (a) => ((((a + Math.PI) % 6.28319) + 6.28319) % 6.28319) - Math.PI;
  const flyTo = (x, y, far, after) => {
    const d = Math.hypot(x - eye.x, y - eye.y);
    if (calm()) { Object.assign(goal, { x, y, far }); Object.assign(eye, goal); after?.(); return; }
    const a = d > 40 ? Math.atan2(y - eye.y, x - eye.x) : null;
    flight = { t: 0, time: Math.min(6.5, 1.5 + d / 420), from: { ...eye }, to: { x, y, far }, high: Math.min(1700, d * 0.55), yaw: a === null ? eye.yaw : eye.yaw + short(a - eye.yaw), after, d };
    plane.on = d > 120;
  };
  const show = (i, how = "") => {
    const m = stops[i];
    if (!m) return;
    pick = i;
    tell("city-pick", m.id);
    card(m);
    if (how !== "still" && beside && innerWidth <= 760) beside.scrollTo({ top: panel.offsetTop - 14, behavior: calm() ? "auto" : "smooth" }); // on a phone the reasons lie below the list
    if (how !== "still") flyTo(m.at[0], m.at[1], Math.max(210, m.tall * 5 + 130), () => { wait = performance.now() + 4200; });
  };

  // --- drawing --------------------------------------------------------------------------------------------------------------------------------------
  const beside = stage.querySelector(".spot-panel");
  let view, lens, frame = { eye: [0, 0, 0] }, W = 0, H = 0, last = performance.now(), slow = 0, density = Math.min(devicePixelRatio || 1, 1.75);
  const flakes = Array.from({ length: winter && !calm() ? 1100 : 0 }, () => [Math.random(), Math.random(), Math.random(), 0.6 + Math.random()]);
  const light = (p, time) => {
    gl.useProgram(p.p);
    gl.uniformMatrix4fv(p.u.uView, false, view);
    gl.uniform3fv(p.u.uSun, unit(now.sun)); gl.uniform3fv(p.u.uSunColour, now.colour); gl.uniform3fv(p.u.uSky, now.sky); gl.uniform3fv(p.u.uFog, now.fog); gl.uniform3fv(p.u.uEye, frame.eye);
    gl.uniform1f(p.u.uNight, now.night); gl.uniform1f(p.u.uFar, frame.reach); gl.uniform1f(p.u.uTime, time); gl.uniform1f(p.u.uSnow, winter * (1 - shown));
    if (air && p.u.uAirOn) air.tell(p.u, shown);
    if (p.u.uHeatBox) gl.uniform4f(p.u.uHeatBox, -2560, 2560, 5120, heatMap && p !== TREE ? 1 : 0);
  };
  let over = false, seenNow = true;
  const watch = new IntersectionObserver(([e]) => { seenNow = e.isIntersecting; });
  watch.observe(stage);
  const draw = (t) => {
    if (over) return;
    requestAnimationFrame(draw);
    if (document.hidden || !seenNow || !canvas.clientHeight) { last = t; return; }
    const dt = Math.min(0.05, (t - last) / 1000), time = t / 1000;
    slow = mix(slow, t - last, 0.05);
    last = t;
    if (slow > 30 && density > 0.8 && t > 6000) { density *= 0.85; slow = 16; W = 0; } // a weak graphics card gets fewer pixels, not fewer frames
    const w = canvas.clientWidth, h = canvas.clientHeight, aside = beside && w > 760 ? beside.offsetWidth / w : 0, above = beside && w <= 760 ? beside.offsetHeight / h : 0; // what is looked at stands in the middle of the free part
    if (w !== W || h !== H) { W = w; H = h; canvas.width = w * density; canvas.height = h * density; }
    drift(1 - Math.exp(-dt * 2.2));

    if (flight) {
      flight.t = Math.min(1, flight.t + dt / flight.time);
      const s = flight.t < 0.5 ? 4 * flight.t ** 3 : 1 - (-2 * flight.t + 2) ** 3 / 2, up = Math.sin(s * Math.PI);
      eye.x = mix(flight.from.x, flight.to.x, s); eye.y = mix(flight.from.y, flight.to.y, s);
      eye.far = mix(flight.from.far, flight.to.far, s) + up * flight.high;
      eye.yaw = mix(flight.from.yaw, level ? flight.from.yaw + short(Math.PI / 2 - flight.from.yaw) : flight.yaw, Math.min(1, s * 1.6)); eye.pitch = level ? mix(flight.from.pitch, 1.56, s) : mix(flight.from.pitch, 0.5, s) + up * 0.12;
      if (flight.t === 1) { const { after } = flight; Object.assign(goal, eye); flight = null; plane.on = false; touched = t; after?.(); }
    } else {
      const k = 1 - Math.exp(-dt * 7);
      for (const key of ["x", "y", "far", "yaw", "pitch"]) eye[key] = mix(eye[key], goal[key], k);
      if (!calm() && !level && t - touched > 1500) goal.yaw += dt * 0.07; // rests, but never stands still
      if (touring && wait && t > wait) { wait = 0; const next = pick + 1; if (next < stops.length) show(next); else endTour(); }
    }

    tele = calm() ? (level ? 12 : 1) : mix(tele, level ? 12 : 1, 1 - Math.exp(-dt * 4));
    shown = Math.abs(shown - (photo ? 1 : 0)) < 0.004 || calm() ? (photo ? 1 : 0) : mix(shown, photo ? 1 : 0, 1 - Math.exp(-dt * 3));
    if (air && shown) {
      const cx = Math.cos(eye.yaw), cy = Math.sin(eye.yaw), back = eye.far * Math.cos(eye.pitch), across = lens ? lens[0] : 1;
      air.update(eye.x, eye.y, eye.far, Boolean(flight), t, (x, y, r) => { const vx = x - eye.x + cx * back, vy = y - eye.y + cy * back, ahead = vx * cx + vy * cy; return tele > 1.5 || (ahead > -r && Math.abs(vy * cx - vx * cy) < Math.max(0, ahead) * across + r * 1.3); });
    }
    const reach = Math.max(1500, Math.min(3400, eye.far * 2.6)), long = eye.far * tele, back = long * Math.cos(eye.pitch);
    const target = [eye.x, eye.y, Math.min(24, eye.far * 0.05)], from = [eye.x - Math.cos(eye.yaw) * back, eye.y - Math.sin(eye.yaw) * back, target[2] + long * Math.sin(eye.pitch)];
    need(eye.x + Math.cos(eye.yaw) * reach * 0.2, eye.y + Math.sin(eye.yaw) * reach * 0.2, calm() ? 1500 : Math.min(2300, reach * 0.72));
    const f = unit(sub(target, from)), r = unit(cross(f, [0, 0, 1])), u = cross(r, f), a = tele / Math.tan(0.42), near = tele > 1.5 ? long * 0.5 : 2, end = tele > 1.5 ? long * 2 : 9000;
    const camera = new Float32Array([r[0], u[0], -f[0], 0, r[1], u[1], -f[1], 0, r[2], u[2], -f[2], 0, -dot(r, from), -dot(u, from), dot(f, from), 1]);
    view = mul(new Float32Array([a / (w / h), 0, 0, 0, 0, a, 0, 0, 0, 0, (end + near) / (near - end), -1, 0, 0, (2 * end * near) / (near - end), 0].map((v, i) => (i === 8 ? -aside : i === 9 ? -above : v))), camera);
    lens = [w / h / a, 1 / a];
    frame = { eye: from, reach: (reach * 1.5 + eye.far) * (tele > 1.5 ? 99 : 1), f, r, u, aside, above };

    gl.viewport(0, 0, canvas.width, canvas.height);
    gl.disable(gl.DEPTH_TEST); gl.disable(gl.BLEND);
    light(HEAVEN, time);
    gl.uniform3fv(HEAVEN.u.uRight, r); gl.uniform3fv(HEAVEN.u.uUp, u); gl.uniform3fv(HEAVEN.u.uAhead, f); gl.uniform3fv(HEAVEN.u.uHigh, now.high); gl.uniform2fv(HEAVEN.u.uLens, lens); gl.uniform1f(HEAVEN.u.uAside, aside); gl.uniform1f(HEAVEN.u.uAbove, above);
    gl.bindVertexArray(empty); gl.drawArrays(gl.TRIANGLES, 0, 3);

    light(FLAT, time);
    const wide = new Float32Array(view); // the plain ground reaches to the horizon
    for (let i = 0; i < 8; i++) wide[i] *= 9000;
    for (let i = 0; i < 4; i++) wide[12 + i] = view[i] * eye.x + view[4 + i] * eye.y + view[12 + i];
    gl.uniform2f(FLAT.u.uMove, 0, 0); gl.uniform3f(FLAT.u.uWorld, 9000, eye.x, eye.y);
    gl.uniformMatrix4fv(FLAT.u.uView, false, wide);
    gl.uniform3fv(FLAT.u.uEye, [(from[0] - eye.x) / 9000, (from[1] - eye.y) / 9000, from[2] / 9000]); gl.uniform1f(FLAT.u.uFar, frame.reach / 9000);
    gl.bindVertexArray(ground.a); gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
    gl.uniformMatrix4fv(FLAT.u.uView, false, view); gl.uniform3fv(FLAT.u.uEye, from); gl.uniform1f(FLAT.u.uFar, frame.reach); gl.uniform3f(FLAT.u.uWorld, 1, 0, 0);
    const seen = [...squares.values()].filter((s) => {
      if (!s.born) return false;
      const mx = s.move[0] + SIDE / 2 - from[0], my = s.move[1] - SIDE / 2 - from[1], d = Math.hypot(mx, my);
      return tele > 1.5 || d < frame.reach + SIDE && (d < SIDE * 1.5 || (mx * Math.cos(eye.yaw) + my * Math.sin(eye.yaw)) / d > 0.2);
    });
    if (shown < 1 || !air.whole) for (const s of seen) { gl.uniform2fv(FLAT.u.uMove, s.move); gl.bindVertexArray(s.flat.a); gl.drawElements(gl.TRIANGLES, s.flat.n, gl.UNSIGNED_INT, 0); }

    gl.enable(gl.DEPTH_TEST); gl.clear(gl.DEPTH_BUFFER_BIT);
    const grown = (s) => { const g = calm() ? 1 : Math.min(1, (t - s.born) / 900); return 1 - (1 - g) ** 3; }; // a new square grows out of the ground
    // Shadows: every house once more, laid flat on the ground away from the sun. The stencil sees to it that no spot gets dark twice.
    const s3 = unit(now.sun), fall = Math.min(1.7, Math.hypot(s3[0], s3[1]) / Math.max(s3[2], 0.05)), dir = Math.hypot(s3[0], s3[1]);
    light(SHADE, time); gl.uniform3f(SHADE.u.uFall, (s3[0] / dir) * fall, (s3[1] / dir) * fall, 0); gl.uniform1f(SHADE.u.uDark, mix(0.34, 0.42, now.night) * (1 - 0.6 * shown)); // the photo brings shadows of its own
    gl.enable(gl.BLEND); gl.blendFunc(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA); gl.disable(gl.DEPTH_TEST);
    gl.clear(gl.STENCIL_BUFFER_BIT); gl.enable(gl.STENCIL_TEST); gl.stencilFunc(gl.EQUAL, 0, 255); gl.stencilOp(gl.KEEP, gl.KEEP, gl.INCR);
    for (const s of seen) { gl.uniform2fv(SHADE.u.uMove, s.move); gl.uniform1f(SHADE.u.uGrow, grown(s)); gl.bindVertexArray(s.house.a); gl.drawElements(gl.TRIANGLES, s.house.n, gl.UNSIGNED_INT, 0); }
    gl.disable(gl.STENCIL_TEST); gl.disable(gl.BLEND); gl.enable(gl.DEPTH_TEST); gl.depthFunc(gl.LESS); gl.clear(gl.DEPTH_BUFFER_BIT);
    light(HOUSE, time); gl.uniform1f(HOUSE.u.uPick, pick); gl.uniform1f(HOUSE.u.uFlat, tele > 6 && shown > 0.9 ? 1 : 0);
    for (const s of seen) { gl.uniform2fv(HOUSE.u.uMove, s.move); gl.uniform1f(HOUSE.u.uGrow, grown(s)); gl.bindVertexArray(s.house.a); gl.drawElements(gl.TRIANGLES, s.house.n, gl.UNSIGNED_INT, 0); }
    light(TREE, time); gl.uniform3fv(TREE.u.uLeaf, LEAF);
    if (shown < 0.5) for (const s of seen) if (s.trees) { gl.uniform2fv(TREE.u.uMove, s.move); gl.uniform1f(TREE.u.uGrow, grown(s)); gl.bindVertexArray(s.tree.a); gl.drawArraysInstanced(gl.TRIANGLES, 0, crown.length / 4, s.trees); }

    if (plane.on && flight) { // it flies ahead of the camera
      const s = Math.min(1, flight.t * 1.04 + 0.05), e = s < 0.5 ? 4 * s ** 3 : 1 - (-2 * s + 2) ** 3 / 2;
      const px = mix(flight.from.x, flight.to.x, e), py = mix(flight.from.y, flight.to.y, e), pz = 58 + Math.sin(e * Math.PI) * Math.min(420, flight.high * 0.5), size = Math.max(1, eye.far / 190), head = Math.atan2(flight.to.y - flight.from.y, flight.to.x - flight.from.x), tilt = Math.sin(time * 1.7) * 0.18;
      const c = Math.cos(head) * size, q = Math.sin(head) * size, ct = Math.cos(tilt), st = Math.sin(tilt);
      light(PLANE, time);
      gl.uniformMatrix4fv(PLANE.u.uModel, false, new Float32Array([c, q, 0, 0, -q * ct, c * ct, st * size, 0, q * st, -c * st, ct * size, 0, px, py, pz, 1]));
      gl.bindVertexArray(planeShape.a); gl.drawArrays(gl.TRIANGLES, 0, hull.length / 4);
    }

    // lights: cars, beams over the matches, the round of visits, snow
    const points = [], sheets = [], put = (list, x, y, z, s, red, green, blue, alpha) => list.push(x, y, z, s, red, green, blue, alpha);
    if (eye.far < 1500 && shown < 0.5) for (const s of seen) for (const car of s.cars) {
      if (!calm()) car.s += car.v * dt * car.way;
      if (car.s > car.long) car.s = 0; else if (car.s < 0) car.s = car.long;
      let rest = car.s;
      for (let i = 0; i + 3 < car.line.length; i += 2) {
        const ax = car.line[i], ay = car.line[i + 1], bx = car.line[i + 2], by = car.line[i + 3], d = Math.hypot(bx - ax, by - ay);
        if (rest > d) { rest -= d; continue; }
        const dx = (bx - ax) / d, dy = (by - ay) / d, side = car.wide * 0.22 * car.way, x = ax + dx * rest + dy * side + s.move[0], y = ay + dy * rest - dx * side + s.move[1];
        const front = (dx * f[0] + dy * f[1]) * car.way < 0;
        put(points, x, y, 1.4, 3.4, ...(front ? [1, 0.93, 0.72] : [1, 0.2, 0.13]), 0.22 + 0.7 * now.night);
        break;
      }
    }
    for (const m of stops) {
      if (m.gone) continue;
      const on = m.i === pick, [x, y] = m.at, size = (on ? 2.1 : 1.6) * Math.max(1, eye.far / 600), top = m.tall + (on ? 190 : 110) * Math.max(1, eye.far / 700), c = on ? [1, 0.78, 0.3] : [0.42, 0.62, 1], strong = (0.28 + 0.42 * now.night) * (on ? 1.1 : 0.7);
      const corner = [[-1, m.tall, strong], [1, m.tall, strong], [-1, top, 0], [-1, top, 0], [1, m.tall, strong], [1, top, 0]];
      for (const [k, z, alpha] of corner) put(sheets, x + r[0] * size * k, y + r[1] * size * k, z, 1, ...c, alpha);
    }
    for (const m of rivals) { // competitors: small red lights
      const [x, y] = m.at, high = 24 + 16 * Math.max(1, eye.far / 700), size = 1.1 * Math.max(1, eye.far / 600);
      if (Math.hypot(x - from[0], y - from[1]) > frame.reach) continue;
      for (const [k, z, alpha] of [[-1, 8, 0.75], [1, 8, 0.75], [-1, high, 0.3], [-1, high, 0.3], [1, 8, 0.75], [1, high, 0.3]]) put(sheets, x + r[0] * size * k, y + r[1] * size * k, z, 1, 1, 0.16, 0.2, alpha);
      put(points, x, y, high, 7 * Math.max(1, eye.far / 800), 1, 0.25, 0.25, 0.95);
    }
    if (touring) for (let i = 0; i + 1 < stops.length; i++) {
      const p = stops[i], n = stops[i + 1], d = Math.hypot(n.at[0] - p.at[0], n.at[1] - p.at[1]), high = Math.min(260, d * 0.22), many = Math.min(90, Math.ceil(d / 14));
      for (let k = 0; k <= many; k++) { const s = k / many, run = (s * many - time * 9) % 9; put(points, mix(p.at[0], n.at[0], s), mix(p.at[1], n.at[1], s), mix(p.tall, n.tall, s) + Math.sin(s * Math.PI) * high + 6, 3.2 * Math.max(1, eye.far / 500), 1, 0.8, 0.42, i === pick ? 0.95 : 0.25 + (Math.abs(run) < 1.5 ? 0.5 : 0)); }
    }
    if (tele < 1.5 && shown < 0.5) for (const s of flakes) { const L = 260, g = (v, o) => ((((v * L - o) % L) + L) % L) + o - L / 2; put(points, g(s[0] + time * 0.008 * s[3], from[0]), g(s[1], from[1]), g(s[2] - time * 0.02 * s[3], from[2]), 0.42 * s[3], 1, 1, 1, 0.75); }
    gl.enable(gl.BLEND); gl.blendFunc(gl.ONE, now.night > 0.4 ? gl.ONE : gl.ONE_MINUS_SRC_ALPHA); gl.depthMask(false);
    gl.useProgram(GLOW.p); gl.uniformMatrix4fv(GLOW.u.uView, false, view); gl.uniform1f(GLOW.u.uPixel, canvas.height * a * 0.5);
    gl.bindVertexArray(glowShape.a); gl.bindBuffer(gl.ARRAY_BUFFER, glowBuffer);
    for (const [list, kind, round] of [[sheets, gl.TRIANGLES, 0], [points, gl.POINTS, 1]]) if (list.length) { gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(list), gl.STREAM_DRAW); gl.uniform1f(GLOW.u.uRound, round); gl.drawArrays(kind, 0, list.length / 8); }
    gl.depthMask(true);
    label();
    streets(t);
  };

  // --- signs above the matches ------------------------------------------------------------------------------------------------------------------------
  const signs = stage.querySelector(".city-signs");
  const hang = (m) => {
    m.sign = Object.assign(document.createElement("button"), { type: "button", className: "city-sign" });
    m.sign.append(Object.assign(document.createElement("b"), { textContent: m.rank }), Object.assign(document.createElement("span"), { textContent: m.name }));
    m.sign.addEventListener("click", () => { touring = false; stage.classList.remove("touring"); show(m.i); });
    signs.append(m.sign);
  };
  stops.forEach(hang);
  const label = () => {
    const taken = [];
    const order = [...stops].sort((a, b) => (b.i === pick) - (a.i === pick) || a.rank - b.rank);
    for (const m of order) {
      const z = m.tall + 7, v = view, x = m.at[0], y = m.at[1], q = v[3] * x + v[7] * y + v[11] * z + v[15];
      const sx = ((v[0] * x + v[4] * y + v[8] * z + v[12]) / q * 0.5 + 0.5) * W, sy = (0.5 - ((v[1] * x + v[5] * y + v[9] * z + v[13]) / q) * 0.5) * H;
      const off = m.gone || q < 0 || sx < -60 || sx > W + 60 || sy < 0 || sy > H + 20 || q > frame.reach;
      const tight = !off && taken.some(([a, b]) => Math.abs(a - sx) < 150 && Math.abs(b - sy) < 34);
      m.sign.style.visibility = off ? "hidden" : "";
      if (off) continue;
      m.sign.classList.toggle("small", tight || (m.i !== pick && q / tele > 1500));
      m.sign.classList.toggle("on", m.i === pick);
      m.sign.style.transform = `translate(-50%, -100%) translate(${sx.toFixed(1)}px, ${sy.toFixed(1)}px)`;
      m.sign.style.zIndex = m.i === pick ? 9999 : Math.round(9000 - q);
      if (!tight) taken.push([sx, sy]);
    }
  };

  // --- names on the ground: streets along their line, landmarks, and house numbers from close by ------------------------------------------------------
  const plate = (kind) => { const n = Object.assign(document.createElement("span"), { className: `city-street ${kind}` }); n.hidden = true; signs.prepend(n); return n; };
  const plates = { street: [], sight: [], number: [] };
  let named = 0;
  const streets = (t) => {
    if (t - named < 33) return;
    named = t;
    const v = view, taken = [], used = { street: 0, sight: 0, number: 0 }, known = new Set();
    const at = (x, y, z = 1.5) => { const q = v[3] * x + v[7] * y + v[11] * z + v[15]; return [((v[0] * x + v[4] * y + v[8] * z + v[12]) / q * 0.5 + 0.5) * W, (0.5 - ((v[1] * x + v[5] * y + v[9] * z + v[13]) / q) * 0.5) * H, q]; };
    const write = (kind, most, name, x, y, z, along) => {
      if (used[kind] >= most || (kind !== "number" && known.has(name))) return;
      const [sx, sy, q] = at(x, y, z);
      if (q < 30 || sx < 20 || sx > W - 20 || sy < 50 || sy > H - 14 || (data.part && sx < W * 0.5)) return; // on the start page the headline stands on the left
      let turn = 0;
      if (along !== undefined) { const [tx, ty] = at(x + Math.cos(along) * 9, y + Math.sin(along) * 9, z); turn = Math.atan2(ty - sy, tx - sx); if (Math.abs(turn) > Math.PI / 2) turn -= Math.sign(turn) * Math.PI; }
      const half = name.length * (kind === "number" ? 3 : 3.5), many = Math.max(1, Math.round(half / 9)), c = Math.cos(turn), s = Math.sin(turn), mine = [];
      for (let i = -many; i <= many; i++) mine.push([sx + (c * half * i) / many, sy + (s * half * i) / many]); // the room the word needs, as a row of points
      const room = kind === "number" ? 13 : 19;
      if (mine.some(([a, b]) => taken.some(([d, e]) => Math.abs(a - d) < room && Math.abs(b - e) < room))) return;
      taken.push(...mine);
      known.add(name);
      const n = (plates[kind][used[kind]] ||= plate(kind));
      used[kind]++;
      n.hidden = false;
      if (n.textContent !== name) n.textContent = name;
      n.style.transform = `translate(-50%, -50%) translate(${sx.toFixed(1)}px, ${sy.toFixed(1)}px) rotate(${turn.toFixed(3)}rad)`;
    };
    for (const m of stops) if (m.sign?.style.visibility !== "hidden" && !m.gone) { const [sx, sy] = at(m.at[0], m.at[1], m.tall + 7), wide = m.sign.offsetWidth / 2; for (let x = -wide; x <= wide; x += 16) taken.push([sx + x, sy - 16]); } // the matches come first
    const list = (what, within) => [...squares.values()].flatMap((s) => (s[what] || []).map((p) => { const X = p[1] + s.move[0], Y = p[2] + s.move[1]; return [Math.hypot(X - eye.x, Y - eye.y), X, Y, p]; })).filter((x) => x[0] < within);
    const wide = eye.far * (level ? 0.9 : 1.2);
    if (eye.far < 1900) for (const [, x, y, p] of list("sights", wide).sort((a, b) => a[0] - b[0])) write("sight", level ? 16 : 6, p[0], x, y, 12);
    if (eye.far < (level ? 1900 : 950)) for (const [, x, y, p] of list("names", level ? wide : 620).sort((a, b) => a[0] - a[3][3] * (level ? 40 : 9) - (b[0] - b[3][3] * (level ? 40 : 9)))) write("street", level ? 60 : 18, p[0], x, y, 1.5, p[4]);
    if (level && eye.far < 420) for (const [, x, y, p] of list("numbers", wide).sort((a, b) => a[0] - b[0])) write("number", 90, p[0], x, y, 1.5);
    for (const kind in plates) for (let i = used[kind]; i < plates[kind].length; i++) plates[kind][i].hidden = true;
  };

  // --- hands and keys ----------------------------------------------------------------------------------------------------------------------------------
  const down = new Map();
  const mine = () => { if (flight) { Object.assign(goal, eye); flight = null; plane.on = false; } touched = performance.now(); wait = touring ? performance.now() + 9000 : 0; };
  canvas.addEventListener("contextmenu", (e) => e.preventDefault());
  canvas.addEventListener("pointerdown", (e) => { canvas.setPointerCapture(e.pointerId); down.set(e.pointerId, [e.clientX, e.clientY]); mine(); canvas.focus({ preventScroll: true }); });
  canvas.addEventListener("pointermove", (e) => {
    const old = down.get(e.pointerId);
    if (!old) return;
    const dx = e.clientX - old[0], dy = e.clientY - old[1];
    if (down.size === 1) {
      if (e.buttons === 2 || e.ctrlKey || e.shiftKey) { goal.yaw -= dx * 0.006; goal.pitch = Math.max(0.14, Math.min(1.45, goal.pitch + dy * 0.005)); } else {
        const k = (goal.far * 1.05) / H, c = Math.cos(eye.yaw), s = Math.sin(eye.yaw), up = dy * k * (1 / Math.max(0.35, Math.sin(eye.pitch))); // the ground sticks to the finger
        goal.x += c * up - -s * -dx * k; goal.y += s * up + c * dx * k;
      }
    } else { // two fingers: closer, further, round
      const other = [...down].find(([id]) => id !== e.pointerId)[1];
      const before = Math.hypot(old[0] - other[0], old[1] - other[1]), after = Math.hypot(e.clientX - other[0], e.clientY - other[1]);
      goal.far = Math.max(90, Math.min(3600, goal.far * (before / Math.max(after, 1))));
      goal.yaw += short(Math.atan2(e.clientY - other[1], e.clientX - other[0]) - Math.atan2(old[1] - other[1], old[0] - other[0]));
    }
    down.set(e.pointerId, [e.clientX, e.clientY]);
    touched = performance.now();
  });
  for (const end of ["pointerup", "pointercancel"]) canvas.addEventListener(end, (e) => { down.delete(e.pointerId); touched = performance.now(); });
  canvas.addEventListener("wheel", (e) => { if (part && !e.ctrlKey) return; e.preventDefault(); // a wheel over a part of a page belongs to the page
    mine(); goal.far = Math.max(90, Math.min(3600, goal.far * Math.exp(Math.max(-90, Math.min(90, e.deltaY)) * 0.0022))); }, { passive: false });
  canvas.addEventListener("keydown", (e) => {
    const step = goal.far * 0.14, c = Math.cos(goal.yaw), s = Math.sin(goal.yaw);
    const act = { ArrowUp: () => { goal.x += c * step; goal.y += s * step; }, ArrowDown: () => { goal.x -= c * step; goal.y -= s * step; }, ArrowLeft: () => { goal.x -= s * step; goal.y += c * step; }, ArrowRight: () => { goal.x += s * step; goal.y -= c * step; },
      "+": () => { goal.far = Math.max(90, goal.far * 0.8); }, "-": () => { goal.far = Math.min(3600, goal.far * 1.25); }, q: () => { goal.yaw += 0.25; }, e: () => { goal.yaw -= 0.25; } }[e.key];
    if (act) { e.preventDefault(); mine(); act(); }
  });

  // --- the card below: who this is, and what comes next --------------------------------------------------------------------------------------------------
  const panel = stage.querySelector(".city-card");
  const card = (m) => {
    if (!panel) return;
    panel.querySelector("[data-rank]").textContent = m.rank;
    panel.querySelector("strong").textContent = m.name;
    panel.querySelector("[data-sub]").textContent = [m.sub, m.why].filter(Boolean).join(". ");
    const link = panel.querySelector("a"), wish = panel.querySelector("[data-wish]"), door = panel.querySelector("[data-street]");
    if (link) link.href = m.href;
    if (door) door.href = door.dataset.street + m.id;
    if (wish) wish.value = wish.dataset.wish.replace("{near}", m.name && !/ \d$/.test(m.name) ? (document.documentElement.lang === "de" ? `, am liebsten nahe ${m.name}` : `, ideally near ${m.name}`) : "");
    panel.querySelector("[data-count]").textContent = m.i < stops.length ? `${m.i + 1}/${stops.length}` : "";
    stage.querySelectorAll("[data-show]").forEach((b) => b.setAttribute("aria-pressed", +b.dataset.show === m.i));
  };
  const endTour = () => { touring = false; stage.classList.remove("touring"); overview(); };
  const overview = () => { // so far away that every match fits into the picture
    const all = stops.filter((m) => !m.gone);
    if (!all.length) return;
    const xs = all.map((m) => m.at[0]), ys = all.map((m) => m.at[1]), wide = Math.max(Math.max(...xs) - Math.min(...xs), Math.max(...ys) - Math.min(...ys), 300);
    flyTo((Math.max(...xs) + Math.min(...xs)) / 2, (Math.max(...ys) + Math.min(...ys)) / 2, Math.min(3000, wide * 1.35));
  };
  stage.addEventListener("click", (e) => {
    const act = e.target.closest("[data-act]")?.dataset.act;
    if (act === "next" || act === "back") { touring = false; stage.classList.remove("touring"); show((pick + (act === "next" ? 1 : stops.length - 1)) % stops.length); }
    if (act === "tour") { touring = !touring; stage.classList.toggle("touring", touring); if (touring) show(0); else wait = 0; }
    if (act === "level") flat();
    if (act === "photo") { picture(); try { localStorage.setItem("reachpilot-photo", photo ? "on" : "off"); } catch { /* then only for this page */ } }
    if (act === "all") { touring = false; stage.classList.remove("touring"); overview(); }
  });
  stage.querySelectorAll("[data-show]").forEach((b) => b.addEventListener("click", () => show(+b.dataset.show)));

  // A click on any house of the coloured town: what do the numbers say about it?
  if (data.ask) {
    let from = null;
    canvas.addEventListener("pointerdown", (e) => { from = [e.clientX, e.clientY]; });
    canvas.addEventListener("pointerup", async (e) => {
      if (!from || Math.hypot(e.clientX - from[0], e.clientY - from[1]) > 5 || e.button) return;
      const b = canvas.getBoundingClientRect(), sx = ((e.clientX - b.left) / b.width) * 2 - 1, sy = 1 - ((e.clientY - b.top) / b.height) * 2;
      const d = frame.f.map((v, i) => v + frame.r[i] * (sx - frame.aside) * lens[0] + frame.u[i] * (sy - frame.above) * lens[1]);
      if (d[2] > -0.02) return;
      const k = (frame.eye[2] - 8) / -d[2], x = frame.eye[0] + d[0] * k, y = frame.eye[1] + d[1] * k;
      const lon = ((home[0] + x / SIDE) / N) * 360 - 180, lat = (Math.atan(Math.sinh(Math.PI * (1 - (2 * (home[1] - y / SIDE)) / N))) * 180) / Math.PI;
      try {
        const m = await api("GET", `${data.ask}${encodeURIComponent(data.place)}&lat=${lat.toFixed(6)}&lon=${lon.toFixed(6)}&lang=${document.documentElement.lang}`);
        const own = { ...m, rank: "?", i: data.matches.length, at: spot(m.point), tall: 14, sign: stops[data.matches.length]?.sign };
        if (!own.sign) hang(own);
        own.sign.querySelector("span").textContent = m.name;
        stops[own.i] = own;
        show(own.i);
      } catch (err) { toast(err.message, true); }
    });
  }
  const hour = stage.querySelector("input[type=range]");
  if (hour) hour.value = window.daylight?.() ?? { night: 0.02, dawn: 0.18, day: 0.5, dusk: 0.82 }[document.documentElement.dataset.time];
  addEventListener("daylight", () => { if (hour) hour.value = window.daylight() ?? { night: 0.02, dawn: 0.18, day: 0.5, dusk: 0.82 }[document.documentElement.dataset.time]; });
  hour?.addEventListener("input", () => window.daylight(+hour.value));
  const only = (ids) => { for (const m of stops) m.gone = Boolean(ids && !ids.has(String(m.id))); };
  const rank = (id, n) => { const m = stops.find((x) => String(x.id) === String(id)); if (m) { m.rank = n; m.sign.firstChild.textContent = n; } };
  const find = (id) => stops.findIndex((x) => String(x.id) === String(id));
  const stop = () => { over = true; air?.stop(); watch.disconnect(); workers.forEach((w) => w.terminate()); gl.getExtension("WEBGL_lose_context")?.loseContext(); };
  const nearer = (by) => { mine(); goal.far = Math.max(90, Math.min(3600, goal.far * by)); };
  const flat = (on = !level) => {
    level = on;
    stage.classList.toggle("level", level);
    stage.querySelectorAll('[data-act="level"]').forEach((b) => b.setAttribute("aria-pressed", level));
    mine();
    Object.assign(goal, level ? { yaw: eye.yaw + short(Math.PI / 2 - eye.yaw), pitch: 1.56, far: Math.min(Math.max(goal.far, 300), 900) } : { pitch: 0.5 });
    if (calm()) Object.assign(eye, goal);
    return level;
  };
  const picture = (on = !photo) => {
    photo = on && Boolean(air);
    stage.classList.toggle("photo", photo);
    stage.querySelectorAll('[data-act="photo"]').forEach((b) => b.setAttribute("aria-pressed", photo));
    if (credit) credit.hidden = !photo;
    return photo;
  };
  picture(photo);
  const city = { show, overview, flat, picture, only, rank, find, stop, nearer, look: (to) => { mine(); Object.assign(goal, to); }, tour: (on) => { if (on !== touring) stage.querySelector('[data-act="tour"]').click(); }, stops, get pick() { return pick; }, get state() { return { squares: squares.size, ready: [...squares.values()].filter((s) => s.born).length, density, slow, touring, eye, air: air?.state }; } };
  const asked = new URLSearchParams(location.search).get("at");
  if (data.far) { eye.x = eye.y = goal.x = goal.y = 0; goal.far = data.far; } else show(data.first ?? Math.max(0, find(asked)), "still");
  requestAnimationFrame(draw);
  return city;
};

const whole = document.getElementById("city");
if (whole) window.city = openCity(whole, JSON.parse(document.getElementById("city-data").textContent));
