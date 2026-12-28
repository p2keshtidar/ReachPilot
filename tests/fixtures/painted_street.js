// Paints an all-round photo of a street as a leaning camera sees it, and asks street-worker.js how much the camera leaned. With "wood" nothing in
// it stands upright. With "flat" and "shaken" it paints houses side by side, once sharp and once while the camera moved.
const [file, tilt, roll, sort] = process.argv.slice(2), wood = sort === "wood";
const { upright, clear } = new Function("self", `${require("fs").readFileSync(file, "utf8")}; return { upright, clear };`)({});
const W = 1024, H = 512, RAD = Math.PI / 180, grey = new Uint8Array(W * H), a = tilt * RAD, b = roll * RAD;
const cross = (p, q) => [p[1] * q[2] - p[2] * q[1], p[2] * q[0] - p[0] * q[2], p[0] * q[1] - p[1] * q[0]];
const dot = (p, q) => p[0] * q[0] + p[1] * q[1] + p[2] * q[2], unit = (v) => v.map((c) => c / Math.hypot(...v));
const up = [-Math.sin(b) * Math.cos(a), Math.sin(a), Math.cos(a) * Math.cos(b)], east = unit(cross([0, 1, 0], up)), north = cross(up, east);
const seen = (x, y) => {
  const t = (x / W) * 2 * Math.PI - Math.PI, low = Math.PI * (0.5 - y / H), d = [Math.sin(t) * Math.cos(low), Math.cos(t) * Math.cos(low), Math.sin(low)];
  const high = Math.asin(dot(d, up)) / RAD, side = Math.floor((Math.atan2(dot(d, east), dot(d, north)) / RAD + 180) / 9);
  return high > 45 ? 220 : high < -25 ? 90 : 60 + ((side * 53) % 150); // houses side by side between the sky and the street
};
let last = 7;
const chance = () => (last = (last * 48271) % 2147483647) / 2147483647;
for (let y = 0; y < H; y++) for (let x = 0; x < W; x++) {
  let sum = 0;
  for (const i of [1, 3, 5]) for (const j of [1, 3, 5]) sum += wood ? chance() * 255 : seen(x + i / 6, y + j / 6);
  grey[y * W + x] = sum / 9;
}
if (sort === "flat" || sort === "shaken") {
  const w = 512, h = 384, photo = new Uint8Array(w * h), wall = (x, y) => 40 + ((Math.floor(x / 9) * 71 + Math.floor(y / 8) * 53) % 190), blur = sort === "shaken" ? 9 : 1;
  for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) { let sum = 0; for (let k = 0; k < blur; k++) sum += wall(x + k, y); photo[y * w + x] = sum / blur; }
  console.log(JSON.stringify([clear(photo, w, h)]));
  process.exit();
}
const { up: found, sure } = upright(grey, W, H), s = Math.asin(found[1]);
console.log(JSON.stringify([s / RAD, -Math.asin(found[0] / Math.cos(s)) / RAD, sure]));
