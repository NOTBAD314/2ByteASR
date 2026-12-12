import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';

import { clearBox, createSurface, drawMesh, toBgra8, unionBox } from '../engine/raster.ts';
import type { Box, Surface, Texture } from '../engine/raster.ts';

type Mesh = { positions: Float64Array; uvs: Float64Array; triangles: Uint32Array };

function texture(width: number, height: number, pixels: number[][]): Texture {
  assert.equal(pixels.length, width * height);
  return { width, height, rgba: Uint8Array.from(pixels.flat()) };
}

const WHITE = texture(1, 1, [[255, 255, 255, 255]]);

// Axis-aligned quad: vertex 0 (x0, y0), 1 (x1, y0), 2 (x1, y1), 3 (x0, y1); triangles 0-1-2 and 0-2-3.
function quad(x0: number, y0: number, x1: number, y1: number, u0: number, v0: number, u1: number, v1: number): Mesh {
  return {
    positions: Float64Array.of(x0, y0, x1, y0, x1, y1, x0, y1),
    uvs: Float64Array.of(u0, v0, u1, v0, u1, v1, u0, v1),
    triangles: Uint32Array.of(0, 1, 2, 0, 2, 3),
  };
}

function triangle(coords: number[]): Mesh {
  return { positions: Float64Array.from(coords), uvs: new Float64Array(6), triangles: Uint32Array.of(0, 1, 2) };
}

function draw(surface: Surface, tex: Texture, mesh: Mesh, opacity = 1): void {
  drawMesh(surface, tex, mesh.positions, mesh.uvs, mesh.triangles, opacity);
}

function render(width: number, height: number, tex: Texture, mesh: Mesh, opacity = 1): Uint8Array {
  const surface = createSurface(width, height);
  draw(surface, tex, mesh, opacity);
  return toBgra8(surface);
}

// Expected BGRA bytes written as [r, g, b, a] pixels.
function bgra(pixels: number[][]): Uint8Array {
  return Uint8Array.from(pixels.flatMap(([r, g, b, a]) => [b, g, r, a]));
}

