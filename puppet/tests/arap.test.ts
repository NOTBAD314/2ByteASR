import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';

import { factorHeld, prepare, solve } from '../engine/arap.ts';
import { csrFromTriplets } from '../engine/linear.ts';
import type { Pin, PinPose } from '../engine/arap.ts';

// Canvas pixels, y down; a positive angle turns clockwise on screen. Expected positions come from
// the geometry (the rest mesh moved by a known translation or rotation), never from the solver.

type Mesh = { vertices: Float64Array; triangles: Uint32Array };

// n x n vertices over [x0, x0 + size] x [y0, y0 + size]; vertex (col, row) has index row * n + col;
// each cell is split along its main diagonal into two triangles.
function grid(n: number, size: number, x0 = 0, y0 = 0): Mesh {
  const vertices = new Float64Array(2 * n * n);
  for (let row = 0; row < n; row++) {
    for (let col = 0; col < n; col++) {
      vertices[2 * (row * n + col)] = x0 + (col * size) / (n - 1);
      vertices[2 * (row * n + col) + 1] = y0 + (row * size) / (n - 1);
    }
  }
  const triangles: number[] = [];
  for (let row = 0; row < n - 1; row++) {
    for (let col = 0; col < n - 1; col++) {
      const a = row * n + col;
      triangles.push(a, a + 1, a + n + 1, a, a + n + 1, a + n);
    }
  }
  return { vertices, triangles: Uint32Array.from(triangles) };
}

// Keeps only the vertices the triangles use, renumbered in their old order.
function compact(vertices: Float64Array, triangles: number[]): Mesh {
  const used = new Int32Array(vertices.length / 2).fill(-1);
  for (const v of triangles) used[v] = 0;
  let count = 0;
  for (let v = 0; v < used.length; v++) if (used[v] === 0) used[v] = count++;
  const kept = new Float64Array(2 * count);
  for (let v = 0; v < used.length; v++) {
    if (used[v] >= 0) {
      kept[2 * used[v]] = vertices[2 * v];
      kept[2 * used[v] + 1] = vertices[2 * v + 1];
    }
  }
  return { vertices: kept, triangles: Uint32Array.from(triangles, (v) => used[v]) };
}

// An n x n grid (n odd) without its top-right quarter.
function lShape(n: number, size: number): Mesh {
  const full = grid(n, size);
  const half = (n - 1) / 2;
  const kept: number[] = [];
  for (let t = 0; t < full.triangles.length; t += 3) {
    const corner = full.triangles[t]; // top-left vertex of the cell, first in both of its triangles
    const row = Math.floor(corner / n);
    const col = corner % n;
    if (col >= half && row < half) continue;
    kept.push(full.triangles[t], full.triangles[t + 1], full.triangles[t + 2]);
  }
  return compact(full.vertices, kept);
}

// Two 9 x 9 grids side by side with a gap: two mesh parts.
function twoParts(): Mesh {
  const left = grid(9, 32);
  const right = grid(9, 32, 64, 0);
  const vertices = new Float64Array(left.vertices.length + right.vertices.length);
  vertices.set(left.vertices);
  vertices.set(right.vertices, left.vertices.length);
  const offset = left.vertices.length / 2;
  const triangles = new Uint32Array(left.triangles.length + right.triangles.length);
  triangles.set(left.triangles);
  triangles.set(right.triangles.map((v) => v + offset), left.triangles.length);
  return { vertices, triangles };
}

function vertexAt(mesh: Mesh, x: number, y: number): number {
  for (let v = 0; v < mesh.vertices.length / 2; v++) {
    if (mesh.vertices[2 * v] === x && mesh.vertices[2 * v + 1] === y) return v;
  }
  throw new Error(`no vertex at (${x}, ${y})`);
}

function oneRing(mesh: Mesh, vertex: number): number[] {
  const ring = new Set<number>();
  for (let t = 0; t < mesh.triangles.length; t += 3) {
    const corners = [mesh.triangles[t], mesh.triangles[t + 1], mesh.triangles[t + 2]];
    if (corners.includes(vertex)) for (const c of corners) if (c !== vertex) ring.add(c);
  }
  return [...ring].sort((a, b) => a - b);
}

function pose(x: number, y: number, rotation = 0, scale = 1): PinPose {
  return { x, y, rotation, scale };
}

