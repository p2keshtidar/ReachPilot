// Turns the drawing of one map square into triangles, beside the page, so that the flight does not jerk.

// Triangles for a polygon with holes: every courtyard is joined to the outer ring by a cut, then one ear after the other is taken off.
function triangles(rings) {
  const points = [];
  const add = (ring) => {
    const start = points.length;
    for (let i = 0; i < ring.length; i += 2) {
      const n = points.length;
      if (n > start && points[n - 1][0] === ring[i] && points[n - 1][1] === ring[i + 1]) continue;
      points.push([ring[i], ring[i + 1], n]);
    }
    if (points.length - start > 1 && points[start][0] === points.at(-1)[0] && points[start][1] === points.at(-1)[1]) points.pop();
    return points.slice(start);
  };
  const area = (r) => r.reduce((s, p, i) => { const q = r[(i + 1) % r.length]; return s + p[0] * q[1] - q[0] * p[1]; }, 0);
  let loop = add(rings[0]);
  if (area(loop) < 0) loop.reverse();
  const holes = rings.slice(1).map(add).filter((h) => h.length > 2);
  for (const h of holes) if (area(h) > 0) h.reverse();
  holes.sort((a, b) => Math.max(...b.map((p) => p[0])) - Math.max(...a.map((p) => p[0])));
  for (const h of holes) {
    const from = h.reduce((m, p, i) => (p[0] > h[m][0] ? i : m), 0), [hx, hy] = h[from];
    let best = -1, near = Infinity;
    loop.forEach((p, i) => { // the closest corner to the right that can be seen
      const d = (p[0] - hx) ** 2 + (p[1] - hy) ** 2;
      if (p[0] < hx || d >= near) return;
      for (let k = 0; k < loop.length; k++) {
        const a = loop[k], b = loop[(k + 1) % loop.length];
        if (a === p || b === p) continue;
        const s = (b[0] - a[0]) * (hy - a[1]) - (b[1] - a[1]) * (hx - a[0]), t = (b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0]);
        const u = (p[0] - hx) * (a[1] - hy) - (p[1] - hy) * (a[0] - hx), v = (p[0] - hx) * (b[1] - hy) - (p[1] - hy) * (b[0] - hx);
        if (s * t < 0 && u * v < 0) return;
      }
      best = i; near = d;
    });
    if (best >= 0) loop = [...loop.slice(0, best + 1), ...h.slice(from), ...h.slice(0, from + 1), ...loop.slice(best)];
  }
  const out = [], turn = (a, b, c) => (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0]);
  let i = 0, tired = 0;
  while (loop.length > 3 && tired < loop.length) {
    const n = loop.length, a = loop[(i + n - 1) % n], b = loop[i % n], c = loop[(i + 1) % n];
    const t = turn(a, b, c);
    let ear = t > 0;
    if (ear) for (const p of loop) {
      if (p === a || p === b || p === c || (p[0] === a[0] && p[1] === a[1]) || (p[0] === c[0] && p[1] === c[1]) || (p[0] === b[0] && p[1] === b[1])) continue;
      if (turn(a, b, p) >= 0 && turn(b, c, p) >= 0 && turn(c, a, p) >= 0) { ear = false; break; }
    }
    if (ear || t === 0) {
      if (t !== 0) out.push(a[2], b[2], c[2]);
      loop.splice(i % n, 1);
      tired = 0;
      if (i >= loop.length) i = 0;
    } else { i = (i + 1) % n; tired++; }
  }
  if (loop.length === 3) out.push(loop[0][2], loop[1][2], loop[2][2]);
  return [points, out];
}

