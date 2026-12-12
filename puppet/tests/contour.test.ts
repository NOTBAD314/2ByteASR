import { test } from 'node:test';
import assert from 'node:assert/strict';

import { simplifyRing, simplifyRings, traceContours } from '../engine/contour.ts';

// Masks are built here and every expected value is computed from the mask by a different method
// (flood fills, pixel counts, a 2x2 window scan), never by running the tracer.

type Mask = { width: number; height: number; data: Uint8Array };

function fromRows(rows: string[]): Mask {
  const width = rows[0].length;
  const data = new Uint8Array(width * rows.length);
  rows.forEach((row, y) => {
    assert.equal(row.length, width);
    for (let x = 0; x < width; x++) data[y * width + x] = row[x] === '#' ? 1 : 0;
  });
  return { width, height: rows.length, data };
}

function fromPredicate(width: number, height: number, inside: (x: number, y: number) => boolean): Mask {
  const data = new Uint8Array(width * height);
  for (let y = 0; y < height; y++) for (let x = 0; x < width; x++) data[y * width + x] = inside(x, y) ? 1 : 0;
  return { width, height, data };
}

function at(mask: Mask, x: number, y: number): boolean {
  return x >= 0 && y >= 0 && x < mask.width && y < mask.height && mask.data[y * mask.width + x] !== 0;
}

// lowbias32 integer hash: seeded test data without Math.random.
function hash(n: number): number {
  let x = n >>> 0;
  x ^= x >>> 16;
  x = Math.imul(x, 0x7feb352d);
  x ^= x >>> 15;
  x = Math.imul(x, 0x846ca68b);
  x ^= x >>> 16;
  return x >>> 0;
}

const disc = (cx: number, cy: number, r: number) => (x: number, y: number) => (x + 0.5 - cx) ** 2 + (y + 0.5 - cy) ** 2 <= r * r;
const rect = (x0: number, y0: number, x1: number, y1: number) => (x: number, y: number) => x >= x0 && x <= x1 && y >= y0 && y <= y1;

const PICTURES: Record<string, Mask> = {
  rectangle: fromPredicate(24, 16, rect(4, 3, 19, 12)),
  disc: fromPredicate(40, 40, disc(20, 20, 12)),
  ring: fromPredicate(64, 64, (x, y) => disc(32, 32, 28)(x, y) && !disc(32, 32, 12)(x, y)),
  twoHoles: fromPredicate(64, 40, (x, y) => rect(2, 2, 61, 37)(x, y) && !rect(10, 12, 23, 27)(x, y) && !disc(44, 20, 7)(x, y)),
  L: fromPredicate(30, 30, (x, y) => rect(3, 3, 10, 26)(x, y) || rect(3, 19, 26, 26)(x, y)),
  islands: fromPredicate(50, 30, (x, y) => disc(12, 15, 8)(x, y) || rect(30, 6, 45, 24)(x, y)),
  slit: fromPredicate(40, 30, (x, y) => rect(5, 5, 34, 24)(x, y) && x !== 20),
  single: fromPredicate(9, 9, (x, y) => x === 4 && y === 4),
  borders: fromPredicate(20, 16, (x, y) => (x >= 8 && x <= 11) || (y >= 6 && y <= 9)),
  empty: fromPredicate(10, 10, () => false),
  full: fromPredicate(12, 8, () => true),
  saddleA: fromRows(['#.', '.#']),
  saddleB: fromRows(['.#', '#.']),
  holeSaddle: fromRows(['#####', '#.###', '##.##', '#####']),
  noise: fromPredicate(48, 48, (x, y) => hash(y * 48 + x + 7) % 100 < 55),
};

// 4-connected components of inside pixels.
function components4(mask: Mask): number {
  const seen = new Uint8Array(mask.width * mask.height);
  let count = 0;
  for (let start = 0; start < seen.length; start++) {
    if (!mask.data[start] || seen[start]) continue;
    count++;
    const stack = [start];
    seen[start] = 1;
    while (stack.length > 0) {
      const p = stack.pop() as number;
      const x = p % mask.width;
      const y = (p - x) / mask.width;
      for (const [dx, dy] of [[1, 0], [-1, 0], [0, 1], [0, -1]]) {
        const q = (y + dy) * mask.width + x + dx;
        if (at(mask, x + dx, y + dy) && !seen[q]) {
          seen[q] = 1;
          stack.push(q);
        }
      }
    }
  }
  return count;
}

