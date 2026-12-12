import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';

import { cos, sin } from '../engine/det.ts';
import { copyState, initial, step } from '../engine/physics.ts';
import type { ChainSpec, ChainState } from '../engine/physics.ts';
import { MAX_CHAIN_NODES, PRESET_IDS, PRESETS, driven, resolveParams } from '../engine/presets.ts';

// Canvas pixels, y down. Targets are 2 numbers per node, node 0 the root. Expected shape targets are
// computed here as x_{i-1} + (T_i - T_{i-1}), in another order than the engine's, and breath with
// Math.sin, so they are compared with a tolerance.

const FPS = [24, 30, 60];

// Exact unit directions (Pythagorean triples), mostly downwards so a sideways move swings a chain.
const DOWNWARDS: Array<[number, number]> = [[0.6, 0.8], [0.28, 0.96], [0, 1], [-0.352, 0.936], [-0.6, 0.8], [0.352, 0.936]];

function chainTargets(lengths: number[], root: [number, number] = [400, 120], directions = DOWNWARDS): Float64Array {
  const out = new Float64Array(2 * (lengths.length + 1));
  out[0] = root[0];
  out[1] = root[1];
  for (let j = 0; j < lengths.length; j++) {
    const [dx, dy] = directions[j % directions.length];
    out[2 * j + 2] = out[2 * j] + lengths[j] * dx;
    out[2 * j + 3] = out[2 * j + 1] + lengths[j] * dy;
  }
  return out;
}

// Zigzag chains of six nodes with 5 px, 300 px and mixed segments, of two nodes, twelve nodes and 64
// nodes; and four chains of the most nodes supported, 1500 px long: straight down, straight to the
// side, zigzag, and curved (its direction turning evenly by 120 degrees from root to tip).
const AT_CAP = new Array(MAX_CHAIN_NODES - 1).fill(1500 / (MAX_CHAIN_NODES - 1));
const CURVE: Array<[number, number]> = AT_CAP.map((_, j) => {
  const angle = Math.PI / 6 + ((2 * Math.PI) / 3) * (j / (AT_CAP.length - 1));
  return [Math.cos(angle), Math.sin(angle)];
});
const CHAINS: Record<string, Float64Array> = {
  small: chainTargets([5, 5, 5, 5, 5]),
  large: chainTargets([300, 300, 300, 300, 300]),
  mixed: chainTargets([5, 300, 40, 120, 12]),
  two: chainTargets([80]),
  twelve: chainTargets(new Array(11).fill(136)),
  long: chainTargets(new Array(63).fill(4)),
  down: chainTargets(AT_CAP, [400, 120], [[0, 1]]),
  sideways: chainTargets(AT_CAP, [400, 120], [[1, 0]]),
  zigzag: chainTargets(AT_CAP),
  curved: chainTargets(AT_CAP, [400, 120], CURVE),
};

// The supported chains (at most MAX_CHAIN_NODES nodes): settle_s, the bounce rules and the frame-rate
// paths are promised for them. Each node follows its parent with its own spring, so a chain's settle
// time and its number of swings grow with its number of nodes.
const SUPPORTED = ['small', 'large', 'mixed', 'two', 'down', 'sideways', 'zigzag', 'curved'];
const AT_THE_CAP = ['down', 'sideways', 'zigzag', 'curved'];
// The twelve-node zigzag is above the cap; it is kept in the settle, bounce and frame-rate tests,
// which it still passes. A 64-node chain is only required to stay bounded and deterministic, to keep
// the turn limit and to give the same path at 24, 30 and 60 fps.
const SETTLING = [...SUPPORTED, 'twelve'];

// The way the tests move a chain: across the chain that points to the side, along +x for the others
// (a chain pointing along the move would just slide).
function across(name: string): [number, number] {
  return name === 'sideways' ? [0, 1] : [1, 0];
}

function restLength(targets: Float64Array): number {
  let total = 0;
  for (let i = 2; i < targets.length; i += 2) total += Math.hypot(targets[i] - targets[i - 2], targets[i + 1] - targets[i - 1]);
  return total;
}

function shift(targets: Float64Array, dx: number, dy: number): Float64Array {
  return targets.map((value, i) => value + (i % 2 === 0 ? dx : dy));
}

function spec(id: string, targets: Float64Array, seed = 7): ChainSpec {
  return { nodes: targets.length / 2, params: PRESETS[id], seed };
}

