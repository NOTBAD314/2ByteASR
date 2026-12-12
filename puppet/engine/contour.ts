// Contours of a binary mask and their simplification, for mesh.ts.
//
// Coordinates are mask pixels: pixel (i, j) is the square [i, i+1] x [j, j+1], y down. A ring is a
// Float64Array x0, y0, x1, y1, ...; the last vertex joins the first.
//
// Tracing (marching squares on the grid vertices, along pixel edges):
// - Inside is 4-connected (pixels sharing an edge), outside 8-connected; out of range is outside.
// - Every ring runs with the inside on its positive side: cross(b - a, p - a) > 0 for a point p
//   just inside edge a -> b. Outer rings therefore have positive signed (shoelace) area and look
//   clockwise on screen with y down; hole rings have negative area and look anticlockwise.
// - The two ambiguous cases, a grid vertex whose four pixels are one diagonal pair, are resolved
//   the same way: the two inside pixels are not joined there (4-connectivity), and each cuts its
//   corner at that vertex with a chamfer from half a pixel before the vertex to half a pixel after
//   it, so the two passes stay sqrt(2) / 2 px apart and rings never touch or cross. Each chamfer
//   removes a triangle of area 1/8. All other vertices are whole-pixel grid points; only corners
//   are kept (no vertex between two collinear edges).
// - Rings start at their vertex with the smallest y, then smallest x, and are listed in the order
//   their first top edge is met in a row-by-row scan.
// - Given maxRings, tracing stops as soon as it has one ring more than that: the first maxRings + 1
//   rings come back (mesh.ts refuses a picture with too many outlines before it costs more).
//
// Simplification (Douglas-Peucker on a closed ring) only cuts into the inside: a chord may replace
// a run of vertices when every skipped vertex lies within the tolerance of it and none lies on its
// inside. So an outer ring only shrinks and a hole only grows, by at most the tolerance, and every
// kept vertex is an original vertex. simplifyRings then makes sure no ring crosses or touches
// itself or another and the nesting is unchanged, retrying offending rings with half the tolerance
// (down to 1/16 px, then the unsimplified ring, which is always valid).
//
// All arithmetic on ring coordinates is exact for coordinates that are multiples of 1/2 below
// 2^20 in magnitude, as traced rings are.

export type Ring = Float64Array;

// Directions in the order east, south, west, north; turning right on screen is +1.
const DX = [1, 0, -1, 0];
const DY = [0, 1, 0, -1];

// The one outgoing edge at a grid vertex from its four pixels, code = TL | TR << 1 | BR << 2 | BL << 3.
// An edge goes east along the top of an inside pixel, south along its right side, west along its
// bottom and north along its left side. -1: no edge (0, 15) or a saddle (5, 10).
const OUT = [-1, 2, 3, 2, 0, -1, 3, 2, 1, 1, -1, 1, 0, 0, 3, -1];

export function traceContours(mask: Uint8Array, width: number, height: number, maxRings = Infinity): Ring[] {
  if (!Number.isInteger(width) || !Number.isInteger(height) || width < 0 || height < 0 || mask.length !== width * height) {
    throw new RangeError(`mask must be ${width} x ${height} bytes`);
  }
  // Padded by one outside pixel on every side. Grid vertex (vx, vy) of the padded picture has index
  // vy * pw + vx, the same as the pixel to its bottom-right; it is mask vertex (vx - 1, vy - 1).
  const pw = width + 2;
  const ph = height + 2;
  const pad = new Uint8Array(pw * ph);
  for (let y = 0; y < height; y++) {
    const row = y * width;
    const prow = (y + 1) * pw + 1;
    for (let x = 0; x < width; x++) if (mask[row + x] !== 0) pad[prow + x] = 1;
  }
  const step = [1, pw, -1, -pw];
  const visited = new Uint8Array(pw * ph); // east edges already traced, by start vertex
  const rings: Ring[] = [];
  const points: number[] = [];
  for (let vy = 1; vy <= height; vy++) {
    for (let vx = 1; vx <= width; vx++) {
      const start = vy * pw + vx;
      // An east edge starts here when the pixel below-right is inside and the one above-right is not.
      if (pad[start] === 0 || pad[start - pw] !== 0 || visited[start] !== 0) continue;
      points.length = 0;
      visited[start] = 1;
      let v = start + 1;
      let x = vx; // mask coordinates of v
      let y = vy - 1;
      let d = 0;
      for (;;) {
        const code = pad[v - pw - 1] | (pad[v - pw] << 1) | (pad[v] << 2) | (pad[v - 1] << 3);
        let o = OUT[code];
        if (o < 0) {
          // Saddle: keep to the inside pixel just followed (turn right), cutting its corner. When the
          // previous vertex was a saddle one step back, its chamfer already ends where this one starts.
          o = (d + 1) & 3;
          const ax = x - 0.5 * DX[d];
          const ay = y - 0.5 * DY[d];
          const last = points.length;
          if (last === 0 || points[last - 2] !== ax || points[last - 1] !== ay) points.push(ax, ay);
          points.push(x + 0.5 * DX[o], y + 0.5 * DY[o]);
        } else if (o !== d) {
          points.push(x, y);
        }
        if (o === 0) {
          if (v === start) break;
          visited[v] = 1;
        }
        v += step[o];
        x += DX[o];
        y += DY[o];
        d = o;
      }
      // The same across the start: the start vertex, handled last, ends where the first began.
      const last = points.length;
      if (points[last - 2] === points[0] && points[last - 1] === points[1]) points.length = last - 2;
      rings.push(startTopLeft(points));
      if (rings.length > maxRings) return rings;
    }
  }
  return rings;
}