// 8-connected components of outside pixels, on the picture surrounded by a one-pixel outside border,
// minus the one component that contains that border: the holes.
function holes8(mask: Mask): number {
  const w = mask.width + 2;
  const h = mask.height + 2;
  const outside = (x: number, y: number) => !at(mask, x - 1, y - 1);
  const seen = new Uint8Array(w * h);
  let count = 0;
  for (let start = 0; start < seen.length; start++) {
    const sx = start % w;
    const sy = (start - sx) / w;
    if (!outside(sx, sy) || seen[start]) continue;
    count++;
    const stack = [start];
    seen[start] = 1;
    while (stack.length > 0) {
      const p = stack.pop() as number;
      const x = p % w;
      const y = (p - x) / w;
      for (let dy = -1; dy <= 1; dy++) {
        for (let dx = -1; dx <= 1; dx++) {
          const nx = x + dx;
          const ny = y + dy;
          if (nx < 0 || ny < 0 || nx >= w || ny >= h || seen[ny * w + nx] || !outside(nx, ny)) continue;
          seen[ny * w + nx] = 1;
          stack.push(ny * w + nx);
        }
      }
    }
  }
  return count - 1;
}

// Grid vertices whose four pixels are exactly one diagonal pair (the two ambiguous cases).
function saddles(mask: Mask): number {
  let count = 0;
  for (let y = 0; y <= mask.height; y++) {
    for (let x = 0; x <= mask.width; x++) {
      const tl = at(mask, x - 1, y - 1);
      const tr = at(mask, x, y - 1);
      const bl = at(mask, x - 1, y);
      const br = at(mask, x, y);
      if ((tl && br && !tr && !bl) || (tr && bl && !tl && !br)) count++;
    }
  }
  return count;
}

function pixels(mask: Mask): number {
  return mask.data.reduce((sum, value) => sum + (value ? 1 : 0), 0);
}

function shoelace(ring: ArrayLike<number>): number {
  let twice = 0;
  const n = ring.length / 2;
  for (let i = 0; i < n; i++) {
    const j = (i + 1) % n;
    twice += ring[2 * i] * ring[2 * j + 1] - ring[2 * j] * ring[2 * i + 1];
  }
  return twice / 2;
}

function orient(ax: number, ay: number, bx: number, by: number, cx: number, cy: number): number {
  return Math.sign((bx - ax) * (cy - ay) - (by - ay) * (cx - ax));
}

function between(a: number, b: number, c: number): boolean {
  return Math.min(a, b) <= c && c <= Math.max(a, b);
}

// Closed segments ab and cd share at least one point (exact for coordinates in halves).
function touch(ax: number, ay: number, bx: number, by: number, cx: number, cy: number, dx: number, dy: number): boolean {
  const o1 = orient(ax, ay, bx, by, cx, cy);
  const o2 = orient(ax, ay, bx, by, dx, dy);
  const o3 = orient(cx, cy, dx, dy, ax, ay);
  const o4 = orient(cx, cy, dx, dy, bx, by);
  if (o1 * o2 < 0 && o3 * o4 < 0) return true;
  if (o1 === 0 && between(ax, bx, cx) && between(ay, by, cy)) return true;
  if (o2 === 0 && between(ax, bx, dx) && between(ay, by, dy)) return true;
  if (o3 === 0 && between(cx, dx, ax) && between(cy, dy, ay)) return true;
  if (o4 === 0 && between(cx, dx, bx) && between(cy, dy, by)) return true;
  return false;
}

