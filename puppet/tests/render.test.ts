import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';

import { describeOpen, newScratch, openDocument, renderFrame } from '../engine/render.ts';
import type { Texture } from '../engine/raster.ts';
import {
  alphaMap, BLUE, CLEAR, codeOf, draggable, generated, GREY, hashedTexture, makeTexture, MARKED, MARKED_STAGE, onePart, pixelAt,
  placed, puppetDocument, RED, solid, straightBgra,
} from './helpers.ts';
import type { Fields, Rgba } from './helpers.ts';

// Expected pictures come from the textures themselves (a 1:1 draw gives back the texels), from
// hand-derived pixel maps, or from a second document that reaches the same geometry another way.

function textures(...entries: [string, Texture][]): Map<string, Texture> {
  return new Map(entries);
}

function throwsCode(fn: () => unknown, code: string, message?: RegExp, label = ''): void {
  assert.throws(fn, (error: unknown) => {
    assert.equal(codeOf(error), code, `${label} ${(error as Error).message}`);
    if (message) assert.match((error as Error).message, message, label);
    return true;
  }, label);
}

// ---------------------------------------------------------------- undeformed pictures

test('a part drawn 1:1 as its rectangle gives back its texture', () => {
  const tex = hashedTexture(4, 3, 1, (x, y) => [255, 0, 128, 64, 255, 1][(x + 2 * y) % 6]);
  const open = openDocument(onePart(tex), textures(['t0', tex]));
  assert.deepEqual(describeOpen(open), { meshes: 0, vertices: 0, triangles: 0, pins: 0 });
  assert.deepEqual(renderFrame(open, 4, 3, {}, 'arap'), straightBgra(tex));
  assert.deepEqual(renderFrame(open, 4, 3, {}, 'mls'), straightBgra(tex));
});

test('the stage offset moves the picture and its size scales it', () => {
  const tex = hashedTexture(4, 3, 2);
  // Stage starting at (-2, -1): canvas (0, 0) is output pixel (2, 1).
  const offset = onePart(tex, { stage: { x: -2, y: -1, width: 8, height: 6 } });
  assert.deepEqual(renderFrame(openDocument(offset, textures(['t0', tex])), 8, 6, {}, 'arap'), placed(8, 6, tex, 2, 1));
  // A part whose rect starts at (1, 2) on an 8 x 8 canvas.
  const moved = puppetDocument({
    canvas: [8, 8], textures: [{ id: 't0', width: 4, height: 3 }], parts: [{ id: 'p0', texture: 't0', rect: [1, 2, 4, 3] }],
  });
  assert.deepEqual(renderFrame(openDocument(moved, textures(['t0', tex])), 8, 8, {}, 'arap'), placed(8, 8, tex, 1, 2));
  // Scaling: a white square at canvas [1, 3] x [1, 3], stage (-2, -4) 8 x 8, output 16 x 4, so
  // x -> (x + 2) * 2 = [6, 10] and y -> (y + 4) / 2 = [2.5, 3.5]. Columns 6..9 have their centres
  // inside; row 2's centre is on the top edge (counted), row 3's on the bottom edge (not counted).
  const white = solid(2, 2, [255, 255, 255, 255]);
  const scaled = puppetDocument({
    canvas: [4, 4], stage: { x: -2, y: -4, width: 8, height: 8 },
    textures: [{ id: 't0', width: 2, height: 2 }], parts: [{ id: 'p0', texture: 't0', rect: [1, 1, 2, 2] }],
  });
  const bytes = renderFrame(openDocument(scaled, textures(['t0', white])), 16, 4, {}, 'arap');
  assert.deepEqual(alphaMap(bytes, 16), ['................', '................', '......####......', '................']);
  assert.deepEqual(pixelAt(bytes, 16, 7, 2), [255, 255, 255, 255]);
});

test('parts are drawn in ascending order, ties in document order, hidden parts not at all', () => {
  const red = solid(1, 1, RED);
  const blue = solid(1, 1, BLUE);
  const scene = (redOrder: number, blueOrder: number, blueVisible = true): Uint8Array => {
    const doc = puppetDocument({
      canvas: [4, 1],
      textures: [{ id: 'r', width: 1, height: 1 }, { id: 'b', width: 1, height: 1 }],
      parts: [
        { id: 'red', texture: 'r', rect: [0, 0, 3, 1], order: redOrder },
        { id: 'blue', texture: 'b', rect: [1, 0, 3, 1], order: blueOrder, visible: blueVisible },
      ],
    });
    return renderFrame(openDocument(doc, textures(['r', red], ['b', blue])), 4, 1, {}, 'arap');
  };
  const row = (bytes: Uint8Array): Rgba[] => [0, 1, 2, 3].map((x) => pixelAt(bytes, 4, x, 0));
  assert.deepEqual(row(scene(1, 0)), [RED, RED, RED, BLUE]);
  assert.deepEqual(row(scene(-0.5, 2)), [RED, BLUE, BLUE, BLUE]);
  assert.deepEqual(row(scene(0, 0)), [RED, BLUE, BLUE, BLUE]); // tie: the later part is on top
  assert.deepEqual(row(scene(3, 3)), [RED, BLUE, BLUE, BLUE]);
  assert.deepEqual(row(scene(0, 1, false)), [RED, RED, RED, CLEAR]);
});