const within = (x, y, ring) => {
  let inside = false;
  for (let i = 0, j = ring.length - 2; i < ring.length; j = i, i += 2) {
    if (ring[i + 1] > y !== ring[j + 1] > y && x < ((ring[j] - ring[i]) * (y - ring[i + 1])) / (ring[j + 1] - ring[i + 1]) + ring[i]) inside = !inside;
  }
  return inside;
};
// The rectangle around a simple house, if the house fills most of it: its longest wall gives the direction.
const boxOf = (ring, k) => {
  const count = ring.length / 2;
  if (count > 14) return null;
  let long = 0, u = [1, 0];
  for (let j = 0; j < ring.length; j += 2) {
    const dx = ring[(j + 2) % ring.length] - ring[j], dy = ring[(j + 3) % ring.length] - ring[j + 1], d = Math.hypot(dx, dy);
    if (d > long) { long = d; u = [dx / d, dy / d]; }
  }
  let p0 = Infinity, p1 = -Infinity, q0 = Infinity, q1 = -Infinity, area = 0;
  for (let j = 0; j < ring.length; j += 2) {
    const x = ring[j], y = ring[j + 1], p = x * u[0] + y * u[1], q = -x * u[1] + y * u[0];
    p0 = Math.min(p0, p); p1 = Math.max(p1, p); q0 = Math.min(q0, q); q1 = Math.max(q1, q);
    area += x * ring[(j + 3) % ring.length] - ring[(j + 2) % ring.length] * y;
  }
  let a = p1 - p0, b = q1 - q0;
  const size = a * b * k * k;
  if (Math.abs(area) / 2 < a * b * 0.8 || size > 700 || size < 24 || Math.min(a, b) * k > 19) return null;
  const p = (p0 + p1) / 2, q = (q0 + q1) / 2, x = p * u[0] - q * u[1], y = p * u[1] + q * u[0];
  if (b > a) { [a, b] = [b, a]; u = [-u[1], u[0]]; }
  return { x, y, u, a: a, b: b, k };
};
const chance = (n) => { const x = Math.sin(n * 12.9898) * 43758.5453; return x - Math.floor(x); };

