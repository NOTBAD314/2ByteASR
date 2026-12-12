// PNG decoding for puppet textures: 8-bit greyscale, greyscale + alpha, RGB, RGBA and palette
// (with tRNS), not interlaced, every filter type, any number of IDAT chunks, every CRC checked.
// Anything else throws an Error whose code is 'bad_texture' and whose message names the reason.
// The output is straight (not premultiplied) RGBA, row-major, top row first.
import { inflateSync } from 'node:zlib';

type BadTexture = Error & { code: 'bad_texture' };

const SIGNATURE = [137, 80, 78, 71, 13, 10, 26, 10];
const MAX_SIDE = 16384;
const MAX_PIXELS = 64 * 1024 * 1024; // 64 Mi pixels: 256 MiB of RGBA
const CHANNELS: Record<number, number> = { 0: 1, 2: 3, 3: 1, 4: 2, 6: 4 }; // bytes per pixel by colour type

function badTexture(reason: string): BadTexture {
  const error = new Error(`bad texture: ${reason}`) as BadTexture;
  error.code = 'bad_texture';
  return error;
}

const CRC_TABLE = (() => {
  const table = new Uint32Array(256);
  for (let n = 0; n < 256; n++) {
    let c = n;
    for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
    table[n] = c >>> 0;
  }
  return table;
})();

function crc32(bytes: Uint8Array, start: number, end: number): number {
  let c = 0xffffffff;
  for (let i = start; i < end; i++) c = CRC_TABLE[(c ^ bytes[i]) & 255] ^ (c >>> 8);
  return (c ^ 0xffffffff) >>> 0;
}

function u32(bytes: Uint8Array, at: number): number {
  return ((bytes[at] << 24) | (bytes[at + 1] << 16) | (bytes[at + 2] << 8) | bytes[at + 3]) >>> 0;
}

function isLetter(byte: number): boolean {
  return (byte >= 65 && byte <= 90) || (byte >= 97 && byte <= 122);
}

type Header = { width: number; height: number; colour: number };

function readHeader(bytes: Uint8Array, at: number, length: number): Header {
  if (length !== 13) throw badTexture(`IHDR has length ${length}, not 13`);
  const width = u32(bytes, at);
  const height = u32(bytes, at + 4);
  const depth = bytes[at + 8];
  const colour = bytes[at + 9];
  if (width === 0 || height === 0) throw badTexture(`zero width or height (${width}x${height})`);
  if (width > MAX_SIDE || height > MAX_SIDE) throw badTexture(`${width}x${height} is larger than ${MAX_SIDE} on a side`);
  if (width * height > MAX_PIXELS) throw badTexture(`${width}x${height} is over the pixel limit of ${MAX_PIXELS}`);
  if (CHANNELS[colour] === undefined) throw badTexture(`colour type ${colour} does not exist`);
  if (depth !== 8) throw badTexture(`bit depth ${depth} is not supported, only 8`);
  if (bytes[at + 10] !== 0) throw badTexture(`unknown compression method ${bytes[at + 10]}`);
  if (bytes[at + 11] !== 0) throw badTexture(`unknown filter method ${bytes[at + 11]}`);
  const interlace = bytes[at + 12];
  if (interlace === 1) throw badTexture('interlaced (Adam7) images are not supported');
  if (interlace !== 0) throw badTexture(`unknown interlace method ${interlace}`);
  return { width, height, colour };
}

// Undo the per-row filters in place (PNG spec, section 9). raw holds height rows of
// 1 filter byte + rowBytes bytes; stores into the Uint8Array wrap modulo 256.
function unfilter(raw: Uint8Array, height: number, rowBytes: number, bpp: number): void {
  const stride = rowBytes + 1;
  for (let y = 0; y < height; y++) {
    const row = y * stride + 1;
    const up = row - stride; // the previous row; only read when y > 0
    const type = raw[row - 1];
    if (type === 0) continue;
    if (type === 1) {
      for (let i = bpp; i < rowBytes; i++) raw[row + i] += raw[row + i - bpp];
    } else if (type === 2) {
      if (y > 0) for (let i = 0; i < rowBytes; i++) raw[row + i] += raw[up + i];
    } else if (type === 3) {
      for (let i = 0; i < rowBytes; i++) {
        const left = i >= bpp ? raw[row + i - bpp] : 0;
        const above = y > 0 ? raw[up + i] : 0;
        raw[row + i] += (left + above) >> 1;
      }
    } else if (type === 4) {
      for (let i = 0; i < rowBytes; i++) {
        const a = i >= bpp ? raw[row + i - bpp] : 0;
        const b = y > 0 ? raw[up + i] : 0;
        const c = i >= bpp && y > 0 ? raw[up + i - bpp] : 0;
        const pa = Math.abs(b - c); // |p - a| with p = a + b - c
        const pb = Math.abs(a - c);
        const pc = Math.abs(a + b - 2 * c);
        raw[row + i] += pa <= pb && pa <= pc ? a : pb <= pc ? b : c;
      }
    } else {
      throw badTexture(`unknown filter type ${type} on row ${y}`);
    }
  }
}