function gridMesh(id: string, part: string, cells: number, size: number): Fields {
  // (cells + 1)^2 vertices, size / cells apart, uvs equal to the positions; each cell split along its
  // '/' diagonal, from (i + 1, j) to (i, j + 1).
  const vertices: number[] = [];
  const triangles: number[] = [];
  const step = size / cells;
  for (let j = 0; j <= cells; j++) for (let i = 0; i <= cells; i++) vertices.push(i * step, j * step);
  for (let j = 0; j < cells; j++) {
    for (let i = 0; i < cells; i++) {
      const a = j * (cells + 1) + i;
      triangles.push(a, a + 1, a + cells + 1, a + 1, a + cells + 2, a + cells + 1);
    }
  }
  return { id, part, vertices, uvs: vertices.slice(), triangles };
}

test('a stored mesh is drawn as stored: positions in canvas pixels, uvs in texture pixels', () => {
  const tex = hashedTexture(4, 4, 3);
  const triangle = onePart(tex, { meshes: [{ id: 'm', part: 'p0', vertices: [0, 0, 4, 0, 0, 4], uvs: [0, 0, 4, 0, 0, 4], triangles: [0, 1, 2] }] });
  const open = openDocument(triangle, textures(['t0', tex]));
  assert.deepEqual(describeOpen(open), { meshes: 1, vertices: 3, triangles: 1, pins: 0 });
  // Pixel (i, j) has its centre inside when i + j <= 2; on the hypotenuse (i + j = 3) it is not
  // counted (a right edge), on the two legs it would be (top and left edges).
  const expected = placed(4, 4, tex, 0, 0);
  for (let j = 0; j < 4; j++) for (let i = 0; i < 4; i++) if (i + j > 2) expected.fill(0, (j * 4 + i) * 4, (j * 4 + i) * 4 + 4);
  assert.deepEqual(renderFrame(open, 4, 4, {}, 'arap'), expected);

  // uvs two texels to the right: output pixel (i, j) shows texel (i + 2, j) of an 8 x 4 texture.
  const wide = hashedTexture(8, 4, 4);
  const shifted = puppetDocument({
    canvas: [4, 4], textures: [{ id: 't0', width: 8, height: 4 }], parts: [{ id: 'p0', texture: 't0', rect: [0, 0, 8, 4] }],
    meshes: [{ id: 'm', part: 'p0', vertices: [0, 0, 4, 0, 4, 4, 0, 4], uvs: [2, 0, 6, 0, 6, 4, 2, 4], triangles: [0, 1, 2, 0, 2, 3] }],
  });
  assert.deepEqual(renderFrame(openDocument(shifted, textures(['t0', wide])), 4, 4, {}, 'arap'), placed(4, 4, wide, -2, 0));

  const grid = onePart(hashedTexture(32, 32, 5), { meshes: [gridMesh('g', 'p0', 8, 32)] });
  assert.deepEqual(describeOpen(openDocument(grid, textures(['t0', hashedTexture(32, 32, 5)]))), { meshes: 1, vertices: 81, triangles: 128, pins: 0 });
});

// A ring of hashed opaque colours (inner radius 7, outer 18) on a transparent 48 x 48 texture.
const RING = hashedTexture(48, 48, 6, (x, y) => {
  const d2 = (x + 0.5 - 24) * (x + 0.5 - 24) + (y + 0.5 - 24) * (y + 0.5 - 24);
  return d2 >= 49 && d2 <= 324 ? 255 : 0;
});

// Equal wherever the rectangle draw has alpha > 0, clear wherever it is clear. With `slack` 1 a byte
// may differ by one: see the ring test.
function sameWhereOpaque(mesh: Uint8Array, quad: Uint8Array, label: string, slack = 0): void {
  assert.equal(mesh.length, quad.length, label);
  let drawn = 0;
  for (let i = 0; i < quad.length; i += 4) {
    if (quad[i + 3] > 0) {
      drawn++;
      if (slack === 0) assert.deepEqual([...mesh.subarray(i, i + 4)], [...quad.subarray(i, i + 4)], `${label}: pixel ${i / 4}`);
      for (let k = 0; k < 4; k++) assert.ok(Math.abs(mesh[i + k] - quad[i + k]) <= slack, `${label}: pixel ${i / 4} byte ${k}: ${mesh[i + k]} vs ${quad[i + k]}`);
    } else {
      assert.equal(mesh[i + 3], 0, `${label}: pixel ${i / 4} should be clear`);
    }
  }
  assert.ok(drawn > 100, label);
}

