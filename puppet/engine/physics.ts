// Sway chains: a string of pins whose nodes lag and swing behind the puppet's own motion. Pure
// functions over a chain state; the caller keeps the states, one per frame.
//
// Coordinates are world coordinates (canvas pixels after the puppet's root transform, y down).
// `targets` are the nodes' animated positions for the frame being stepped to, 2 numbers per node,
// node 0 the root. The root is not simulated: node 0 of x is always node 0 of the targets. Lengths
// and forces scale with L, the sum of the segment lengths of the frame's targets, so a preset swings
// by the same share of a large chain and a small one (presets.ts).
//
// One frame is max(1, ceil(240 / fps)) substeps of h = 1 / (fps * substeps). In substep k of frame
// n the targets are interpolated linearly from the previous frame's (state.target) to this frame's
// (exactly this frame's in the last substep), and the time is t = (n + (k + 1) / substeps) / fps.
//
// Breath is not a force: it moves the targets along the chain,
//   T_i += amplitude L sin(2 pi t / period_s) (i / (nodes - 1)) u,
// u the unit vector from T_0 to T_{nodes-1} (no breath when that is shorter than 1e-9).
//
// Nodes are processed root to tip, so node i - 1 is already at its new place when node i moves.
// Node i's shape target is its target moved by its parent's displacement from the parent's target:
//   G_i = T_i + (x_{i-1} - T_{i-1}),
// so each node keeps its drawn offset from its parent and the length pass below keeps the segment
// lengths. The parent's offset is left out when it is exactly zero, so a chain lying on its targets
// has G_i = T_i to the last bit (and its picture is the one without sway). The offset is not turned
// by the parent segment's rotation: a node that turned with its parent would carry every rotation on
// down the chain, and a short segment's direction, which swings far for a small lag, would steer the
// long segments after it; that made the path depend strongly on the step size and on how the motion
// fell between frames.
//
// Unit mass. The acceleration of node i is
//   k_i (G_i - x_i) + (0, gravity L) + L strength ((1 - gust) + gust noise(t, frequency, seed, i)) (cos d, sin d)
// with k_i = stiffness (1 - falloff (i - 1) / max(1, nodes - 2)) and d the wind direction (it does
// not wobble). Semi-implicit Euler: v += h a; v *= 1 / (1 + damping h); x += h v. Then the length
// pass: with d = x_i - x_{i-1} and l_i = |T_i - T_{i-1}|, x_i moves along d so the segment is
// l_i + stretch (|d| - l_i) long. Then the turn limit: with t = T_i - T_{i-1} (skipped when t is
// shorter than 1e-9), if d . t < 0 the component of d along t is removed and what is left is
// scaled back to d's length, so the segment lies across its target direction on the side it was
// on (if what is left is shorter than 1e-9, the side is the fixed (-t.y, t.x)). A segment never
// points more than 90 degrees away from its target segment, so it cannot fold back past its parent.
// A chain on its targets has d = t and the limit never acts. Finally v_i becomes the actual
// displacement over the substep / h.
//
// Safety, after each node's substep: a node farther than 3 L from its shape target is pulled back to
// 3 L and the outward part of its velocity removed; if a number in the chain is not finite after the
// substep, the whole chain goes back to its targets with zero velocity.
//
// Sleep, checked after the last substep of a frame: when the targets did not move this frame
// (bitwise equal to state.target), there is no wind or breath, and every simulated node is within
// 0.01 px of its shape target and slower than 0.01 px/s, every node is put exactly on its shape
// target (so exactly on its target), v = 0 and asleep = true. A sleeping chain whose targets do not
// move stays asleep without being stepped; a target that moves wakes it. A chain of length 0 stays
// on its targets, asleep. The root's v is always 0.
//
// Forces act only from the root towards the tip (no node pulls on its parent), so every node adds its
// own lag and swing to its parent's: a chain with more nodes trails longer and swings more. Without
// the turn limit a segment swung past its parent could go round it either way, which way depending
// on the step size. A fast move still makes a long chain whip, and how it whips depends on the
// exact timing of the move (presets.ts says how much). Chains of 2 to MAX_CHAIN_NODES (presets.ts)
// nodes are supported, the range the preset numbers are measured for; step itself works for any
// number of nodes.
//
// Fewer than 2 nodes, targets of the wrong length or not finite, a state for another chain or an fps
// that is not a positive number throw RangeError (the caller validates documents and poses first).
//
// Bitwise deterministic: only + - * /, Math.sqrt, max, ceil and det.ts / noise.ts are used, in
// a fixed order, and the state (frame, positions, velocities, previous targets, asleep) is everything
// the next step depends on, so stepping a copied state gives the same frames as the original run.

import { sin, cos } from './det.ts';
import { noise } from './noise.ts';
import { driven } from './presets.ts';
import type { ChainParams } from './presets.ts';