// The ring rotated to start at its vertex with the smallest y, then smallest x.
function startTopLeft(points: ArrayLike<number>): Ring {
  const n = points.length / 2;
  let first = 0;
  for (let i = 1; i < n; i++) {
    const x = points[2 * i];
    const y = points[2 * i + 1];
    if (y < points[2 * first + 1] || (y === points[2 * first + 1] && x < points[2 * first])) first = i;
  }
  const ring = new Float64Array(2 * n);
  for (let i = 0; i < n; i++) {
    const k = (first + i) % n;
    ring[2 * i] = points[2 * k];
    ring[2 * i + 1] = points[2 * k + 1];
  }
  return ring;
}

export function signedArea(ring: Ring): number {
  const n = ring.length / 2;
  let twice = 0;
  for (let i = 0, j = n - 1; i < n; j = i++) twice += ring[2 * j] * ring[2 * i + 1] - ring[2 * i] * ring[2 * j + 1];
  return twice / 2;
}

// One-sided Douglas-Peucker. Start-independent: the ring is first rotated to its top-left vertex;
// that vertex and the vertex farthest from it (the first one, in ring order, at the largest
// distance) are kept, and each of the two chains between them is split recursively at the vertex
// that most needs it: the farthest one on the inside of the chord if any, else the farthest one
// if it is beyond the tolerance (ties: the first in ring order). Tolerance 0 returns the ring as is.
export function simplifyRing(ring: Ring, tolerance: number): Ring {
  if (!(tolerance >= 0) || ring.length % 2 !== 0) throw new RangeError('simplifyRing needs x, y pairs and a tolerance >= 0');
  const r = startTopLeft(ring);
  const n = r.length / 2;
  if (tolerance === 0 || n <= 3) return r;
  const limit = tolerance * tolerance;
  let far = 0;
  let farDistance = -1;
  for (let k = 1; k < n; k++) {
    const dx = r[2 * k] - r[0];
    const dy = r[2 * k + 1] - r[1];
    const d = dx * dx + dy * dy;
    if (d > farDistance) {
      far = k;
      farDistance = d;
    }
  }
  const keep = new Uint8Array(n);
  keep[0] = 1;
  keep[far] = 1;
  const stack = [0, far, far, n]; // chains (i, j); index n is vertex 0 again
  while (stack.length > 0) {
    const j = stack.pop() as number;
    const i = stack.pop() as number;
    if (j - i < 2) continue;
    const px = r[2 * i];
    const py = r[2 * i + 1];
    const qx = r[2 * (j % n)];
    const qy = r[2 * (j % n) + 1];
    const cx = qx - px;
    const cy = qy - py;
    const length2 = cx * cx + cy * cy;
    let split = -1;
    let splitDistance = -1;
    let innerSplit = -1;
    let innerDistance = -1;
    for (let k = i + 1; k < j; k++) {
      const ex = r[2 * k] - px;
      const ey = r[2 * k + 1] - py;
      const cross = cx * ey - cy * ex;
      const along = cx * ex + cy * ey;
      let d: number;
      if (along <= 0) {
        d = ex * ex + ey * ey;
      } else if (along >= length2) {
        const fx = r[2 * k] - qx;
        const fy = r[2 * k + 1] - qy;
        d = fx * fx + fy * fy;
      } else {
        d = (cross * cross) / length2;
      }
      if (cross > 0 && d > innerDistance) {
        innerSplit = k;
        innerDistance = d;
      }
      if (d > splitDistance) {
        split = k;
        splitDistance = d;
      }
    }
    if (innerSplit >= 0) split = innerSplit;
    else if (splitDistance <= limit) continue;
    keep[split] = 1;
    stack.push(i, split, split, j);
  }
  let count = 0;
  for (let k = 0; k < n; k++) count += keep[k];
  const out = new Float64Array(2 * count);
  for (let k = 0, o = 0; k < n; k++) {
    if (keep[k] === 0) continue;
    out[o++] = r[2 * k];
    out[o++] = r[2 * k + 1];
  }
  return out;
}

