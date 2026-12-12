// Triangle mesh over the visible part of a picture, in the picture's own pixel space: pixel (i, j)
// is the square [i, i+1] x [j, j+1], y down. The same arguments give byte-identical arrays.
//
// generateMesh(alpha, width, height, { threshold, spacing, simplify, anchors }):
// 1. Inside: the pixels with alpha >= threshold.
// 2. Growth: inside grows by margin = ceil(simplify) + 1 px, square (a pixel joins when an inside
//    pixel lies within margin pixels horizontally and vertically), beyond the picture border too.
//    Every inside pixel's square is then at least margin px from the grown mask's edge.
// 3. Contours of the grown mask (contour.ts): inside 4-connected, saddle corners cut by half a
//    pixel, outer rings with positive area, holes negative. A gap up to and including 2 * margin
//    wide, such as a 1-pixel slit, closes; a hole wider than 2 * margin + spacing stays a hole.
//    Each outline (ring) keeps at least 3 vertices, so more than 6666 outlines are too_large at
//    once, before step 4, and so, with simplify 0, are outlines with more than 20000 corners.
// 4. Simplification with tolerance simplify (contour.ts): only cuts into the grown mask, by at
//    most simplify; with the saddle chamfers the edge moves in by less than simplify + 0.36 <
//    margin. So the mesh stays within the grown mask and still covers every inside pixel's
//    square; rings never cross or touch.
// 5. Boundary: each ring edge is split into 2^k equal parts, the fewest that are no longer than
//    1.5 * spacing. Splitting by a power of two keeps every point exactly on the edge, so a split
//    edge is exactly straight for the triangulation.
// 6. Interior: a staggered grid, spacing apart along rows of y = j * spacing * sqrt(3) / 2
//    (odd rows shifted by spacing / 2), anchored at the picture origin; a point is kept when it is
//    inside the shape and at least spacing / 2 from every boundary edge.
// 7. Anchors (x, y pairs): each becomes a vertex at exactly that position; two anchors at the same
//    position count once. Grid points closer than spacing / 4 to an anchor are dropped; boundary
//    vertices never are. An anchor must lie inside the shape and at least 1/64 px from its
//    boundary, and two different anchors at least 1/64 px apart, otherwise bad_mesh.
// 8. Constrained Delaunay triangulation (vendored delaunator and constrainautor) with every
//    boundary edge constrained; triangles outside the outer rings or inside holes are dropped.
//    Kept triangles have positive cross(b - a, c - a) (clockwise on screen with y down) and a
//    twice-area above 1e-9; unused vertices are removed. Vertex order: boundary (ring by ring),
//    anchors (first occurrence order), grid points (row by row).
// Output: vertices and uvs (equal values, separate arrays) as x, y pairs, triangles as index
// triples. No inside pixel: three empty arrays.
//
// Errors carry a code: bad_mesh for bad arguments (sizes that do not match, threshold not 1-255,
// spacing below 2, simplify not 0-64, non-finite values, a misplaced anchor, named by its index),
// too_large for a picture over 16384 px a side or a mesh over 20000 vertices (found early for too
// many outlines or corners, step 3, with a message naming that cause). A broken invariant
// inside the triangulation (not expected) throws a plain Error without a code.

import Delaunator from './vendor/delaunator/index.js';
import Constrainautor from './vendor/constrainautor/Constrainautor.mjs';
import { simplifyRings, traceContours } from './contour.ts';
import type { Ring } from './contour.ts';

export type Mesh = { vertices: Float64Array; uvs: Float64Array; triangles: Uint32Array };
type MeshError = Error & { code: 'bad_mesh' | 'too_large' };

const MAX_SIDE = 16384;
const MAX_VERTICES = 20000;
const MAX_RINGS = Math.floor(MAX_VERTICES / 3); // 6666: every outline keeps at least 3 vertices
const MAX_SIMPLIFY = 64;
const CLEARANCE = 1 / 64; // px: least distance of an anchor from the boundary and from another anchor
const MIN_TWICE_AREA = 1e-9;

function badMesh(reason: string): MeshError {
  const error = new Error(`bad mesh: ${reason}`) as MeshError;
  error.code = 'bad_mesh';
  return error;
}