export type Vec = { x: number; y: number };
export type ChainSpec = { nodes: number; params: ChainParams; seed: number }; // nodes >= 2, node 0 is the root
// x, v, target: 2 numbers per node, world coordinates; target is the frame's targets as given
export type ChainState = { frame: number; x: Float64Array; v: Float64Array; target: Float64Array; asleep: boolean };

const TWO_PI = 6.283185307179586;
const SUBSTEP_RATE = 240; // substeps per second, at least
const SHORT = 1e-9; // a breath axis or segment shorter than this has no direction
const SHORT2 = SHORT * SHORT;
const SLEEP_DISTANCE = 0.01; // px
const SLEEP_SPEED = 0.01; // px/s
const LEASH = 3; // chain lengths

function checkTargets(spec: ChainSpec, targets: Float64Array, what: string): void {
  if (!Number.isInteger(spec.nodes) || spec.nodes < 2) throw new RangeError(`a chain needs at least 2 nodes, not ${spec.nodes}`);
  if (targets.length !== 2 * spec.nodes) throw new RangeError(`${what} has ${targets.length} numbers for ${spec.nodes} nodes`);
  for (let i = 0; i < targets.length; i++) {
    if (!Number.isFinite(targets[i])) throw new RangeError(`${what} of node ${i >> 1} is not finite`);
  }
}

function sameBits(a: Float64Array, b: Float64Array): boolean {
  for (let i = 0; i < a.length; i++) if (!Object.is(a[i], b[i])) return false;
  return true;
}

function chainLength(targets: Float64Array): number {
  let total = 0;
  for (let i = 2; i < targets.length; i += 2) {
    const dx = targets[i] - targets[i - 2];
    const dy = targets[i + 1] - targets[i - 1];
    total += Math.sqrt(dx * dx + dy * dy);
  }
  return total;
}

// Moves T (targets, 2 per node) along the chain by the breath at time t.
function breathe(T: Float64Array, nodes: number, L: number, period: number, amplitude: number, t: number): void {
  const ux = T[2 * nodes - 2] - T[0];
  const uy = T[2 * nodes - 1] - T[1];
  const length = Math.sqrt(ux * ux + uy * uy);
  if (!(length >= SHORT)) return;
  const ex = ux / length;
  const ey = uy / length;
  const offset = amplitude * L * sin((TWO_PI * t) / period);
  for (let i = 1; i < nodes; i++) {
    const share = offset * (i / (nodes - 1));
    T[2 * i] += share * ex;
    T[2 * i + 1] += share * ey;
  }
}

// Node i's shape target from the targets T and the positions x (x_{i-1} already updated), written
// to G.
function shapeTarget(i: number, T: Float64Array, x: Float64Array, G: Float64Array): void {
  const p = 2 * i - 2; // node i - 1
  let gx = T[2 * i];
  let gy = T[2 * i + 1];
  const ox = x[p] - T[p];
  const oy = x[p + 1] - T[p + 1];
  if (ox !== 0 || oy !== 0) {
    gx += ox;
    gy += oy;
  }
  G[2 * i] = gx;
  G[2 * i + 1] = gy;
}

export function initial(spec: ChainSpec, targets: Float64Array): ChainState {
  checkTargets(spec, targets, 'targets');
  return { frame: 0, x: Float64Array.from(targets), v: new Float64Array(targets.length), target: Float64Array.from(targets), asleep: true };
}

export function copyState(state: ChainState): ChainState {
  return {
    frame: state.frame,
    x: Float64Array.from(state.x),
    v: Float64Array.from(state.v),
    target: Float64Array.from(state.target),
    asleep: state.asleep,
  };
}