type Motion = (frame: number) => Float64Array;

// Runs frames 1..frames, calling visit with every state from frame 0 on.
function runEach(chain: ChainSpec, motion: Motion, fps: number, frames: number, visit: (state: ChainState, targets: Float64Array) => void): ChainState {
  let targets = motion(0);
  let state = initial(chain, targets);
  visit(state, targets);
  for (let frame = 1; frame <= frames; frame++) {
    targets = motion(frame);
    state = step(chain, state, targets, fps);
    visit(state, targets);
  }
  return state;
}

function run(chain: ChainSpec, motion: Motion, fps: number, frames: number): ChainState[] {
  const states: ChainState[] = [];
  runEach(chain, motion, fps, frames, (state) => states.push(state));
  return states;
}

function bytes(values: Float64Array): Buffer {
  return Buffer.from(values.buffer, values.byteOffset, values.byteLength);
}

function assertSameState(actual: ChainState, expected: ChainState, what: string): void {
  assert.equal(actual.frame, expected.frame, what);
  assert.equal(actual.asleep, expected.asleep, what);
  assert.ok(bytes(actual.x).equals(bytes(expected.x)), `${what}: x differs`);
  assert.ok(bytes(actual.v).equals(bytes(expected.v)), `${what}: v differs`);
  assert.ok(bytes(actual.target).equals(bytes(expected.target)), `${what}: target differs`);
}

function tip(state: ChainState): [number, number] {
  const n = state.x.length;
  return [state.x[n - 2], state.x[n - 1]];
}

function maxNodeDistance(a: ChainState, b: ChainState): number {
  let worst = 0;
  for (let i = 0; i < a.x.length; i += 2) worst = Math.max(worst, Math.hypot(a.x[i] - b.x[i], a.x[i + 1] - b.x[i + 1]));
  return worst;
}

// The frame's targets with breath at the frame's time.
function breathed(chain: ChainSpec, state: ChainState, targets: Float64Array, fps: number): Float64Array {
  const n = chain.nodes;
  const T = Float64Array.from(targets);
  const { period_s, amplitude } = chain.params.breath;
  const L = restLength(targets);
  if (period_s > 0 && amplitude > 0) {
    const ux = T[2 * n - 2] - T[0];
    const uy = T[2 * n - 1] - T[1];
    const length = Math.hypot(ux, uy);
    if (length >= 1e-9) {
      const offset = amplitude * L * Math.sin((2 * Math.PI * state.frame) / fps / period_s);
      for (let i = 1; i < n; i++) {
        T[2 * i] += (offset * i) / (n - 1) * (ux / length);
        T[2 * i + 1] += (offset * i) / (n - 1) * (uy / length);
      }
    }
  }
  return T;
}

// The model's shape targets for a state: G_i = x_{i-1} + (T_i - T_{i-1}), T the breathed targets.
function shapeTargets(chain: ChainSpec, state: ChainState, targets: Float64Array, fps: number): Float64Array {
  const n = chain.nodes;
  const T = breathed(chain, state, targets, fps);
  const G = new Float64Array(2 * n);
  G[0] = T[0];
  G[1] = T[1];
  for (let i = 1; i < n; i++) {
    G[2 * i] = state.x[2 * i - 2] + (T[2 * i] - T[2 * i - 2]);
    G[2 * i + 1] = state.x[2 * i - 1] + (T[2 * i + 1] - T[2 * i - 1]);
  }
  return G;
}

// Every number finite, node 0 on its target, and every node within 3 L of its shape target.
function assertBounded(chain: ChainSpec, state: ChainState, targets: Float64Array, fps: number, what: string): void {
  for (const values of [state.x, state.v, state.target]) {
    for (let i = 0; i < values.length; i++) assert.ok(Number.isFinite(values[i]), `${what}: frame ${state.frame} has a number that is not finite`);
  }
  assert.equal(state.x[0], targets[0], `${what}: root x`);
  assert.equal(state.x[1], targets[1], `${what}: root y`);
  const L = restLength(targets);
  const G = shapeTargets(chain, state, targets, fps);
  for (let i = 1; i < chain.nodes; i++) {
    const distance = Math.hypot(state.x[2 * i] - G[2 * i], state.x[2 * i + 1] - G[2 * i + 1]);
    assert.ok(distance <= 3 * L * (1 + 1e-6) + 1e-9, `${what}: frame ${state.frame} node ${i} is ${distance} from its shape target, 3 L = ${3 * L}`);
  }
}

