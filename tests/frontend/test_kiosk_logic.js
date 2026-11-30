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
  setTimeout: () => 0,
  clearTimeout: () => {},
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