const SMALLEST_RETRY = 1 / 16;

// Simplifies every ring (each is rotated to start at its top-left vertex) and returns them in the
// same order, leaving out rings that vanish (fewer than 3 vertices or zero area). The input rings
// must be valid: simple, not touching each other, outer rings with positive area and holes with
// negative area nested alternately, as traceContours gives them. The result keeps that.
export function simplifyRings(rings: Ring[], tolerance: number): Ring[] {
  if (!(tolerance >= 0)) throw new RangeError('simplifyRings needs a tolerance >= 0');
  const originals = rings.map((ring) => startTopLeft(ring));
  const count = originals.length;
  const sign = originals.map((ring) => Math.sign(signedArea(ring)));
  const box = originals.map(bounds);
  const tolerances = new Float64Array(count).fill(tolerance);
  const current: (Ring | null)[] = originals.map((ring) => simplified(ring, tolerance));
  for (;;) {
    let offenders = crossings(current, sign);
    if (offenders.size === 0) offenders = misnested(current, sign, box);
    if (offenders.size === 0) break;
    let retried = 0;
    for (const index of offenders) {
      if (tolerances[index] === 0) continue; // already unsimplified
      const half = tolerances[index] / 2;
      tolerances[index] = half >= SMALLEST_RETRY ? half : 0;
      current[index] = simplified(originals[index], tolerances[index]);
      retried++;
    }
    if (retried === 0) throw new Error('simplifyRings: the input rings touch, cross or are not nested alternately');
  }
  return current.filter((ring): ring is Ring => ring !== null);
}

function simplified(ring: Ring, tolerance: number): Ring | null {
  const out = simplifyRing(ring, tolerance);
  return out.length >= 6 && signedArea(out) !== 0 ? out : null;
}

function bounds(ring: Ring): Float64Array {
  let minX = Infinity;
  let minY = Infinity;
  let maxX = -Infinity;
  let maxY = -Infinity;
  for (let i = 0; i < ring.length; i += 2) {
    minX = Math.min(minX, ring[i]);
    maxX = Math.max(maxX, ring[i]);
    minY = Math.min(minY, ring[i + 1]);
    maxY = Math.max(maxY, ring[i + 1]);
  }
  return Float64Array.of(minX, minY, maxX, maxY);
}

function orient(ax: number, ay: number, bx: number, by: number, cx: number, cy: number): number {
  const d = (bx - ax) * (cy - ay) - (by - ay) * (cx - ax);
  return d > 0 ? 1 : d < 0 ? -1 : 0;
}

function within(a: number, b: number, c: number): boolean {
  return a <= b ? a <= c && c <= b : b <= c && c <= a;
}

// Whether the closed segments ab and cd share a point.
function meet(ax: number, ay: number, bx: number, by: number, cx: number, cy: number, dx: number, dy: number): boolean {
  const o1 = orient(ax, ay, bx, by, cx, cy);
  const o2 = orient(ax, ay, bx, by, dx, dy);
  const o3 = orient(cx, cy, dx, dy, ax, ay);
  const o4 = orient(cx, cy, dx, dy, bx, by);
  if (o1 * o2 < 0 && o3 * o4 < 0) return true;
  return (o1 === 0 && within(ax, bx, cx) && within(ay, by, cy)) ||
    (o2 === 0 && within(ax, bx, dx) && within(ay, by, dy)) ||
    (o3 === 0 && within(cx, dx, ax) && within(cy, dy, ay)) ||
    (o4 === 0 && within(cx, dx, bx) && within(cy, dy, by));
}