function restOf(mesh: Mesh, vertex: number): [number, number] {
  return [mesh.vertices[2 * vertex], mesh.vertices[2 * vertex + 1]];
}

function translated(vertices: Float64Array, dx: number, dy: number): Float64Array {
  const out = new Float64Array(vertices.length);
  for (let i = 0; i < vertices.length; i += 2) {
    out[i] = vertices[i] + dx;
    out[i + 1] = vertices[i + 1] + dy;
  }
  return out;
}

// Rotation by `angle` about (cx, cy) in y-down coordinates (clockwise on screen when positive).
function rotatePoint(x: number, y: number, cx: number, cy: number, angle: number): [number, number] {
  const c = Math.cos(angle);
  const s = Math.sin(angle);
  return [cx + c * (x - cx) - s * (y - cy), cy + s * (x - cx) + c * (y - cy)];
}

function rotated(vertices: Float64Array, cx: number, cy: number, angle: number): Float64Array {
  const out = new Float64Array(vertices.length);
  for (let i = 0; i < vertices.length; i += 2) {
    [out[i], out[i + 1]] = rotatePoint(vertices[i], vertices[i + 1], cx, cy, angle);
  }
  return out;
}

function maxDeviation(actual: Float64Array, expected: Float64Array): number {
  assert.equal(actual.length, expected.length);
  let worst = 0;
  for (let i = 0; i < actual.length; i++) worst = Math.max(worst, Math.abs(actual[i] - expected[i]));
  return worst;
}

function signedArea(vertices: Float64Array, triangles: Uint32Array, t: number): number {
  const a = triangles[3 * t];
  const b = triangles[3 * t + 1];
  const c = triangles[3 * t + 2];
  const abx = vertices[2 * b] - vertices[2 * a];
  const aby = vertices[2 * b + 1] - vertices[2 * a + 1];
  const acx = vertices[2 * c] - vertices[2 * a];
  const acy = vertices[2 * c + 1] - vertices[2 * a + 1];
  return 0.5 * (abx * acy - acx * aby);
}

// Rotation angle (radians, clockwise on screen when positive) of the rigid motion that best maps the
// rest triangle onto the deformed one.
function triangleTurn(rest: Float64Array, deformed: Float64Array, triangles: Uint32Array, t: number): number {
  const corners = [triangles[3 * t], triangles[3 * t + 1], triangles[3 * t + 2]];
  const centre = (v: Float64Array, k: number): number => corners.reduce((sum, c) => sum + v[2 * c + k], 0) / 3;
  const [rx, ry, dx, dy] = [centre(rest, 0), centre(rest, 1), centre(deformed, 0), centre(deformed, 1)];
  let a = 0;
  let b = 0;
  for (const c of corners) {
    const px = rest[2 * c] - rx;
    const py = rest[2 * c + 1] - ry;
    const qx = deformed[2 * c] - dx;
    const qy = deformed[2 * c + 1] - dy;
    a += px * qx + py * qy;
    b += px * qy - py * qx;
  }
  return Math.atan2(b, a);
}

function assertBadPose(run: () => unknown, message: RegExp): void {
  assert.throws(run, (error: unknown) => {
    const e = error as { code?: unknown; message?: unknown };
    assert.equal(e.code, 'bad_pose');
    assert.match(String(e.message), message);
    return true;
  });
}

function digest(values: Float64Array): string {
  const bytes = new Uint8Array(values.length * 8);
  const view = new DataView(bytes.buffer);
  for (let i = 0; i < values.length; i++) view.setFloat64(8 * i, values[i], true);
  return createHash('sha256').update(bytes).digest('hex');
}

function bytesOf(values: Float64Array): Uint8Array {
  return new Uint8Array(values.buffer.slice(values.byteOffset, values.byteOffset + values.byteLength));
}

test('zero pins: solve returns the rest vertices in a new array', () => {
  const mesh = grid(9, 32);
  const out = solve(prepare(mesh.vertices, mesh.triangles, []), []);
  assert.notEqual(out, mesh.vertices);
  assert.deepEqual(Array.from(out), Array.from(mesh.vertices));
});

