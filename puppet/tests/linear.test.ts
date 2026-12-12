import { test } from 'node:test';
import assert from 'node:assert/strict';

import { csrFromTriplets, factorLdlt, multiply, reverseCuthillMcKee, solveLdlt } from '../engine/linear.ts';
import type { CsrMatrix } from '../engine/linear.ts';

// Every expected value here is hand-computed or follows from the problem (a manufactured solution,
// a discrete harmonic function), never from running the solver.

function fromDense(rows: number[][]): CsrMatrix {
  const r: number[] = [];
  const c: number[] = [];
  const v: number[] = [];
  for (let i = 0; i < rows.length; i++) {
    for (let j = 0; j < rows[i].length; j++) {
      if (rows[i][j] !== 0) {
        r.push(i);
        c.push(j);
        v.push(rows[i][j]);
      }
    }
  }
  return csrFromTriplets(rows.length, rows[0].length, r, c, v);
}

function identity(n: number): Int32Array {
  const order = new Int32Array(n);
  for (let i = 0; i < n; i++) order[i] = i;
  return order;
}

function maxAbs(values: ArrayLike<number>): number {
  let worst = 0;
  for (let i = 0; i < values.length; i++) worst = Math.max(worst, Math.abs(values[i]));
  return worst;
}

function maxDiff(a: ArrayLike<number>, b: ArrayLike<number>): number {
  assert.equal(a.length, b.length);
  let worst = 0;
  for (let i = 0; i < a.length; i++) worst = Math.max(worst, Math.abs(a[i] - b[i]));
  return worst;
}

function isPermutation(order: Int32Array, n: number): boolean {
  if (order.length !== n) return false;
  const seen = new Uint8Array(n);
  for (const index of order) {
    if (index < 0 || index >= n || seen[index]) return false;
    seen[index] = 1;
  }
  return true;
}

// Deterministic pseudo-random numbers in [0, 1) (a 32-bit linear congruential generator).
function lcg(seed: number): () => number {
  let state = seed >>> 0;
  return () => {
    state = (Math.imul(state, 1664525) + 1013904223) >>> 0;
    return state / 4294967296;
  };
}

// Graph Laplacian of an n x n vertex grid split into triangles (edges right, down and down-right),
// each edge weighted by the number of triangles containing it (1 on the border, 2 inside), with the
// vertices in `held` eliminated (their rows and columns removed): symmetric positive definite.
// `label[v]` renames grid vertex v (a permutation), so the stored order can be scrambled.
function meshLaplacian(n: number, held: Set<number>, label?: Int32Array): { matrix: CsrMatrix; size: number } {
  const map = new Int32Array(n * n).fill(-1);
  let size = 0;
  for (let v = 0; v < n * n; v++) if (!held.has(v)) map[v] = size++;
  const rename = (v: number): number => (label === undefined ? map[v] : label[map[v]]);
  const r: number[] = [];
  const c: number[] = [];
  const w: number[] = [];
  const edge = (a: number, b: number, weight: number): void => {
    if (map[a] >= 0) {
      r.push(rename(a));
      c.push(rename(a));
      w.push(weight);
    }
    if (map[b] >= 0) {
      r.push(rename(b));
      c.push(rename(b));
      w.push(weight);
    }
    if (map[a] >= 0 && map[b] >= 0) {
      r.push(rename(a), rename(b));
      c.push(rename(b), rename(a));
      w.push(-weight, -weight);
    }
  };
  for (let row = 0; row < n; row++) {
    for (let col = 0; col < n; col++) {
      const v = row * n + col;
      if (col + 1 < n) edge(v, v + 1, row === 0 || row === n - 1 ? 1 : 2);
      if (row + 1 < n) edge(v, v + n, col === 0 || col === n - 1 ? 1 : 2);
      if (col + 1 < n && row + 1 < n) edge(v, v + n + 1, 2);
    }
  }
  return { matrix: csrFromTriplets(size, size, r, c, w), size };
}

function bandwidth(matrix: CsrMatrix, order: Int32Array): number {
  const position = new Int32Array(order.length);
  for (let k = 0; k < order.length; k++) position[order[k]] = k;
  let widest = 0;
  for (let i = 0; i < matrix.rows; i++) {
    for (let p = matrix.rowStart[i]; p < matrix.rowStart[i + 1]; p++) {
      widest = Math.max(widest, Math.abs(position[i] - position[matrix.columnIndex[p]]));
    }
  }
  return widest;
}