// No segment points more than 90 degrees away from its target segment: d . t >= -1e-9 |d| |t| for
// every segment whose target is at least 1e-9 long.
function assertTurnLimit(chain: ChainSpec, state: ChainState, targets: Float64Array, fps: number, what: string): void {
  const T = breathed(chain, state, targets, fps);
  for (let i = 1; i < chain.nodes; i++) {
    const tx = T[2 * i] - T[2 * i - 2];
    const ty = T[2 * i + 1] - T[2 * i - 1];
    const t = Math.hypot(tx, ty);
    if (t < 1e-9) continue;
    const dx = state.x[2 * i] - state.x[2 * i - 2];
    const dy = state.x[2 * i + 1] - state.x[2 * i - 1];
    const along = dx * tx + dy * ty;
    assert.ok(along >= -1e-9 * Math.hypot(dx, dy) * t, `${what}: frame ${state.frame} segment ${i} turned ${(Math.acos(Math.max(-1, along / (Math.hypot(dx, dy) * t))) * 180) / Math.PI} degrees`);
  }
}

// A motion that keeps every node moving: the root circles and the chain turns, with det.ts so the
// inputs are the same bits everywhere.
function dance(base: Float64Array, L: number, fps: number): Motion {
  return (frame) => {
    const t = frame / fps;
    const angle = 0.4 * sin(1.7 * t);
    const c = cos(angle);
    const s = sin(angle);
    const ox = 0.5 * L * sin(2.3 * t);
    const oy = 0.25 * L * cos(3.1 * t);
    const out = new Float64Array(base.length);
    for (let i = 0; i < base.length; i += 2) {
      const rx = base[i] - base[0];
      const ry = base[i + 1] - base[1];
      out[i] = base[0] + ox + c * rx - s * ry;
      out[i + 1] = base[1] + oy + s * rx + c * ry;
    }
    return out;
  };
}

// The settle motion: at rest until START, translate by L along +x over MOVE frames, then stop.
const START = 15;
const MOVE = 10;
const STOP = START + MOVE;

function moveBy(base: Float64Array, L: number, direction: [number, number] = [1, 0]): Motion {
  return (frame) => {
    const along = (L * Math.min(MOVE, Math.max(0, frame - START))) / MOVE;
    return shift(base, direction[0] * along, direction[1] * along);
  };
}

function still(targets: Float64Array): Motion {
  return () => Float64Array.from(targets);
}

function forEachCase(visit: (id: string, name: string, base: Float64Array, fps: number) => void, chains = Object.keys(CHAINS), rates = FPS): void {
  for (const id of PRESET_IDS) for (const name of chains) for (const fps of rates) visit(id, name, CHAINS[name], fps);
}

test('a run is deterministic, step leaves its input alone, and copyState then step equals step', () => {
  forEachCase((id, name, base, fps) => {
    const chain = spec(id, base);
    const motion = dance(base, restLength(base), fps);
    const first = run(chain, motion, fps, 300);
    const second = run(chain, motion, fps, 300);
    for (let frame = 0; frame <= 300; frame++) {
      assertSameState(second[frame], first[frame], `${id} ${name} ${fps} fps frame ${frame}`);
      assert.equal(first[frame].frame, frame);
    }
    for (const frame of [0, 1, 37, 150, 299]) {
      const before = copyState(first[frame]);
      const targets = motion(frame + 1);
      const next = step(chain, first[frame], targets, fps);
      assertSameState(first[frame], before, `${id} ${name} ${fps} fps: step mutated frame ${frame}`);
      assertSameState(next, first[frame + 1], `${id} ${name} ${fps} fps: step again at ${frame}`);
      assertSameState(step(chain, copyState(first[frame]), targets, fps), next, `${id} ${name} ${fps} fps: copy at ${frame}`);
      assert.equal(next.x[0], targets[0]);
      assert.equal(next.x[1], targets[1]);
    }
  });
});

