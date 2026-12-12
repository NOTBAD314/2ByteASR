import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';

import { mlsRigid } from '../engine/mls.ts';

// Canvas pixels, y down. Expected positions come from the geometry, never from the function.

// An n x n lattice of points over [0, size]^2 plus a few off-lattice points.
function points(n: number, size: number): Float64Array {
  const out: number[] = [];
  for (let row = 0; row < n; row++) for (let col = 0; col < n; col++) out.push((col * size) / (n - 1), (row * size) / (n - 1));
  out.push(3.3, 7.7, 51.25, 12.5, 99.9, 0.1);
  return Float64Array.from(out);
}

const FROM = new Float64Array([10, 10, 90, 15, 50, 80, 20, 60]);

function maxDeviation(actual: Float64Array, expected: Float64Array): number {
  assert.equal(actual.length, expected.length);
  let worst = 0;
  for (let i = 0; i < actual.length; i++) worst = Math.max(worst, Math.abs(actual[i] - expected[i]));
  return worst;
}

function translated(values: Float64Array, dx: number, dy: number): Float64Array {
  return values.map((v, i) => v + (i % 2 === 0 ? dx : dy));
}

function rotated(values: Float64Array, cx: number, cy: number, angle: number): Float64Array {
  const c = Math.cos(angle);
  const s = Math.sin(angle);
  const out = new Float64Array(values.length);
  for (let i = 0; i < values.length; i += 2) {
    out[i] = cx + c * (values[i] - cx) - s * (values[i + 1] - cy);
    out[i + 1] = cy + s * (values[i] - cx) + c * (values[i + 1] - cy);
  }
  return out;
}

function assertBadPose(run: () => unknown): void {
  assert.throws(run, (error: unknown) => {
    assert.equal((error as { code?: unknown }).code, 'bad_pose');
    return true;
  });
}

function digest(values: Float64Array): string {
  const bytes = new Uint8Array(values.length * 8);
  const view = new DataView(bytes.buffer);
  for (let i = 0; i < values.length; i++) view.setFloat64(8 * i, values[i], true);
  return createHash('sha256').update(bytes).digest('hex');
}

test('controls at rest leave every vertex where it is', () => {
  const vertices = points(21, 100);
  const out = mlsRigid(vertices, FROM, Float64Array.from(FROM));
  assert.notEqual(out, vertices);
  assert.ok(maxDeviation(out, vertices) <= 1e-12, `deviation ${maxDeviation(out, vertices)}`);
});

test('a vertex at a control point lands exactly on its target', () => {
  const vertices = new Float64Array([10, 10, 33, 44, 50, 80, 20, 60]);
  const to = new Float64Array([12.1, 9.7, 95.3, 20.2, 41.9, 77.7, 22.2, 66.6]);
  const out = mlsRigid(vertices, FROM, to);
  assert.equal(out[0], 12.1);
  assert.equal(out[1], 9.7);
  assert.equal(out[4], 41.9);
  assert.equal(out[5], 77.7);
  assert.equal(out[6], 22.2);
  assert.equal(out[7], 66.6);
  assert.ok(Number.isFinite(out[2]) && Number.isFinite(out[3]));
});

test('translating every control translates every vertex', () => {
  const vertices = points(21, 100);
  const out = mlsRigid(vertices, FROM, translated(FROM, -17.5, 23.25));
  assert.ok(maxDeviation(out, translated(vertices, -17.5, 23.25)) <= 1e-9);
});

test('rotating every control about a point rotates every vertex', () => {
  const vertices = points(21, 100);
  for (const angle of [0.6, -2.4, Math.PI]) {
    const out = mlsRigid(vertices, FROM, rotated(FROM, 40, -25, angle));
    const expected = rotated(vertices, 40, -25, angle);
    assert.ok(maxDeviation(out, expected) <= 1e-9, `angle ${angle}: deviation ${maxDeviation(out, expected)}`);
  }
});

test('no controls copy the input; one control translates it', () => {
  const vertices = points(5, 40);
  const copy = mlsRigid(vertices, new Float64Array(0), new Float64Array(0));
  assert.notEqual(copy, vertices);
  assert.deepEqual(Array.from(copy), Array.from(vertices));
  const moved = mlsRigid(vertices, new Float64Array([20, 20]), new Float64Array([25.5, 14]));
  assert.ok(maxDeviation(moved, translated(vertices, 5.5, -6)) <= 1e-12);
  assert.equal(moved[2 * 12], 25.5); // vertex 12 is the lattice centre (20, 20)
  assert.equal(moved[2 * 12 + 1], 14);
});

test('dragging one of several controls moves nearby vertices more than far ones', () => {
  const from = new Float64Array([0, 0, 100, 0, 0, 100, 100, 100]);
  const to = new Float64Array([0, 0, 100, 0, 0, 100, 110, 110]);
  const out = mlsRigid(new Float64Array([90, 90, 10, 10]), from, to);
  const near = Math.hypot(out[0] - 90, out[1] - 90);
  const far = Math.hypot(out[2] - 10, out[3] - 10);
  assert.ok(near > 5 && near < 15, `near ${near}`);
  assert.ok(far < near / 10, `far ${far}`);
});

test('malformed controls throw bad_pose', () => {
  const vertices = points(3, 10);
  assertBadPose(() => mlsRigid(vertices, FROM, FROM.subarray(0, 6)));
  assertBadPose(() => mlsRigid(vertices, new Float64Array([1, 2, 3]), new Float64Array([1, 2, 3])));
  assertBadPose(() => mlsRigid(vertices, new Float64Array([1, NaN]), new Float64Array([1, 2])));
  assertBadPose(() => mlsRigid(vertices, new Float64Array([1, 2]), new Float64Array([Infinity, 2])));
  assert.throws(() => mlsRigid(new Float64Array([1, 2, 3]), FROM, FROM), RangeError);
});

test('mlsRigid is deterministic and its arithmetic is pinned by a digest', () => {
  const vertices = points(21, 100);
  const to = new Float64Array([14, 8, 96, 30, 41, 88, 12, 57]);
  const first = mlsRigid(vertices, FROM, to);
  mlsRigid(vertices, FROM, rotated(FROM, 0, 0, 1));
  assert.deepEqual(Array.from(mlsRigid(vertices, FROM, to)), Array.from(first));
  // Recorded from this implementation: it locks the arithmetic (a change in any operation or its
  // order shows here), it is not an independent expected value.
  assert.equal(digest(first), 'e8d1c474949d462158df17ed484ef7e7fc5245483fbc500a487ccbf6cf615b96');
});