test('only fixed pins: every vertex stays at rest, whatever the poses say', () => {
  for (const mesh of [grid(9, 32), lShape(9, 32)]) {
    const pins: Pin[] = [
      { vertex: vertexAt(mesh, 0, 0), kind: 'fixed' },
      { vertex: vertexAt(mesh, 32, 32), kind: 'fixed' },
      { vertex: vertexAt(mesh, 0, 32), kind: 'fixed' },
    ];
    const out = solve(prepare(mesh.vertices, mesh.triangles, pins), [pose(999, -999, 1, 5), pose(NaN, NaN, NaN, NaN), pose(1, 2)]);
    assert.ok(maxDeviation(out, mesh.vertices) <= 1e-9, `deviation ${maxDeviation(out, mesh.vertices)}`);
    for (const pin of pins) {
      assert.equal(out[2 * pin.vertex], mesh.vertices[2 * pin.vertex]);
      assert.equal(out[2 * pin.vertex + 1], mesh.vertices[2 * pin.vertex + 1]);
    }
  }
});

test('one position pin: the whole mesh is translated', () => {
  const mesh = lShape(9, 32);
  const vertex = vertexAt(mesh, 12, 20);
  const target = pose(12.1, 20.3); // 0.1 and 0.3 so rest + offset would not round back exactly
  const out = solve(prepare(mesh.vertices, mesh.triangles, [{ vertex, kind: 'position' }]), [target]);
  assert.equal(out[2 * vertex], 12.1);
  assert.equal(out[2 * vertex + 1], 20.3);
  assert.ok(maxDeviation(out, translated(mesh.vertices, 12.1 - 12, 20.3 - 20)) <= 1e-12);
});

test('every pin moved by one translation: the whole mesh is translated', () => {
  const [dx, dy] = [13.25, -7.5];
  for (const mesh of [grid(25, 96), lShape(25, 96)]) {
    const pins: Pin[] = [
      { vertex: vertexAt(mesh, 0, 0), kind: 'position' },
      { vertex: vertexAt(mesh, 96, 96), kind: 'position' },
      { vertex: vertexAt(mesh, 0, 96), kind: 'position' },
      { vertex: vertexAt(mesh, 24, 60), kind: 'bend' },
    ];
    const poses = pins.map((pin) => {
      const [x, y] = restOf(mesh, pin.vertex);
      return pose(x + dx, y + dy);
    });
    const out = solve(prepare(mesh.vertices, mesh.triangles, pins), poses);
    assert.ok(maxDeviation(out, translated(mesh.vertices, dx, dy)) <= 1e-9, `deviation ${maxDeviation(out, translated(mesh.vertices, dx, dy))}`);
    pins.forEach((pin, i) => {
      assert.equal(out[2 * pin.vertex], poses[i].x);
      assert.equal(out[2 * pin.vertex + 1], poses[i].y);
    });
  }
});

test('every pin moved by one rotation about a point: the whole mesh is rotated', () => {
  const [cx, cy, angle] = [37, -12, 0.7];
  for (const mesh of [grid(25, 96), lShape(25, 96), grid(9, 32)]) {
    const size = mesh.vertices.reduce((m, v) => Math.max(m, v), 0);
    const pins: Pin[] = [
      { vertex: vertexAt(mesh, 0, 0), kind: 'position' },
      { vertex: vertexAt(mesh, size, size), kind: 'position' },
      { vertex: vertexAt(mesh, 0, size), kind: 'position' },
    ];
    const poses = pins.map((pin) => {
      const [x, y] = restOf(mesh, pin.vertex);
      return pose(...rotatePoint(x, y, cx, cy, angle));
    });
    const out = solve(prepare(mesh.vertices, mesh.triangles, pins), poses);
    const expected = rotated(mesh.vertices, cx, cy, angle);
    assert.ok(maxDeviation(out, expected) <= 1e-6, `deviation ${maxDeviation(out, expected)}`);
  }
});

test('a bend pin turned with a rigid rotation keeps the whole motion rigid (sign convention)', () => {
  // Position pins on two corners, a bend pin in the middle with rotation = the rigid angle: only a
  // positive-is-clockwise (y down) bend rotation agrees with the rotated corners.
  const mesh = grid(25, 96);
  const [cx, cy] = [20, 70];
  for (const angle of [0.5, -1.1]) {
    const pins: Pin[] = [
      { vertex: vertexAt(mesh, 0, 0), kind: 'position' },
      { vertex: vertexAt(mesh, 96, 96), kind: 'position' },
      { vertex: vertexAt(mesh, 48, 48), kind: 'bend' },
    ];
    const poses = pins.map((pin) => {
      const [x, y] = restOf(mesh, pin.vertex);
      return pose(...rotatePoint(x, y, cx, cy, angle), pin.kind === 'bend' ? angle : 0, 1);
    });
    const out = solve(prepare(mesh.vertices, mesh.triangles, pins), poses);
    const expected = rotated(mesh.vertices, cx, cy, angle);
    assert.ok(maxDeviation(out, expected) <= 1e-6, `angle ${angle}: deviation ${maxDeviation(out, expected)}`);
  }
});

