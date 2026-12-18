// Engine protocol 4: one JSON request per line in; one JSON reply per line out, and a render's reply
// followed at once by its frame, exactly `bytes` raw bytes. A Session holds the open documents with
// their sway simulations and maps one request to its reply and frame; index.ts only moves the bytes.
// The ops (README.md has the wire format):
//   hello     the engine's version, the protocol and the document versions it reads
//   describe  counts of a document's sections, read leniently, and the sway presets' numbers
//   open      {doc, document, textures: [{id, path, sha256?}]}: reads and decodes each texture file
//             (an absolute path; when sha256 is given the file must have that SHA-256), opens the
//             document under `doc` (replacing what was open there, and dropping its simulations) and
//             counts it
//   render    {doc, width, height, pose | sim, deform, timings?}: the frame, BGRA, straight alpha, top
//             row first; with pose no chain sways (as in protocol 2), with sim the frame of sim.frame
//             with the chains simulated (sim.ts); with timings: true the reply also says how long the
//             engine took per stage
//   step      {doc, sim}: advances and keeps the simulation as render does, draws nothing
//   simulate  {doc, sim}: where each simulated pin is drawn at every frame of the sim (for baking)
//   meshes    {doc}: the meshes the engine generated for the document
//   close     {doc}: forgets the document and its simulations
// At most MAX_DOCUMENTS are kept; opening one more drops the least recently used (opened, rendered,
// stepped or simulated) with its simulations, and a request for a dropped doc answers unknown_doc
// (the caller opens it again). An open that fails leaves the session as it was. A sim's poses are all
// read before anything is stepped; states stepped before a later failure (a pose whose targets
// overflow) stay held, as they are right whatever comes next.
import { createHash } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { isAbsolute } from 'node:path';

import { codeOf, engineError, messageOf } from './errors.ts';
import type { EngineError, ErrorCode } from './errors.ts';
import { decodePng } from './png.ts';
import { PRESET_IDS, PRESETS } from './presets.ts';
import type { Texture } from './raster.ts';
import { checkFrame, describeOpen, drawFrame, generatedMeshes, newScratch, openDocument, renderFrame } from './render.ts';
import type { OpenDocument, Stages } from './render.ts';
import { advance, drawnPose, readSim, simulateNodes, Simulations } from './sim.ts';
import { DOCUMENT_VERSION, ENGINE_VERSION, PROTOCOL } from './version.ts';

export type RequestId = number | string | null;
export type Reply =
  | { id: RequestId; ok: true; result: unknown }
  | { id: RequestId; ok: false; error: { code: ErrorCode; message: string; from?: number } };
// One request's answer: the reply line, and for a render that succeeded the frame that follows it.
export type Outcome = { reply: Reply; frame?: Uint8Array };

export const LINE_LIMIT = 64 * 1024 * 1024; // bytes in one request line, without its line end
export const MAX_DOCUMENTS = 8;

const CODES = new Set<string>(['bad_request', 'unknown_op', 'bad_document', 'newer_document', 'unknown_doc', 'bad_pose',
  'bad_texture', 'too_large', 'need_poses', 'internal']);
const SHA256 = /^[0-9a-f]{64}$/;

type Fields = Record<string, unknown>;

