// Remotion's onFrameBuffer is synchronous. Bound the producer as well as
// the writable queue: no subsequent batch starts while the encoder is full.
export async function deliverFrames(frames, capacity, render, consume) {
  for (let start = 0; start < frames.length; start += capacity) {
    const batch = frames.slice(start, start + capacity);
    const buffers = new Map();
    await render(batch, (buffer, frame) => buffers.set(frame, buffer));
    for (const frame of batch) {
      const buffer = buffers.get(frame);
      if (!buffer) throw new Error(`Missing overlay frame ${frame}`);
      await consume(frame, buffer);
      buffers.delete(frame);
    }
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