test('a mesh generated from the alpha of a ring with a hole draws exactly what the rectangle draws', () => {
  // 1:1 every pixel centre is a texel centre and the two draws agree byte for byte. Magnified, a
  // pixel's uv comes from interpolating inside different triangles and agrees to about 1e-13 only;
  // at the soft edge (alpha 64, colours divided by 0.25 to un-premultiply) that can round a colour
  // byte the other way.
  const layouts: [string, Fields, number, number, number][] = [
    ['1:1', { canvas: [48, 48], rect: [0, 0, 48, 48] }, 48, 48, 0],
    ['stage offset', { canvas: [48, 48], rect: [0, 0, 48, 48], stage: { x: -8, y: -8, width: 64, height: 64 } }, 64, 64, 0],
    ['rect twice the texture', { canvas: [104, 104], rect: [4, 4, 96, 96] }, 104, 104, 1],
  ];
  for (const [label, layout, width, height, slack] of layouts) {
    const build = (meshes: Fields[]): Fields => puppetDocument({
      canvas: layout.canvas as [number, number], stage: layout.stage as never,
      textures: [{ id: 't0', width: 48, height: 48 }], parts: [{ id: 'p0', texture: 't0', rect: layout.rect as number[] }], meshes,
    });
    const quad = renderFrame(openDocument(build([]), textures(['t0', RING])), width, height, {}, 'arap');
    const open = openDocument(build([generated('m', 'p0', 128, 6, 1)]), textures(['t0', RING]));
    const counts = describeOpen(open);
    assert.equal(counts.meshes, 1, label);
    assert.ok(counts.vertices > 20 && counts.triangles > 20, `${label}: ${JSON.stringify(counts)}`);
    sameWhereOpaque(renderFrame(open, width, height, {}, 'arap'), quad, label, slack);
  }
});

test('a generated mesh that reaches past an opaque texture border draws nothing outside the texture', () => {
  // simplify 0 grows the shape by 1 px, so the mesh covers canvas [-1, 9]^2; clamped sampling alone
  // would smear the border texels over that ring.
  const tex = hashedTexture(8, 8, 7);
  const stage = { x: -4, y: -4, width: 16, height: 16 };
  const quad = renderFrame(openDocument(onePart(tex, { stage }), textures(['t0', tex])), 16, 16, {}, 'arap');
  assert.deepEqual(quad, placed(16, 16, tex, 4, 4));
  const open = openDocument(onePart(tex, { stage, meshes: [generated('m', 'p0', 1, 4, 0)] }), textures(['t0', tex]));
  assert.deepEqual(renderFrame(open, 16, 16, {}, 'arap'), quad);
});

// ---------------------------------------------------------------- pins

const DRAGGED = { pins: { drag: { x: 19, y: 12 } } };

test('dragging a position pin brings the picture under its rest position to the target (ARAP and MLS)', () => {
  const open = openDocument(draggable(), textures(['t0', MARKED]));
  const counts = describeOpen(open);
  assert.equal(counts.meshes, 1);
  assert.equal(counts.pins, 3);
  assert.ok(counts.vertices > 30 && counts.triangles > 30, JSON.stringify(counts));
  const rest = renderFrame(open, 64, 64, {}, 'arap');
  // At rest the red block covers canvas [13, 17]^2, output [29, 33]^2.
  for (const [x, y] of [[29, 29], [32, 32], [30, 31]]) assert.deepEqual(pixelAt(rest, 64, x, y), RED, `rest ${x},${y}`);
  for (const deform of ['arap', 'mls'] as const) {
    const moved = renderFrame(open, 64, 64, DRAGGED, deform);
    assert.notDeepEqual(moved, rest, deform);
    // The pinned vertex (canvas (15, 15)) lands exactly on (19, 12), output (35, 28): the four
    // pixels around that corner sample the red block within 1.5 texels of its centre.
    for (const [x, y] of [[34, 27], [35, 27], [34, 28], [35, 28]]) assert.deepEqual(pixelAt(moved, 64, x, y), RED, `${deform} ${x},${y}`);
  }
});

test('pins at rest, mentioned or not, give exactly the undeformed picture', () => {
  const open = openDocument(draggable(), textures(['t0', MARKED]));
  const quad = renderFrame(openDocument(onePart(MARKED, { stage: MARKED_STAGE }), textures(['t0', MARKED])), 64, 64, {}, 'arap');
  const rest = renderFrame(open, 64, 64, {}, 'arap');
  sameWhereOpaque(rest, quad, 'generated mesh at rest');
  const atRest = {
    root: { x: 0, y: 0, rotation: 0, scale: 1 },
    pins: { drag: { x: 15, y: 15, rotation: 0.7, scale: 3 }, left: { x: 99, y: -5 } }, // rotation and scale of a position pin, any pose of a fixed one: not read
  };
  for (const deform of ['arap', 'mls'] as const) {
    assert.deepEqual(renderFrame(open, 64, 64, atRest, deform), rest, deform);
    assert.deepEqual(renderFrame(open, 64, 64, { pins: {} }, deform), rest, deform);
  }
});

function bendable(pins: Fields[]): { doc: Fields; tex: Texture } {
  // 32 x 32 grey with one red texel (17, 15) and one blue texel (16, 17); a stored 8 x 8 grid with
  // vertices 4 px apart, so the bend pin at (16, 16) has the one-ring (12..20, 12..20) minus two
  // corners, which holds every point within 2.8 px of the pin.
  const tex = makeTexture(32, 32, (x, y) => (x === 17 && y === 15 ? RED : x === 16 && y === 17 ? BLUE : GREY));
  return { doc: onePart(tex, { meshes: [gridMesh('g', 'p0', 8, 32)], pins }), tex };
}

