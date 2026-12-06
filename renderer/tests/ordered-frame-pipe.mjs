import test from 'node:test';
import assert from 'node:assert/strict';
import {EventEmitter} from 'node:events';
import {deliverFrames, writeFrame} from '../src/ordered-frame-pipe.mjs';

test('out of order pages cannot start another batch until stdin drains', async () => {
  const stream = new EventEmitter();
  const started = [], written = [];
  stream.write = value => { written.push(value); return value !== 1; };
  const result = deliverFrames([0,1,2,3,4], 2, async (batch, emit) => {
    started.push(batch); for (const frame of [...batch].reverse()) emit(String(frame), frame);
  }, (frame) => writeFrame(stream, frame));
  await new Promise(resolve => setImmediate(resolve));
  assert.deepEqual(started, [[0,1]]);
  stream.emit('drain');
  await result;
  assert.deepEqual(written, [0,1,2,3,4]);
  assert.equal(stream.listenerCount('close'), 0);
});
for (const event of ['close','error']) {
  test('encoder '+event+' rejects a blocked write', async () => {
    const stream = new EventEmitter();
    stream.write = () => false;
    const pending = writeFrame(stream, Buffer.alloc(1));
    stream.emit(event, new Error('encoder failed'));
    await assert.rejects(pending);
    assert.equal(stream.listenerCount('drain'),0);
  });
}
