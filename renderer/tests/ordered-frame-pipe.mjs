import test from 'node:test';
import assert from 'node:assert/strict';
import {EventEmitter} from 'node:events';
import {batchPolicy, deliverFrames, writeFrame} from '../src/ordered-frame-pipe.mjs';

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

test('legacy, mixed and scanned glyphs keep their original cadence',()=>{
  const cue=(version,cueHtml)=>({visual:{webTheme:{motionSpec:{version},cueHtml}}});
  const art=cue(4,'geo-inlay');
  assert.equal(batchPolicy([art]).byteBudget,96*1024*1024);
  for(const sibling of [cue(4,'geo-inscription'),cue(4,'mg-dial'),cue(3,'old'),{}])
    assert.deepEqual(batchPolicy([art,sibling]),{});
  assert.deepEqual(batchPolicy([]),{});
});

test('v4 grows batches after measuring PNG bytes, keeps order and bounds the retry',async()=>{
  const starts=[], received=[];
  const frames=Array.from({length:20},(_,i)=>i);
  await deliverFrames(frames,2,async(batch,emit)=>{
    starts.push(batch.length);
    for(const i of batch.slice().reverse())emit(Buffer.alloc(i<3?1:8,i),i);
  },async (n,b)=>received.push(b[0]),{byteBudget:16});
  assert.ok(starts[1]>2);
  assert.deepEqual(received,frames);
  assert.ok(starts.length<=11);
});
