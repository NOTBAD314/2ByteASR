// Shared test helpers: an RGBA PNG encoder, textures, the expected bytes of a 1:1 draw, version-1
// puppet documents built the way twobyteasr/puppet/document.py validates them, puppets with sway
// chains and their motion, and the engine started as a process.
import { spawn } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { crc32, deflateSync } from 'node:zlib';

import type { Texture } from '../engine/raster.ts';

export type Rgba = [number, number, number, number];
export type Fields = Record<string, unknown>;

export const RED: Rgba = [255, 0, 0, 255];
export const BLUE: Rgba = [0, 0, 255, 255];
export const GREY: Rgba = [128, 128, 128, 255];
export const CLEAR: Rgba = [0, 0, 0, 0];

// lowbias32 integer hash: seeded test content without Math.random.
export function hash(n: number): number {
  let x = n >>> 0;
  x ^= x >>> 16;
  x = Math.imul(x, 0x7feb352d);
  x ^= x >>> 15;
  x = Math.imul(x, 0x846ca68b);
  x ^= x >>> 16;
  return x >>> 0;
}

export function makeTexture(width: number, height: number, pixel: (x: number, y: number) => Rgba): Texture {
  const rgba = new Uint8Array(width * height * 4);
  for (let y = 0; y < height; y++) {
    for (let x = 0; x < width; x++) rgba.set(pixel(x, y), (y * width + x) * 4);
  }
  return { width, height, rgba };
}

// Hashed colours; alpha is 255 except where `alpha` says otherwise.
export function hashedTexture(width: number, height: number, seed: number,
  alpha: (x: number, y: number) => number = () => 255): Texture {
  return makeTexture(width, height, (x, y) => {
    const h = hash(seed * 65536 + y * width + x);
    return [h & 255, (h >>> 8) & 255, (h >>> 16) & 255, alpha(x, y)];
  });
}

export function solid(width: number, height: number, colour: Rgba): Texture {
  return makeTexture(width, height, () => colour);
}

// The BGRA bytes a texture gives when drawn 1:1 onto an empty surface: straight alpha, and a texel of
// alpha 0 is four zero bytes.
export function straightBgra(texture: Texture): Uint8Array {
  const out = new Uint8Array(texture.rgba.length);
  for (let i = 0; i < out.length; i += 4) {
    if (texture.rgba[i + 3] === 0) continue;
    out[i] = texture.rgba[i + 2];
    out[i + 1] = texture.rgba[i + 1];
    out[i + 2] = texture.rgba[i];
    out[i + 3] = texture.rgba[i + 3];
  }
  return out;
}

// A width x height BGRA picture, transparent except for `texture` drawn 1:1 with its top-left texel at
// (left, top); texels that fall outside are dropped.
export function placed(width: number, height: number, texture: Texture, left: number, top: number): Uint8Array {
  const out = new Uint8Array(width * height * 4);
  const source = straightBgra(texture);
  for (let y = 0; y < texture.height; y++) {
    for (let x = 0; x < texture.width; x++) {
      const ox = x + left;
      const oy = y + top;
      if (ox < 0 || oy < 0 || ox >= width || oy >= height) continue;
      out.set(source.subarray((y * texture.width + x) * 4, (y * texture.width + x) * 4 + 4), (oy * width + ox) * 4);
    }
  }
  return out;
}

export function pixelAt(bytes: Uint8Array, width: number, x: number, y: number): Rgba {
  const at = (y * width + x) * 4;
  return [bytes[at + 2], bytes[at + 1], bytes[at], bytes[at + 3]]; // as r, g, b, a
}

// One character per pixel from the alpha byte: '#' 255, '.' 0, '?' anything else.
export function alphaMap(bytes: Uint8Array, width: number): string[] {
  const rows: string[] = [];
  for (let at = 0; at < bytes.length; at += width * 4) {
    let row = '';
    for (let x = 0; x < width; x++) {
      const a = bytes[at + x * 4 + 3];
      row += a === 255 ? '#' : a === 0 ? '.' : '?';
    }
    rows.push(row);
  }
  return rows;
}

function u32(value: number): number[] {
  return [(value >>> 24) & 255, (value >>> 16) & 255, (value >>> 8) & 255, value & 255];
}

