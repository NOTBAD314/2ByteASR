import { test } from 'node:test';
import assert from 'node:assert/strict';

import { PRESET_IDS, PRESETS, driven, resolveParams } from '../engine/presets.ts';
import type { ChainParams } from '../engine/presets.ts';
import { codeOf } from './helpers.ts';

function assertBadDocument(run: () => unknown, what: string): void {
  assert.throws(run, (error: unknown) => {
    assert.equal(codeOf(error), 'bad_document', what);
    return true;
  }, what);
}

// Inclusive ranges from the plan; a value just outside each end must be refused.
const RANGES: Array<[string, number, number]> = [
  ['stiffness', 0, 5000],
  ['damping', 0.1, 100],
  ['gravity', -50, 50],
  ['wind.strength', 0, 50],
  ['wind.frequency', 0.01, 20],
  ['wind.gust', 0, 1],
  ['breath.period_s', 0.5, 60],
  ['breath.amplitude', 0, 0.5],
  ['stretch', 0, 1],
  ['falloff', 0, 0.95],
  ['settle_s', 0.1, 30],
];

// {a: {b: value}} for the path 'a.b'.
function override(path: string, value: unknown): Record<string, unknown> {
  const [head, tail] = path.split('.');
  return tail === undefined ? { [head]: value } : { [head]: { [tail]: value } };
}

function field(params: ChainParams, path: string): unknown {
  const [head, tail] = path.split('.');
  const value = (params as unknown as Record<string, unknown>)[head];
  return tail === undefined ? value : (value as Record<string, unknown>)[tail];
}

test('the seven presets are listed in order and each resolves to itself', () => {
  assert.deepEqual([...PRESET_IDS], ['breeze', 'gale', 'long_hair', 'ahoge', 'skirt', 'breath', 'inertia']);
  assert.deepEqual(Object.keys(PRESETS).sort(), [...PRESET_IDS].sort());
  for (const id of PRESET_IDS) {
    assert.deepEqual(resolveParams(id, undefined), PRESETS[id], id);
    assert.deepEqual(resolveParams(id, {}), PRESETS[id], id);
    // Every preset value is inside the ranges resolveParams enforces.
    assert.deepEqual(resolveParams(id, PRESETS[id]), PRESETS[id], id);
  }
});

test('presets are frozen and resolveParams returns a fresh copy', () => {
  assert.ok(Object.isFrozen(PRESETS) && Object.isFrozen(PRESET_IDS));
  for (const id of PRESET_IDS) {
    assert.ok(Object.isFrozen(PRESETS[id]) && Object.isFrozen(PRESETS[id].wind) && Object.isFrozen(PRESETS[id].breath), id);
    const copy = resolveParams(id, {});
    assert.notEqual(copy, PRESETS[id]);
    assert.notEqual(copy.wind, PRESETS[id].wind);
    assert.notEqual(copy.breath, PRESETS[id].breath);
  }
});

test('wind and breath are the permanent drives; the other presets have none', () => {
  const drives = PRESET_IDS.filter((id) => driven(PRESETS[id]));
  assert.deepEqual(drives, ['breeze', 'gale', 'breath']);
  assert.ok(PRESETS.breeze.wind.strength > 0 && PRESETS.gale.wind.strength > PRESETS.breeze.wind.strength);
  assert.ok(PRESETS.breath.breath.period_s > 0 && PRESETS.breath.breath.amplitude > 0 && PRESETS.breath.wind.strength === 0);
  // Breath with either part zero is off.
  assert.equal(driven(resolveParams('breath', { breath: { amplitude: 0 } })), false);
  assert.equal(driven(resolveParams('breath', { breath: { period_s: 0 } })), false);
});

test('params override any subset, nested wind and breath fields one by one', () => {
  const resolved = resolveParams('gale', { stiffness: 12.5, wind: { gust: 0.25 }, breath: { period_s: 3, amplitude: 0.1 } });
  assert.equal(resolved.stiffness, 12.5);
  assert.equal(resolved.wind.gust, 0.25);
  assert.equal(resolved.wind.strength, PRESETS.gale.wind.strength);
  assert.equal(resolved.wind.direction, PRESETS.gale.wind.direction);
  assert.equal(resolved.wind.frequency, PRESETS.gale.wind.frequency);
  assert.deepEqual(resolved.breath, { period_s: 3, amplitude: 0.1 });
  assert.equal(resolved.damping, PRESETS.gale.damping);
  assert.equal(resolved.settle_s, PRESETS.gale.settle_s);
  assert.deepEqual(resolveParams('inertia', { wind: {} }), PRESETS.inertia);
  // The direction is any finite angle.
  assert.equal(resolveParams('breeze', { wind: { direction: -7.5 } }).wind.direction, -7.5);
  // Breath period 0 (off) is allowed below the 0.5 s minimum.
  assert.equal(resolveParams('breath', { breath: { period_s: 0 } }).breath.period_s, 0);
});

test('each range accepts its ends and refuses values just outside', () => {
  for (const [path, low, high] of RANGES) {
    assert.equal(field(resolveParams('breeze', override(path, low)), path), low, `${path} = ${low}`);
    assert.equal(field(resolveParams('breeze', override(path, high)), path), high, `${path} = ${high}`);
    const step = Math.max(1e-9, (high - low) * 1e-6);
    assertBadDocument(() => resolveParams('breeze', override(path, low - step)), `${path} below ${low}`);
    assertBadDocument(() => resolveParams('breeze', override(path, high + step)), `${path} above ${high}`);
  }
  assertBadDocument(() => resolveParams('breath', { breath: { period_s: 0.25 } }), 'breath.period_s between 0 and 0.5');
});

test('unknown presets, unknown fields, wrong shapes and non-finite values are refused', () => {
  for (const preset of ['nope', 'Breeze', '', 3, null, undefined, {}, ['breeze']]) {
    assertBadDocument(() => resolveParams(preset, {}), `preset ${JSON.stringify(preset)}`);
  }
  for (const params of [null, [], 3, 'stiffness', true]) {
    assertBadDocument(() => resolveParams('skirt', params), `params ${JSON.stringify(params)}`);
  }
  for (const params of [{ stifness: 3 }, { wind: { speed: 1 } }, { breath: { rate: 1 } }, { preset: 'gale' }, { wind: 3 }, { breath: null },
    { wind: [] }, { constructor: 1 }, { toString: 1 }, { wind: { hasOwnProperty: 1 } }]) {
    assertBadDocument(() => resolveParams('skirt', params), `params ${JSON.stringify(params)}`);
  }
  for (const value of [NaN, Infinity, -Infinity, '3', true, null, [1], {}]) {
    for (const path of ['stiffness', 'wind.direction', 'breath.amplitude', 'settle_s']) {
      assertBadDocument(() => resolveParams('long_hair', override(path, value)), `${path} = ${String(value)}`);
    }
  }
});
