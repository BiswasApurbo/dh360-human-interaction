// Replays ghost touches recorded on the robot's panel against the real kiosk.html script.
const assert = require("assert");
const fs = require("fs");
const path = require("path");
const vm = require("vm");

const html = fs.readFileSync(
  path.join(__dirname, "../../src/dh360_hi/api/static/kiosk.html"),
  "utf8",
);
const script = html.split("<script>")[1].split("</script>")[0];

const listeners = {};
const element = (id) => ({
  id,
  textContent: "",
  className: "",
  style: {},
  classList: { add() {}, remove() {} },
  addEventListener(type, fn) {
    listeners[`${id}:${type}`] = fn;
  },
  appendChild() {},
  remove() {},
  getBoundingClientRect: () => ({ left: 0, top: 0 }),
});
const elements = {};
let now = 0;
let timers = [];
const posts = [];
const context = {
  document: {
    getElementById: (id) => (elements[id] ||= element(id)),
    createElement: () => element("new"),
  },
  EventSource: class {
    close() {}
  },
  console,
  window: {
    addEventListener(type, fn) {
      listeners[`window:${type}`] = fn;
    },
  },
  setTimeout: (fn, ms) => timers.push({ fn, at: now + ms }),
  clearTimeout: (id) => {
    if (id) timers[id - 1] = null;
  },
  requestAnimationFrame: () => 0,
  cancelAnimationFrame() {},
  fetch: (url, options) => {
    if (options && options.method === "POST") posts.push(url);
    return new Promise(() => {});
  },
};
vm.createContext(context);
vm.runInContext(script, context);

function advance(to) {
  for (;;) {
    const due = timers
      .map((t, i) => ({ t, i }))
      .filter(({ t }) => t && t.at <= to)
      .sort((a, b) => a.t.at - b.t.at)[0];
    if (!due) break;
    timers[due.i] = null;
    now = due.t.at;
    due.t.fn();
  }
  now = to;
}

let nextId = 1;
// Each contact is [x as a share of the width, start ms, duration ms].
function tap(contacts) {
  posts.length = 0;
  const base = now + 1000;
  const events = [];
  for (const [x, start, duration] of contacts) {
    const pointerId = nextId++;
    const side = x < 0.5 ? "touch-left" : "touch-right";
    const point = { pointerId, clientX: x * 1024, clientY: 400 };
    events.push([base + start, `${side}:pointerdown`, point]);
    if (duration !== null) events.push([base + start + duration, "window:pointerup", point]);
  }
  events.sort((a, b) => a[0] - b[0]);
  for (const [at, key, point] of events) {
    advance(at);
    listeners[key]({ ...point, timeStamp: at });
  }
  advance(now + 3000);
  return [...posts];
}

const INTERRUPT = ["/kiosk/interrupt"];
const MUTE = ["/kiosk/mute"];

// Plain single taps keep working on both halves.
assert.deepStrictEqual(tap([[0.8, 0, 90]]), INTERRUPT);
assert.deepStrictEqual(tap([[0.2, 0, 90]]), MUTE);

// Recorded while only the right half was being tapped: exactly one interrupt each.
const recorded = [
  [[0.73, 0, 56], [0.31, 10, 27]],
  [[0.8, 0, 73], [0.43, 20, 28]],
  [[0.24, 0, 43], [0.77, 0, 102]],
  [[0.16, 0, 73], [0.34, 0, 73], [0.78, 0, 73]],
  [[0.53, 0, 58], [0.78, 0, 88], [0.23, 50, 27]],
  [[0.75, 0, 100], [0.39, 20, 58], [0.46, 20, 71]],
  [[0.4, 0, 57], [0.76, 0, 86], [0.15, 10, 42], [0.03, 30, 40]],
  [[0.75, 0, 102], [0.27, 50, 58], [0.09, 80, 29]],
  [[0.77, 0, 57], [0.22, 10, 14], [0.27, 10, 42]],
  [[0.74, 0, 86], [0.23, 10, 15], [0.89, 10, 15], [0.04, 10, 72]],
];
for (const contacts of recorded) {
  assert.deepStrictEqual(tap(contacts), INTERRUPT, JSON.stringify(contacts));
}

// A release that never arrives must not leave the screen unresponsive.
assert.deepStrictEqual(tap([[0.8, 0, null]]), INTERRUPT);
assert.deepStrictEqual(tap([[0.2, 0, 90]]), MUTE);

console.log("kiosk touch: all checks passed");
