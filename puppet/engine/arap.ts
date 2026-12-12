// As-rigid-as-possible deformation of a triangle mesh held by pins: Igarashi, Moscovich and Hughes,
// "As-Rigid-As-Possible Shape Manipulation" (SIGGRAPH 2005), the two-step closed form, written from
// the paper.
//
// Step 1, similarity-invariant fit. Each vertex of each triangle is written in the frame of the
// opposite edge, v2 = v0 + x (v1 - v0) + y R90 (v1 - v0) with R90 (a, b) = (b, -a), x and y taken
// from the rest shape. E1 = the sum over triangles and their three vertices of
// |v2' - (v0' + x (v1' - v0') + y R90 (v1' - v0'))|^2 is quadratic in the deformed positions v' and
// zero for any rotation, uniform scale and translation of the rest shape. With the constrained
// vertices q fixed, its minimum solves G_uu u = -G_uq q (x and y coupled, two unknowns per vertex).
//
// Step 2, rigid fit. Each step-1 triangle is fitted with a rotated and translated copy of its rest
// triangle. The paper fits a similar copy and scales it back to rest size; in 2-D the best similar
// copy has the same rotation as the best rigid one (the least-squares Procrustes fit), computed here
// directly: with both triangles centred, a = sum p.q, b = sum p x q, rotation (a, b) / |(a, b)|. Only
// the fitted edge vectors f_j - f_i = R (r_j - r_i) are used, so where the paper scales about does
// not matter. The vertices that best keep every fitted triangle's edge vectors minimise
// E2 = the sum over triangles and their edges (i, j) of |(v_j' - v_i') - (f_j - f_i)|^2, a graph
// Laplacian: H_uu u = b_u - H_uq q, once for x and once for y.
//
// G and H depend only on the rest mesh and on which vertices are constrained, so prepare() factors
// both once (linear.ts: reverse Cuthill-McKee order, envelope L D L^T) and solve() only forms
// right-hand sides and substitutes back. Pins are hard constraints: their unknowns are eliminated
// (no penalty weights) and solve() copies each target into the result, so a pinned vertex lands
// exactly on it.
//
// Pins. Canvas pixels, y down; angles in radians, positive turning clockwise on screen: an offset
// (dx, dy) turns to (cos r dx - sin r dy, sin r dx + cos r dy).
//   fixed     the vertex stays at its rest position; its pose is not read.
//   position  the vertex goes to (pose.x, pose.y); rotation and scale are ignored.
//   bend      the vertex goes to (pose.x, pose.y), and each vertex of its one-ring (the vertices
//             sharing a triangle with it) to pose + scale * turn(rotation, its rest offset from the pin).
// Each constrained vertex belongs to exactly one pin; conflicts are refused, no pin wins. prepare()
// throws an Error with code 'bad_pose' and a message naming the pin for: a pin that is not an
// object, has an unknown kind, or whose vertex is not an integer index of the mesh (checked pin by
// pin, in index order); a pin on the vertex of an earlier pin (reported for the later one); a bend
// pin whose one-ring holds another pin's vertex or a vertex of an earlier bend pin's one-ring
// (reported for that bend pin, naming the other); and pins that leave part of the mesh free to turn
// about a single vertex (below; reported with that vertex, as no single pin is at fault).
//
// Mesh parts (vertices connected through triangles) are solved separately: a part without any
// constrained vertex keeps its rest positions exactly; a part with exactly one moves rigidly with
// it, by translation (every rigid motion keeping that vertex on target has zero energy, and the
// translation is the one that does not turn the part); a part with two or more goes through both
// steps. So zero pins return the rest mesh and one position pin translates it.
//
// Step 1 has a unique answer only if nothing can turn or scale freely. Within a piece of triangles
// joined edge to edge E1 allows one similarity, fixed by two points; pieces that touch only at a
// vertex (a "bow tie") each have their own. So in a part with two or more constrained vertices,
// a piece is held when two of its vertices are: constrained ones, or vertices it shares with a held
// piece. Held pieces are found by spreading from the pieces with two constrained vertices; if any
// piece is left, prepare() throws bad_pose instead of picking one of the many minimisers. This is
// decided on the mesh's connectivity, not on the size of a pivot, which cannot tell a singular
// system from an ill-conditioned one. It is exact unless pieces touch each other in a ring, where
// the pieces' constraints may still hold one another and the rule refuses to be sure.
//
// prepare() throws a RangeError with code 'bad_mesh' for a malformed mesh: odd or non-finite
// coordinates, a triangle index outside the vertices, or a triangle with a repeated vertex or two
// vertices at one position. A factorisation that breaks down in rounding (either step) is bad_pose.
//
// solve() keeps no state between calls: the same solver and poses give the same bits whatever was
// solved before. Only + - * /, Math.sqrt and the det.ts sin / cos are used, in a fixed order.
import { cos, sin } from './det.ts';
import { csrFromTriplets, factorLdlt, multiply, reverseCuthillMcKee, solveLdlt } from './linear.ts';
import type { CsrMatrix, LdltFactor } from './linear.ts';

