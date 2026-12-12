import { after, test } from 'node:test';
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { mkdtempSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';

import { Session } from '../engine/protocol.ts';
import type { Outcome } from '../engine/protocol.ts';
import { PRESET_IDS } from '../engine/presets.ts';
import { encodePng, posesOf, startEngine, STRIP, swayPose, swayPuppet, twoChainPose, twoChainPuppet } from './helpers.ts';
import type { Fields } from './helpers.ts';

// Protocol 3: chains simulated over the frames of a clip, states kept with checkpoints, a frame asked
// for by its number with the poses that lead to it. The puppets and their motion are in helpers.ts:
// both still up to frame 5, swinging to frame 41, still after.

const FOLDER = mkdtempSync(join(tmpdir(), 'puppet-sim-'));
const HAIR = join(FOLDER, 'hair.png');
writeFileSync(HAIR, encodePng(STRIP));
after(() => rmSync(FOLDER, { recursive: true, force: true }));

type Reply = Outcome['reply'];
type Pose = (frame: number) => Fields;

const FPS = 30;
const SWAY_SIZE: [number, number] = [64, 96];
const TWO_SIZE: [number, number] = [96, 96];

// Recorded from this implementation: frame 90 of swayPuppet with each preset, from the swing that
// ended at frame 41 (a change to the arithmetic of the physics or of the drawing shows up here). ahoge
// and inertia have come to rest by then, so both are the frame of the pose without sim.
const FRAME_90: Record<string, string> = {
  breeze: 'c65579c2fd7755600e633d602c901edbb33fc9f153fe5b231655de8912ba4295',
  gale: 'a8c66b1645f1cf100cc27783001289349c5c116a3b93b46ca79fa5a2692d1b6b',
  long_hair: '99b770c200f1413d0bca3b9b349aee4dac10ed7d8909986d22d20d63642b8a41',
  ahoge: '29dc8716b5dd56b720b89da7507a6a4da2f68edd3648717acdcb6741f0e0a79e',
  skirt: '38b9e73f9cfaafb46dbd412d3a0f5da8e41238c8774c64b95c3629da8bfbb99c',
  breath: 'ea1f2522f29dedadc747ac8016f683efa9a3e99e1df5cdaa639d5f04691a69c0',
  inertia: '29dc8716b5dd56b720b89da7507a6a4da2f68edd3648717acdcb6741f0e0a79e',
};

function sha256(bytes: Uint8Array): string {
  return createHash('sha256').update(bytes).digest('hex');
}

function openRequest(doc: string, document: Fields): Fields {
  return { id: `open ${doc}`, op: 'open', doc, document, textures: [{ id: 'hair', path: HAIR }] };
}

function opened(document: Fields, doc = 'd', session = new Session()): Session {
  const reply = session.handle(openRequest(doc, document)).reply;
  assert.equal(reply.ok, true, JSON.stringify(reply));
  return session;
}

function simOf(key: string, frame: number, from: number, pose: Pose = swayPose, extra: Fields = {}): Fields {
  return { key, fps: FPS, frame, from, poses: posesOf(pose, from, frame), ...extra };
}

function renderRequest(sim: Fields, size: [number, number] = SWAY_SIZE, doc = 'd', deform = 'arap'): Fields {
  return { id: 'r', op: 'render', doc, width: size[0], height: size[1], sim, deform };
}

function frameOf(outcome: Outcome, label = ''): Uint8Array {
  assert.equal(outcome.reply.ok, true, `${label} ${JSON.stringify(outcome.reply)}`);
  assert.ok(outcome.frame instanceof Uint8Array, label);
  return outcome.frame;
}

function render(session: Session, sim: Fields, size: [number, number] = SWAY_SIZE, doc = 'd', deform = 'arap'): Uint8Array {
  return frameOf(session.handle(renderRequest(sim, size, doc, deform)), `frame ${sim.frame as number} from ${sim.from as number}`);
}

function renderPose(session: Session, pose: unknown, size: [number, number] = SWAY_SIZE, doc = 'd', deform = 'arap'): Uint8Array {
  return frameOf(session.handle({ id: 'p', op: 'render', doc, width: size[0], height: size[1], pose, deform }));
}

function result(reply: Reply): Fields {
  assert.equal(reply.ok, true, JSON.stringify(reply));
  return (reply as { result: Fields }).result;
}

function step(session: Session, sim: Fields, doc = 'd'): Fields {
  const outcome = session.handle({ id: 's', op: 'step', doc, sim });
  assert.equal(outcome.frame, undefined);
  return result(outcome.reply);
}

function simulate(session: Session, sim: Fields, doc = 'd'): { from: number; frame: number; nodes: Record<string, number[]> } {
  const outcome = session.handle({ id: 'm', op: 'simulate', doc, sim });
  assert.equal(outcome.frame, undefined);
  return result(outcome.reply) as { from: number; frame: number; nodes: Record<string, number[]> };
}

// Steps from frame `from` to `to` in requests of at most 4096 poses.
function stepTo(session: Session, key: string, from: number, to: number, pose: Pose, fps = FPS): void {
  for (let first = from; first <= to; first += 4096) {
    const last = Math.min(to, first + 4095);
    assert.deepEqual(step(session, { ...simOf(key, last, first, pose), fps }), { frame: last });
  }
}

function errorOf(reply: Reply): { code: string; message: string; from?: number } {
  assert.equal(reply.ok, false, JSON.stringify(reply));
  const error = (reply as { error: { code: string; message: string; from?: number } }).error;
  assert.ok(typeof error.message === 'string' && error.message.length > 0);
  return error;
}

// The request answered with need_poses naming `from`, and no frame.
function needs(session: Session, request: Fields, from: number, label = ''): void {
  const outcome = session.handle(request);
  assert.equal(outcome.frame, undefined, label);
  const error = errorOf(outcome.reply);
  assert.deepEqual([error.code, error.from], ['need_poses', from], `${label}: ${error.message}`);
  assert.deepEqual(Object.keys(error), ['code', 'message', 'from'], label);
  assert.equal(outcome.reply.id, request.id, label);
}

// The pose with the simulated pins put where simulate says they are drawn at index k.
function baked(pose: Fields, nodes: Record<string, number[]>, k: number): Fields {
  const pins = { ...(pose.pins as Record<string, Fields> | undefined) };
  for (const [id, path] of Object.entries(nodes)) pins[id] = { ...pins[id], x: path[2 * k], y: path[2 * k + 1] };
  return { ...pose, pins };
}

// ---------------------------------------------------------------- S1: the same frame however it is reached

// One preset's requests: frames 0..90 in order (each with from == frame after the first), frame 90
// directly from 0 on a document opened afresh, and on a third copy frame 200, then frame 90 again (the
// checkpoint at 90 answers it at once) and frame 89 (need_poses, then from the checkpoint at 60).
const AT = { direct: 93, back90: 96, asks89: 97, back89: 98 }; // indices in presetRequests

function presetRequests(preset: string): Fields[] {
  const document = swayPuppet({ preset });
  const requests: Fields[] = [openRequest(preset, document)];
  for (let n = 0; n <= 90; n++) requests.push({ ...renderRequest(simOf('clip', n, n), SWAY_SIZE, preset), id: `${preset} ${n}` });
  requests.push(openRequest(`${preset} direct`, document), { ...renderRequest(simOf('clip', 90, 0), SWAY_SIZE, `${preset} direct`), id: `${preset} direct` });
  requests.push(openRequest(`${preset} back`, document));
  requests.push({ ...renderRequest(simOf('clip', 200, 0), SWAY_SIZE, `${preset} back`), id: `${preset} 200` });
  requests.push({ ...renderRequest(simOf('clip', 90, 90), SWAY_SIZE, `${preset} back`), id: `${preset} back 90` });
  requests.push({ ...renderRequest(simOf('clip', 89, 89), SWAY_SIZE, `${preset} back`), id: `${preset} asks 89` });
  requests.push({ ...renderRequest(simOf('clip', 89, 61), SWAY_SIZE, `${preset} back`), id: `${preset} back 89` });
  return requests;
}

function digestOf(reply: unknown, frame: Uint8Array | undefined): string {
  return sha256(new TextEncoder().encode(JSON.stringify(reply))) + (frame ? ':' + sha256(frame) : '');
}

test('every preset: frame 90 played in order, asked directly, asked again after frame 200, and in another engine process is the same', { timeout: 120000 }, async () => {
  const digests: Record<string, string[]> = {};
  const frame90: Record<string, string> = {};
  for (const preset of PRESET_IDS) {
    const session = new Session();
    const answers = presetRequests(preset).map((request) => session.handle(request));
    const replies = answers.map((outcome) => outcome.reply);
    for (const [k, reply] of replies.entries()) {
      if (k !== AT.asks89) assert.equal(reply.ok, true, `${preset} request ${k}: ${JSON.stringify(reply)}`);
    }
    assert.deepEqual([errorOf(replies[AT.asks89]).code, errorOf(replies[AT.asks89]).from], ['need_poses', 61], preset);
    const shas = answers.map((outcome) => (outcome.frame ? sha256(outcome.frame) : ''));
    const inOrder = shas.slice(1, 92);
    assert.equal(shas[AT.direct], inOrder[90], `${preset}: frame 90 asked directly`);
    assert.equal(shas[AT.back90], inOrder[90], `${preset}: frame 90 after frame 200`);
    assert.equal(shas[AT.back89], inOrder[89], `${preset}: frame 89 after frame 200`);
    frame90[preset] = inOrder[90];
    digests[preset] = answers.map((outcome) => digestOf(outcome.reply, outcome.frame));
    // It sways: during the swing some frames differ from the pose drawn without sim.
    const plain = opened(swayPuppet({ preset }));
    const differing = [15, 25, 35].filter((n) => sha256(renderPose(plain, swayPose(n))) !== inOrder[n]);
    assert.ok(differing.length > 0, `${preset} does not sway`);
    if (preset === 'ahoge' || preset === 'inertia') assert.equal(inOrder[90], sha256(renderPose(plain, swayPose(90))), `${preset} at rest`);
  }
  assert.deepEqual(frame90, FRAME_90);

  const engine = startEngine();
  try {
    for (const preset of PRESET_IDS) {
      const requests = presetRequests(preset);
      for (const request of requests) engine.send(request);
      const answers = [];
      for (let k = 0; k < requests.length; k++) {
        const { reply, frame } = await engine.next();
        answers.push(digestOf(reply, frame));
      }
      assert.deepEqual(answers, digests[preset], `${preset} in another process`);
    }
    assert.equal(engine.pending(), 0);
    assert.equal(await engine.finish(), 0);
  } finally {
    engine.kill();
  }
});

// ---------------------------------------------------------------- held states and need_poses

test('need_poses names where the poses must start: nothing held, the running state, a checkpoint; resending from there draws the frame', () => {
  const doc = swayPuppet();
  const session = opened(doc);
  const fresh = (frame: number): Uint8Array => render(opened(doc), simOf('k', frame, 0));
  needs(session, renderRequest(simOf('k', 50, 50)), 0, 'nothing held');
  needs(session, renderRequest(simOf('k', 50, 1)), 0, 'nothing held, a long list');
  assert.deepEqual(render(session, simOf('k', 50, 0)), fresh(50)); // holds 0, 30 and the running 50
  needs(session, renderRequest(simOf('k', 60, 60)), 51, 'the running state at 50');
  assert.deepEqual(render(session, simOf('k', 60, 51)), fresh(60)); // holds 0, 30, 60
  needs(session, renderRequest(simOf('k', 45, 45)), 31, 'the checkpoint at 30');
  needs(session, renderRequest(simOf('k', 59, 59)), 31, 'the checkpoint at 30, frame 60 held but after');
  assert.deepEqual(render(session, simOf('k', 45, 31)), fresh(45)); // the running state is 45 now
  assert.deepEqual(render(session, simOf('k', 52, 40)), fresh(52), 'a held state inside the list (45) is used');
  assert.deepEqual(render(session, simOf('k', 30, 30)), fresh(30), 'a checkpoint at the frame itself');
  assert.deepEqual(render(session, simOf('k', 60, 60)), fresh(60), 'the checkpoint at 60');
  assert.deepEqual(render(session, simOf('k', 61, 61)), fresh(61), 'the running state is 60 now');
  needs(session, renderRequest(simOf('other', 61, 61)), 0, 'another key');
  needs(session, renderRequest({ ...simOf('k', 61, 61), fps: 25 }), 0, 'another fps');
  needs(session, { id: 'st', op: 'step', doc: 'd', sim: simOf('k', 100, 99) }, 62, 'step');
  // simulate reports every frame of its list, so it needs a held state at from - 1 or from.
  needs(session, { id: 'sm', op: 'simulate', doc: 'd', sim: simOf('k', 70, 50) }, 31, 'simulate');
  assert.equal(simulate(session, simOf('k', 70, 31)).nodes.n1.length, 2 * 40);
  assert.deepEqual(Object.keys(simulate(session, simOf('k', 72, 70)).nodes), ['n1', 'n2', 'n3'], 'from the running state at 70');
  assert.deepEqual(Object.keys(simulate(session, simOf('k', 62, 60)).nodes), ['n1', 'n2', 'n3'], 'from the checkpoint at 60');
});

test('playing frame after frame takes one request each', () => {
  const doc = swayPuppet({ preset: 'long_hair' });
  const session = opened(doc);
  const direct = opened(doc);
  render(session, simOf('k', 0, 0));
  for (let n = 1; n <= 45; n++) {
    const frame = render(session, simOf('k', n, n));
    if (n % 15 === 0) assert.deepEqual(frame, render(direct, simOf(`k${n}`, n, 0)), `frame ${n}`);
  }
});

// ---------------------------------------------------------------- S2: asleep is no sway, off is no sway

test('a chain asleep on its targets draws exactly what its pose draws without sim, and simulate gives the pose\'s positions', () => {
  // swayPuppet rests turned and scaled, so a node's target is not its pose and must not be turned back.
  const cases: [string, Fields, Pose, [number, number], number, Record<string, [number, number]>][] = [
    ['inertia', swayPuppet({ preset: 'inertia' }), swayPose, SWAY_SIZE, 200, { n1: [32, 31], n2: [32, 46], n3: [32, 61] }],
    ['skirt and ahoge', twoChainPuppet(), twoChainPose, TWO_SIZE, 400, { lb: [20, 36], lc: [20, 56], rb: [70, 31], rc: [70, 46], rd: [70, 61] }],
  ];
  for (const [label, doc, pose, size, frame, rest] of cases) {
    const session = opened(doc);
    const plain = opened(doc);
    stepTo(session, 'k', 0, frame - 1, pose);
    assert.deepEqual(render(session, simOf('k', frame, frame, pose), size), renderPose(plain, pose(frame), size), label);
    assert.deepEqual(render(session, simOf('k', frame, frame, pose), size, 'd', 'mls'), renderPose(plain, pose(frame), size, 'd', 'mls'), `${label} mls`);
    const { nodes } = simulate(session, simOf('k', frame + 1, frame, pose));
    for (const [id, [x, y]] of Object.entries(rest)) assert.deepEqual(nodes[id], [x, y, x, y], `${label} ${id}`);
    assert.notDeepEqual(render(opened(doc), simOf('k', 20, 0, pose), size), renderPose(plain, pose(20), size), `${label} sways at frame 20`);
  }
});

test('with every chain off a clip draws its poses; with one off only the other sways', () => {
  const doc = twoChainPuppet();
  const session = opened(doc);
  const plain = opened(doc);
  const off = { off: ['front', 'back'] };
  for (let n = 0; n <= 60; n++) {
    assert.deepEqual(render(session, simOf('all off', n, n, twoChainPose, off), TWO_SIZE), renderPose(plain, twoChainPose(n), TWO_SIZE), `frame ${n}`);
  }
  const swaying = render(opened(doc), simOf('k', 20, 0, twoChainPose), TWO_SIZE);
  const frontOnly = render(opened(doc), simOf('k', 20, 0, twoChainPose, { off: ['back'] }), TWO_SIZE);
  assert.notDeepEqual(frontOnly, swaying);
  assert.notDeepEqual(frontOnly, renderPose(plain, twoChainPose(20), TWO_SIZE));
  const { nodes } = simulate(opened(doc), simOf('k', 20, 0, twoChainPose, { off: ['back'] }));
  assert.deepEqual(Object.keys(nodes), ['lb', 'lc']);
});

test('a chain on a hidden part is not simulated; off may name it and a bones chain', () => {
  const doc = twoChainPuppet();
  (doc.parts as Fields[])[1].visible = false;
  (doc.chains as Fields[]).push({ id: 'arm', kind: 'bones', nodes: [] });
  const session = opened(doc);
  assert.deepEqual(Object.keys(simulate(session, simOf('k', 20, 0, twoChainPose)).nodes), ['lb', 'lc']);
  assert.deepEqual(Object.keys(simulate(session, simOf('j', 20, 0, twoChainPose, { off: ['back', 'arm'] })).nodes), ['lb', 'lc']);
});

// ---------------------------------------------------------------- simulate, step

test('simulate gives the drawn positions: the pose built from them draws without sim what sim draws', () => {
  const cases: [string, Fields, Pose, [number, number]][] = [
    ['skirt', swayPuppet({ preset: 'skirt' }), swayPose, SWAY_SIZE],
    ['two chains', twoChainPuppet(), twoChainPose, TWO_SIZE],
  ];
  for (const [label, doc, pose, size] of cases) {
    const session = opened(doc);
    const plain = opened(doc);
    const whole = simulate(session, simOf('k', 90, 0, pose));
    assert.deepEqual([whole.from, whole.frame], [0, 90]);
    for (const path of Object.values(whole.nodes)) assert.equal(path.length, 2 * 91);
    for (const n of [0, 1, 37, 90]) {
      const built = baked(pose(n), whole.nodes, n);
      assert.deepEqual(renderPose(plain, built, size), render(opened(doc), simOf('k', n, 0, pose), size), `${label} frame ${n}`);
    }
    const n = 37;
    assert.deepEqual(renderPose(plain, baked(pose(n), whole.nodes, n), size, 'd', 'mls'), render(opened(doc), simOf('k', n, 0, pose), size, 'd', 'mls'), `${label} mls`);
    // In two pieces, and again from a checkpoint, the numbers are the same.
    const other = opened(doc);
    const first = simulate(other, simOf('k', 40, 0, pose));
    const second = simulate(other, simOf('k', 90, 41, pose));
    for (const id of Object.keys(whole.nodes)) assert.deepEqual([...first.nodes[id], ...second.nodes[id]], whole.nodes[id], `${label} ${id}`);
    const again = simulate(other, simOf('k', 50, 31, pose));
    for (const id of Object.keys(whole.nodes)) assert.deepEqual(again.nodes[id], whole.nodes[id].slice(62, 102), `${label} ${id} again`);
  }
});

test('step in two pieces and then render gives the frame of one long render', () => {
  const doc = swayPuppet({ preset: 'gale' });
  const session = opened(doc);
  assert.deepEqual(step(session, simOf('k', 40, 0)), { frame: 40 });
  assert.deepEqual(step(session, simOf('k', 80, 41)), { frame: 80 });
  assert.deepEqual(render(session, simOf('k', 81, 81)), render(opened(doc), simOf('k', 81, 0)));
});

test('checkpoints are thinned past 2048 of them and answers stay right', { timeout: 120000 }, () => {
  // At 240 fps a frame is one substep; breeze never sleeps, so every frame is stepped. 2048 checkpoints
  // 30 frames apart reach frame 61,440: the 2049th halves them to every 60 frames.
  const fps = 240;
  const doc = swayPuppet({ preset: 'breeze' });
  const session = opened(doc);
  stepTo(session, 'k', 0, 62000, swayPose, fps);
  const at = (frame: number, from: number): Fields => ({ ...simOf('k', frame, from), fps });
  needs(session, renderRequest(at(1000, 1000)), 961, 'early: the checkpoint at 960, not 990');
  needs(session, renderRequest(at(61975, 61975)), 61921, 'late: the checkpoint at 61920, not 61950');
  const early = render(session, at(1000, 961));
  const late = render(session, at(61975, 61921));
  assert.deepEqual(early, render(opened(doc), at(1000, 0)));
  const fresh = opened(doc);
  stepTo(fresh, 'k', 0, 61974, swayPose, fps);
  assert.deepEqual(late, render(fresh, at(61975, 61975)));
  assert.notDeepEqual(late, renderPose(fresh, swayPose(61975)), 'still swaying');
});

test('a document keeps four simulations, the least recently used dropped first; close, open and a dropped document drop them', () => {
  const session = opened(swayPuppet());
  for (const key of ['k1', 'k2', 'k3', 'k4']) render(session, simOf(key, 10, 0));
  render(session, simOf('k1', 11, 11)); // k2 is now the least recently used
  render(session, simOf('k5', 10, 0));
  needs(session, renderRequest(simOf('k2', 11, 11)), 0, 'k2 dropped');
  for (const key of ['k3', 'k4', 'k5']) render(session, simOf(key, 11, 11));
  render(session, simOf('k1', 12, 12));
  render(session, { ...simOf('k1', 10, 0), fps: 25 }); // another fps is another simulation: k3 goes
  needs(session, renderRequest(simOf('k3', 12, 12)), 0, 'k3 dropped');
  render(session, simOf('k1', 13, 13));

  assert.equal(result(session.handle({ id: 'c', op: 'close', doc: 'd' }).reply).closed, true);
  opened(swayPuppet(), 'd', session);
  needs(session, renderRequest(simOf('k1', 14, 14)), 0, 'closed');
  render(session, simOf('k1', 10, 0));
  opened(swayPuppet(), 'd', session); // opened again: a document may have changed under its name
  needs(session, renderRequest(simOf('k1', 11, 11)), 0, 'opened again');

  const small = opened(swayPuppet(), 'a', new Session(1));
  const kept = (): string[] => [...(small as unknown as { simulations: Map<string, unknown> }).simulations.keys()];
  render(small, simOf('k', 10, 0), SWAY_SIZE, 'a');
  assert.deepEqual(kept(), ['a']);
  opened(swayPuppet(), 'b', small); // 'a' is dropped, and its simulations with it
  assert.deepEqual(kept(), []);
  opened(swayPuppet(), 'a', small);
  needs(small, renderRequest(simOf('k', 11, 11), SWAY_SIZE, 'a'), 0, 'a dropped document');
});

// ---------------------------------------------------------------- requests of the wrong shape

test('sim requests of the wrong shape are refused, each with its code, drawing and storing nothing', () => {
  const session = opened(swayPuppet());
  const good = simOf('k', 3, 0);
  const withSim = (change: Fields): Fields => renderRequest({ ...good, ...change });
  const poses = (count: number): Fields[] => posesOf(swayPose, 0, count - 1);
  const cases: [string, Fields, string, RegExp?][] = [
    ['pose and sim', { ...renderRequest(good), pose: {} }, 'bad_request', /pose.*sim/],
    ['sim a list', renderRequest([] as unknown as Fields), 'bad_request'],
    ['sim null', renderRequest(null as unknown as Fields), 'bad_request'],
    ['an unknown field', withSim({ speed: 2 }), 'bad_request', /"speed"/],
    ['no key', withSim({ key: undefined }), 'bad_request', /key/],
    ['an empty key', withSim({ key: '' }), 'bad_request', /key/],
    ['a key that is a number', withSim({ key: 5 }), 'bad_request', /key/],
    ['fps 0', withSim({ fps: 0 }), 'bad_request', /fps/],
    ['fps 0.5', withSim({ fps: 0.5 }), 'bad_request', /fps/],
    ['fps 241', withSim({ fps: 241 }), 'bad_request', /fps/],
    ['fps Infinity', withSim({ fps: Infinity }), 'bad_request', /fps/],
    ['fps NaN', withSim({ fps: NaN }), 'bad_request', /fps/],
    ['fps text', withSim({ fps: '30' }), 'bad_request', /fps/],
    ['frame -1', withSim({ frame: -1, from: 0, poses: [] }), 'bad_request', /frame/],
    ['frame 1.5', withSim({ frame: 1.5 }), 'bad_request', /frame/],
    ['frame past 100,000,000', withSim({ frame: 100000001, from: 100000001, poses: poses(1) }), 'bad_request', /frame/],
    ['frame text', withSim({ frame: '3' }), 'bad_request', /frame/],
    ['from after frame', withSim({ from: 4, poses: [] }), 'bad_request', /from/],
    ['from -1', withSim({ from: -1, poses: poses(5) }), 'bad_request', /from/],
    ['from 0.5', withSim({ from: 0.5 }), 'bad_request', /from/],
    ['no from', withSim({ from: undefined }), 'bad_request', /from/],
    ['poses not a list', withSim({ poses: { 0: {} } }), 'bad_request', /poses/],
    ['one pose too few', withSim({ poses: poses(3) }), 'bad_request', /poses/],
    ['one pose too many', withSim({ poses: poses(5) }), 'bad_request', /poses/],
    ['4097 poses', withSim({ frame: 4096, from: 0, poses: poses(4097) }), 'too_large', /4096/],
    ['4097 frames asked for with fewer poses', withSim({ frame: 4096, from: 0, poses: poses(2) }), 'too_large', /4096/],
    ['a pose of the wrong shape', withSim({ poses: [{}, {}, { pins: { elbow: { x: 1, y: 1 } } }, {}] }), 'bad_pose', /frame 2.*"elbow"/],
    ['a pose that is not an object', withSim({ poses: [{}, {}, {}, 7] }), 'bad_pose', /frame 3/],
    ['off not a list', withSim({ off: 'tail' }), 'bad_request', /off/],
    ['off naming an unknown chain', withSim({ off: ['tail', 'mane'] }), 'bad_request', /"mane"/],
    ['off naming a number', withSim({ off: [5] }), 'bad_request', /off/],
    ['a frame of width 0', { ...renderRequest(good), width: 0 }, 'too_large'],
    ['an unknown deform', { ...renderRequest(good), deform: 'linear' }, 'bad_request', /linear/],
    ['an unknown document', renderRequest(good, SWAY_SIZE, 'nope'), 'unknown_doc'],
    ['step without sim', { id: 's', op: 'step', doc: 'd' }, 'bad_request', /sim/],
    ['step with a bad sim', { id: 's', op: 'step', doc: 'd', sim: { ...good, fps: 0 } }, 'bad_request', /fps/],
    ['step of an unknown document', { id: 's', op: 'step', doc: 'nope', sim: good }, 'unknown_doc'],
    ['simulate without sim', { id: 'm', op: 'simulate', doc: 'd' }, 'bad_request', /sim/],
    ['simulate with 4097 poses', { id: 'm', op: 'simulate', doc: 'd', sim: { ...good, frame: 4096, poses: poses(4097) } }, 'too_large'],
    ['simulate of an unknown document', { id: 'm', op: 'simulate', doc: 'nope', sim: good }, 'unknown_doc'],
  ];
  for (const [label, request, code, message] of cases) {
    const outcome = session.handle({ ...request, id: label });
    assert.equal(outcome.frame, undefined, label);
    assert.equal(outcome.reply.id, label);
    const error = errorOf(outcome.reply);
    assert.equal(error.code, code, `${label}: ${error.message}`);
    if (message) assert.match(error.message, message, label);
    assert.deepEqual(Object.keys(error), ['code', 'message'], label);
  }
  needs(session, renderRequest(simOf('k', 3, 3)), 0, 'no failed request stored a state');
  assert.ok(render(session, good));
});

// ---------------------------------------------------------------- the reply

test('a render with sim and timings: true also reports sim_ms; a reply survives a JSON round trip', () => {
  const session = opened(swayPuppet());
  const plain = session.handle(renderRequest(simOf('k', 3, 0)));
  assert.deepEqual(plain.reply, { id: 'r', ok: true, result: { width: 64, height: 96, format: 'bgra8', bytes: 64 * 96 * 4 } });
  const timed = session.handle({ ...renderRequest(simOf('k', 4, 4)), timings: true });
  const { timings, ...rest } = result(timed.reply);
  assert.deepEqual(rest, { width: 64, height: 96, format: 'bgra8', bytes: 64 * 96 * 4 });
  assert.deepEqual(Object.keys(timings as object).sort(), ['bytes_ms', 'raster_ms', 'sim_ms', 'solve_ms']);
  for (const [stage, ms] of Object.entries(timings as object)) assert.ok(typeof ms === 'number' && Number.isFinite(ms) && ms >= 0, `${stage}: ${ms}`);
  assert.deepEqual(timed.frame, render(opened(swayPuppet()), simOf('k', 4, 0)));
  const asked = session.handle(renderRequest(simOf('k', 9, 9))).reply;
  assert.deepEqual(JSON.parse(JSON.stringify(asked)), asked);
  const simulated = session.handle({ id: 'm', op: 'simulate', doc: 'd', sim: simOf('k', 6, 5) }).reply;
  assert.deepEqual(JSON.parse(JSON.stringify(simulated)), simulated);
});