function isFields(value: unknown): value is Fields {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

// A monotonic clock in milliseconds for a render's reported stage times (timings: true), never for
// what a frame shows.
function clock(): number {
  return Number(process.hrtime.bigint()) / 1e6;
}

function rounded(ms: number): number {
  return Math.round(ms * 1000) / 1000;
}

// An error reply; a need_poses one also says where the poses must start.
function failure(id: RequestId, code: ErrorCode, message: string, from?: number): Reply {
  return { id, ok: false, error: from === undefined ? { code, message } : { code, message, from } };
}

function count(value: unknown): number {
  return Array.isArray(value) ? value.length : 0;
}

function sumOverMeshes(meshes: unknown, key: string, stride: number): number {
  if (!Array.isArray(meshes)) return 0;
  let total = 0;
  for (const mesh of meshes) {
    if (isFields(mesh)) total += Math.floor(count(mesh[key]) / stride);
  }
  return total;
}

function describe(id: RequestId, document: unknown): Reply {
  if (!isFields(document) || document.format !== '2bpuppet') {
    return failure(id, 'bad_document', 'document is not a 2bpuppet document');
  }
  const version = document.version;
  if (typeof version !== 'number' || !Number.isInteger(version) || version < 1) {
    return failure(id, 'bad_document', 'document version must be a positive integer');
  }
  if (version > DOCUMENT_VERSION) {
    return failure(id, 'newer_document', `document version ${version} is newer than ${DOCUMENT_VERSION}`);
  }
  return {
    id,
    ok: true,
    result: {
      id: typeof document.id === 'string' ? document.id : null,
      parts: count(document.parts),
      meshes: count(document.meshes),
      vertices: sumOverMeshes(document.meshes, 'vertices', 2),
      triangles: sumOverMeshes(document.meshes, 'triangles', 3),
      pins: count(document.pins),
      chains: count(document.chains),
      presets: Object.fromEntries(PRESET_IDS.map((preset) => {
        const params = PRESETS[preset];
        return [preset, { ...params, wind: { ...params.wind }, breath: { ...params.breath } }];
      })),
    },
  };
}

function docOf(request: Fields): string {
  const doc = request.doc;
  if (typeof doc !== 'string' || doc === '') throw engineError('bad_request', `${String(request.op)} needs doc: non-empty text`);
  return doc;
}

type TextureEntry = { id: string; path: string; sha256?: string };

function textureEntries(value: unknown): TextureEntry[] {
  if (!Array.isArray(value)) throw engineError('bad_request', 'open needs textures: a list of {id, path, sha256?}');
  const seen = new Set<string>();
  return value.map((entry, index) => {
    if (!isFields(entry) || typeof entry.id !== 'string' || entry.id === '' || typeof entry.path !== 'string') {
      throw engineError('bad_request', `open textures item ${index + 1} needs id (non-empty text) and path (text)`);
    }
    if (entry.sha256 !== undefined && (typeof entry.sha256 !== 'string' || !SHA256.test(entry.sha256))) {
      throw engineError('bad_request', `open texture ${JSON.stringify(entry.id)}: sha256 must be 64 lowercase hexadecimal digits`);
    }
    if (seen.has(entry.id)) throw engineError('bad_request', `open lists texture ${JSON.stringify(entry.id)} twice`);
    seen.add(entry.id);
    return { id: entry.id, path: entry.path, sha256: entry.sha256 as string | undefined };
  });
}

function loadTexture(entry: TextureEntry): Texture {
  const label = `texture ${JSON.stringify(entry.id)}`;
  if (!isAbsolute(entry.path)) throw engineError('bad_texture', `${label}: the path must be absolute, not ${JSON.stringify(entry.path)}`);
  let bytes: Uint8Array;
  try {
    bytes = readFileSync(entry.path);
  } catch (error) {
    throw engineError('bad_texture', `${label}: cannot read ${entry.path}: ${messageOf(error)}`);
  }
  if (entry.sha256 !== undefined) {
    const found = createHash('sha256').update(bytes).digest('hex');
    if (found !== entry.sha256) throw engineError('bad_texture', `${label}: ${entry.path} has SHA-256 ${found}, not ${entry.sha256}`);
  }
  try {
    return decodePng(bytes);
  } catch (error) {
    throw engineError('bad_texture', `${label}: ${entry.path}: ${messageOf(error)}`);
  }
}

export class Session {
  maxDocuments: number;
  documents = new Map<string, OpenDocument>(); // least recently used first
  simulations = new Map<string, Simulations>(); // by doc, for the open documents that have any
  scratch = newScratch(); // the surface frames of one size draw on in turn (render.ts)

  constructor(maxDocuments = MAX_DOCUMENTS) {
    this.maxDocuments = maxDocuments;
  }

  // The open docs, least recently used first.
  openDocuments(): string[] {
    return [...this.documents.keys()];
  }

  // One input line to its outcome; a blank line gets none.
  handleLine(line: string): Outcome | null {
    if (line.trim() === '') return null;
    let request: unknown;
    try {
      request = JSON.parse(line);
    } catch {
      return { reply: failure(null, 'bad_request', 'line is not JSON') };
    }
    return this.handle(request);
  }

  handle(request: unknown): Outcome {
    if (!isFields(request)) return { reply: failure(null, 'bad_request', 'request must be a JSON object') };
    if (typeof request.op !== 'string' || request.op === '') return { reply: failure(null, 'bad_request', 'request has no op') };
    const id: RequestId = typeof request.id === 'number' || typeof request.id === 'string' ? request.id : null;
    try {
      switch (request.op) {
        case 'hello':
          return { reply: { id, ok: true, result: { engine: ENGINE_VERSION, protocol: PROTOCOL, formats: [DOCUMENT_VERSION], videoUV: true, chainKeys: true } } };
        case 'describe':
          return { reply: describe(id, request.document) };
        case 'open':
          return { reply: { id, ok: true, result: this.open(request) } };
        case 'videoUV':
        case 'render': {
          const stages: Stages | undefined = request.timings === true ? { clock, solve_ms: 0, raster_ms: 0, bytes_ms: 0 } : undefined;
          const video = request.op === 'videoUV' ? { opacity: 1 } : undefined;
          const { frame, sim_ms } = this.render(request, stages, video);
          const result: Fields = { width: request.width, height: request.height, format: request.op === 'videoUV' ? 'uv16le' : 'bgra8', bytes: frame.length };
          if (video) result.opacity = video.opacity;
          if (stages !== undefined) {
            const timings: Fields = { solve_ms: rounded(stages.solve_ms), raster_ms: rounded(stages.raster_ms), bytes_ms: rounded(stages.bytes_ms) };
            if (sim_ms !== null) timings.sim_ms = rounded(sim_ms);
            result.timings = timings;
          }
          return { reply: { id, ok: true, result }, frame };
        }
        case 'step':
          return { reply: { id, ok: true, result: this.step(request) } };
        case 'simulate':
          return { reply: { id, ok: true, result: this.simulate(request) } };
        case 'meshes':
          return { reply: { id, ok: true, result: { meshes: generatedMeshes(this.opened(request).open) } } };
        case 'close': {
          const doc = docOf(request);
          this.simulations.delete(doc);
          return { reply: { id, ok: true, result: { doc, closed: this.documents.delete(doc) } } };
        }
        default:
          return { reply: failure(id, 'unknown_op', `unknown op: ${request.op}`) };
      }
    } catch (error) {
      const code = codeOf(error);
      if (code === 'need_poses') return { reply: failure(id, code, messageOf(error), (error as EngineError).from) };
      if (code !== undefined && CODES.has(code)) return { reply: failure(id, code as ErrorCode, messageOf(error)) };
      return { reply: failure(id, 'internal', `the engine failed unexpectedly: ${messageOf(error)}`) };
    }
  }

  open(request: Fields): Fields {
    const doc = docOf(request);
    const entries = textureEntries(request.textures);
    const textures = new Map<string, Texture>();
    for (const entry of entries) textures.set(entry.id, loadTexture(entry));
    const open = openDocument(request.document, textures);
    this.documents.delete(doc);
    this.documents.set(doc, open);
    this.simulations.delete(doc);
    for (const oldest of this.documents.keys()) {
      if (this.documents.size <= this.maxDocuments) break;
      this.documents.delete(oldest);
      this.simulations.delete(oldest);
    }
    return { doc, ...describeOpen(open) };
  }

  // The open document named by the request's doc, made the most recently used.
  opened(request: Fields): { doc: string; open: OpenDocument } {
    const doc = docOf(request);
    const open = this.documents.get(doc);
    if (open === undefined) throw engineError('unknown_doc', `no document is open as ${JSON.stringify(doc)}; open it (again)`);
    this.documents.delete(doc);
    this.documents.set(doc, open);
    return { doc, open };
  }

  simulationsOf(doc: string): Simulations {
    let simulations = this.simulations.get(doc);
    if (simulations === undefined) {
      simulations = new Simulations();
      this.simulations.set(doc, simulations);
    }
    return simulations;
  }

  // The frame, and for a render with sim and timings the milliseconds spent reading the sim's poses
  // and stepping its chains (null without sim).
  render(request: Fields, stages?: Stages, videoUV?: { opacity: number }): { frame: Uint8Array; sim_ms: number | null } {
    const { doc, open } = this.opened(request);
    const deform = request.deform as 'arap' | 'mls';
    if (videoUV && open.parts.length > 1) throw engineError('bad_request', 'video needs a single texture');
    const options = { stages, scratch: this.scratch, videoUV };
    if (request.sim === undefined) {
      return { frame: renderFrame(open, request.width as number, request.height as number, request.pose, deform, options), sim_ms: null };
    }
    if (request.pose !== undefined) throw engineError('bad_request', 'render takes a pose or a sim, not both');
    checkFrame(request.width, request.height, deform);
    const start = stages === undefined ? 0 : clock();
    const sim = readSim(open, request.sim);
    const states = advance(this.simulationsOf(doc), open, sim);
    const posed = drawnPose(open, sim.poses[sim.poses.length - 1], states, sim.off);
    const sim_ms = stages === undefined ? 0 : clock() - start;
    return { frame: drawFrame(open, request.width as number, request.height as number, posed, deform, options), sim_ms };
  }

  step(request: Fields): Fields {
    const { doc, open } = this.opened(request);
    const sim = readSim(open, simOf(request));
    advance(this.simulationsOf(doc), open, sim);
    return { frame: sim.frame };
  }

  simulate(request: Fields): Fields {
    const { doc, open } = this.opened(request);
    const sim = readSim(open, simOf(request));
    return { from: sim.from, frame: sim.frame, nodes: simulateNodes(this.simulationsOf(doc), open, sim) };
  }
}

function simOf(request: Fields): unknown {
  if (request.sim === undefined) throw engineError('bad_request', `${String(request.op)} needs sim: {key, fps, frame, from, poses, off?}`);
  return request.sim;
}

// The reply to a request line longer than LINE_LIMIT, which is not read.
export function lineTooLong(): Outcome {
  return { reply: failure(null, 'bad_request', 'the request line is longer than 64 MiB') };
}

export type LineItem = { line: string } | { tooLong: true };

// Splits the bytes of stdin into lines (without their line ends, a carriage return kept). A line
// longer than the limit gives one { tooLong: true } as soon as it is too long, and its bytes up to
// the next line end are dropped. The end of input gives the last line when it had no line end.
export class LineReader {
  limit: number;
  parts: Uint8Array[] = [];
  size = 0;
  skipping = false;
  decoder = new TextDecoder('utf-8');

  constructor(limit = LINE_LIMIT) {
    this.limit = limit;
  }

  push(chunk: Uint8Array): LineItem[] {
    const items: LineItem[] = [];
    let start = 0;
    for (;;) {
      const end = chunk.indexOf(10, start);
      const piece = chunk.subarray(start, end < 0 ? chunk.length : end);
      if (!this.skipping) {
        if (this.size + piece.length > this.limit) {
          items.push({ tooLong: true });
          this.skipping = true;
          this.parts = [];
          this.size = 0;
        } else if (piece.length > 0) {
          this.parts.push(new Uint8Array(piece)); // a copy: the chunk is not ours to keep
          this.size += piece.length;
        }
      }
      if (end < 0) return items;
      if (!this.skipping) items.push({ line: this.take() });
      this.skipping = false;
      start = end + 1;
    }
  }

  end(): LineItem[] {
    const items: LineItem[] = !this.skipping && this.size > 0 ? [{ line: this.take() }] : [];
    this.skipping = false;
    this.parts = [];
    this.size = 0;
    return items;
  }

  take(): string {
    let bytes: Uint8Array;
    if (this.parts.length === 1) {
      bytes = this.parts[0];
    } else {
      bytes = new Uint8Array(this.size);
      let at = 0;
      for (const part of this.parts) {
        bytes.set(part, at);
        at += part.length;
      }
    }
    this.parts = [];
    this.size = 0;
    return this.decoder.decode(bytes);
  }
}