self.onmessage = async ({ data }) => {
  const { key, url, size, marks } = data; // size: metres of one square; marks: matches in this square, in its own coordinates
  try {
    const answer = await fetch(url);
    if (!answer.ok) throw new Error(answer.status);
    const map = await answer.json(), k = size / 4096, X = (x) => x * k, Y = (y) => -y * k;

    // which house belongs to which match: the one around the point, otherwise the closest one within 45 metres
    const own = new Map(), found = [];
    marks.forEach(([x, y, id]) => {
      let best = -1, near = 45 / k;
      map.houses.forEach(([, low, rings], i) => {
        if (low > 0) return;
        const ring = rings[0];
        if (near > 0 && within(x, y, ring)) { best = i; near = 0; return; }
        for (let j = 0; j < ring.length && near > 0; j += 2) { const d = Math.hypot(ring[j] - x, ring[j + 1] - y); if (d < near) { near = d; best = i; } }
      });
      if (best >= 0) { own.set(best, id); found.push([id, map.houses[best][0]]); }
    });

    // churches: the house around the point, and the towers that touch it and rise above it
    const sacred = new Set(), size2 = (ring) => { let a = 0; for (let j = 0; j < ring.length; j += 2) a += ring[j] * ring[(j + 3) % ring.length] - ring[(j + 2) % ring.length] * ring[j + 1]; return (Math.abs(a) / 2) * k * k; };
    for (const [, x, y, holy] of map.sights || []) if (holy) map.houses.forEach(([, , rings], i) => { if (within(x, y, rings[0])) sacred.add(i); });
    const touches = (ring, wall) => {
      for (let j = 0; j < ring.length; j += 2) {
        const x = ring[j], y = ring[j + 1];
        if (within(x, y, wall)) return true;
        for (let m = 0; m < wall.length; m += 2) {
          const ax = wall[m], ay = wall[m + 1], dx = wall[(m + 2) % wall.length] - ax, dy = wall[(m + 3) % wall.length] - ay, t = Math.max(0, Math.min(1, ((x - ax) * dx + (y - ay) * dy) / (dx * dx + dy * dy || 1)));
          if (Math.hypot(ax + dx * t - x, ay + dy * t - y) * k < 1.2) return true;
        }
      }
      return false;
    };
    const close = (p, q) => Math.abs(p[0] - q[0]) * k < 140 && Math.abs(p[1] - q[1]) * k < 140;
    for (let round = 0, fresh = [...sacred]; round < 3 && fresh.length; round++) {
      const next = [];
      map.houses.forEach(([tall, , rings], i) => {
        if (tall < 16 || sacred.has(i) || size2(rings[0]) > 900) return;
        if (fresh.some((s) => tall >= map.houses[s][0] * (round ? 0.6 : 1.2) && close(rings[0], map.houses[s][2][0]) && touches(rings[0], map.houses[s][2][0]))) { sacred.add(i); next.push(i); }
      });
      fresh = next;
    }

    const v = [], idx = []; // x, y, z, along the wall, height on the wall (-1 = roof), kind of house, match (+ height of the wall in kilometres), length of the wall
    let n = 0;
    map.houses.forEach(([tall, low, rings], i) => {
      const seed = chance(rings[0][0] * 0.37 + rings[0][1] * 0.91) + (sacred.has(i) ? 10 : 0), mark = own.get(i) ?? -1; // the same house looks the same from both squares
      const box = low === 0 && rings.length === 1 && tall < 19 && mark < 0 && !sacred.has(i) ? boxOf(rings[0], k) : null;
      let eaves = tall;
      if (box) { // a pitched roof: two slopes along the longer side, two gables
        const rise = Math.min(box.b * k * 0.42, 5.5, tall * 0.45), over = 0.35 / k, [ux, uy] = box.u, [wx, wy] = [-uy, ux];
        eaves = Math.max(tall - rise, 2.2);
        const at = (p, q, z) => [box.x + ux * p + wx * q, box.y + uy * p + wy * q, z], a = box.a / 2 + over, b = box.b / 2 + over;
        const c = [at(-a, -b, eaves), at(a, -b, eaves), at(a, b, eaves), at(-a, b, eaves), at(-a, 0, tall), at(a, 0, tall)];
        for (const [x, y, z] of c) v.push(x * k, -y * k, z, 0, -2, seed, mark, 0);
        idx.push(n, n + 1, n + 5, n, n + 5, n + 4, n + 2, n + 3, n + 4, n + 2, n + 4, n + 5);
        n += 6;
        for (const [p, q, r] of [[c[0], c[3], c[4]], [c[1], c[2], c[5]]]) { for (const [x, y, z] of [p, q, r]) v.push(x * k, -y * k, z, 0, 0.05, seed, mark, 0); idx.push(n, n + 1, n + 2); n += 3; }
      } else if (sacred.has(i) && rings.length === 1 && size2(rings[0]) < 260 && tall > 15) { // a spire
        const ring = rings[0], many = ring.length / 2;
        let cx = 0, cy = 0;
        for (let j = 0; j < ring.length; j += 2) { cx += ring[j] / many; cy += ring[j + 1] / many; }
        const top = tall + Math.min(26, Math.sqrt(size2(ring)) * 1.05);
        for (let j = 0; j < ring.length; j += 2) {
          v.push(X(ring[j]), Y(ring[j + 1]), tall, 0, -1, seed, mark, 0, X(ring[(j + 2) % ring.length]), Y(ring[(j + 3) % ring.length]), tall, 0, -1, seed, mark, 0, X(cx), Y(cy), top, 0, -1, seed, mark, 0);
          idx.push(n, n + 1, n + 2);
          n += 3;
        }
      } else {
        const [points, roof] = triangles(rings);
        for (const [x, y] of points) v.push(X(x), Y(y), tall, 0, -1, seed, mark, 0);
        for (const t of roof) idx.push(n + t);
        n += points.length;
      }
      const high = mark + Math.max(0, eaves - low) / 1000;
      for (const ring of rings) {
        for (let j = 0; j < ring.length; j += 2) {
          const ax = ring[j], ay = ring[j + 1], bx = ring[(j + 2) % ring.length], by = ring[(j + 3) % ring.length], long = Math.hypot(bx - ax, by - ay) * k;
          if (long < 0.05) continue;
          v.push(X(ax), Y(ay), low, 0, 0, seed, high, long, X(bx), Y(by), low, long, 0, seed, high, long, X(ax), Y(ay), eaves, 0, eaves - low, seed, high, long, X(bx), Y(by), eaves, long, eaves - low, seed, high, long);
          idx.push(n, n + 1, n + 2, n + 2, n + 1, n + 3);
          n += 4;
        }
      }
    });

    const flat = [], fi = []; // x, y, kind: 0 grass, 1 wood, 2 field, 3 water, 4 street, 5 path, 6 rails, 7 pavement, 8 white line, 9 square of stone
    let m = 0;
    const area = (rings, kind) => {
      if (rings[0].length > 1600) return;
      const [points, tri] = triangles(rings);
      for (const [x, y] of points) flat.push(X(x), Y(y), kind);
      for (const t of tri) fi.push(m + t);
      m += points.length;
    };
    for (const [sort, rings] of map.green) area(rings, sort - 1);
    for (const rings of map.water) area(rings, 3);
    const roads = [], dashes = [];
    map.streets.sort((a, b) => a[0] - b[0]);
    const strip = (line, wide, kind) => { // one band along a line, with round enough corners
      const h = wide / 2;
      for (let j = 0; j + 3 < line.length; j += 2) {
        const ax = X(line[j]), ay = Y(line[j + 1]), bx = X(line[j + 2]), by = Y(line[j + 3]), d = Math.hypot(bx - ax, by - ay);
        if (!d) continue;
        const ux = ((bx - ax) / d) * h, uy = ((by - ay) / d) * h, e = 0.45;
        flat.push(ax - ux * e - uy, ay - uy * e + ux, kind, ax - ux * e + uy, ay - uy * e - ux, kind, bx + ux * e - uy, by + uy * e + ux, kind, bx + ux * e + uy, by + uy * e - ux, kind);
        fi.push(m, m + 1, m + 2, m + 2, m + 1, m + 3);
        m += 4;
      }
    };
    for (const [wide, sort, line] of map.streets) if (!sort && wide >= 6 && wide < 16) strip(line, wide + 4.4, 7); // pavements first, so that the streets cover them at every crossing
    for (const [wide, sort, line] of map.streets) if (sort === 2) strip(line, wide, 9); // streets for people on foot
    for (const [wide, sort, line] of map.streets) {
      if (sort === 2) continue;
      const rail = sort === 1;
      const kind = rail ? 6 : wide <= 3 ? 5 : 4, h = wide / 2;
      let length = 0;
      for (let j = 0; j + 3 < line.length; j += 2) {
        const ax = X(line[j]), ay = Y(line[j + 1]), bx = X(line[j + 2]), by = Y(line[j + 3]), d = Math.hypot(bx - ax, by - ay);
        if (!d) continue;
        length += d;
        const ux = ((bx - ax) / d) * h, uy = ((by - ay) / d) * h;
        flat.push(ax - ux - uy, ay - uy + ux, kind, ax - ux + uy, ay - uy - ux, kind, bx + ux - uy, by + uy + ux, kind, bx + ux + uy, by + uy - ux, kind);
        fi.push(m, m + 1, m + 2, m + 2, m + 1, m + 3);
        m += 4;
      }
      if (!rail && wide >= 10) { // the broken line in the middle
        let rest = 0;
        for (let j = 0; j + 3 < line.length; j += 2) {
          const ax = X(line[j]), ay = Y(line[j + 1]), bx = X(line[j + 2]), by = Y(line[j + 3]), d = Math.hypot(bx - ax, by - ay);
          if (!d) continue;
          const ux = (bx - ax) / d, uy = (by - ay) / d;
          let s = rest;
          for (; s < d; s += 9) {
            const e = Math.min(s + 3.5, d), px = ax + ux * s, py = ay + uy * s, qx = ax + ux * e, qy = ay + uy * e, w = 0.13;
            dashes.push([px - uy * w, py + ux * w, px + uy * w, py - ux * w, qx - uy * w, qy + ux * w, qx + uy * w, qy - ux * w]);
          }
          rest = s - d;
        }
      }
      if (!rail && wide >= 6 && length > 90) roads.push([wide, length, line.map((c, j) => (j % 2 ? Y(c) : X(c)))]);
    }

    for (const q of dashes) { for (let j = 0; j < 8; j += 2) flat.push(q[j], q[j + 1], 8); fi.push(m, m + 1, m + 2, m + 2, m + 1, m + 3); m += 4; }

    const trees = [];
    map.green.forEach(([sort, rings], g) => {
      if (sort === 3 || sort === 10 || trees.length > 6000) return;
      const ring = rings[0];
      let x0 = Infinity, x1 = -Infinity, y0 = Infinity, y1 = -Infinity;
      for (let j = 0; j < ring.length; j += 2) { x0 = Math.min(x0, ring[j]); x1 = Math.max(x1, ring[j]); y0 = Math.min(y0, ring[j + 1]); y1 = Math.max(y1, ring[j + 1]); }
      x0 = Math.max(0, x0); y0 = Math.max(0, y0); x1 = Math.min(4096, x1); y1 = Math.min(4096, y1);
      const many = Math.min(420, ((x1 - x0) * (y1 - y0) * k * k) / (sort === 2 ? 170 : 620));
      for (let t = 0; t < many; t++) {
        const x = x0 + chance(g * 97 + t * 3.1) * (x1 - x0), y = y0 + chance(g * 31 + t * 7.7) * (y1 - y0);
        if (within(x, y, ring) && !rings.slice(1).some((h) => within(x, y, h))) trees.push(X(x), Y(y), 5 + chance(t + g) * 7, chance(t * 5 + g));
      }
    });

    const mesh = { v: new Float32Array(v), i: new Uint32Array(idx), flat: new Float32Array(flat), fi: new Uint32Array(fi), trees: new Float32Array(trees) };
    const names = (map.names || []).map(([name, x, y, wide, angle]) => [name, X(x), Y(y), wide, ((angle || 0) * Math.PI) / 180]);
    const [numbers, sights] = [map.numbers, map.sights].map((list) => (list || []).map(([name, x, y]) => [name, X(x), Y(y)]));
    self.postMessage({ key, found, names, numbers, sights, roads: roads.sort((a, b) => b[1] * b[0] - a[1] * a[0]).slice(0, 60), ...mesh }, Object.values(mesh).map((a) => a.buffer));
  } catch (e) {
    self.postMessage({ key, failed: String(e) });
  }
};