test('a bend pin turns its one-ring: 90 degrees clockwise moves the texel right of it below it', () => {
  const { doc, tex } = bendable([
    { id: 'bend', mesh: 'g', position: [16, 16], kind: 'bend' },
    { id: 'a', mesh: 'g', position: [4, 4], kind: 'fixed' },
    { id: 'b', mesh: 'g', position: [28, 4], kind: 'fixed' },
    { id: 'c', mesh: 'g', position: [4, 28], kind: 'fixed' },
  ]);
  const open = openDocument(doc, textures(['t0', tex]));
  const rest = renderFrame(open, 32, 32, {}, 'arap');
  assert.deepEqual(pixelAt(rest, 32, 17, 15), RED);
  assert.deepEqual(pixelAt(rest, 32, 16, 17), BLUE);
  assert.deepEqual(renderFrame(open, 32, 32, { pins: { bend: { x: 16, y: 16, rotation: 0, scale: 1 } } }, 'arap'), rest);
  const turned = renderFrame(open, 32, 32, { pins: { bend: { x: 16, y: 16, rotation: Math.PI / 2 } } }, 'arap');
  // Texel (17, 15) has its centre at offset (1.5, -0.5) from the pin; turned clockwise by 90 degrees
  // (dx, dy) -> (-dy, dx) = (0.5, 1.5): pixel (16, 17). Texel (16, 17), offset (0.5, 1.5) -> (-1.5, 0.5):
  // pixel (14, 16).
  assert.deepEqual(pixelAt(turned, 32, 16, 17), RED);
  assert.deepEqual(pixelAt(turned, 32, 14, 16), BLUE);
  assert.deepEqual(pixelAt(turned, 32, 17, 15), GREY);
  // MLS ignores a bend pin's rotation: with the pin in place nothing moves.
  assert.deepEqual(renderFrame(open, 32, 32, { pins: { bend: { x: 16, y: 16, rotation: Math.PI / 2 } } }, 'mls'), rest);
});

test('a pin binds to its nearest vertex, which moves by the pin\'s displacement', () => {
  // The pin at (17, 15) binds to grid vertex (16, 16) (distance 1.4; the next are 3.2 away). Alone it
  // translates the whole mesh: dragged to (21, 15) the picture moves 4 px right, not to (21, 15) - (16, 16).
  const { doc, tex } = bendable([{ id: 'one', mesh: 'g', position: [17, 15], kind: 'position' }]);
  const open = openDocument(doc, textures(['t0', tex]));
  const stage = { x: 0, y: 0, width: 32, height: 32 };
  const expected = renderFrame(openDocument(onePart(tex, { stage }), textures(['t0', tex])), 32, 32, {}, 'arap');
  const shifted = new Uint8Array(expected.length);
  for (let y = 0; y < 32; y++) shifted.set(expected.subarray(y * 128, y * 128 + 112), y * 128 + 16);
  for (const deform of ['arap', 'mls'] as const) {
    assert.deepEqual(renderFrame(open, 32, 32, { pins: { one: { x: 21, y: 15 } } }, deform), shifted, deform);
  }
});

// ---------------------------------------------------------------- root

test('root: translation, a clockwise quarter turn about the canvas centre, scale', () => {
  const tex = hashedTexture(8, 8, 8, (x, y) => ((x * 3 + y) % 7 === 0 ? 0 : 255));
  const open = openDocument(onePart(tex), textures(['t0', tex]));
  const root = (x: number, y: number, rotation: number, scale: number) => ({ root: { x, y, rotation, scale } });
  assert.deepEqual(renderFrame(open, 8, 8, root(3, -2, 0, 1), 'arap'), placed(8, 8, tex, 3, -2));

  // Turned 90 degrees clockwise about (4, 4): output pixel (x, y) shows texel (y, 7 - x), so the
  // top-left texel ends at the top right.
  const source = straightBgra(tex);
  const turned = new Uint8Array(source.length);
  for (let y = 0; y < 8; y++) for (let x = 0; x < 8; x++) turned.set(source.subarray((((7 - x) * 8) + y) * 4, (((7 - x) * 8) + y) * 4 + 4), (y * 8 + x) * 4);
  assert.deepEqual(renderFrame(open, 8, 8, root(0, 0, Math.PI / 2, 1), 'arap'), turned);
  // The translation comes after the turn: (1, 0) moves the turned picture right.
  const turnedRight = new Uint8Array(source.length);
  for (let y = 0; y < 8; y++) turnedRight.set(turned.subarray(y * 32, y * 32 + 28), y * 32 + 4);
  assert.deepEqual(renderFrame(open, 8, 8, root(1, 0, Math.PI / 2, 1), 'arap'), turnedRight);

  // Scale 2 about (4, 4) puts the corners at (-4, -4) and (12, 12): the same as a rect of that size.
  const stage = { x: -4, y: -4, width: 16, height: 16 };
  const big = puppetDocument({ canvas: [8, 8], stage, textures: [{ id: 't0', width: 8, height: 8 }], parts: [{ id: 'p0', texture: 't0', rect: [-4, -4, 16, 16] }] });
  const scaled = renderFrame(openDocument(onePart(tex, { stage }), textures(['t0', tex])), 16, 16, root(0, 0, 0, 2), 'arap');
  assert.deepEqual(scaled, renderFrame(openDocument(big, textures(['t0', tex])), 16, 16, {}, 'arap'));
  // Scale 0.5: a white canvas shrinks to [2, 6]^2.
  const white = solid(8, 8, [255, 255, 255, 255]);
  const half = renderFrame(openDocument(onePart(white), textures(['t0', white])), 8, 8, root(0, 0, 0, 0.5), 'mls');
  assert.deepEqual(alphaMap(half, 8), ['........', '........', '..####..', '..####..', '..####..', '..####..', '........', '........']);
});