function tooLarge(reason: string): MeshError {
  const error = new Error(`mesh too large: ${reason}`) as MeshError;
  error.code = 'too_large';
  return error;
}

function tooManyVertices(): MeshError {
  return tooLarge(`the mesh would have more than ${MAX_VERTICES} vertices; use a larger spacing`);
}

export function generateMesh(alpha: Uint8Array, width: number, height: number,
  options: { threshold: number; spacing: number; simplify: number; anchors?: ArrayLike<number> }): Mesh {
  if (!Number.isInteger(width) || !Number.isInteger(height) || width < 1 || height < 1) {
    throw badMesh(`width and height must be whole numbers of at least 1, got ${width} x ${height}`);
  }
  if (width > MAX_SIDE || height > MAX_SIDE) throw tooLarge(`the picture is ${width} x ${height} px; at most ${MAX_SIDE} px a side`);
  if (!(alpha instanceof Uint8Array) || alpha.length !== width * height) {
    const got = alpha instanceof Uint8Array ? `${alpha.length} bytes` : 'something else';
    throw badMesh(`alpha must be a Uint8Array of width * height = ${width * height} bytes, got ${got}`);
  }
  const { threshold, spacing, simplify, anchors } = options ?? ({} as typeof options);
  if (typeof threshold !== 'number' || !(threshold >= 1 && threshold <= 255)) throw badMesh(`threshold must be 1 to 255, got ${threshold}`);
  if (typeof spacing !== 'number' || !(spacing >= 2) || spacing === Infinity) throw badMesh(`spacing must be a finite number of at least 2, got ${spacing}`);
  if (typeof simplify !== 'number' || !(simplify >= 0 && simplify <= MAX_SIMPLIFY)) throw badMesh(`simplify must be 0 to ${MAX_SIMPLIFY}, got ${simplify}`);
  const pins = readAnchors(anchors);

  // Bounds of the inside pixels.
  let x0 = width;
  let x1 = -1;
  let y0 = height;
  let y1 = -1;
  for (let y = 0; y < height; y++) {
    const row = y * width;
    for (let x = 0; x < width; x++) {
      if (alpha[row + x] < threshold) continue;
      if (x < x0) x0 = x;
      if (x > x1) x1 = x;
      if (y < y0) y0 = y;
      y1 = y;
    }
  }
  if (x1 < 0) return emptyMesh(pins, `no pixel has alpha >= ${threshold}`);

  const margin = Math.ceil(simplify) + 1;
  const left = x0 - margin;
  const top = y0 - margin;
  const gw = x1 - x0 + 1 + 2 * margin;
  const gh = y1 - y0 + 1 + 2 * margin;
  const grown = grow(alpha, width, threshold, x0, x1, y0, y1, margin, gw, gh);
  // Bounds checked before simplifying, whose cost grows with the square of the number of outlines.
  // No outline vanishes when simplified (an outer ring keeps every inside pixel, a hole only grows)
  // and each keeps at least 3 vertices; with simplify 0 every traced corner is a boundary vertex.
  const traced = traceContours(grown, gw, gh, MAX_RINGS);
  if (traced.length > MAX_RINGS) {
    throw tooLarge(`the picture has more than ${MAX_RINGS} separate outlines (islands and holes of alpha >= ${threshold}), and each needs at least 3 of the ${MAX_VERTICES} vertices; clean up the alpha or raise the threshold`);
  }
  if (simplify === 0) {
    let corners = 0;
    for (const ring of traced) corners += ring.length / 2;
    if (corners > MAX_VERTICES) {
      throw tooLarge(`the outlines of the picture have ${corners} corners, each a vertex when simplify is 0, more than ${MAX_VERTICES}; use simplify above 0 or a larger spacing`);
    }
  }
  for (const ring of traced) {
    for (let i = 0; i < ring.length; i += 2) {
      ring[i] += left;
      ring[i + 1] += top;
    }
  }
  const rings = simplifyRings(traced, simplify);
  // Cannot happen: every outer ring encloses an inside pixel deeper than simplify. Kept so that a
  // broken invariant gives a clear answer rather than an empty grid below.
  if (rings.length === 0) return emptyMesh(pins, 'every contour vanished when simplified');

  // Boundary vertices, each ring's edges split evenly; next[v] is the following vertex on its ring.
  const px: number[] = [];
  const py: number[] = [];
  const limit = 1.5 * spacing;
  const ringStarts: number[] = [];
  for (const ring of rings) {
    ringStarts.push(px.length);
    const n = ring.length / 2;
    for (let k = 0; k < n; k++) {
      const m = (k + 1) % n;
      const ax = ring[2 * k];
      const ay = ring[2 * k + 1];
      const dx = ring[2 * m] - ax;
      const dy = ring[2 * m + 1] - ay;
      const length = Math.sqrt(dx * dx + dy * dy);
      let parts = 1;
      while (length / parts > limit) parts *= 2;
      px.push(ax);
      py.push(ay);
      for (let i = 1; i < parts; i++) {
        px.push(ax + (dx * i) / parts);
        py.push(ay + (dy * i) / parts);
      }
      if (px.length > MAX_VERTICES) throw tooManyVertices();
    }
  }
  const boundaryCount = px.length;
  ringStarts.push(boundaryCount);
  const next = new Int32Array(boundaryCount);
  for (let r = 0; r + 1 < ringStarts.length; r++) {
    for (let v = ringStarts[r]; v < ringStarts[r + 1]; v++) next[v] = v + 1 < ringStarts[r + 1] ? v + 1 : ringStarts[r];
  }

  const edges = new EdgeGrid(px, py, next, spacing);
  const sweep = new RowSweep(rings);

  // Anchors: inside, clear of the boundary, clear of each other.
  const unique = uniqueAnchors(pins);
  if (boundaryCount + unique.length > MAX_VERTICES) throw tooManyVertices();
  checkAnchors(pins, unique, sweep, edges);
  for (const index of unique) {
    px.push(pins.x[index]);
    py.push(pins.y[index]);
  }
  const anchorEnd = px.length;
  const near = new AnchorIndex(px, py, boundaryCount, anchorEnd);

  // Interior grid points.
  const pitch = (spacing * Math.sqrt(3)) / 2;
  const half = spacing / 2;
  const quarter = spacing / 4;
  let minY = Infinity;
  let maxY = -Infinity;
  for (let v = 0; v < boundaryCount; v++) {
    minY = Math.min(minY, py[v]);
    maxY = Math.max(maxY, py[v]);
  }
  const rowSweep = new RowSweep(rings);
  for (let j = Math.ceil(minY / pitch), last = Math.floor(maxY / pitch); j <= last; j++) {
    const y = j * pitch;
    const xs = rowSweep.crossings(y);
    const shift = (j & 1) * 0.5;
    for (let q = 0; q + 1 < xs.length; q += 2) {
      const lo = xs[q] + half;
      const hi = xs[q + 1] - half;
      if (lo > hi) continue;
      for (let i = Math.ceil(lo / spacing - shift), end = Math.floor(hi / spacing - shift); i <= end; i++) {
        const x = (i + shift) * spacing;
        if (!edges.clear(x, y, half) || near.within(x, y, quarter)) continue;
        px.push(x);
        py.push(y);
        if (px.length > MAX_VERTICES) throw tooManyVertices();
      }
    }
  }

  return triangulate(px, py, boundaryCount, next, anchorEnd);
}

