/**
 * Live preview transport. The robot only sends frames the browser keeps confirming,
 * so nothing old can pile up on the way; a silent connection is reopened.
 */
import { createMjpegParser, createPreviewStats } from "./mjpeg.ts";

const STALL_MS = 4000;
const RETRY_MS = 500;
const CONFIRM_SPACING_MS = 300;
// Enough to keep confirming every 300 ms on a round trip of a few seconds.
const MAX_CONFIRMS_IN_FLIGHT = 8;

export interface PreviewOptions {
  /** ".../enrollment/sessions" of the person being enrolled. */
  sessionsUrl: string;
  getHeaders: () => Promise<Record<string, string>>;
  onFrame: (jpeg: Uint8Array<ArrayBuffer>) => void;
  stats: ReturnType<typeof createPreviewStats>;
  signal: AbortSignal;
}

export async function runPreview(options: PreviewOptions): Promise<void> {
  const { sessionsUrl, getHeaders, onFrame, stats, signal } = options;
  const viewer = Math.random().toString(36).slice(2);

  let latest = 0;
  let confirmed = 0;
  let confirming = 0;
  let nextConfirmAt = 0;
  let timer: ReturnType<typeof setTimeout> | null = null;

  const confirm = () => {
    if (signal.aborted || latest === confirmed || timer || confirming >= MAX_CONFIRMS_IN_FLIGHT) return;
    const wait = nextConfirmAt - Date.now();
    if (wait > 0) {
      timer = setTimeout(() => {
        timer = null;
        confirm();
      }, wait);
      return;
    }
    const sequence = latest;
    confirmed = sequence;
    confirming += 1;
    nextConfirmAt = Date.now() + CONFIRM_SPACING_MS;
    const query = new URLSearchParams({ viewer, seq: String(sequence), ...stats.take() });
    void (async () => {
      try {
        await fetch(`${sessionsUrl}/preview-ack?${query}`, {
          method: "POST",
          headers: await getHeaders(),
          signal: AbortSignal.any([signal, AbortSignal.timeout(STALL_MS)]),
        });
      } catch {
        // A lost confirmation is covered by the next one.
      } finally {
        confirming -= 1;
        confirm();
      }
    })();
  };

  while (!signal.aborted) {
    const connection = new AbortController();
    const close = () => connection.abort();
    signal.addEventListener("abort", close, { once: true });
    let stall = setTimeout(close, STALL_MS * 2);
    try {
      const res = await fetch(`${sessionsUrl}/stream?viewer=${viewer}`, {
        headers: { ...(await getHeaders()), Accept: "multipart/x-mixed-replace" },
        cache: "no-store",
        signal: connection.signal,
      });
      if (res.ok && res.body) {
        stats.connected();
        latest = confirmed = 0;
        const parse = createMjpegParser();
        const reader = res.body.getReader();
        for (;;) {
          const { done, value } = await reader.read();
          if (done) break;
          const frames = parse(value);
          // Frames that arrived together are already old except the last one.
          const frame = frames.at(-1);
          if (!frame) continue;
          for (const each of frames) stats.frame(each.jpeg.length, each.capturedAt);
          clearTimeout(stall);
          stall = setTimeout(close, STALL_MS);
          onFrame(frame.jpeg);
          latest = frame.sequence;
          confirm();
        }
      }
    } catch {
      // Closed or interrupted; reconnect below unless the dialog is done.
    }
    clearTimeout(stall);
    connection.abort();
    signal.removeEventListener("abort", close);
    if (!signal.aborted) await new Promise((resolve) => setTimeout(resolve, RETRY_MS));
  }
  if (timer) clearTimeout(timer);
}
