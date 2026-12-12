// The seven sway presets and how a chain's preset and params resolve to the numbers physics.ts uses.
//
// Lengths and forces are in chain lengths (L, the sum of the chain's segment lengths), so a preset
// swings by the same share of its chain on a large picture and a small one.
//
//   id         intent                                            permanent drive
//   breeze     soft continuous flutter                           wind, low
//   gale       strong wind, large swing                          wind, high
//   long_hair  smooth, heavy, follows with a long lag            none
//   ahoge      springy, bounces a few times                      none
//   skirt      wide soft swing, settles gently                   none
//   breath     slow regular rise and fall                        breath
//   inertia    follows motion with a short lag, no overshoot     none
//
//   id         stiffness damping gravity  wind (strength dir freq gust)  breath (period amp)  stretch falloff settle_s
//   breeze         120      16       0      4    0  0.7  0.7                 0    0             0      0.5      6
//   gale           200      16       0     30    0  1.5  0.7                 0    0             0      0.5      4
//   long_hair       30      10       0      0    0  1    0                   0    0             0      0.3     12
//   ahoge          500      18       0      0    0  1    0                   0    0             0      0.3      5
//   skirt           50      10       0      0    0  1    0                   0    0             0      0.2      8
//   breath         400      40       0      0    0  1    0                   4    0.03          0      0        3
//   inertia       2000     100       0      0    0  1    0                   0    0             0      0        1.5
//
//   breeze     gusty light wind towards +x: a 6-node chain's tip wanders by about a tenth of the chain.
//   gale       strong gusty wind towards +x: the chain is blown out and whips by about half its length.
//   long_hair  soft, heavily damped springs: the tip trails far and catches up slowly, hardly swinging back.
//   ahoge      stiff springs with little damping: quick bounces, about 3.5 a second, several of them.
//   skirt      soft springs, moderate damping: one or two slow swings, about one a second, fading gently.
//   breath     the chain stretches along itself by 3 % of its length every 4 s; stiff, it follows closely.
//   inertia    stiff and critically damped: follows with a short lag, no overshoot, still within a second.
// The wind pushes only along its direction, so a straight chain lying along it is pulled straight
// and does not move.
//
// Supported chains have 2 to MAX_CHAIN_NODES (10) nodes: whoever validates documents refuses a
// chain with more (step itself takes any number). Every node follows its parent with its own
// spring, so chains with more nodes trail longer and swing more, and the numbers here are measured
// only up to 10 nodes, on chains straight down, straight to the side, zigzag and curved (by 60 and
// by 120 degrees along their length) of 300 and 1500 px:
//   - moved by its own length in 10 frames at 24, 30 or 60 fps, a chain sleeps exactly on its
//     targets within settle_s (physics.ts says when it sleeps); ahoge then crosses its rest pose at
//     least twice and inertia at most once, a crossing counting once the tip is past it by more
//     than 0.1 % of the chain or half a pixel, whichever is more (on a two-node chain of 25 px
//     ahoge's second crossing is under half a pixel);
//   - the same move by L over 0.5 to 0.6 s stepped at 24, 30 and 60 fps, at 25 and at 30 fps, or
//     at 30 and at 60 fps gives tip paths within 15 % of the chain length of each other (measured
//     at 25/30 and at 30/60 fps: at most 4 % and 10 %; 24, 30 and 60 fps share one substep);
//   - a faster move, by L in 0.2 s, that starts and stops on frames of both 25 and 30 fps gives
//     tip paths within 15 % at the two rates (measured: at most 8 %). 30 and 60 fps step any move
//     that is straight between 30 fps frames alike to within 1e-4 of the chain length, however fast.
// Nothing is promised for a fast move that starts or stops between frames. The two rates then see
// different moves (a move by L in 0.1 s is 2.5 frames at 25 fps), and a zigzag or curved chain
// whips differently: at 10 nodes the tip paths differ by up to 1.3 chain lengths for a move by L in
// 0.2 or 0.1 s; for L in 0.2 s it is 0.16 at 5 nodes and 0.04 at 4, for L in 0.1 s 0.36 at 3.
// The whip depends on the timing itself: at one frame rate, starting such a move 1 ms later moves
// the tip by up to 0.45 of the chain. Straight chains stay within 0.18 for L in 0.2 s.
//
// settle_s is a promise for the preset numbers as they are: params that change stiffness, damping,
// gravity or stretch can keep a chain from ever sleeping. Whoever needs to know whether a chain is
// at rest reads the state's asleep, never settle_s.
//
// Gravity is 0 in every preset: a picture already shows its hair and cloth hanging, and any constant
// pull would move a chain that does not hang straight down away from the drawn pose for good, so it
// would never come to rest on its targets. A chain's params may still set it.
//
// resolveParams(preset, params): the preset's numbers with params laid over them. params is an
// object (or absent) whose fields are any subset of ChainParams; wind and breath are overridden
// field by field. Anything else is a bad_document: an unknown preset, a field that is not one of
// ChainParams' (also inside wind and breath), a value that is not a finite number, or one outside
//   stiffness 0..5000, damping 0.1..100, gravity -50..50, wind.strength 0..50, wind.direction any,
//   wind.frequency 0.01..20, wind.gust 0..1, breath.period_s 0 (off) or 0.5..60,
//   breath.amplitude 0..0.5, stretch 0..1, falloff 0..0.95, settle_s 0.1..30.

import { engineError } from './errors.ts';

