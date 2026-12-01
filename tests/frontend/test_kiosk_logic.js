// Runs the real kiosk.html script against a minimal DOM to check display ordering.
const assert = require("assert");
const fs = require("fs");
const path = require("path");
const vm = require("vm");

const html = fs.readFileSync(
  path.join(__dirname, "../../src/dh360_hi/api/static/kiosk.html"),
  "utf8",
);
const script = html.split("<script>")[1].split("</script>")[0];

const elements = {};
const element = () => ({
  textContent: "",
  className: "",
  style: {},
  classList: { add() {}, remove() {} },
  addEventListener() {},
  appendChild() {},
});
const document = {
  getElementById: (id) => (elements[id] ||= element()),
  createElement: element,
};
const timers = [];
const frames = [];
let source = null;
class EventSource {
  constructor() {
    source = this;
  }
  close() {}
}
const context = {
  document,
  EventSource,
  console,
  window: { addEventListener() {} },
  setTimeout: (fn, ms) => timers.push({ fn, ms }),
  clearTimeout: (id) => {
    if (id) timers[id - 1] = null;
  },
  requestAnimationFrame: (fn) => frames.push(fn),
  cancelAnimationFrame: (id) => {
    if (id) frames[id - 1] = null;
  },
  fetch: () => new Promise(() => {}),
};
vm.createContext(context);
vm.runInContext(script + "\n;connectSSE();", context);

const answer = () => document.getElementById("subtitle-robot").textContent;
const question = () => document.getElementById("subtitle-user").textContent;
const send = (data) =>
  source.onmessage({
    data: JSON.stringify({ language: "en", robot_id: "Kb-001", state: "idle", ...data }),
  });
const turn = (revision, id, query, response, status, instance = "boot-1") => ({
  instance_id: instance,
  revision,
  turn_id: id,
  turn_status: status,
  last_user_query: query,
  last_robot_response: response,
});

send(turn(3, "t1", "Services?", "Answer one", "completed"));
assert.strictEqual(answer(), "Answer one");

// A new question must not be shown above the previous answer
send(turn(4, "t2", "Location?", "", "waiting"));
assert.ok(question().includes("Location?"));
assert.strictEqual(answer(), "Thinking...");

send(turn(6, "t2", "Location?", "Answer two", "speaking"));
assert.strictEqual(answer(), "Answer two");

// A delayed snapshot of the old turn is ignored, as is a duplicate of the current one
send(turn(3, "t1", "Services?", "Answer one", "completed"));
assert.strictEqual(answer(), "Answer two");
assert.ok(question().includes("Location?"));
send(turn(6, "t2", "Location?", "Answer two", "speaking"));
assert.strictEqual(answer(), "Answer two");

// Interrupted before an answer: no stale text
send(turn(8, "t3", "Hours?", "", "interrupted"));
assert.strictEqual(answer(), "Interrupted");
send(turn(9, "t4", "Fees?", "", "failed"));
assert.strictEqual(answer(), "Error");

// After a backend restart revisions begin again and are accepted
send(turn(1, "n1", "Hello?", "Fresh answer", "completed", "boot-2"));
assert.strictEqual(answer(), "Fresh answer");

console.log("PASS: kiosk display ordering");

// --- Long answers scroll horizontally to the end; short answers stay still ---
const viewport = document.getElementById("answer-viewport");
const runScrollDelay = () => {
  const pending = timers.findIndex((timer) => timer && timer.ms === 2500);
  assert.ok(pending >= 0, "an answer schedules its scroll");
  const { fn } = timers[pending];
  timers[pending] = null;
  fn();
};
const runFrames = (untilMs, stepMs = 500) => {
  const positions = [];
  for (let now = 0; now <= untilMs; now += stepMs) {
    const pending = frames.findIndex(Boolean);
    if (pending < 0) break;
    const fn = frames[pending];
    frames[pending] = null;
    fn(now);
    positions.push(viewport.scrollLeft);
  }
  return positions;
};
const clearScroll = () => {
  timers.length = 0;
  frames.length = 0;
};

clearScroll();
Object.assign(viewport, { scrollWidth: 600, clientWidth: 600, scrollLeft: 0 });
send(turn(2, "n2", "Short?", "Short answer.", "speaking", "boot-2"));
runScrollDelay();
assert.strictEqual(frames.filter(Boolean).length, 0, "short answers stay stationary");

clearScroll();
const longAnswer = "This is a long answer. ".repeat(40).trim();
Object.assign(viewport, { scrollWidth: 5600, clientWidth: 600, scrollLeft: 0 });
send(turn(3, "n3", "Long?", longAnswer, "speaking", "boot-2"));
assert.strictEqual(answer(), longAnswer, "the displayed text is the full spoken text");
runScrollDelay();
const first = runFrames(10000);
assert.ok(first.at(-1) > 0 && first.at(-1) < 5000, "scrolls gradually");

// A repeated snapshot of the same answer must not restart the scroll
send(turn(4, "n3", "Long?", longAnswer, "completed", "boot-2"));
assert.strictEqual(viewport.scrollLeft, first.at(-1));
assert.strictEqual(timers.filter((timer) => timer && timer.ms === 2500).length, 0);

const rest = runFrames(600000);
assert.strictEqual(viewport.scrollLeft, 5000, "reaches the end");
assert.ok(rest.every((position, i) => i === 0 || position >= rest[i - 1]));
// Frames are 0.5 s apart, so each step shows the speed: never faster than 120 px/s
assert.ok(first.every((position, i) => i === 0 || position - first[i - 1] <= 60));
assert.strictEqual(viewport.scrollTop, undefined, "never scrolls vertically");
assert.strictEqual(frames.filter(Boolean).length, 0, "stops at the end");

// A new answer starts again from the start, even when its text is identical
send(turn(6, "n4", "Again?", longAnswer, "speaking", "boot-2"));
assert.strictEqual(viewport.scrollLeft, 0);

console.log("PASS: kiosk answer auto-scroll");

// --- The brand name and idle greeting follow the configured language, live ---
const badge = () => document.getElementById("badge-robot-id").textContent;
const idle = (revision, language, name) =>
  send({ instance_id: "boot-3", revision, language, name, turn_id: "", last_user_query: "", last_robot_response: "" });
idle(1, "bn", "কেবিকন");
assert.strictEqual(badge(), "কেবিকন");
assert.ok(answer().includes("কেবিকন") && !answer().includes("KBCON"));
idle(2, "en", "KBCON");
assert.strictEqual(badge(), "KBCON");
assert.ok(answer().includes("KBCON") && !answer().includes("কেবিকন"));
idle(3, "bn", "কেবিকন");
assert.strictEqual(badge(), "কেবিকন");
assert.ok(answer().includes("কেবিকন"));
// A custom robot name is shown as written
idle(4, "bn", "Reception Bot");
assert.strictEqual(badge(), "Reception Bot");

console.log("PASS: kiosk brand name follows language");