export type Pin = { vertex: number; kind: 'position' | 'fixed' | 'bend' };
export type PinPose = { x: number; y: number; rotation: number; scale: number };

// Everything solve() needs that does not depend on the poses. Callers treat it as opaque.
export type Solver = {
  readonly rest: Float64Array;
  readonly kinds: ReadonlyArray<Pin['kind']>; // per pin
  readonly pinVertex: Int32Array; // per pin
  // Constrained vertices in ascending order: the vertex, its pin, whether it is in a bend pin's
  // one-ring, and then its rest offset from that pin's vertex.
  readonly held: Int32Array;
  readonly holder: Int32Array;
  readonly inRing: Uint8Array;
  readonly offset: Float64Array;
  // Parts with one constrained vertex: each other vertex and the held entry it moves with.
  readonly carried: Int32Array;
  readonly carrier: Int32Array;
  // Parts with two or more: unknown vertices, held entries of their constrained vertices,
  // triangles, the rest data step 2 needs, and the factored systems (null when nothing is free).
  readonly free: Int32Array;
  readonly freeIndex: Int32Array; // per vertex: its unknown number, or -1
  readonly known: Int32Array;
  readonly triangles: Uint32Array;
  readonly restCentred: Float64Array; // per triangle: corners minus centroid, 6 numbers
  readonly restEdges: Float64Array; // per triangle: b - a, c - b, a - c
  readonly step1: LdltFactor | null; // G_uu, unknowns interleaved x, y
  readonly step1Known: CsrMatrix | null; // G_uq
  readonly step2: LdltFactor | null; // H_uu
  readonly step2Known: CsrMatrix | null; // H_uq
};

type BadPose = Error & { code: 'bad_pose' };

function badPose(message: string): BadPose {
  const error = new Error(`bad pose: ${message}`) as BadPose;
  error.code = 'bad_pose';
  return error;
}

type BadMesh = RangeError & { code: 'bad_mesh' };

function badMesh(message: string): BadMesh {
  const error = new RangeError(message) as BadMesh;
  error.code = 'bad_mesh';
  return error;
}

function isFiniteNumber(value: unknown): value is number {
  return typeof value === 'number' && Number.isFinite(value);
}

