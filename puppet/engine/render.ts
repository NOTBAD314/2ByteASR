// A puppet frame: a version-1 2bpuppet document, its textures and a pose, drawn as straight-alpha
// BGRA bytes, top row first. Pure: no I/O and no state outside the OpenDocument, so the bytes depend
// only on (document, textures, width, height, pose, deform). The caches an OpenDocument keeps
// (generated meshes, prepared ARAP solvers, a solver that could not be prepared) never change a
// byte: rendering pose A, then B, then A gives A's bytes again.
//
// The document. twobyteasr/puppet/document.py checks the whole of version 1; the engine checks what
// it draws with and answers bad_document, naming the section and the id, for anything it cannot draw:
//   canvas {width, height}         rest-pose canvas pixels, origin top left, y down
//   stage {x, y, width, height}    the part of the canvas a frame shows
//   textures [{id, width, height}] each comes with a decoded texture of exactly that size
//   parts [{id, texture, rect: [x, y, w, h], order, visible}]  the whole texture is mapped onto rect
//   meshes [{id, part, vertices, uvs, triangles, generator}]   at most one mesh per part
//   pins [{id, mesh, position: [x, y], kind}]                  'position', 'fixed' or 'bend'
//   chains [{id, kind, nodes, preset, params?, seed?}]         optional; sway chains (sim.ts)
// Not read: name, origin, tags, a pin's stiffness, and the sections of later phases.
//
// Chains. kind 'bones' (a later phase) is accepted and only its id is kept. kind 'pins': nodes are 2
// to MAX_CHAIN_NODES distinct pins of one mesh, nodes[0] the root and every other a 'position' or
// 'bend' pin; a pin is moved by at most one chain and a moved pin is no chain's root; seed is a whole
// number within +-2^53 (default 0); preset and params go through presets.ts's resolveParams. Anything
// else is bad_document naming chains and the chain's id. A chain on a part that is not visible is
// valid and not simulated. renderFrame never sways anything: sim.ts steps the chains and hands
// drawFrame the pose with the chains' pins moved.
//
// A part's triangles:
//   no mesh         its rect as two triangles, uvs at the texture's corners
//   stored mesh     non-empty vertices: vertices in canvas pixels and uvs in texture pixels (pixel
//                   (i, j) is the square [i, i+1] x [j, j+1], as in raster.ts), triangles as index
//                   triples, used as they are
//   generated mesh  empty vertices and generator {kind: 'alpha_contour', threshold, spacing,
//                   simplify}: generateMesh over the texture's alpha, anchored at this mesh's pins
//                   (their positions taken into texture pixels through rect), then mapped onto the
//                   canvas through rect
// When a mesh's uvs reach outside the texture and the texture's border is not fully transparent,
// the part is drawn from a copy of the texture with a transparent one-texel border (uvs shifted by
// one), so that clamped sampling gives transparency outside the picture instead of smearing its
// edge outwards. Generated meshes reach ceil(simplify) + 1 px past their inside pixels, and so past
// the texture's edge when the picture touches it. With a transparent border nothing changes.
//
// Pins bind to the nearest vertex of their mesh (the lowest index on a tie), resolved at open; two
// pins on one vertex are bad_document. A pin's vertex moves by the pin's displacement: its target is
// its rest position plus (pose x, y) - pin position, so a pin named at its rest position, or not
// named, holds its vertex exactly where it is. On a generated mesh the vertex is at the pin.
//
// The pose: {root?: {x, y, rotation, scale}, pins?: {<pin id>: {x, y, rotation?, scale?}}}, angles in
// radians, positive turning clockwise on screen; rotation defaults to 0 and scale to 1. Unknown
// fields, unknown pin ids, numbers that are not finite and other shapes are bad_pose. The pose of a
// fixed pin is checked but not read; a position pin's rotation and scale are not read.
//   deform 'arap'  arap.ts: the solver of every visible mesh with a pin that is not fixed is prepared
//                  when the document is opened (on a large mesh that takes far longer than solving a
//                  frame) and kept; pins it cannot solve (a bend pin's one-ring holding another pin, a
//                  piece held at one vertex) do not stop the open: they are bad_document from the
//                  first render that needs the solver on
//   deform 'mls'   mls.ts with the pins' vertices at rest and at their targets as control points;
//                  MLS reads no rotation or scale, so a bend pin acts as a position pin
// A mesh none of whose pins has moved (for 'arap' a bend pin with rotation 0 and scale 1 has not;
// for 'mls' only positions count) is drawn at rest without solving, so a pose with every pin at rest
// draws exactly the undeformed picture.
// root comes after the deformation: about the canvas centre c, p -> c + scale turn(rotation) (p - c)
// + (x, y). Root (0, 0, 0, 1) is skipped.
//
// Output: canvas point p is output pixel (p - stage.xy) * (width / stage.width, height / stage.height).
// Visible parts are drawn in ascending order (ties in document order) with opacity 1. Sizes: width
// and height 1..8192 and width * height at most 33,177,600 (8K UHD), else too_large.
import { prepare, solve } from './arap.ts';
import type { Pin, PinPose, Solver } from './arap.ts';
import { cos, sin } from './det.ts';
import { codeOf, engineError, messageOf } from './errors.ts';
import type { EngineError } from './errors.ts';
import { generateMesh } from './mesh.ts';
import { mlsRigid } from './mls.ts';
import type { ChainSpec } from './physics.ts';
import { MAX_CHAIN_NODES, resolveParams } from './presets.ts';
import { clearBox, createSurface, drawMesh, toBgra8, unionBox } from './raster.ts';
import type { Box, Surface, Texture } from './raster.ts';
import { DOCUMENT_VERSION } from './version.ts';

