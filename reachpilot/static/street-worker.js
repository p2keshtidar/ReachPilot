// Which way is up in an all-round photo, beside the page. Whoever takes such photos wears the camera on a helmet or a bicycle, and it leans. Walls,
// door frames and lamp posts stand upright, so the planes through the camera and their edges all meet in one line, and that line points to the sky.

/** Softened a little: from a line of single steps nobody could tell how steep it is. */
const soften = (grey, w, h) => {
  const K = [0.0545, 0.2442, 0.4026, 0.2442, 0.0545], a = new Float32Array(w * h), b = new Float32Array(w * h);
  for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) for (let j = -2; j <= 2; j++) a[y * w + x] += K[j + 2] * grey[y * w + ((x + j + w) % w)];
  for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) for (let j = -2; j <= 2; j++) b[y * w + x] += K[j + 2] * a[Math.max(0, Math.min(h - 1, y + j)) * w + x];
  return b;
};
/** 'up' in the frame of the picture (right, ahead, up), and how sure that is from 0 to 1: in a wood not at all, between houses completely. */
const upright = (picture, w, h) => {
  const SECTORS = 36, kept = Array.from({ length: SECTORS }, () => []), unit = (v) => { const l = Math.hypot(...v) || 1; return v.map((c) => c / l); }, grey = soften(picture, w, h);
  for (let y = Math.round(h * 0.18); y < h * 0.56; y++) { // neither the sky nor the lines on the ground
    const low = Math.PI * (0.5 - (y + 0.5) / h), s = Math.sin(low), c = Math.cos(low);
    for (let x = 1; x < w - 1; x++) {
      const i = y * w + x, a = i - w, b = i + w;
      const gx = (2 * (grey[i + 1] - grey[i - 1]) + grey[a + 1] - grey[a - 1] + grey[b + 1] - grey[b - 1]) / c, gy = 2 * (grey[b] - grey[a]) + grey[b + 1] - grey[a + 1] + grey[b - 1] - grey[a - 1];
      const strong = Math.hypot(gx, gy);
      if (strong < 60 || Math.abs(gx) < Math.abs(gy)) continue;
      const turn = ((x + 0.5) / w) * 2 * Math.PI - Math.PI, st = Math.sin(turn), ct = Math.cos(turn), east = gx / strong, north = -gy / strong;
      const n = [east * ct - north * st * s, -east * st - north * ct * s, north * c]; // stands at right angles on the plane of this edge
      if (Math.abs(n[2]) < 0.5) kept[Math.floor((x / w) * SECTORS)].push([...n, Math.min(strong, 400)]);
    }
  }
  const edges = kept.flatMap((list) => list.sort((p, q) => q[3] - p[3]).slice(0, 160)); // as many from every side: one house with many windows is not the street
  if (edges.length < 400) return { up: [0, 0, 1], sure: 0 };
  const fits = (u, wide) => { let sum = 0; for (const [x, y, z, much] of edges) { const off = (x * u[0] + y * u[1] + z * u[2]) / wide; sum += much / (1 + off ** 4); } return sum; };
  let best = [0, 0, 1], most = 0, peak = 0, all = 0, many = 0;
  for (let a = -24; a <= 24; a += 2) for (let b = -24; b <= 24; b += 2) {
    const u = unit([Math.tan((a * Math.PI) / 180), Math.tan((b * Math.PI) / 180), 1]), v = fits(u, 0.03), likely = v * Math.exp(-(a * a + b * b) / 625); // nobody rides on his side
    all += v; many++;
    if (likely > most) { most = likely; peak = v; best = u; }
  }
  const sure = Math.max(0, Math.min(1, (peak / (all / many) - 1.5) * 2)); // how much better than the other directions
  for (let round = 0; round < 12; round++) { // then exactly: the line that lies in as many of the planes as possible
    const wide = Math.max(0.012, 0.03 * 0.8 ** round), m = [0, 0, 0, 0, 0, 0];
    let total = 0;
    for (const [x, y, z, much] of edges) {
      const off = (x * best[0] + y * best[1] + z * best[2]) / wide, k = much / (1 + off ** 4);
      total += k; m[0] += k * x * x; m[1] += k * x * y; m[2] += k * x * z; m[3] += k * y * y; m[4] += k * y * z; m[5] += k * z * z;
    }
    const hold = total * 0.0004, p = m[0] + hold, q = m[1], r = m[2], s = m[3] + hold, t = m[4], v = m[5] + hold, [x, y, z] = best;
    best = unit([x * (s * v - t * t) - q * (y * v - t * z) + r * (y * t - s * z), p * (y * v - t * z) - x * (q * v - t * r) + r * (q * z - y * r), p * (s * z - y * t) - q * (q * z - y * r) + x * (q * t - s * r)]);
    if (best[2] < 0) best = best.map((c) => -c);
  }
  return { up: best, sure };
};

self.onmessage = async ({ data: { id, blob } }) => {
  const W = 1024, H = 512;
  let lean = null, sure = 0;
  try {
    const picture = await createImageBitmap(blob, { resizeWidth: W, resizeHeight: H, resizeQuality: "medium" }), pen = new OffscreenCanvas(W, H).getContext("2d", { willReadFrequently: true });
    pen.drawImage(picture, 0, 0);
    const { data } = pen.getImageData(0, 0, W, H), grey = new Uint8Array(W * H);
    for (let i = 0; i < grey.length; i++) grey[i] = (data[4 * i] * 77 + data[4 * i + 1] * 151 + data[4 * i + 2] * 28) >> 8;
    const found = upright(grey, W, H), tilt = Math.asin(found.up[1]);
    lean = [tilt, -Math.asin(found.up[0] / Math.cos(tilt))].map((v) => (v * 180) / Math.PI); sure = found.sure;
  } catch { /* an old browser: the lean that the camera wrote down has to do */ }
  self.postMessage({ id, lean, sure });
};
