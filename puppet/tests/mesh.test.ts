import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';

import { generateMesh } from '../engine/mesh.ts';
import type { Mesh } from '../engine/mesh.ts';

// Every check here is computed from the picture and the documented rules (square growth by
// margin = ceil(simplify) + 1, 4-connected inside), never by re-running the generator.

type Picture = { name: string; width: number; height: number; alpha: Uint8Array };
type Options = { threshold: number; spacing: number; simplify: number; anchors?: ArrayLike<number> };

function picture(name: string, width: number, height: number, value: (x: number, y: number) => number | boolean): Picture {
  const alpha = new Uint8Array(width * height);
  for (let y = 0; y < height; y++) {
    for (let x = 0; x < width; x++) {
      const v = value(x, y);
      alpha[y * width + x] = typeof v === 'boolean' ? (v ? 255 : 0) : v;
    }
  }
  return { name, width, height, alpha };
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

const inDisc = (cx: number, cy: number, r: number) => (x: number, y: number) => (x + 0.5 - cx) ** 2 + (y + 0.5 - cy) ** 2 <= r * r;
const inRect = (x0: number, y0: number, x1: number, y1: number) => (x: number, y: number) => x >= x0 && x <= x1 && y >= y0 && y <= y1;
// A disc with a soft edge: alpha falls from 255 to 0 over 4 px around radius r.
const softDisc = (cx: number, cy: number, r: number) => (x: number, y: number) => {
  const d = Math.hypot(x + 0.5 - cx, y + 0.5 - cy);
  return Math.max(0, Math.min(255, Math.round(((r + 2 - d) / 4) * 255)));
};

// Expected components and holes after growth, by design of each picture.
const CASES: { picture: Picture; options: Options; components: number; holes: number }[] = [
  { picture: picture('rectangle', 24, 16, inRect(4, 3, 19, 12)), options: { threshold: 128, spacing: 6, simplify: 2 }, components: 1, holes: 0 },
  { picture: picture('soft disc', 48, 48, softDisc(24, 24, 15)), options: { threshold: 100, spacing: 5, simplify: 1.5 }, components: 1, holes: 0 },
  // Hole 24 px across, 20 px after growing by 2: wider than 2 * margin + spacing = 10, so it stays.
  { picture: picture('ring', 64, 64, (x, y) => inDisc(32, 32, 28)(x, y) && !inDisc(32, 32, 12)(x, y)), options: { threshold: 128, spacing: 6, simplify: 1 }, components: 1, holes: 1 },
  { picture: picture('two holes', 64, 40, (x, y) => inRect(2, 2, 61, 37)(x, y) && !inRect(10, 12, 23, 27)(x, y) && !inDisc(44, 20, 7)(x, y)), options: { threshold: 128, spacing: 5, simplify: 2 }, components: 1, holes: 2 },
  { picture: picture('L', 30, 30, (x, y) => inRect(3, 3, 10, 26)(x, y) || inRect(3, 19, 26, 26)(x, y)), options: { threshold: 1, spacing: 4, simplify: 0 }, components: 1, holes: 0 },
  { picture: picture('two islands', 50, 30, (x, y) => inDisc(12, 15, 8)(x, y) || inRect(30, 6, 45, 24)(x, y)), options: { threshold: 255, spacing: 4, simplify: 2 }, components: 2, holes: 0 },
  // A 1-pixel slit right through the square: growing by 2 closes it.
  { picture: picture('slit', 40, 30, (x, y) => inRect(5, 5, 34, 24)(x, y) && x !== 20), options: { threshold: 128, spacing: 5, simplify: 1 }, components: 1, holes: 0 },
  { picture: picture('single pixel', 9, 9, (x, y) => x === 4 && y === 4), options: { threshold: 128, spacing: 3, simplify: 2 }, components: 1, holes: 0 },
  { picture: picture('touching all borders', 20, 16, (x, y) => (x >= 8 && x <= 11) || (y >= 6 && y <= 9)), options: { threshold: 128, spacing: 4, simplify: 1 }, components: 1, holes: 0 },
  { picture: picture('full', 12, 8, () => true), options: { threshold: 128, spacing: 3, simplify: 0.5 }, components: 1, holes: 0 },
  // Two pixels 2 * margin + 1 apart on the diagonal: their grown squares meet at one corner, and
  // inside is 4-connected, so they stay two pieces.
  { picture: picture('diagonal', 20, 20, (x, y) => (x === 5 && y === 5) || (x === 10 && y === 10)), options: { threshold: 128, spacing: 2, simplify: 1 }, components: 2, holes: 0 },
  // Seeded noise: about 22% of pixels inside, grown by 2: one piece with small holes.
  { picture: picture('noise', 64, 64, (x, y) => hash(y * 64 + x + 3) & 255), options: { threshold: 200, spacing: 3, simplify: 0.5 }, components: -1, holes: -1 },
  { picture: picture('sparse noise', 80, 60, (x, y) => (hash(x * 7919 + y * 104729) % 97 === 0 ? 255 : 0)), options: { threshold: 9, spacing: 7, simplify: 3 }, components: -1, holes: -1 },
];

function margin(options: Options): number {
  return Math.ceil(options.simplify) + 1;
}

type Grown = { left: number; top: number; width: number; height: number; data: Uint8Array };

// The grown mask by direct definition: a pixel (possibly outside the picture) is in it when an
// inside pixel lies within `margin` pixels horizontally and vertically.
function grow(p: Picture, threshold: number, m: number): Grown {
  const width = p.width + 2 * m;
  const height = p.height + 2 * m;
  const data = new Uint8Array(width * height);
  for (let y = 0; y < p.height; y++) {
    for (let x = 0; x < p.width; x++) {
      if (p.alpha[y * p.width + x] < threshold) continue;
      for (let dy = -m; dy <= m; dy++) for (let dx = -m; dx <= m; dx++) data[(y + dy + m) * width + x + dx + m] = 1;
    }
  }
  return { left: -m, top: -m, width, height, data };
}

function grownAt(g: Grown, px: number, py: number): boolean {
  const x = px - g.left;
  const y = py - g.top;
  return x >= 0 && y >= 0 && x < g.width && y < g.height && g.data[y * g.width + x] === 1;
}

// 4-connected inside pieces and enclosed 8-connected outside gaps of the grown mask.
function topology(g: Grown): { components: number; holes: number } {
  const w = g.width + 2;
  const h = g.height + 2;
  const inside = (x: number, y: number) => x >= 1 && y >= 1 && x <= g.width && y <= g.height && g.data[(y - 1) * g.width + x - 1] === 1;
  const flood = (wanted: boolean, neighbours: number[][]): number => {
    const seen = new Uint8Array(w * h);
    let count = 0;
    for (let start = 0; start < w * h; start++) {
      const sx = start % w;
      const sy = (start - sx) / w;
      if (seen[start] || inside(sx, sy) !== wanted) continue;
      count++;
      seen[start] = 1;
      const stack = [start];
      while (stack.length > 0) {
        const q = stack.pop() as number;
        const x = q % w;
        const y = (q - x) / w;
        for (const [dx, dy] of neighbours) {
          const nx = x + dx;
          const ny = y + dy;
          if (nx < 0 || ny < 0 || nx >= w || ny >= h || seen[ny * w + nx] || inside(nx, ny) !== wanted) continue;
          seen[ny * w + nx] = 1;
          stack.push(ny * w + nx);
        }
      }
    }
    return count;
  };
  const four = [[1, 0], [-1, 0], [0, 1], [0, -1]];
  const eight = [...four, [1, 1], [1, -1], [-1, 1], [-1, -1]];
  return { components: flood(true, four), holes: flood(false, eight) - 1 };
}

// Exact sign of cross(b - a, p - a): a floating-point filter, then exact BigInt arithmetic on the
// binary values of the doubles (each scaled by 2^1074 to an integer).
function exact(value: number): bigint {
  if (value === 0) return 0n;
  const view = new DataView(new ArrayBuffer(8));
  view.setFloat64(0, value);
  const bits = view.getBigUint64(0);
  const exponent = Number((bits >> 52n) & 0x7ffn);
  let mantissa = bits & 0xfffffffffffffn;
  let shift = 0;
  if (exponent > 0) {
    mantissa |= 1n << 52n;
    shift = exponent - 1;
  }
  const scaled = mantissa << BigInt(shift);
  return bits >> 63n === 1n ? -scaled : scaled;
}

function orientSign(ax: number, ay: number, bx: number, by: number, px: number, py: number): number {
  const t1 = (bx - ax) * (py - ay);
  const t2 = (by - ay) * (px - ax);
  const det = t1 - t2;
  const bound = (Math.abs(t1) + Math.abs(t2)) * 1e-14;
  if (det > bound) return 1;
  if (det < -bound) return -1;
  const [AX, AY, BX, BY, PX, PY] = [ax, ay, bx, by, px, py].map(exact);
  const e = (BX - AX) * (PY - AY) - (BY - AY) * (PX - AX);
  return e > 0n ? 1 : e < 0n ? -1 : 0;
}

// Point in a positively oriented triangle; a point on an edge belongs to it only for a top or left
// edge (the rule of raster.ts), so a point on an edge or vertex shared by triangles that tile the
// plane belongs to exactly one of them.
function owns(ax: number, ay: number, bx: number, by: number): boolean {
  return by - ay < 0 || (by - ay === 0 && bx - ax > 0);
}

function inTriangle(px: number, py: number, t: number[]): boolean {
  for (let k = 0; k < 3; k++) {
    const ax = t[2 * k];
    const ay = t[2 * k + 1];
    const bx = t[(2 * k + 2) % 6];
    const by = t[(2 * k + 3) % 6];
    const s = orientSign(ax, ay, bx, by, px, py);
    if (s < 0 || (s === 0 && !owns(ax, ay, bx, by))) return false;
  }
  return true;
}

function corners(mesh: Mesh, t: number): number[] {
  const v = mesh.vertices;
  const [a, b, c] = [mesh.triangles[3 * t], mesh.triangles[3 * t + 1], mesh.triangles[3 * t + 2]];
  return [v[2 * a], v[2 * a + 1], v[2 * b], v[2 * b + 1], v[2 * c], v[2 * c + 1]];
}

// How many triangles cover each pixel centre of the picture.
function coverage(mesh: Mesh, width: number, height: number): Uint8Array {
  const count = new Uint8Array(width * height);
  for (let t = 0; t < mesh.triangles.length / 3; t++) {
    const c = corners(mesh, t);
    const i0 = Math.max(0, Math.ceil(Math.min(c[0], c[2], c[4]) - 0.5));
    const i1 = Math.min(width - 1, Math.floor(Math.max(c[0], c[2], c[4]) - 0.5));
    const j0 = Math.max(0, Math.ceil(Math.min(c[1], c[3], c[5]) - 0.5));
    const j1 = Math.min(height - 1, Math.floor(Math.max(c[1], c[3], c[5]) - 0.5));
    for (let j = j0; j <= j1; j++) for (let i = i0; i <= i1; i++) if (inTriangle(i + 0.5, j + 0.5, c)) count[j * width + i]++;
  }
  return count;
}

type Edges = { boundary: [number, number][]; interior: number; total: number };

// Every structural property the brief asks for; returns the boundary edges for further checks.
function checkStructure(mesh: Mesh, label: string, spacing: number, m: number, width: number, height: number): Edges {
  const { vertices, uvs, triangles } = mesh;
  assert.ok(vertices instanceof Float64Array && uvs instanceof Float64Array && triangles instanceof Uint32Array, `${label}: types`);
  assert.notEqual(uvs, vertices, `${label}: uvs is its own array`);
  assert.deepEqual(uvs, vertices, `${label}: uvs equal the vertices`);
  const V = vertices.length / 2;
  const T = triangles.length / 3;
  assert.ok(V <= 20000, `${label}: ${V} vertices`);
  const used = new Uint8Array(V);
  for (const index of triangles) {
    assert.ok(index < V, `${label}: index ${index} of ${V}`);
    used[index] = 1;
  }
  assert.ok(used.every((u) => u === 1), `${label}: every vertex is used`);
  const seen = new Set<string>();
  for (let i = 0; i < V; i++) {
    const x = vertices[2 * i];
    const y = vertices[2 * i + 1];
    assert.ok(x >= -m && x <= width + m && y >= -m && y <= height + m, `${label}: vertex ${i} (${x}, ${y}) beyond the margin`);
    const key = `${x},${y}`;
    assert.ok(!seen.has(key), `${label}: vertex ${i} duplicates (${key})`);
    seen.add(key);
  }
  const directed = new Map<string, number>();
  for (let t = 0; t < T; t++) {
    const c = corners(mesh, t);
    const twice = (c[2] - c[0]) * (c[5] - c[1]) - (c[3] - c[1]) * (c[4] - c[0]);
    assert.ok(twice > 1e-9, `${label}: triangle ${t} twice-area ${twice}`);
    for (let k = 0; k < 3; k++) {
      const a = triangles[3 * t + k];
      const b = triangles[3 * t + ((k + 1) % 3)];
      const key = `${a}>${b}`;
      assert.ok(!directed.has(key), `${label}: directed edge ${key} twice (overlap or inconsistent winding)`);
      directed.set(key, t);
    }
  }
  const boundary: [number, number][] = [];
  let interior = 0;
  for (const key of directed.keys()) {
    const [a, b] = key.split('>').map(Number);
    if (directed.has(`${b}>${a}`)) {
      interior++;
    } else {
      boundary.push([a, b]);
      const length = Math.sqrt((vertices[2 * b] - vertices[2 * a]) ** 2 + (vertices[2 * b + 1] - vertices[2 * a + 1]) ** 2);
      assert.ok(length <= 1.5 * spacing * (1 + 1e-12), `${label}: boundary edge ${key} is ${length} long`);
    }
    // Conforming: no vertex lies inside an edge. (A vertex on another triangle's edge, a T-junction,
    // would make the edges on both sides of it look like boundary edges.)
    if (a > b && directed.has(`${b}>${a}`)) continue; // each shared edge once
    const [ax, ay, bx, by] = [vertices[2 * a], vertices[2 * a + 1], vertices[2 * b], vertices[2 * b + 1]];
    for (let v = 0; v < V; v++) {
      const x = vertices[2 * v];
      const y = vertices[2 * v + 1];
      if (v === a || v === b || x < Math.min(ax, bx) || x > Math.max(ax, bx) || y < Math.min(ay, by) || y > Math.max(ay, by)) continue;
      assert.notEqual(orientSign(ax, ay, bx, by, x, y), 0, `${label}: vertex ${v} lies on edge ${a}-${b}`);
    }
  }
  assert.equal(interior % 2, 0);
  return { boundary, interior: interior / 2, total: interior / 2 + boundary.length };
}

function checkCase(p: Picture, options: Options, label: string): { mesh: Mesh; edges: Edges; grown: Grown } {
  const mesh = generateMesh(p.alpha, p.width, p.height, options);
  const m = margin(options);
  const edges = checkStructure(mesh, label, options.spacing, m, p.width, p.height);
  const grown = grow(p, options.threshold, m);
  const V = mesh.vertices.length / 2;
  const T = mesh.triangles.length / 3;
  // Euler characteristic of the triangle complex: pieces minus holes of the grown mask.
  const { components, holes } = topology(grown);
  assert.equal(V - edges.total + T, components - holes, `${label}: V - E + F`);
  // No triangle outside the grown mask or inside one of its holes.
  for (let t = 0; t < T; t++) {
    const c = corners(mesh, t);
    const cx = (c[0] + c[2] + c[4]) / 3;
    const cy = (c[1] + c[3] + c[5]) / 3;
    assert.ok(grownAt(grown, Math.floor(cx), Math.floor(cy)), `${label}: triangle ${t} centroid (${cx}, ${cy}) outside the grown mask`);
  }
  // Each inside pixel centre is covered exactly once (nothing visible cut off), and no pixel centre
  // twice (no overlap).
  const count = coverage(mesh, p.width, p.height);
  for (let i = 0; i < count.length; i++) {
    assert.ok(count[i] <= 1, `${label}: pixel ${i % p.width},${Math.floor(i / p.width)} covered ${count[i]} times`);
    if (p.alpha[i] >= options.threshold) assert.equal(count[i], 1, `${label}: inside pixel ${i % p.width},${Math.floor(i / p.width)} not covered`);
  }
  return { mesh, edges, grown };
}

test('meshes of the test pictures: inside the grown mask, every inside pixel once, conforming, right topology', () => {
  for (const { picture: p, options, components, holes } of CASES) {
    const label = p.name;
    const grown = grow(p, options.threshold, margin(options));
    const shape = topology(grown);
    if (components >= 0) assert.deepEqual(shape, { components, holes }, `${label}: the picture is what its case says`);
    const { mesh, edges } = checkCase(p, options, label);
    const V = mesh.vertices.length / 2;
    // Interior points exist where there is room for them.
    const onBoundary = new Set(edges.boundary.flat());
    if (label === 'soft disc' || label === 'ring' || label === 'two holes') assert.ok(onBoundary.size < V, `${label}: interior vertices`);
  }
});

test('the slit closes and the mesh reaches the margin beyond the picture border', () => {
  const slit = CASES.find((c) => c.picture.name === 'slit');
  assert.ok(slit);
  const { mesh } = checkCase(slit.picture, slit.options, 'slit');
  const count = coverage(mesh, 40, 30);
  for (let y = 5; y <= 24; y++) assert.equal(count[y * 40 + 20], 1, `slit pixel 20,${y} is covered`);
  for (const name of ['touching all borders', 'full']) {
    const c = CASES.find((entry) => entry.picture.name === name);
    assert.ok(c);
    const m = margin(c.options);
    const v = generateMesh(c.picture.alpha, c.picture.width, c.picture.height, c.options).vertices;
    const xs = v.filter((_, i) => i % 2 === 0);
    const ys = v.filter((_, i) => i % 2 === 1);
    assert.deepEqual([Math.min(...xs), Math.max(...xs), Math.min(...ys), Math.max(...ys)], [-m, c.picture.width + m, -m, c.picture.height + m], name);
  }
});

test('an empty picture gives three empty arrays', () => {
  const mesh = generateMesh(new Uint8Array(30), 6, 5, { threshold: 1, spacing: 4, simplify: 1 });
  assert.ok(mesh.vertices instanceof Float64Array && mesh.uvs instanceof Float64Array && mesh.triangles instanceof Uint32Array);
  assert.deepEqual([mesh.vertices.length, mesh.uvs.length, mesh.triangles.length], [0, 0, 0]);
  // Below the threshold counts as empty too.
  assert.equal(generateMesh(new Uint8Array(30).fill(99), 6, 5, { threshold: 100, spacing: 4, simplify: 1 }).triangles.length, 0);
});

const DISC = picture('anchor disc', 64, 64, inDisc(32, 32, 24));
const DISC_OPTIONS = { threshold: 128, spacing: 6, simplify: 1.5 };

function findVertex(mesh: Mesh, x: number, y: number): number {
  for (let i = 0; i < mesh.vertices.length; i += 2) if (mesh.vertices[i] === x && mesh.vertices[i + 1] === y) return i / 2;
  return -1;
}

function nearVertex(mesh: Mesh, x: number, y: number): boolean {
  for (let i = 0; i < mesh.vertices.length; i += 2) if (Math.hypot(mesh.vertices[i] - x, mesh.vertices[i + 1] - y) < 1e-9) return true;
  return false;
}

test('anchors become vertices exactly and push nearby interior points away', () => {
  // A row of the staggered grid lies at y = 6 * (sqrt(3) / 2) * 6 = 31.18 with a point at x = 30:
  // the anchor (30.5, 31.5) is within spacing / 4 = 1.5 of it. (20.5, 30.5) is a pixel centre.
  const anchors = [32, 32, 20.5, 30.5, 40.123, 25.987, 33, 31.9, 30.5, 31.5, 18.25, 47.75];
  const options = { ...DISC_OPTIONS, anchors };
  const { mesh, edges } = checkCase(DISC, options, 'disc with anchors');
  const onBoundary = new Set(edges.boundary.flat());
  const anchorVertices = new Set<number>();
  for (let k = 0; k < anchors.length; k += 2) {
    const index = findVertex(mesh, anchors[k], anchors[k + 1]);
    assert.ok(index >= 0, `anchor ${k / 2} is a vertex`);
    anchorVertices.add(index);
  }
  for (let k = 0; k < anchors.length; k += 2) {
    for (let i = 0; i < mesh.vertices.length / 2; i++) {
      if (anchorVertices.has(i) || onBoundary.has(i)) continue;
      const d = Math.hypot(mesh.vertices[2 * i] - anchors[k], mesh.vertices[2 * i + 1] - anchors[k + 1]);
      assert.ok(d >= 6 / 4, `interior vertex ${i} is ${d} from anchor ${k / 2}`);
    }
  }
  // Without the anchors there is a grid vertex near (30, 31.18); with them it is gone.
  const plain = generateMesh(DISC.alpha, 64, 64, DISC_OPTIONS);
  assert.ok(nearVertex(plain, 30, 6 * 6 * (Math.sqrt(3) / 2)), 'the grid point the anchor replaces');
  assert.ok(!nearVertex(mesh, 30, 6 * 6 * (Math.sqrt(3) / 2)));
  // The same anchor twice counts once: the mesh is the same as with it once.
  const once = generateMesh(DISC.alpha, 64, 64, { ...DISC_OPTIONS, anchors: [32, 32, 20.5, 30.5] });
  const twice = generateMesh(DISC.alpha, 64, 64, { ...DISC_OPTIONS, anchors: Float64Array.of(32, 32, 20.5, 30.5, 32, 32) });
  assert.deepEqual(twice, once);
});

test('an anchor near a boundary vertex is added and the boundary vertex stays', () => {
  // The rectangle 4..19 x 3..12 grown by 3 is the frame 1..23 x 0..16, corners on its vertices.
  const rect = CASES[0];
  const plain = generateMesh(rect.picture.alpha, 24, 16, rect.options);
  assert.ok(findVertex(plain, 1, 0) >= 0);
  const { mesh } = checkCase(rect.picture, { ...rect.options, anchors: [2, 1, 1 + 1 / 32, 8] }, 'rectangle with anchors');
  assert.ok(findVertex(mesh, 1, 0) >= 0, 'corner kept');
  assert.ok(findVertex(mesh, 2, 1) >= 0, 'anchor near the corner added');
  assert.ok(findVertex(mesh, 1 + 1 / 32, 8) >= 0, 'anchor 1/32 px from the edge added');
});

function meshError(fn: () => unknown, code: string, message: RegExp): void {
  assert.throws(fn, (error: Error & { code?: string }) => {
    assert.ok(error instanceof Error);
    assert.equal(error.code, code, error.message);
    assert.match(error.message, message);
    return true;
  });
}

test('anchors outside the shape, on its edge or almost on another anchor throw bad_mesh', () => {
  const ring = CASES[2];
  const at = (anchors: number[]) => () => generateMesh(ring.picture.alpha, 64, 64, { ...ring.options, anchors });
  meshError(at([32, 8, 32, 32]), 'bad_mesh', /anchor 1\b.*outside/); // the second is in the hole
  meshError(at([-50, 10]), 'bad_mesh', /anchor 0\b.*outside/);
  // All three pairs are closer than 1/64 px; the first pair in index order is named.
  meshError(at([32, 8, 32, 8.001, 32, 8.0001]), 'bad_mesh', /anchors 0 and 1\b/);
  meshError(at([32, 8, NaN, 3]), 'bad_mesh', /anchor/);
  meshError(at([32, 8, 9]), 'bad_mesh', /anchors/);
  const rect = CASES[0];
  const onRect = (anchors: number[]) => () => generateMesh(rect.picture.alpha, 24, 16, { ...rect.options, anchors });
  meshError(onRect([1, 5]), 'bad_mesh', /anchor 0\b/); // on the left edge of the grown frame
  meshError(onRect([10, 8, 1 + 1 / 128, 5]), 'bad_mesh', /anchor 1\b/); // 1/128 px from it
  meshError(onRect([1, 0]), 'bad_mesh', /anchor 0\b/); // on a corner
  meshError(() => generateMesh(new Uint8Array(30), 6, 5, { threshold: 1, spacing: 4, simplify: 1, anchors: [2, 2] }), 'bad_mesh', /anchor 0\b.*outside/);
});

test('bad arguments throw bad_mesh and oversized ones too_large', () => {
  const alpha = new Uint8Array(20).fill(255);
  const ok = { threshold: 128, spacing: 4, simplify: 1 };
  meshError(() => generateMesh(alpha, 5, 5, ok), 'bad_mesh', /alpha/);
  meshError(() => generateMesh(Array.from(alpha) as unknown as Uint8Array, 5, 4, ok), 'bad_mesh', /alpha/);
  for (const [w, h] of [[0, 4], [5.5, 4], [5, NaN], [-5, -4]]) meshError(() => generateMesh(alpha, w, h, ok), 'bad_mesh', /width|height/);
  for (const threshold of [0, 256, NaN, -1]) meshError(() => generateMesh(alpha, 5, 4, { ...ok, threshold }), 'bad_mesh', /threshold/);
  for (const spacing of [1.99, NaN, Infinity, -4]) meshError(() => generateMesh(alpha, 5, 4, { ...ok, spacing }), 'bad_mesh', /spacing/);
  for (const simplify of [-0.5, NaN, Infinity, 64.5]) meshError(() => generateMesh(alpha, 5, 4, { ...ok, simplify }), 'bad_mesh', /simplify/);
  meshError(() => generateMesh(new Uint8Array(16385), 16385, 1, ok), 'too_large', /16384/);
  meshError(() => generateMesh(new Uint8Array(16385), 1, 16385, ok), 'too_large', /16384/);
  // A full 400 x 400 picture at spacing 2 needs about 46,000 interior points.
  meshError(() => generateMesh(new Uint8Array(160000).fill(255), 400, 400, { ...ok, spacing: 2 }), 'too_large', /20,?000/);
  // Edge values are accepted.
  assert.ok(generateMesh(alpha, 5, 4, { threshold: 255, spacing: 2, simplify: 0 }).triangles.length > 0);
  assert.ok(generateMesh(alpha, 5, 4, { threshold: 1, spacing: 1e6, simplify: 64 }).triangles.length > 0);
});

function digest(mesh: Mesh): string {
  const h = createHash('sha256');
  for (const array of [mesh.vertices, mesh.uvs, mesh.triangles]) h.update(new Uint8Array(array.buffer, array.byteOffset, array.byteLength));
  return h.digest('hex');
}

test('deterministic: the same arguments give the same bytes, pinned by SHA-256', () => {
  const anchors = [32, 32, 20.5, 30.5, 40.123, 25.987];
  const first = generateMesh(DISC.alpha, 64, 64, { ...DISC_OPTIONS, anchors });
  const second = generateMesh(DISC.alpha.slice(), 64, 64, { ...DISC_OPTIONS, anchors: Float64Array.from(anchors) });
  assert.deepEqual(second, first);
  assert.equal(digest(first), '8392980f31ad1c25b3fd2917d2596340cbd797e4f7e1d64aa41223e547b79796');
});

test('a 1024 x 1024 disc of radius 400 at spacing 24 has 500 to 3000 vertices', (t) => {
  const big = picture('big disc', 1024, 1024, inDisc(512, 512, 400));
  const mesh = generateMesh(big.alpha, 1024, 1024, { threshold: 128, spacing: 24, simplify: 2 });
  const V = mesh.vertices.length / 2;
  t.diagnostic(`${V} vertices, ${mesh.triangles.length / 3} triangles`);
  assert.ok(V >= 500 && V <= 3000, `${V} vertices`);
  checkStructure(mesh, 'big disc', 24, 3, 1024, 1024);
});

// `count` single opaque pixels 8 px apart, 100 to a row: each grows into a separate square island.
function specks(count: number): Picture {
  const rows = Math.ceil(count / 100);
  const width = 2 + 8 * 100;
  const height = 2 + 8 * rows;
  return picture(`${count} specks`, width, height, (x, y) => {
    if ((x - 2) % 8 !== 0 || (y - 2) % 8 !== 0 || x < 2 || y < 2) return false;
    return ((y - 2) / 8) * 100 + (x - 2) / 8 < count;
  });
}

test('outlines past what 20,000 vertices can hold are too_large before any is simplified', (t) => {
  // Every outline keeps at least 3 vertices, so more than 6666 can never fit. The review's worst case:
  // a 2048 x 2048 picture with 65,536 islands took 24.5 s to be refused, nearly all of it spent
  // simplifying. Tracing stops at the 6667th outline, so the message says "more than".
  const n = 2048;
  const alpha = new Uint8Array(n * n);
  for (let y = 2; y < n; y += 8) for (let x = 2; x < n; x += 8) alpha[y * n + x] = 255;
  const began = process.hrtime.bigint();
  meshError(() => generateMesh(alpha, n, n, { threshold: 8, spacing: 32, simplify: 0 }), 'too_large', /more than 6666 separate outlines/);
  t.diagnostic(`refused in ${(Number(process.hrtime.bigint() - began) / 1e6).toFixed(0)} ms`);
});

test('the outline limit refuses nothing that fits: 5000 islands give exactly 20,000 vertices', () => {
  // Each speck grows (simplify 0.5: by 2 px) into a 5 x 5 square, an outline of 4 vertices and edges
  // shorter than 1.5 * spacing, with no room for interior points: 5000 of them are exactly the
  // vertex limit and are meshed; 6666 are over it (refused for their vertices, as before); 6667 are
  // over the outline limit as well, and refused for that.
  const options = { threshold: 128, spacing: 32, simplify: 0.5 };
  const fits = specks(5000);
  const mesh = generateMesh(fits.alpha, fits.width, fits.height, options);
  assert.equal(mesh.vertices.length / 2, 20000);
  assert.equal(mesh.triangles.length / 3, 10000);
  const over = specks(6666);
  meshError(() => generateMesh(over.alpha, over.width, over.height, options), 'too_large', /more than 20000 vertices/);
  const past = specks(6667);
  meshError(() => generateMesh(past.alpha, past.width, past.height, options), 'too_large', /more than 6666 separate outlines/);
});

test('unsimplified outlines with more than 20,000 corners are too_large before any is simplified', () => {
  // With simplify 0 every traced corner is a boundary vertex: 5000 islands of 4 corners fit exactly,
  // 5001 do not.
  const options = { threshold: 128, spacing: 32, simplify: 0 };
  const fits = specks(5000);
  assert.equal(generateMesh(fits.alpha, fits.width, fits.height, options).vertices.length / 2, 20000);
  const over = specks(5001);
  meshError(() => generateMesh(over.alpha, over.width, over.height, options), 'too_large', /20004 corners/);
});

test('checkStructure refuses a T-junction: a vertex lying inside another triangle\'s edge', () => {
  // A 10 x 10 square cut along its diagonal; the upper-left half is split again at the diagonal's
  // midpoint (5, 5), which then lies inside the lower-right triangle's edge from (10, 10) to (0, 0).
  const square = [0, 0, 10, 0, 10, 10, 0, 10];
  const mesh = (points: number[], triangles: number[]): Mesh => ({
    vertices: Float64Array.from(points), uvs: Float64Array.from(points), triangles: Uint32Array.from(triangles),
  });
  checkStructure(mesh(square, [0, 1, 2, 0, 2, 3]), 'conforming', 10, 0, 10, 10);
  assert.throws(() => checkStructure(mesh([...square, 5, 5], [0, 1, 2, 0, 4, 3, 4, 2, 3]), 'T-junction', 10, 0, 10, 10),
    /T-junction: vertex 4 lies on edge 2-0/);
});
