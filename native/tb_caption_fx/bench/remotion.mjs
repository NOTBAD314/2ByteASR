// Bench only. Pass a JSON manifest with absolute renderer, props and scratch
// paths plus previewFrames, exportFrames, pages and optional samples (indices).
// The caller bounds total runtime and owns the subprocess tree. Never start
// the Studio service: it can update files under the installed renderer.
import fs from 'node:fs';
import path from 'node:path';
import {createRequire} from 'node:module';
import {pathToFileURL} from 'node:url';
import {inflateSync, crc32} from 'node:zlib';

const signature = Buffer.from('89504e470d0a1a0a', 'hex');
const send = (type, value) => process.stdout.write(JSON.stringify({type, ...value}) + '\n');
const read = file => JSON.parse(fs.readFileSync(file, 'utf8'));

// Chrome's optimizeForSpeed capture emits RGBA8 PNG with Up scanlines.
// Inflate via Node's native zlib then undo the filter into one reusable,
// tightly packed straight RGBA frame. Reject unexpected encodings rather
// than timing a partial decode. This is for renderer output only.
function chromeDecoder(width, height) {
  const stride = width * 4;
  const bytes = (stride + 1) * height;
  const rgba = Buffer.allocUnsafe(stride * height);
  const zero = Buffer.alloc(stride);
  return (png) => {
    if (!png.subarray(0, 8).equals(signature) || png.readUInt32BE(16) !== width ||
        png.readUInt32BE(20) !== height || png.readUInt16BE(24) !== 0x0806 ||
        png.readUIntBE(26, 3) !== 0) throw new Error('Expected non-interlaced RGBA8 PNG');
    const chunks = [];
    for (let i = 8; i < png.length;) {
      const n = png.readUInt32BE(i);
      if (i + n + 12 > png.length) throw new Error('Truncated PNG chunk');
      if (png.toString('ascii', i + 4, i + 8) === 'IDAT') chunks.push(png.subarray(i + 8, i + 8 + n));
      i += n + 12;
    }
    const data = inflateSync(Buffer.concat(chunks), {chunkSize: bytes + 1, maxOutputLength: bytes});
    if (data.length !== bytes) throw new Error('Wrong PNG scanline length');
    for (let y = 0; y < height; y++) {
      const dst = y * stride;
      const src = dst + y;
      if (data[src] === 0 || (data[src] === 2 && !y)) {
        data.copy(rgba, dst, src + 1, src + 1 + stride);
      } else if (data[src] === 2) {
        // Fully transparent regions often have hundreds of identical rows.
        if (!data.compare(zero, 0, stride, src + 1, src + 1 + stride)) {
          rgba.copyWithin(dst, dst - stride, dst);
        } else {
          for (let x = 0; x < stride; x++) rgba[dst + x] = data[src + 1 + x] + rgba[dst - stride + x];
        }
      } else {
        throw new Error('Unexpected PNG filter ' + data[src] + ' in bundled Chromium');
      }
    }
    return rgba;
  };
}

const {renderer, props, scratch, previewFrames, exportFrames, pages, samples = [], browser: configured, gl} =
  read(process.argv[2]);
if (![renderer, props, scratch].every(name => path.isAbsolute(name))) throw new Error('Use absolute paths');
const inputProps = read(props);
const {width, height, fps, durationInFrames} = inputProps;
function check(n, min, max) {
  if (!Number.isSafeInteger(n) || n < min || n > max) throw new Error('Invalid benchmark parameter: ' + n);
}
check(width, 1, 8192);
check(height, 1, 8192);
check(durationInFrames, 2, 100000);
check(previewFrames, 2, durationInFrames);
check(exportFrames, 1, durationInFrames);
check(pages, 1, 4);
check(samples.length, 0, 16);
for (const frame of samples) check(frame, 0, Math.max(previewFrames, exportFrames) - 1);
fs.mkdirSync(scratch, {recursive: true});
Object.assign(process.env, {TEMP: scratch, TMP: scratch, TMPDIR: scratch, LOCALAPPDATA: scratch,
  TWOBYTEASR_RENDERER_DISABLE_DISK_CACHE: '1'});
