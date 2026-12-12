import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync, statSync } from 'node:fs';
import { crc32, deflateSync } from 'node:zlib';

import { decodePng } from '../engine/png.ts';

// The PNGs here are assembled byte by byte so every colour type, filter and defect comes from bytes
// the test controls. CRCs come from node:zlib's crc32 and the filters from the encoder below, both
// written independently of the decoder.

const SIGNATURE = [137, 80, 78, 71, 13, 10, 26, 10];

function u32(value: number): number[] {
  return [(value >>> 24) & 255, (value >>> 16) & 255, (value >>> 8) & 255, value & 255];
}

function concat(parts: ArrayLike<number>[]): Uint8Array {
  let length = 0;
  for (const part of parts) length += part.length;
  const out = new Uint8Array(length);
  let at = 0;
  for (const part of parts) {
    out.set(part, at);
    at += part.length;
  }
  return out;
}

// Length, type, data, CRC-32 of type + data.
function chunk(type: string, data: ArrayLike<number> = []): Uint8Array {
  const body = concat([[...type].map((ch) => ch.charCodeAt(0)), data]);
  return concat([u32(data.length), body, u32(crc32(body))]);
}

type Header = { depth?: number; colour?: number; compression?: number; filter?: number; interlace?: number };

function ihdr(width: number, height: number, header: Header = {}): Uint8Array {
  const { depth = 8, colour = 6, compression = 0, filter = 0, interlace = 0 } = header;
  return chunk('IHDR', [...u32(width), ...u32(height), depth, colour, compression, filter, interlace]);
}

function png(...chunks: Uint8Array[]): Uint8Array {
  return concat([SIGNATURE, ...chunks]);
}

function paeth(a: number, b: number, c: number): number {
  const p = a + b - c;
  const pa = Math.abs(p - a);
  const pb = Math.abs(p - b);
  const pc = Math.abs(p - c);
  if (pa <= pb && pa <= pc) return a;
  return pb <= pc ? b : c;
}

// Forward filtering (PNG spec, section 9): each row is its filter byte followed by the row minus the
// predictor, where left / up / up-left are unfiltered neighbours (0 outside the image).
function filterRows(samples: Uint8Array, rowBytes: number, bpp: number, filters: number[]): Uint8Array {
  const height = samples.length / rowBytes;
  const out: number[] = [];
  for (let y = 0; y < height; y++) {
    const type = filters[y % filters.length];
    out.push(type);
    for (let i = 0; i < rowBytes; i++) {
      const at = y * rowBytes + i;
      const left = i >= bpp ? samples[at - bpp] : 0;
      const up = y > 0 ? samples[at - rowBytes] : 0;
      const upLeft = i >= bpp && y > 0 ? samples[at - rowBytes - bpp] : 0;
      const predictor = [0, left, up, (left + up) >> 1, paeth(left, up, upLeft)][type];
      out.push((samples[at] - predictor) & 255);
    }
  }
  return Uint8Array.from(out);
}

// IDAT chunks holding one zlib stream, split at the given byte offsets.
function idats(scanlines: Uint8Array, cuts: number[] = []): Uint8Array[] {
  const stream = deflateSync(scanlines);
  const edges = [0, ...cuts, stream.length];
  const chunks: Uint8Array[] = [];
  for (let i = 0; i + 1 < edges.length; i++) chunks.push(chunk('IDAT', stream.subarray(edges[i], edges[i + 1])));
  return chunks;
}

// lowbias32 integer hash: test content without Math.random.
function hash(n: number): number {
  let x = n >>> 0;
  x ^= x >>> 16;
  x = Math.imul(x, 0x7feb352d);
  x ^= x >>> 15;
  x = Math.imul(x, 0x846ca68b);
  x ^= x >>> 16;
  return x >>> 0;
}

const CHANNELS: Record<number, number> = { 0: 1, 2: 3, 3: 1, 4: 2, 6: 4 };

type BadTexture = Error & { code?: unknown };

function assertBadTexture(bytes: Uint8Array, reason: RegExp, label: string): void {
  assert.throws(() => decodePng(bytes), (error: unknown) => {
    assert.ok(error instanceof Error, `${label}: not an Error`);
    assert.equal((error as BadTexture).code, 'bad_texture', `${label}: ${error.message}`);
    assert.match(error.message, reason, label);
    return true;
  }, label);
}

