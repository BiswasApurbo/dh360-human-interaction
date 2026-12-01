/**
 * Knowledge-mode card state and dashboard answer/speech association.
 */
import assert from "node:assert/strict";
import {
  findActiveMode,
  getModeCardState,
  robotCategoryForMode,
} from "../src/features/knowledge-base/mode-assignment.ts";
import { consumeSseStream, createSpeechGate } from "../src/features/assistant/stream-utils.ts";

const hospital = (mode_id) => ({ mode_id, category: "hospital" });
const university = (mode_id) => ({ mode_id, category: "university" });
const MODES = [
  hospital("hosp-square"),
  hospital("hosp-greenlife"),
  hospital("hosp-ewmch"),
  university("univ-ewu"),
  university("univ-bup"),
  university("univ-buhs"),
];
const states = (robot) =>
  Object.fromEntries(MODES.map((m) => [m.mode_id, getModeCardState(robot, m, MODES)]));

// Healthcare robot assigned Green Life: exactly one active card, universities offered as a category switch
const kb001 = { category: "healthcare", knowledgeModeId: "hosp-greenlife" };
assert.deepEqual(states(kb001), {
  "hosp-square": "change",
  "hosp-greenlife": "active",
  "hosp-ewmch": "change",
  "univ-ewu": "switch",
  "univ-bup": "switch",
  "univ-buhs": "switch",
});

// After the persisted assignment changes, the badge follows it
assert.equal(states({ ...kb001, knowledgeModeId: "hosp-square" })["hosp-square"], "active");
assert.equal(states({ ...kb001, knowledgeModeId: "hosp-square" })["hosp-greenlife"], "change");

// University equivalent
const campus = { category: "institution", knowledgeModeId: "univ-bup" };
assert.equal(states(campus)["univ-bup"], "active");
assert.equal(states(campus)["univ-buhs"], "change");
assert.equal(states(campus)["hosp-greenlife"], "switch");

// Assigning any mode saves the matching robot category with it
assert.equal(robotCategoryForMode("hospital"), "healthcare");
assert.equal(robotCategoryForMode("university"), "institution");
const switched = { category: robotCategoryForMode("university"), knowledgeModeId: "univ-ewu" };
assert.equal(states(switched)["univ-ewu"], "active");
assert.equal(states(switched)["hosp-greenlife"], "switch");
assert.equal(Object.values(states(switched)).filter((s) => s === "active").length, 1);

// A mismatched stored assignment is never shown as active
const stale = { category: "healthcare", knowledgeModeId: "univ-buhs" };
assert.equal(findActiveMode(stale, MODES), null);
assert.equal(states(stale)["univ-buhs"], "switch");
assert.equal(states(stale)["hosp-square"], "activate");

// No assignment, and no selected robot
const none = { category: "healthcare", knowledgeModeId: null };
assert.equal(findActiveMode(none, MODES), null);
assert.equal(states(none)["hosp-greenlife"], "activate");
assert.equal(states(null)["hosp-greenlife"], "no-robot");

// One robot's state never depends on another's
assert.equal(states(kb001)["hosp-greenlife"], "active");
assert.equal(states(campus)["univ-bup"], "active");

// SSE: event name survives being split from its data across network chunks
const chunked = (parts) =>
  new Response(
    new ReadableStream({
      start(controller) {
        for (const part of parts) controller.enqueue(new TextEncoder().encode(part));
        controller.close();
      },
    }),
  );
const seen = [];
await consumeSseStream(
  chunked([
    'event: token\ndata: {"token":"a"}\n\nevent: done\n',
    'data: {"text":"final"}\n\n',
  ]),
  (event, data) => seen.push([event, data]),
);
assert.deepEqual(seen, [
  ["token", { token: "a" }],
  ["done", { text: "final" }],
]);

// Speech gate: only the newest uninterrupted question may speak
const gate = createSpeechGate();
const first = gate.next();
const second = gate.next();
assert.equal(gate.isCurrent(first), false, "older answer finishing late stays silent");
assert.equal(gate.isCurrent(second), true);
gate.next(); // interrupt
assert.equal(gate.isCurrent(second), false);

console.log("PASS: mode assignment and dashboard turn sync");
