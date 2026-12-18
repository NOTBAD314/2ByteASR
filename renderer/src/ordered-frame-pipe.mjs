// Keep legacy and masked display shots on their original page cadence.
// Chromium can quantize animated inscription edges differently across pages.
export function batchPolicy(cues) {
  const eligible = cues?.length && cues.every(cue => {
    const theme = cue.visual?.webTheme;
    return theme?.motionSpec?.version === 4 && typeof theme.cueHtml === 'string'
      && !theme.cueHtml.includes('geo-inscription') && !theme.cueHtml.includes('mg-dial');
  });
  return eligible ? {byteBudget:96*1024*1024} : {};
}

// Remotion's callback is synchronous. Only grow the next window after
// measuring actual compressed frames. Never write over the encoder drain.
export async function deliverFrames(frames, capacity, render, consume, options={}) {
  const limit = options.byteBudget;
  let size = capacity;
  let adaptive = Number.isSafeInteger(limit) && limit>0;
  for (let start = 0; start < frames.length;) {
    const batch = frames.slice(start, start + size);
    const buffers = new Map();
    let bytes = 0, largest = 0, overflow = false;
    await render(batch, (buffer,frame) => {
      if (overflow) return;
      if (adaptive) {
        bytes += buffer.byteLength;
        largest = Math.max(largest,buffer.byteLength);
        if (bytes>limit) {overflow=true; return;}
      }
      buffers.set(frame,buffer);
    });
    if (overflow) {
      // No part of this window has reached ffmpeg. Fall back once, without
      // retaining the oversized window or advancing the output cursor.
      buffers.clear();
      size=capacity;
      adaptive=false;
      continue;
    }
    for (const frame of batch) {
      const buffer=buffers.get(frame);
      if (!buffer) throw new Error(`Missing overlay frame ${frame}`);
      await consume(frame,buffer);
      buffers.delete(frame);
    }
    start+=batch.length;
    if (adaptive && largest)
      size=Math.max(capacity,Math.min(72,Math.floor(limit/(2*largest))));
  }
}

export function writeFrame(stream, buffer) {
  if (stream.destroyed || stream.writableEnded) throw new Error('Encoder stdin closed');
  if (stream.write(buffer)) return;
  return new Promise((resolve, reject) => {
    const cleanup = () => {
      stream.off('drain', drain);
      stream.off('error', fail);
      stream.off('close', close);
    };
    const drain = () => { cleanup(); resolve(); };
    const fail = error => { cleanup(); reject(error); };
    const close = () => fail(new Error('Encoder stdin closed before drain'));
    stream.once('drain', drain);
    stream.once('error', fail);
    stream.once('close', close);
    if (stream.destroyed) close();
  });
}