// A valid 2x2 RGBA image to corrupt.
const PLAIN_SAMPLES = Uint8Array.from([1, 2, 3, 255, 4, 5, 6, 128, 7, 8, 9, 0, 10, 11, 12, 64]);
const PLAIN_SCANLINES = filterRows(PLAIN_SAMPLES, 8, 4, [0]);

function plainPng(): Uint8Array {
  return png(ihdr(2, 2), ...idats(PLAIN_SCANLINES), chunk('IEND'));
}

test('the plain test image decodes', () => {
  assert.deepEqual(decodePng(plainPng()), { width: 2, height: 2, rgba: PLAIN_SAMPLES });
});

test('a hand-filtered greyscale image: Sub, Up, Average, Paeth and None rows', () => {
  // 3x5 greyscale, one byte per pixel. Filtered bytes after each row's filter byte, and the arithmetic:
  // row 0 Sub   [10, 5, 250] -> 10, 10+5 = 15, 15+250 = 265 & 255 = 9             -> [10, 15, 9]
  // row 1 Up    [1, 2, 3]    -> 10+1, 15+2, 9+3                                    -> [11, 17, 12]
  // row 2 Avg   [4, 4, 4]    -> 4+floor((0+11)/2) = 9, 4+floor((9+17)/2) = 17,
  //                             4+floor((17+12)/2) = 18                            -> [9, 17, 18]
  // row 3 Paeth [0, 100, 200]: a = left, b = up, c = up-left, p = a+b-c, take the closest of a, b, c
  //   x0: a=0 b=9 c=0      p=9    |p-a|=9 |p-b|=0 |p-c|=9      -> b = 9  -> 0+9 = 9
  //   x1: a=9 b=17 c=9     p=17   |p-a|=8 |p-b|=0 |p-c|=8      -> b = 17 -> 100+17 = 117
  //   x2: a=117 b=18 c=17  p=118  |p-a|=1 |p-b|=100 |p-c|=101  -> a = 117 -> 200+117 = 317 & 255 = 61
  //                                                                                 -> [9, 117, 61]
  // row 4 None  [7, 8, 9]                                                           -> [7, 8, 9]
  const scanlines = Uint8Array.from([
    1, 10, 5, 250,
    2, 1, 2, 3,
    3, 4, 4, 4,
    4, 0, 100, 200,
    0, 7, 8, 9,
  ]);
  const grey = [10, 15, 9, 11, 17, 12, 9, 17, 18, 9, 117, 61, 7, 8, 9];
  const expected = Uint8Array.from(grey.flatMap((g) => [g, g, g, 255]));
  const image = decodePng(png(ihdr(3, 5, { colour: 0 }), chunk('IDAT', deflateSync(scanlines)), chunk('IEND')));
  assert.deepEqual(image, { width: 3, height: 5, rgba: expected });
});

test('a palette image with tRNS: missing alpha entries are opaque, colours stay straight', () => {
  // palette 0 red, 1 green, 2 blue; tRNS gives 0 -> alpha 0, 1 -> alpha 128, 2 has no entry -> 255.
  const plte = chunk('PLTE', [255, 0, 0, 0, 255, 0, 0, 0, 255]);
  const trns = chunk('tRNS', [0, 128]);
  const scanlines = Uint8Array.from([0, 2, 1, 0]);
  const image = decodePng(png(ihdr(3, 1, { colour: 3 }), plte, trns, ...idats(scanlines), chunk('IEND')));
  assert.deepEqual(image.rgba, Uint8Array.from([0, 0, 255, 255, 0, 255, 0, 128, 255, 0, 0, 0]));
});