const MAX_SIDE = 8192;
const MAX_PIXELS = 33177600; // 7680 x 4320
const KEEP_PIXELS = 1920 * 1080; // the largest frame whose surface a Scratch keeps (33 MB of floats)

type Fields = Record<string, unknown>;
type PinKind = Pin['kind'];

export type BoundPin = {
  id: string;
  kind: PinKind;
  x: number; // pin position, canvas pixels
  y: number;
  vertex: number;
  vx: number; // rest position of its vertex
  vy: number;
};

// A sway chain of kind 'pins' (sim.ts steps it): nodes[0] the root, never simulated.
export type Chain = {
  readonly id: string;
  readonly nodes: ReadonlyArray<BoundPin>;
  readonly spec: ChainSpec;
  readonly simulated: boolean; // false for a chain on a part that is not visible
};

type ChainItem = { id: string; nodes: string[]; spec: ChainSpec; simulated: boolean };

type MeshState = {
  id: string;
  pins: BoundPin[]; // document order
  solver: Solver | null;
  failure: EngineError | null; // why the solver cannot be prepared, once known
};

type Part = {
  order: number;
  index: number;
  texture: Texture;
  uvs: Float64Array;
  rest: Float64Array; // canvas pixels
  triangles: Uint32Array;
  mesh: MeshState | null;
};

type Counts = { meshes: number; vertices: number; triangles: number; pins: number };

// Everything renderFrame needs from an opened document. Callers treat it as opaque.
export type OpenDocument = {
  readonly parts: ReadonlyArray<Part>; // visible parts in drawing order
  readonly pins: ReadonlyMap<string, BoundPin>;
  readonly chains: ReadonlyArray<Chain>; // the 'pins' chains in document order
  readonly chainIds: ReadonlySet<string>; // every chain's id, 'bones' chains included
  readonly centreX: number;
  readonly centreY: number;
  readonly stageX: number;
  readonly stageY: number;
  readonly stageWidth: number;
  readonly stageHeight: number;
  readonly counts: Counts;
};

export type Target = { x: number; y: number; rotation: number; scale: number };
export type Root = { c: number; s: number; x: number; y: number }; // c = scale cos, s = scale sin

