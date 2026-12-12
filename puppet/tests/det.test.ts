import { test } from 'node:test';
import assert from 'node:assert/strict';

import { cos, sin } from '../engine/det.ts';

// [x, sin(x), cos(x)] for the double x, computed once with mpmath at 400-bit precision and rounded
// to 17 significant digits (an independent method; Math.sin is not used, it differs between
// platforms). The arguments cover all four quadrants for both signs, the ends of [-1000, 1000],
// tiny arguments and near-multiples of pi (314.159, 355, 710) where reduction errors would show.
const TABLE: Array<[number, number, number]> = [
  [1e-300, 1e-300, 1],
  [1e-08, 1e-08, 1],
  [0.1, 0.099833416646828155, 0.99500416527802582],
  [0.5, 0.47942553860420301, 0.87758256189037276],
  [0.7853981633974483, 0.70710678118654746, 0.70710678118654757],
  [1, 0.8414709848078965, 0.54030230586813977],
  [1.5707963267948966, 1, 6.123233995736766e-17],
  [2, 0.90929742682568171, -0.41614683654714241],
  [2.5, 0.59847214410395655, -0.8011436155469337],
  [3, 0.14112000805986721, -0.98999249660044542],
  [3.141592653589793, 1.2246467991473532e-16, -1],
  [4, -0.7568024953079282, -0.65364362086361194],
  [4.75, -0.99929278897537799, 0.037602152887976553],
  [5.5, -0.70554032557039192, 0.70866977429125999],
  [6.283185307179586, -2.4492935982947064e-16, 1],
  [7, 0.65698659871878906, 0.7539022543433046],
  [10, -0.54402111088936977, -0.83907152907645244],
  [12.5, -0.066321897351200684, 0.99779827917858066],
  [33.3, 0.9513287387867827, -0.3081779206211071],
  [100, -0.50636564110975879, 0.86231887228768389],
  [255.5, -0.85781083992165319, -0.51396552696937559],
  [314.159, -0.0002653589762178058, 0.99999996479230624],
  [355, -3.0144353359488451e-05, -0.99999999954565899],
  [500, -0.46777180532247614, -0.88384927343147801],
  [710, 6.0288706691585265e-05, 0.99999999818263596],
  [777.25, -0.95703971596468607, -0.28995686242307328],
  [999.999, 0.82631674810971922, 0.56320567450388748],
  [1000, 0.82687954053200252, 0.56237907629070294],
  [-0.3, -0.29552020666133955, 0.95533648912560598],
  [-1.25, -0.9489846193555862, 0.31532236239526867],
  [-2.75, -0.38166099205233167, -0.92430237863246356],
  [-4.4, 0.95160207388951601, -0.30733286997841935],
  [-5.9, 0.37387666483023602, 0.92747843074403591],
  [-42.42, 0.99996388221650756, 0.0084990742137405848],
  [-123.456, 0.80393736857282394, -0.5947139710921574],
  [-355, 3.0144353359488451e-05, -0.99999999954565899],
  [-600.6, 0.52762573990574235, -0.84947694411850749],
  [-876.5, -0.0043503378301876228, -0.99999053723560971],
  [-999.5, -0.45603617400440466, 0.88996123960508777],
  [-1000, -0.82687954053200252, 0.56237907629070294],
];

// 20001 evenly spaced arguments over [-1000, 1000].
function sweep(): number[] {
  const xs: number[] = [];
  for (let i = -10000; i <= 10000; i++) xs.push(i / 10);
  return xs;
}

test('sin and cos are within 1e-12 of the high-precision reference values', () => {
  assert.equal(TABLE.length, 40);
  for (const [x, s, c] of TABLE) {
    const sx = sin(x);
    const cx = cos(x);
    assert.ok(Math.abs(sx - s) <= 1e-12, `sin(${x}) = ${sx}, reference ${s}`);
    assert.ok(Math.abs(cx - c) <= 1e-12, `cos(${x}) = ${cx}, reference ${c}`);
  }
});

test('sin(0) is exactly 0 and cos(0) is exactly 1', () => {
  // assert.equal compares with Object.is, so the sign of zero counts: sin(-0) is -0, as for Math.sin.
  assert.equal(sin(0), 0);
  assert.equal(cos(0), 1);
  assert.equal(sin(-0), -0);
  assert.equal(cos(-0), 1);
});

test('sin is odd and cos is even, exactly (bit for bit), over [-1000, 1000]', () => {
  for (const x of sweep()) {
    assert.equal(sin(-x), -sin(x), `sin(-${x})`);
    assert.equal(cos(-x), cos(x), `cos(-${x})`);
  }
  for (const [x] of TABLE) {
    assert.equal(sin(-x), -sin(x), `sin(-${x})`);
    assert.equal(cos(-x), cos(x), `cos(-${x})`);
  }
});

test('sin^2 + cos^2 stays within 1e-15 of 1 over [-1000, 1000]', () => {
  for (const x of sweep()) {
    const s = sin(x);
    const c = cos(x);
    assert.ok(Math.abs(s * s + c * c - 1) <= 1e-15, `x = ${x}: ${s * s + c * c}`);
  }
});

test('a quarter turn moves cos onto sin: sin(x + pi/2) = cos(x) within 1e-12', () => {
  // 1.5707963267948966 is the double nearest pi/2; it is 6.1e-17 short, far below the tolerance.
  for (const x of sweep()) {
    assert.ok(Math.abs(sin(x + 1.5707963267948966) - cos(x)) <= 1e-12, `x = ${x}`);
  }
});

test('a non-finite argument gives NaN', () => {
  for (const x of [NaN, Infinity, -Infinity]) {
    assert.ok(Number.isNaN(sin(x)), `sin(${x})`);
    assert.ok(Number.isNaN(cos(x)), `cos(${x})`);
  }
});
