// Sway simulations: the states of a document's chains over the frames of a clip, kept so that a frame
// can be drawn from its number and the poses that lead to it. protocol.ts keeps one Simulations per
// open document and draws the pose drawnPose builds with render.ts's drawFrame.
//
// A sim ({key, fps, frame, from, poses, off?}, read by readSim) brings the poses of frames from..frame.
// Per frame n and simulated chain (render.ts: kind 'pins' on a visible part), node i's animated
// position a_i is pose_n's (x, y) for the pin, or the pin's rest position when the pose does not name
// it (always for a fixed root: a fixed pin's pose is not read). Its target is T_i = A_i(a_i), A_i what
// drawFrame applies to the node's vertex after the deformation: its bones' blended matrix, its part's m,
// then the root, each as pose_n gives it. So moving the root handle or the root pin, or turning the head
// a hair part hangs on, makes the chain lag and swing. A pose's warp and shapes are not in it: they are
// added to the drawn vertices only, and the poses of earlier frames may leave them out. The chain's
// state is physics.ts's
// initial(spec, T) at frame 0 and step(spec, state, T, fps) at each frame after it. A chain named in
// off is stepped all the same, so that a state does not depend on off; it is only drawn as its pose.
//
// Drawing frame n (drawnPose): pose_n with node i >= 1 of every simulated chain that is not off moved
// to the point A_i takes to x_i, its simulated world position. A node exactly on its target (x_i == T_i,
// as every node of a chain asleep on its targets is) is drawn at a_i itself and never turned through the
// inverse, which is not bitwise exact, so a chain at rest draws the very bytes of its pose without
// sim; so is a node whose inverse is not a finite point (a root or part scaled to nothing). A bend pin keeps
// the pose's rotation and scale; a pin the pose did not name is named now. Node 0 is never moved.
//
// Held states. A Simulation is kept per (key, fps): the caller promises that one key means the same
// poses at every frame (off is not part of the promise: chains in off are stepped like the rest and
// only drawn at their poses). It holds the running state (the last frame computed) and
// checkpoints, copies of the states at frame 0 and every `interval` frames, interval FIRST_INTERVAL
// at first; when more than CHECKPOINT_LIMIT are held, those whose frame is not a multiple of
// 2 interval are dropped and interval doubles. A document keeps at most MAX_SIMULATIONS, the least
// recently used dropped first.
//
// render and step (advance) need a held state at a frame s with from - 1 <= s <= frame (a sim from 0
// can always start afresh): they take the largest and step s + 1..frame with the poses given.
// simulate (simulateNodes) reports every frame of its list, so it needs a held state at from - 1 or
// from. Without one the answer is need_poses naming S, the largest held frame not above frame (for
// simulate: not above from) plus 1, or 0 when nothing is held, and nothing is stepped; the caller
// sends the poses again from S. Every state at frame n is thus the same sequence of step calls from
// frame 0, whatever the order of the requests, so a frame does not depend on what was asked before.
//
// Nothing here reads a clock (protocol.ts times these calls for sim_ms) or a random source.
import { codeOf, engineError, messageOf, needPoses } from './errors.ts';
import { copyState, initial, step } from './physics.ts';
import type { ChainState } from './physics.ts';
import { affineInverse, affinePoint, carriers, readPose, rootInverse, rootPoint } from './render.ts';
import type { BoundPin, Chain, OpenDocument, Posed, Target } from './render.ts';

export const MAX_SIM_POSES = 4096;
export const MAX_SIM_FRAME = 100000000;
export const MAX_FPS = 240;
export const MAX_SIMULATIONS = 4;
export const CHECKPOINT_LIMIT = 2048;
export const FIRST_INTERVAL = 30;

type Fields = Record<string, unknown>;
// The states of one frame, one per chain of the document (open.chains), null for a chain not simulated.
type States = ReadonlyArray<ChainState | null>;
type Held = { frame: number; states: States };

export type SimRequest = {
  key: string;
  fps: number;
  frame: number;
  from: number;
  poses: Posed[]; // frames from..frame
  off: ReadonlySet<string>;
};

const SIM_FIELDS = new Set(['fps', 'frame', 'from', 'key', 'off', 'poses']);