type Anchors = { x: number[]; y: number[] };

// No shape: three empty arrays, unless an anchor was asked for (it is outside the empty shape).
function emptyMesh(pins: Anchors, why: string): Mesh {
  if (pins.x.length > 0) throw badMesh(`anchor 0 (${pins.x[0]}, ${pins.y[0]}) is outside the shape: ${why}`);
  return { vertices: new Float64Array(0), uvs: new Float64Array(0), triangles: new Uint32Array(0) };
}

function readAnchors(anchors: ArrayLike<number> | undefined): Anchors {
  const out: Anchors = { x: [], y: [] };
  if (anchors === undefined || anchors === null) return out;
  const length = (anchors as ArrayLike<number>).length;
  if (!Number.isInteger(length) || length % 2 !== 0) throw badMesh(`anchors must be x, y pairs, got ${String(length)} numbers`);
  for (let k = 0; k < length; k += 2) {
    const x = anchors[k];
    const y = anchors[k + 1];
    if (typeof x !== 'number' || typeof y !== 'number' || !Number.isFinite(x) || !Number.isFinite(y)) {
      throw badMesh(`anchor ${k / 2} (${String(x)}, ${String(y)}) is not a pair of finite numbers`);
    }
    out.x.push(x);
    out.y.push(y);
  }
  return out;
}