// Rings never touch or cross: segments that are not neighbours in one ring share no point, and
// neighbours share only their common vertex.
function assertSeparate(rings: Float64Array[], label: string): void {
  const segments: number[][] = [];
  rings.forEach((ring, r) => {
    const n = ring.length / 2;
    for (let i = 0; i < n; i++) {
      const j = (i + 1) % n;
      segments.push([ring[2 * i], ring[2 * i + 1], ring[2 * j], ring[2 * j + 1], r, i, n]);
    }
  });
  for (let s = 0; s < segments.length; s++) {
    for (let t = s + 1; t < segments.length; t++) {
      const [ax, ay, bx, by, r1, i1, n1] = segments[s];
      const [cx, cy, dx, dy, r2, i2] = segments[t];
      const neighbours = r1 === r2 && ((i1 + 1) % n1 === i2 || (i2 + 1) % n1 === i1);
      if (neighbours) {
        // The shared vertex is b (= c) or a (= d); the other ends must not fold back onto the segment.
        const [px, py, qx, qy, ox, oy] = (i1 + 1) % n1 === i2 ? [ax, ay, bx, by, dx, dy] : [cx, cy, dx, dy, bx, by];
        const folded = orient(px, py, qx, qy, ox, oy) === 0 && (qx - px) * (ox - qx) + (qy - py) * (oy - qy) < 0;
        assert.ok(!folded, `${label}: ring ${r1} folds back at vertex ${(i1 + 1) % n1}`);
      } else {
        assert.ok(!touch(ax, ay, bx, by, cx, cy, dx, dy), `${label}: segment ${r1}:${i1} meets ${r2}:${i2}`);
      }
    }
  }
}

// Even-odd point in polygon; 'on' when the point lies on the ring itself.
function locate(ring: ArrayLike<number>, px: number, py: number): 'in' | 'out' | 'on' {
  const n = ring.length / 2;
  let inside = false;
  for (let i = 0; i < n; i++) {
    const j = (i + 1) % n;
    const ax = ring[2 * i];
    const ay = ring[2 * i + 1];
    const bx = ring[2 * j];
    const by = ring[2 * j + 1];
    if (orient(ax, ay, bx, by, px, py) === 0 && between(ax, bx, px) && between(ay, by, py)) return 'on';
    if ((ay > py) !== (by > py) && px < ax + ((py - ay) * (bx - ax)) / (by - ay)) inside = !inside;
  }
  return inside ? 'in' : 'out';
}

function segmentDistance(px: number, py: number, ax: number, ay: number, bx: number, by: number): number {
  const dx = bx - ax;
  const dy = by - ay;
  const length2 = dx * dx + dy * dy;
  let t = length2 === 0 ? 0 : ((px - ax) * dx + (py - ay) * dy) / length2;
  t = Math.max(0, Math.min(1, t));
  return Math.hypot(px - ax - t * dx, py - ay - t * dy);
}

function ringDistance(ring: ArrayLike<number>, px: number, py: number): number {
  const n = ring.length / 2;
  let best = Infinity;
  for (let i = 0; i < n; i++) {
    const j = (i + 1) % n;
    best = Math.min(best, segmentDistance(px, py, ring[2 * i], ring[2 * i + 1], ring[2 * j], ring[2 * j + 1]));
  }
  return best;
}

function rotate(ring: Float64Array, by: number): Float64Array {
  const n = ring.length / 2;
  const out = new Float64Array(ring.length);
  for (let i = 0; i < n; i++) {
    out[2 * i] = ring[2 * ((i + by) % n)];
    out[2 * i + 1] = ring[2 * ((i + by) % n) + 1];
  }
  return out;
}

function vertexKeys(ring: ArrayLike<number>): string[] {
  const keys: string[] = [];
  for (let i = 0; i < ring.length; i += 2) keys.push(`${ring[i]},${ring[i + 1]}`);
  return keys;
}