function checkMesh(vertices: Float64Array, triangles: Uint32Array): void {
  if (vertices.length % 2 !== 0) throw badMesh('vertices must be x, y pairs');
  for (let i = 0; i < vertices.length; i++) {
    if (!Number.isFinite(vertices[i])) throw badMesh(`vertex ${i >> 1} has a coordinate that is not finite`);
  }
  if (triangles.length % 3 !== 0) throw badMesh('triangles must be index triples');
  const n = vertices.length / 2;
  const same = (a: number, b: number): boolean => vertices[2 * a] === vertices[2 * b] && vertices[2 * a + 1] === vertices[2 * b + 1];
  for (let t = 0; t < triangles.length; t += 3) {
    const a = triangles[t];
    const b = triangles[t + 1];
    const c = triangles[t + 2];
    for (const index of [a, b, c]) {
      if (!(Number.isInteger(index) && index >= 0 && index < n)) throw badMesh(`triangle ${t / 3} index ${index} is outside ${n} vertices`);
    }
    if (a === b || b === c || c === a) throw badMesh(`triangle ${t / 3} repeats a vertex`);
    if (same(a, b) || same(b, c) || same(c, a)) throw badMesh(`triangle ${t / 3} has two vertices at one position`);
  }
}

// The vertices sharing a triangle with `vertex`, ascending.
function oneRing(triangles: Uint32Array, vertex: number): number[] {
  const ring: number[] = [];
  for (let t = 0; t < triangles.length; t += 3) {
    const a = triangles[t];
    const b = triangles[t + 1];
    const c = triangles[t + 2];
    if (a === vertex) ring.push(b, c);
    else if (b === vertex) ring.push(c, a);
    else if (c === vertex) ring.push(a, b);
  }
  ring.sort((p, q) => p - q);
  return ring.filter((v, i) => i === 0 || v !== ring[i - 1]);
}

// Disjoint sets over 0 .. count - 1 whose representative is always the lowest member.
function disjointSets(count: number): { find: (x: number) => number; join: (a: number, b: number) => void } {
  const parent = new Int32Array(count);
  for (let i = 0; i < count; i++) parent[i] = i;
  const find = (v: number): number => {
    let x = v;
    while (parent[x] !== x) {
      parent[x] = parent[parent[x]];
      x = parent[x];
    }
    return x;
  };
  const join = (a: number, b: number): void => {
    const ra = find(a);
    const rb = find(b);
    if (ra < rb) parent[rb] = ra;
    else if (rb < ra) parent[ra] = rb;
  };
  return { find, join };
}

// For each vertex, the lowest vertex index of its part (vertices connected through triangles).
function partRoots(n: number, triangles: Uint32Array): Int32Array {
  const sets = disjointSets(n);
  for (let t = 0; t < triangles.length; t += 3) {
    sets.join(triangles[t], triangles[t + 1]);
    sets.join(triangles[t + 1], triangles[t + 2]);
  }
  const root = new Int32Array(n);
  for (let v = 0; v < n; v++) root[v] = sets.find(v);
  return root;
}

// For each triangle, the lowest triangle number of its piece (triangles joined edge to edge).
function pieceRoots(n: number, triangles: Uint32Array): Int32Array {
  const count = triangles.length / 3;
  const sets = disjointSets(count);
  const firstWithEdge = new Map<number, number>(); // edge (low * n + high) -> first triangle with it
  for (let t = 0; t < count; t++) {
    for (let s = 0; s < 3; s++) {
      const a = triangles[3 * t + s];
      const b = triangles[3 * t + (s === 2 ? 0 : s + 1)];
      const key = a < b ? a * n + b : b * n + a;
      const other = firstWithEdge.get(key);
      if (other === undefined) firstWithEdge.set(key, t);
      else sets.join(t, other);
    }
  }
  const root = new Int32Array(count);
  for (let t = 0; t < count; t++) root[t] = sets.find(t);
  return root;
}