function chunk(type: string, data: Uint8Array): Uint8Array {
  const body = new Uint8Array(4 + data.length);
  for (let i = 0; i < 4; i++) body[i] = type.charCodeAt(i);
  body.set(data, 4);
  const out = new Uint8Array(12 + data.length);
  out.set(u32(data.length), 0);
  out.set(body, 4);
  out.set(u32(crc32(body)), 8 + data.length);
  return out;
}

// An 8-bit RGBA PNG (colour type 6), every row with filter 0, one IDAT.
export function encodePng(texture: Texture): Uint8Array {
  const { width, height, rgba } = texture;
  const rows = new Uint8Array(height * (1 + width * 4));
  for (let y = 0; y < height; y++) rows.set(rgba.subarray(y * width * 4, (y + 1) * width * 4), y * (1 + width * 4) + 1);
  const header = Uint8Array.from([...u32(width), ...u32(height), 8, 6, 0, 0, 0]);
  const parts = [Uint8Array.from([137, 80, 78, 71, 13, 10, 26, 10]), chunk('IHDR', header),
    chunk('IDAT', new Uint8Array(deflateSync(rows))), chunk('IEND', new Uint8Array(0))];
  const out = new Uint8Array(parts.reduce((total, part) => total + part.length, 0));
  let at = 0;
  for (const part of parts) {
    out.set(part, at);
    at += part.length;
  }
  return out;
}

export type TextureSpec = { id: string; width: number; height: number };
export type PartSpec = { id: string; texture: string; rect: number[]; order?: number; visible?: boolean };

// A version-1 document with every field document.py requires. Parts get order 0 and visible true
// unless they say otherwise; stage defaults to the canvas.
export function puppetDocument(spec: {
  canvas: [number, number];
  stage?: { x: number; y: number; width: number; height: number };
  textures: TextureSpec[];
  parts: PartSpec[];
  meshes?: Fields[];
  pins?: Fields[];
}): Fields {
  const [width, height] = spec.canvas;
  return {
    format: '2bpuppet',
    version: 1,
    id: 'test-puppet',
    name: 'test',
    canvas: { width, height },
    stage: spec.stage ?? { x: 0, y: 0, width, height },
    textures: spec.textures.map((t) => ({ id: t.id, file: `textures/${t.id}.png`, sha256: '0'.repeat(64), width: t.width, height: t.height })),
    parts: spec.parts.map((p) => ({
      id: p.id, name: p.id, texture: p.texture, rect: p.rect, origin: [0, 0], order: p.order ?? 0, visible: p.visible ?? true, tags: [],
    })),
    meshes: spec.meshes ?? [],
    pins: spec.pins ?? [],
    chains: [],
  };
}

// One texture 't0' as one part 'p0' covering the whole canvas.
export function onePart(texture: Texture, extra: { stage?: { x: number; y: number; width: number; height: number }; meshes?: Fields[]; pins?: Fields[] } = {}): Fields {
  return puppetDocument({
    canvas: [texture.width, texture.height],
    stage: extra.stage,
    textures: [{ id: 't0', width: texture.width, height: texture.height }],
    parts: [{ id: 'p0', texture: 't0', rect: [0, 0, texture.width, texture.height] }],
    meshes: extra.meshes,
    pins: extra.pins,
  });
}

export function generated(id: string, part: string, threshold: number, spacing: number, simplify: number): Fields {
  return { id, part, vertices: [], uvs: [], triangles: [], generator: { kind: 'alpha_contour', threshold, spacing, simplify } };
}

// 32 x 32: a transparent 2 px border, grey inside, a 4 x 4 red block over texels 13..16 (centre (15, 15)).
export const MARKED = makeTexture(32, 32, (x, y) => {
  if (x < 2 || y < 2 || x > 29 || y > 29) return CLEAR;
  return x >= 13 && x <= 16 && y >= 13 && y <= 16 ? RED : GREY;
});
export const MARKED_STAGE = { x: -16, y: -16, width: 64, height: 64 };

