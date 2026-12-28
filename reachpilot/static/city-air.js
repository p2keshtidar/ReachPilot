// Aerial photos for the town of city.js: three carpets, fine, medium and coarse, that lie around the place one looks at. Each is made of four by four
// squares of the map in one texture, three by three of them in use. A square that is left behind makes room for the next one in the same direction.
export const LEVELS = [17, 15, 13], SLOTS = 4;

/** What a shader needs to read the photos: air(p) is the colour of a place in the world, and in .a how much of it has been loaded. */
export const READ = `uniform sampler2D uAir0, uAir1, uAir2, uGot0, uGot1, uGot2; uniform vec2 uAirHome, uAirAt0, uAirAt1, uAirAt2; uniform float uAirSide, uAirOn, uAirGain;
  vec4 carpet(sampler2D photo, sampler2D got, vec2 n, vec2 at){
    vec4 c = texture(photo, n / ${SLOTS}.);
    vec2 t = floor(n), edge = min(n - at + 1., at + 2. - n);
    float there = texelFetch(got, ivec2(mod(t, ${SLOTS}.)), 0).r * smoothstep(0., .3, min(edge.x, edge.y)); // no hard line between fine and coarse
    return vec4(c.rgb, there * c.a);
  }
  vec4 air(vec2 p){
    if (uAirOn < .001) return vec4(0.);
    vec2 q = vec2(p.x, -p.y) / uAirSide + uAirHome;
    vec4 a = carpet(uAir2, uGot2, q * .5, uAirAt2), b = carpet(uAir1, uGot1, q * 2., uAirAt1), c = carpet(uAir0, uGot0, q * 8., uAirAt0);
    vec3 o = mix(mix(a.rgb, b.rgb, b.a), c.rgb, c.a);
    o = clamp(mix(vec3(dot(o, vec3(.3, .59, .11))), o, 1.12) * uAirGain, 0., 1.);
    return vec4(o, (1. - (1. - a.a) * (1. - b.a) * (1. - c.a)) * uAirOn);
  }`;

