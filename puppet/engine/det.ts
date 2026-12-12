// Deterministic sin and cos.
//
// JavaScript leaves Math.sin, Math.cos and the other transcendental functions implementation-
// approximated, so their last bits can differ between engines and machines. These use only IEEE 754
// double + - * / (which JavaScript evaluates exactly as specified, with no fused multiply-add) and
// Math.floor, so every machine gets the same bits.
//
// Method: reduce x to r = x - k * pi/2 with |r| <= pi/4, pi/2 split into three parts so the
// reduction loses nothing (Cody-Waite), then evaluate the minimax polynomial for sin or cos on r
// chosen by the quadrant k mod 4. The constants and both polynomials are those of fdlibm / FreeBSD
// msun (k_sin.c, k_cos.c, e_rem_pio2.c):
//   Copyright (C) 1993 by Sun Microsystems, Inc. All rights reserved.
//   Developed at SunSoft, a Sun Microsystems, Inc. business.
//   Permission to use, copy, modify, and distribute this software is freely granted, provided that
//   this notice is preserved.
//
// Accuracy: absolute error about 1e-16 for |x| < 2^20 * pi/2 (about 1.6e6), where k * PIO2_1 and
// k * PIO2_2 are exact; the engine relies on 1e-12 over [-1000, 1000]. Larger arguments still give
// deterministic results, only less accurate ones. NaN and +-Infinity give NaN. sin is odd and cos is
// even bit for bit, and sin keeps the sign of zero.

const INV_PIO2 = 6.36619772367581382433e-01; // 2 / pi
const PIO2_1 = 1.57079632673412561417e+00; // first 31 bits of pi / 2
const PIO2_2 = 6.07710050630396597660e-11; // next 32 bits
const PIO2_2T = 2.02226624879595063154e-21; // pi / 2 - (PIO2_1 + PIO2_2)
const TINY = 1.4901161193847656e-08; // 2^-26: below it sin(x) rounds to x

const S1 = -1.66666666666666324348e-01;
const S2 = 8.33333333332248946124e-03;
const S3 = -1.98412698298579493134e-04;
const S4 = 2.75573137070700676789e-06;
const S5 = -2.50507602534068634195e-08;
const S6 = 1.58969099521155010221e-10;

const C1 = 4.16666666666666019037e-02;
const C2 = -1.38888888888741095749e-03;
const C3 = 2.48015872894767294178e-05;
const C4 = -2.75573143513906633035e-07;
const C5 = 2.08757232129817482790e-09;
const C6 = -1.13596475577881948265e-11;

// sin on [-pi/4, pi/4].
function sinKernel(x: number): number {
  const z = x * x;
  const w = z * z;
  const r = S2 + z * (S3 + z * S4) + z * w * (S5 + z * S6);
  return x + z * x * (S1 + z * r);
}

// cos on [-pi/4, pi/4]; 1 - z/2 is formed so its rounding error is added back.
function cosKernel(x: number): number {
  const z = x * x;
  const w = z * z;
  const r = z * (C1 + z * (C2 + z * C3)) + w * w * (C4 + z * (C5 + z * C6));
  const hz = 0.5 * z;
  const head = 1 - hz;
  return head + (((1 - head) - hz) + z * r);
}

// Nearest multiple k of pi/2 to x >= 0 (or -0) and the remainder x - k * pi/2.
function reduce(x: number): { k: number; r: number } {
  const k = Math.floor(x * INV_PIO2 + 0.5);
  return { k, r: ((x - k * PIO2_1) - k * PIO2_2) - k * PIO2_2T };
}

// k mod 4 for any whole k (also beyond 32 bits); NaN for NaN or Infinity.
function quadrant(k: number): number {
  return k - 4 * Math.floor(k / 4);
}

function sinOfNonNegative(x: number): number {
  if (x < TINY) return x;
  const { k, r } = reduce(x);
  const q = quadrant(k);
  if (q === 0) return sinKernel(r);
  if (q === 1) return cosKernel(r);
  if (q === 2) return -sinKernel(r);
  return -cosKernel(r);
}

function cosOfNonNegative(x: number): number {
  const { k, r } = reduce(x);
  const q = quadrant(k);
  if (q === 0) return cosKernel(r);
  if (q === 1) return -sinKernel(r);
  if (q === 2) return -cosKernel(r);
  return sinKernel(r);
}

export function sin(x: number): number {
  return x < 0 ? -sinOfNonNegative(-x) : sinOfNonNegative(x);
}

export function cos(x: number): number {
  return cosOfNonNegative(x < 0 ? -x : x);
}
