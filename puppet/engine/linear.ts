// Sparse symmetric positive definite systems for the deformation solvers, solved directly so that a
// result is the same bits on every machine: no iteration and no tolerance-dependent stopping rule.
//
// The unknowns are put in a fixed order (reverse Cuthill-McKee, ties broken by degree and then by
// index) and A = L D L^T is factored in envelope ("profile") storage: row k of L keeps the columns
// from the first nonzero of row k of the reordered A up to k - 1. The fill-in of an L D L^T factor
// stays inside that envelope, so it is allocated once. Every loop runs in a fixed order and uses
// only + - * /.
//
// CsrMatrix: compressed sparse rows, columns ascending within a row, no duplicates. Symmetric
// matrices store both triangles; reverseCuthillMcKee reads the pattern (which must be symmetric)
// and factorLdlt reads the diagonal and the entries left of it in the new order.

export type CsrMatrix = {
  rows: number;
  columns: number;
  rowStart: Int32Array; // rows + 1 offsets into columnIndex and values
  columnIndex: Int32Array;
  values: Float64Array;
};

export type LdltFactor = {
  size: number;
  order: Int32Array; // order[k] is the original index of the k-th unknown
  first: Int32Array; // first column (new order) kept in row k
  start: Int32Array; // size + 1 offsets of the rows in lower
  lower: Float64Array; // L below the diagonal; row k holds columns first[k] .. k - 1
  diagonal: Float64Array; // D
};

// A pivot at or below this fraction of its diagonal entry is refused as not positive definite. This
// guards against breakdown (a zero, negative or NaN pivot, or one lost in rounding); it is not a
// singularity test: rounding leaves a singular system's zero pivots anywhere from 0 to above 1e-11
// of the diagonal, growing with the system, while a positive definite one can legitimately go as
// low as one over its condition number (1e-9 for a 1100 x 2 strip held at one end). Callers rule
// singularity out from the structure of the problem (arap.ts checks the mesh's pieces).
export const PIVOT_TOLERANCE = 1e-14;

type NotPositiveDefinite = Error & { code: 'not_positive_definite'; row: number };

function notPositiveDefinite(row: number): NotPositiveDefinite {
  const error = new Error(`matrix is not positive definite (pivot of row ${row})`) as NotPositiveDefinite;
  error.code = 'not_positive_definite';
  error.row = row;
  return error;
}

function isCount(n: number): boolean {
  return Number.isInteger(n) && n >= 0;
}

// The matrix with entry (rowIndex[t], columnIndex[t]) += values[t] for every t. Duplicates are
// summed in the order given, so the same triplets give the same bits.
export function csrFromTriplets(rows: number, columns: number, rowIndex: ArrayLike<number>,
                                columnIndex: ArrayLike<number>, values: ArrayLike<number>): CsrMatrix {
  if (!isCount(rows) || !isCount(columns)) throw new RangeError(`matrix size ${rows}x${columns} is not two counts`);
  const count = rowIndex.length;
  if (columnIndex.length !== count || values.length !== count) throw new RangeError('triplet arrays differ in length');
  const rowEnd = new Int32Array(rows + 1);
  for (let t = 0; t < count; t++) {
    const r = rowIndex[t];
    const c = columnIndex[t];
    if (!(Number.isInteger(r) && r >= 0 && r < rows && Number.isInteger(c) && c >= 0 && c < columns)) {
      throw new RangeError(`triplet ${t} (${r}, ${c}) is outside ${rows}x${columns}`);
    }
    rowEnd[r + 1]++;
  }
  for (let r = 0; r < rows; r++) rowEnd[r + 1] += rowEnd[r];
  // Triplet numbers bucketed by row, keeping their order.
  const byRow = new Int32Array(count);
  const fill = rowEnd.slice(0, rows);
  for (let t = 0; t < count; t++) byRow[fill[rowIndex[t]]++] = t;
  const rowStart = new Int32Array(rows + 1);
  const outColumns: number[] = [];
  const outValues: number[] = [];
  for (let r = 0; r < rows; r++) {
    const entries = Array.from(byRow.subarray(rowEnd[r], rowEnd[r + 1]));
    entries.sort((a, b) => columnIndex[a] - columnIndex[b] || a - b);
    let k = 0;
    while (k < entries.length) {
      const c = columnIndex[entries[k]];
      let sum = values[entries[k]];
      k++;
      while (k < entries.length && columnIndex[entries[k]] === c) {
        sum += values[entries[k]];
        k++;
      }
      outColumns.push(c);
      outValues.push(sum);
    }
    rowStart[r + 1] = outColumns.length;
  }
  return { rows, columns, rowStart, columnIndex: Int32Array.from(outColumns), values: Float64Array.from(outValues) };
}