function isFields(value: unknown): value is Fields {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

function finite(value: unknown): value is number {
  return typeof value === 'number' && Number.isFinite(value);
}

function quote(text: unknown): string {
  return typeof text === 'string' ? JSON.stringify(text) : String(text);
}

function badDocument(message: string): EngineError {
  return engineError('bad_document', message);
}

function badPose(message: string): EngineError {
  return engineError('bad_pose', message);
}

// ---------------------------------------------------------------- opening

function section(document: Fields, key: string): unknown[] {
  const value = document[key];
  if (!Array.isArray(value)) throw badDocument(`the document's ${key} must be a list`);
  return value;
}

// The items of a list section, each an object with a non-empty string id not used before.
function items(document: Fields, key: string): Fields[] {
  const seen = new Set<string>();
  return section(document, key).map((item, index) => {
    if (!isFields(item)) throw badDocument(`${key} item ${index + 1} must be an object`);
    const id = item.id;
    if (typeof id !== 'string' || id === '') throw badDocument(`${key} item ${index + 1} needs an id that is non-empty text`);
    if (seen.has(id)) throw badDocument(`${key} ${quote(id)} appears twice`);
    seen.add(id);
    return item;
  });
}

function positive(value: unknown): value is number {
  return finite(value) && value > 0;
}

function box(document: Fields, key: string, withOrigin: boolean): { x: number; y: number; width: number; height: number } {
  const value = document[key];
  if (!isFields(value)) throw badDocument(`the document's ${key} must be an object`);
  if (!positive(value.width) || !positive(value.height)) throw badDocument(`the document's ${key} needs a positive finite width and height`);
  if (withOrigin && (!finite(value.x) || !finite(value.y))) throw badDocument(`the document's ${key} needs a finite x and y`);
  return { x: withOrigin ? value.x as number : 0, y: withOrigin ? value.y as number : 0, width: value.width, height: value.height };
}

function numbers(value: unknown, what: string): number[] {
  if (!Array.isArray(value) || !value.every(finite)) throw badDocument(`${what} must be a list of finite numbers`);
  return value as number[];
}

function checkHeader(document: unknown): Fields {
  if (!isFields(document)) throw badDocument('the document must be a JSON object');
  if (document.format !== '2bpuppet') throw badDocument(`the document's format must be "2bpuppet", not ${quote(document.format)}`);
  const version = document.version;
  if (typeof version !== 'number' || !Number.isInteger(version) || version < 1) {
    throw badDocument(`the document's version must be a whole number of at least 1, not ${quote(version)}`);
  }
  if (version > DOCUMENT_VERSION) {
    throw engineError('newer_document', `the document is version ${version}; this engine reads up to version ${DOCUMENT_VERSION}`);
  }
  return document;
}

function alphaOf(texture: Texture): Uint8Array {
  const alpha = new Uint8Array(texture.width * texture.height);
  for (let i = 0; i < alpha.length; i++) alpha[i] = texture.rgba[4 * i + 3];
  return alpha;
}

function borderIsClear(texture: Texture): boolean {
  const { width, height, rgba } = texture;
  for (let x = 0; x < width; x++) {
    if (rgba[4 * x + 3] !== 0 || rgba[4 * ((height - 1) * width + x) + 3] !== 0) return false;
  }
  for (let y = 0; y < height; y++) {
    if (rgba[4 * y * width + 3] !== 0 || rgba[4 * (y * width + width - 1) + 3] !== 0) return false;
  }
  return true;
}

// The texture with a transparent one-texel border, and the uvs moved onto it.
function withClearBorder(texture: Texture, uvs: Float64Array): { texture: Texture; uvs: Float64Array } {
  const width = texture.width + 2;
  const rgba = new Uint8Array(width * (texture.height + 2) * 4);
  const row = texture.width * 4;
  for (let y = 0; y < texture.height; y++) rgba.set(texture.rgba.subarray(y * row, y * row + row), ((y + 1) * width + 1) * 4);
  const moved = new Float64Array(uvs.length);
  for (let i = 0; i < uvs.length; i++) moved[i] = uvs[i] + 1;
  return { texture: { width, height: texture.height + 2, rgba }, uvs: moved };
}

function reachesOutside(uvs: Float64Array, width: number, height: number): boolean {
  for (let i = 0; i < uvs.length; i += 2) {
    if (uvs[i] < 0 || uvs[i] > width || uvs[i + 1] < 0 || uvs[i + 1] > height) return true;
  }
  return false;
}

function storedMesh(mesh: Fields, label: string): { rest: Float64Array; uvs: Float64Array; triangles: Uint32Array } {
  const vertices = numbers(mesh.vertices, `${label} vertices`);
  const uvs = numbers(mesh.uvs, `${label} uvs`);
  if (vertices.length % 2 !== 0 || uvs.length !== vertices.length) {
    throw badDocument(`${label} needs as many uvs as vertices, in x, y pairs (it has ${vertices.length} and ${uvs.length})`);
  }
  const triangles = mesh.triangles;
  if (!Array.isArray(triangles) || triangles.length % 3 !== 0) throw badDocument(`${label} triangles must be a list of index triples`);
  const count = vertices.length / 2;
  for (const index of triangles) {
    if (typeof index !== 'number' || !Number.isInteger(index) || index < 0 || index >= count) {
      throw badDocument(`${label} has the triangle index ${quote(index)}, but only ${count} vertices`);
    }
  }
  return { rest: Float64Array.from(vertices), uvs: Float64Array.from(uvs), triangles: Uint32Array.from(triangles as number[]) };
}

function generatedMesh(mesh: Fields, label: string, texture: Texture, rect: number[], pins: Fields[]): { rest: Float64Array; uvs: Float64Array; triangles: Uint32Array } {
  const generator = mesh.generator;
  if (!isFields(generator)) throw badDocument(`${label} has no vertices and no generator`);
  if (generator.kind !== 'alpha_contour') throw badDocument(`${label} has an unknown generator kind ${quote(generator.kind)}`);
  const [left, top, width, height] = rect;
  const kx = width / texture.width;
  const ky = height / texture.height;
  const anchors = new Float64Array(2 * pins.length);
  pins.forEach((pin, k) => {
    const position = pin.position as number[];
    anchors[2 * k] = (position[0] - left) / kx;
    anchors[2 * k + 1] = (position[1] - top) / ky;
  });
  let generated;
  try {
    generated = generateMesh(alphaOf(texture), texture.width, texture.height, {
      threshold: generator.threshold as number, spacing: generator.spacing as number, simplify: generator.simplify as number, anchors,
    });
  } catch (error) {
    const which = pins.length > 0 ? ` (the anchors, counted from 0, are this mesh's pins ${pins.map((pin) => quote(pin.id)).join(', ')})` : '';
    const code = codeOf(error);
    if (code === 'too_large') throw engineError('too_large', `${label} cannot be generated: ${messageOf(error)}`);
    throw badDocument(`${label} cannot be generated: ${messageOf(error)}${code === 'bad_mesh' ? which : ''}`);
  }
  const rest = new Float64Array(generated.vertices.length);
  for (let i = 0; i < rest.length; i += 2) {
    rest[i] = left + generated.vertices[i] * kx;
    rest[i + 1] = top + generated.vertices[i + 1] * ky;
  }
  return { rest, uvs: generated.uvs, triangles: generated.triangles };
}

// Each pin on the nearest vertex of the mesh; two on one vertex are refused.
function bindPins(meshId: string, pins: Fields[], rest: Float64Array): BoundPin[] {
  const count = rest.length / 2;
  const holder = new Map<number, string>();
  return pins.map((pin) => {
    const id = pin.id as string;
    const [x, y] = pin.position as number[];
    if (count === 0) throw badDocument(`pin ${quote(id)} is on mesh ${quote(meshId)}, which has no vertices`);
    let best = 0;
    let bestDistance = Infinity;
    for (let v = 0; v < count; v++) {
      const dx = rest[2 * v] - x;
      const dy = rest[2 * v + 1] - y;
      const distance = dx * dx + dy * dy;
      if (distance < bestDistance) {
        bestDistance = distance;
        best = v;
      }
    }
    const other = holder.get(best);
    if (other !== undefined) {
      throw badDocument(`pins ${quote(other)} and ${quote(id)} of mesh ${quote(meshId)} both bind to vertex ${best} at (${rest[2 * best]}, ${rest[2 * best + 1]}); move one of them`);
    }
    holder.set(best, id);
    return { id, kind: pin.kind as PinKind, x, y, vertex: best, vx: rest[2 * best], vy: rest[2 * best + 1] };
  });
}

// The chains section (absent: no chains). 'bones' chains are only ids; 'pins' chains are checked
// against the document's pins (kind and mesh, from the pin items) and, across chains, for a pin moved
// by two chains or moved by one and the root of another.
function readChains(document: Fields, pinItems: Map<string, Fields>, visibleMesh: Map<string, boolean>): { chains: ChainItem[]; ids: Set<string> } {
  const list = document.chains === undefined ? [] : items(document, 'chains');
  const ids = new Set<string>();
  const chains: ChainItem[] = [];
  for (const chain of list) {
    const id = chain.id as string;
    const label = `chains ${quote(id)}`;
    ids.add(id);
    if (chain.kind === 'bones') continue;
    if (chain.kind !== 'pins') throw badDocument(`${label} has the kind ${quote(chain.kind)}; it must be "pins" or "bones"`);
    const nodes = chain.nodes;
    if (!Array.isArray(nodes) || nodes.length < 2 || nodes.length > MAX_CHAIN_NODES) {
      throw badDocument(`${label} needs nodes: a list of 2 to ${MAX_CHAIN_NODES} pin ids, the root first`);
    }
    const seen = new Set<string>();
    let mesh: unknown;
    nodes.forEach((node: unknown, index: number) => {
      const pin = typeof node === 'string' ? pinItems.get(node) : undefined;
      if (pin === undefined) throw badDocument(`${label}: node ${index + 1} is ${quote(node)}, which is not a pin of the document`);
      if (seen.has(node as string)) throw badDocument(`${label} lists the pin ${quote(node)} twice`);
      seen.add(node as string);
      if (index === 0) {
        mesh = pin.mesh;
      } else if (pin.mesh !== mesh) {
        throw badDocument(`${label}: its pins must be on one mesh, but ${quote(nodes[0])} is on ${quote(mesh)} and ${quote(node)} on ${quote(pin.mesh)}`);
      }
      if (index > 0 && pin.kind !== 'position' && pin.kind !== 'bend') {
        throw badDocument(`${label}: the pin ${quote(node)} is ${quote(pin.kind)}; a chain moves only "position" and "bend" pins (every node but the first)`);
      }
    });
    const seed = chain.seed === undefined ? 0 : chain.seed;
    if (typeof seed !== 'number' || !Number.isSafeInteger(seed)) throw badDocument(`${label} needs a seed that is a whole number within ±2^53, not ${quote(seed)}`);
    let params;
    try {
      params = resolveParams(chain.preset, chain.params);
    } catch (error) {
      if (codeOf(error) !== 'bad_document') throw error;
      throw badDocument(`${label}: ${messageOf(error)}`);
    }
    chains.push({ id, nodes: nodes as string[], spec: { nodes: nodes.length, params, seed }, simulated: visibleMesh.get(mesh as string) === true });
  }
  const movedBy = new Map<string, string>();
  for (const chain of chains) {
    for (const node of chain.nodes.slice(1)) {
      const other = movedBy.get(node);
      if (other !== undefined) throw badDocument(`the pin ${quote(node)} is moved by chains ${quote(other)} and ${quote(chain.id)}; a pin is moved by at most one chain`);
      movedBy.set(node, chain.id);
    }
  }
  for (const chain of chains) {
    const other = movedBy.get(chain.nodes[0]);
    if (other !== undefined) throw badDocument(`chains ${quote(chain.id)} starts at the pin ${quote(chain.nodes[0])}, which chains ${quote(other)} moves; a moved pin cannot be a root`);
  }
  return { chains, ids };
}

export function openDocument(document: unknown, textures: Map<string, Texture>): OpenDocument {
  const doc = checkHeader(document);
  const canvas = box(doc, 'canvas', false);
  const stage = box(doc, 'stage', true);
  const textureItems = items(doc, 'textures');
  const partItems = items(doc, 'parts');
  const meshItems = items(doc, 'meshes');
  const pinItems = items(doc, 'pins');

  const declared = new Map<string, Fields>();
  for (const texture of textureItems) {
    if (!positive(texture.width) || !positive(texture.height)) throw badDocument(`textures ${quote(texture.id)} needs a positive finite width and height`);
    declared.set(texture.id as string, texture);
  }
  const partIds = new Set<string>();
  for (const part of partItems) {
    const label = `parts ${quote(part.id)}`;
    if (typeof part.texture !== 'string' || !declared.has(part.texture)) throw badDocument(`${label} refers to the texture ${quote(part.texture)}, which the document does not have`);
    const rect = part.rect;
    if (!Array.isArray(rect) || rect.length !== 4 || !rect.every(finite) || !(rect[2] > 0) || !(rect[3] > 0)) {
      throw badDocument(`${label} needs rect [x, y, width, height]: four finite numbers, width and height positive`);
    }
    if (!finite(part.order)) throw badDocument(`${label} needs a finite order`);
    if (typeof part.visible !== 'boolean') throw badDocument(`${label} needs visible true or false`);
    partIds.add(part.id as string);
  }
  const meshOfPart = new Map<string, Fields>();
  for (const mesh of meshItems) {
    const label = `meshes ${quote(mesh.id)}`;
    if (typeof mesh.part !== 'string' || !partIds.has(mesh.part)) throw badDocument(`${label} refers to the part ${quote(mesh.part)}, which the document does not have`);
    const earlier = meshOfPart.get(mesh.part);
    if (earlier) throw badDocument(`parts ${quote(mesh.part)} has two meshes, ${quote(earlier.id)} and ${quote(mesh.id)}; a part has at most one`);
    meshOfPart.set(mesh.part, mesh);
  }
  const pinsOfMesh = new Map<string, Fields[]>(meshItems.map((mesh) => [mesh.id as string, []]));
  for (const pin of pinItems) {
    const label = `pins ${quote(pin.id)}`;
    const list = typeof pin.mesh === 'string' ? pinsOfMesh.get(pin.mesh) : undefined;
    if (!list) throw badDocument(`${label} refers to the mesh ${quote(pin.mesh)}, which the document does not have`);
    const position = pin.position;
    if (!Array.isArray(position) || position.length !== 2 || !position.every(finite)) throw badDocument(`${label} needs position [x, y]: two finite numbers`);
    if (pin.kind !== 'position' && pin.kind !== 'fixed' && pin.kind !== 'bend') {
      throw badDocument(`${label} has the kind ${quote(pin.kind)}; it must be "position", "fixed" or "bend"`);
    }
    list.push(pin);
  }
  const visiblePart = new Map(partItems.map((part) => [part.id as string, part.visible === true]));
  const visibleMesh = new Map(meshItems.map((mesh) => [mesh.id as string, visiblePart.get(mesh.part as string) === true]));
  const chainItems = readChains(doc, new Map(pinItems.map((pin) => [pin.id as string, pin])), visibleMesh);

  for (const id of [...textures.keys()].sort()) {
    if (!declared.has(id)) throw engineError('bad_texture', `texture ${quote(id)} was given, but the document has no such texture`);
  }
  const used = new Map<string, Texture>();
  for (const part of partItems) {
    const id = part.texture as string;
    const texture = textures.get(id);
    if (!texture) throw engineError('bad_texture', `texture ${quote(id)} of parts ${quote(part.id)} was not given`);
    const entry = declared.get(id) as Fields;
    if (texture.width !== entry.width || texture.height !== entry.height) {
      throw engineError('bad_texture', `texture ${quote(id)} is ${texture.width} x ${texture.height} px, but the document says ${quote(entry.width)} x ${quote(entry.height)}`);
    }
    used.set(id, texture);
  }

  const parts: Part[] = [];
  const pins = new Map<string, BoundPin>();
  let vertexCount = 0;
  let triangleCount = 0;
  partItems.forEach((part, index) => {
    let texture = used.get(part.texture as string) as Texture;
    const rect = part.rect as number[];
    const mesh = meshOfPart.get(part.id as string);
    let geometry: { rest: Float64Array; uvs: Float64Array; triangles: Uint32Array };
    let state: MeshState | null = null;
    if (!mesh) {
      const [x, y, w, h] = rect;
      geometry = {
        rest: Float64Array.of(x, y, x + w, y, x + w, y + h, x, y + h),
        uvs: Float64Array.of(0, 0, texture.width, 0, texture.width, texture.height, 0, texture.height),
        triangles: Uint32Array.of(0, 1, 2, 0, 2, 3),
      };
    } else {
      const label = `meshes ${quote(mesh.id)}`;
      const meshPins = pinsOfMesh.get(mesh.id as string) as Fields[];
      geometry = storedMesh(mesh, label);
      if (geometry.rest.length === 0) geometry = generatedMesh(mesh, label, texture, rect, meshPins);
      state = { id: mesh.id as string, pins: bindPins(mesh.id as string, meshPins, geometry.rest), solver: null, failure: null };
      if (part.visible === true && state.pins.some((pin) => pin.kind !== 'fixed')) prepareSolver(state, geometry.rest, geometry.triangles);
      for (const pin of state.pins) pins.set(pin.id, pin);
      vertexCount += geometry.rest.length / 2;
      triangleCount += geometry.triangles.length / 3;
      if (reachesOutside(geometry.uvs, texture.width, texture.height) && !borderIsClear(texture)) {
        const bordered = withClearBorder(texture, geometry.uvs);
        texture = bordered.texture;
        geometry = { ...geometry, uvs: bordered.uvs };
      }
    }
    if (part.visible === true) parts.push({ order: part.order as number, index, texture, mesh: state, ...geometry });
  });
  parts.sort((a, b) => a.order - b.order || a.index - b.index);
  const chains = chainItems.chains.map((chain) => ({ ...chain, nodes: chain.nodes.map((id) => pins.get(id) as BoundPin) }));

  return {
    parts,
    pins,
    chains,
    chainIds: chainItems.ids,
    centreX: canvas.width / 2,
    centreY: canvas.height / 2,
    stageX: stage.x,
    stageY: stage.y,
    stageWidth: stage.width,
    stageHeight: stage.height,
    counts: { meshes: meshItems.length, vertices: vertexCount, triangles: triangleCount, pins: pinItems.length },
  };
}

export function describeOpen(open: OpenDocument): { meshes: number; vertices: number; triangles: number; pins: number } {
  return { ...open.counts };
}

// ---------------------------------------------------------------- rendering

const ROOT_FIELDS = ['rotation', 'scale', 'x', 'y'];
const PIN_FIELDS = new Set(['rotation', 'scale', 'x', 'y']);

// The first own key of `value` not in `allowed`, in code-unit order (never the order the JSON had).
function unknownField(value: Fields, allowed: Set<string>): string | undefined {
  return Object.keys(value).filter((key) => !allowed.has(key)).sort()[0];
}

function readRoot(root: unknown): Root | null {
  if (root === undefined) return null;
  if (!isFields(root)) throw badPose('the pose root must be an object {x, y, rotation, scale}');
  const extra = unknownField(root, PIN_FIELDS);
  if (extra !== undefined) throw badPose(`the pose root has the unknown field ${quote(extra)}`);
  for (const key of ROOT_FIELDS) if (!finite(root[key])) throw badPose(`the pose root needs a finite ${key}`);
  const { x, y, rotation, scale } = root as { x: number; y: number; rotation: number; scale: number };
  if (x === 0 && y === 0 && rotation === 0 && scale === 1) return null;
  return { c: scale * cos(rotation), s: scale * sin(rotation), x, y };
}

function readTargets(open: OpenDocument, pins: unknown): Map<string, Target> {
  const targets = new Map<string, Target>();
  if (pins === undefined) return targets;
  if (!isFields(pins)) throw badPose('the pose pins must be an object keyed by pin id');
  for (const id of Object.keys(pins).sort()) {
    if (!open.pins.has(id)) throw badPose(`the pose names the pin ${quote(id)}, which the document does not have`);
    const pose = pins[id];
    if (!isFields(pose)) throw badPose(`the pose of pin ${quote(id)} must be an object {x, y, rotation?, scale?}`);
    const extra = unknownField(pose, PIN_FIELDS);
    if (extra !== undefined) throw badPose(`the pose of pin ${quote(id)} has the unknown field ${quote(extra)}`);
    if (!finite(pose.x) || !finite(pose.y)) throw badPose(`the pose of pin ${quote(id)} needs a finite x and y`);
    const rotation = pose.rotation === undefined ? 0 : pose.rotation;
    const scale = pose.scale === undefined ? 1 : pose.scale;
    if (!finite(rotation) || !finite(scale)) throw badPose(`the pose of pin ${quote(id)} needs a finite rotation and scale when it gives them`);
    targets.set(id, { x: pose.x, y: pose.y, rotation, scale });
  }
  return targets;
}

// A pose as read: root null when it is absent or (0, 0, 0, 1); the targets of the pins it names, by id.
export type Posed = { readonly root: Root | null; readonly targets: ReadonlyMap<string, Target> };

export function readPose(open: OpenDocument, pose: unknown): Posed {
  if (!isFields(pose)) throw badPose('the pose must be an object {root?, pins?}');
  const extra = unknownField(pose, new Set(['pins', 'root']));
  if (extra !== undefined) throw badPose(`the pose has the unknown field ${quote(extra)}`);
  const root = readRoot(pose.root);
  return { root, targets: readTargets(open, pose.pins) };
}

// Canvas point (x, y) under the root, with the very expression drawFrame applies to every vertex.
export function rootPoint(open: OpenDocument, root: Root | null, x: number, y: number): [number, number] {
  if (root === null) return [x, y];
  const dx = x - open.centreX;
  const dy = y - open.centreY;
  return [open.centreX + (root.c * dx - root.s * dy) + root.x, open.centreY + (root.s * dx + root.c * dy) + root.y];
}

// The canvas point the root takes to (x, y), or null when that is not a finite point (a root of scale
// 0, or so close to 0 that the inverse overflows). Not bitwise the inverse of rootPoint.
export function rootInverse(open: OpenDocument, root: Root | null, x: number, y: number): [number, number] | null {
  if (root === null) return [x, y];
  const ex = x - open.centreX - root.x;
  const ey = y - open.centreY - root.y;
  const q = root.c * root.c + root.s * root.s;
  const px = open.centreX + (root.c * ex + root.s * ey) / q;
  const py = open.centreY + (root.c * ey - root.s * ex) / q;
  return Number.isFinite(px) && Number.isFinite(py) ? [px, py] : null;
}

function moved(pin: BoundPin, target: Target | undefined, deform: 'arap' | 'mls'): boolean {
  if (target === undefined || pin.kind === 'fixed') return false;
  if (target.x !== pin.x || target.y !== pin.y) return true;
  return deform === 'arap' && pin.kind === 'bend' && (target.rotation !== 0 || target.scale !== 1);
}

// The mesh's ARAP solver, prepared at open, or why it could not be: arap.ts's refusals (bad_pose for
// pins it cannot solve, bad_mesh for a malformed mesh) as bad_document naming the mesh and its pins;
// anything else, another RangeError included, is kept as it was thrown and reported as it is (an
// internal error).
function prepareSolver(mesh: MeshState, rest: Float64Array, triangles: Uint32Array): void {
  try {
    mesh.solver = prepare(rest, triangles, mesh.pins.map((pin) => ({ vertex: pin.vertex, kind: pin.kind })));
  } catch (error) {
    const code = codeOf(error);
    if (code !== 'bad_pose' && code !== 'bad_mesh') {
      mesh.failure = error as EngineError;
      return;
    }
    mesh.failure = badDocument(`meshes ${quote(mesh.id)}: ARAP cannot hold this mesh by its pins: ${messageOf(error)} (the pins, counted from 0, are this mesh's pins ${mesh.pins.map((pin) => quote(pin.id)).join(', ')})`);
  }
}

// openDocument prepared the solver of every visible mesh with a pin that can move, the only meshes
// deformed() asks for one.
function solverFor(mesh: MeshState): Solver {
  if (mesh.solver !== null) return mesh.solver;
  throw mesh.failure;
}

// The part's vertices in canvas pixels for these targets: its rest positions when no pin moved.
function deformed(part: Part, targets: ReadonlyMap<string, Target>, deform: 'arap' | 'mls'): Float64Array {
  const mesh = part.mesh;
  if (mesh === null || !mesh.pins.some((pin) => moved(pin, targets.get(pin.id), deform))) return part.rest;
  const count = mesh.pins.length;
  if (deform === 'mls') {
    const from = new Float64Array(2 * count);
    const to = new Float64Array(2 * count);
    mesh.pins.forEach((pin, k) => {
      const target = pin.kind === 'fixed' ? undefined : targets.get(pin.id);
      from[2 * k] = pin.vx;
      from[2 * k + 1] = pin.vy;
      to[2 * k] = target === undefined ? pin.vx : pin.vx + (target.x - pin.x);
      to[2 * k + 1] = target === undefined ? pin.vy : pin.vy + (target.y - pin.y);
    });
    return mlsRigid(part.rest, from, to);
  }
  const solver = solverFor(mesh);
  const poses: PinPose[] = mesh.pins.map((pin) => {
    const target = pin.kind === 'fixed' ? undefined : targets.get(pin.id);
    if (target === undefined) return { x: pin.vx, y: pin.vy, rotation: 0, scale: 1 };
    return { x: pin.vx + (target.x - pin.x), y: pin.vy + (target.y - pin.y), rotation: target.rotation, scale: target.scale };
  });
  return solve(solver, poses);
}

function checkSize(width: unknown, height: unknown): void {
  if (typeof width !== 'number' || typeof height !== 'number' || !Number.isInteger(width) || !Number.isInteger(height)) {
    throw engineError('bad_request', `width and height must be whole numbers, got ${quote(width)} x ${quote(height)}`);
  }
  if (width < 1 || height < 1 || width > MAX_SIDE || height > MAX_SIDE || width * height > MAX_PIXELS) {
    throw engineError('too_large', `a frame is 1 to ${MAX_SIDE} px a side and at most ${MAX_PIXELS} px in all (8K UHD), not ${width} x ${height}`);
  }
}

// Where a frame's time went, for a caller that asks (protocol.ts, a render with timings: true): `clock`
// reads a monotonic clock in milliseconds, and renderFrame adds to solve_ms the pose read, the
// deformation and the mapping onto the output, to raster_ms the surface and drawMesh, and to bytes_ms
// toBgra8. Reporting only: no byte of the frame depends on it.
export type Stages = { clock: () => number; solve_ms: number; raster_ms: number; bytes_ms: number };

// A surface kept from one frame to the next by whoever draws them (protocol.ts's Session keeps one): a
// frame of the same size draws on it after clearing the box the frame before may have drawn in, instead
// of allocating and zeroing width * height * 16 bytes again. A frame of another size gets a new surface,
// kept in its place when it is at most KEEP_PIXELS; a larger one lets the kept surface go and keeps
// nothing, so a rare 8K frame does not hold half a gigabyte afterwards. `drawn` is the box that may not
// be transparent (null: none). While a frame draws, it is the whole surface, so a frame that fails part
// way leaves the next one clearing everything. No byte depends on it: each frame starts on a
// transparent surface.
export type Scratch = { surface: Surface | null; drawn: Box | null };

export function newScratch(): Scratch {
  return { surface: null, drawn: null };
}

export type FrameOptions = { stages?: Stages; scratch?: Scratch };

function surfaceFor(width: number, height: number, scratch: Scratch | undefined): Surface {
  const kept = scratch === undefined ? null : scratch.surface;
  if (scratch !== undefined && kept !== null && kept.width === width && kept.height === height) {
    clearBox(kept, scratch.drawn);
    scratch.drawn = null;
    return kept;
  }
  if (scratch !== undefined) {
    scratch.surface = null; // let go before allocating another
    scratch.drawn = null;
  }
  let surface;
  try {
    surface = createSurface(width, height);
  } catch (error) {
    throw engineError('too_large', `no memory for a ${width} x ${height} frame: ${messageOf(error)}`);
  }
  if (scratch !== undefined && width * height <= KEEP_PIXELS) scratch.surface = surface;
  return surface;
}

// A frame's width, height and deform: too_large or bad_request when they cannot be drawn.
export function checkFrame(width: unknown, height: unknown, deform: unknown): void {
  checkSize(width, height);
  if (deform !== 'arap' && deform !== 'mls') throw engineError('bad_request', `deform must be "arap" or "mls", not ${quote(deform)}`);
}

export function renderFrame(open: OpenDocument, width: number, height: number, pose: unknown, deform: 'arap' | 'mls',
                            options: FrameOptions = {}): Uint8Array {
  const { stages } = options;
  const start = stages === undefined ? 0 : stages.clock();
  checkFrame(width, height, deform);
  const posed = readPose(open, pose);
  if (stages !== undefined) stages.solve_ms += stages.clock() - start;
  return drawFrame(open, width, height, posed, deform, options);
}

// The frame of a pose already read, for a size and deform checkFrame has accepted.
export function drawFrame(open: OpenDocument, width: number, height: number, posed: Posed, deform: 'arap' | 'mls',
                          options: FrameOptions = {}): Uint8Array {
  const { stages, scratch } = options;
  let mark = stages === undefined ? 0 : stages.clock();
  const lap = (stage: 'solve_ms' | 'raster_ms' | 'bytes_ms'): void => {
    if (stages === undefined) return;
    const now = stages.clock();
    stages[stage] += now - mark;
    mark = now;
  };
  const { root, targets } = posed;
  const surface = surfaceFor(width, height, scratch);
  const keeps = scratch !== undefined && scratch.surface === surface;
  if (keeps) scratch.drawn = { x0: 0, y0: 0, x1: width - 1, y1: height - 1 };
  let drawn: Box | null = null;
  lap('raster_ms');
  const kx = width / open.stageWidth;
  const ky = height / open.stageHeight;
  const { centreX, centreY, stageX, stageY } = open;
  for (const part of open.parts) {
    const canvas = deformed(part, targets, deform);
    const out = new Float64Array(canvas.length);
    for (let i = 0; i < canvas.length; i += 2) {
      let x = canvas[i];
      let y = canvas[i + 1];
      if (root !== null) {
        const dx = x - centreX;
        const dy = y - centreY;
        x = centreX + (root.c * dx - root.s * dy) + root.x;
        y = centreY + (root.s * dx + root.c * dy) + root.y;
      }
      out[i] = (x - stageX) * kx;
      out[i + 1] = (y - stageY) * ky;
    }
    lap('solve_ms');
    drawn = unionBox(drawn, drawMesh(surface, part.texture, out, part.uvs, part.triangles, 1));
    lap('raster_ms');
  }
  if (keeps) scratch.drawn = drawn;
  const bytes = toBgra8(surface, drawn);
  lap('bytes_ms');
  return bytes;
}