export function step(spec: ChainSpec, state: ChainState, targets: Float64Array, fps: number): ChainState {
  checkTargets(spec, targets, 'targets');
  const n = spec.nodes;
  if (state.x.length !== 2 * n || state.v.length !== 2 * n || state.target.length !== 2 * n) {
    throw new RangeError(`the state is for ${state.x.length / 2} nodes, the chain has ${n}`);
  }
  if (!Number.isFinite(fps) || fps <= 0) throw new RangeError(`fps must be a positive number, not ${fps}`);
  const p = spec.params;
  const frame = state.frame;
  const moved = !sameBits(targets, state.target);
  const drive = driven(p);
  if (state.asleep && !moved && !drive) {
    return { frame: frame + 1, x: Float64Array.from(state.x), v: Float64Array.from(state.v), target: Float64Array.from(targets), asleep: true };
  }
  const L = chainLength(targets);
  if (L === 0) {
    return { frame: frame + 1, x: Float64Array.from(targets), v: new Float64Array(2 * n), target: Float64Array.from(targets), asleep: true };
  }

  const substeps = Math.max(1, Math.ceil(SUBSTEP_RATE / fps));
  const h = 1 / (fps * substeps);
  const keep = 1 / (1 + p.damping * h);
  const leash = LEASH * L;
  const gravity = p.gravity * L;
  const windy = p.wind.strength > 0;
  const windSteady = L * p.wind.strength * (1 - p.wind.gust);
  const windGust = L * p.wind.strength * p.wind.gust;
  const windX = windy ? cos(p.wind.direction) : 0;
  const windY = windy ? sin(p.wind.direction) : 0;
  const breathing = p.breath.period_s > 0 && p.breath.amplitude > 0;
  const stiffness = new Float64Array(n);
  for (let i = 1; i < n; i++) stiffness[i] = p.stiffness * (1 - (p.falloff * (i - 1)) / Math.max(1, n - 2));

  const previous = state.target;
  const x = Float64Array.from(state.x);
  const v = Float64Array.from(state.v);
  const T = new Float64Array(2 * n);
  const G = new Float64Array(2 * n);
  for (let k = 0; k < substeps; k++) {
    if (k === substeps - 1) {
      T.set(targets);
    } else {
      const along = (k + 1) / substeps;
      for (let j = 0; j < 2 * n; j++) T[j] = previous[j] + along * (targets[j] - previous[j]);
    }
    const t = (frame + (k + 1) / substeps) / fps;
    if (breathing) breathe(T, n, L, p.breath.period_s, p.breath.amplitude, t);
    x[0] = T[0];
    x[1] = T[1];
    v[0] = 0;
    v[1] = 0;
    G[0] = T[0];
    G[1] = T[1];
    let finite = true;
    for (let i = 1; i < n; i++) {
      const at = 2 * i;
      shapeTarget(i, T, x, G);
      const gx = G[at];
      const gy = G[at + 1];
      const bx = x[at];
      const by = x[at + 1];
      let ax = stiffness[i] * (gx - bx);
      let ay = stiffness[i] * (gy - by) + gravity;
      if (windy) {
        const push = windSteady + windGust * noise(t, p.wind.frequency, spec.seed, i);
        ax += push * windX;
        ay += push * windY;
      }
      let vx = (v[at] + h * ax) * keep;
      let vy = (v[at + 1] + h * ay) * keep;
      let nx = bx + h * vx;
      let ny = by + h * vy;
      const px = x[at - 2];
      const py = x[at - 1];
      const lx = T[at] - T[at - 2];
      const ly = T[at + 1] - T[at - 1];
      if (p.stretch !== 1) {
        const dx = nx - px;
        const dy = ny - py;
        const span = Math.sqrt(dx * dx + dy * dy);
        if (span > 0) {
          const rest = Math.sqrt(lx * lx + ly * ly);
          const scale = (rest + p.stretch * (span - rest)) / span;
          nx = px + dx * scale;
          ny = py + dy * scale;
        }
      }
      // Turn limit: a segment pointing more than 90 degrees away from its target segment is put on
      // the perpendicular, on its own side, at the length it has.
      const l2 = lx * lx + ly * ly;
      if (l2 >= SHORT2) {
        const dx = nx - px;
        const dy = ny - py;
        const along = dx * lx + dy * ly;
        if (along < 0) {
          const span = Math.sqrt(dx * dx + dy * dy);
          let qx = dx - (along / l2) * lx;
          let qy = dy - (along / l2) * ly;
          let q = Math.sqrt(qx * qx + qy * qy);
          if (!(q >= SHORT)) {
            qx = -ly;
            qy = lx;
            q = Math.sqrt(l2);
          }
          nx = px + qx * (span / q);
          ny = py + qy * (span / q);
        }
      }
      vx = (nx - bx) / h;
      vy = (ny - by) / h;
      const ex = nx - gx;
      const ey = ny - gy;
      const off = Math.sqrt(ex * ex + ey * ey);
      if (off > leash) {
        const scale = leash / off;
        nx = gx + ex * scale;
        ny = gy + ey * scale;
        const outward = (vx * ex + vy * ey) / off;
        if (outward > 0) {
          vx -= (outward * ex) / off;
          vy -= (outward * ey) / off;
        }
      }
      if (!(Number.isFinite(nx) && Number.isFinite(ny) && Number.isFinite(vx) && Number.isFinite(vy))) finite = false;
      x[at] = nx;
      x[at + 1] = ny;
      v[at] = vx;
      v[at + 1] = vy;
    }
    if (!finite) {
      x.set(T);
      v.fill(0);
      G.set(T);
    }
  }

  let asleep = false;
  if (!moved && !drive) {
    asleep = true;
    for (let i = 1; i < n && asleep; i++) {
      const at = 2 * i;
      const ex = x[at] - G[at];
      const ey = x[at + 1] - G[at + 1];
      const speed2 = v[at] * v[at] + v[at + 1] * v[at + 1];
      if (!(ex * ex + ey * ey < SLEEP_DISTANCE * SLEEP_DISTANCE && speed2 < SLEEP_SPEED * SLEEP_SPEED)) asleep = false;
    }
    if (asleep) {
      // Breath is off here, so T holds this frame's targets.
      for (let i = 1; i < n; i++) {
        shapeTarget(i, T, x, G);
        x[2 * i] = G[2 * i];
        x[2 * i + 1] = G[2 * i + 1];
      }
      v.fill(0);
    }
  }
  return { frame: frame + 1, x, v, target: Float64Array.from(targets), asleep };
}