test('restarting from a copied state at frame 150 gives the same frames 151..300', () => {
  forEachCase((id, name, base, fps) => {
    const chain = spec(id, base);
    const motion = dance(base, restLength(base), fps);
    const whole = run(chain, motion, fps, 300);
    let state = copyState(whole[150]);
    for (let frame = 151; frame <= 300; frame++) {
      state = step(chain, state, motion(frame), fps);
      assertSameState(state, whole[frame], `${id} ${name} ${fps} fps frame ${frame}`);
    }
  });
});

test('still targets for 10,000 frames stay bounded and finite', () => {
  forEachCase((id, name, base) => {
    const chain = spec(id, base);
    runEach(chain, still(base), 30, 10000, (state, targets) => assertBounded(chain, state, targets, 30, `${id} ${name}`));
  }, Object.keys(CHAINS), [30]);
});

test('a root that teleports by 10 L every frame stays bounded and finite', () => {
  forEachCase((id, name, base, fps) => {
    const chain = spec(id, base);
    const L = restLength(base);
    const jumps: Motion = (frame) => {
      const f = Math.min(frame, 100);
      return shift(base, 10 * L * f * (f % 2 === 0 ? 1 : -1), 10 * L * (f % 3));
    };
    runEach(chain, jumps, fps, 400, (state, targets) => assertBounded(chain, state, targets, fps, `${id} ${name} ${fps} fps`));
  });
});

// Params at the edges of their ranges, laid over gale.
const VIOLENT_PARAMS = [
  { stretch: 1, wind: { strength: 50, gust: 1, frequency: 20 } },
  { stretch: 0.5, gravity: 50, damping: 0.1 },
  { stretch: 1, gravity: -50, stiffness: 0, damping: 0.1 },
  { stretch: 0.25, stiffness: 5000, damping: 0.1, breath: { period_s: 0.5, amplitude: 0.5 } },
];

test('stretchy chains, gravity and strong wind stay within 3 L of their shape targets', () => {
  for (const params of VIOLENT_PARAMS) {
    for (const name of ['small', 'mixed', 'long']) {
      const base = CHAINS[name];
      const chain: ChainSpec = { nodes: base.length / 2, params: resolveParams('gale', params), seed: 3 };
      const L = restLength(base);
      const what = `${JSON.stringify(params)} ${name}`;
      let farthest = 0;
      runEach(chain, (frame) => (frame < 300 ? dance(base, L, 30)(frame) : still(base)(frame)), 30, 2000, (state, targets) => {
        assertBounded(chain, state, targets, 30, what);
        const G = shapeTargets(chain, state, targets, 30);
        for (let i = 2; i < G.length; i += 2) farthest = Math.max(farthest, Math.hypot(state.x[i] - G[i], state.x[i + 1] - G[i + 1]) / L);
      });
      assert.ok(farthest > 0.01, `${what}: never moved off its shape targets`);
    }
  }
});

test('under violent input no segment ends a frame turned more than 90 degrees from its target segment', () => {
  forEachCase((id, name, base, fps) => {
    const chain = spec(id, base);
    const L = restLength(base);
    const what = `${id} ${name} ${fps} fps`;
    // Teleports by 10 L every frame, then flings by L in one frame every fifth frame.
    const jumps: Motion = (frame) => shift(base, 10 * L * frame * (frame % 2 === 0 ? 1 : -1), 10 * L * (frame % 3));
    const flings: Motion = (frame) => shift(base, L * (Math.floor(frame / 5) % 2), L * (Math.floor(frame / 15) % 2));
    runEach(chain, jumps, fps, 100, (state, targets) => assertTurnLimit(chain, state, targets, fps, `${what} jumps`));
    runEach(chain, flings, fps, 200, (state, targets) => assertTurnLimit(chain, state, targets, fps, `${what} flings`));
  });
  for (const params of VIOLENT_PARAMS) {
    for (const name of ['small', 'mixed', 'long', 'zigzag', 'curved']) {
      const base = CHAINS[name];
      const chain: ChainSpec = { nodes: base.length / 2, params: resolveParams('gale', params), seed: 3 };
      const L = restLength(base);
      const flings: Motion = (frame) => shift(base, L * (Math.floor(frame / 5) % 2), 0);
      runEach(chain, flings, 30, 600, (state, targets) => assertTurnLimit(chain, state, targets, 30, `${JSON.stringify(params)} ${name}`));
    }
  }
});