// ---------------------------------------------------------------- determinism

const POSE_B = { pins: { drag: { x: 12, y: 18 } }, root: { x: 1.5, y: -2, rotation: 0.2, scale: 0.9 } };
// Recorded from this implementation: a change to the arithmetic of the engine shows up here.
const DIGEST_B = 'adbaa9c3ca38a135f4ee727f9c19f87cf434f6c571deaa102d5e295d5f2b76eb';

function sha256(bytes: Uint8Array): string {
  return createHash('sha256').update(bytes).digest('hex');
}

test('the bytes depend only on the request: A, B, A again, and a fresh document, agree', () => {
  const open = openDocument(draggable(), textures(['t0', MARKED]));
  for (const deform of ['arap', 'mls'] as const) {
    const a = renderFrame(open, 64, 64, DRAGGED, deform);
    const b = renderFrame(open, 64, 64, POSE_B, deform);
    assert.notDeepEqual(a, b);
    assert.deepEqual(renderFrame(open, 64, 64, DRAGGED, deform), a, `${deform}: A after B`);
    assert.deepEqual(renderFrame(openDocument(draggable(), textures(['t0', MARKED])), 64, 64, POSE_B, deform), b, `${deform}: B fresh`);
  }
});

test('a kept surface gives the bytes of a fresh one: other sizes and shapes before, a larger frame before, a failed frame before', () => {
  const open = openDocument(draggable(), textures(['t0', MARKED]));
  // Another shape: a picture on the other side of its stage, so it draws pixels the first one does not.
  const aside = openDocument(onePart(hashedTexture(12, 10, 5), { stage: { x: -20, y: -4, width: 40, height: 20 } }), textures(['t0', hashedTexture(12, 10, 5)]));
  const scratch = newScratch();
  const frames: [typeof open, number, number, unknown][] = [
    [open, 64, 64, DRAGGED], [open, 96, 80, POSE_B], [open, 64, 64, DRAGGED], [aside, 64, 64, {}], [open, 64, 64, POSE_B],
    [open, 40, 30, DRAGGED], [aside, 40, 30, { root: { x: -9, y: 3, rotation: 0.4, scale: 1.3 } }], [open, 40, 30, POSE_B],
    [open, 64, 64, DRAGGED],
  ];
  for (const [index, [document, width, height, pose]] of frames.entries()) {
    for (const deform of ['arap', 'mls'] as const) {
      assert.deepEqual(renderFrame(document, width, height, pose, deform, { scratch }), renderFrame(document, width, height, pose, deform),
        `frame ${index} (${width} x ${height}, ${deform})`);
    }
  }
  assert.ok(scratch.surface !== null && scratch.surface.width === 64 && scratch.surface.height === 64, 'the last size is kept');
  // A frame that fails after drawing a part (the second part's pins cannot be solved) leaves drawn pixels on
  // the kept surface; the next frame still matches a fresh surface.
  const tex = makeTexture(32, 32, (x, y) => (x === 17 && y === 15 ? RED : GREY));
  const twoParts = puppetDocument({
    canvas: [32, 32],
    textures: [{ id: 't0', width: 32, height: 32 }],
    parts: [{ id: 'under', texture: 't0', rect: [0, 0, 32, 32], order: 0 }, { id: 'over', texture: 't0', rect: [0, 0, 32, 32], order: 1 }],
    meshes: [gridMesh('g', 'over', 8, 32)],
    pins: [{ id: 'bend', mesh: 'g', position: [16, 16], kind: 'bend' }, { id: 'nail', mesh: 'g', position: [20, 16], kind: 'fixed' }],
  });
  const failing = openDocument(twoParts, textures(['t0', tex]));
  const turn = { pins: { bend: { x: 17, y: 16, rotation: 0.3 } } };
  const small = newScratch();
  const rest = renderFrame(failing, 32, 32, {}, 'arap', { scratch: small });
  throwsCode(() => renderFrame(failing, 32, 32, turn, 'arap', { scratch: small }), 'bad_document', /"bend"|"nail"/);
  assert.deepEqual(renderFrame(open, 32, 32, DRAGGED, 'arap', { scratch: small }), renderFrame(open, 32, 32, DRAGGED, 'arap'));
  assert.deepEqual(renderFrame(failing, 32, 32, {}, 'arap', { scratch: small }), rest);
});