delete process.env.TWOBYTEASR_CHILD_PROCESS_LOG;
delete process.env.TWOBYTEASR_EXPORT_JOB_ID;
process.chdir(renderer);
const require = createRequire(path.join(renderer, 'package.json'));
require('./process_policy.cjs');
require('./export_bootstrap.cjs');
const {renderFrames, selectComposition} = require('@remotion/renderer');
const local = name => import(pathToFileURL(path.join(renderer, name)));
const {exportBundle} = await local('export-bundle.mjs');
const {localBrowserExecutable, openExportBrowser} = await local('export-browser.mjs');
const {installBundleBoundary} = await local('resource-boundary.mjs');
const executable = await localBrowserExecutable(renderer, configured);
const decode = chromeDecoder(width, height);
const saved = new Map();
const crc = {};
let bundle, browser;
const prepared = await exportBundle((type, event) => {
  if (type === 'bundle_ready') bundle = event;
});
try {
  if (gl) {
    // Optional hardware-control run, separate from the shipped defaults.
    if (!['angle', 'vulkan'].includes(gl)) throw new Error('Unknown graphics API');
    const {browserModeForExecutable} = await local('export-browser.mjs');
    browser = await require('@remotion/renderer').openBrowser('chrome', {
      browserExecutable: executable, chromeMode: browserModeForExecutable(executable),
      logLevel: 'error', chromiumOptions: {gl},
    });
    browser.exportPagesCreated = 0;
    for (const context of browser.browserContexts()) {
      const create = context.newPage.bind(context);
      context.newPage = async (options) => {
        const page = await create(options);
        browser.exportPagesCreated++;
        return page;
      };
    }
  } else {
    browser = await openExportBrowser(executable, executable);
  }
  const blocked = [];
  const {serveUrl} = prepared;
  await installBundleBoundary(browser, serveUrl, event => blocked.push(event.resourceType));
  const options = {serveUrl, inputProps, puppeteerInstance: browser, logLevel: 'error', timeoutInMilliseconds: 30000};
  const composition = await selectComposition({...options, id: 'SubtitleOverlay'});
  if (composition.width !== width || composition.height !== height || composition.fps !== fps ||
      composition.durationInFrames !== durationInFrames) throw new Error('Composition metadata mismatch');

  // One Chromium page for timed single-frame playback; one page pool for
  // contiguous export. Keep the same browser. renderFrames callbacks are
  // synchronous and may arrive out of order across pages. Bound retained
  // compressed frames, decode in order, and time through the last RGBA.
  async function measure(kind, count, concurrency) {
    const preview = kind === 'preview';
    const pagesBefore = browser.exportPagesCreated;
    const pending = new Map();
    const latencies = [];
    let next = 0, buffered = 0, peak = 0, decodeMs = 0;
    let start = performance.now(), last = start;
    function receive(png, index) {
      check(index, next, count - 1);
      if (pending.has(index)) throw new Error('Duplicate frame ' + index);
      pending.set(index, png);
      buffered += png.length;
      peak = Math.max(peak, buffered);
      if (peak > 96 * 1024 * 1024) throw new Error('Reorder buffer exceeded 96 MiB');
      while (pending.has(next)) {
        const image = pending.get(next);
        pending.delete(next);
        buffered -= image.length;
        const before = performance.now();
        const rgba = decode(image);
        const done = performance.now();
        if (preview && !next) {
          send('first', {cold_ms: done, decode_ms: done - before, width, height, fps, bytes: rgba.length});
          start = done;
        } else {
          if (preview) latencies.push(done - last);
          decodeMs += done - before;
        }
        last = done;
        if (samples.includes(next)) {
          const key = kind + '-' + next;
          saved.set(key, image);
          crc[key] = crc32(rgba);
        }
        next++;
        if (next % 100 === 0) send('progress', {kind, done: next, total: count});
      }
    }
    await renderFrames({...options, composition, outputDir: null, imageFormat: 'png', concurrency,
      frameRange: [0, count - 1], onStart: () => {}, onFrameUpdate: () => {}, onFrameBuffer: receive});
    if (next !== count || pending.size || blocked.length) {
      throw new Error(JSON.stringify({kind, next, expected: count, blocked}));
    }
    const ms = last - start;
    const frames = count - Number(preview);
    send(kind, {frames, ms, fps: 1000 * frames / ms, decode_ms: decodeMs,
      pages: browser.exportPagesCreated - pagesBefore, reorder_bytes: peak,
      bytes: frames * width * height * 4, ...(preview ? {latencies_ms: latencies} : {})});
  }
  await measure('preview', previewFrames, 1);
  await measure('export', exportFrames, pages);
  // Query the owned browser after the timed work. Headless builds can use
  // software compositing even on a machine with a discrete GPU.
  const info = (await browser.connection.send('SystemInfo.getInfo')).value.gpu;
  send('gpu', {renderer: info.auxAttributes?.glRenderer, devices: info.devices.map(
    ({deviceString, vendorString}) => ({deviceString, vendorString})),
    compositing: info.featureStatus?.gpu_compositing, raster: info.featureStatus?.rasterization});
} finally {
  try { await browser?.close({silent: true}); }
  finally { await prepared.release(); }
}
for (const [key, image] of saved) fs.writeFileSync(path.join(scratch, key + '.png'), image, {flag: 'wx'});
send('complete', {node: process.version, remotion: read(path.join(renderer,
  'node_modules/@remotion/renderer/package.json')).version, executable, bundle, rgba_crc32: crc});