test('ring count, orientation and total signed area match the mask for every picture', () => {
  for (const [name, mask] of Object.entries(PICTURES)) {
    const rings = traceContours(mask.data, mask.width, mask.height);
    const areas = rings.map(shoelace);
    const outer = areas.filter((area) => area > 0).length;
    const holes = areas.filter((area) => area < 0).length;
    assert.equal(outer + holes, rings.length, `${name}: a ring has zero area`);
    assert.equal(outer, components4(mask), `${name}: outer rings = 4-connected pieces`);
    assert.equal(holes, holes8(mask), `${name}: hole rings = enclosed 8-connected gaps`);
    // Every saddle vertex has the corners of its two inside pixels cut by a half-pixel chamfer,
    // each a triangle of area 1/8; nothing else differs from the pixel squares.
    assert.equal(areas.reduce((a, b) => a + b, 0), pixels(mask) - saddles(mask) / 4, `${name}: total area`);
    if (name === 'noise') {
      assert.ok(outer > 10 && holes > 3 && saddles(mask) > 20, 'the noise picture exercises many rings and saddles');
    }
  }
});

test('rings follow pixel edges, keep only corners, start at their top-left vertex and never touch', () => {
  for (const [name, mask] of Object.entries(PICTURES)) {
    const rings = traceContours(mask.data, mask.width, mask.height);
    for (const [r, ring] of rings.entries()) {
      assert.ok(ring instanceof Float64Array);
      const n = ring.length / 2;
      assert.ok(n >= 4, `${name} ring ${r}: ${n} vertices`);
      for (let i = 0; i < n; i++) {
        const x = ring[2 * i];
        const y = ring[2 * i + 1];
        assert.ok(x >= 0 && x <= mask.width && y >= 0 && y <= mask.height, `${name}: vertex inside the picture frame`);
        assert.ok(Number.isInteger(2 * x) && Number.isInteger(2 * y), `${name}: vertex on the half-pixel grid`);
        const j = (i + 1) % n;
        const dx = ring[2 * j] - x;
        const dy = ring[2 * j + 1] - y;
        // Along a pixel edge (a horizontal edge on a whole-pixel row line, a vertical one on a column
        // line), or a chamfer across a saddle corner.
        const axisEdge = (dx === 0) !== (dy === 0) && Number.isInteger(dy === 0 ? y : x);
        const chamfer = Math.abs(dx) === 0.5 && Math.abs(dy) === 0.5;
        assert.ok(axisEdge || chamfer, `${name} ring ${r} edge ${i}: (${x}, ${y}) + (${dx}, ${dy})`);
        const k = (i + 2) % n;
        const ex = ring[2 * k] - ring[2 * j];
        const ey = ring[2 * k + 1] - ring[2 * j + 1];
        assert.notEqual(dx * ey - dy * ex, 0, `${name} ring ${r}: vertex ${j} is not a corner`);
        // First vertex: smallest y, then smallest x.
        assert.ok(y > ring[1] || (y === ring[1] && x >= ring[0]), `${name} ring ${r} does not start top-left`);
      }
    }
    assertSeparate(rings, name);
  }
});

test('the two saddle cases: inside is 4-connected, the corners are cut by half a pixel', () => {
  // #.   Two rings, one per pixel. The ring of the top-left pixel runs clockwise on screen
  // .#   (positive shoelace area with y down) and cuts its bottom-right corner at the shared
  // vertex (1, 1); the other pixel cuts its top-left corner. Each ring has area 1 - 1/8.
  assert.deepEqual(traceContours(PICTURES.saddleA.data, 2, 2).map((ring) => Array.from(ring)), [
    [0, 0, 1, 0, 1, 0.5, 0.5, 1, 0, 1],
    [1.5, 1, 2, 1, 2, 2, 1, 2, 1, 1.5],
  ]);
  // .#   Mirror image: the top-right pixel cuts its bottom-left corner, the bottom-left pixel its
  // #.   top-right corner. Rings are listed in the order their first top edge is met, row by row.
  assert.deepEqual(traceContours(PICTURES.saddleB.data, 2, 2).map((ring) => Array.from(ring)), [
    [1, 0, 2, 0, 2, 1, 1.5, 1, 1, 0.5],
    [0, 1, 0.5, 1, 1, 1.5, 1, 2, 0, 2],
  ]);
  // A hole made of two diagonal gaps is one hole (outside is 8-connected); the inside pixels at
  // the saddle lose their corners, so the hole is 2 + 2/8 and runs anticlockwise on screen.
  const rings = traceContours(PICTURES.holeSaddle.data, 5, 4);
  assert.equal(rings.length, 2);
  assert.deepEqual(rings.map(shoelace), [20, -2.25]);
  assert.deepEqual(Array.from(rings[1]), [1, 1, 1, 2, 1.5, 2, 2, 2.5, 2, 3, 3, 3, 3, 2, 2.5, 2, 2, 1.5, 2, 1]);
});

