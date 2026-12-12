import { test } from 'node:test';
import assert from 'node:assert/strict';

import { MAX_CHAIN_NODES, PRESETS } from '../engine/presets.ts';
import { openDocument } from '../engine/render.ts';
import type { Texture } from '../engine/raster.ts';
import { codeOf, STRIP, swayPuppet, twoChainPuppet } from './helpers.ts';
import type { Fields } from './helpers.ts';

// The chains section as the engine reads it at open: kind 'pins' chains checked and kept, kind
// 'bones' accepted and ignored, anything wrong a bad_document naming 'chains' and the chain's id.

const TEXTURES = new Map<string, Texture>([['hair', STRIP]]);

function chainsOf(doc: Fields): Fields[] {
  return doc.chains as Fields[];
}

function edited(doc: Fields, edit: (doc: Fields) => void): Fields {
  edit(doc);
  return doc;
}

function refuses(doc: unknown, message: RegExp, label: string): void {
  assert.throws(() => openDocument(doc, TEXTURES), (error: unknown) => {
    assert.equal(codeOf(error), 'bad_document', `${label}: ${(error as Error).message}`);
    assert.match((error as Error).message, /chains/, label);
    assert.match((error as Error).message, message, label);
    return true;
  }, label);
}

test('a pins chain is kept with its nodes, its preset numbers and its seed', () => {
  const open = openDocument(swayPuppet(), TEXTURES);
  assert.equal(open.chains.length, 1);
  const [chain] = open.chains;
  assert.equal(chain.id, 'tail');
  assert.deepEqual(chain.nodes.map((pin) => pin.id), ['top', 'n1', 'n2', 'n3']);
  assert.deepEqual(chain.spec, { nodes: 4, params: { ...PRESETS.ahoge, wind: { ...PRESETS.ahoge.wind }, breath: { ...PRESETS.ahoge.breath } }, seed: 3 });
  assert.equal(chain.simulated, true);
  assert.deepEqual([...open.chainIds], ['tail']);

  const tuned = openDocument(swayPuppet({ preset: 'gale', params: { damping: 30, wind: { direction: 1.5 } }, seed: undefined }), TEXTURES);
  assert.equal(tuned.chains[0].spec.seed, 0, 'seed defaults to 0');
  assert.equal(tuned.chains[0].spec.params.damping, 30);
  assert.deepEqual(tuned.chains[0].spec.params.wind, { ...PRESETS.gale.wind, direction: 1.5 });
  const negative = openDocument(swayPuppet({ seed: -7 }), TEXTURES);
  assert.equal(negative.chains[0].spec.seed, -7);
});

test('two chains on two meshes; a fixed pin may be a root; bones chains are ids only; no chains section is no chains', () => {
  const open = openDocument(twoChainPuppet(), TEXTURES);
  assert.deepEqual(open.chains.map((chain) => [chain.id, chain.nodes.length, chain.simulated]), [['front', 3, true], ['back', 4, true]]);
  const fixedRoot = edited(swayPuppet(), (doc) => { (doc.pins as Fields[])[0].kind = 'fixed'; });
  assert.equal(openDocument(fixedRoot, TEXTURES).chains.length, 1);
  const bones = edited(swayPuppet(), (doc) => { chainsOf(doc).push({ id: 'arm', kind: 'bones', nodes: 'later', preset: 7 }); });
  const withBones = openDocument(bones, TEXTURES);
  assert.deepEqual(withBones.chains.map((chain) => chain.id), ['tail']);
  assert.deepEqual([...withBones.chainIds].sort(), ['arm', 'tail']);
  const none = edited(swayPuppet(), (doc) => { delete doc.chains; });
  assert.deepEqual(openDocument(none, TEXTURES).chains, []);
});

test('a chain on a hidden part is valid and not simulated', () => {
  const hidden = edited(twoChainPuppet(), (doc) => { (doc.parts as Fields[])[1].visible = false; });
  const open = openDocument(hidden, TEXTURES);
  assert.deepEqual(open.chains.map((chain) => [chain.id, chain.simulated]), [['front', true], ['back', false]]);
  // Still checked: a hidden chain of a fixed pin is refused like any other.
  refuses(edited(hidden, (doc) => { (doc.pins as Fields[])[5].kind = 'fixed'; }), /"back".*"rc"/, 'hidden and wrong');
});

test(`a chain may have up to ${MAX_CHAIN_NODES} nodes`, () => {
  const pins = (count: number): Fields[] => Array.from({ length: count }, (_, k) => ({ id: `p${k}`, mesh: 'm0', position: [32, 15 + 5 * k], kind: 'position' }));
  const long = (count: number): Fields => edited(swayPuppet(), (doc) => {
    doc.pins = pins(count);
    chainsOf(doc)[0].nodes = (doc.pins as Fields[]).map((pin) => pin.id);
  });
  assert.equal(openDocument(long(MAX_CHAIN_NODES), TEXTURES).chains[0].nodes.length, MAX_CHAIN_NODES);
  refuses(long(MAX_CHAIN_NODES + 1), /"tail".*2 to 10/, 'eleven nodes');
});