export function draggable(): Fields {
  return onePart(MARKED, {
    stage: MARKED_STAGE,
    meshes: [generated('m0', 'p0', 128, 5, 0.5)],
    pins: [
      { id: 'drag', mesh: 'm0', position: [15, 15], kind: 'position' },
      { id: 'left', mesh: 'm0', position: [4, 27], kind: 'fixed' },
      { id: 'right', mesh: 'm0', position: [27, 27], kind: 'fixed' },
    ],
  });
}

// The error's code, after checking it is an Error with a message.
export function codeOf(error: unknown): unknown {
  if (!(error instanceof Error)) throw new Error(`not an Error: ${String(error)}`);
  if (error.message.length === 0) throw new Error('an Error without a message');
  return (error as { code?: unknown }).code;
}

// ---------------------------------------------------------------- sway puppets

// 20 x 60: a strip of hashed colours with a transparent 2 px border, like a lock of hair.
export const STRIP = hashedTexture(20, 60, 11, (x, y) => (x < 2 || y < 2 || x > 17 || y > 57 ? 0 : 255));

// One strip on a 64 x 96 canvas (canvas x 22..42, y 12..72) with a generated mesh and four position
// pins down its middle, 15 px apart; `chain` (fields laid over a chain 'tail' of preset ahoge through
// the four pins, 'top' the root) is its only chain, or there is none when it is null.
export function swayPuppet(chain: Fields | null = {}): Fields {
  const doc = puppetDocument({
    canvas: [64, 96],
    textures: [{ id: 'hair', width: 20, height: 60 }],
    parts: [{ id: 'p0', texture: 'hair', rect: [22, 12, 20, 60] }],
    meshes: [generated('m0', 'p0', 128, 5, 0.5)],
    pins: [
      { id: 'top', mesh: 'm0', position: [32, 16], kind: 'position' },
      { id: 'n1', mesh: 'm0', position: [32, 31], kind: 'position' },
      { id: 'n2', mesh: 'm0', position: [32, 46], kind: 'position' },
      { id: 'n3', mesh: 'm0', position: [32, 61], kind: 'position' },
    ],
  });
  doc.chains = chain === null ? [] : [{ id: 'tail', name: 'tail', kind: 'pins', nodes: ['top', 'n1', 'n2', 'n3'], preset: 'ahoge', seed: 3, ...chain }];
  return doc;
}

// Two strips on a 96 x 96 canvas, each with its own generated mesh: 'left' (canvas x 10..30) with the
// chain 'front' of three pins and 'right' (x 60..80) with the chain 'back' of four.
export function twoChainPuppet(front: Fields = {}, back: Fields = {}): Fields {
  const doc = puppetDocument({
    canvas: [96, 96],
    textures: [{ id: 'hair', width: 20, height: 60 }],
    parts: [{ id: 'left', texture: 'hair', rect: [10, 12, 20, 60] }, { id: 'right', texture: 'hair', rect: [60, 12, 20, 60], order: 1 }],
    meshes: [generated('mL', 'left', 128, 5, 0.5), generated('mR', 'right', 128, 5, 0.5)],
    pins: [
      { id: 'la', mesh: 'mL', position: [20, 16], kind: 'position' },
      { id: 'lb', mesh: 'mL', position: [20, 36], kind: 'bend' },
      { id: 'lc', mesh: 'mL', position: [20, 56], kind: 'position' },
      { id: 'ra', mesh: 'mR', position: [70, 16], kind: 'position' },
      { id: 'rb', mesh: 'mR', position: [70, 31], kind: 'position' },
      { id: 'rc', mesh: 'mR', position: [70, 46], kind: 'position' },
      { id: 'rd', mesh: 'mR', position: [70, 61], kind: 'position' },
    ],
  });
  doc.chains = [
    { id: 'front', kind: 'pins', nodes: ['la', 'lb', 'lc'], preset: 'skirt', ...front },
    { id: 'back', kind: 'pins', nodes: ['ra', 'rb', 'rc', 'rd'], preset: 'ahoge', seed: 9, ...back },
  ];
  return doc;
}

// The puppets' own motion, in px: still up to frame 5, a swing to frame 41, still after.
const SWING: Array<[number, number]> = [[5, 0], [11, 10], [19, -8], [27, 6], [33, -3], [41, 0]];