test('degenerate chains: all on one point, a zero-length segment, L of 1e-12', () => {
  const point = new Float64Array(12).fill(250);
  const zero = chainTargets([30, 30, 0, 30, 30]);
  const tiny = chainTargets([2e-13, 2e-13, 2e-13, 2e-13, 2e-13]);
  for (const id of PRESET_IDS) {
    for (const fps of FPS) {
      // A chain of length 0 stays on its targets, asleep, wherever they go.
      const onPoint = spec(id, point);
      runEach(onPoint, (frame) => shift(point, frame * 3, -frame), fps, 50, (state, targets) => {
        assert.ok(state.asleep, `${id} point frame ${state.frame}`);
        assert.ok(bytes(state.x).equals(bytes(targets)), `${id} point frame ${state.frame}`);
        assert.ok(state.v.every((value) => value === 0));
      });
      for (const [name, base] of [['zero', zero], ['tiny', tiny]] as Array<[string, Float64Array]>) {
        const chain = spec(id, base);
        const L = restLength(base);
        const what = `${id} ${name} ${fps} fps`;
        runEach(chain, still(base), fps, 300, (state, targets) => assertBounded(chain, state, targets, fps, what));
        runEach(chain, moveBy(base, L), fps, 300, (state, targets) => assertBounded(chain, state, targets, fps, what));
        runEach(chain, (frame) => shift(base, 10 * L * Math.min(frame, 100) * (frame % 2 === 0 ? 1 : -1), 0), fps, 300,
          (state, targets) => assertBounded(chain, state, targets, fps, what));
        runEach(chain, dance(base, L, fps), fps, 300, (state, targets) => assertBounded(chain, state, targets, fps, what));
      }
    }
  }
});

test('after a move stops, presets without a drive sleep exactly on their targets within settle_s', () => {
  forEachCase((id, name, base, fps) => {
    if (driven(PRESETS[id])) return;
    const chain = spec(id, base);
    const L = restLength(base);
    const settled = STOP + Math.floor(PRESETS[id].settle_s * fps);
    const what = `${id} ${name} ${fps} fps`;
    const motion = moveBy(base, L, across(name));
    let state = run(chain, motion, fps, settled)[settled];
    const final = motion(settled);
    assert.ok(state.asleep, `${what}: awake ${PRESETS[id].settle_s} s after the stop`);
    assert.ok(bytes(state.x).equals(bytes(final)), `${what}: x is not exactly the targets`);
    assert.ok(state.v.every((value) => value === 0), `${what}: v is not zero`);
    const asleep = copyState(state);
    for (let frame = 1; frame <= 100; frame++) {
      state = step(chain, state, Float64Array.from(final), fps);
      assertSameState(state, { ...asleep, frame: asleep.frame + frame }, `${what}: step ${frame} after sleeping`);
    }
    // A target that moves wakes it.
    const nudged = Float64Array.from(final);
    nudged[nudged.length - 1] += 5;
    const woken = step(chain, state, nudged, fps);
    assert.equal(woken.asleep, false, `${what}: still asleep after a target moved`);
  }, SETTLING);
});

test('after a move stops, driven presets match a run that never moved within settle_s', () => {
  forEachCase((id, name, base, fps) => {
    if (!driven(PRESETS[id])) return;
    const chain = spec(id, base);
    const L = restLength(base);
    const settled = STOP + Math.floor(PRESETS[id].settle_s * fps);
    const motion = moveBy(base, L, across(name));
    const moved = run(chain, motion, fps, settled + 300);
    const never = run(chain, still(motion(settled)), fps, settled + 300);
    for (let frame = settled; frame <= settled + 300; frame++) {
      assert.ok(!moved[frame].asleep);
      const distance = maxNodeDistance(moved[frame], never[frame]);
      assert.ok(distance < 0.01, `${id} ${name} ${fps} fps: ${distance} px apart at frame ${frame} (${(frame - STOP) / fps} s after the stop)`);
    }
  }, SETTLING);
});

// Signed tip offsets along the move from a run that stood still (shifted by the same translation).
function tipOffsets(id: string, name: string, fps: number, frames: number): number[] {
  const base = CHAINS[name];
  const chain = spec(id, base);
  const L = restLength(base);
  const [ux, uy] = across(name);
  const motion = moveBy(base, L, across(name));
  const moved = run(chain, motion, fps, frames);
  const stood = run(chain, still(base), fps, frames);
  return moved.map((state, frame) => {
    const ox = tip(state)[0] - (tip(stood[frame])[0] + (motion(frame)[0] - base[0]));
    const oy = tip(state)[1] - (tip(stood[frame])[1] + (motion(frame)[1] - base[1]));
    return ux * ox + uy * oy;
  });
}