// Throws bad_pose unless every piece of the triangles to solve is held at two vertices, directly or
// through pieces already held (see the header). heldIndex[v] >= 0 marks a constrained vertex.
function checkPiecesHeld(n: number, triangles: Uint32Array, heldIndex: Int32Array): void {
  const root = pieceRoots(n, triangles);
  const count = triangles.length / 3;
  const pieceOf = new Int32Array(count).fill(-1); // by root triangle
  const pieceVertices: number[][] = [];
  const vertexPieces: number[][] = Array.from({ length: n }, () => []);
  for (let t = 0; t < count; t++) {
    if (pieceOf[root[t]] === -1) {
      pieceOf[root[t]] = pieceVertices.length;
      pieceVertices.push([]);
    }
    const k = pieceOf[root[t]];
    for (let s = 0; s < 3; s++) {
      const v = triangles[3 * t + s];
      if (!vertexPieces[v].includes(k)) {
        vertexPieces[v].push(k);
        pieceVertices[k].push(v);
      }
    }
  }
  const pieces = pieceVertices.length;
  const anchored = new Uint8Array(n);
  const anchors = new Int32Array(pieces);
  const held = new Uint8Array(pieces);
  const queue: number[] = [];
  for (let k = 0; k < pieces; k++) {
    for (const v of pieceVertices[k]) {
      if (heldIndex[v] >= 0) {
        anchored[v] = 1;
        anchors[k]++;
      }
    }
    if (anchors[k] >= 2) {
      held[k] = 1;
      queue.push(k);
    }
  }
  for (let head = 0; head < queue.length; head++) {
    for (const v of pieceVertices[queue[head]]) {
      if (anchored[v] === 1) continue;
      anchored[v] = 1;
      for (const other of vertexPieces[v]) {
        if (held[other] === 1) continue;
        anchors[other]++;
        if (anchors[other] >= 2) {
          held[other] = 1;
          queue.push(other);
        }
      }
    }
  }
  for (let k = 0; k < pieces; k++) {
    if (held[k] === 1) continue;
    let joint = -1;
    for (const v of pieceVertices[k]) if (vertexPieces[v].length > 1 && (joint === -1 || v < joint)) joint = v;
    throw badPose(`the pins leave part of the mesh free to turn about vertex ${joint}: it is joined to the rest at single vertices only and fewer than two of its vertices are held; pin it at two vertices`);
  }
}

function checkPins(pins: Pin[], n: number): { kinds: Pin['kind'][]; pinVertex: Int32Array } {
  if (!Array.isArray(pins)) throw badPose('pins must be an array');
  const kinds: Pin['kind'][] = [];
  const pinVertex = new Int32Array(pins.length);
  for (let i = 0; i < pins.length; i++) {
    const pin = pins[i] as unknown;
    if (typeof pin !== 'object' || pin === null) throw badPose(`pin ${i} is not an object`);
    const { vertex, kind } = pin as { vertex?: unknown; kind?: unknown };
    if (kind !== 'position' && kind !== 'fixed' && kind !== 'bend') throw badPose(`pin ${i} has unknown kind ${String(kind)}`);
    if (typeof vertex !== 'number' || !Number.isInteger(vertex) || vertex < 0 || vertex >= n) {
      throw badPose(`pin ${i} vertex ${String(vertex)} is not a vertex index of the mesh (${n} vertices)`);
    }
    kinds.push(kind);
    pinVertex[i] = vertex;
  }
  return { kinds, pinVertex };
}

// factorLdlt for one step's system, whose unknowns are the free vertices, `stride` numbers each.
// checkPiecesHeld makes G_uu and H_uu positive definite in exact arithmetic, so a breakdown here is
// rounding, e.g. a piece held only at two distinct vertices that share one position: bad_pose naming
// the free vertex of the row that broke down. Exported for its test.
export function factorHeld(matrix: CsrMatrix, order: Int32Array, free: Int32Array, stride: 1 | 2): LdltFactor {
  try {
    return factorLdlt(matrix, order);
  } catch (error) {
    if ((error as { code?: unknown }).code !== 'not_positive_definite') throw error;
    const vertex = free[Math.floor((error as { row: number }).row / stride)];
    throw badPose(`the pins hold the mesh near vertex ${vertex} too loosely to solve to working precision`);
  }
}