export function decodePng(bytes: Uint8Array): { width: number; height: number; rgba: Uint8Array } {
  const size = bytes.length;
  if (size < 8 || SIGNATURE.some((value, i) => bytes[i] !== value)) throw badTexture('not a PNG file (signature)');
  let header: Header | null = null;
  let palette: Uint8Array | null = null;
  let paletteAlpha: Uint8Array | null = null;
  let colourKey: number[] | null = null;
  const data: Uint8Array[] = [];
  let at = 8;
  for (;;) {
    if (at === size) throw badTexture('missing IEND chunk');
    if (at + 8 > size) throw badTexture('truncated chunk header');
    const length = u32(bytes, at);
    const typeBytes = [bytes[at + 4], bytes[at + 5], bytes[at + 6], bytes[at + 7]];
    if (!typeBytes.every(isLetter)) throw badTexture(`invalid chunk type bytes ${typeBytes.join(',')}`);
    const type = String.fromCharCode(...typeBytes);
    if (length > 0x7fffffff) throw badTexture(`${type} chunk length ${length} is over 2^31 - 1`);
    const start = at + 8;
    const end = start + length;
    if (end + 4 > size) throw badTexture(`truncated ${type} chunk`);
    if (crc32(bytes, at + 4, end) !== u32(bytes, end)) throw badTexture(`CRC mismatch in ${type} chunk`);
    at = end + 4;
    if (header === null && type !== 'IHDR') throw badTexture(`first chunk is ${type}, not IHDR`);
    if (type === 'IHDR') {
      if (header !== null) throw badTexture('second IHDR chunk');
      header = readHeader(bytes, start, length);
    } else if (type === 'PLTE') {
      if (palette !== null) throw badTexture('second PLTE chunk');
      if (length === 0 || length % 3 !== 0 || length > 768) throw badTexture(`PLTE length ${length} is not 3 to 768 bytes in steps of 3`);
      palette = bytes.subarray(start, end);
    } else if (type === 'tRNS') {
      const colour = (header as Header).colour;
      if (colour === 3) {
        if (palette === null) throw badTexture('tRNS before PLTE');
        if (length > palette.length / 3) throw badTexture(`tRNS has ${length} entries for a ${palette.length / 3}-entry palette`);
        paletteAlpha = bytes.subarray(start, end);
      } else if (colour === 0 || colour === 2) {
        const samples = colour === 0 ? 1 : 3;
        if (length !== 2 * samples) throw badTexture(`tRNS length ${length} does not fit colour type ${colour}`);
        colourKey = [];
        for (let s = 0; s < samples; s++) colourKey.push((bytes[start + 2 * s] << 8) | bytes[start + 2 * s + 1]);
      }
      // Types 4 and 6 already carry alpha; a stray tRNS there is ignored.
    } else if (type === 'IDAT') {
      data.push(bytes.subarray(start, end));
    } else if (type === 'IEND') {
      break;
    } else if ((typeBytes[0] & 0x20) === 0) {
      throw badTexture(`unknown critical chunk ${type}`);
    }
    // Other ancillary chunks (pHYs, tEXt, ...) are skipped.
  }
  const { width, height, colour } = header as Header;
  if (data.length === 0) throw badTexture('no IDAT chunk');
  if (colour === 3 && palette === null) throw badTexture('palette image without a PLTE chunk');

  const bpp = CHANNELS[colour];
  const rowBytes = width * bpp;
  const expected = height * (rowBytes + 1);
  let compressed = data[0];
  if (data.length > 1) {
    let total = 0;
    for (const part of data) total += part.length;
    compressed = new Uint8Array(total);
    let offset = 0;
    for (const part of data) {
      compressed.set(part, offset);
      offset += part.length;
    }
  }
  let raw: Uint8Array;
  try {
    raw = inflateSync(compressed, { maxOutputLength: expected });
  } catch (error) {
    const code = (error as { code?: unknown }).code;
    if (code === 'ERR_BUFFER_TOO_LARGE') throw badTexture(`image data is longer than ${expected} bytes for ${width}x${height}`);
    throw badTexture(`image data does not inflate (${String(code ?? (error as Error).message)})`);
  }
  if (raw.length < expected) throw badTexture(`image data is shorter (${raw.length} bytes) than ${expected} bytes for ${width}x${height}`);
  unfilter(raw, height, rowBytes, bpp);

  const rgba = new Uint8Array(width * height * 4);
  if (colour === 6) {
    for (let y = 0; y < height; y++) {
      const s = y * (rowBytes + 1) + 1;
      rgba.set(raw.subarray(s, s + rowBytes), y * rowBytes);
    }
    return { width, height, rgba };
  }
  const key = colourKey;
  for (let y = 0; y < height; y++) {
    let s = y * (rowBytes + 1) + 1;
    let o = y * width * 4;
    for (let x = 0; x < width; x++, s += bpp, o += 4) {
      if (colour === 2) {
        const r = raw[s];
        const g = raw[s + 1];
        const b = raw[s + 2];
        rgba[o] = r;
        rgba[o + 1] = g;
        rgba[o + 2] = b;
        rgba[o + 3] = key !== null && key[0] === r && key[1] === g && key[2] === b ? 0 : 255;
      } else if (colour === 3) {
        const index = raw[s];
        if (3 * index >= (palette as Uint8Array).length) {
          throw badTexture(`palette index ${index} is outside the ${(palette as Uint8Array).length / 3}-entry palette`);
        }
        rgba[o] = (palette as Uint8Array)[3 * index];
        rgba[o + 1] = (palette as Uint8Array)[3 * index + 1];
        rgba[o + 2] = (palette as Uint8Array)[3 * index + 2];
        rgba[o + 3] = paletteAlpha !== null && index < paletteAlpha.length ? paletteAlpha[index] : 255;
      } else {
        const g = raw[s];
        rgba[o] = g;
        rgba[o + 1] = g;
        rgba[o + 2] = g;
        rgba[o + 3] = colour === 4 ? raw[s + 1] : key !== null && key[0] === g ? 0 : 255;
      }
    }
  }
  return { width, height, rgba };
}