// Sign changes of the offsets, ignoring offsets within the dead band.
function crossings(offsets: number[], band: number): number {
  let sign = 0;
  let count = 0;
  for (const offset of offsets) {
    if (Math.abs(offset) <= band) continue;
    const now = offset > 0 ? 1 : -1;
    if (sign !== 0 && now !== sign) count++;
    sign = now;
  }
  return count;
}

test('it sways: the tip lags during the move, ahoge bounces, inertia does not', () => {
  forEachCase((id, name, base, fps) => {
    const L = restLength(base);
    const settled = STOP + Math.floor(PRESETS[id].settle_s * fps);
    const offsets = tipOffsets(id, name, fps, settled);
    const what = `${id} ${name} ${fps} fps`;
    if (id !== 'breath') {
      const lag = -Math.min(...offsets.slice(START + 1, STOP + 1));
      assert.ok(lag > 0.02 * L, `${what}: the tip lags by ${lag / L} L`);
    }
    if (!SETTLING.includes(name)) return;
    // A crossing counts once the tip is past the target on the other side by more than 0.1 % of L or
    // half a pixel, whichever is more (the 80 px two-node chain is the shortest held to this).
    const after = crossings(offsets.slice(STOP), Math.max(1e-3 * L, 0.5));
    if (id === 'ahoge') assert.ok(after >= 2, `${what}: ahoge crosses ${after} times`);
    if (id === 'inertia') assert.ok(after <= 1, `${what}: inertia crosses ${after} times`);
  });
});

test('breeze, gale and breath move still chains', () => {
  forEachCase((id, name, base, fps) => {
    if (!['breeze', 'gale', 'breath'].includes(id)) return;
    // The wind blows towards +x, along the sideways chain: it pulls that chain straight and moves
    // nothing (a test of its own below).
    if (id !== 'breath' && name === 'sideways') return;
    const L = restLength(base);
    const states = run(spec(id, base), still(base), fps, 300);
    const xs = states.map((state) => tip(state)[0]);
    const ys = states.map((state) => tip(state)[1]);
    const swing = Math.max(Math.max(...xs) - Math.min(...xs), Math.max(...ys) - Math.min(...ys));
    assert.ok(swing > 0.01 * L, `${id} ${name} ${fps} fps: the tip moves ${swing / L} L peak to peak`);
  });
});

test('wind along a straight chain pulls it straight and moves nothing', () => {
  for (const id of ['breeze', 'gale']) {
    for (const fps of FPS) {
      const base = CHAINS.sideways;
      const states = run(spec(id, base), still(base), fps, 300);
      for (const state of states.slice(1)) {
        assert.equal(state.asleep, false, `${id} ${fps} fps: a driven chain sleeps`);
        assert.ok(maxNodeDistance(state, states[0]) < 1e-6 * restLength(base), `${id} ${fps} fps frame ${state.frame} moved`);
      }
    }
  }
});

// A move by L across the chain from `from` seconds over `duration` seconds, in frames of `fps`.
function moveInSeconds(name: string, fps: number, from: number, duration: number): Motion {
  const base = CHAINS[name];
  const L = restLength(base);
  const [ux, uy] = across(name);
  return (frame) => {
    const along = L * Math.min(1, Math.max(0, frame / fps - from) / duration);
    return shift(base, ux * along, uy * along);
  };
}

test('24, 30 and 60 fps give nearly the same path for the same motion in seconds', () => {
  for (const id of PRESET_IDS) {
    for (const [name, base] of Object.entries(CHAINS)) {
      const chain = spec(id, base);
      const L = restLength(base);
      // At rest for 0.5 s, translate by L over the next 0.5 s, stop; sampled every 1/6 s up to 4 s.
      const paths = FPS.map((fps) => {
        const motion = moveInSeconds(name, fps, 0.5, 0.5);
        const states = run(chain, motion, fps, 4 * fps);
        return Array.from({ length: 25 }, (_, m) => tip(states[(m * fps) / 6]));
      });
      for (let m = 0; m < 25; m++) {
        for (let a = 0; a < paths.length; a++) {
          for (let b = a + 1; b < paths.length; b++) {
            const distance = Math.hypot(paths[a][m][0] - paths[b][m][0], paths[a][m][1] - paths[b][m][1]);
            assert.ok(distance < 0.15 * L, `${id} ${name}: ${FPS[a]} and ${FPS[b]} fps differ by ${distance / L} L at ${m / 6} s`);
          }
        }
      }
    }
  }
});