test('a frame above the kept size gets a surface of its own and the kept one is let go', () => {
  const open = openDocument(draggable(), textures(['t0', MARKED]));
  const scratch = newScratch();
  renderFrame(open, 64, 64, DRAGGED, 'arap', { scratch });
  assert.equal(scratch.surface?.width, 64);
  const big = renderFrame(open, 1921, 1081, DRAGGED, 'arap', { scratch });
  assert.equal(scratch.surface, null);
  assert.deepEqual(big, renderFrame(open, 1921, 1081, DRAGGED, 'arap'));
  assert.deepEqual(renderFrame(open, 1920, 1080, DRAGGED, 'arap', { scratch }), renderFrame(open, 1920, 1080, DRAGGED, 'arap'));
  assert.equal(scratch.surface?.width, 1920, 'a 1080p frame is kept');
});

test('one deformed frame, pinned by SHA-256', () => {
  const open = openDocument(draggable(), textures(['t0', MARKED]));
  assert.equal(sha256(renderFrame(open, 96, 80, POSE_B, 'arap')), DIGEST_B);
});

// ---------------------------------------------------------------- errors

test('documents that cannot be drawn are bad_document; a newer version is newer_document', () => {
  const tex = solid(4, 4, GREY);
  const base = (): Fields => onePart(tex);
  const open = (doc: unknown): unknown => openDocument(doc, textures(['t0', tex]));
  const withChange = (change: (doc: Fields) => void): Fields => {
    const doc = base();
    change(doc);
    return doc;
  };
  const part = (doc: Fields): Fields => (doc.parts as Fields[])[0];
  const cases: [string, unknown, RegExp?][] = [
    ['not an object', null],
    ['an array', [base()]],
    ['another format', withChange((d) => { d.format = 'live2d'; })],
    ['version 0', withChange((d) => { d.version = 0; })],
    ['version 1.5', withChange((d) => { d.version = 1.5; })],
    ['no canvas', withChange((d) => { delete d.canvas; })],
    ['canvas width 0', withChange((d) => { d.canvas = { width: 0, height: 4 }; })],
    ['stage height negative', withChange((d) => { d.stage = { x: 0, y: 0, width: 4, height: -4 }; })],
    ['stage x not a number', withChange((d) => { d.stage = { x: '0', y: 0, width: 4, height: 4 }; })],
    ['parts not a list', withChange((d) => { d.parts = {}; })],
    ['part with an unknown texture', withChange((d) => { part(d).texture = 'nope'; }), /"nope"/],
    ['two parts with one id', withChange((d) => { (d.parts as Fields[]).push({ ...part(d) }); }), /"p0"/],
    ['rect of three numbers', withChange((d) => { part(d).rect = [0, 0, 4]; }), /"p0"/],
    ['rect of width 0', withChange((d) => { part(d).rect = [0, 0, 0, 4]; })],
    ['visible not a boolean', withChange((d) => { part(d).visible = 1; })],
    ['order not finite', withChange((d) => { part(d).order = Infinity; })],
    ['mesh of an unknown part', withChange((d) => { d.meshes = [generated('m', 'ghost', 128, 4, 1)]; }), /"ghost"/],
    ['two meshes for one part', withChange((d) => { d.meshes = [generated('m1', 'p0', 128, 4, 1), generated('m2', 'p0', 128, 4, 1)]; }), /"p0"/],
    ['triangle index out of range', withChange((d) => { d.meshes = [{ id: 'm', part: 'p0', vertices: [0, 0, 4, 0, 0, 4], uvs: [0, 0, 4, 0, 0, 4], triangles: [0, 1, 3] }]; }), /"m"/],
    ['triangle index not whole', withChange((d) => { d.meshes = [{ id: 'm', part: 'p0', vertices: [0, 0, 4, 0, 0, 4], uvs: [0, 0, 4, 0, 0, 4], triangles: [0, 1, 1.5] }]; })],
    ['uvs shorter than vertices', withChange((d) => { d.meshes = [{ id: 'm', part: 'p0', vertices: [0, 0, 4, 0, 0, 4], uvs: [0, 0, 4, 0], triangles: [0, 1, 2] }]; })],
    ['vertex not finite', withChange((d) => { d.meshes = [{ id: 'm', part: 'p0', vertices: [0, 0, 4, NaN, 0, 4], uvs: [0, 0, 4, 0, 0, 4], triangles: [0, 1, 2] }]; })],
    ['empty mesh without a generator', withChange((d) => { d.meshes = [{ id: 'm', part: 'p0', vertices: [], uvs: [], triangles: [] }]; }), /generator/],
    ['unknown generator', withChange((d) => { d.meshes = [{ ...generated('m', 'p0', 128, 4, 1), generator: { kind: 'voronoi' } }]; }), /"voronoi"/],
    ['generator spacing 1', withChange((d) => { d.meshes = [generated('m', 'p0', 128, 1, 1)]; }), /spacing/],
    ['pin on an unknown mesh', withChange((d) => { d.meshes = [generated('m', 'p0', 128, 4, 1)]; d.pins = [{ id: 'q', mesh: 'zz', position: [2, 2], kind: 'fixed' }]; }), /"zz"/],
    ['pin of an unknown kind', withChange((d) => { d.meshes = [generated('m', 'p0', 128, 4, 1)]; d.pins = [{ id: 'q', mesh: 'm', position: [2, 2], kind: 'spin' }]; }), /"spin"/],
    ['pin position of one number', withChange((d) => { d.meshes = [generated('m', 'p0', 128, 4, 1)]; d.pins = [{ id: 'q', mesh: 'm', position: [2], kind: 'fixed' }]; }), /"q"/],
    ['two pins with one id', withChange((d) => { d.meshes = [generated('m', 'p0', 128, 4, 1)]; d.pins = [{ id: 'q', mesh: 'm', position: [1, 1], kind: 'fixed' }, { id: 'q', mesh: 'm', position: [3, 3], kind: 'fixed' }]; })],
  ];
  for (const [label, doc, message] of cases) throwsCode(() => open(doc), 'bad_document', message, label);
  throwsCode(() => open(withChange((d) => { d.version = 2; })), 'newer_document', /2/, 'version 2');
});