// One character per pixel from the alpha byte: '#' 255, '+' 128, '.' 0, '?' anything else.
function alphaMap(bytes: Uint8Array, width: number): string[] {
  const rows: string[] = [];
  for (let at = 0; at < bytes.length; at += width * 4) {
    let row = '';
    for (let x = 0; x < width; x++) {
      const a = bytes[at + x * 4 + 3];
      row += a === 255 ? '#' : a === 128 ? '+' : a === 0 ? '.' : '?';
    }
    rows.push(row);
  }
  return rows;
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

test('createSurface gives a transparent surface of premultiplied floats', () => {
  const surface = createSurface(3, 2);
  assert.equal(surface.width, 3);
  assert.equal(surface.height, 2);
  assert.ok(surface.data instanceof Float32Array);
  assert.equal(surface.data.length, 3 * 2 * 4);
  assert.ok(surface.data.every((value) => value === 0));
  assert.deepEqual(toBgra8(surface), new Uint8Array(24));
  for (const [width, height] of [[0, 1], [1, 0], [-1, 2], [1.5, 2], [32769, 1], [1, 32769], [NaN, 1]]) {
    assert.throws(() => createSurface(width, height), RangeError, `${width} x ${height}`);
  }
});

test('a 2x2 texture mapped 1:1 onto a 2x2 surface gives back the texture bytes', () => {
  // Pixel centres (0.5, 0.5) ... map to texel centres, so every sample is one texel with weight 1.
  // A texel of alpha 1 still keeps its colour: (255 * 1/255^2) / (1/255) * 255 = 255.
  const pixels = [[200, 100, 50, 255], [10, 20, 30, 128], [0, 0, 0, 0], [255, 255, 255, 1]];
  const bytes = render(2, 2, texture(2, 2, pixels), quad(0, 0, 2, 2, 0, 0, 2, 2));
  assert.deepEqual(bytes, bgra(pixels));
});

test('the same quad scaled x2: bilinear values at all 16 pixels', () => {
  // Opaque 2x2 texture, T00 top-left, T10 top-right, T01 bottom-left, T11 bottom-right:
  const T00 = [16, 32, 240];
  const T10 = [160, 64, 0];
  const T01 = [0, 240, 96];
  const T11 = [240, 128, 208];
  // Output pixel i has centre i + 0.5, so u = (i + 0.5) / 2 = 0.25, 0.75, 1.25, 1.75 and the sample
  // point u - 0.5 = -0.25, 0.25, 0.75, 1.25. Clamped at the border, the weight of the first texel
  // along each axis is a = [1, 0.75, 0.25, 0]; pixel (i, j) = a_i a_j T00 + (1-a_i) a_j T10
  // + a_i (1-a_j) T01 + (1-a_i)(1-a_j) T11. Worked example, pixel (1, 1), red:
  // 0.5625 * 16 + 0.1875 * 160 + 0.1875 * 0 + 0.0625 * 240 = 9 + 30 + 0 + 15 = 54.
  // Pixel (2, 1), green: a = (0.25, 0.75): 0.1875 * 32 + 0.5625 * 64 + 0.0625 * 240 + 0.1875 * 128
  // = 6 + 36 + 15 + 24 = 81. Every value is a whole number (all texels are multiples of 16).
  const expected = [
    [16, 32, 240], [52, 40, 180], [124, 56, 60], [160, 64, 0],
    [12, 84, 204], [54, 83, 166], [138, 81, 90], [180, 80, 52],
    [4, 188, 132], [58, 169, 138], [166, 131, 150], [220, 112, 156],
    [0, 240, 96], [60, 212, 124], [180, 156, 180], [240, 128, 208],
  ];
  const tex = texture(2, 2, [[...T00, 255], [...T10, 255], [...T01, 255], [...T11, 255]]);
  const bytes = render(4, 4, tex, quad(0, 0, 4, 4, 0, 0, 2, 2));
  assert.deepEqual(bytes, bgra(expected.map((rgb) => [...rgb, 255])));
});

test('sampling is premultiplied: a transparent texel does not bleed its colour', () => {
  // Texels: opaque red, transparent green. The pixel samples halfway (u = 1.0, fx = 0.5):
  // alpha 0.5 * 255 + 0.5 * 0 = 127.5 -> 0.5; premultiplied red 0.5 * 1 + 0.5 * 0 = 0.5, green 0.
  // Straight colour 0.5 / 0.5 = red 255, green 0; alpha 127.5 rounds half up to 128.
  // (Interpolating straight colours would give green 128.)
  const tex = texture(2, 1, [[255, 0, 0, 255], [0, 255, 0, 0]]);
  assert.deepEqual(render(1, 1, tex, quad(0, 0, 1, 1, 0.5, 0, 1.5, 1)), bgra([[255, 0, 0, 128]]));
});

test('a half-transparent texel over an opaque pixel blends source-over', () => {
  // Opaque blue first, then (255, 0, 0, 128): source premultiplied (128/255, 0, 0, 128/255).
  // out = src + dst * (1 - 128/255): red 128/255, green 0, blue 127/255, alpha 128/255 + 127/255 = 1.
  // Bytes: red 128, green 0, blue 127, alpha 255.
  const surface = createSurface(1, 1);
  draw(surface, texture(1, 1, [[0, 0, 255, 255]]), quad(0, 0, 1, 1, 0, 0, 1, 1));
  draw(surface, texture(1, 1, [[255, 0, 0, 128]]), quad(0, 0, 1, 1, 0, 0, 1, 1));
  assert.deepEqual(toBgra8(surface), bgra([[128, 0, 127, 255]]));
});

test('opacity scales the source', () => {
  const tex = texture(1, 1, [[200, 100, 50, 255]]);
  const mesh = quad(0, 0, 1, 1, 0, 0, 1, 1);
  // Over transparent: premultiplied (200/255, 100/255, 50/255, 1) * 0.5; straight colour is unchanged,
  // alpha 0.5 * 255 = 127.5 -> 128 (half up).
  assert.deepEqual(render(1, 1, tex, mesh, 0.5), bgra([[200, 100, 50, 128]]));
  // Over opaque black: (0.5 * 200/255 + 0, ..., 0.5 + 1 * (1 - 0.5) = 1) -> (100, 50, 25, 255).
  const surface = createSurface(1, 1);
  draw(surface, texture(1, 1, [[0, 0, 0, 255]]), mesh);
  draw(surface, tex, mesh, 0.5);
  assert.deepEqual(toBgra8(surface), bgra([[100, 50, 25, 255]]));
  // Opacity 0 (or NaN) draws nothing; above 1 counts as 1.
  assert.deepEqual(render(1, 1, tex, mesh, 0), new Uint8Array(4));
  assert.deepEqual(render(1, 1, tex, mesh, NaN), new Uint8Array(4));
  assert.deepEqual(render(1, 1, tex, mesh, 3), render(1, 1, tex, mesh, 1));
});

test('a right triangle covers exactly the pixels of the top-left rule', () => {
  // Triangle A (0.5, 0.5), B (3.5, 0.5), C (0.5, 3.5) on a 4x4 surface. Pixel (i, j) has its centre
  // at (i + 0.5, j + 0.5), so the corners sit on centres and many centres lie exactly on an edge:
  //
  //          i=0  i=1  i=2  i=3
  //    j=0    A    T    T    B      T: on AB (y = 0.5), a top edge          -> in
  //    j=1    L    o    h    .      L: on AC (x = 0.5), a left edge         -> in
  //    j=2    L    h    .    .      h: on BC (x + y = 4), a right edge      -> out
  //    j=3    C    .    .    .      o: strictly inside (x + y < 4)          -> in
  //                                 A is on AB and AC -> in; B and C are on BC -> out
  //
  // Covered: row 0 i = 0..2, row 1 i = 0..1, row 2 i = 0. Six pixels.
  const first = [0.5, 0.5, 3.5, 0.5, 0.5, 3.5];
  assert.deepEqual(alphaMap(render(4, 4, WHITE, triangle(first)), 4), ['###.', '##..', '#...', '....']);
  // The other half of the square, B (3.5, 0.5), D (3.5, 3.5), C (0.5, 3.5): the hypotenuse is now its
  // left edge (centres on it are in), x = 3.5 is a right edge and y = 3.5 a bottom edge (out).
  const second = [3.5, 0.5, 3.5, 3.5, 0.5, 3.5];
  assert.deepEqual(alphaMap(render(4, 4, WHITE, triangle(second)), 4), ['....', '..#.', '.##.', '....']);
  // Together at half opacity: the 3x3 square, every pixel once (128), none twice (191).
  const both: Mesh = {
    positions: Float64Array.of(0.5, 0.5, 3.5, 0.5, 3.5, 3.5, 0.5, 3.5),
    uvs: new Float64Array(8),
    triangles: Uint32Array.of(0, 1, 3, 1, 2, 3),
  };
  assert.deepEqual(alphaMap(render(4, 4, WHITE, both, 0.5), 4), ['+++.', '+++.', '+++.', '....']);
  // Either winding, same pixels.
  assert.deepEqual(alphaMap(render(4, 4, WHITE, triangle([0.5, 0.5, 0.5, 3.5, 3.5, 0.5])), 4), ['###.', '##..', '#...', '....']);
});

// The snapping raster.ts documents: positions go to the nearest 1/256 px, ties upwards.
function grid(v: number): number {
  return Math.round(v * 256) / 256;
}

// Quads for the shared-diagonal test, corners in order around the quad. All are on the 1/256 px
// grid except seeds 100-129, which keep full double precision to check the snapping.
function seededQuad(seed: number): number[] {
  const f = (k: number): number => hash(seed * 64 + k) / 4294967296;
  if (seed < 130) {
    // A perturbed rectangle inside the 24x24 surface, fractional corners.
    const x0 = 1 + 6 * f(0);
    const y0 = 1 + 6 * f(1);
    const x1 = 14 + 8 * f(2);
    const y1 = 14 + 8 * f(3);
    const d = (k: number): number => 3 * f(k) - 1.5;
    const corners = [x0 + d(4), y0 + d(5), x1 + d(6), y0 + d(7), x1 + d(8), y1 + d(9), x0 + d(10), y1 + d(11)];
    return seed < 100 ? corners.map(grid) : corners;
  }
  if (seed < 160) {
    // Corners at pixel centres. The diagonal P0-P2 steps (a, b) k times and passes through k - 1
    // centres between its ends; the other diagonal crosses it at the centre M, which it also hits.
    const pick = (k: number, n: number): number => Math.floor(f(k) * n);
    const x0 = 0.5 + pick(0, 4);
    const y0 = 0.5 + pick(1, 4);
    const a = 1 + pick(2, 3);
    const b = 1 + pick(3, 3);
    const k = 4 + pick(4, 3);
    const mx = x0 + 2 * a;
    const my = y0 + 2 * b;
    const s = 1 + pick(5, 3);
    const t = 1 + pick(6, 3);
    return [x0, y0, mx - s * b, my + s * a, x0 + k * a, y0 + k * b, mx + t * b, my - t * a];
  }
  if (seed < 180) {
    // Huge quads on the pixel-centre lattice: M is a centre and the diagonals step in whole pixels, so
    // both pass exactly through centres on the surface while their ends are about 30000 px away
    // (b = 0 gives a horizontal diagonal, a top edge for one of its triangles).
    const mx = 4.5 + Math.floor(16 * f(0));
    const my = 4.5 + Math.floor(16 * f(1));
    const a = 1 + Math.floor(4 * f(2));
    const b = Math.floor(9 * f(3)) - 4;
    const reach = Math.max(a, Math.abs(b));
    const steps = (k: number, base: number): number => Math.floor((base + 2000 * f(k)) / reach);
    const ka = steps(4, 29000);
    const kc = steps(5, 29000);
    const kb = steps(6, 20000);
    const kd = steps(7, 20000);
    return [mx - ka * a, my - ka * b, mx - kb * b, my + kb * a, mx + kc * a, my + kc * b, mx + kd * b, my - kd * a];
  }
  // Huge quads with fractional corners out towards +-32768 px; both diagonals cross the surface at M.
  const mx = 4 + 16 * f(0);
  const my = 4 + 16 * f(1);
  const dx = 0.3 + f(2);
  const dy = 2 * f(3) - 1;
  const reach = Math.max(Math.abs(dx), Math.abs(dy));
  const along = (k: number): number => (28000 + 4000 * f(k)) / reach;
  const across = (k: number): number => (20000 + 12000 * f(k)) / reach;
  const a = along(4);
  const c = along(5);
  const b = across(6);
  const d = across(7);
  return [mx - a * dx, my - a * dy, mx - b * dy, my + b * dx, mx + c * dx, my + c * dy, mx + d * dy, my - d * dx].map(grid);
}

// Exact classification of a pixel centre against a convex quad, in 1/256 px integers.
function classify(corners: number[], px: number, py: number, orientation: number): 'in' | 'out' | 'edge' {
  let onEdge = false;
  for (let k = 0; k < 4; k++) {
    const ax = corners[2 * k] * 256;
    const ay = corners[2 * k + 1] * 256;
    const bx = corners[(2 * k + 2) % 8] * 256;
    const by = corners[(2 * k + 3) % 8] * 256;
    const cross = ((bx - ax) * (py - ay) - (by - ay) * (px - ax)) * orientation;
    if (cross < 0) return 'out';
    if (cross === 0) onEdge = true;
  }
  return onEdge ? 'edge' : 'in';
}

test('two triangles sharing a diagonal tile exactly: 200 seeded quads, no seam, no double cover', () => {
  const size = 24;
  let centresOnDiagonal = 0;
  let hugeQuads = 0;
  let snappingDecided = 0;
  for (let seed = 0; seed < 200; seed++) {
    const given = seededQuad(seed);
    const corners = given.map(grid); // the geometry the rasteriser draws
    let area = 0;
    for (let k = 0; k < 4; k++) {
      area += corners[2 * k] * corners[(2 * k + 3) % 8] - corners[(2 * k + 2) % 8] * corners[2 * k + 1];
    }
    const orientation = Math.sign(area);
    for (let k = 0; k < 4; k++) {
      const [ax, ay, bx, by, cx, cy] = [0, 1, 2, 3, 4, 5].map((i) => corners[(2 * k + i) % 8]);
      assert.ok(((bx - ax) * (cy - ay) - (by - ay) * (cx - ax)) * orientation > 0, `seed ${seed}: quad is not convex`);
    }
    if (Math.max(...corners.map(Math.abs)) > 20000) hugeQuads++;
    // Alternate the diagonal; on every third seed the second triangle has the other winding.
    const triangles = seed % 2 === 0 ? [0, 1, 2, 0, 2, 3] : [0, 1, 3, 1, 2, 3];
    if (seed % 3 === 0) [triangles[4], triangles[5]] = [triangles[5], triangles[4]];
    const mesh: Mesh = { positions: Float64Array.from(given), uvs: new Float64Array(8), triangles: Uint32Array.from(triangles) };
    const opaque = render(size, size, WHITE, mesh, 1);
    const half = render(size, size, WHITE, mesh, 0.5);
    const [d0, d1] = seed % 2 === 0 ? [0, 2] : [1, 3];
    for (let j = 0; j < size; j++) {
      for (let i = 0; i < size; i++) {
        const px = 256 * i + 128;
        const py = 256 * j + 128;
        const where = classify(corners, px, py, orientation);
        if (where !== classify(given, px, py, orientation)) snappingDecided++;
        const alpha = opaque[(j * size + i) * 4 + 3];
        const halfAlpha = half[(j * size + i) * 4 + 3];
        const label = `seed ${seed}, pixel (${i}, ${j}) ${where}`;
        if (where === 'in') {
          assert.equal(alpha, 255, label);
          assert.equal(halfAlpha, 128, label);
          const ax = corners[2 * d0] * 256;
          const ay = corners[2 * d0 + 1] * 256;
          const bx = corners[2 * d1] * 256;
          const by = corners[2 * d1 + 1] * 256;
          if ((bx - ax) * (py - ay) - (by - ay) * (px - ax) === 0) centresOnDiagonal++;
        } else if (where === 'out') {
          assert.equal(alpha, 0, label);
          assert.equal(halfAlpha, 0, label);
        } else {
          assert.ok(alpha === 0 || alpha === 255, label);
          assert.ok(halfAlpha === 0 || halfAlpha === 128, label);
        }
      }
    }
  }
  // The exact case was exercised: pixel centres lying on the shared diagonal itself (413 of them
  // when this was written).
  assert.ok(centresOnDiagonal >= 45, `only ${centresOnDiagonal} centres on a diagonal`);
  assert.equal(hugeQuads, 40);
  // For the full-precision quads, snapping to 1/256 px moved some centres across an edge or onto it;
  // the checks above expected the snapped answer there.
  assert.ok(snappingDecided > 0, 'no pixel depended on the snapping');
});

test('clipping: partly outside, wholly outside, and far bigger than the surface', { timeout: 10000 }, () => {
  // Quad x -3..1, y 1..5 on a 3x3 surface: centre x = 0.5 is inside, 1.5 is past x = 1; centres
  // y = 1.5 and 2.5 are inside, 3.5 and beyond are off the surface.
  assert.deepEqual(alphaMap(render(3, 3, WHITE, quad(-3, 1, 1, 5, 0, 0, 1, 1)), 3), ['...', '#..', '#..']);
  for (const [x0, y0, x1, y1] of [[3, 0, 6, 3], [0, 3, 3, 6], [-9, -9, -1, -1], [100000, 5, 100010, 9], [-1e9, -1e9, -1e9 + 10, -1e9 + 10]]) {
    assert.deepEqual(render(3, 3, WHITE, quad(x0, y0, x1, y1, 0, 0, 1, 1)), new Uint8Array(36), `${x0},${y0}`);
  }
  // A quad far bigger than the surface: every pixel exactly once.
  const big = render(5, 4, WHITE, quad(-30000.25, -29000.5, 31000.75, 30000.125, 0, 0, 1, 1), 0.5);
  assert.deepEqual(alphaMap(big, 5), ['+++++', '+++++', '+++++', '+++++']);
  // Vertices a million pixels out (beyond the exact range, so clamped) still cover the surface, quickly.
  assert.deepEqual(alphaMap(render(4, 4, WHITE, triangle([-1e6, -1e6, 1e6, -1e6, 0, 1e6])), 4), ['####', '####', '####', '####']);
});

test('degenerate and non-finite triangles draw nothing', () => {
  for (const coords of [
    [0, 0, 2, 2, 4, 4], // collinear
    [1, 1, 1, 1, 3, 2], // two vertices in the same place
    [1, 1, 1, 1, 1, 1], // a point
    [1, 1.001, 3, 0.999, 2, 1], // collinear after snapping: 1.001 * 256 = 256.256 and 0.999 * 256 = 255.744 both -> 256
    [0, 0, 4, 0, NaN, 4],
    [0, 0, Infinity, 0, 0, 4],
  ]) {
    assert.deepEqual(render(4, 4, WHITE, triangle(coords)), new Uint8Array(64), String(coords));
  }
  const nanUv: Mesh = { positions: Float64Array.of(0, 0, 4, 0, 0, 4), uvs: Float64Array.of(0, 0, NaN, 0, 0, 0), triangles: Uint32Array.of(0, 1, 2) };
  assert.deepEqual(render(4, 4, WHITE, nanUv), new Uint8Array(64));
});

test('a triangle whose uv set-up overflows draws nothing, so no pixel becomes NaN', () => {
  // Finite uvs 2e308 apart: (uB - uA) / area is Infinity, and interpolating gives Infinity or NaN.
  const surface = createSurface(4, 4);
  draw(surface, WHITE, quad(0, 0, 4, 4, 0, 0, 1, 1), 0.5);
  const before = Float32Array.from(surface.data);
  const huge: Mesh = {
    positions: Float64Array.of(0, 0, 4, 0, 0, 4),
    uvs: Float64Array.of(-1e308, 0, 1e308, 0, 0, 1e308),
    triangles: Uint32Array.of(0, 1, 2),
  };
  draw(surface, WHITE, huge);
  assert.ok(surface.data.every((value) => Number.isFinite(value)), 'no NaN or Infinity');
  assert.deepEqual(surface.data, before);
});

test('either winding and any rotation of a triangle give the same picture', () => {
  const pixels: number[][] = [];
  for (let i = 0; i < 16; i++) pixels.push([hash(i) & 255, hash(i + 100) & 255, hash(i + 200) & 255, 64 + (hash(i + 300) % 192)]);
  const tex = texture(4, 4, pixels);
  // A fan of six triangles around (5.3, 4.7), fractional corners, uvs spread over the texture.
  const positions = Float64Array.of(5.3, 4.7, 9.1, 4.2, 7.6, 8.9, 3.2, 9.3, 0.7, 5.1, 2.4, 0.6, 7.9, 0.9);
  const uvs = Float64Array.of(2.1, 1.9, 3.9, 1.7, 3.1, 3.8, 1.2, 3.9, 0.2, 2.2, 0.9, 0.1, 3.3, 0.3);
  const fan = (order: (centre: number, a: number, b: number) => number[]): Uint32Array => {
    const indices: number[] = [];
    for (let i = 1; i <= 6; i++) indices.push(...order(0, i, i === 6 ? 1 : i + 1));
    return Uint32Array.from(indices);
  };
  const picture = (triangles: Uint32Array): Uint8Array => render(10, 10, tex, { positions, uvs, triangles }, 0.8);
  const reference = picture(fan((c, a, b) => [c, a, b]));
  assert.ok(reference.some((byte) => byte !== 0));
  assert.deepEqual(picture(fan((c, a, b) => [c, b, a])), reference, 'reversed winding');
  assert.deepEqual(picture(fan((c, a, b) => [a, b, c])), reference, 'rotated');
  assert.deepEqual(picture(fan((c, a, b) => [b, a, c])), reference, 'rotated and reversed');
});

test('toBgra8 un-premultiplies, rounds half up and zeroes transparent pixels', () => {
  const surface: Surface = {
    width: 4,
    height: 1,
    data: Float32Array.of(
      0.5, 0.25, 0.125, 0.5, // straight (1, 0.5, 0.25): 255, 127.5 -> 128, 63.75 -> 64; alpha 127.5 -> 128
      0.3, 0.2, 0.1, 0.001, // alpha 0.255 -> 0: all four bytes 0
      0.6, 0, 0, 0.5, // premultiplied colour above alpha (rounding noise): clamped to 255
      0, 0, 0, 0,
    ),
  };
  assert.deepEqual(toBgra8(surface), Uint8Array.from([64, 128, 255, 128, 0, 0, 0, 0, 0, 0, 255, 128, 0, 0, 0, 0]));
});

// ---------------------------------------------------------------- recorded scenes, and the box drawMesh reports

// Seeded scenes: overlapping, thin and degenerate triangles, some partly or wholly off the surface, uvs
// past the texture, textures with transparent and part-transparent texels, four opacities. Each is drawn
// twice over, the second time with the triangles in reverse order.
function scene(seed: number): { width: number; height: number; tex: Texture; mesh: Mesh; opacity: number } {
  const at = (k: number): number => hash(seed * 7919 + k);
  const width = 1 + (at(0) % 100);
  const height = 1 + (at(1) % 80);
  const tw = 1 + (at(2) % 12);
  const th = 1 + (at(3) % 12);
  const rgba = new Uint8Array(tw * th * 4);
  for (let i = 0; i < rgba.length; i++) rgba[i] = at(100 + i) & 255;
  for (let i = 3; i < rgba.length; i += 4) {
    if (at(5000 + i) % 4 === 0) rgba[i] = 0;
    else if (at(5000 + i) % 4 === 1) rgba[i] = 255;
  }
  const count = 3 + (at(4) % 40);
  const positions = new Float64Array(2 * count);
  const uvs = new Float64Array(2 * count);
  for (let i = 0; i < count; i++) {
    // Mostly on the surface and up to 30 % past it; every third coordinate off the 1/256 px grid.
    const fine = i % 3 === 0 ? (at(9000 + i) % 1000) / 7919 : 0;
    positions[2 * i] = ((at(10000 + 4 * i) % 1601) / 1000 - 0.3) * width + fine;
    positions[2 * i + 1] = ((at(10001 + 4 * i) % 1601) / 1000 - 0.3) * height - fine;
    uvs[2 * i] = (at(10002 + 4 * i) % 1000) / 1000 * (tw + 4) - 2;
    uvs[2 * i + 1] = (at(10003 + 4 * i) % 1000) / 1000 * (th + 4) - 2;
  }
  const triangles = new Uint32Array(3 * count);
  for (let i = 0; i < triangles.length; i++) triangles[i] = at(20000 + i) % count;
  return { width, height, tex: { width: tw, height: th, rgba }, mesh: { positions, uvs, triangles }, opacity: [1, 0.7, 0.33, 2][seed % 4] };
}

function reversed(mesh: Mesh): Mesh {
  const triangles = new Uint32Array(mesh.triangles.length);
  for (let t = 0; t < triangles.length; t += 3) triangles.set(mesh.triangles.subarray(t, t + 3), triangles.length - 3 - t);
  return { ...mesh, triangles };
}

// Recorded from the rasteriser before its inner loops were tightened: the bytes and floats of 60 scenes.
const SCENES_DIGEST = '51fcd71b63b0a2f148180818287e00e10cf9146a4e62ae279cdfd057eb10a2b1';

test('seeded scenes keep their recorded bytes and floats', () => {
  const digest = createHash('sha256');
  for (let seed = 0; seed < 60; seed++) {
    const { width, height, tex, mesh, opacity } = scene(seed);
    const surface = createSurface(width, height);
    draw(surface, tex, mesh, opacity);
    draw(surface, tex, reversed(mesh), opacity);
    digest.update(toBgra8(surface));
    digest.update(new Uint8Array(surface.data.buffer));
  }
  assert.equal(digest.digest('hex'), SCENES_DIGEST);
});

function union(a: Box | null, b: Box | null): Box | null {
  if (a === null || b === null) return a ?? b;
  return { x0: Math.min(a.x0, b.x0), y0: Math.min(a.y0, b.y0), x1: Math.max(a.x1, b.x1), y1: Math.max(a.y1, b.y1) };
}

test('drawMesh answers a box on the surface holding every pixel it wrote, and null when it wrote none', () => {
  let boxes = 0;
  for (let seed = 0; seed < 60; seed++) {
    const { width, height, tex, mesh, opacity } = scene(seed);
    const surface = createSurface(width, height);
    const box = union(drawMesh(surface, tex, mesh.positions, mesh.uvs, mesh.triangles, opacity),
      drawMesh(surface, tex, mesh.positions, mesh.uvs, reversed(mesh).triangles, opacity));
    if (box !== null) {
      boxes++;
      assert.ok(Number.isInteger(box.x0) && Number.isInteger(box.y0) && Number.isInteger(box.x1) && Number.isInteger(box.y1), `seed ${seed}`);
      assert.ok(box.x0 >= 0 && box.y0 >= 0 && box.x0 <= box.x1 && box.y0 <= box.y1 && box.x1 < width && box.y1 < height, `seed ${seed}: ${JSON.stringify(box)}`);
    }
    for (let y = 0; y < height; y++) {
      for (let x = 0; x < width; x++) {
        const inside = box !== null && x >= box.x0 && x <= box.x1 && y >= box.y0 && y <= box.y1;
        const at = (y * width + x) * 4;
        if (!inside) assert.deepEqual([...surface.data.subarray(at, at + 4)], [0, 0, 0, 0], `seed ${seed}: pixel (${x}, ${y}) outside the box`);
      }
    }
  }
  assert.ok(boxes > 40, `${boxes} scenes drew something`);
  const surface = createSurface(4, 4);
  const square = quad(0, 0, 4, 4, 0, 0, 1, 1);
  assert.equal(drawMesh(surface, WHITE, square.positions, square.uvs, square.triangles, 0), null, 'opacity 0');
  const away = quad(10, 10, 14, 14, 0, 0, 1, 1);
  assert.equal(drawMesh(surface, WHITE, away.positions, away.uvs, away.triangles, 1), null, 'off the surface');
  assert.equal(drawMesh(surface, WHITE, Float64Array.of(1, 1, 2, 2, 3, 3), new Float64Array(6), Uint32Array.of(0, 1, 2), 1), null, 'no area');
  assert.deepEqual(drawMesh(surface, WHITE, quad(1, 1, 3, 2, 0, 0, 1, 1).positions, square.uvs, square.triangles, 1), { x0: 1, y0: 1, x1: 2, y1: 1 });
  assert.ok(surface.data.every((value) => value === 0) === false);
});

test('toBgra8 within a box holding every drawn pixel gives the bytes of the whole surface', () => {
  for (let seed = 0; seed < 60; seed++) {
    const { width, height, tex, mesh, opacity } = scene(seed);
    const surface = createSurface(width, height);
    const box = union(drawMesh(surface, tex, mesh.positions, mesh.uvs, mesh.triangles, opacity),
      drawMesh(surface, tex, mesh.positions, mesh.uvs, reversed(mesh).triangles, opacity));
    assert.deepEqual(toBgra8(surface, box), toBgra8(surface), `seed ${seed}`);
  }
  const surface = createSurface(3, 2);
  assert.deepEqual(toBgra8(surface, null), new Uint8Array(24));
  for (const box of [{ x0: -1, y0: 0, x1: 1, y1: 1 }, { x0: 0, y0: 0, x1: 3, y1: 1 }, { x0: 0, y0: 0, x1: 2, y1: 2 },
    { x0: 2, y0: 0, x1: 1, y1: 1 }, { x0: 0.5, y0: 0, x1: 1, y1: 1 }]) {
    assert.throws(() => toBgra8(surface, box), RangeError, JSON.stringify(box));
  }
});

test('clearBox makes the pixels in the box transparent and leaves the others; unionBox joins boxes', () => {
  for (const box of [{ x0: 1, y0: 1, x1: 3, y1: 2 }, { x0: 0, y0: 1, x1: 4, y1: 2 }, { x0: 2, y0: 0, x1: 2, y1: 3 }, { x0: 0, y0: 0, x1: 4, y1: 3 }]) {
    const surface = createSurface(5, 4);
    surface.data.fill(0.5);
    clearBox(surface, box);
    for (let y = 0; y < 4; y++) {
      for (let x = 0; x < 5; x++) {
        const inside = x >= box.x0 && x <= box.x1 && y >= box.y0 && y <= box.y1;
        const at = (y * 5 + x) * 4;
        assert.deepEqual([...surface.data.subarray(at, at + 4)], inside ? [0, 0, 0, 0] : [0.5, 0.5, 0.5, 0.5], `${JSON.stringify(box)} (${x}, ${y})`);
      }
    }
  }
  const surface = createSurface(2, 2);
  surface.data.fill(0.25);
  clearBox(surface, null);
  assert.ok(surface.data.every((value) => value === 0.25));
  assert.throws(() => clearBox(surface, { x0: 0, y0: 0, x1: 2, y1: 0 }), RangeError);
  assert.deepEqual(unionBox({ x0: 1, y0: 5, x1: 3, y1: 6 }, { x0: 2, y0: 0, x1: 7, y1: 1 }), { x0: 1, y0: 0, x1: 7, y1: 6 });
  assert.deepEqual(unionBox(null, { x0: 2, y0: 0, x1: 7, y1: 1 }), { x0: 2, y0: 0, x1: 7, y1: 1 });
  assert.equal(unionBox(null, null), null);
});

test('bad arguments throw RangeError', () => {
  const surface = createSurface(2, 2);
  const mesh = quad(0, 0, 2, 2, 0, 0, 1, 1);
  const { positions, uvs, triangles } = mesh;
  assert.throws(() => drawMesh(surface, WHITE, positions, new Float64Array(6), triangles, 1), RangeError, 'uvs length');
  assert.throws(() => drawMesh(surface, WHITE, Float64Array.of(0, 0, 1), Float64Array.of(0, 0, 1), Uint32Array.of(), 1), RangeError, 'odd positions');
  assert.throws(() => drawMesh(surface, WHITE, positions, uvs, Uint32Array.of(0, 1), 1), RangeError, 'not triples');
  assert.throws(() => drawMesh(surface, WHITE, positions, uvs, Uint32Array.of(0, 1, 4), 1), RangeError, 'index 4 of 4');
  assert.throws(() => drawMesh(surface, { width: 2, height: 2, rgba: new Uint8Array(15) }, positions, uvs, triangles, 1), RangeError, 'short texture');
  assert.throws(() => drawMesh(surface, { width: 0, height: 2, rgba: new Uint8Array(0) }, positions, uvs, triangles, 1), RangeError, 'empty texture');
  assert.throws(() => drawMesh({ width: 2, height: 2, data: new Float32Array(15) }, WHITE, positions, uvs, triangles, 1), RangeError, 'short surface');
  assert.throws(() => toBgra8({ width: 2, height: 2, data: new Float32Array(15) }), RangeError, 'short surface to bytes');
});