// A x as a new array.
export function multiply(matrix: CsrMatrix, x: ArrayLike<number>): Float64Array {
  if (x.length !== matrix.columns) throw new RangeError(`vector has ${x.length} entries for ${matrix.columns} columns`);
  const { rowStart, columnIndex, values } = matrix;
  const y = new Float64Array(matrix.rows);
  for (let r = 0; r < matrix.rows; r++) {
    let sum = 0;
    for (let p = rowStart[r]; p < rowStart[r + 1]; p++) sum += values[p] * x[columnIndex[p]];
    y[r] = sum;
  }
  return y;
}

function checkSquare(matrix: CsrMatrix): void {
  if (matrix.rows !== matrix.columns) throw new RangeError(`matrix is ${matrix.rows}x${matrix.columns}, not square`);
}

// Reverse Cuthill-McKee order of a square matrix with a symmetric pattern: order[k] is the original
// index placed k-th. Each connected part starts from a pseudo-peripheral node (George and Liu:
// repeated breadth-first searches from the part's lowest index, moving to the lowest-degree node of
// the last level while that lengthens the search); neighbours are queued by degree, then index.
// Parts follow each other in the order of their lowest index; the whole sequence is then reversed.
export function reverseCuthillMcKee(matrix: CsrMatrix): Int32Array {
  checkSquare(matrix);
  const n = matrix.rows;
  const { rowStart, columnIndex } = matrix;
  const degree = new Int32Array(n);
  for (let i = 0; i < n; i++) {
    for (let p = rowStart[i]; p < rowStart[i + 1]; p++) if (columnIndex[p] !== i) degree[i]++;
  }
  const byDegree = (a: number, b: number): number => degree[a] - degree[b] || a - b;
  const placed = new Uint8Array(n);
  const order = new Int32Array(n);
  let count = 0;
  const queue = new Int32Array(n);
  const seen = new Int32Array(n);
  let stamp = 0;
  // Breadth-first search from root over unplaced nodes, left in queue; returns the number of levels
  // after the first and the bounds of the last level in queue.
  const search = (root: number): { depth: number; from: number; to: number } => {
    stamp++;
    queue[0] = root;
    seen[root] = stamp;
    let from = 0;
    let to = 1;
    let depth = 0;
    for (;;) {
      let tail = to;
      for (let h = from; h < to; h++) {
        const node = queue[h];
        for (let p = rowStart[node]; p < rowStart[node + 1]; p++) {
          const next = columnIndex[p];
          if (placed[next] === 0 && seen[next] !== stamp) {
            seen[next] = stamp;
            queue[tail++] = next;
          }
        }
      }
      if (tail === to) return { depth, from, to };
      from = to;
      to = tail;
      depth++;
    }
  };
  for (let seed = 0; seed < n; seed++) {
    if (placed[seed] !== 0) continue;
    let root = seed;
    let level = search(root);
    for (;;) {
      let candidate = queue[level.from];
      for (let h = level.from + 1; h < level.to; h++) if (byDegree(queue[h], candidate) < 0) candidate = queue[h];
      const next = search(candidate);
      if (next.depth <= level.depth) break;
      root = candidate;
      level = next;
    }
    let head = count;
    order[count++] = root;
    placed[root] = 1;
    const neighbours: number[] = [];
    while (head < count) {
      const node = order[head++];
      neighbours.length = 0;
      for (let p = rowStart[node]; p < rowStart[node + 1]; p++) {
        const next = columnIndex[p];
        if (placed[next] === 0) {
          placed[next] = 1;
          neighbours.push(next);
        }
      }
      neighbours.sort(byDegree);
      for (const next of neighbours) order[count++] = next;
    }
  }
  order.reverse();
  return order;
}

