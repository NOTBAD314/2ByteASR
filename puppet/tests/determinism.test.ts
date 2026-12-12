import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';

import { cos, sin } from '../engine/det.ts';
import { createSurface, drawMesh, toBgra8 } from '../engine/raster.ts';
import type { Texture } from '../engine/raster.ts';

// The bytes of a render depend only on the request. The digests below were recorded from this
// implementation; a change to the arithmetic of det.ts or raster.ts shows up as a diff of them.
const DIGEST_A = 'c1efdd8fdbd09ad18c8d69110c176ed0483fb82a831326f3ac39c6cf2d847cdc';
const DIGEST_B = 'fc8412c8cf172d04f63cfe8eec29a12ef49da11c60f220c0a079489d19ac8537';

type Mesh = { positions: Float64Array; uvs: Float64Array; triangles: Uint32Array };
type Request = { seed: number; phase: number; amplitude: number; offset: number; opacity: number };

const A: Request = { seed: 1, phase: 0.3, amplitude: 6.5, offset: 0, opacity: 0.7 };
const B: Request = { seed: 2, phase: 1.7, amplitude: 11.25, offset: 9.5, opacity: 0.45 };

// lowbias32 integer hash.
function hash(n: number): number {
  let x = n >>> 0;
  x ^= x >>> 16;
  x = Math.imul(x, 0x7feb352d);
  x ^= x >>> 15;
  x = Math.imul(x, 0x846ca68b);
  x ^= x >>> 16;
  return x >>> 0;
}

// 32x32 hashed colours; alpha ramps across, with a transparent one-texel border.
function makeTexture(seed: number): Texture {
  const size = 32;
  const rgba = new Uint8Array(size * size * 4);
  for (let y = 0; y < size; y++) {
    for (let x = 0; x < size; x++) {
      const at = (y * size + x) * 4;
      const h = hash(seed * 4096 + y * size + x);
      rgba[at] = h & 255;
      rgba[at + 1] = (h >>> 8) & 255;
      rgba[at + 2] = (h >>> 16) & 255;
      rgba[at + 3] = x === 0 || y === 0 || x === size - 1 || y === size - 1 ? 0 : 40 + x * 7;
    }
  }
  return { width: size, height: size, rgba };
}

// A cells x cells grid over a square at (x0, y0), every vertex pushed by a wave made with det.ts.
function gridMesh(cells: number, x0: number, y0: number, size: number, phase: number, amplitude: number): Mesh {
  const side = cells + 1;
  const positions = new Float64Array(side * side * 2);
  const uvs = new Float64Array(side * side * 2);
  for (let j = 0; j < side; j++) {
    for (let i = 0; i < side; i++) {
      const v = (j * side + i) * 2;
      const angle = phase + i * 0.61 + j * 0.37;
      positions[v] = x0 + (i * size) / cells + amplitude * sin(angle);
      positions[v + 1] = y0 + (j * size) / cells + amplitude * cos(angle * 1.3);
      uvs[v] = (i * 32) / cells;
      uvs[v + 1] = (j * 32) / cells;
    }
  }
  const triangles: number[] = [];
  for (let j = 0; j < cells; j++) {
    for (let i = 0; i < cells; i++) {
      const a = j * side + i;
      if ((i + j) % 2 === 0) triangles.push(a, a + 1, a + side + 1, a, a + side + 1, a + side);
      else triangles.push(a, a + 1, a + side, a + 1, a + side + 1, a + side);
    }
  }
  return { positions, uvs, triangles: Uint32Array.from(triangles) };
}

// Two overlapping meshes on a 256x256 surface, the front one partly off the surface.
function renderBytes(request: Request): Uint8Array {
  const surface = createSurface(256, 256);
  const back = gridMesh(12, 20 + request.offset, 24, 200, request.phase, request.amplitude);
  drawMesh(surface, makeTexture(request.seed), back.positions, back.uvs, back.triangles, 1);
  const front = gridMesh(6, 150, 90 + request.offset, 150, request.phase * 2, request.amplitude / 2);
  drawMesh(surface, makeTexture(request.seed + 10), front.positions, front.uvs, front.triangles, request.opacity);
  return toBgra8(surface);
}

function sha256(bytes: Uint8Array): string {
  return createHash('sha256').update(bytes).digest('hex');
}

test('a 256x256 render has the recorded SHA-256', () => {
  assert.equal(sha256(renderBytes(A)), DIGEST_A);
  assert.equal(sha256(renderBytes(B)), DIGEST_B);
});

test('repeated and interleaved requests give identical bytes', () => {
  const first = renderBytes(A);
  const other = renderBytes(B);
  const again = renderBytes(A);
  assert.deepEqual(again, first);
  assert.notDeepEqual(other, first);
  assert.equal(sha256(renderBytes(B)), sha256(other));
  // Something was drawn, partly transparent and partly opaque.
  const alphas = new Set<number>();
  for (let i = 3; i < first.length; i += 4) alphas.add(first[i]);
  assert.ok(alphas.has(0) && alphas.size > 50, `${alphas.size} alpha values`);
});

test('drawMesh leaves its inputs unchanged', () => {
  const mesh = gridMesh(5, 10, 10, 100, 0.9, 4);
  const tex = makeTexture(3);
  const copies = [Float64Array.from(mesh.positions), Float64Array.from(mesh.uvs), Uint32Array.from(mesh.triangles), Uint8Array.from(tex.rgba)];
  const surface = createSurface(128, 128);
  drawMesh(surface, tex, mesh.positions, mesh.uvs, mesh.triangles, 0.9);
  assert.deepEqual([mesh.positions, mesh.uvs, mesh.triangles, tex.rgba], copies);
  const before = Float32Array.from(surface.data);
  toBgra8(surface);
  assert.deepEqual(surface.data, before);
});