export function prepare(vertices: Float64Array, triangles: Uint32Array, pins: Pin[]): Solver {
  checkMesh(vertices, triangles);
  const n = vertices.length / 2;
  const rest = Float64Array.from(vertices);
  const mesh = Uint32Array.from(triangles);
  const { kinds, pinVertex } = checkPins(pins, n);

  // Which pin holds each vertex.
  const holderOf = new Int32Array(n).fill(-1);
  const ringOf = new Uint8Array(n);
  for (let i = 0; i < pinVertex.length; i++) {
    const v = pinVertex[i];
    if (holderOf[v] !== -1) throw badPose(`pin ${i} is on vertex ${v}, which pin ${holderOf[v]} already holds`);
    holderOf[v] = i;
  }
  for (let i = 0; i < pinVertex.length; i++) {
    if (kinds[i] !== 'bend') continue;
    for (const w of oneRing(mesh, pinVertex[i])) {
      if (holderOf[w] !== -1) {
        throw badPose(`pin ${i} is a bend pin whose one-ring vertex ${w} is already held by pin ${holderOf[w]}`);
      }
      holderOf[w] = i;
      ringOf[w] = 1;
    }
  }
  let heldCount = 0;
  for (let v = 0; v < n; v++) if (holderOf[v] !== -1) heldCount++;
  const held = new Int32Array(heldCount);
  const holder = new Int32Array(heldCount);
  const inRing = new Uint8Array(heldCount);
  const offset = new Float64Array(2 * heldCount);
  const heldIndex = new Int32Array(n).fill(-1);
  for (let v = 0, e = 0; v < n; v++) {
    if (holderOf[v] === -1) continue;
    held[e] = v;
    holder[e] = holderOf[v];
    inRing[e] = ringOf[v];
    if (ringOf[v] === 1) {
      const p = pinVertex[holderOf[v]];
      offset[2 * e] = rest[2 * v] - rest[2 * p];
      offset[2 * e + 1] = rest[2 * v + 1] - rest[2 * p + 1];
    }
    heldIndex[v] = e++;
  }

  // Parts and how many constrained vertices each holds.
  const root = partRoots(n, mesh);
  const heldInPart = new Int32Array(n);
  const firstHeld = new Int32Array(n).fill(-1);
  for (let e = 0; e < heldCount; e++) {
    const r = root[held[e]];
    heldInPart[r]++;
    if (firstHeld[r] === -1) firstHeld[r] = e;
  }
  const carried: number[] = [];
  const carrier: number[] = [];
  const free: number[] = [];
  const known: number[] = [];
  const freeIndex = new Int32Array(n).fill(-1);
  const knownIndex = new Int32Array(n).fill(-1);
  for (let v = 0; v < n; v++) {
    const count = heldInPart[root[v]];
    if (count === 1 && heldIndex[v] === -1) {
      carried.push(v);
      carrier.push(firstHeld[root[v]]);
    } else if (count >= 2) {
      if (heldIndex[v] === -1) {
        freeIndex[v] = free.length;
        free.push(v);
      } else {
        knownIndex[v] = known.length;
        known.push(heldIndex[v]);
      }
    }
  }
  const solved: number[] = [];
  for (let t = 0; t < mesh.length; t += 3) if (heldInPart[root[mesh[t]]] >= 2) solved.push(mesh[t], mesh[t + 1], mesh[t + 2]);
  const tri = Uint32Array.from(solved);
  checkPiecesHeld(n, tri, heldIndex);
  const m = tri.length / 3;
  const nf = free.length;
  const nk = known.length;

  const restCentred = new Float64Array(6 * m);
  const restEdges = new Float64Array(6 * m);
  const gRow: number[] = [];
  const gCol: number[] = [];
  const gVal: number[] = [];
  const gkRow: number[] = [];
  const gkCol: number[] = [];
  const gkVal: number[] = [];
  const hRow: number[] = [];
  const hCol: number[] = [];
  const hVal: number[] = [];
  const hkRow: number[] = [];
  const hkCol: number[] = [];
  const hkVal: number[] = [];
  const addH = (r: number, c: number, value: number): void => {
    const fr = freeIndex[r];
    if (fr < 0) return;
    const fc = freeIndex[c];
    if (fc >= 0) {
      hRow.push(fr);
      hCol.push(fc);
      hVal.push(value);
    } else {
      hkRow.push(fr);
      hkCol.push(knownIndex[c]);
      hkVal.push(value);
    }
  };
  const local = new Float64Array(36);
  const rowX = new Float64Array(6);
  const rowY = new Float64Array(6);
  const corner = [0, 0, 0];
  const px = [0, 0, 0];
  const py = [0, 0, 0];
  for (let t = 0; t < m; t++) {
    for (let s = 0; s < 3; s++) {
      corner[s] = tri[3 * t + s];
      px[s] = rest[2 * corner[s]];
      py[s] = rest[2 * corner[s] + 1];
    }
    const gx = (px[0] + px[1] + px[2]) / 3;
    const gy = (py[0] + py[1] + py[2]) / 3;
    for (let s = 0; s < 3; s++) {
      const next = s === 2 ? 0 : s + 1;
      restCentred[6 * t + 2 * s] = px[s] - gx;
      restCentred[6 * t + 2 * s + 1] = py[s] - gy;
      restEdges[6 * t + 2 * s] = px[next] - px[s];
      restEdges[6 * t + 2 * s + 1] = py[next] - py[s];
    }

    // Step 1: the triangle's part of E1 as a 6 x 6 matrix over (x, y) of its three corners. For
    // corner k against edge i -> j the residual is
    //   x: (1 - x) xi - y yi + x xj + y yj - xk
    //   y:  y xi + (1 - x) yi - y xj + x yj - yk.
    local.fill(0);
    for (let i = 0; i < 3; i++) {
      const j = i === 2 ? 0 : i + 1;
      const k = j === 2 ? 0 : j + 1;
      const dx = px[j] - px[i];
      const dy = py[j] - py[i];
      const ex = px[k] - px[i];
      const ey = py[k] - py[i];
      const length2 = dx * dx + dy * dy;
      const x = (ex * dx + ey * dy) / length2;
      const y = (ex * dy - ey * dx) / length2;
      rowX.fill(0);
      rowY.fill(0);
      rowX[2 * i] = 1 - x;
      rowX[2 * i + 1] = -y;
      rowX[2 * j] = x;
      rowX[2 * j + 1] = y;
      rowX[2 * k] = -1;
      rowY[2 * i] = y;
      rowY[2 * i + 1] = 1 - x;
      rowY[2 * j] = -y;
      rowY[2 * j + 1] = x;
      rowY[2 * k + 1] = -1;
      for (let r = 0; r < 6; r++) {
        for (let c = 0; c < 6; c++) local[6 * r + c] += rowX[r] * rowX[c] + rowY[r] * rowY[c];
      }
    }
    for (let r = 0; r < 6; r++) {
      const fr = freeIndex[corner[r >> 1]];
      if (fr < 0) continue;
      const row = 2 * fr + (r & 1);
      for (let c = 0; c < 6; c++) {
        const vc = corner[c >> 1];
        const fc = freeIndex[vc];
        if (fc >= 0) {
          gRow.push(row);
          gCol.push(2 * fc + (c & 1));
          gVal.push(local[6 * r + c]);
        } else {
          gkRow.push(row);
          gkCol.push(2 * knownIndex[vc] + (c & 1));
          gkVal.push(local[6 * r + c]);
        }
      }
    }

    // Step 2: one Laplacian term per triangle edge.
    for (let s = 0; s < 3; s++) {
      const a = corner[s];
      const b = corner[s === 2 ? 0 : s + 1];
      addH(a, a, 1);
      addH(b, b, 1);
      addH(a, b, -1);
      addH(b, a, -1);
    }
  }

  let step1: LdltFactor | null = null;
  let step1Known: CsrMatrix | null = null;
  let step2: LdltFactor | null = null;
  let step2Known: CsrMatrix | null = null;
  if (nf > 0) {
    const h = csrFromTriplets(nf, nf, hRow, hCol, hVal);
    step2Known = csrFromTriplets(nf, nk, hkRow, hkCol, hkVal);
    const order = reverseCuthillMcKee(h);
    step2 = factorHeld(h, order, free, 1);
    const g = csrFromTriplets(2 * nf, 2 * nf, gRow, gCol, gVal);
    step1Known = csrFromTriplets(2 * nf, 2 * nk, gkRow, gkCol, gkVal);
    const pairs = new Int32Array(2 * nf);
    for (let k = 0; k < nf; k++) {
      pairs[2 * k] = 2 * order[k];
      pairs[2 * k + 1] = 2 * order[k] + 1;
    }
    step1 = factorHeld(g, pairs, free, 2);
  }

  return {
    rest,
    kinds,
    pinVertex,
    held,
    holder,
    inRing,
    offset,
    carried: Int32Array.from(carried),
    carrier: Int32Array.from(carrier),
    free: Int32Array.from(free),
    freeIndex,
    known: Int32Array.from(known),
    triangles: tri,
    restCentred,
    restEdges,
    step1,
    step1Known,
    step2,
    step2Known,
  };
}

