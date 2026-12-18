import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { mkdtempSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';

import { LINE_LIMIT, LineReader, lineTooLong, Session } from '../engine/protocol.ts';
import type { Outcome } from '../engine/protocol.ts';
import { PRESET_IDS, PRESETS } from '../engine/presets.ts';
import { openDocument, renderFrame } from '../engine/render.ts';
import { ENGINE_VERSION, PROTOCOL } from '../engine/version.ts';
import { draggable, encodePng, hashedTexture, MARKED, onePart, startEngine } from './helpers.ts';
import type { Fields } from './helpers.ts';

function onePartDocument(): Record<string, unknown> {
  return {
    format: '2bpuppet',
    version: 1,
    id: 'puppet-one',
    name: '一张立绘',
    canvas: { width: 800, height: 1200 },
    stage: {},
    textures: [{ id: 'skin', file: 'textures/skin.png' }],
    parts: [{ id: 'body', texture: 'skin' }],
    meshes: [{
      id: 'body-mesh',
      part: 'body',
      vertices: [0, 0, 800, 0, 800, 1200, 0, 1200],
      uvs: [0, 0, 1, 0, 1, 1, 0, 1],
      triangles: [0, 1, 2, 0, 2, 3],
    }],
    pins: [{ id: 'hip', mesh: 'body-mesh', vertex: 0 }],
    chains: [],
  };
}

type Reply = Outcome['reply'];

function errorCode(reply: unknown): string {
  assert.equal((reply as { ok: boolean }).ok, false);
  const error = (reply as { error: { code: string; message: string } }).error;
  assert.equal(typeof error.message, 'string');
  assert.ok(error.message.length > 0);
  return error.code;
}

function handle(request: unknown): Reply {
  const outcome = new Session().handle(request);
  assert.equal(outcome.frame, undefined);
  return outcome.reply;
}

function sha256(bytes: Uint8Array): string {
  return createHash('sha256').update(bytes).digest('hex');
}

// A folder of PNG files written by the test, removed afterwards.
function withTextures(files: Record<string, Uint8Array>, body: (paths: Record<string, string>) => void | Promise<void>): Promise<void> | void {
  const folder = mkdtempSync(join(tmpdir(), 'puppet-protocol-'));
  const paths: Record<string, string> = {};
  for (const [name, bytes] of Object.entries(files)) {
    paths[name] = join(folder, name);
    writeFileSync(paths[name], bytes);
  }
  const cleanup = (): void => rmSync(folder, { recursive: true, force: true });
  try {
    const result = body(paths);
    if (result instanceof Promise) return result.finally(cleanup);
    cleanup();
    return undefined;
  } catch (error) {
    cleanup();
    throw error;
  }
}

const MARKED_PNG = encodePng(MARKED);

// ---------------------------------------------------------------- hello and describe (as protocol 1)

test('version constants', () => {
  assert.equal(ENGINE_VERSION, '0.5.0');
  assert.equal(PROTOCOL, 4);
});

test('hello reports the engine, the protocol and the document formats it reads', () => {
  assert.deepEqual(handle({ id: 1, op: 'hello' }), {
    id: 1,
    ok: true,
    result: { engine: '0.5.0', protocol: 4, formats: [1], videoUV: true, chainKeys: true },
  });
});

// describe's presets: each preset's default numbers, in PRESET_IDS order.
const PRESETS_REPLY = Object.fromEntries(PRESET_IDS.map((id) => [id, PRESETS[id]]));

test('describe counts a one-part document and lists the sway presets', () => {
  const reply = handle({ id: 2, op: 'describe', document: onePartDocument() });
  assert.deepEqual(reply, {
    id: 2,
    ok: true,
    result: { id: 'puppet-one', parts: 1, meshes: 1, vertices: 4, triangles: 2, pins: 1, chains: 0, presets: PRESETS_REPLY },
  });
  const presets = (reply.ok ? reply.result : {}) as { presets: Record<string, unknown> };
  assert.deepEqual(Object.keys(presets.presets), [...PRESET_IDS]);
  assert.deepEqual(Object.keys(presets.presets.ahoge as object), ['stiffness', 'damping', 'gravity', 'wind', 'breath', 'stretch', 'falloff', 'settle_s']);
  assert.deepEqual(JSON.parse(JSON.stringify(reply)), reply);
});

test('describe counts missing arrays as zero', () => {
  const document = { format: '2bpuppet', version: 1, id: 'bare', parts: [{ id: 'body' }] };
  assert.deepEqual(handle({ id: 'b', op: 'describe', document }), {
    id: 'b',
    ok: true,
    result: { id: 'bare', parts: 1, meshes: 0, vertices: 0, triangles: 0, pins: 0, chains: 0, presets: PRESETS_REPLY },
  });
});

test('describe sums vertex pairs and index triples over every mesh', () => {
  const document = onePartDocument();
  document.parts = [{ id: 'body' }, { id: 'hair' }];
  document.meshes = [
    { id: 'body-mesh', part: 'body', vertices: [0, 0, 1, 0, 1, 1], uvs: [], triangles: [0, 1, 2] },
    { id: 'hair-mesh', part: 'hair', vertices: [0, 0, 2, 0, 2, 2, 0, 2, 1, 3], uvs: [], triangles: [0, 1, 2, 0, 2, 3, 2, 4, 3] },
  ];
  const reply = handle({ id: 4, op: 'describe', document });
  assert.equal(reply.ok, true);
  assert.deepEqual(reply.ok && reply.result, {
    id: 'puppet-one', parts: 2, meshes: 2, vertices: 8, triangles: 4, pins: 1, chains: 0, presets: PRESETS_REPLY,
  });
});

test('an unknown op is answered with unknown_op and the request id', () => {
  const reply = handle({ id: 3, op: 'explode' });
  assert.equal(reply.id, 3);
  assert.equal(errorCode(reply), 'unknown_op');
  assert.match(reply.ok ? '' : reply.error.message, /explode/);
});

test('a request that is not an object is bad_request with a null id', () => {
  for (const request of [null, undefined, 5, 'hello', true, [], [{ id: 1, op: 'hello' }]]) {
    const reply = handle(request);
    assert.equal(reply.id, null, JSON.stringify(request));
    assert.equal(errorCode(reply), 'bad_request');
  }
});

test('a request without an op is bad_request with a null id', () => {
  for (const request of [{}, { id: 7 }, { id: 8, op: 5 }, { id: 9, op: '' }]) {
    const reply = handle(request);
    assert.equal(reply.id, null, JSON.stringify(request));
    assert.equal(errorCode(reply), 'bad_request');
  }
});

test('a line that is not JSON is bad_request with a null id; a blank line gets no reply', () => {
  const session = new Session();
  const outcome = session.handleLine('{"id": 1, "op": ');
  assert.ok(outcome);
  assert.equal(outcome.reply.id, null);
  assert.equal(errorCode(outcome.reply), 'bad_request');
  assert.equal(session.handleLine(''), null);
  assert.equal(session.handleLine('  \r'), null);
});

test('a JSON line is handled like the parsed request, with or without a carriage return', () => {
  const expected = handle({ id: 1, op: 'hello' });
  assert.deepEqual(new Session().handleLine('{"id": 1, "op": "hello"}'), { reply: expected });
  assert.deepEqual(new Session().handleLine('{"id": 1, "op": "hello"}\r'), { reply: expected });
});

test('describe refuses a document of another format', () => {
  const document = { ...onePartDocument(), format: 'live2d' };
  const reply = handle({ id: 5, op: 'describe', document });
  assert.equal(reply.id, 5);
  assert.equal(errorCode(reply), 'bad_document');
  for (const missing of [undefined, null, 'text', [onePartDocument()]]) {
    assert.equal(errorCode(handle({ id: 6, op: 'describe', document: missing })), 'bad_document');
  }
});

test('describe refuses a document version it cannot read', () => {
  const newer = handle({ id: 7, op: 'describe', document: { ...onePartDocument(), version: 2 } });
  assert.equal(newer.id, 7);
  assert.equal(errorCode(newer), 'newer_document');
  for (const version of [undefined, 0, 1.5, '1']) {
    const reply = handle({ id: 8, op: 'describe', document: { ...onePartDocument(), version } });
    assert.equal(errorCode(reply), 'bad_document', String(version));
  }
});

// ---------------------------------------------------------------- open, render, close

function openRequest(id: number, doc: string, document: Fields, texturePath: string, extra: Fields = {}): Fields {
  return { id, op: 'open', doc, document, textures: [{ id: 't0', path: texturePath, ...extra }] };
}

function renderRequest(id: number, doc: string, pose: unknown = {}, size: [number, number] = [64, 64], deform = 'arap'): Fields {
  return { id, op: 'render', doc, width: size[0], height: size[1], pose, deform };
}

const DRAG = { pins: { drag: { x: 19, y: 12 } } };

test('open reads the textures and counts the document; render answers with a frame after its reply', () => withTextures({ 'marked.png': MARKED_PNG }, (paths) => {
  const session = new Session();
  const opened = session.handle(openRequest(1, 'doc-a', draggable(), paths['marked.png'], { sha256: sha256(MARKED_PNG) }));
  assert.equal(opened.frame, undefined);
  assert.equal(opened.reply.ok, true, JSON.stringify(opened.reply));
  const counts = opened.reply.ok ? opened.reply.result as Record<string, unknown> : {};
  assert.equal(counts.doc, 'doc-a');
  assert.equal(counts.meshes, 1);
  assert.equal(counts.pins, 3);
  assert.ok((counts.vertices as number) > 30 && (counts.triangles as number) > 30);
  assert.deepEqual(Object.keys(counts).sort(), ['doc', 'meshes', 'pins', 'triangles', 'vertices']);

  const rendered = session.handle(renderRequest(2, 'doc-a', DRAG, [48, 40]));
  assert.deepEqual(rendered.reply, { id: 2, ok: true, result: { width: 48, height: 40, format: 'bgra8', bytes: 48 * 40 * 4 } });
  assert.ok(rendered.frame instanceof Uint8Array);
  assert.equal(rendered.frame.length, 48 * 40 * 4);
  const direct = renderFrame(openDocument(draggable(), new Map([['t0', MARKED]])), 48, 40, DRAG, 'arap');
  assert.deepEqual(rendered.frame, direct);
  assert.deepEqual(session.handle(renderRequest(3, 'doc-a', DRAG, [48, 40], 'mls')).frame,
    renderFrame(openDocument(draggable(), new Map([['t0', MARKED]])), 48, 40, DRAG, 'mls'));
}));

test('a session drawing frames of other sizes and poses in between gives the bytes of a fresh session', () => withTextures({ 'marked.png': MARKED_PNG }, (paths) => {
  const fresh = (pose: unknown, size: [number, number]): Uint8Array | undefined => {
    const session = new Session();
    session.handle(openRequest(1, 'doc-a', draggable(), paths['marked.png']));
    return session.handle(renderRequest(2, 'doc-a', pose, size)).frame;
  };
  const session = new Session();
  assert.equal(session.handle(openRequest(1, 'doc-a', draggable(), paths['marked.png'])).reply.ok, true);
  const turned = { pins: { drag: { x: 12, y: 18 } }, root: { x: 3, y: -2, rotation: 0.3, scale: 1.4 } };
  for (const [k, [pose, size]] of ([[DRAG, [48, 40]], [turned, [96, 80]], [DRAG, [48, 40]], [turned, [48, 40]], [{}, [20, 12]], [DRAG, [48, 40]]] as [unknown, [number, number]][]).entries()) {
    assert.deepEqual(session.handle(renderRequest(10 + k, 'doc-a', pose, size)).frame, fresh(pose, size), `frame ${k}`);
  }
}));

test('a render with timings: true also reports its stage times, and they change no byte', () => withTextures({ 'marked.png': MARKED_PNG }, (paths) => {
  const session = new Session();
  assert.equal(session.handle(openRequest(1, 'doc-a', draggable(), paths['marked.png'])).reply.ok, true);
  const plain = session.handle(renderRequest(2, 'doc-a', DRAG, [48, 40]));
  const timed = session.handle({ ...renderRequest(3, 'doc-a', DRAG, [48, 40]), timings: true });
  assert.ok(timed.reply.ok, JSON.stringify(timed.reply));
  const { timings, ...rest } = timed.reply.result as Record<string, unknown>;
  assert.deepEqual(rest, { width: 48, height: 40, format: 'bgra8', bytes: 48 * 40 * 4 });
  assert.deepEqual(Object.keys(timings as object).sort(), ['bytes_ms', 'raster_ms', 'solve_ms']);
  for (const [stage, ms] of Object.entries(timings as object)) {
    assert.ok(typeof ms === 'number' && Number.isFinite(ms) && ms >= 0, `${stage}: ${ms}`);
  }
  assert.deepEqual(timed.frame, plain.frame);
  for (const asked of [false, 1, 'yes', null]) {      // only true asks
    const reply = session.handle({ ...renderRequest(4, 'doc-a', DRAG, [48, 40]), timings: asked }).reply;
    assert.deepEqual(reply, { id: 4, ok: true, result: { width: 48, height: 40, format: 'bgra8', bytes: 48 * 40 * 4 } });
  }
}));

test('a render that fails has no frame; the session goes on', () => withTextures({ 'marked.png': MARKED_PNG }, (paths) => {
  const session = new Session();
  assert.equal(session.handle(openRequest(1, 'd', draggable(), paths['marked.png'])).reply.ok, true);
  const failures: [Fields, string][] = [
    [renderRequest(2, 'd', { pins: { nobody: { x: 0, y: 0 } } }), 'bad_pose'],
    [renderRequest(3, 'd', {}, [0, 64]), 'too_large'],
    [renderRequest(4, 'd', {}, [64, 64], 'bilinear'), 'bad_request'],
    [renderRequest(5, 'unopened'), 'unknown_doc'],
    [{ id: 6, op: 'render', doc: 'd', width: '64', height: 64, pose: {}, deform: 'arap' }, 'bad_request'],
    [{ id: 7, op: 'render', width: 64, height: 64, pose: {}, deform: 'arap' }, 'bad_request'],
  ];
  for (const [request, code] of failures) {
    const outcome = session.handle(request);
    assert.equal(outcome.reply.id, request.id);
    assert.equal(errorCode(outcome.reply), code, JSON.stringify(request));
    assert.equal(outcome.frame, undefined, code);
  }
  assert.ok(session.handle(renderRequest(8, 'd')).frame);
}));

test('meshes hands out what the engine generated: stored in the document instead, it draws the same bytes', () => withTextures({ 'marked.png': MARKED_PNG }, (paths) => {
  const session = new Session();
  const generated = draggable();
  const textures = [{ id: 't0', path: paths['marked.png'] }];
  const pose = { pins: { drag: { x: 30, y: 22 } } };
  const drawn = (doc: string, document: Fields): Buffer => {
    assert.equal(session.handle({ id: 1, op: 'open', doc, document, textures }).reply.ok, true);
    return Buffer.from(session.handle({ id: 2, op: 'render', doc, width: 48, height: 48, pose, deform: 'arap' }).frame as Uint8Array);
  };
  const first = drawn('a', generated);
  const { meshes } = (session.handle({ id: 3, op: 'meshes', doc: 'a' }).reply as { result: { meshes: Record<string, Fields> } }).result;
  const [mesh] = generated.meshes as Fields[];
  const stored = { ...mesh, ...meshes[mesh.id as string] };
  delete stored.generator;
  assert.deepEqual(drawn('b', { ...generated, meshes: [stored] }), first);
  assert.deepEqual((session.handle({ id: 4, op: 'meshes', doc: 'b' }).reply as { result: unknown }).result, { meshes: {} });
}));

test('close forgets a document; rendering it again is unknown_doc; closing twice is harmless', () => withTextures({ 'marked.png': MARKED_PNG }, (paths) => {
  const session = new Session();
  session.handle(openRequest(1, 'd', draggable(), paths['marked.png']));
  assert.deepEqual(session.handle({ id: 2, op: 'close', doc: 'd' }), { reply: { id: 2, ok: true, result: { doc: 'd', closed: true } } });
  assert.equal(errorCode(session.handle(renderRequest(3, 'd')).reply), 'unknown_doc');
  assert.deepEqual(session.handle({ id: 4, op: 'close', doc: 'd' }), { reply: { id: 4, ok: true, result: { doc: 'd', closed: false } } });
  assert.equal(errorCode(session.handle({ id: 5, op: 'close' }).reply), 'bad_request');
}));

test('at most 8 documents are kept, the least recently used dropped first', () => withTextures({ 'marked.png': MARKED_PNG }, (paths) => {
  const session = new Session();
  const doc = onePart(MARKED);
  for (let k = 1; k <= 8; k++) assert.equal(session.handle(openRequest(k, `d${k}`, doc, paths['marked.png'])).reply.ok, true);
  assert.deepEqual(session.openDocuments(), ['d1', 'd2', 'd3', 'd4', 'd5', 'd6', 'd7', 'd8']);
  assert.ok(session.handle(renderRequest(9, 'd1', {}, [8, 8])).frame); // d1 is now the most recent
  session.handle(openRequest(10, 'd9', doc, paths['marked.png']));
  assert.deepEqual(session.openDocuments(), ['d3', 'd4', 'd5', 'd6', 'd7', 'd8', 'd1', 'd9']);
  assert.equal(errorCode(session.handle(renderRequest(11, 'd2', {}, [8, 8])).reply), 'unknown_doc');
  assert.ok(session.handle(renderRequest(12, 'd1', {}, [8, 8])).frame);
  // The caller opens a dropped document again.
  assert.equal(session.handle(openRequest(13, 'd2', doc, paths['marked.png'])).reply.ok, true);
  assert.ok(session.handle(renderRequest(14, 'd2', {}, [8, 8])).frame);
  assert.deepEqual(session.openDocuments(), ['d4', 'd5', 'd6', 'd7', 'd8', 'd9', 'd1', 'd2']); // request 12 touched d1
}));

test('opening a doc again replaces it; an open that fails leaves the old one', () => withTextures({ 'marked.png': MARKED_PNG, 'other.png': encodePng(hashedTexture(32, 32, 9)) }, (paths) => {
  const session = new Session();
  session.handle(openRequest(1, 'd', onePart(MARKED), paths['marked.png']));
  const first = session.handle(renderRequest(2, 'd', {}, [32, 32])).frame;
  session.handle(openRequest(3, 'd', onePart(hashedTexture(32, 32, 9)), paths['other.png']));
  const second = session.handle(renderRequest(4, 'd', {}, [32, 32])).frame;
  assert.ok(first && second);
  assert.notDeepEqual(second, first);
  assert.equal(errorCode(session.handle(openRequest(5, 'd', { format: 'nope' }, paths['marked.png'])).reply), 'bad_document');
  assert.deepEqual(session.handle(renderRequest(6, 'd', {}, [32, 32])).frame, second);
}));

test('texture files that cannot be used are bad_texture naming the texture', () => withTextures({ 'marked.png': MARKED_PNG, 'junk.png': Uint8Array.from([1, 2, 3, 4]) }, (paths) => {
  const session = new Session();
  const cases: [string, Fields][] = [
    ['relative path', openRequest(1, 'd', onePart(MARKED), 'marked.png')],
    ['missing file', openRequest(2, 'd', onePart(MARKED), paths['marked.png'] + '.gone')],
    ['wrong sha256', openRequest(3, 'd', onePart(MARKED), paths['marked.png'], { sha256: 'a'.repeat(64) })],
    ['not a PNG', openRequest(4, 'd', onePart(MARKED), paths['junk.png'])],
  ];
  for (const [label, request] of cases) {
    const reply = session.handle(request).reply;
    assert.equal(reply.id, request.id, label);
    assert.equal(errorCode(reply), 'bad_texture', label);
    assert.match(reply.ok ? '' : reply.error.message, /"t0"/, label);
  }
  assert.deepEqual(session.openDocuments(), []);
}));

test('open requests of the wrong shape are bad_request with their id', () => withTextures({ 'marked.png': MARKED_PNG }, (paths) => {
  const session = new Session();
  const good = (): Fields => openRequest(1, 'd', onePart(MARKED), paths['marked.png']);
  const change = (edit: (request: Fields) => void): Fields => {
    const request = good();
    edit(request);
    return request;
  };
  const cases: [string, Fields][] = [
    ['no doc', change((r) => { delete r.doc; })],
    ['empty doc', change((r) => { r.doc = ''; })],
    ['doc a number', change((r) => { r.doc = 5; })],
    ['textures not a list', change((r) => { r.textures = { t0: paths['marked.png'] }; })],
    ['texture without a path', change((r) => { r.textures = [{ id: 't0' }]; })],
    ['texture without an id', change((r) => { r.textures = [{ path: paths['marked.png'] }]; })],
    ['texture sha256 not hex', change((r) => { r.textures = [{ id: 't0', path: paths['marked.png'], sha256: 'XYZ' }]; })],
    ['the same texture twice', change((r) => { r.textures = [{ id: 't0', path: paths['marked.png'] }, { id: 't0', path: paths['marked.png'] }]; })],
  ];
  for (const [label, request] of cases) {
    const reply = session.handle({ ...request, id: 42 }).reply;
    assert.equal(reply.id, 42, label);
    assert.equal(errorCode(reply), 'bad_request', label);
  }
  assert.equal(session.handle(good()).reply.ok, true);
}));

test('every reply survives a JSON round trip', () => withTextures({ 'marked.png': MARKED_PNG }, (paths) => {
  const session = new Session();
  const requests: unknown[] = [
    { id: 1, op: 'hello' }, { id: 2, op: 'nope' }, 42, openRequest(3, 'd', draggable(), paths['marked.png']),
    renderRequest(4, 'd', DRAG, [8, 8]), renderRequest(5, 'd', { pins: { x: 1 } }), { id: 6, op: 'close', doc: 'd' },
  ];
  for (const request of requests) {
    const { reply } = session.handle(request);
    assert.deepEqual(JSON.parse(JSON.stringify(reply)), reply);
  }
}));

// ---------------------------------------------------------------- reading lines

function decodeItems(items: ReturnType<LineReader['push']>): (string | null)[] {
  return items.map((item) => ('line' in item ? item.line : null));
}

test('the line reader splits on line ends across chunks and keeps a final unterminated line', () => {
  const bytes = (text: string): Uint8Array => new TextEncoder().encode(text);
  const reader = new LineReader(100);
  assert.deepEqual(decodeItems(reader.push(bytes('{"a":1}\n{"b"'))), ['{"a":1}']);
  assert.deepEqual(decodeItems(reader.push(bytes(':"二'))), []);
  const split = bytes('字"}\r\n\nlast');
  assert.deepEqual(decodeItems(reader.push(split.subarray(0, 1))), []); // inside a UTF-8 sequence
  assert.deepEqual(decodeItems(reader.push(split.subarray(1))), ['{"b":"二字"}\r', '']);
  assert.deepEqual(decodeItems(reader.end()), ['last']);
  assert.deepEqual(decodeItems(new LineReader(100).end()), []);
});

test('a line longer than the limit is refused once and the reader recovers at the next line end', () => {
  const bytes = (text: string): Uint8Array => new TextEncoder().encode(text);
  const reader = new LineReader(10);
  assert.deepEqual(decodeItems(reader.push(bytes('0123456789\n'))), ['0123456789']); // exactly the limit
  assert.deepEqual(decodeItems(reader.push(bytes('0123456789A'))), [null]); // refused as soon as it is too long
  assert.deepEqual(decodeItems(reader.push(bytes('BCDEFGHIJKLMNOP'))), []);
  assert.deepEqual(decodeItems(reader.push(bytes('Q\nok\n'))), ['ok']);
  assert.deepEqual(decodeItems(reader.push(bytes('0123456789ABC\nnext'))), [null]);
  assert.deepEqual(decodeItems(reader.end()), ['next']);
  const refused = lineTooLong();
  assert.equal(refused.reply.id, null);
  assert.equal(errorCode(refused.reply), 'bad_request');
  assert.match(refused.reply.ok ? '' : refused.reply.error.message, /64 MiB/);
  assert.equal(LINE_LIMIT, 64 * 1024 * 1024);
});

// ---------------------------------------------------------------- the engine process

test('two fresh engines given the same requests in different orders answer each with the same bytes', { timeout: 60000 }, () => withTextures(
  { 'marked.png': MARKED_PNG, 'other.png': encodePng(hashedTexture(32, 32, 9)) },
  async (paths) => {
    const requests: Record<string, Fields> = {
      openA: openRequest(1, 'A', draggable(), paths['marked.png'], { sha256: sha256(MARKED_PNG) }),
      openB: openRequest(2, 'B', onePart(hashedTexture(32, 32, 9), { stage: { x: -4, y: -4, width: 40, height: 40 } }), paths['other.png']),
      restA: renderRequest(3, 'A'),
      dragA: renderRequest(4, 'A', DRAG),
      mlsA: renderRequest(5, 'A', { pins: { drag: { x: 12, y: 18 } }, root: { x: 1.5, y: -2, rotation: 0.2, scale: 0.9 } }, [64, 64], 'mls'),
      turnB: renderRequest(6, 'B', { root: { x: 0, y: 0, rotation: -0.4, scale: 1.25 } }, [50, 30]),
      oddA: renderRequest(7, 'A', DRAG, [33, 17]),
      badA: renderRequest(8, 'A', { pins: { nobody: { x: 1, y: 1 } } }),
    };
    const run = async (order: string[]): Promise<Record<string, string>> => {
      const engine = startEngine();
      try {
        for (const name of order) engine.send(requests[name]);
        const digests: Record<string, string> = {};
        for (const name of order) {
          const { reply, frame } = await engine.next();
          assert.equal(reply.id, requests[name].id, name);
          if (name === 'badA') {
            assert.equal(errorCode(reply), 'bad_pose');
            assert.equal(frame, undefined);
          } else {
            assert.equal(reply.ok, true, `${name}: ${JSON.stringify(reply)}`);
          }
          digests[name] = sha256(new TextEncoder().encode(JSON.stringify(reply))) + (frame ? ':' + sha256(frame) : '');
        }
        assert.equal(engine.pending(), 0, 'nothing after the last frame');
        assert.equal(await engine.finish(), 0);
        return digests;
      } finally {
        engine.kill();
      }
    };
    const first = await run(['openA', 'openB', 'restA', 'dragA', 'mlsA', 'turnB', 'oddA', 'badA']);
    const second = await run(['openB', 'openA', 'oddA', 'badA', 'turnB', 'mlsA', 'restA', 'dragA']);
    assert.deepEqual(second, first);
    for (const name of ['restA', 'dragA', 'mlsA', 'turnB', 'oddA']) assert.match(first[name], /:[0-9a-f]{64}$/, name);
    const direct = renderFrame(openDocument(draggable(), new Map([['t0', MARKED]])), 64, 64, DRAG, 'arap');
    assert.equal(first.dragA.split(':')[1], sha256(direct));
  },
));

test('the engine keeps frames whole and in order while its reader is slow', { timeout: 60000 }, () => withTextures({ 'marked.png': MARKED_PNG }, async (paths) => {
  const engine = startEngine();
  try {
    engine.send(openRequest(1, 'A', draggable(), paths['marked.png']));
    const poses = [0, 1, 2, 3, 4, 5].map((k) => ({ pins: { drag: { x: 15 + k, y: 15 - k } } }));
    poses.forEach((pose, k) => engine.send(renderRequest(10 + k, 'A', pose, [640, 480])));
    engine.child.stdout.pause();
    await new Promise((resolve) => setTimeout(resolve, 500));
    engine.child.stdout.resume();
    assert.equal((await engine.next()).reply.ok, true);
    const open = openDocument(draggable(), new Map([['t0', MARKED]]));
    for (let k = 0; k < poses.length; k++) {
      const { reply, frame } = await engine.next();
      assert.equal(reply.id, 10 + k);
      assert.ok(frame);
      assert.equal(sha256(frame), sha256(renderFrame(open, 640, 480, poses[k], 'arap')), `frame ${k}`);
    }
    assert.equal(await engine.finish(), 0);
  } finally {
    engine.kill();
  }
}));

test('stdin closing while frames wait to be written: every queued answer comes whole, then the engine exits', { timeout: 60000 }, () => withTextures({ 'marked.png': MARKED_PNG }, async (paths) => {
  // The reader stops reading, so stdout fills and the engine holds back the rest; then stdin closes.
  // Nothing may hang, and the output must be reply line, whole frame, reply line, ... to the end: never
  // a frame cut short with a reply line after it.
  const engine = startEngine();
  try {
    const exited = new Promise<number | null>((resolve) => engine.child.on('exit', (code) => resolve(code)));
    engine.child.stdout.pause();
    engine.send(openRequest(1, 'A', draggable(), paths['marked.png']));
    const poses = [0, 1, 2, 3, 4, 5].map((k) => ({ pins: { drag: { x: 15 + k, y: 15 - k } } }));
    poses.forEach((pose, k) => engine.send(renderRequest(10 + k, 'A', pose, [640, 480])));
    engine.child.stdin.end();
    await new Promise((resolve) => setTimeout(resolve, 500));
    assert.equal(engine.child.exitCode, null, 'the engine waits for its answers to be read');
    engine.child.stdout.resume();
    assert.deepEqual((await engine.next()).reply.id, 1);
    for (let k = 0; k < poses.length; k++) {
      const { reply, frame } = await engine.next();
      assert.equal(reply.id, 10 + k);
      assert.equal(frame?.length, 640 * 480 * 4, `frame ${k}`);
    }
    assert.equal(await exited, 0);
    assert.equal(engine.pending(), 0, 'nothing after the last frame');
  } finally {
    engine.kill();
  }
}));

test('a large request line is read whole; one over 64 MiB is refused and the next line answered', { timeout: 60000 }, () => withTextures({ 'marked.png': MARKED_PNG }, async (paths) => {
  const engine = startEngine();
  try {
    // A stored mesh of 160801 vertices: a request line of several MB.
    const cells = 400;
    const vertices: number[] = [];
    const triangles: number[] = [];
    for (let j = 0; j <= cells; j++) for (let i = 0; i <= cells; i++) vertices.push((i * 32) / cells, (j * 32) / cells);
    for (let j = 0; j < cells; j++) for (let i = 0; i < cells; i++) {
      const a = j * (cells + 1) + i;
      triangles.push(a, a + 1, a + cells + 1, a + 1, a + cells + 2, a + cells + 1);
    }
    const big = onePart(MARKED, { meshes: [{ id: 'm', part: 'p0', vertices, uvs: vertices, triangles }] });
    const line = JSON.stringify(openRequest(1, 'big', big, paths['marked.png']));
    assert.ok(line.length > 4 * 1024 * 1024, String(line.length));
    engine.send(JSON.parse(line));
    const opened = await engine.next();
    assert.deepEqual(opened.reply, { id: 1, ok: true, result: { doc: 'big', meshes: 1, vertices: 160801, triangles: 320000, pins: 0 } });

    engine.child.stdin.write('{"id":2,"op":"hello","pad":"' + 'x'.repeat(LINE_LIMIT) + '"}\n');
    engine.send({ id: 3, op: 'hello' });
    const refused = await engine.next();
    assert.equal(refused.reply.id, null);
    assert.equal(errorCode(refused.reply), 'bad_request');
    assert.equal((await engine.next()).reply.id, 3);
    assert.equal(await engine.finish(), 0);
  } finally {
    engine.kill();
  }
}));