// Indices of the first occurrence of each anchor position, in order.
function uniqueAnchors(pins: Anchors): number[] {
  const seen = new Set<string>();
  const unique: number[] = [];
  for (let k = 0; k < pins.x.length; k++) {
    const key = `${pins.x[k]},${pins.y[k]}`; // -0 and 0 give the same key and are === anyway
    if (seen.has(key)) continue;
    seen.add(key);
    unique.push(k);
  }
  return unique;
}

function checkAnchors(pins: Anchors, unique: number[], sweep: RowSweep, edges: EdgeGrid): void {
  // Inside and clear of the boundary; the smallest bad index is named.
  const byY = unique.slice().sort((a, b) => pins.y[a] - pins.y[b] || a - b);
  let bad = -1;
  for (const k of byY) {
    const x = pins.x[k];
    const y = pins.y[k];
    const xs = sweep.crossings(y);
    let crossed = 0;
    while (crossed < xs.length && xs[crossed] < x) crossed++;
    if ((crossed % 2 === 1 && edges.clear(x, y, CLEARANCE)) || (bad >= 0 && bad < k)) continue;
    bad = k;
  }
  if (bad >= 0) {
    throw badMesh(`anchor ${bad} (${pins.x[bad]}, ${pins.y[bad]}) is outside the shape or within 1/64 px of its edge`);
  }
  // Two different anchors closer than CLEARANCE; the first pair in index order is named.
  const byX = unique.slice().sort((a, b) => pins.x[a] - pins.x[b] || a - b);
  let first = -1;
  let second = -1;
  for (let p = 0; p < byX.length; p++) {
    const a = byX[p];
    for (let q = p + 1; q < byX.length && pins.x[byX[q]] - pins.x[a] < CLEARANCE; q++) {
      const b = byX[q];
      const dx = pins.x[b] - pins.x[a];
      const dy = pins.y[b] - pins.y[a];
      if (dx * dx + dy * dy >= CLEARANCE * CLEARANCE) continue;
      const lo = Math.min(a, b);
      const hi = Math.max(a, b);
      if (first < 0 || lo < first || (lo === first && hi < second)) {
        first = lo;
        second = hi;
      }
    }
  }
  if (first >= 0) throw badMesh(`anchors ${first} and ${second} are different but closer than 1/64 px`);
}