test('greyscale and RGB colour keys from tRNS become transparent', () => {
  const grey = decodePng(png(ihdr(3, 1, { colour: 0 }), chunk('tRNS', [0, 7]),
    ...idats(Uint8Array.from([0, 7, 8, 7])), chunk('IEND')));
  assert.deepEqual(grey.rgba, Uint8Array.from([7, 7, 7, 0, 8, 8, 8, 255, 7, 7, 7, 0]));
  const rgb = decodePng(png(ihdr(2, 1, { colour: 2 }), chunk('tRNS', [0, 1, 0, 2, 0, 3]),
    ...idats(Uint8Array.from([0, 1, 2, 3, 1, 2, 4])), chunk('IEND')));
  assert.deepEqual(rgb.rgba, Uint8Array.from([1, 2, 3, 0, 1, 2, 4, 255]));
});

// Every colour type with every filter type (and a row-by-row mix), on a 7x5 image of hashed samples.
test('every colour type decodes with every filter type', () => {
  const width = 7;
  const height = 5;
  const palette: number[] = [];
  for (let i = 0; i < 18; i++) palette.push(hash(1000 + i) & 255);
  const paletteAlpha = [0, 60, 200, 255];
  for (const colour of [0, 2, 3, 4, 6]) {
    const channels = CHANNELS[colour];
    const samples = new Uint8Array(width * height * channels);
    for (let i = 0; i < samples.length; i++) samples[i] = colour === 3 ? hash(i + 77) % 6 : hash(i + 31 * colour) & 255;
    const expected = new Uint8Array(width * height * 4);
    for (let p = 0; p < width * height; p++) {
      const s = p * channels;
      let rgba: number[];
      if (colour === 0) rgba = [samples[s], samples[s], samples[s], 255];
      else if (colour === 2) rgba = [samples[s], samples[s + 1], samples[s + 2], 255];
      else if (colour === 3) {
        const index = samples[s];
        rgba = [palette[3 * index], palette[3 * index + 1], palette[3 * index + 2], index < 4 ? paletteAlpha[index] : 255];
      } else if (colour === 4) rgba = [samples[s], samples[s], samples[s], samples[s + 1]];
      else rgba = [samples[s], samples[s + 1], samples[s + 2], samples[s + 3]];
      expected.set(rgba, p * 4);
    }
    const extra = colour === 3 ? [chunk('PLTE', palette), chunk('tRNS', paletteAlpha)] : [];
    for (const filters of [[0], [1], [2], [3], [4], [4, 3, 2, 1, 0]]) {
      const scanlines = filterRows(samples, width * channels, channels, filters);
      const image = decodePng(png(ihdr(width, height, { colour }), ...extra, ...idats(scanlines), chunk('IEND')));
      assert.equal(image.width, width);
      assert.equal(image.height, height);
      assert.deepEqual(image.rgba, expected, `colour type ${colour}, filters ${filters}`);
    }
  }
});

test('the zlib stream may be split over several IDAT chunks, with ancillary chunks around them', () => {
  const scanlines = filterRows(PLAIN_SAMPLES, 8, 4, [4, 1]);
  const stream = deflateSync(scanlines);
  const file = png(
    ihdr(2, 2),
    chunk('tEXt', [...'Comment'].map((ch) => ch.charCodeAt(0)).concat([0, 65])),
    chunk('IDAT', stream.subarray(0, 1)),
    chunk('IDAT', stream.subarray(1, 3)),
    chunk('IDAT', []),
    chunk('IDAT', stream.subarray(3)),
    chunk('prVt', [1, 2, 3]),
    chunk('IEND'),
  );
  assert.deepEqual(decodePng(file).rgba, PLAIN_SAMPLES);
  // Bytes after IEND are not part of the image.
  assert.deepEqual(decodePng(concat([file, [1, 2, 3, 4, 5]])).rgba, PLAIN_SAMPLES);
});