test('a positive bend rotation turns clockwise on screen (y down)', () => {
  const mesh = grid(9, 32);
  const centre = vertexAt(mesh, 16, 16);
  const right = vertexAt(mesh, 20, 16);
  const out = solve(prepare(mesh.vertices, mesh.triangles, [{ vertex: centre, kind: 'bend' }]), [pose(16, 16, Math.PI / 2, 1)]);
  // The neighbour 4 px to the right moves to 4 px below the pin.
  assert.ok(Math.abs(out[2 * right] - 16) <= 1e-12);
  assert.ok(Math.abs(out[2 * right + 1] - 20) <= 1e-12);
});

// Two fixed pins on the left corners (0, 0) and (0, 96) and a position pin on the right edge, dragged
// by (dx, dy). Checks that every pin is exactly on target and returns the total area change and
// the lowest and highest triangle area ratio (negative if a triangle flipped) and how many flipped.
function drag(name: string, mesh: Mesh, handle: number, dx: number, dy: number): { change: number; lowest: number; highest: number; flipped: number } {
  const pins: Pin[] = [
    { vertex: vertexAt(mesh, 0, 0), kind: 'fixed' },
    { vertex: vertexAt(mesh, 0, 96), kind: 'fixed' },
    { vertex: handle, kind: 'position' },
  ];
  const [hx, hy] = restOf(mesh, handle);
  const target = pose(hx + dx, hy + dy);
  const out = solve(prepare(mesh.vertices, mesh.triangles, pins), [pose(0, 0), pose(0, 0), target]);
  assert.equal(out[2 * handle], target.x, name);
  assert.equal(out[2 * handle + 1], target.y, name);
  for (const pin of pins.slice(0, 2)) {
    assert.equal(out[2 * pin.vertex], mesh.vertices[2 * pin.vertex], name);
    assert.equal(out[2 * pin.vertex + 1], mesh.vertices[2 * pin.vertex + 1], name);
  }
  let restTotal = 0;
  let total = 0;
  let lowest = Infinity;
  let highest = -Infinity;
  let flipped = 0;
  for (let t = 0; t < mesh.triangles.length / 3; t++) {
    const before = signedArea(mesh.vertices, mesh.triangles, t);
    const after = signedArea(out, mesh.triangles, t);
    restTotal += before;
    total += after;
    lowest = Math.min(lowest, after / before);
    highest = Math.max(highest, after / before);
    if (after / before < 0) flipped++;
  }
  return { change: total / restTotal - 1, lowest, highest, flipped };
}

const DRAG = 0.2 * 96; // 20% of the mesh size

test('dragging a position pin by 20% of the mesh size across the fixed pins keeps areas and orientation', () => {
  // Up and down: across the line through the two fixed pins, so the mesh bends.
  for (const [name, mesh, hy] of [['grid', grid(25, 96), 48], ['L-shape', lShape(25, 96), 72]] as Array<[string, Mesh, number]>) {
    for (const dy of [DRAG, -DRAG]) {
      const label = `${name} drag (0, ${dy})`;
      const { change, lowest, highest } = drag(label, mesh, vertexAt(mesh, 96, hy), 0, dy);
      assert.ok(Math.abs(change) <= 0.05, `${label}: total area change ${(change * 100).toFixed(2)}%`);
      assert.ok(lowest > 0, `${label}: a triangle flipped (ratio ${lowest})`);
      assert.ok(lowest >= 0.4 && highest <= 2.5, `${label}: area ratios ${lowest.toFixed(3)}..${highest.toFixed(3)}`);
    }
  }
});