// The grown mask over the bounds of the inside pixels widened by margin: two passes of a 1-D
// square dilation (rows, then columns), each a forward and a backward sweep.
function grow(alpha: Uint8Array, width: number, threshold: number, x0: number, x1: number, y0: number, y1: number,
  margin: number, gw: number, gh: number): Uint8Array {
  const rows = y1 - y0 + 1;
  const left = x0 - margin;
  const horizontal = new Uint8Array(gw * rows);
  for (let r = 0; r < rows; r++) {
    const src = (y0 + r) * width + left; // alpha index of grown column 0 in this row
    const dst = r * gw;
    let last = -margin - 1;
    for (let g = margin; g < gw - margin; g++) {
      if (alpha[src + g] >= threshold) last = g;
      if (g - last <= margin) horizontal[dst + g] = 1;
    }
    for (let g = gw - margin; g < gw; g++) if (g - last <= margin) horizontal[dst + g] = 1;
    let nextInside = gw + margin;
    for (let g = gw - margin - 1; g >= margin; g--) {
      if (alpha[src + g] >= threshold) nextInside = g;
      if (nextInside - g <= margin) horizontal[dst + g] = 1;
    }
    for (let g = margin - 1; g >= 0; g--) if (nextInside - g <= margin) horizontal[dst + g] = 1;
  }
  const grown = new Uint8Array(gw * gh);
  const lastRow = new Int32Array(gw).fill(-margin - 1);
  for (let gj = 0; gj < gh; gj++) {
    const r = gj - margin;
    if (r >= 0 && r < rows) {
      const src = r * gw;
      for (let g = 0; g < gw; g++) if (horizontal[src + g] !== 0) lastRow[g] = gj;
    }
    const dst = gj * gw;
    for (let g = 0; g < gw; g++) if (gj - lastRow[g] <= margin) grown[dst + g] = 1;
  }
  const nextRow = new Int32Array(gw).fill(gh + margin);
  for (let gj = gh - 1; gj >= 0; gj--) {
    const r = gj - margin;
    if (r >= 0 && r < rows) {
      const src = r * gw;
      for (let g = 0; g < gw; g++) if (horizontal[src + g] !== 0) nextRow[g] = gj;
    }
    const dst = gj * gw;
    for (let g = 0; g < gw; g++) if (nextRow[g] - gj <= margin) grown[dst + g] = 1;
  }
  return grown;
}

// Where the horizontal line at y crosses the rings, for y values asked in increasing order:
// segments sorted by their top end, an active list of those that span y. A segment counts when
// its top <= y < its bottom (horizontal segments never), so each crossing counts once.
class RowSweep {
  ax: Float64Array;
  ay: Float64Array;
  bx: Float64Array;
  by: Float64Array;
  order: Uint32Array;
  next = 0;
  active: number[] = [];

  constructor(rings: Ring[]) {
    let total = 0;
    for (const ring of rings) total += ring.length / 2;
    this.ax = new Float64Array(total);
    this.ay = new Float64Array(total);
    this.bx = new Float64Array(total);
    this.by = new Float64Array(total);
    let s = 0;
    for (const ring of rings) {
      const n = ring.length / 2;
      for (let k = 0; k < n; k++) {
        const m = (k + 1) % n;
        let ax = ring[2 * k];
        let ay = ring[2 * k + 1];
        let bx = ring[2 * m];
        let by = ring[2 * m + 1];
        if (ay === by) continue;
        if (ay > by) {
          [ax, ay, bx, by] = [bx, by, ax, ay];
        }
        this.ax[s] = ax;
        this.ay[s] = ay;
        this.bx[s] = bx;
        this.by[s] = by;
        s++;
      }
    }
    this.order = new Uint32Array(s);
    for (let i = 0; i < s; i++) this.order[i] = i;
    const ay = this.ay;
    this.order.sort((p, q) => ay[p] - ay[q] || p - q);
  }

  crossings(y: number): Float64Array {
    const { ax, ay, bx, by, order } = this;
    while (this.next < order.length && ay[order[this.next]] <= y) this.active.push(order[this.next++]);
    const still: number[] = [];
    for (const s of this.active) if (by[s] > y) still.push(s);
    this.active = still;
    const xs = new Float64Array(still.length);
    for (let i = 0; i < still.length; i++) {
      const s = still[i];
      xs[i] = ax[s] + ((y - ay[s]) * (bx[s] - ax[s])) / (by[s] - ay[s]);
    }
    return xs.sort();
  }
}

// Boundary edges bucketed in a uniform grid, for "at least r from every boundary edge" queries.
// Edges are at most 1.5 * spacing long and cells at least spacing wide, so an edge sits in at most
// 3 x 3 cells; the cell size grows with the area per edge so the grid never has many more cells
// than edges.
class EdgeGrid {
  px: number[];
  py: number[];
  next: Int32Array;
  originX: number;
  originY: number;
  cell: number;
  cols: number;
  rows: number;
  starts: Int32Array;
  items: Int32Array;

