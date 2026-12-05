/** The preview parser must rebuild frames from arbitrary chunks and notice queued-up lag. */
import assert from "node:assert/strict";
import { createLagGuard, createMjpegParser, createPreviewStats } from "../src/features/people/mjpeg.ts";

const part = (bytes, timestamp) =>
  Buffer.concat([
    Buffer.from(
      `--frame\r\nContent-Type: image/jpeg\r\nContent-Length: ${bytes.length}\r\n` +
        `X-Frame-ID: 1\r\nX-Capture-Timestamp: ${timestamp}\r\n\r\n`
    ),
    Buffer.from(bytes),
    Buffer.from("\r\n"),
  ]);

// Frame bytes that contain the header terminator must not confuse the parser.
const first = [255, 216, 13, 10, 13, 10, 255, 217];
const second = [255, 216, 1, 255, 217];
const stream = Buffer.concat([part(first, "100.000"), part(second, "100.100")]);

for (const size of [1, 7, 64, stream.length]) {
  const parse = createMjpegParser();
  const frames = [];
  for (let i = 0; i < stream.length; i += size) frames.push(...parse(stream.subarray(i, i + size)));
  assert.deepEqual(frames.map((f) => [...f.jpeg]), [first, second], `chunk size ${size}`);
  assert.deepEqual(frames.map((f) => f.capturedAt), [100, 100.1]);
}
console.log("PASS preview frames rebuilt from split chunks");

const isLagging = createLagGuard(2.5);
const skew = 3600; // browser clock an hour ahead of the robot
assert.equal(isLagging(100, (100 + skew + 0.8) * 1000), false);
assert.equal(isLagging(101, (101 + skew + 2.0) * 1000), false);
assert.equal(isLagging(102, (102 + skew + 4.0) * 1000), true);
assert.equal(isLagging(110, (110 + skew + 0.8) * 1000), false);
console.log("PASS preview lag detection ignores clock differences");

let clock = 1_000_000;
const stats = createPreviewStats(() => clock);
stats.connected();
assert.equal(stats.take(), null);
for (let i = 0; i < 10; i += 1) {
  clock += 500;
  stats.frame(8000, (clock - 300) / 1000);
  stats.drawn();
}
assert.deepEqual(stats.take(), {
  pv_fps: "2.0",
  pv_shown_fps: "2.0",
  pv_kbps: "16",
  pv_age_ms: "300",
  pv_gap_ms: "500",
  pv_conns: "1",
});
console.log("PASS browser preview report");