test('pins the mesh cannot honour are bad_document naming them', () => {
  const grid = (pins: Fields[]): Fields => onePart(MARKED, { meshes: [gridMesh('g', 'p0', 8, 32)], pins });
  // Both bind to grid vertex (16, 16).
  throwsCode(() => openDocument(grid([
    { id: 'first', mesh: 'g', position: [16.2, 16.1], kind: 'position' },
    { id: 'second', mesh: 'g', position: [15.9, 16.3], kind: 'fixed' },
  ]), textures(['t0', MARKED])), 'bad_document', /"first".*"second"/, 'same vertex');
  // Two pins at one place on a generated mesh: one anchor, one vertex.
  const twice = draggable();
  (twice.pins as Fields[]).push({ id: 'again', mesh: 'm0', position: [15, 15], kind: 'fixed' });
  throwsCode(() => openDocument(twice, textures(['t0', MARKED])), 'bad_document', /"drag".*"again"/, 'same anchor');
  // A pin in the hole of the ring is not on the picture (one on the transparent margin within
  // ceil(simplify) + 1 px of it would be: the mesh covers that margin).
  const ring = onePart(RING, { meshes: [generated('m', 'p0', 128, 6, 1)], pins: [
    { id: 'rim', mesh: 'm', position: [24, 9], kind: 'fixed' },
    { id: 'hole', mesh: 'm', position: [24, 24], kind: 'position' },
  ] });
  throwsCode(() => openDocument(ring, textures(['t0', RING])), 'bad_document', /anchor 1 .*"rim", "hole"/, 'in the hole');
});

test('a pin set ARAP cannot solve fails the ARAP render that needs it, as bad_document, every time', () => {
  // The fixed pin sits on the bend pin's one-ring. Rest renders and MLS do not need the solver.
  const { doc, tex } = bendable([
    { id: 'bend', mesh: 'g', position: [16, 16], kind: 'bend' },
    { id: 'nail', mesh: 'g', position: [20, 16], kind: 'fixed' },
  ]);
  const open = openDocument(doc, textures(['t0', tex]));
  const rest = renderFrame(open, 32, 32, {}, 'arap');
  const turn = { pins: { bend: { x: 17, y: 16, rotation: 0.3 } } };
  for (let attempt = 0; attempt < 2; attempt++) throwsCode(() => renderFrame(open, 32, 32, turn, 'arap'), 'bad_document', /"bend"|"nail"/, `attempt ${attempt}`);
  assert.notDeepEqual(renderFrame(open, 32, 32, turn, 'mls'), rest);
  assert.deepEqual(renderFrame(open, 32, 32, {}, 'arap'), rest);
});

// The mesh state of a part, read from the opened document: a test of when the solver is prepared
// looks inside what callers otherwise treat as opaque. Solvers are compared by identity.
type MeshInside = { solver: object | null; failure: unknown };
function meshOf(open: unknown, part = 0): MeshInside {
  return (open as { parts: { mesh: MeshInside }[] }).parts[part].mesh;
}

test('a large mesh is prepared when its document opens, so its first moved-pin frame prepares nothing', () => {
  // 110 x 110 = 12,100 vertices 4 px apart: ARAP preparation takes several hundred ms, solving a
  // frame a few dozen. Opening pays the preparation, every frame after it only the solve.
  const size = 436;
  const tex = solid(size, size, GREY);
  const pins = [
    { id: 'a', mesh: 'g', position: [0, 0], kind: 'fixed' },
    { id: 'b', mesh: 'g', position: [size, 0], kind: 'fixed' },
    { id: 'drag', mesh: 'g', position: [size, size], kind: 'position' },
  ];
  const open = openDocument(onePart(tex, { meshes: [gridMesh('g', 'p0', 109, size)], pins }), textures(['t0', tex]));
  assert.equal(describeOpen(open).vertices, 12100);
  const prepared = meshOf(open).solver;
  assert.notEqual(prepared, null, 'the solver was not prepared at open');
  const rest = renderFrame(open, 64, 64, {}, 'arap');
  const moved = renderFrame(open, 64, 64, { pins: { drag: { x: size - 40, y: size - 60 } } }, 'arap');
  assert.notDeepEqual(moved, rest);
  assert.equal(meshOf(open).solver, prepared, 'a render prepared the solver again');
  assert.deepEqual(renderFrame(open, 64, 64, { pins: { drag: { x: size - 40, y: size - 60 } } }, 'arap'), moved);
});