test('an empty mask has no rings; a full mask is one rectangle along the frame', () => {
  assert.deepEqual(traceContours(new Uint8Array(12), 4, 3), []);
  assert.deepEqual(traceContours(new Uint8Array(12).fill(1), 4, 3).map((ring) => Array.from(ring)), [[0, 0, 4, 0, 4, 3, 0, 3]]);
  // Any non-zero byte is inside.
  assert.deepEqual(traceContours(Uint8Array.of(0, 7, 0, 0), 2, 2).map((ring) => Array.from(ring)), [[1, 0, 2, 0, 2, 1, 1, 1]]);
});

test('Douglas-Peucker on a closed ring: within tolerance, cuts only inwards, ignores where the ring starts', () => {
  const ringMask = fromPredicate(80, 80, (x, y) => disc(40, 40, 33)(x, y) && !disc(40, 40, 15)(x, y));
  const [outer, hole] = traceContours(ringMask.data, 80, 80);
  assert.ok(shoelace(outer) > 0 && shoelace(hole) < 0);
  // (Cutting one corner of a 1 x 1 step moves the edge by sqrt(2) / 2, so the small tolerance used
  // here is 1, not less.)
  for (const [name, ring, tolerance] of [['outer', outer, 1.5], ['hole', hole, 1.5], ['outer', outer, 3], ['hole', hole, 1]] as const) {
    const simple = simplifyRing(ring, tolerance);
    const label = `${name} at ${tolerance}`;
    assert.ok(simple.length < ring.length, `${label}: simplifies (${simple.length / 2} of ${ring.length / 2} vertices)`);
    // Kept vertices are original vertices, in the original cyclic order, starting top-left.
    const keys = vertexKeys(ring);
    const positions = vertexKeys(simple).map((key) => keys.indexOf(key));
    assert.ok(positions.every((p) => p >= 0), `${label}: only original vertices`);
    assert.ok(positions.every((p, i) => i === 0 || p > positions[i - 1]), `${label}: same order`);
    assert.equal(positions[0], 0, `${label}: starts at the top-left vertex`);
    // Every original vertex is within the tolerance of the simplified ring.
    for (let i = 0; i < ring.length; i += 2) {
      assert.ok(ringDistance(simple, ring[i], ring[i + 1]) <= tolerance + 1e-12, `${label}: vertex ${i / 2} too far`);
    }
    // Only inwards: the outer ring shrinks (no original vertex strictly inside it), a hole grows
    // (no original vertex strictly outside it).
    for (let i = 0; i < ring.length; i += 2) {
      const where = locate(simple, ring[i], ring[i + 1]);
      assert.notEqual(where, name === 'outer' ? 'in' : 'out', `${label}: vertex ${i / 2} is ${where}`);
    }
    // The start of the input does not matter.
    for (const by of [1, 7, 33, ring.length / 2 - 1]) {
      assert.deepEqual(simplifyRing(rotate(ring, by), tolerance), simple, `${label}: rotated by ${by}`);
    }
  }
  // Tolerance 0 keeps the ring as it is.
  assert.deepEqual(simplifyRing(outer, 0), outer);
  assert.deepEqual(simplifyRing(rotate(hole, 5), 0), hole);
});