test('dragging a position pin by 20% along the fixed pins: measured limits of the two-step method', () => {
  // Pulled straight away from or pushed straight towards the fixed pins, the mesh has to stretch or
  // squash, and the brief's bounds (5% area, no flip, ratios 0.4..2.5) do not all hold. Measured
  // with this implementation, which matches a literal evaluation of the paper's energies to 1e-10:
  //   grid     out +6.74% (ratios 0.921..2.136), in -6.57% (0.018..1.096)
  //   L-shape  out +7.19% (0.928..2.146),        in -6.70% (0.061..1.082)
  // and pushed in diagonally (-13.6, +13.6) one grid triangle at the handle flips (ratio -0.030).
  // This test pins those numbers (with a little room) so a change shows; it does not claim them.
  for (const [name, mesh, hy] of [['grid', grid(25, 96), 48], ['L-shape', lShape(25, 96), 72]] as Array<[string, Mesh, number]>) {
    const handle = vertexAt(mesh, 96, hy);
    const out = drag(`${name} out`, mesh, handle, DRAG, 0);
    assert.ok(out.change > 0.06 && out.change < 0.075, `${name} out: ${(out.change * 100).toFixed(2)}%`);
    assert.ok(out.lowest >= 0.9 && out.highest <= 2.2, `${name} out: ratios ${out.lowest.toFixed(3)}..${out.highest.toFixed(3)}`);
    const squash = drag(`${name} in`, mesh, handle, -DRAG, 0);
    assert.ok(squash.change < -0.06 && squash.change > -0.075, `${name} in: ${(squash.change * 100).toFixed(2)}%`);
    assert.ok(squash.lowest > 0 && squash.lowest < 0.1, `${name} in: lowest ratio ${squash.lowest.toFixed(3)}`);
  }
  // The diagonal push, measured in task 3: one triangle of the grid flips, by a ratio of -0.030 (-0.0319).
  const mesh = grid(25, 96);
  const diagonal = drag('grid in diagonally', mesh, vertexAt(mesh, 96, 48), -13.6, 13.6);
  assert.equal(diagonal.flipped, 1, 'grid in diagonally: triangles flipped');
  assert.ok(diagonal.lowest < -0.025 && diagonal.lowest > -0.035, `grid in diagonally: lowest ratio ${diagonal.lowest.toFixed(4)}`);
});

test('a bend pin turned 30 degrees rotates its one-ring rigidly and turns the mesh near it', () => {
  const mesh = grid(25, 96);
  const centre = vertexAt(mesh, 48, 48);
  const far = vertexAt(mesh, 0, 0);
  const ring = oneRing(mesh, centre);
  assert.equal(ring.length, 6);
  const out = solve(
    prepare(mesh.vertices, mesh.triangles, [{ vertex: centre, kind: 'bend' }, { vertex: far, kind: 'fixed' }]),
    [pose(48, 48, Math.PI / 6, 1), pose(0, 0)],
  );
  assert.equal(out[2 * centre], 48);
  assert.equal(out[2 * centre + 1], 48);
  // cos 30 = sqrt(3) / 2, sin 30 = 1 / 2.
  const c = Math.sqrt(3) / 2;
  const s = 0.5;
  for (const v of ring) {
    const [x, y] = restOf(mesh, v);
    const ex = 48 + c * (x - 48) - s * (y - 48);
    const ey = 48 + s * (x - 48) + c * (y - 48);
    assert.ok(Math.abs(out[2 * v] - ex) <= 1e-12 && Math.abs(out[2 * v + 1] - ey) <= 1e-12, `ring vertex ${v}`);
  }
  // The triangles just outside the ring (touching it, not the pin) turn the same way: clockwise, by
  // a third of the ring's 30 degrees or more, a little beyond it at most (measured 19.6 to 31.1,
  // mean 26.3: the far fixed pin holds the mesh back, so the turn fades outwards).
  const inRing = new Set(ring);
  const turns: number[] = [];
  for (let t = 0; t < mesh.triangles.length / 3; t++) {
    const corners = [mesh.triangles[3 * t], mesh.triangles[3 * t + 1], mesh.triangles[3 * t + 2]];
    if (corners.includes(centre) || !corners.some((v) => inRing.has(v))) continue;
    turns.push(triangleTurn(mesh.vertices, out, mesh.triangles, t));
  }
  assert.equal(turns.length, 18);
  const degrees = turns.map((turn) => (turn * 180) / Math.PI);
  const mean = degrees.reduce((sum, a) => sum + a, 0) / degrees.length;
  assert.ok(degrees.every((a) => a >= 10 && a <= 35), `turns ${degrees.map((a) => a.toFixed(1)).join(', ')}`);
  assert.ok(mean >= 20, `mean turn ${mean.toFixed(2)} degrees`);
});