export const openAir = (gl, { url, home, side, changed }) => {
  const PX = innerWidth > 760 && (navigator.deviceMemory || 8) >= 4 ? 768 : 384, SIZE = PX * SLOTS, base = home.map((v) => Math.floor(v / (2 * SLOTS)) * 2 * SLOTS);
  const sharp = gl.getExtension("EXT_texture_filter_anisotropic"), offices = new Set(), probe = new OffscreenCanvas(64, 64).getContext("2d", { willReadFrequently: true });
  const carpets = LEVELS.map((level, i) => {
    const photo = gl.createTexture(), got = gl.createTexture();
    gl.activeTexture(gl.TEXTURE1 + i); gl.bindTexture(gl.TEXTURE_2D, photo);
    gl.texStorage2D(gl.TEXTURE_2D, Math.floor(Math.log2(SIZE)) + 1, gl.RGBA8, SIZE, SIZE);
    for (const [k, v] of [[gl.TEXTURE_MIN_FILTER, gl.LINEAR_MIPMAP_LINEAR], [gl.TEXTURE_MAG_FILTER, gl.LINEAR], [gl.TEXTURE_WRAP_S, gl.REPEAT], [gl.TEXTURE_WRAP_T, gl.REPEAT]]) gl.texParameteri(gl.TEXTURE_2D, k, v);
    if (sharp) gl.texParameterf(gl.TEXTURE_2D, sharp.TEXTURE_MAX_ANISOTROPY_EXT, Math.min(8, gl.getParameter(sharp.MAX_TEXTURE_MAX_ANISOTROPY_EXT)));
    gl.activeTexture(gl.TEXTURE4 + i); gl.bindTexture(gl.TEXTURE_2D, got);
    gl.pixelStorei(gl.UNPACK_ALIGNMENT, 1);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.R8, SLOTS, SLOTS, 0, gl.RED, gl.UNSIGNED_BYTE, new Uint8Array(SLOTS * SLOTS));
    for (const k of [gl.TEXTURE_MIN_FILTER, gl.TEXTURE_MAG_FILTER]) gl.texParameteri(gl.TEXTURE_2D, k, gl.NEAREST);
    return { level, scale: 2 ** (level - 14), photo, got, slots: new Map(), at: [0, 0], fresh: false, shown: new Uint8Array(SLOTS * SLOTS) };
  });
  gl.activeTexture(gl.TEXTURE0);

  let busy = 0, asked = 0, light = 0, seen = 0, over = false;
  const load = async (level, x, y, n) => {
    const r = await fetch(`${url.replace("{z}", level).replace("{x}", x).replace("{y}", y)}?n=${n}`);
    if (r.status === 404) return null; // nobody has photographed this place
    if (!r.ok) throw new Error(r.status);
    const office = r.headers.get("X-Office");
    if (!offices.has(office)) { offices.add(office); changed?.([...offices]); }
    const blob = await r.blob(), fit = { resizeWidth: PX, resizeHeight: PX, resizeQuality: "high" };
    const picture = (p) => Object.assign(p, { others: +r.headers.get("X-Others") || 0 });
    if (!["at", "ch"].includes(office) || level > 17) return picture(await createImageBitmap(blob, fit));
    const paper = new OffscreenCanvas(1024, 1024), pen = paper.getContext("2d"); // these two give small squares only: four by four of them are as sharp
    await Promise.all(Array.from({ length: 16 }, async (_, i) => {
      const s = await fetch(`${url.replace("{z}", level + 2).replace("{x}", x * 4 + (i % 4)).replace("{y}", y * 4 + (i >> 2))}?n=${n}`);
      if (s.ok) pen.drawImage(await createImageBitmap(await s.blob()), (i % 4) * 256, (i >> 2) * 256, 256, 256);
    }));
    return picture(await createImageBitmap(paper, fit));
  };
  /** How much of a picture is white paper, and how bright the rest is. */
  const look = (picture) => {
    probe.drawImage(picture, 0, 0, 64, 64);
    const { data } = probe.getImageData(0, 0, 64, 64);
    let white = 0, sum = 0;
    for (let i = 0; i < data.length; i += 4) if (Math.min(data[i], data[i + 1], data[i + 2]) > 250) white++; else sum += data[i] * 0.3 + data[i + 1] * 0.59 + data[i + 2] * 0.11;
    return { white: white / 4096, bright: sum / Math.max(1, 4096 - white) / 255 };
  };
  const square = async (level, x, y) => {
    const first = await load(level, x, y, 0);
    if (!first) return null;
    let { white, bright } = look(first);
    if (white < 0.002 || (!first.others && white < 0.5)) { light += bright; seen++; return first; } // a white roof is no white paper
    // At a border: each office leaves white what lies outside of its state, so the darker of both photos is the right one
    const paper = new OffscreenCanvas(PX, PX), pen = paper.getContext("2d");
    pen.drawImage(first, 0, 0);
    for (let n = 1; n <= first.others && white >= 0.002; n++) {
      const more = await load(level, x, y, n).catch(() => null);
      if (!more) continue;
      pen.globalCompositeOperation = "darken";
      pen.drawImage(more, 0, 0);
      ({ white, bright } = look(paper));
    }
    if (white < 0.3) { light += bright; seen++; }
    if (white >= 0.002) { // abroad, or a gap along the border: there the drawing stays
      const all = pen.getImageData(0, 0, PX, PX), d = all.data;
      for (let i = 0; i < d.length; i += 4) if (Math.min(d[i], d[i + 1], d[i + 2]) > 248) d[i + 3] = 0;
      pen.putImageData(all, 0, 0);
    }
    return white > 0.98 ? null : Object.assign(await createImageBitmap(paper, { premultiplyAlpha: "none" }), { holes: white >= 0.002 });
  };
  const fill = (c, key, x, y) => {
    const mine = { x, y, t: 0 };
    c.slots.set(key, mine);
    busy++;
    square(c.level, x, y).then((picture) => {
      if (!picture || over || c.slots.get(key) !== mine) return;
      gl.activeTexture(gl.TEXTURE1 + carpets.indexOf(c));
      gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL, false);
      gl.texSubImage2D(gl.TEXTURE_2D, 0, (x % SLOTS) * PX, (y % SLOTS) * PX, gl.RGBA, gl.UNSIGNED_BYTE, picture);
      gl.activeTexture(gl.TEXTURE0);
      mine.holes = picture.holes;
      picture.close();
      mine.t = performance.now(); c.fresh = true;
    }).catch(() => { mine.failed = performance.now(); }).finally(() => { busy--; });
  };

  return {
    offices,
    /** Called for every frame: which squares are needed around x, y (metres), seen from 'far' metres away. 'sees' tells what lies in the picture. */
    update(x, y, far, flying, now, sees) {
      const q = [home[0] + x / side, home[1] - y / side];
      for (const c of carpets) c.at = q.map((v) => Math.floor(v * c.scale));
      if (now - asked > 120 && busy < 8) {
        asked = now;
        const wanted = [];
        carpets.forEach((c, i) => {
          if (i === 0 && (far > 1100 || flying)) return;
          for (let dx = -1; dx <= 1; dx++) for (let dy = -1; dy <= 1; dy++) {
            const X = c.at[0] + dx, Y = c.at[1] + dy, key = (Y % SLOTS) * SLOTS + (X % SLOTS), old = c.slots.get(key);
            if (old && old.x === X && old.y === Y && !(old.failed && now - old.failed > 9000)) continue;
            const px = (X + 0.5) / c.scale - q[0], py = (Y + 0.5) / c.scale - q[1], wide = side / c.scale;
            wanted.push([Math.hypot(px, py) * c.scale + (2 - i) * 0.25 + (sees(x + px * side, y - py * side, wide * 0.71) ? 0 : 4), c, key, X, Y]);
          }
        });
        for (const [, c, key, X, Y] of wanted.sort((a, b) => a[0] - b[0]).slice(0, 8 - busy)) fill(c, key, X, Y);
      }
      carpets.forEach((c, i) => {
        let moved = false;
        for (let key = 0; key < SLOTS * SLOTS; key++) {
          const s = c.slots.get(key), v = s?.t ? Math.min(255, Math.round((now - s.t) * 0.7)) : 0;
          if (c.shown[key] !== v) { c.shown[key] = v; moved = true; }
        }
        if (c.fresh) { c.fresh = false; gl.activeTexture(gl.TEXTURE1 + i); gl.generateMipmap(gl.TEXTURE_2D); }
        if (moved) { gl.activeTexture(gl.TEXTURE4 + i); gl.pixelStorei(gl.UNPACK_ALIGNMENT, 1); gl.texSubImage2D(gl.TEXTURE_2D, 0, 0, 0, SLOTS, SLOTS, gl.RED, gl.UNSIGNED_BYTE, c.shown); }
      });
      gl.activeTexture(gl.TEXTURE0);
    },
    /** Tells a program where the photos lie. */
    tell(u, on) {
      gl.uniform1f(u.uAirOn, on);
      for (let i = 0; i < 3; i++) {
        gl.uniform1i(u[`uAir${i}`], 1 + i); gl.uniform1i(u[`uGot${i}`], 4 + i);
        gl.uniform2f(u[`uAirAt${i}`], ...carpets[i].at.map((v, k) => v - base[k] * carpets[i].scale));
      }
      gl.uniform2f(u.uAirHome, home[0] - base[0], home[1] - base[1]); gl.uniform1f(u.uAirSide, side);
      gl.uniform1f(u.uAirGain, seen ? Math.max(0.85, Math.min(1.45, 0.46 / (light / seen))) : 1); // every state has another light
    },
    /** Whether the coarse photo covers everything around, so that nothing of the drawing below it can be seen. */
    get whole() {
      const c = carpets[2];
      for (let dx = -1; dx <= 1; dx++) for (let dy = -1; dy <= 1; dy++) { const X = c.at[0] + dx, Y = c.at[1] + dy, s = c.slots.get((Y % SLOTS) * SLOTS + (X % SLOTS)); if (!s?.t || s.x !== X || s.y !== Y || s.holes || performance.now() - s.t < 400) return false; }
      return true;
    },
    get state() { return { busy, seen, light: light / seen, slots: carpets.map((c) => [...c.slots.values()].filter((s) => s.t).length) }; },
    stop() { over = true; for (const c of carpets) { gl.deleteTexture(c.photo); gl.deleteTexture(c.got); } },
  };
};