test('simplifyRings retries rings that would cross with a smaller tolerance', () => {
  // A ring with a wall one or two pixels thick: the outer ring cutting in and the hole cutting out
  // by up to 3 px would cross.
  const thin = fromPredicate(60, 60, (x, y) => disc(30, 30, 25)(x, y) && !disc(30, 30, 23.4)(x, y));
  const rings = traceContours(thin.data, 60, 60);
  assert.equal(rings.length, 2);
  const naive = rings.map((ring) => simplifyRing(ring, 3));
  assert.throws(() => assertSeparate(naive, 'naive'), /meets/, 'the naive simplification crosses (otherwise this test proves nothing)');
  const simple = simplifyRings(rings, 3);
  assert.equal(simple.length, 2);
  assertSeparate(simple, 'simplifyRings');
  assert.ok(shoelace(simple[0]) > 0 && shoelace(simple[1]) < 0, 'orientation kept');
  assert.equal(locate(simple[0], simple[1][0], simple[1][1]), 'in', 'the hole stays inside the outer ring');
  assert.ok(simple[0].length + simple[1].length < rings[0].length + rings[1].length, 'some simplification remains');
  // Rings far apart keep the full tolerance: each is what simplifyRing gives alone.
  const apart = fromPredicate(90, 40, (x, y) => disc(20, 20, 15)(x, y) || disc(68, 20, 15)(x, y));
  const two = traceContours(apart.data, 90, 40);
  assert.deepEqual(simplifyRings(two, 2), two.map((ring) => simplifyRing(ring, 2)));
});

// All vertices of the ring lie within `tolerance` of one segment from its first vertex to another
// of its vertices: the ring may collapse to that segment.
function collapses(ring: Float64Array, tolerance: number): boolean {
  for (let q = 2; q < ring.length; q += 2) {
    let ok = true;
    for (let i = 0; i < ring.length && ok; i += 2) {
      ok = segmentDistance(ring[i], ring[i + 1], ring[0], ring[1], ring[q], ring[q + 1]) <= tolerance;
    }
    if (ok) return true;
  }
  return false;
}

test('simplifyRings on noise: no ring touches another, nesting is kept, only thin outer rings vanish', () => {
  const noise = PICTURES.noise;
  const noisy = traceContours(noise.data, noise.width, noise.height);
  const tolerance = 2.5;
  const result = simplifyRings(noisy, tolerance);
  assertSeparate(result, 'noise');
  // Every kept ring keeps its first (top-left) vertex, so it can be matched to its input ring.
  const byStart = new Map(noisy.map((ring) => [`${ring[0]},${ring[1]}`, ring]));
  const kept = new Set<string>();
  for (const ring of result) {
    const key = `${ring[0]},${ring[1]}`;
    const original = byStart.get(key);
    assert.ok(original !== undefined, `result ring at ${key} matches an input ring`);
    assert.equal(Math.sign(shoelace(ring)), Math.sign(shoelace(original)), `ring at ${key} keeps its orientation`);
    assert.ok(Math.abs(shoelace(ring)) > 0);
    kept.add(key);
  }
  let dropped = 0;
  for (const [key, ring] of byStart) {
    if (kept.has(key)) continue;
    dropped++;
    assert.ok(shoelace(ring) > 0, `hole at ${key} vanished, but holes are only ever cut larger`);
    assert.ok(collapses(ring, tolerance), `outer ring at ${key} vanished although it does not collapse within the tolerance`);
  }
  assert.ok(dropped > 0 && result.length > 10, `${dropped} of ${noisy.length} rings vanished`);
  // Nesting: a ring's first vertex lies inside an odd number of the other rings exactly when it is a hole.
  for (const ring of result) {
    const depth = result.filter((other) => other !== ring && locate(other, ring[0], ring[1]) === 'in').length;
    assert.equal(depth % 2, shoelace(ring) < 0 ? 1 : 0, `ring at ${ring[0]},${ring[1]} is nested wrongly`);
  }
});

test('tracing stops once there are more rings than asked for', () => {
  // Five separate pixels: five rings; with at most 2 asked for, tracing stops at the third.
  const mask = new Uint8Array(5 * 9);
  for (let x = 0; x < 9; x += 2) mask[2 * 9 + x] = 1;
  assert.equal(traceContours(mask, 9, 5).length, 5);
  const stopped = traceContours(mask, 9, 5, 2);
  assert.equal(stopped.length, 3);
  assert.deepEqual(stopped, traceContours(mask, 9, 5).slice(0, 3));
});