test('csrFromTriplets sorts each row by column and sums duplicates', () => {
  const m = csrFromTriplets(2, 3, [1, 0, 1, 0, 1], [2, 1, 0, 1, 2], [1, 2, 3, 4, 5]);
  assert.equal(m.rows, 2);
  assert.equal(m.columns, 3);
  assert.deepEqual(Array.from(m.rowStart), [0, 1, 3]);
  assert.deepEqual(Array.from(m.columnIndex), [1, 0, 2]);
  assert.deepEqual(Array.from(m.values), [6, 3, 6]);
  assert.deepEqual(Array.from(multiply(m, [1, 10, 100])), [60, 603]);
  assert.throws(() => csrFromTriplets(2, 2, [2], [0], [1]), RangeError);
  assert.throws(() => csrFromTriplets(2, 2, [0, 1], [0], [1, 2]), RangeError);
});

test('a hand-factored 3x3 system: L, D and the solution', () => {
  // A = L D L^T with D = (4, 19/4, 70/19), L21 = 1/4, L31 = 1/2, L32 = 10/19 (worked by hand).
  const a = fromDense([[4, 1, 2], [1, 5, 3], [2, 3, 6]]);
  const factor = factorLdlt(a, identity(3));
  assert.ok(maxDiff(factor.diagonal, [4, 4.75, 70 / 19]) <= 1e-15);
  assert.ok(maxDiff(factor.lower, [0.25, 0.5, 10 / 19]) <= 1e-15);
  // x = (1, -2, 3) gives b = A x = (8, 0, 14).
  const b = new Float64Array([8, 0, 14]);
  assert.ok(maxDiff(solveLdlt(factor, b), [1, -2, 3]) <= 1e-14);
  assert.ok(maxDiff(solveLdlt(factorLdlt(a, Int32Array.from([2, 1, 0])), b), [1, -2, 3]) <= 1e-14);
  assert.deepEqual(Array.from(b), [8, 0, 14], 'the right-hand side is not modified');
});

test('a 5x5 system gives the manufactured solution in every order', () => {
  const a = fromDense([
    [10, 1, 0, 2, 0],
    [1, 8, 1, 0, 0],
    [0, 1, 9, 1, 3],
    [2, 0, 1, 7, 1],
    [0, 0, 3, 1, 6],
  ]);
  const x = [1, 2, -1, 0.5, -3];
  const b = new Float64Array([13, 16, -15.5, 1.5, -20.5]); // A x, by hand
  assert.deepEqual(Array.from(multiply(a, x)), Array.from(b));
  for (const order of [identity(5), Int32Array.from([3, 0, 4, 1, 2]), reverseCuthillMcKee(a)]) {
    assert.ok(maxDiff(solveLdlt(factorLdlt(a, order), b), x) <= 1e-13, `order ${Array.from(order)}`);
  }
});

test('a 2-D Dirichlet Laplacian reproduces a discrete harmonic function', () => {
  // u(x, y) = x^2 - y^2 + 3x - 2y has zero 5-point Laplacian (second differences 2 and -2), so
  // the interior values solving 4 u - (four neighbours) = 0 with u given on the border are u itself.
  const n = 15; // interior points per side; the border is at 0 and n + 1
  const u = (x: number, y: number): number => x * x - y * y + 3 * x - 2 * y;
  const index = (x: number, y: number): number => (y - 1) * n + (x - 1);
  const r: number[] = [];
  const c: number[] = [];
  const v: number[] = [];
  const b = new Float64Array(n * n);
  for (let y = 1; y <= n; y++) {
    for (let x = 1; x <= n; x++) {
      const i = index(x, y);
      r.push(i);
      c.push(i);
      v.push(4);
      for (const [nx, ny] of [[x - 1, y], [x + 1, y], [x, y - 1], [x, y + 1]]) {
        if (nx < 1 || nx > n || ny < 1 || ny > n) b[i] += u(nx, ny);
        else {
          r.push(i);
          c.push(index(nx, ny));
          v.push(-1);
        }
      }
    }
  }
  const a = csrFromTriplets(n * n, n * n, r, c, v);
  const solution = solveLdlt(factorLdlt(a, reverseCuthillMcKee(a)), b);
  let worst = 0;
  for (let y = 1; y <= n; y++) for (let x = 1; x <= n; x++) worst = Math.max(worst, Math.abs(solution[index(x, y)] - u(x, y)));
  assert.ok(worst <= 1e-10, `max error ${worst}`);
});