export type ChainParams = {
  stiffness: number; // spring toward the shape target, 1/s^2
  damping: number; // 1/s
  gravity: number; // chain lengths per s^2, towards +y (down on screen)
  // strength in chain lengths per s^2; direction in radians, 0 = +x, clockwise on screen; frequency in
  // Hz; gust 0..1 is the share of the strength that varies with the noise
  wind: { strength: number; direction: number; frequency: number; gust: number };
  breath: { period_s: number; amplitude: number }; // amplitude as a share of the chain length; period 0 = off
  stretch: number; // 0 = segment lengths kept, 1 = free
  falloff: number; // 0..1: how much softer the tip is than the root
  settle_s: number; // after the input stops, the time within which the chain is back under the threshold
};

function preset(stiffness: number, damping: number, wind: [number, number, number, number], breath: [number, number],
  stretch: number, falloff: number, settle_s: number): ChainParams {
  return Object.freeze({
    stiffness,
    damping,
    gravity: 0,
    wind: Object.freeze({ strength: wind[0], direction: wind[1], frequency: wind[2], gust: wind[3] }),
    breath: Object.freeze({ period_s: breath[0], amplitude: breath[1] }),
    stretch,
    falloff,
    settle_s,
  });
}

export const PRESET_IDS: readonly string[] = Object.freeze(['breeze', 'gale', 'long_hair', 'ahoge', 'skirt', 'breath', 'inertia']);

// The most nodes a sway chain may have (the root included); see the header.
export const MAX_CHAIN_NODES = 10;

export const PRESETS: Readonly<Record<string, ChainParams>> = Object.freeze({
  breeze: preset(120, 16, [4, 0, 0.7, 0.7], [0, 0], 0, 0.5, 6),
  gale: preset(200, 16, [30, 0, 1.5, 0.7], [0, 0], 0, 0.5, 4),
  long_hair: preset(30, 10, [0, 0, 1, 0], [0, 0], 0, 0.3, 12),
  ahoge: preset(500, 18, [0, 0, 1, 0], [0, 0], 0, 0.3, 5),
  skirt: preset(50, 10, [0, 0, 1, 0], [0, 0], 0, 0.2, 8),
  breath: preset(400, 40, [0, 0, 1, 0], [4, 0.03], 0, 0, 3),
  inertia: preset(2000, 100, [0, 0, 1, 0], [0, 0], 0, 0, 1.5),
});

// True when the chain is pushed for ever (wind, or breath with both a period and an amplitude); such
// a chain never sleeps.
export function driven(params: ChainParams): boolean {
  return params.wind.strength > 0 || (params.breath.period_s > 0 && params.breath.amplitude > 0);
}

type Range = { low: number; high: number; off?: number }; // off: one more allowed value below low

const TOP: Record<string, Range> = {
  stiffness: { low: 0, high: 5000 },
  damping: { low: 0.1, high: 100 },
  gravity: { low: -50, high: 50 },
  stretch: { low: 0, high: 1 },
  falloff: { low: 0, high: 0.95 },
  settle_s: { low: 0.1, high: 30 },
};
const WIND: Record<string, Range> = {
  strength: { low: 0, high: 50 },
  direction: { low: -Infinity, high: Infinity },
  frequency: { low: 0.01, high: 20 },
  gust: { low: 0, high: 1 },
};
const BREATH: Record<string, Range> = {
  period_s: { low: 0.5, high: 60, off: 0 },
  amplitude: { low: 0, high: 0.5 },
};

function bad(message: string): Error {
  return engineError('bad_document', `sway ${message}`);
}

function isObject(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

function checked(path: string, value: unknown, range: Range): number {
  if (typeof value !== 'number' || !Number.isFinite(value)) throw bad(`params.${path} must be a finite number`);
  if (value === range.off) return value;
  if (value < range.low || value > range.high) {
    const allowed = range.off === undefined ? `${range.low}..${range.high}` : `${range.off} or ${range.low}..${range.high}`;
    throw bad(`params.${path} is ${value}, outside ${allowed}`);
  }
  return value;
}

// The fields of `source` laid over `base`, each checked against `ranges`.
function overlay(base: Record<string, number>, source: unknown, ranges: Record<string, Range>, prefix: string): Record<string, number> {
  if (!isObject(source)) throw bad(`params.${prefix} must be an object`);
  const out = { ...base };
  for (const key of Object.keys(source)) {
    if (!Object.hasOwn(ranges, key)) throw bad(`params.${prefix}.${key} is not a known field`);
    out[key] = checked(`${prefix}.${key}`, source[key], ranges[key]);
  }
  return out;
}

export function resolveParams(presetId: unknown, params: unknown): ChainParams {
  if (typeof presetId !== 'string' || !Object.hasOwn(PRESETS, presetId)) {
    throw bad(`preset ${typeof presetId === 'string' ? JSON.stringify(presetId) : `of type ${presetId === null ? 'null' : typeof presetId}`} is not one of ${PRESET_IDS.join(', ')}`);
  }
  const base = PRESETS[presetId];
  const out: ChainParams = {
    ...base,
    wind: { ...base.wind },
    breath: { ...base.breath },
  };
  if (params === undefined) return out;
  if (!isObject(params)) throw bad('params must be an object');
  for (const key of Object.keys(params)) {
    const value = params[key];
    if (key === 'wind') {
      out.wind = overlay(out.wind, value, WIND, 'wind') as ChainParams['wind'];
    } else if (key === 'breath') {
      out.breath = overlay(out.breath, value, BREATH, 'breath') as ChainParams['breath'];
    } else if (Object.hasOwn(TOP, key)) {
      (out as unknown as Record<string, number>)[key] = checked(key, value, TOP[key]);
    } else {
      throw bad(`params.${key} is not a known field`);
    }
  }
  return out;
}