  constructor(px: number[], py: number[], next: Int32Array, spacing: number) {
    this.px = px;
    this.py = py;
    this.next = next;
    const count = next.length;
    let minX = Infinity;
    let minY = Infinity;
    let maxX = -Infinity;
    let maxY = -Infinity;
    for (let v = 0; v < count; v++) {
      minX = Math.min(minX, px[v]);
      maxX = Math.max(maxX, px[v]);
      minY = Math.min(minY, py[v]);
      maxY = Math.max(maxY, py[v]);
    }
    this.originX = minX;
    this.originY = minY;
    this.cell = Math.max(spacing, Math.sqrt(((maxX - minX + 1) * (maxY - minY + 1)) / Math.max(1, count)));
    this.cols = Math.floor((maxX - minX) / this.cell) + 1;
    this.rows = Math.floor((maxY - minY) / this.cell) + 1;
    const counts = new Int32Array(this.cols * this.rows + 1);
    this.forEachCell((c) => counts[c + 1]++);
    for (let c = 0; c < this.cols * this.rows; c++) counts[c + 1] += counts[c];
    this.starts = counts.slice();
    this.items = new Int32Array(counts[this.cols * this.rows]);
    const fill = counts.slice();
    this.forEachCell((c, v) => {
      this.items[fill[c]++] = v;
    });
  }

  forEachCell(visit: (cell: number, edge: number) => void): void {
    const { px, py, next, originX, originY, cell, cols } = this;
    for (let v = 0; v < next.length; v++) {
      const w = next[v];
      const c0 = Math.floor((Math.min(px[v], px[w]) - originX) / cell);
      const c1 = Math.floor((Math.max(px[v], px[w]) - originX) / cell);
      const r0 = Math.floor((Math.min(py[v], py[w]) - originY) / cell);
      const r1 = Math.floor((Math.max(py[v], py[w]) - originY) / cell);
      for (let r = r0; r <= r1; r++) for (let c = c0; c <= c1; c++) visit(r * cols + c, v);
    }
  }

  // Whether (x, y) is at least r from every boundary edge.
  clear(x: number, y: number, r: number): boolean {
    const { px, py, next, originX, originY, cell, cols, rows, starts, items } = this;
    const c0 = Math.max(0, Math.floor((x - r - originX) / cell));
    const c1 = Math.min(cols - 1, Math.floor((x + r - originX) / cell));
    const r0 = Math.max(0, Math.floor((y - r - originY) / cell));
    const r1 = Math.min(rows - 1, Math.floor((y + r - originY) / cell));
    const limit = r * r;
    for (let row = r0; row <= r1; row++) {
      for (let c = c0; c <= c1; c++) {
        const k = row * cols + c;
        for (let i = starts[k]; i < starts[k + 1]; i++) {
          const v = items[i];
          const w = next[v];
          const dx = px[w] - px[v];
          const dy = py[w] - py[v];
          let t = ((x - px[v]) * dx + (y - py[v]) * dy) / (dx * dx + dy * dy);
          t = t < 0 ? 0 : t > 1 ? 1 : t;
          const ex = x - px[v] - t * dx;
          const ey = y - py[v] - t * dy;
          if (ex * ex + ey * ey < limit) return false;
        }
      }
    }
    return true;
  }
}

// Anchors sorted by y, for "closer than r to an anchor" queries.
class AnchorIndex {
  xs: Float64Array;
  ys: Float64Array;

  constructor(px: number[], py: number[], from: number, to: number) {
    const order: number[] = [];
    for (let v = from; v < to; v++) order.push(v);
    order.sort((a, b) => py[a] - py[b] || a - b);
    this.xs = Float64Array.from(order, (v) => px[v]);
    this.ys = Float64Array.from(order, (v) => py[v]);
  }

  within(x: number, y: number, r: number): boolean {
    const { xs, ys } = this;
    let lo = 0;
    let hi = ys.length;
    while (lo < hi) {
      const mid = (lo + hi) >> 1;
      if (ys[mid] <= y - r) lo = mid + 1;
      else hi = mid;
    }
    for (let i = lo; i < ys.length && ys[i] < y + r; i++) {
      const dx = xs[i] - x;
      const dy = ys[i] - y;
      if (dx * dx + dy * dy < r * r) return true;
    }
    return false;
  }
}

type DelaunayResult = { coords: Float64Array; triangles: Uint32Array; halfedges: Int32Array };