// L D L^T of the symmetric positive definite matrix taken in the given order (a permutation of
// 0 .. n - 1). Throws an Error with code 'not_positive_definite' and `row` (an original index) at
// the first pivot that is not above PIVOT_TOLERANCE times its diagonal entry.
export function factorLdlt(matrix: CsrMatrix, order: Int32Array): LdltFactor {
  checkSquare(matrix);
  const n = matrix.rows;
  if (order.length !== n) throw new RangeError(`order has ${order.length} entries for ${n} unknowns`);
  const position = new Int32Array(n).fill(-1);
  for (let k = 0; k < n; k++) {
    const original = order[k];
    if (!(Number.isInteger(original) && original >= 0 && original < n) || position[original] !== -1) {
      throw new RangeError('order is not a permutation of the unknowns');
    }
    position[original] = k;
  }
  const { rowStart, columnIndex, values } = matrix;
  const first = new Int32Array(n);
  const start = new Int32Array(n + 1);
  for (let k = 0; k < n; k++) {
    const r = order[k];
    let lowest = k;
    for (let p = rowStart[r]; p < rowStart[r + 1]; p++) lowest = Math.min(lowest, position[columnIndex[p]]);
    first[k] = lowest;
    start[k + 1] = start[k] + (k - lowest);
  }
  const lower = new Float64Array(start[n]);
  const diagonal = new Float64Array(n);
  const original = new Float64Array(n); // diagonal of A in the new order
  for (let k = 0; k < n; k++) {
    const r = order[k];
    for (let p = rowStart[r]; p < rowStart[r + 1]; p++) {
      const j = position[columnIndex[p]];
      if (j < k) lower[start[k] + j - first[k]] = values[p];
      else if (j === k) original[k] = values[p];
    }
  }
  // Row by row: g_j = A_kj - sum_m g_m L_jm (m < j) is L_kj D_j, kept in place of L_kj until the
  // row is done; then L_kj = g_j / D_j and D_k = A_kk - sum_j g_j L_kj.
  for (let k = 0; k < n; k++) {
    const fk = first[k];
    const sk = start[k] - fk; // lower[sk + j] is entry (k, j)
    for (let j = fk; j < k; j++) {
      const fj = first[j];
      const sj = start[j] - fj;
      let sum = lower[sk + j];
      for (let m = fk > fj ? fk : fj; m < j; m++) sum -= lower[sk + m] * lower[sj + m];
      lower[sk + j] = sum;
    }
    let pivot = original[k];
    for (let j = fk; j < k; j++) {
      const g = lower[sk + j];
      const l = g / diagonal[j];
      pivot -= g * l;
      lower[sk + j] = l;
    }
    if (!(pivot > PIVOT_TOLERANCE * original[k])) throw notPositiveDefinite(order[k]);
    diagonal[k] = pivot;
  }
  return { size: n, order: Int32Array.from(order), first, start, lower, diagonal };
}

// x with A x = b for the factored A, as a new array; b is not modified.
export function solveLdlt(factor: LdltFactor, b: ArrayLike<number>): Float64Array {
  const { size, order, first, start, lower, diagonal } = factor;
  if (b.length !== size) throw new RangeError(`right-hand side has ${b.length} entries for ${size} unknowns`);
  const y = new Float64Array(size);
  for (let k = 0; k < size; k++) y[k] = b[order[k]];
  for (let k = 0; k < size; k++) {
    const sk = start[k] - first[k];
    let sum = y[k];
    for (let j = first[k]; j < k; j++) sum -= lower[sk + j] * y[j];
    y[k] = sum;
  }
  for (let k = 0; k < size; k++) y[k] /= diagonal[k];
  for (let k = size - 1; k >= 0; k--) {
    const sk = start[k] - first[k];
    const xk = y[k];
    for (let j = first[k]; j < k; j++) y[j] -= lower[sk + j] * xk;
  }
  const x = new Float64Array(size);
  for (let k = 0; k < size; k++) x[order[k]] = y[k];
  return x;
}
