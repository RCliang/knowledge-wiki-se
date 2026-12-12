import { describe, expect, it } from 'vitest';
import type { StreamEvent } from '../api';
import { createSSEReader } from '../sse';

/** What a reader makes of the text an event stream sent, chunk by chunk. */
function read(...chunks: string[]): StreamEvent[] {
  const events: StreamEvent[] = [];
  const reader = createSSEReader((event) => events.push(event));
  for (const chunk of chunks) reader(chunk);
  return events;
}

describe('reading an event stream', () => {
  it('delivers each frame once it is whole, across the chunks it came in', () => {
    expect(read('data: {"type":"a"}\n\nda', 'ta: {"type":"b","te', 'xt":"x"}\n\n')).toEqual([
      { type: 'a' },
      { type: 'b', text: 'x' },
    ]);
  });

  it('reads a stream that arrives one character at a time', () => {
    const text = 'data: {"type":"a","step":1}\n\ndata: {"type":"b"}\n\n';
    expect(read(...text.split(''))).toEqual([{ type: 'a', step: 1 }, { type: 'b' }]);
  });

  it('joins the data lines of one frame', () => {
    expect(read('data: {"type":\ndata: "split"}\n\n')).toEqual([{ type: 'split' }]);
  });

  it('reads frames that end in carriage returns too', () => {
    expect(read('data: {"type":"a"}\r\n\r\ndata: {"type":"b"}\r\n\r\n')).toEqual([
      { type: 'a' },
      { type: 'b' },
    ]);
  });

  it('skips a frame with no data and one that is malformed, and reads on', () => {
    expect(read('event: ping\n\n', 'data: {not json}\n\n', 'data: {"type":"ok"}\n\n')).toEqual([{ type: 'ok' }]);
  });

  it('holds back text that no frame ends yet', () => {
    expect(read('data: {"type":"a"}\n')).toEqual([]);
    expect(read('data: {"type":"a"}\n\n', 'data: {"type":"b"}')).toEqual([{ type: 'a' }]);
    expect(read('data: {"type":"a"}\n', '\n')).toEqual([{ type: 'a' }]); // the end of it came after
  });
});
