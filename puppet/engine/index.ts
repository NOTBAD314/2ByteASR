// Engine entry: node engine/index.ts
// Protocol 3 (protocol.ts): one JSON request per line on stdin; on stdout one JSON reply per line,
// a render's reply followed at once by exactly `bytes` raw bytes. Requests are answered one at a
// time, in order. While stdout cannot take more (a frame is megabytes) no request is answered and
// stdin is paused; both resume when it drains. stderr is for diagnostics only. When stdin closes
// and every reply has been written the process exits with 0.
import { LineReader, lineTooLong, Session } from './protocol.ts';
import type { LineItem } from './protocol.ts';

const session = new Session();
const reader = new LineReader();
const queue: LineItem[] = [];
let waiting = false;
let inputEnded = false;

// Writes one answer; false when stdout asks to wait for 'drain'.
function answer(item: LineItem): boolean {
  const outcome = 'line' in item ? session.handleLine(item.line) : lineTooLong();
  if (outcome === null) return true;
  let room = process.stdout.write(JSON.stringify(outcome.reply) + '\n');
  if (outcome.frame !== undefined) room = process.stdout.write(outcome.frame) && room;
  return room;
}

function pump(): void {
  while (!waiting && queue.length > 0) {
    if (answer(queue.shift() as LineItem)) continue;
    waiting = true;
    process.stdin.pause();
    process.stdout.once('drain', () => {
      waiting = false;
      if (!inputEnded) process.stdin.resume();
      pump();
    });
  }
}

process.stdout.on('error', () => process.exit(0)); // the reader has gone: nobody is left to answer
process.stdin.on('data', (chunk: Uint8Array) => {
  for (const item of reader.push(chunk)) queue.push(item);
  pump();
});
process.stdin.on('end', () => {
  inputEnded = true;
  for (const item of reader.end()) queue.push(item);
  pump();
});