test('a PNG written by Qt decodes to the pixels that were written', () => {
  // puppet/tests/fixtures/qt-rgba-5x4.png: PySide6 QImage(5, 4, Format_ARGB32) filled with
  // setPixel(x, y, qRgba(r, g, b, a)), r = 40x + 10, g = 50y + 5, b = (60x + 25y) mod 256,
  // alpha by row below, then QImage.save(path, 'PNG'). Qt wrote colour type 6 with a pHYs chunk
  // and chose Sub for row 0 and Paeth for rows 1-3. Straight alpha: the colour of the alpha-0 pixel
  // is kept.
  const file = new URL('./fixtures/qt-rgba-5x4.png', import.meta.url);
  assert.ok(statSync(file).size <= 2048);
  const expected = Uint8Array.from([
    10, 5, 0, 255, 50, 5, 60, 255, 90, 5, 120, 255, 130, 5, 180, 255, 170, 5, 240, 255,
    10, 55, 25, 128, 50, 55, 85, 128, 90, 55, 145, 128, 130, 55, 205, 128, 170, 55, 9, 128,
    10, 105, 50, 0, 50, 105, 110, 1, 90, 105, 170, 64, 130, 105, 230, 200, 170, 105, 34, 255,
    10, 155, 75, 255, 50, 155, 135, 17, 90, 155, 195, 255, 130, 155, 255, 90, 170, 155, 59, 255,
  ]);
  assert.deepEqual(decodePng(readFileSync(file)), { width: 5, height: 4, rgba: expected });
});

test('a bad signature is bad_texture', () => {
  const file = plainPng();
  file[0] = 0x88;
  assertBadTexture(file, /signature/, 'first byte changed');
  assertBadTexture(Uint8Array.of(137, 80, 78), /signature/, 'three bytes');
  assertBadTexture(new Uint8Array(0), /signature/, 'empty');
});

test('a CRC mismatch is bad_texture', () => {
  const corrupt = idats(PLAIN_SCANLINES)[0];
  corrupt[10] ^= 1; // a byte of the chunk data (data starts at offset 8)
  assertBadTexture(png(ihdr(2, 2), corrupt, chunk('IEND')), /CRC/, 'IDAT byte flipped');
  const header = ihdr(2, 2);
  header[header.length - 1] ^= 0x80; // the stored CRC itself
  assertBadTexture(png(header, ...idats(PLAIN_SCANLINES), chunk('IEND')), /CRC/, 'IHDR CRC flipped');
});

test('unsupported formats are bad_texture', () => {
  const body = [...idats(PLAIN_SCANLINES), chunk('IEND')];
  assertBadTexture(png(ihdr(2, 2, { depth: 16 }), ...body), /bit depth 16/, '16-bit RGBA');
  assertBadTexture(png(ihdr(2, 2, { depth: 4, colour: 3 }), chunk('PLTE', [0, 0, 0]), ...body), /bit depth 4/, '4-bit palette');
  assertBadTexture(png(ihdr(2, 2, { depth: 1, colour: 0 }), ...body), /bit depth 1/, '1-bit grey');
  assertBadTexture(png(ihdr(2, 2, { interlace: 1 }), ...body), /interlac/, 'Adam7');
  assertBadTexture(png(ihdr(2, 2, { interlace: 2 }), ...body), /interlac/, 'unknown interlace method');
  for (const colour of [1, 5, 7]) {
    assertBadTexture(png(ihdr(2, 2, { colour }), ...body), new RegExp(`colour type ${colour}`), `colour ${colour}`);
  }
  assertBadTexture(png(ihdr(2, 2, { compression: 1 }), ...body), /compression/, 'compression method');
  assertBadTexture(png(ihdr(2, 2, { filter: 1 }), ...body), /filter method/, 'filter method');
});

test('bad sizes are bad_texture, checked before any pixel memory is allocated', () => {
  const body = [chunk('IDAT', deflateSync(new Uint8Array(4))), chunk('IEND')];
  assertBadTexture(png(ihdr(0, 2), ...body), /zero width or height/, 'zero width');
  assertBadTexture(png(ihdr(2, 0), ...body), /zero width or height/, 'zero height');
  assertBadTexture(png(ihdr(16385, 1), ...body), /16384/, 'too wide');
  assertBadTexture(png(ihdr(1, 16385), ...body), /16384/, 'too tall');
  assertBadTexture(png(ihdr(0xffffffff, 1), ...body), /16384/, 'width 2^32 - 1');
  // 8193 x 8193 = 67125249 pixels: both sides are allowed, the count is over 64 Mi = 67108864.
  assertBadTexture(png(ihdr(8193, 8193), ...body), /pixel limit/, '8193 x 8193');
  const header = chunk('IHDR', [...u32(2), ...u32(2), 8, 6, 0, 0]); // 12 bytes, not 13
  assertBadTexture(png(header, ...body), /IHDR/, 'short IHDR');
});