export function swing(frame: number): number {
  for (let k = 1; k < SWING.length; k++) {
    const [f1, v1] = SWING[k];
    if (frame <= f1) {
      const [f0, v0] = SWING[k - 1];
      return frame <= f0 ? v0 : v0 + ((v1 - v0) * (frame - f0)) / (f1 - f0);
    }
  }
  return 0;
}

// swayPuppet's pose at a frame: the root handle swinging, turning and scaled (it rests turned and
// scaled, so a node's target is never its pose), and the root pin 'top' keyed sideways.
export function swayPose(frame: number): Fields {
  const s = swing(frame);
  return { root: { x: 3 + s, y: -2 + s / 4, rotation: 0.25 + s / 50, scale: 1.1 }, pins: { top: { x: 32 + s / 5, y: 16 } } };
}

// twoChainPuppet's pose: the root handle swinging, both chains' roots keyed, the bend pin 'lb' turned.
export function twoChainPose(frame: number): Fields {
  const s = swing(frame);
  return {
    root: { x: s, y: 1, rotation: -0.1 + s / 80, scale: 0.95 },
    pins: { la: { x: 20 - s / 4, y: 16 }, lb: { x: 20, y: 36, rotation: 0.2, scale: 1.05 }, ra: { x: 70, y: 16 + s / 5 } },
  };
}

// The poses of frames from..to.
export function posesOf(pose: (frame: number) => Fields, from: number, to: number): Fields[] {
  const out: Fields[] = [];
  for (let n = from; n <= to; n++) out.push(pose(n));
  return out;
}

// ---------------------------------------------------------------- the engine process

const ENTRY = fileURLToPath(new URL('../engine/index.ts', import.meta.url));

export type Answer = { reply: Record<string, unknown>; frame?: Buffer };

// The engine started the way the app starts it, with a reader that splits its stdout into reply
// lines and the raw frames that follow them.
export function startEngine() {
  const child = spawn(process.execPath, ['--preserve-symlinks', '--preserve-symlinks-main', ENTRY], { stdio: ['pipe', 'pipe', 'pipe'] });
  const chunks: Buffer[] = [];
  let length = 0;
  let ended = false;
  let wake: (() => void) | null = null;
  let errors = '';
  child.stderr.on('data', (chunk: Buffer) => { errors += chunk.toString('utf8'); });
  child.stdout.on('data', (chunk: Buffer) => {
    chunks.push(chunk);
    length += chunk.length;
    wake?.();
  });
  child.stdout.on('end', () => {
    ended = true;
    wake?.();
  });
  const take = (count: number): Buffer => {
    const all = Buffer.concat(chunks);
    chunks.length = 0;
    if (all.length > count) chunks.push(all.subarray(count));
    length = all.length - count;
    return all.subarray(0, count);
  };
  const until = async (ready: () => boolean): Promise<void> => {
    while (!ready()) {
      if (ended) throw new Error(`engine output ended early: ${errors}`);
      await new Promise<void>((resolve) => { wake = resolve; });
      wake = null;
    }
  };
  const lineEnd = (): number => {
    let offset = 0;
    for (const chunk of chunks) {
      const at = chunk.indexOf(10);
      if (at >= 0) return offset + at;
      offset += chunk.length;
    }
    return -1;
  };
  return {
    child,
    send(request: unknown): void {
      child.stdin.write(JSON.stringify(request) + '\n');
    },
    async next(): Promise<Answer> {
      await until(() => lineEnd() >= 0);
      const line = take(lineEnd() + 1);
      const reply = JSON.parse(line.subarray(0, line.length - 1).toString('utf8')) as Record<string, unknown>;
      const result = reply.result as Record<string, unknown> | undefined;
      if (reply.ok === true && typeof result?.bytes === 'number') {
        const count = result.bytes;
        await until(() => length >= count);
        return { reply, frame: take(count) };
      }
      return { reply };
    },
    pending(): number {
      return length;
    },
    async finish(): Promise<number | null> {
      child.stdin.end();
      if (child.exitCode !== null) return child.exitCode;
      return new Promise((resolve) => child.on('exit', (code) => resolve(code)));
    },
    kill(): void {
      if (child.exitCode === null) child.kill();
    },
  };
}