test('a mesh-sized system: residual within 1e-9 of the right-hand side', () => {
  // 33 x 33 = 1089 grid vertices, four of them held: 1085 unknowns, about the M1.2 mesh size.
  const n = 33;
  const { matrix, size } = meshLaplacian(n, new Set([0, n - 1, n * (n - 1), n * n - 1]));
  assert.equal(size, 1085);
  const random = lcg(12345);
  const b = new Float64Array(size);
  for (let i = 0; i < size; i++) b[i] = random() * 200 - 100;
  const x = solveLdlt(factorLdlt(matrix, reverseCuthillMcKee(matrix)), b);
  const ax = multiply(matrix, x);
  let residual = 0;
  for (let i = 0; i < size; i++) residual = Math.max(residual, Math.abs(ax[i] - b[i]));
  assert.ok(residual <= 1e-9 * maxAbs(b), `residual ${residual}, |b| ${maxAbs(b)}`);
});

test('reverse Cuthill-McKee is a deterministic permutation that undoes a scrambled numbering', () => {
  const n = 20;
  const random = lcg(777);
  const label = new Int32Array(n * n);
  for (let i = 0; i < label.length; i++) label[i] = i;
  for (let i = label.length - 1; i > 0; i--) {
    const j = Math.floor(random() * (i + 1));
    const t = label[i];
    label[i] = label[j];
    label[j] = t;
  }
  const { matrix, size } = meshLaplacian(n, new Set(), label);
  const order = reverseCuthillMcKee(matrix);
  assert.ok(isPermutation(order, size));
  assert.deepEqual(Array.from(reverseCuthillMcKee(matrix)), Array.from(order));
  // A grid n vertices wide (with diagonals) has a level structure n + 1 wide at most; scrambled,
  // the numbering spans nearly the whole matrix.
  assert.ok(bandwidth(matrix, identity(size)) > 300);
  assert.ok(bandwidth(matrix, order) <= n + 1, `bandwidth ${bandwidth(matrix, order)}`);
});

test('reverse Cuthill-McKee covers disconnected parts and isolated unknowns', () => {
  // Two separate 2x2 blocks and an isolated diagonal entry.
  const a = fromDense([
    [2, 0, -1, 0, 0],
    [0, 3, 0, 0, -1],
    [-1, 0, 2, 0, 0],
    [0, 0, 0, 5, 0],
    [0, -1, 0, 0, 3],
  ]);
  const order = reverseCuthillMcKee(a);
  assert.ok(isPermutation(order, 5));
  const x = [1, -1, 2, 0.25, 4];
  const b = multiply(a, x);
  assert.ok(maxDiff(solveLdlt(factorLdlt(a, order), b), x) <= 1e-14);
});

test('a matrix that is not positive definite is refused with the row it fails at', () => {
  const failsAt = (rows: number[][], order: Int32Array): number => {
    let row = -1;
    assert.throws(() => factorLdlt(fromDense(rows), order), (error: unknown) => {
      const e = error as { code?: unknown; row?: unknown };
      assert.equal(e.code, 'not_positive_definite');
      row = Number(e.row);
      return true;
    });
    return row;
  };
  assert.equal(failsAt([[1, 2], [2, 1]], identity(2)), 1); // indefinite
  assert.equal(failsAt([[1, 1], [1, 1]], identity(2)), 1); // singular
  assert.equal(failsAt([[1, 1], [1, 1]], Int32Array.from([1, 0])), 0); // reported as an original index
  assert.equal(failsAt([[-1]], identity(1)), 0);
  assert.equal(failsAt([[0, 0], [0, 1]], identity(2)), 0);
});

test('factorLdlt checks its arguments', () => {
  const a = fromDense([[2, 1], [1, 2]]);
  assert.throws(() => factorLdlt(a, Int32Array.from([0, 0])), RangeError);
  assert.throws(() => factorLdlt(a, Int32Array.from([0])), RangeError);
  assert.throws(() => factorLdlt(fromDense([[1, 0, 0], [0, 1, 0]]), identity(2)), RangeError);
  assert.throws(() => solveLdlt(factorLdlt(a, identity(2)), new Float64Array(3)), RangeError);
});