test('a bend pin scales its one-ring about the pin', () => {
  const mesh = grid(9, 32);
  const centre = vertexAt(mesh, 12, 16);
  const [rotation, scale] = [-0.4, 1.5];
  const [px, py] = [14.5, 15.25];
  const out = solve(
    prepare(mesh.vertices, mesh.triangles, [{ vertex: centre, kind: 'bend' }, { vertex: vertexAt(mesh, 32, 32), kind: 'fixed' }]),
    [pose(px, py, rotation, scale), pose(0, 0)],
  );
  for (const v of oneRing(mesh, centre)) {
    const [x, y] = restOf(mesh, v);
    const ex = px + scale * (Math.cos(rotation) * (x - 12) - Math.sin(rotation) * (y - 16));
    const ey = py + scale * (Math.sin(rotation) * (x - 12) + Math.cos(rotation) * (y - 16));
    assert.ok(Math.abs(out[2 * v] - ex) <= 1e-12 && Math.abs(out[2 * v + 1] - ey) <= 1e-12, `ring vertex ${v}`);
  }
});

test('a mesh part without pins keeps its rest position exactly', () => {
  const mesh = twoParts();
  const half = mesh.vertices.length / 2;
  const pins: Pin[] = [
    { vertex: vertexAt(mesh, 0, 0), kind: 'fixed' },
    { vertex: vertexAt(mesh, 0, 32), kind: 'fixed' },
    { vertex: vertexAt(mesh, 32, 16), kind: 'position' },
  ];
  const out = solve(prepare(mesh.vertices, mesh.triangles, pins), [pose(0, 0), pose(0, 0), pose(36, 22)]);
  assert.deepEqual(Array.from(out.subarray(half)), Array.from(mesh.vertices.subarray(half)));
  assert.ok(maxDeviation(out.subarray(0, half), mesh.vertices.subarray(0, half)) > 1);
});

test('solve carries no state and its arithmetic is pinned by a digest', () => {
  const mesh = lShape(25, 96);
  const pins: Pin[] = [
    { vertex: vertexAt(mesh, 0, 0), kind: 'fixed' },
    { vertex: vertexAt(mesh, 96, 96), kind: 'position' },
    { vertex: vertexAt(mesh, 32, 64), kind: 'bend' },
  ];
  const solver = prepare(mesh.vertices, mesh.triangles, pins);
  const posesA = [pose(0, 0), pose(110.5, 80.25), pose(36, 60, 0.3, 1.1)];
  const posesB = [pose(0, 0), pose(70, 120), pose(20, 70, -0.8, 0.9)];
  const first = solve(solver, posesA);
  const again = solve(solver, posesA);
  solve(solver, posesB);
  const afterOther = solve(solver, posesA);
  const fresh = solve(prepare(mesh.vertices, mesh.triangles, pins), posesA);
  assert.deepEqual(bytesOf(again), bytesOf(first));
  assert.deepEqual(bytesOf(afterOther), bytesOf(first));
  assert.deepEqual(bytesOf(fresh), bytesOf(first));
  // Recorded from this implementation: it locks the arithmetic (a change in any operation or its
  // order shows here), it is not an independent expected value.
  assert.equal(digest(first), '8a01c5538bd953c9e9f1b08e58568ad5b964cf84b31e51c63358f9ba16791607');
});

test('prepare keeps its own copy of the mesh', () => {
  const mesh = grid(9, 32);
  const vertices = Float64Array.from(mesh.vertices);
  const vertex = vertexAt(mesh, 16, 16);
  const solver = prepare(vertices, mesh.triangles, [{ vertex, kind: 'position' }]);
  vertices.fill(0);
  const out = solve(solver, [pose(17, 18)]);
  assert.ok(maxDeviation(out, translated(mesh.vertices, 1, 2)) <= 1e-12);
});

