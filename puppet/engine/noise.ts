// Seeded smooth noise for the wind of sway chains: the hashed-lattice noise of the app's wiggle
// modifier (_lattice and _spline in twobyteasr/timeline/keyframe_modifiers.py), the same numbers bit
// for bit.
//
// lattice(seed, channel, octave, index) mixes the four whole numbers into a 32-bit integer hash and
// maps it to [-1, 1]. Each argument enters through its low 32 bits (two's complement), as in the
// Python, so any whole number is accepted and the result is the same on every machine.
//
// noise(seconds, frequency, seed, channel) is one octave: with t = seconds * frequency, the Catmull-
// Rom spline through 0.8 * lattice(seed, channel, 0, k) at the whole numbers k around t. It passes
// through each scaled lattice value, is continuous with a continuous slope, and stays in [-1, 1]
// because the spline's weights add up to at most 1.25 in absolute value. The weights and the sum are
// evaluated in the Python's order, so the two give the same bits.
//
// Only Math.imul, >>>, ^, Math.floor and + - * / are used.

export function lattice(seed: number, channel: number, octave: number, index: number): number {
  let x = (Math.imul(index | 0, 0x9e3779b1) + Math.imul(seed | 0, 0x85ebca77) + Math.imul(channel | 0, 0xc2b2ae3d) +
    Math.imul(octave | 0, 0x27d4eb2f) + 0x165667b1) >>> 0;
  x ^= x >>> 15;
  x = Math.imul(x, 0x2c1b3c6d);
  x ^= x >>> 12;
  x = Math.imul(x, 0x297a2d39);
  x ^= x >>> 15;
  return (x >>> 0) / 2147483647.5 - 1;
}

export function noise(seconds: number, frequency: number, seed: number, channel: number): number {
  const t = seconds * frequency;
  const index = Math.floor(t);
  const f = t - index;
  const f2 = f * f;
  const f3 = f * f * f;
  const w0 = (-f3 + 2 * f2 - f) / 2;
  const w1 = (3 * f3 - 5 * f2 + 2) / 2;
  const w2 = (-3 * f3 + 4 * f2 + f) / 2;
  const w3 = (f3 - f2) / 2;
  return 0.8 * (w0 * lattice(seed, channel, 0, index - 1) + w1 * lattice(seed, channel, 0, index) +
    w2 * lattice(seed, channel, 0, index + 1) + w3 * lattice(seed, channel, 0, index + 2));
}