// At 24, 30 and 60 fps a substep is 1/240 s in all three, and the motion above turns on frames of all
// three, so the paths above differ only by rounding. At 25 fps a substep is 1/250 s. The same motion
// at 25 and 30 fps, turning at 0.4 s and 1 s (frames of both rates) or at 0.5 s and 1 s (between two
// frames at 25 fps), on every supported chain (straight ones and the one with a 5 px first segment
// included); compared every 1/5 s for 8 s, past the longest settle.
test('25 and 30 fps give nearly the same path for the same motion in seconds, on every supported chain', () => {
  for (const id of PRESET_IDS) {
    for (const name of SETTLING) {
      const base = CHAINS[name];
      const chain = spec(id, base);
      const L = restLength(base);
      for (const turn of [0.4, 0.5]) {
        const paths = [25, 30].map((fps) => run(chain, moveInSeconds(name, fps, turn, 1 - turn), fps, 8 * fps).map(tip));
        for (let m = 0; m <= 40; m++) {
          const a = paths[0][5 * m];
          const b = paths[1][6 * m];
          const distance = Math.hypot(a[0] - b[0], a[1] - b[1]);
          assert.ok(distance < 0.15 * L, `${id} ${name} turning at ${turn} s: 25 and 30 fps differ by ${distance / L} L at ${m / 5} s`);
        }
      }
    }
  }
});

// The same substep at both rates, but the move starts at 0.52 s, between frames of both, so the
// frames sample it differently; compared on every 30 fps frame for 8 s. Without the turn limit a
// straight 12-node chain differed by 0.6 to 0.7 L here (skirt, long_hair).
test('30 and 60 fps give nearly the same path for a move that starts between frames, on every supported chain', () => {
  for (const id of PRESET_IDS) {
    for (const name of SETTLING) {
      const base = CHAINS[name];
      const chain = spec(id, base);
      const L = restLength(base);
      const paths = [30, 60].map((fps) => run(chain, moveInSeconds(name, fps, 0.52, 0.5), fps, 8 * fps).map(tip));
      for (let m = 0; m <= 240; m++) {
        const a = paths[0][m];
        const b = paths[1][2 * m];
        const distance = Math.hypot(a[0] - b[0], a[1] - b[1]);
        assert.ok(distance < 0.15 * L, `${id} ${name}: 30 and 60 fps differ by ${distance / L} L at ${m / 30} s`);
      }
    }
  }
});

// Faster moves, at the cap. A move by L in 0.2 s that starts and stops on frames of both 25 and 30
// fps is the same move at both rates, so only the step size differs. A move that starts or stops
// between frames is a different move at each rate (by L in 0.1 s is 2.5 frames at 25 fps), and a
// zigzag or curved chain whips differently then: up to 1.3 L apart at 10 nodes, so nothing is
// promised for it (presets.ts).
test('a fast move both rates see alike gives nearly the same path at 25 and 30 fps, at the cap', () => {
  for (const id of PRESET_IDS) {
    for (const name of AT_THE_CAP) {
      const chain = spec(id, CHAINS[name]);
      const L = restLength(CHAINS[name]);
      for (const from of [0.4, 0.8]) {
        const paths = [25, 30].map((fps) => run(chain, moveInSeconds(name, fps, from, 0.2), fps, 8 * fps).map(tip));
        for (let m = 0; m <= 40; m++) {
          const a = paths[0][5 * m];
          const b = paths[1][6 * m];
          const distance = Math.hypot(a[0] - b[0], a[1] - b[1]);
          assert.ok(distance < 0.15 * L, `${id} ${name} from ${from} s: 25 and 30 fps differ by ${distance / L} L at ${m / 5} s`);
        }
      }
    }
  }
});

