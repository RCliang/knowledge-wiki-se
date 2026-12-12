import type { StreamEvent } from './api';

/** Reads what an event stream sends. A frame ends with a blank line and carries its event in one or
 * more `data:` lines; frames arrive in pieces, so what is not whole yet waits for what comes next. */
export function createSSEReader(onEvent: (event: StreamEvent) => void) {
  let buffer = '';
  return (text: string): void => {
    buffer = (buffer + text).replace(/\r\n/g, '\n');
    let end: number;
    while ((end = buffer.indexOf('\n\n')) !== -1) {
      const frame = buffer.slice(0, end);
      buffer = buffer.slice(end + 2);
      const data = frame
        .split('\n')
        .filter((line) => line.startsWith('data:'))
        .map((line) => line.slice(5).trimStart());
      if (data.length === 0) continue;
      try {
        onEvent(JSON.parse(data.join('\n')) as StreamEvent);
      } catch {
        // a malformed frame is skipped: the next one stands on its own
      }
    }
  };
}