// Target of every held entry, x, y interleaved.
function targets(solver: Solver, poses: PinPose[]): Float64Array {
  const { kinds, rest, held, holder, inRing, offset } = solver;
  const pinCount = kinds.length;
  if (!Array.isArray(poses) || poses.length !== pinCount) {
    throw badPose(`expected ${pinCount} poses, one per pin, got ${Array.isArray(poses) ? poses.length : 'no array'}`);
  }
  const x = new Float64Array(pinCount);
  const y = new Float64Array(pinCount);
  const turnX = new Float64Array(pinCount); // scale * cos(rotation)
  const turnY = new Float64Array(pinCount); // scale * sin(rotation)
  for (let i = 0; i < pinCount; i++) {
    if (kinds[i] === 'fixed') continue;
    const pose = poses[i] as unknown;
    if (typeof pose !== 'object' || pose === null) throw badPose(`the pose of pin ${i} is not an object`);
    const fields = pose as { x?: unknown; y?: unknown; rotation?: unknown; scale?: unknown };
    if (!isFiniteNumber(fields.x) || !isFiniteNumber(fields.y)) throw badPose(`the pose of pin ${i} needs finite x and y`);
    x[i] = fields.x;
    y[i] = fields.y;
    if (kinds[i] === 'bend') {
      if (!isFiniteNumber(fields.rotation) || !isFiniteNumber(fields.scale)) {
        throw badPose(`the pose of bend pin ${i} needs finite rotation and scale`);
      }
      turnX[i] = fields.scale * cos(fields.rotation);
      turnY[i] = fields.scale * sin(fields.rotation);
    }
  }
  const target = new Float64Array(2 * held.length);
  for (let e = 0; e < held.length; e++) {
    const v = held[e];
    const i = holder[e];
    if (kinds[i] === 'fixed') {
      target[2 * e] = rest[2 * v];
      target[2 * e + 1] = rest[2 * v + 1];
    } else if (inRing[e] === 0) {
      target[2 * e] = x[i];
      target[2 * e + 1] = y[i];
    } else {
      const dx = offset[2 * e];
      const dy = offset[2 * e + 1];
      target[2 * e] = x[i] + (turnX[i] * dx - turnY[i] * dy);
      target[2 * e + 1] = y[i] + (turnY[i] * dx + turnX[i] * dy);
    }
  }
  return target;
}