function isFields(value: unknown): value is Fields {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

function whole(value: unknown): value is number {
  return typeof value === 'number' && Number.isInteger(value);
}

function quote(text: unknown): string {
  return typeof text === 'string' ? JSON.stringify(text) : String(text);
}

function badRequest(message: string): Error {
  return engineError('bad_request', `sim ${message}`);
}

// ---------------------------------------------------------------- the request

export function readSim(open: OpenDocument, value: unknown): SimRequest {
  if (!isFields(value)) throw engineError('bad_request', 'sim must be an object {key, fps, frame, from, poses, off?}');
  const extra = Object.keys(value).filter((key) => !SIM_FIELDS.has(key)).sort()[0];
  if (extra !== undefined) throw badRequest(`has the unknown field ${quote(extra)}`);
  const { key, fps, frame, from, poses, off } = value;
  if (typeof key !== 'string' || key === '') throw badRequest('needs key: non-empty text');
  if (typeof fps !== 'number' || !(fps >= 1 && fps <= MAX_FPS)) throw badRequest(`needs fps: a number from 1 to ${MAX_FPS}, not ${quote(fps)}`);
  if (!whole(frame) || frame < 0 || frame > MAX_SIM_FRAME) throw badRequest(`needs frame: a whole number from 0 to ${MAX_SIM_FRAME}, not ${quote(frame)}`);
  if (!whole(from) || from < 0 || from > frame) throw badRequest(`needs from: a whole number from 0 to frame (${frame}), not ${quote(from)}`);
  if (!Array.isArray(poses)) throw badRequest('needs poses: the list of the poses of frames from..frame');
  const count = frame - from + 1;
  if (poses.length > MAX_SIM_POSES || count > MAX_SIM_POSES) {
    throw engineError('too_large', `a sim carries at most ${MAX_SIM_POSES} poses; frames ${from}..${frame} are ${count} and the list has ${poses.length}`);
  }
  if (poses.length !== count) throw badRequest(`has ${poses.length} poses for frames ${from}..${frame}, which are ${count}`);
  const offIds = new Set<string>();
  if (off !== undefined) {
    if (!Array.isArray(off)) throw badRequest('off must be a list of chain ids');
    for (const id of off) {
      if (typeof id !== 'string') throw badRequest(`off must be a list of chain ids, not ${quote(id)}`);
      if (!open.chainIds.has(id)) throw badRequest(`off names the chain ${quote(id)}, which the document does not have`);
      offIds.add(id);
    }
  }
  const read = poses.map((pose, k) => {
    try {
      return readPose(open, pose);
    } catch (error) {
      if (codeOf(error) === 'bad_pose') throw engineError('bad_pose', `the pose of frame ${from + k}: ${messageOf(error)}`);
      throw error;
    }
  });
  return { key, fps, frame, from, poses: read, off: offIds };
}

// ---------------------------------------------------------------- positions

// Only the two time-varying excitations are replaced. Do not mutate shared presets or
// chain specifications: a seek may reuse an earlier checkpoint on the same open document.
function drivenSpec(chain: Chain, posed: Posed) {
  const drive = posed.chains?.get(chain.id);
  const spec = chain.spec;
  if (!drive) return spec;
  const params = { ...spec.params };
  if (drive.wind !== undefined) params.wind = { ...params.wind, strength: 40 * drive.wind ** 2 };
  if (drive.depth !== undefined) params.breath = { ...params.breath, amplitude: drive.depth };
  return { ...spec, params };
}

function animated(pin: BoundPin, posed: Posed): [number, number] {
  const target = pin.kind === 'fixed' ? undefined : posed.targets.get(pin.id);
  return target === undefined ? [pin.x, pin.y] : [target.x, target.y];
}

// Where the node is drawn, at (x, y) in its part's own space: A_i of the header.
function worldPoint(open: OpenDocument, chain: Chain, posed: Posed, pin: BoundPin, x: number, y: number): [number, number] {
  let at: [number, number] = [x, y];
  for (const m of carriers(chain, posed, pin)) at = affinePoint(m, at[0], at[1]);
  return rootPoint(open, posed.root, at[0], at[1]);
}

// The inverse of worldPoint, or null when that is not a finite point.
function partPoint(open: OpenDocument, chain: Chain, posed: Posed, pin: BoundPin, x: number, y: number): [number, number] | null {
  let at = rootInverse(open, posed.root, x, y);
  for (const m of carriers(chain, posed, pin).reverse()) if (at !== null) at = affineInverse(m, at[0], at[1]);
  return at;
}

// The chain's targets for this frame's pose: 2 numbers per node, world coordinates.
function targetsOf(open: OpenDocument, chain: Chain, posed: Posed, frame: number): Float64Array {
  const out = new Float64Array(2 * chain.nodes.length);
  chain.nodes.forEach((pin, i) => {
    const [ax, ay] = animated(pin, posed);
    const [tx, ty] = worldPoint(open, chain, posed, pin, ax, ay);
    if (!Number.isFinite(tx) || !Number.isFinite(ty)) {
      throw engineError('bad_pose', `the pose of frame ${frame} puts the pin ${quote(pin.id)} of chain ${quote(chain.id)} beyond the finite numbers`);
    }
    out[2 * i] = tx;
    out[2 * i + 1] = ty;
  });
  return out;
}

// Where the pose must put a simulated node for it to be drawn at world (x, y), in canvas pixels of its
// part's own space.
function drawnAt(open: OpenDocument, chain: Chain, posed: Posed, pin: BoundPin, x: number, y: number): [number, number] {
  const [ax, ay] = animated(pin, posed);
  const [tx, ty] = worldPoint(open, chain, posed, pin, ax, ay);
  if (x === tx && y === ty) return [ax, ay];
  const back = partPoint(open, chain, posed, pin, x, y);
  return back === null ? [ax, ay] : back;
}

// The pose a frame is drawn with: `posed` (that frame's pose) with the simulated pins of the chains
// that are on moved to where `states` (that frame's) put them.
export function drawnPose(open: OpenDocument, posed: Posed, states: States, off: ReadonlySet<string>): Posed {
  let targets: Map<string, Target> | null = null;
  for (let k = 0; k < open.chains.length; k++) {
    const chain = open.chains[k];
    const state = states[k];
    if (state === null || off.has(chain.id)) continue;
    if (targets === null) targets = new Map(posed.targets);
    for (let i = 1; i < chain.nodes.length; i++) {
      const pin = chain.nodes[i];
      const [x, y] = drawnAt(open, chain, posed, pin, state.x[2 * i], state.x[2 * i + 1]);
      const given = posed.targets.get(pin.id);
      targets.set(pin.id, { x, y, rotation: given === undefined ? 0 : given.rotation, scale: given === undefined ? 1 : given.scale });
    }
  }
  return targets === null ? posed : { ...posed, targets };
}

// ---------------------------------------------------------------- held states

class Simulation {
  interval = FIRST_INTERVAL;
  frames: number[] = []; // checkpoint frames, ascending
  checkpoints = new Map<number, States>();
  running: Held | null = null;

  // The largest checkpoint frame not above `frame`, or -1.
  checkpointAtOrBelow(frame: number): number {
    let low = 0;
    let high = this.frames.length - 1;
    let found = -1;
    while (low <= high) {
      const middle = (low + high) >> 1;
      if (this.frames[middle] <= frame) {
        found = this.frames[middle];
        low = middle + 1;
      } else {
        high = middle - 1;
      }
    }
    return found;
  }

  // The largest frame held (checkpoint or running) not above `frame`, or -1.
  latest(frame: number): number {
    const running = this.running !== null && this.running.frame <= frame ? this.running.frame : -1;
    return Math.max(running, this.checkpointAtOrBelow(frame));
  }

  // The state at the largest frame held from `low` to `high`, or null.
  held(low: number, high: number): Held | null {
    const best = this.latest(high);
    if (best < 0 || best < low) return null;
    if (this.running !== null && this.running.frame === best) return this.running;
    return { frame: best, states: this.checkpoints.get(best) as States };
  }

  keep(frame: number, states: States): void {
    if (this.checkpoints.has(frame)) return;
    this.checkpoints.set(frame, states.map((state) => (state === null ? null : copyState(state))));
    let at = this.frames.length;
    while (at > 0 && this.frames[at - 1] > frame) at--;
    this.frames.splice(at, 0, frame);
    if (this.frames.length <= CHECKPOINT_LIMIT) return;
    const every = 2 * this.interval;
    this.frames = this.frames.filter((kept) => {
      if (kept % every === 0) return true;
      this.checkpoints.delete(kept);
      return false;
    });
    this.interval = every;
  }
}

// One open document's simulations, by (key, fps), least recently used first.
export class Simulations {
  limit: number;
  byKey = new Map<string, Simulation>();

  constructor(limit = MAX_SIMULATIONS) {
    this.limit = limit;
  }

  find(id: string): Simulation | undefined {
    const simulation = this.byKey.get(id);
    if (simulation !== undefined) {
      this.byKey.delete(id);
      this.byKey.set(id, simulation);
    }
    return simulation;
  }

  create(id: string): Simulation {
    const simulation = new Simulation();
    this.byKey.set(id, simulation);
    for (const oldest of this.byKey.keys()) {
      if (this.byKey.size <= this.limit) break;
      this.byKey.delete(oldest);
    }
    return simulation;
  }
}

// Steps the request's simulation to its last frame from the largest held state between from - 1 and
// `latest` (or afresh from frame 0), keeping checkpoints and the running state; `visit` sees every
// frame from `from` on with its states. need_poses when there is no such state.
function run(store: Simulations, open: OpenDocument, request: SimRequest, latest: number,
             visit: ((frame: number, states: States) => void) | null): States {
  const id = JSON.stringify([request.key, request.fps]);
  const found = store.find(id);
  const start = found === undefined ? null : found.held(request.from - 1, latest);
  let simulation: Simulation;
  let frame: number;
  let states: States;
  if (found !== undefined && start !== null) {
    simulation = found;
    frame = start.frame;
    states = start.states;
  } else if (request.from === 0) {
    const first = request.poses[0];
    states = open.chains.map((chain) => (chain.simulated ? initial(chain.spec, targetsOf(open, chain, first, 0)) : null));
    frame = 0;
    simulation = found === undefined ? store.create(id) : found;
    simulation.keep(0, states);
  } else {
    const held = found === undefined ? -1 : found.latest(latest);
    throw needPoses(held + 1, held < 0
      ? 'the engine holds no state of this simulation; send the poses from frame 0'
      : `the latest state the engine holds at or before frame ${latest} is frame ${held}; send the poses from frame ${held + 1}`);
  }
  if (visit !== null && frame >= request.from) visit(frame, states);
  for (let n = frame + 1; n <= request.frame; n++) {
    const posed = request.poses[n - request.from];
    const before = states;
    states = open.chains.map((chain, k) => {
      const state = before[k];
      return state === null ? null : step(drivenSpec(chain, posed), state, targetsOf(open, chain, posed, n), request.fps);
    });
    if (n % simulation.interval === 0) simulation.keep(n, states);
    if (visit !== null) visit(n, states);
  }
  simulation.running = { frame: request.frame, states };
  return states;
}

// render and step: the states at the request's frame.
export function advance(store: Simulations, open: OpenDocument, request: SimRequest): States {
  return run(store, open, request, request.frame, null);
}

// simulate: for every simulated pin of every chain that is on, where the pose of each frame of the
// request must put it (canvas pixels of its part's own space, x and y per frame, what a "pin:" key
// means), keyed by pin id in chain and node order.
export function simulateNodes(store: Simulations, open: OpenDocument, request: SimRequest): Record<string, number[]> {
  const paths = new Map<string, number[]>();
  const shown = open.chains.map((chain) => chain.simulated && !request.off.has(chain.id));
  open.chains.forEach((chain, k) => {
    if (shown[k]) for (const pin of chain.nodes.slice(1)) paths.set(pin.id, []);
  });
  run(store, open, request, request.from, (frame, states) => {
    const posed = request.poses[frame - request.from];
    open.chains.forEach((chain, k) => {
      const state = states[k];
      if (!shown[k] || state === null) return;
      for (let i = 1; i < chain.nodes.length; i++) {
        const pin = chain.nodes[i];
        const [x, y] = drawnAt(open, chain, posed, pin, state.x[2 * i], state.x[2 * i + 1]);
        (paths.get(pin.id) as number[]).push(x, y);
      }
    });
  });
  return Object.fromEntries(paths);
}