test('opening prepares only what a render can need, and keeps a failure for the render that needs it', () => {
  const { doc, tex } = bendable([
    { id: 'bend', mesh: 'g', position: [16, 16], kind: 'bend' },
    { id: 'nail', mesh: 'g', position: [20, 16], kind: 'fixed' },
  ]);
  const failed = openDocument(doc, textures(['t0', tex]));
  assert.equal(meshOf(failed).solver, null);
  assert.equal(codeOf(meshOf(failed).failure), 'bad_document');
  // Only fixed pins: no pin can move, nothing to prepare.
  const fixedOnly = bendable([{ id: 'a', mesh: 'g', position: [4, 4], kind: 'fixed' }, { id: 'b', mesh: 'g', position: [28, 28], kind: 'fixed' }]);
  const still = openDocument(fixedOnly.doc, textures(['t0', fixedOnly.tex]));
  assert.equal(meshOf(still).solver, null);
  assert.equal(meshOf(still).failure, null);
});

test('textures that are missing, of the wrong size or not in the document are bad_texture', () => {
  const tex = solid(4, 4, GREY);
  throwsCode(() => openDocument(onePart(tex), new Map()), 'bad_texture', /"t0"/, 'missing');
  throwsCode(() => openDocument(onePart(tex), textures(['t0', solid(4, 5, GREY)])), 'bad_texture', /"t0"/, 'wrong size');
  throwsCode(() => openDocument(onePart(tex), textures(['t0', tex], ['extra', tex])), 'bad_texture', /"extra"/, 'not in the document');
});

test('a generated mesh over the vertex limit is too_large', () => {
  const big = solid(400, 400, GREY);
  throwsCode(() => openDocument(onePart(big, { meshes: [generated('m', 'p0', 128, 2, 0)] }), textures(['t0', big])), 'too_large', /spacing/);
});

test('render sizes outside 1..8192 or over 8K UHD are too_large; other bad arguments bad_request', () => {
  const tex = solid(4, 4, GREY);
  const open = openDocument(onePart(tex), textures(['t0', tex]));
  for (const [w, h] of [[0, 4], [4, 0], [-1, 4], [8193, 4], [4, 8193], [8192, 4051], [7681, 4320]]) {
    throwsCode(() => renderFrame(open, w, h, {}, 'arap'), 'too_large', undefined, `${w} x ${h}`);
  }
  for (const [w, h] of [[1.5, 4], [4, NaN], ['8' as unknown as number, 4]]) {
    throwsCode(() => renderFrame(open, w, h, {}, 'arap'), 'bad_request', undefined, `${w} x ${h}`);
  }
  throwsCode(() => renderFrame(open, 4, 4, {}, 'linear' as never), 'bad_request', /linear/);
});

test('poses of the wrong shape, with non-finite numbers or unknown pins are bad_pose', () => {
  const open = openDocument(draggable(), textures(['t0', MARKED]));
  const cases: [string, unknown, RegExp?][] = [
    ['null', null],
    ['an array', []],
    ['a number', 3],
    ['an unknown key', { pins: {}, physics: {} }, /"physics"/],
    ['root not an object', { root: 1 }],
    ['root without scale', { root: { x: 0, y: 0, rotation: 0 } }, /scale/],
    ['root x NaN', { root: { x: NaN, y: 0, rotation: 0, scale: 1 } }],
    ['root rotation Infinity', { root: { x: 0, y: 0, rotation: Infinity, scale: 1 } }],
    ['root y a string', { root: { x: 0, y: '0', rotation: 0, scale: 1 } }],
    ['root with an unknown key', { root: { x: 0, y: 0, rotation: 0, scale: 1, skew: 0 } }, /"skew"/],
    ['pins an array', { pins: [] }],
    ['an unknown pin', { pins: { elbow: { x: 1, y: 1 } } }, /"elbow"/],
    ['a pin named like an Object method', { pins: { toString: { x: 1, y: 1 } } }, /"toString"/],
    ['a pin pose without y', { pins: { drag: { x: 1 } } }, /"drag"/],
    ['a pin pose that is null', { pins: { drag: null } }, /"drag"/],
    ['a pin rotation NaN', { pins: { drag: { x: 1, y: 1, rotation: NaN } } }, /"drag"/],
    ['a pin scale -Infinity', { pins: { drag: { x: 1, y: 1, scale: -Infinity } } }, /"drag"/],
    ['a pin pose with an unknown key', { pins: { drag: { x: 1, y: 1, z: 0 } } }, /"z"/],
  ];
  for (const [label, pose, message] of cases) {
    for (const deform of ['arap', 'mls'] as const) throwsCode(() => renderFrame(open, 8, 8, pose, deform), 'bad_pose', message, `${label} (${deform})`);
  }
});