// 30 and 60 fps have the same substep (1/240 s), so a move that is straight between 30 fps frames
// is stepped alike at both, however fast, but for rounding (measured up to 1.2e-6 L, ahoge on the
// zigzag chain; held to 1e-4 L): the 30/60 fps differences above come only from how the frames
// sample a move.
test('30 and 60 fps step a fast move that is straight between 30 fps frames alike, at the cap', () => {
  for (const id of PRESET_IDS) {
    for (const name of AT_THE_CAP) {
      const chain = spec(id, CHAINS[name]);
      const L = restLength(CHAINS[name]);
      for (const [from, duration] of [[0.5, 0.1], [0.6, 0.1], [0.5, 0.2]]) {
        const paths = [30, 60].map((fps) => run(chain, moveInSeconds(name, fps, from, duration), fps, 8 * fps).map(tip));
        for (let m = 0; m <= 240; m++) {
          const a = paths[0][m];
          const b = paths[1][2 * m];
          const distance = Math.hypot(a[0] - b[0], a[1] - b[1]);
          assert.ok(distance < 1e-4 * L, `${id} ${name} L in ${duration} s from ${from} s: 30 and 60 fps differ by ${distance / L} L at ${m / 30} s`);
        }
      }
    }
  }
});

// The four rates together, the motion turning between frames at 24 fps, on the six-node and two-node
// chains.
test('a different substep and motion that turns between frames give nearly the same path on short chains', () => {
  for (const id of PRESET_IDS) {
    for (const name of ['small', 'large', 'mixed', 'two']) {
      const base = CHAINS[name];
      const chain = spec(id, base);
      const L = restLength(base);
      const rates = [24, 25, 30, 60];
      // At rest for 0.4 s, translate by L over the next 0.6 s, stop; compared every 1 s (all four rates)
      // and every 1/5 s (25, 30, 60).
      const paths = rates.map((fps) => run(chain, moveInSeconds(name, fps, 0.4, 0.6), fps, 4 * fps).map(tip));
      for (let a = 0; a < rates.length; a++) {
        for (let b = a + 1; b < rates.length; b++) {
          const every = rates[a] === 24 ? 1 : 0.2;
          for (let t = 0; t <= 4 + 1e-9; t += every) {
            const pa = paths[a][Math.round(t * rates[a])];
            const pb = paths[b][Math.round(t * rates[b])];
            const distance = Math.hypot(pa[0] - pb[0], pa[1] - pb[1]);
            assert.ok(distance < 0.15 * L, `${id} ${name}: ${rates[a]} and ${rates[b]} fps differ by ${distance / L} L at ${t} s`);
          }
        }
      }
    }
  }
});

test('bad input throws RangeError', () => {
  const base = CHAINS.small;
  const chain = spec('ahoge', base);
  const state = initial(chain, base);
  assert.throws(() => initial({ ...chain, nodes: 1 }, base.subarray(0, 2)), RangeError);
  assert.throws(() => initial(chain, base.subarray(0, 10)), RangeError);
  assert.throws(() => step(chain, state, base.subarray(0, 10), 30), RangeError);
  const broken = Float64Array.from(base);
  broken[5] = NaN;
  assert.throws(() => step(chain, state, broken, 30), RangeError);
  for (const fps of [0, -30, NaN, Infinity]) assert.throws(() => step(chain, state, base, fps), RangeError);
  assert.throws(() => step(spec('ahoge', CHAINS.two), state, CHAINS.two, 30), RangeError);
});

function digest(states: ChainState[]): string {
  const hash = createHash('sha256');
  for (const state of states) {
    hash.update(bytes(state.x));
    hash.update(bytes(state.v));
  }
  return hash.digest('hex');
}

// Recorded from this implementation: they lock the arithmetic and the preset numbers (a change to
// either shows here), they are not independent expected values. Gale covers the wind and its noise,
// breath the breathing.
test('a 300-frame gale run is pinned by a digest', () => {
  const base = CHAINS.large;
  const states = run(spec('gale', base, 1234), dance(base, restLength(base), 30), 30, 300);
  assert.equal(digest(states), 'f7e96b2c85977ccea5b600f2e9761f86cfc96f1ccde78d7b2d5e69aa3405956b');
});

test('a 300-frame breath run is pinned by a digest', () => {
  const base = CHAINS.large;
  const states = run(spec('breath', base, 1234), dance(base, restLength(base), 30), 30, 300);
  assert.equal(digest(states), '15812b2f789fa3710af2b3000f7aedcc5c5a34f6987ac26c8685ca17ee615c97');
});