// Rings whose orientation flipped, that fold back on themselves, or that touch or cross themselves
// or another ring. Sweep over segments sorted by their left end.
function crossings(rings: (Ring | null)[], sign: number[]): Set<number> {
  const offenders = new Set<number>();
  let total = 0;
  for (let r = 0; r < rings.length; r++) {
    const ring = rings[r];
    if (ring === null) continue;
    if (Math.sign(signedArea(ring)) !== sign[r]) offenders.add(r);
    total += ring.length / 2;
  }
  const ax = new Float64Array(total);
  const ay = new Float64Array(total);
  const bx = new Float64Array(total);
  const by = new Float64Array(total);
  const owner = new Int32Array(total);
  const position = new Int32Array(total);
  const size = new Int32Array(total);
  let s = 0;
  for (let r = 0; r < rings.length; r++) {
    const ring = rings[r];
    if (ring === null) continue;
    const n = ring.length / 2;
    for (let k = 0; k < n; k++, s++) {
      const m = (k + 1) % n;
      ax[s] = ring[2 * k];
      ay[s] = ring[2 * k + 1];
      bx[s] = ring[2 * m];
      by[s] = ring[2 * m + 1];
      owner[s] = r;
      position[s] = k;
      size[s] = n;
      // Neighbouring segments k and k + 1 share vertex m; they must not fold back over each other.
      const l = (m + 1) % n;
      const nx = ring[2 * l];
      const ny = ring[2 * l + 1];
      if (orient(ax[s], ay[s], bx[s], by[s], nx, ny) === 0 && (bx[s] - ax[s]) * (nx - bx[s]) + (by[s] - ay[s]) * (ny - by[s]) < 0) {
        offenders.add(r);
      }
    }
  }
  const left = new Float64Array(total);
  for (let i = 0; i < total; i++) left[i] = Math.min(ax[i], bx[i]);
  const order = new Uint32Array(total);
  for (let i = 0; i < total; i++) order[i] = i;
  order.sort((p, q) => left[p] - left[q] || p - q);
  let active: number[] = [];
  for (let o = 0; o < total; o++) {
    const t = order[o];
    const tLeft = left[t];
    const tRight = Math.max(ax[t], bx[t]);
    const tTop = Math.min(ay[t], by[t]);
    const tBottom = Math.max(ay[t], by[t]);
    const still: number[] = [];
    for (const u of active) {
      if (Math.max(ax[u], bx[u]) < tLeft) continue;
      still.push(u);
      if (Math.max(ay[u], by[u]) < tTop || Math.min(ay[u], by[u]) > tBottom) continue;
      if (owner[u] === owner[t]) {
        const n = size[t];
        if ((position[u] + 1) % n === position[t] || (position[t] + 1) % n === position[u]) continue;
      }
      if (meet(ax[u], ay[u], bx[u], by[u], ax[t], ay[t], bx[t], by[t])) {
        offenders.add(owner[u]);
        offenders.add(owner[t]);
      }
    }
    still.push(t);
    active = still;
  }
  return offenders;
}

// Rings that are no longer nested as they were: the first vertex of an outer ring must lie inside
// an even number of the other rings, that of a hole an odd number. The first vertex is the
// original top-left vertex, which simplification always keeps, and lies on no other ring (rings
// do not touch). A misnested ring is retried together with every ring whose original bounds
// contain its first vertex, as only those can have moved across it.
function misnested(rings: (Ring | null)[], sign: number[], box: Float64Array[]): Set<number> {
  const offenders = new Set<number>();
  for (let r = 0; r < rings.length; r++) {
    const ring = rings[r];
    if (ring === null) continue;
    const px = ring[0];
    const py = ring[1];
    let inside = 0;
    for (let s = 0; s < rings.length; s++) {
      const other = rings[s];
      if (s === r || other === null) continue;
      const b = box[s];
      if (px < b[0] || px > b[2] || py < b[1] || py > b[3]) continue;
      if (contains(other, px, py)) inside++;
    }
    if (inside % 2 === (sign[r] > 0 ? 0 : 1)) continue;
    offenders.add(r);
    for (let s = 0; s < rings.length; s++) {
      const b = box[s];
      if (s !== r && px >= b[0] && px <= b[2] && py >= b[1] && py <= b[3]) offenders.add(s);
    }
  }
  return offenders;
}

// Even-odd test for a point that is not on the ring: count the edges crossed by a ray to the left.
function contains(ring: Ring, px: number, py: number): boolean {
  const n = ring.length / 2;
  let inside = false;
  for (let i = 0, j = n - 1; i < n; j = i++) {
    let ax = ring[2 * j];
    let ay = ring[2 * j + 1];
    let bx = ring[2 * i];
    let by = ring[2 * i + 1];
    if ((ay > py) === (by > py)) continue;
    if (ay > by) {
      const tx = ax;
      const ty = ay;
      ax = bx;
      ay = by;
      bx = tx;
      by = ty;
    }
    // Upward edge a -> b: the point is right of it when cross(b - a, p - a) < 0.
    if ((bx - ax) * (py - ay) - (by - ay) * (px - ax) < 0) inside = !inside;
  }
  return inside;
}