test('chains that break a rule are bad_document naming the chain', () => {
  const tail = (edit: (chain: Fields, doc: Fields) => void): Fields => edited(swayPuppet(), (doc) => edit(chainsOf(doc)[0], doc));
  const cases: [string, Fields, RegExp][] = [
    ['chains not a list', edited(swayPuppet(), (doc) => { doc.chains = { tail: {} }; }), /chains must be a list/],
    ['a chain that is not an object', edited(swayPuppet(), (doc) => { doc.chains = ['tail']; }), /chains item 1/],
    ['a chain without an id', tail((chain) => { delete chain.id; }), /chains item 1/],
    ['two chains with one id', edited(swayPuppet(), (doc) => { chainsOf(doc).push({ ...chainsOf(doc)[0], nodes: ['n3', 'top'] }); }), /"tail" appears twice/],
    ['an unknown kind', tail((chain) => { chain.kind = 'rope'; }), /"tail".*"rope"/],
    ['no kind', tail((chain) => { delete chain.kind; }), /"tail"/],
    ['nodes not a list', tail((chain) => { chain.nodes = 'top n1'; }), /"tail".*nodes/],
    ['one node', tail((chain) => { chain.nodes = ['top']; }), /"tail".*nodes/],
    ['a node that is not text', tail((chain) => { chain.nodes = ['top', 5]; }), /"tail".*5/],
    ['an unknown pin', tail((chain) => { chain.nodes = ['top', 'n1', 'elbow']; }), /"tail".*"elbow"/],
    ['a pin named like an Object method', tail((chain) => { chain.nodes = ['top', 'toString']; }), /"tail".*"toString"/],
    ['a pin twice', tail((chain) => { chain.nodes = ['top', 'n1', 'n1']; }), /"tail".*"n1"/],
    ['a fixed pin to move', tail((chain, doc) => { (doc.pins as Fields[])[2].kind = 'fixed'; }), /"tail".*"n2".*"fixed"/],
    ['seed not whole', tail((chain) => { chain.seed = 1.5; }), /"tail".*seed/],
    ['seed text', tail((chain) => { chain.seed = '1'; }), /"tail".*seed/],
    ['seed beyond 2^53', tail((chain) => { chain.seed = 2 ** 60; }), /"tail".*seed/],
    ['an unknown preset', tail((chain) => { chain.preset = 'windy'; }), /"tail".*"windy"/],
    ['no preset', tail((chain) => { delete chain.preset; }), /"tail".*preset/],
    ['params out of range', tail((chain) => { chain.params = { stiffness: -1 }; }), /"tail".*stiffness/],
    ['an unknown param', tail((chain) => { chain.params = { colour: 1 }; }), /"tail".*colour/],
    ['params not an object', tail((chain) => { chain.params = [1]; }), /"tail".*params/],
  ];
  for (const [label, doc, message] of cases) refuses(doc, message, label);
});

test('chains are refused across meshes, a pin moved by two chains, and a moved pin as another chain\'s root', () => {
  refuses(twoChainPuppet({ nodes: ['la', 'lb', 'ra'] }), /"front".*"mL".*"mR"/, 'two meshes');
  const twice = edited(twoChainPuppet(), (doc) => { chainsOf(doc).push({ id: 'again', kind: 'pins', nodes: ['ra', 'rc'], preset: 'inertia' }); });
  refuses(twice, /"rc".*"back".*"again"/, 'moved by two chains');
  const onlyRoot = edited(twoChainPuppet(), (doc) => {
    doc.pins = [...(doc.pins as Fields[]), { id: 're', mesh: 'mR', position: [64, 66], kind: 'position' }];
    chainsOf(doc).push({ id: 'twig', kind: 'pins', nodes: ['rd', 're'], preset: 'inertia' });
  });
  refuses(onlyRoot, /"twig".*"rd".*"back"/, 'starts at a pin another chain moves');
  // Two chains may share a root.
  const shared = edited(twoChainPuppet(), (doc) => {
    doc.pins = [...(doc.pins as Fields[]), { id: 're', mesh: 'mR', position: [64, 66], kind: 'position' }];
    chainsOf(doc).push({ id: 'twig', kind: 'pins', nodes: ['ra', 're'], preset: 'inertia' });
  });
  assert.deepEqual(openDocument(shared, TEXTURES).chains.map((chain) => chain.id), ['front', 'back', 'twig']);
});
