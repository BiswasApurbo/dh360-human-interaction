/**
 * Reading the robot's multipart JPEG preview by hand, so the dashboard can show only
 * the newest frame and drop a connection that has queued up old ones.
 */

export interface MjpegFrame {
  jpeg: Uint8Array<ArrayBuffer>;
  /** Robot clock, seconds. */
  capturedAt: number;
}

const HEADER_END = [13, 10, 13, 10];

function indexOfHeaderEnd(data: Uint8Array): number {
  for (let i = 0; i + 3 < data.length; i += 1) {
    if (HEADER_END.every((byte, offset) => data[i + offset] === byte)) return i;
  }
  return -1;
}

/** Returns every frame completed by the bytes received so far. */
export function createMjpegParser(): (chunk: Uint8Array) => MjpegFrame[] {
  let pending = new Uint8Array(0);

  return (chunk) => {
    const joined = new Uint8Array(pending.length + chunk.length);
    joined.set(pending);
    joined.set(chunk, pending.length);
    pending = joined;

    const frames: MjpegFrame[] = [];
    for (;;) {
      const headerEnd = indexOfHeaderEnd(pending);
      if (headerEnd < 0) break;
      const header = new TextDecoder().decode(pending.subarray(0, headerEnd));
      const length = Number(/Content-Length: (\d+)/i.exec(header)?.[1]);
      if (!Number.isFinite(length)) throw new Error("Preview frame without a length");
      const start = headerEnd + HEADER_END.length;
      if (pending.length < start + length) break;
      frames.push({
        jpeg: pending.slice(start, start + length),
        capturedAt: Number(/X-Capture-Timestamp: ([\d.]+)/i.exec(header)?.[1] ?? 0),
      });
      pending = pending.slice(start + length);
    }
    return frames;
  };
}

/**
 * Reports when frames arrive much later than the quickest one seen. Only differences
 * are compared, so the robot and browser clocks do not need to agree.
 */
export function createLagGuard(maxLagSeconds: number): (capturedAt: number, nowMs: number) => boolean {
  let quickest = Number.POSITIVE_INFINITY;
  return (capturedAt, nowMs) => {
    const delay = nowMs / 1000 - capturedAt;
    quickest = Math.min(quickest, delay);
    return delay - quickest > maxLagSeconds;
  };
}

/** What the browser actually received and drew since the last report. */
export function createPreviewStats(now: () => number = Date.now) {
  let since = now();
  let received = 0;
  let shown = 0;
  let bytes = 0;
  let ageMs = 0;
  let maxGapMs = 0;
  let connections = 0;
  let lastFrameAt = since;

  return {
    connected() {
      connections += 1;
    },
    frame(size: number, capturedAt: number) {
      const at = now();
      received += 1;
      bytes += size;
      // Needs both clocks to be network-synchronised, which they normally are.
      ageMs += at - capturedAt * 1000;
      maxGapMs = Math.max(maxGapMs, at - lastFrameAt);
      lastFrameAt = at;
    },
    drawn() {
      shown += 1;
    },
    /** Query parameters for the next report, or null if the window is still short. */
    take(minSeconds = 5): Record<string, string> | null {
      const at = now();
      const seconds = (at - since) / 1000;
      if (seconds < minSeconds) return null;
      const report = {
        pv_fps: (received / seconds).toFixed(1),
        pv_shown_fps: (shown / seconds).toFixed(1),
        pv_kbps: (bytes / seconds / 1000).toFixed(0),
        pv_age_ms: (received ? ageMs / received : 0).toFixed(0),
        pv_gap_ms: Math.max(maxGapMs, at - lastFrameAt).toFixed(0),
        pv_conns: String(connections),
      };
      since = at;
      received = shown = bytes = ageMs = maxGapMs = connections = 0;
      return report;
    },
  };
}