export function solve(solver: Solver, poses: PinPose[]): Float64Array {
  const target = targets(solver, poses);
  const { rest, held, carried, carrier } = solver;
  const out = Float64Array.from(rest);
  for (let e = 0; e < held.length; e++) {
    out[2 * held[e]] = target[2 * e];
    out[2 * held[e] + 1] = target[2 * e + 1];
  }
  for (let c = 0; c < carried.length; c++) {
    const v = carried[c];
    const e = carrier[c];
    const u = held[e];
    out[2 * v] = rest[2 * v] + (target[2 * e] - rest[2 * u]);
    out[2 * v + 1] = rest[2 * v + 1] + (target[2 * e + 1] - rest[2 * u + 1]);
  }
  if (solver.step1 !== null) solveParts(solver, target, out);
  return out;
}

// Both steps for the parts with two or more constrained vertices; writes the free vertices of out.
function solveParts(solver: Solver, target: Float64Array, out: Float64Array): void {
  const { free, freeIndex, known, triangles, restCentred, restEdges } = solver;
  const step1 = solver.step1 as LdltFactor;
  const step2 = solver.step2 as LdltFactor;
  const nk = known.length;
  const q = new Float64Array(2 * nk);
  const qx = new Float64Array(nk);
  const qy = new Float64Array(nk);
  for (let k = 0; k < nk; k++) {
    qx[k] = q[2 * k] = target[2 * known[k]];
    qy[k] = q[2 * k + 1] = target[2 * known[k] + 1];
  }

  // Step 1: G_uu u = -G_uq q.
  const rhs = multiply(solver.step1Known as CsrMatrix, q);
  for (let i = 0; i < rhs.length; i++) rhs[i] = -rhs[i];
  const u = solveLdlt(step1, rhs);
  const mid = Float64Array.from(out);
  for (let f = 0; f < free.length; f++) {
    mid[2 * free[f]] = u[2 * f];
    mid[2 * free[f] + 1] = u[2 * f + 1];
  }

  // Step 2: b = -H_uq q plus, for each triangle edge i -> j with fitted vector d, +d at j and -d at i.
  const bx = multiply(solver.step2Known as CsrMatrix, qx);
  const by = multiply(solver.step2Known as CsrMatrix, qy);
  for (let i = 0; i < bx.length; i++) {
    bx[i] = -bx[i];
    by[i] = -by[i];
  }
  for (let t = 0; t < triangles.length / 3; t++) {
    const a = triangles[3 * t];
    const b = triangles[3 * t + 1];
    const c = triangles[3 * t + 2];
    const gx = (mid[2 * a] + mid[2 * b] + mid[2 * c]) / 3;
    const gy = (mid[2 * a + 1] + mid[2 * b + 1] + mid[2 * c + 1]) / 3;
    let dot = 0;
    let cross = 0;
    for (let s = 0; s < 3; s++) {
      const v = triangles[3 * t + s];
      const pxs = restCentred[6 * t + 2 * s];
      const pys = restCentred[6 * t + 2 * s + 1];
      const qxs = mid[2 * v] - gx;
      const qys = mid[2 * v + 1] - gy;
      dot += pxs * qxs + pys * qys;
      cross += pxs * qys - pys * qxs;
    }
    const norm = Math.sqrt(dot * dot + cross * cross);
    const cosine = norm > 0 ? dot / norm : 1;
    const sine = norm > 0 ? cross / norm : 0;
    for (let s = 0; s < 3; s++) {
      const i = triangles[3 * t + s];
      const j = triangles[3 * t + (s === 2 ? 0 : s + 1)];
      const ex = restEdges[6 * t + 2 * s];
      const ey = restEdges[6 * t + 2 * s + 1];
      const dx = cosine * ex - sine * ey;
      const dy = sine * ex + cosine * ey;
      const fj = freeIndex[j];
      if (fj >= 0) {
        bx[fj] += dx;
        by[fj] += dy;
      }
      const fi = freeIndex[i];
      if (fi >= 0) {
        bx[fi] -= dx;
        by[fi] -= dy;
      }
    }
  }
  const x = solveLdlt(step2, bx);
  const y = solveLdlt(step2, by);
  for (let f = 0; f < free.length; f++) {
    out[2 * free[f]] = x[f];
    out[2 * free[f] + 1] = y[f];
  }
}