function triangulate(px: number[], py: number[], boundaryCount: number, next: Int32Array, anchorEnd: number): Mesh {
  const count = px.length;
  const coords = new Float64Array(2 * count);
  for (let v = 0; v < count; v++) {
    coords[2 * v] = px[v];
    coords[2 * v + 1] = py[v];
  }
  const del = new Delaunator(coords) as unknown as DelaunayResult;
  try {
    const con = new Constrainautor(del);
    for (let v = 0; v < boundaryCount; v++) con.constrainOne(v, next[v]);
  } catch (error) {
    throw new Error(`mesh triangulation failed: ${(error as Error).message}`);
  }
  const tri = del.triangles;
  const half = del.halfedges;
  const triangleCount = tri.length / 3;
  const isRingEdge = (a: number, b: number): boolean => (a < boundaryCount && next[a] === b) || (b < boundaryCount && next[b] === a);

  // Label triangles inside (1) or outside (2). Delaunator's triangles have negative cross(b - a, c - a),
  // so the triangle holding half-edge a -> b lies on its negative side: outside when a -> b runs
  // along a ring (whose inside is on its positive side), inside when it runs against one. Labels
  // then spread across edges that are not on a ring.
  const label = new Uint8Array(triangleCount);
  const queue = new Int32Array(triangleCount);
  let tail = 0;
  const mark = (t: number, value: number): void => {
    if (label[t] === 0) {
      label[t] = value;
      queue[tail++] = t;
    } else if (label[t] !== value) {
      throw new Error(`mesh triangulation failed: triangle ${t} is both inside and outside`);
    }
  };
  for (let e = 0; e < tri.length; e++) {
    const a = tri[e];
    const b = tri[e % 3 === 2 ? e - 2 : e + 1];
    if (a < boundaryCount && next[a] === b) mark((e / 3) | 0, 2);
    else if (b < boundaryCount && next[b] === a) mark((e / 3) | 0, 1);
  }
  for (let head = 0; head < tail; head++) {
    const t = queue[head];
    for (let e = 3 * t; e < 3 * t + 3; e++) {
      const o = half[e];
      if (o < 0 || isRingEdge(tri[e], tri[e % 3 === 2 ? e - 2 : e + 1])) continue;
      mark((o / 3) | 0, label[t]);
    }
  }

  // Kept triangles, reversed to positive orientation; vertices renumbered in their original order.
  const remap = new Int32Array(count).fill(-1);
  let kept = 0;
  for (let t = 0; t < triangleCount; t++) {
    if (label[t] !== 1) continue;
    kept++;
    for (let k = 0; k < 3; k++) remap[tri[3 * t + k]] = 0;
  }
  let used = 0;
  for (let v = 0; v < count; v++) if (remap[v] === 0) remap[v] = used++;
  for (let v = boundaryCount; v < anchorEnd; v++) {
    if (remap[v] < 0) throw new Error(`mesh triangulation failed: anchor vertex ${v - boundaryCount} is not in any triangle`);
  }
  const vertices = new Float64Array(2 * used);
  for (let v = 0; v < count; v++) {
    if (remap[v] < 0) continue;
    vertices[2 * remap[v]] = coords[2 * v];
    vertices[2 * remap[v] + 1] = coords[2 * v + 1];
  }
  const triangles = new Uint32Array(3 * kept);
  for (let t = 0, o = 0; t < triangleCount; t++) {
    if (label[t] !== 1) continue;
    const a = tri[3 * t];
    const b = tri[3 * t + 2];
    const c = tri[3 * t + 1];
    const twice = (coords[2 * b] - coords[2 * a]) * (coords[2 * c + 1] - coords[2 * a + 1]) -
      (coords[2 * b + 1] - coords[2 * a + 1]) * (coords[2 * c] - coords[2 * a]);
    if (!(twice > MIN_TWICE_AREA)) throw new Error(`mesh triangulation failed: triangle ${t} has twice-area ${twice}`);
    triangles[o++] = remap[a];
    triangles[o++] = remap[b];
    triangles[o++] = remap[c];
  }
  return { vertices, uvs: vertices.slice(), triangles };
}
