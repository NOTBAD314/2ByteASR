import { after, test } from 'node:test';
import assert from 'node:assert/strict';
import { mkdtempSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';

import { Session } from '../engine/protocol.ts';
import { openDocument, renderFrame } from '../engine/render.ts';
import type { Texture } from '../engine/raster.ts';
import {
  BLUE, CLEAR, codeOf, draggable, encodePng, generated, hashedTexture, MARKED, onePart, pixelAt, placed, posesOf, puppetDocument,
  RED, solid, STRIP, swayPose, swayPuppet, swing,
} from './helpers.ts';
import type { Fields } from './helpers.ts';

// Protocol 4: parts with a matrix, an opacity, an order and a warp, meshes skinned to bones, shapes, and
// chains that sway behind all of it. Expected pictures are textures drawn 1:1 somewhere else, worked out
// by hand; quarter turns and whole-pixel moves keep every texel whole.

const IDENTITY = [1, 0, 0, 1, 0, 0];
const move = (x: number, y: number): number[] => [1, 0, 0, 1, x, y];
// A quarter turn clockwise on screen about (x, y): an offset (dx, dy) becomes (-dy, dx).
const quarter = (x: number, y: number): number[] => [0, 1, -1, 0, x + y, y - x];

function draw(document: Fields, textures: Record<string, Texture>, size: [number, number], pose: Fields, deform: 'arap' | 'mls' = 'arap'): Uint8Array {
  return renderFrame(openDocument(document, new Map(Object.entries(textures))), size[0], size[1], pose, deform);
}

// The texture turned a quarter turn clockwise: its left column becomes its top row.
function turned(texture: Texture): Texture {
  const { width, height, rgba } = texture;
  const out = new Uint8Array(rgba.length);
  for (let y = 0; y < height; y++) {
    for (let x = 0; x < width; x++) out.set(rgba.subarray((y * width + x) * 4, (y * width + x) * 4 + 4), (x * height + height - 1 - y) * 4);
  }
  return { width: height, height: width, rgba: out };
}

const TEX = hashedTexture(4, 4, 21);
// A 4 x 4 part at (6, 5) of a 16 x 16 canvas.
function small(part: Fields = {}, extra: { meshes?: Fields[]; bones?: string[]; shapes?: Fields[] } = {}): Fields {
  const doc = puppetDocument({ canvas: [16, 16], textures: [{ id: 't', width: 4, height: 4 }], parts: [{ id: 'p', texture: 't', rect: [6, 5, 4, 4] }], meshes: extra.meshes });
  Object.assign((doc.parts as Fields[])[0], part);
  if (extra.bones) doc.bones = extra.bones.map((id) => ({ id }));
  if (extra.shapes) doc.shapes = extra.shapes;
  return doc;
}
const SIZE: [number, number] = [16, 16];
const drawSmall = (document: Fields, pose: Fields): Uint8Array => draw(document, { t: TEX }, SIZE, pose);

test('a part\'s m moves and turns it, then the root moves everything', () => {
  assert.deepEqual(drawSmall(small(), { parts: { p: { m: move(2, -3) } } }), placed(16, 16, TEX, 8, 2));
  // About the corner (6, 5): the square [6, 10] x [5, 9] goes to [2, 6] x [5, 9].
  assert.deepEqual(drawSmall(small(), { parts: { p: { m: quarter(6, 5) } } }), placed(16, 16, turned(TEX), 2, 5));
  assert.deepEqual(drawSmall(small(), { parts: { p: { m: quarter(6, 5) } }, root: { x: 3, y: 1, rotation: 0, scale: 1 } }),
    placed(16, 16, turned(TEX), 5, 6));
});

test('what a pose does not change draws the same bytes: empty keys, identity matrices, zero shapes, the part\'s own order', () => {
  const pose = { pins: { drag: { x: 20, y: 11 } }, root: { x: 1, y: 2, rotation: 0.3, scale: 1.1 } };
  const doc = { ...draggable(), bones: [{ id: 'b' }] };
  const expected = draw(draggable(), { t0: MARKED }, [64, 64], pose);
  for (const more of [{ parts: {}, bones: {}, shapes: {} }, { parts: { p0: { m: IDENTITY, opacity: 1, order: 0 } }, bones: { b: move(5, 5) } }]) {
    assert.deepEqual(draw(doc, { t0: MARKED }, [64, 64], { ...pose, ...more }), expected);
  }
});

test('opacity: the document\'s, the pose\'s in its place, and 0 leaves the part out', () => {
  const doc = (opacity?: number): Fields => {
    const out = puppetDocument({
      canvas: [3, 1], textures: [{ id: 'r', width: 2, height: 1 }, { id: 'b', width: 2, height: 1 }],
      parts: [{ id: 'red', texture: 'r', rect: [0, 0, 2, 1] }, { id: 'blue', texture: 'b', rect: [1, 0, 2, 1], order: 1 }],
    });
    if (opacity !== undefined) (out.parts as Fields[])[1].opacity = opacity;
    return out;
  };
  const row = (document: Fields, pose: Fields): number[][] => {
    const bytes = draw(document, { r: solid(2, 1, RED), b: solid(2, 1, BLUE) }, [3, 1], pose);
    return [0, 1, 2].map((x) => pixelAt(bytes, 3, x, 0));
  };
  // Blue at a quarter over opaque red: colour 0.75 red + 0.25 blue, alpha 1; alone its alpha is 0.25.
  assert.deepEqual(row(doc(0.25), {}), [RED, [191, 0, 64, 255], [0, 0, 255, 64]]);
  assert.deepEqual(row(doc(), { parts: { blue: { opacity: 0.25 } } }), [RED, [191, 0, 64, 255], [0, 0, 255, 64]]);
  assert.deepEqual(row(doc(0.25), { parts: { blue: { opacity: 1 } } }), [RED, BLUE, BLUE]);
  assert.deepEqual(row(doc(0.25), { parts: { blue: { opacity: 0 } } }), [RED, RED, CLEAR]);
  assert.deepEqual(row(doc(0), {}), [RED, RED, CLEAR]);
  // order for one frame: red above blue, then the document's order again.
  assert.deepEqual(row(doc(), { parts: { red: { order: 2 } } }), [RED, RED, BLUE]);
  assert.deepEqual(row(doc(), {}), [RED, BLUE, BLUE]);
});

test('a warp moves a part without a mesh by its grid, bilinear between the points', () => {
  const grid = { cols: 1, rows: 2 };
  const all = (dx: number, dy: number): number[] => Array.from({ length: 12 }, (_, i) => (i % 2 === 0 ? dx : dy));
  assert.deepEqual(drawSmall(small({ warp: grid }), { parts: { p: { warp: all(0, 0) } } }), placed(16, 16, TEX, 6, 5));
  assert.deepEqual(drawSmall(small({ warp: grid }), { parts: { p: { warp: all(-3, 2) } } }), placed(16, 16, TEX, 3, 7));
  // The default grid is 4 x 4, 25 points; the warp comes before the part's m.
  const far = Array.from({ length: 50 }, (_, i) => (i % 2 === 0 ? 2 : 0));
  assert.deepEqual(drawSmall(small(), { parts: { p: { warp: far, m: quarter(6, 5) } } }), placed(16, 16, turned(TEX), 2, 7));
  // Only the two points of the bottom edge move, 4 px down: the upper half (its edge at rest) stays, and a
  // solid colour is now drawn down to y = 13.
  const bottom = [0, 0, 0, 0, 0, 0, 0, 0, 0, 4, 0, 4];
  const bytes = draw(small({ warp: grid }), { t: solid(4, 4, RED) }, SIZE, { parts: { p: { warp: bottom } } });
  for (let y = 0; y < 16; y++) assert.deepEqual(pixelAt(bytes, 16, 7, y), y >= 5 && y < 13 ? RED : CLEAR, `row ${y}`);
});

// A 4 x 4 part as two squares side by side (six vertices: top row 0 1 2, bottom row 3 4 5).
const HALVES = { id: 'm', part: 'p', vertices: [6, 5, 8, 5, 10, 5, 6, 9, 8, 9, 10, 9], uvs: [0, 0, 2, 0, 4, 0, 0, 4, 2, 4, 4, 4], triangles: [0, 1, 4, 0, 4, 3, 1, 2, 5, 1, 5, 4] };

test('bones carry the vertices they hold, blended by weight; a bone the pose does not name is at rest', () => {
  const weighted = (data: number[], bones = ['a', 'b']): Fields => small({}, { meshes: [{ ...HALVES, weights: { bones, data } }], bones: ['b', 'a', 'c'] });
  const whole = weighted([1, 0, 1, 1, 0, 1, 1, 0, 2, 1, 0, 1, 1, 0, 1, 1, 0, 1]); // every vertex on 'a' (a weight of 2 is a share of 1)
  assert.deepEqual(drawSmall(whole, { bones: { a: quarter(6, 5) } }), placed(16, 16, turned(TEX), 2, 5));
  assert.deepEqual(drawSmall(whole, { bones: { b: quarter(6, 5), c: move(3, 3) } }), placed(16, 16, TEX, 6, 5));
  // Left edge on 'a', middle on neither, right edge on both alike: 'a' moves 2 px left and 'b' 4 px right, so the
  // left edge goes to 4, the middle stays at 8, the right edge goes to 10 + (-2 + 4) / 2 = 11.
  const split = weighted([1, 0, 1, 0, 2, 0, 3, 1, 3, 1, 0, 1, 2, 0, 0, 1, 0, 2, 0, 0.5, 1, 0.5]);
  const bytes = draw(split, { t: solid(4, 4, RED) }, SIZE, { bones: { a: move(-2, 0), b: move(4, 0) } });
  for (let x = 0; x < 16; x++) assert.deepEqual(pixelAt(bytes, 16, x, 6), x >= 4 && x < 11 ? RED : CLEAR, `column ${x}`);
});

test('shapes are added by weight before the bones turn the vertices', () => {
  const offsets = [0, 2, 0, 2, 0, 2, 0, 2, 0, 2, 0, 2]; // 2 px down
  const weights = { bones: ['a'], data: [1, 0, 1, 1, 0, 1, 1, 0, 1, 1, 0, 1, 1, 0, 1, 1, 0, 1] };
  const doc = small({}, { meshes: [{ ...HALVES, weights }], bones: ['a'], shapes: [{ id: 'down', mesh: 'm', offsets }, { id: 'up', mesh: 'm', offsets: offsets.map((v) => -v) }] });
  assert.deepEqual(drawSmall(doc, { shapes: { down: 1 } }), placed(16, 16, TEX, 6, 7));
  assert.deepEqual(drawSmall(doc, { shapes: { down: 2, up: 1 } }), placed(16, 16, TEX, 6, 7));
  // Down 2, then a quarter turn about (6, 5): down becomes left.
  assert.deepEqual(drawSmall(doc, { shapes: { down: 1 }, bones: { a: quarter(6, 5) } }), placed(16, 16, turned(TEX), 0, 5));
});

test('pins, warp and m together on a generated mesh: the dragged block lands where all three put it', () => {
  const doc = draggable();
  const moved = draw(doc, { t0: MARKED }, [64, 64], { pins: { drag: { x: 19, y: 13 } } });
  const warp = Array.from({ length: 50 }, (_, i) => (i % 2 === 0 ? 3 : -2));
  const all = draw(doc, { t0: MARKED }, [64, 64], { pins: { drag: { x: 19, y: 13 } }, parts: { p0: { warp, m: move(4, 5) } } });
  // The stage starts at (-16, -16), so canvas (19, 13) is output (35, 29); the rest adds (7, 3).
  for (let y = 3; y < 64; y++) for (let x = 7; x < 64; x++) assert.deepEqual(pixelAt(all, 64, x, y), pixelAt(moved, 64, x - 7, y - 3), `${x}, ${y}`);
  assert.deepEqual(pixelAt(all, 64, 42, 32), RED);
});

test('parts outside the frame draw nothing, half outside as much as is inside', () => {
  assert.deepEqual(drawSmall(small(), { parts: { p: { m: move(-10, 0) } } }), new Uint8Array(16 * 16 * 4));
  assert.deepEqual(drawSmall(small(), { parts: { p: { m: move(-8, 9) } } }), placed(16, 16, TEX, -2, 14));
});

test('poses of the wrong shape are bad_pose', () => {
  const doc = small({ warp: { cols: 2, rows: 1 } }, { meshes: [HALVES], bones: ['a'], shapes: [{ id: 's', mesh: 'm', offsets: new Array(12).fill(0) }] });
  const open = openDocument(doc, new Map([['t', TEX]]));
  const bad: Array<[string, Fields, RegExp]> = [
    ['unknown part', { parts: { q: {} } }, /part "q"/],
    ['part field', { parts: { p: { alpha: 1 } } }, /"alpha"/],
    ['short matrix', { parts: { p: { m: [1, 0, 0, 1] } } }, /"p": m/],
    ['opacity text', { parts: { p: { opacity: '1' } } }, /opacity/],
    ['order null', { parts: { p: { order: null } } }, /order/],
    ['warp of another grid', { parts: { p: { warp: new Array(50).fill(0) } } }, /12 finite numbers/],
    ['unknown bone', { bones: { z: IDENTITY } }, /bone "z"/],
    ['bone matrix not finite', { bones: { a: [1, 0, 0, 1, Infinity, 0] } }, /bone "a"/],
    ['unknown shape', { shapes: { z: 1 } }, /shape "z"/],
    ['shape weight', { shapes: { s: null } }, /shape "s"/],
    ['bones a list', { bones: [] }, /bones/],
  ];
  for (const [label, pose, message] of bad) {
    assert.throws(() => renderFrame(open, 16, 16, pose, 'arap'), (error: unknown) => {
      assert.equal(codeOf(error), 'bad_pose', label);
      assert.match((error as Error).message, message, label);
      return true;
    }, label);
  }
});

// ---------------------------------------------------------------- chains behind a part's m and behind bones

const FOLDER = mkdtempSync(join(tmpdir(), 'puppet-rig-'));
const HAIR = join(FOLDER, 'hair.png');
writeFileSync(HAIR, encodePng(STRIP));
after(() => rmSync(FOLDER, { recursive: true, force: true }));

type Pose = (frame: number) => Fields;

function opened(document: Fields): Session {
  const session = new Session();
  const { reply } = session.handle({ id: 1, op: 'open', doc: 'd', document, textures: [{ id: 'hair', path: HAIR }] });
  assert.equal(reply.ok, true, JSON.stringify(reply));
  return session;
}

function ask(session: Session, fields: Fields): { result: Fields; frame?: Uint8Array } {
  const { reply, frame } = session.handle({ id: 2, doc: 'd', ...(fields.op === 'render' ? { width: 64, height: 96, deform: 'arap' } : {}), ...fields });
  assert.ok(reply.ok, JSON.stringify(reply));
  return { result: reply.result as Fields, frame };
}

const simulated = (pose: Pose, frame: number, from = 0): Fields => ({ key: 'k', fps: 30, frame, from, poses: posesOf(pose, from, frame) });

// The root's swing of helpers.ts as a matrix about the canvas centre (32, 48), in exact numbers.
function swingMatrix(frame: number): number[] {
  const s = swing(frame);
  const turn = s / 40; // close to an angle: [1, t; -t, 1] turns and scales a little
  return [1, turn, -turn, 1, 32 + 48 * turn - 32 + s, 48 - 32 * turn - 48];
}

// swayPuppet with its mesh stored (two columns of vertices, x 22 and 42, and the pins' own down the middle) and
// held by the bone 'head'.
function skinnedSway(): Fields {
  const doc = swayPuppet();
  const vertices: number[] = [];
  const triangles: number[] = [];
  for (let j = 0; j < 5; j++) {
    const y = [12, 31, 46, 61, 72][j];
    vertices.push(22, y, 32, j === 0 ? 16 : y, 42, y);
    if (j < 4) {
      const a = 3 * j;
      for (const i of [a, a + 1]) triangles.push(i, i + 1, i + 4, i, i + 4, i + 3);
    }
  }
  doc.meshes = [{ id: 'm0', part: 'p0', vertices, uvs: vertices.map((v, i) => v - (i % 2 === 0 ? 22 : 12)), triangles,
    weights: { bones: ['head'], data: Array.from({ length: vertices.length / 2 }, () => [1, 0, 1]).flat() } }];
  doc.bones = [{ id: 'head' }, { id: 'other' }];
  return doc;
}

const RIGS: Record<string, { document: Fields; pose: Pose }> = {
  'a part\'s m': { document: swayPuppet(), pose: (frame) => ({ parts: { p0: { m: swingMatrix(frame) } } }) },
  'a bone': { document: skinnedSway(), pose: (frame) => ({ bones: { head: swingMatrix(frame) } }) },
  'a bone, m and the root': {
    document: skinnedSway(),
    pose: (frame) => ({ ...swayPose(frame), bones: { head: swingMatrix(frame) }, parts: { p0: { m: [0.9, 0, 0, 1.1, 3, -4] } } }),
  },
};

for (const [label, { document, pose }] of Object.entries(RIGS)) {
  test(`a chain sways behind ${label}: it lags, comes to rest on its pose, and its baked positions draw the same bytes`, () => {
    const session = opened(document);
    const { result } = ask(session, { op: 'simulate', sim: simulated(pose, 150) });
    const nodes = result.nodes as Record<string, number[]>;
    assert.deepEqual(Object.keys(nodes), ['n1', 'n2', 'n3']);
    // Part space: at rest the tip is at its own place (32, 61), whatever carries the part; while it swings it is not.
    assert.deepEqual(nodes.n3.slice(0, 2), [32, 61]);
    const lag = Math.max(...nodes.n3.filter((_, i) => i % 2 === 0).slice(6, 42).map((x) => Math.abs(x - 32)));
    assert.ok(lag > 2 && lag < 40, `the tip lags ${lag} px`);
    assert.deepEqual(nodes.n3.slice(-2), [32, 61]);
    for (const frame of [0, 12, 25, 40, 150]) {
      const swaying = ask(session, { op: 'render', sim: simulated(pose, frame) }).frame;
      const pins: Fields = { ...(pose(frame).pins as Fields) };
      for (const [pin, values] of Object.entries(nodes)) pins[pin] = { x: values[2 * frame], y: values[2 * frame + 1] };
      assert.deepEqual(swaying, ask(session, { op: 'render', pose: { ...pose(frame), pins } }).frame, `frame ${frame} from its baked positions`);
      const still = ask(session, { op: 'render', pose: pose(frame) }).frame;
      if (frame === 0 || frame === 150) assert.deepEqual(swaying, still, `frame ${frame} is the pose`);
      else assert.notDeepEqual(swaying, still, `frame ${frame} sways`);
    }
  });
}

test('a part\'s m that moves like the root swings the chain the same; warp and shapes are no part of the simulation', () => {
  const session = opened(swayPuppet());
  const slide = (frame: number): number => 2 * swing(frame);
  const path = (pose: Pose, key: string): number[] => {
    const sim = { ...simulated(pose, 60), key };
    return (ask(session, { op: 'simulate', sim }).result.nodes as Record<string, number[]>).n3;
  };
  const byRoot = path((frame) => ({ root: { x: slide(frame), y: 0, rotation: 0, scale: 1 } }), 'root');
  const byPart = path((frame) => ({ parts: { p0: { m: move(slide(frame), 0) } } }), 'part');
  byRoot.forEach((value, i) => assert.ok(Math.abs(value - byPart[i]) < 1e-9, `value ${i}: ${value} and ${byPart[i]}`));
  const warp = new Array(50).fill(7);
  assert.deepEqual(path((frame) => ({ parts: { p0: { m: move(slide(frame), 0), warp } } }), 'warp'), byPart);
});

test('a hidden part may be named by a pose, and a part squashed to a line keeps its chain where the pose has it', () => {
  const hidden = swayPuppet();
  (hidden.parts as Fields[])[0].visible = false;
  ask(opened(hidden), { op: 'render', pose: { parts: { p0: { m: move(3, 3), opacity: 0.5, order: 4 } } } });
  const flat: Pose = (frame) => ({ parts: { p0: { m: [0, 0, 0, 1, swing(frame), 0] } } });
  const nodes = ask(opened(swayPuppet()), { op: 'simulate', sim: simulated(flat, 30) }).result.nodes as Record<string, number[]>;
  for (const value of nodes.n3) assert.ok(Number.isFinite(value));
});

test('a mesh at half opacity: a whole opaque picture keeps its alpha', () => {
  const doc = onePart(MARKED, { meshes: [generated('m0', 'p0', 128, 5, 0.5)] });
  const bytes = draw(doc, { t0: MARKED }, [32, 32], { parts: { p0: { opacity: 0.5 } } });
  // Half of 255 everywhere: no pixel along the triangles' shared edges is drawn twice.
  const alphas = new Set<number>();
  for (let i = 3; i < bytes.length; i += 4) alphas.add(bytes[i]);
  assert.deepEqual([...alphas].filter((a) => a !== 127).sort((a, b) => a - b), [0, 128]); // 127.5 as a float may be just below
});