test('truncated files are bad_texture at every length', () => {
  const file = plainPng();
  for (let length = 0; length < file.length; length++) {
    assert.throws(() => decodePng(file.subarray(0, length)), (error: unknown) => {
      assert.equal((error as BadTexture).code, 'bad_texture', `cut at ${length}: ${(error as Error).message}`);
      return true;
    });
  }
  // Cut inside the IDAT data: 8 signature + 25 IHDR + 8 IDAT header + 3 data bytes.
  assertBadTexture(file.subarray(0, 44), /truncated/, 'cut inside IDAT');
});

test('structural defects are bad_texture and name the reason', () => {
  const scan = idats(PLAIN_SCANLINES);
  assertBadTexture(png(ihdr(2, 2), ...scan), /IEND/, 'no IEND');
  assertBadTexture(png(ihdr(2, 2), chunk('IEND')), /no IDAT/, 'no IDAT');
  assertBadTexture(png(chunk('PLTE', [0, 0, 0]), ihdr(2, 2), ...scan, chunk('IEND')), /IHDR/, 'IHDR not first');
  assertBadTexture(png(ihdr(2, 2), ihdr(2, 2), ...scan, chunk('IEND')), /IHDR/, 'two IHDR');
  assertBadTexture(png(ihdr(2, 2), chunk('ABCD', [1]), ...scan, chunk('IEND')), /critical chunk ABCD/, 'unknown critical');
  assertBadTexture(png(ihdr(2, 2), chunk('IDAT', [1, 2, 3, 4, 5]), chunk('IEND')), /inflate/, 'not zlib');
  const short = chunk('IDAT', deflateSync(PLAIN_SCANLINES.subarray(0, PLAIN_SCANLINES.length - 1)));
  assertBadTexture(png(ihdr(2, 2), short, chunk('IEND')), /shorter/, 'one byte short');
  const long = chunk('IDAT', deflateSync(concat([PLAIN_SCANLINES, [0]])));
  assertBadTexture(png(ihdr(2, 2), long, chunk('IEND')), /longer/, 'one byte long');
  const badFilter = Uint8Array.from(PLAIN_SCANLINES);
  badFilter[9] = 5; // the filter byte of row 1
  assertBadTexture(png(ihdr(2, 2), ...idats(badFilter), chunk('IEND')), /filter type 5/, 'filter type 5');
  const huge = concat([u32(0x80000000), [73, 68, 65, 84]]);
  assertBadTexture(png(ihdr(2, 2), huge), /length|truncated/, 'chunk length 2^31');
  const badType = concat([u32(0), [73, 68, 49, 84], u32(0)]); // "ID1T": not a letter
  assertBadTexture(png(ihdr(2, 2), badType, ...scan, chunk('IEND')), /chunk type/, 'digit in a chunk type');
});

test('palette defects are bad_texture', () => {
  const indices = idats(Uint8Array.from([0, 0, 1, 0, 2, 1]));
  const header = ihdr(2, 2, { colour: 3 });
  assertBadTexture(png(header, ...indices, chunk('IEND')), /PLTE/, 'no PLTE');
  assertBadTexture(png(header, chunk('PLTE', [1, 2, 3, 4, 5, 6]), ...indices, chunk('IEND')), /palette index 2/, 'index 2 of 2');
  assertBadTexture(png(header, chunk('PLTE', [1, 2, 3, 4]), ...indices, chunk('IEND')), /PLTE/, 'PLTE length 4');
  assertBadTexture(png(header, chunk('PLTE', []), ...indices, chunk('IEND')), /PLTE/, 'empty PLTE');
  const three = chunk('PLTE', [1, 2, 3, 4, 5, 6, 7, 8, 9]);
  assertBadTexture(png(header, three, chunk('tRNS', [1, 2, 3, 4]), ...indices, chunk('IEND')), /tRNS/, 'tRNS longer than PLTE');
  assertBadTexture(png(header, chunk('tRNS', [1]), three, ...indices, chunk('IEND')), /tRNS/, 'tRNS before PLTE');
});