test('bad pins and poses throw bad_pose naming the pin', () => {
  const mesh = grid(9, 32);
  const n = mesh.vertices.length / 2;
  const centre = vertexAt(mesh, 16, 16);
  const ring = oneRing(mesh, centre);
  const other = vertexAt(mesh, 24, 16); // shares the one-ring vertex (20, 16) with the centre
  const fixed: Pin = { vertex: 0, kind: 'fixed' };
  const make = (pins: unknown[]) => () => prepare(mesh.vertices, mesh.triangles, pins as Pin[]);
  assertBadPose(make([fixed, { vertex: 0, kind: 'position' }]), /pin 1\b.*pin 0\b/);
  for (const vertex of [-1, n, 2.5, NaN, '3']) assertBadPose(make([fixed, { vertex, kind: 'position' }]), /pin 1\b/);
  assertBadPose(make([fixed, { vertex: 5, kind: 'twist' }]), /pin 1\b/);
  assertBadPose(make([fixed, null]), /pin 1\b/);
  assertBadPose(make([{ vertex: centre, kind: 'bend' }, { vertex: other, kind: 'bend' }]), /pin 1\b.*pin 0\b/);
  assertBadPose(make([{ vertex: ring[0], kind: 'position' }, { vertex: centre, kind: 'bend' }]), /pin 1\b.*pin 0\b/);
  assertBadPose(make([{ vertex: centre, kind: 'bend' }, { vertex: ring[2], kind: 'fixed' }]), /pin 0\b.*pin 1\b/);

  const solver = prepare(mesh.vertices, mesh.triangles, [fixed, { vertex: centre, kind: 'bend' }, { vertex: 80, kind: 'position' }]);
  assertBadPose(() => solve(solver, [pose(0, 0), pose(16, 16)]), /3 poses/);
  assertBadPose(() => solve(solver, [pose(0, 0), pose(16, 16), pose(1, 2), pose(3, 4)]), /3 poses/);
  assertBadPose(() => solve(solver, [pose(0, 0), pose(16, 16), pose(Infinity, 2)]), /pin 2\b/);
  assertBadPose(() => solve(solver, [pose(0, 0), pose(16, 16, NaN, 1), pose(1, 2)]), /pin 1\b/);
  assertBadPose(() => solve(solver, [pose(0, 0), pose(16, 16, 0, Infinity), pose(1, 2)]), /pin 1\b/);
  assertBadPose(() => solve(solver, [pose(0, 0), null as unknown as PinPose, pose(1, 2)]), /pin 1\b/);
  // A position pin ignores rotation and scale, a fixed pin its whole pose.
  solve(solver, [null as unknown as PinPose, pose(16, 16), pose(1, 2, NaN, NaN)]);
});

// Two n x n grids, the second's top-left corner on the first's bottom-right one: two pieces of
// triangles sharing the single vertex n * n - 1.
function joinedAtCorner(n: number, size: number): Mesh {
  const a = grid(n, size);
  const b = grid(n, size, size, size);
  const joint = n * n - 1;
  const vertices = new Float64Array(a.vertices.length + b.vertices.length - 2);
  vertices.set(a.vertices);
  vertices.set(b.vertices.subarray(2), a.vertices.length);
  const triangles = new Uint32Array(a.triangles.length + b.triangles.length);
  triangles.set(a.triangles);
  triangles.set(b.triangles.map((v) => (v === 0 ? joint : joint + v)), a.triangles.length);
  return { vertices, triangles };
}

test('pins that leave a part free to turn about a single vertex throw bad_pose', () => {
  // Two triangles meeting only at vertex 2 (a bow tie); two pins on the lower one leave the upper
  // one free to turn and scale about vertex 2.
  const vertices = new Float64Array([0, 0, 10, 0, 5, 10, 0, 20, 10, 20]);
  const triangles = new Uint32Array([0, 1, 2, 2, 3, 4]);
  assertBadPose(() => prepare(vertices, triangles, [{ vertex: 0, kind: 'fixed' }, { vertex: 1, kind: 'fixed' }]), /vertex 2\b/);
  // Two pins on each side hold it.
  const out = solve(
    prepare(vertices, triangles, [0, 1, 3, 4].map((vertex) => ({ vertex, kind: 'fixed' as const }))),
    [pose(0, 0), pose(0, 0), pose(0, 0), pose(0, 0)],
  );
  assert.ok(maxDeviation(out, vertices) <= 1e-12);

  // The same on two 60 x 60 grids: refused whatever the mesh size (rounding leaves the zero pivots of
  // so large a singular system well above any fixed tolerance).
  const big = joinedAtCorner(60, 177);
  assertBadPose(() => prepare(big.vertices, big.triangles, [{ vertex: 0, kind: 'fixed' }, { vertex: 1, kind: 'fixed' }]), /vertex 3599\b/);
  // One pin on the second piece holds it together with the shared vertex.
  const small = joinedAtCorner(9, 32);
  const last = small.vertices.length / 2 - 1;
  const held = solve(
    prepare(small.vertices, small.triangles, [{ vertex: 0, kind: 'fixed' }, { vertex: 1, kind: 'fixed' }, { vertex: last, kind: 'fixed' }]),
    [pose(0, 0), pose(0, 0), pose(0, 0)],
  );
  assert.ok(maxDeviation(held, small.vertices) <= 1e-9);
});

