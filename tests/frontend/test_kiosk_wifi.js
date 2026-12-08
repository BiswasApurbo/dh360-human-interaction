// Runs the real kiosk_wifi.js against a small DOM: start-up gate, typing and ghost touches.
const assert = require("assert");
const fs = require("fs");
const path = require("path");
const vm = require("vm");

const script = fs.readFileSync(
  path.join(__dirname, "../../src/dh360_hi/api/static/kiosk_wifi.js"),
  "utf8",
);

function element() {
  const node = {
    children: [], dataset: {}, listeners: {}, className: "", own: "",
    classList: {
      list: new Set(),
      add(c) { this.list.add(c); },
      remove(c) { this.list.delete(c); },
      contains(c) { return this.list.has(c); },
    },
    append(...more) { node.children.push(...more); },
    addEventListener(type, fn) { node.listeners[type] = fn; },
    get textContent() { return node.own; },
    set textContent(value) { node.own = value; node.children = []; },
    closest() { return node.dataset.action ? node : null; },
  };
  return node;
}
const all = (node) => [node, ...node.children.flatMap(all)];

const body = element();
const windowListeners = {};
let timers = [];
let connected = false;
let attempt = 0;
let result = null;
const posted = [];
const context = {
  document: {
    head: element(), body, createElement: element,
    addEventListener() {},
  },
  window: { addEventListener: (type, fn) => (windowListeners[type] ||= []).push(fn) },
  setTimeout: (fn, ms) => { timers.push({ fn, ms, id: timers.length + 1 }); return timers.length; },
  clearTimeout: (id) => { if (id) timers[id - 1].fn = null; },
  fetch: async (url, options) => {
    if (options) posted.push({ url, ...JSON.parse(options.body), header: options.headers["X-Kiosk"] });
    const data = url.endsWith("/networks")
      ? { networks: [{ ssid: "Venue", signal: 80, secured: true, supported: true, saved: false, active: false }] }
      : { connected, ssid: connected ? "Venue" : null, attempt, result };
    if (url.endsWith("/connect")) {
      // The browser drops the open request when the network changes under it.
      attempt += 1;
      result = "ok";
      connected = true;
      throw new TypeError("net::ERR_NETWORK_CHANGED");
    }
    return { ok: true, json: async () => data };
  },
};
vm.createContext(context);
vm.runInContext(script, context);

const flush = () => new Promise((resolve) => setImmediate(resolve));
async function run(ms) {
  for (const timer of timers.slice()) {
    if (timer.ms === ms && timer.fn) { const fn = timer.fn; timer.fn = null; fn(); }
  }
  await flush();
}
const overlay = () => body.children[0];
const find = (action) => all(overlay()).find((n) => n.dataset.action === action);
let clock = 0;
let pointer = 0;
const fire = (type, event) => (windowListeners[type] || []).forEach((fn) => fn(event));
// Each touch is [action, how long it stayed down]; several at once model ghost contacts.
async function touch(...touches) {
  const events = touches.map(([action, held]) => ({ pointerId: ++pointer, target: find(action), held }));
  for (const event of events) overlay().listeners.pointerdown({ ...event, timeStamp: clock });
  for (const event of events) fire("pointerup", { pointerId: event.pointerId, timeStamp: clock + event.held });
  clock += 1000;
  await run(80);
  await flush();
}

(async () => {
  await flush();
  assert(overlay().classList.contains("open"), "no network: the setup covers the face at once");
  assert(!find("close") && !find("net:0"), "first it waits for a saved network");
  for (let check = 0; check < 10; check += 1) await run(2000);
  await flush();
  assert(find("net:0"), "then it lists the networks");
  assert(!find("close"), "the start-up gate cannot be skipped");

  await touch(["net:0", 90]);
  // A ghost next to the finger must not add a second letter.
  await touch(["char:q", 8], ["char:w", 120]);
  for (const key of "elcome1") await touch([`char:${key}`, 60]);
  await touch(["shift", 60]);
  await touch(["char:A", 60]);
  await touch(["erase", 60]);
  await touch(["connect", 60]);
  await run(1500);
  await flush();
  assert(all(overlay()).some((n) => n.textContent === "সংযুক্ত হয়েছে"),
    "a cut-off request must not be reported as a failure");
  assert.deepStrictEqual(posted, [
    { url: "/kiosk/wifi/connect", ssid: "Venue", password: "welcome1", header: "1" },
  ]);
  await run(2500);
  assert(!overlay().classList.contains("open"), "the face appears after connecting");

  // The network is lost later: it opens after three checks and may be closed.
  connected = false;
  await run(3000);
  await run(10000);
  await run(10000);
  await run(10000);
  await flush();
  assert(overlay().classList.contains("open") && find("close"), "opens again, with a way back");
  await touch(["close", 60]);
  connected = true;
  await run(10000);

  const corner = body.children[1];
  corner.listeners.pointerdown({ pointerId: 99 });
  fire("pointerup", { pointerId: 99 });
  await run(300);
  await run(3000);
  assert(!overlay().classList.contains("open"), "a short tap does not open it");

  // The panel loses the finger for an instant while it is held: still one long press.
  corner.listeners.pointerdown({ pointerId: 100 });
  fire("pointercancel", { pointerId: 100 });
  corner.listeners.pointerdown({ pointerId: 101 });
  await run(300);
  await run(3000);
  assert(overlay().classList.contains("open"), "holding the corner opens it");

  // A robot that is already online never sees the setup at start-up.
  const before = body.children.length;
  vm.runInContext(script, context);
  await flush();
  assert(!body.children[before].classList.contains("open"), "online: straight to the face");
  console.log("kiosk wifi checks passed");
})().catch((error) => { console.error(error); process.exit(1); });
