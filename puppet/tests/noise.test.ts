import { test } from 'node:test';
import assert from 'node:assert/strict';

import { lattice, noise } from '../engine/noise.ts';

// Reference values from _lattice and _spline in twobyteasr/timeline/keyframe_modifiers.py (Python's
// arbitrary-precision integers masked to 32 bits): an independent implementation of the same hash
// and spline, so equality here means the engine's noise is the app's wiggle noise bit for bit.
const LATTICE: Array<[number, number, number, number, number]> = [
  [0, 0, 0, 0, -0.33813723021609177],
  [1, 0, 0, 0, 0.7632746248886162],
  [0, 1, 0, 0, 0.2783246336687182],
  [0, 0, 1, 0, 0.8487590690722593],
  [0, 0, 0, 1, -0.041722825505240535],
  [7, 3, 0, -5, 0.821563092950164],
  [12345, 2, 0, 99999, 0.2151676172425896],
  [-3, 5, 0, 2147483647, 0.025354596093612347],
];

// _spline(t, 7, 3, 0) for these t: noise(t, 1, 7, 3) is the same one-octave spline.
const SPLINE: Array<[number, number]> = [
  [0, -0.26013204182035576],
  [0.25, -0.14015556015427127],
  [1.5, -0.33235373292871606],
  [-2.75, 0.048559547791620666],
  [10.125, 0.7888100165771316],
];

test('lattice values match the app\'s wiggle hash bit for bit', () => {
  for (const [seed, channel, octave, index, expected] of LATTICE) {
    assert.equal(lattice(seed, channel, octave, index), expected, `lattice(${seed}, ${channel}, ${octave}, ${index})`);
  }
});

test('lattice stays in [-1, 1], repeats for equal arguments and differs between seeds', () => {
  let low = Infinity;
  let high = -Infinity;
  for (let index = -2000; index < 2000; index++) {
    const value = lattice(11, 4, 0, index);
    assert.ok(value >= -1 && value <= 1, `index ${index}: ${value}`);
    assert.equal(lattice(11, 4, 0, index), value);
    low = Math.min(low, value);
    high = Math.max(high, value);
  }
  assert.ok(low < -0.99 && high > 0.99, `spread ${low}..${high}`);
  // Different seeds (and channels) give different sequences.
  for (const [a, b] of [[lattice.bind(null, 1, 0, 0), lattice.bind(null, 2, 0, 0)], [lattice.bind(null, 5, 0, 0), lattice.bind(null, 5, 1, 0)]]) {
    let same = 0;
    for (let index = 0; index < 100; index++) if (a(index) === b(index)) same++;
    assert.equal(same, 0);
  }
  // Whole-number arguments beyond 32 bits wrap the way the 32-bit hash does.
  assert.equal(lattice(0, 0, 0, 4294967296 + 3), lattice(0, 0, 0, 3));
  assert.equal(lattice(-1, 0, 0, 0), lattice(4294967295, 0, 0, 0));
});

test('noise is the one-octave Catmull-Rom spline through the lattice', () => {
  for (const [t, expected] of SPLINE) assert.equal(noise(t, 1, 7, 3), expected, `noise(${t})`);
  // seconds * frequency is the lattice coordinate.
  assert.equal(noise(0.5, 3, 7, 3), noise(1.5, 1, 7, 3));
  // It passes through 0.8 times each lattice value.
  for (let index = -3; index < 4; index++) assert.equal(noise(index, 1, 9, 2), 0.8 * lattice(9, 2, 0, index));
});

test('noise is continuous and within [-1, 1]', () => {
  for (const seed of [0, 1, 77]) {
    let previous = noise(0, 1, seed, 0);
    let low = Infinity;
    let high = -Infinity;
    for (let ms = 1; ms <= 60000; ms++) {
      const value = noise(ms / 1000, 1, seed, 0);
      assert.ok(value >= -1 && value <= 1, `seed ${seed} at ${ms} ms: ${value}`);
      assert.ok(Math.abs(value - previous) < 0.05, `seed ${seed} jumps at ${ms} ms: ${previous} -> ${value}`);
      previous = value;
      low = Math.min(low, value);
      high = Math.max(high, value);
    }
    assert.ok(high - low > 1, `seed ${seed}: range ${low}..${high}`);
  }
});