test('an ill-conditioned but solvable pin set is solved, not refused', () => {
  // A 3000 x 2 strip held by two neighbouring vertices at one end: a lever 3000 times the pins'
  // spacing, badly conditioned (smallest pivot near 1e-11 of its diagonal) but positive definite.
  // Rounding costs accuracy at the far end (measured 0.21 px), not the answer.
  const length = 3000;
  const vertices = new Float64Array(4 * length);
  for (let c = 0; c < length; c++) {
    vertices[2 * c] = c;
    vertices[2 * (length + c)] = c;
    vertices[2 * (length + c) + 1] = 1;
  }
  const triangles: number[] = [];
  for (let c = 0; c < length - 1; c++) triangles.push(c, c + 1, length + c + 1, c, length + c + 1, length + c);
  const out = solve(prepare(vertices, Uint32Array.from(triangles), [{ vertex: 0, kind: 'fixed' }, { vertex: 1, kind: 'fixed' }]), [pose(0, 0), pose(0, 0)]);
  assert.ok(maxDeviation(out, vertices) <= 1, `deviation ${maxDeviation(out, vertices)}`);
});

test('prepare rejects malformed meshes with RangeError', () => {
  const vertices = new Float64Array([0, 0, 10, 0, 0, 10]);
  assert.throws(() => prepare(new Float64Array([0, 0, 1]), new Uint32Array(0), []), RangeError);
  assert.throws(() => prepare(new Float64Array([0, NaN, 10, 0, 0, 10]), new Uint32Array([0, 1, 2]), []), RangeError);
  assert.throws(() => prepare(vertices, new Uint32Array([0, 1]), []), RangeError);
  assert.throws(() => prepare(vertices, new Uint32Array([0, 1, 3]), []), RangeError);
  assert.throws(() => prepare(vertices, new Uint32Array([0, 1, 1]), []), RangeError);
  assert.throws(() => prepare(new Float64Array([0, 0, 10, 0, 10, 0]), new Uint32Array([0, 1, 2]), []), RangeError);
});

test('a malformed mesh is a RangeError with code bad_mesh, the code render.ts reports as bad_document', () => {
  assert.throws(() => prepare(new Float64Array([0, 0, 10, 0, 0, 10]), new Uint32Array([0, 1, 3]), []),
    (error: unknown) => error instanceof RangeError && (error as { code?: unknown }).code === 'bad_mesh');
});

test('a factorisation that breaks down in either step is bad_pose naming the vertex, never a raw not_positive_definite', async () => {
  // Breakdown cannot be produced through prepare() on purpose (the pieces are held, so both systems are
  // positive definite in exact arithmetic): factorHeld is tested on a matrix that is not, and prepare()
  // is checked to factor both steps through it.
  const indefinite = csrFromTriplets(2, 2, [0, 0, 1, 1], [0, 1, 0, 1], [1, 2, 2, 1]);
  const free = Int32Array.from([7, 9]);
  for (const [stride, vertex] of [[1, 9], [2, 7]] as const) {
    assert.throws(() => factorHeld(indefinite, Int32Array.from([0, 1]), free, stride), (error: unknown) => {
      assert.equal((error as { code?: unknown }).code, 'bad_pose');
      assert.match((error as Error).message, new RegExp(`near vertex ${vertex} too loosely`));
      return true;
    });
  }
  const { readFile } = await import('node:fs/promises');
  const source = await readFile(new URL('../engine/arap.ts', import.meta.url), 'utf8');
  assert.equal(source.match(/factorLdlt\(/g)?.length, 1, 'factorLdlt is called only inside factorHeld');
  assert.match(source, /step2 = factorHeld\(h, order, free, 1\)/);
  assert.match(source, /step1 = factorHeld\(g, pairs, free, 2\)/);
});
