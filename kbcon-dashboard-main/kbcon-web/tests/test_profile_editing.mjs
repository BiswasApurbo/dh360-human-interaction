/**
 * One profile save sends every changed field, and the two new person routes are
 * limited to admins.
 */
import assert from "node:assert/strict";
import { buildProfileUpdate, toProfileForm } from "../src/features/people/profile-form.ts";
import { checkPermission } from "../src/lib/dh360/permissions.ts";

const details = {
  person_id: "p1",
  display_name: "Before",
  preferred_name: "B",
  robot_id: "KB-001",
  role: "Old",
  department: null,
  office_room: null,
  working_hours: null,
  profile_description: null,
  qa_pairs: [{ question: "Q?", answer: "A" }],
};

// Untouched form: nothing to save
assert.deepEqual(buildProfileUpdate(details, toProfileForm(details)), { changes: null });

// Every editable field changes in one request; clearing sends an empty string
const edited = {
  display_name: " After ",
  preferred_name: "",
  robot_id: "KB-002",
  role: "Lecturer",
  department: "CSE",
  office_room: "D-204",
  working_hours: "9-5",
  profile_description: "Teaches",
  qa_pairs: [{ question: "New?", answer: "Yes" }, { question: "", answer: "" }],
};
assert.deepEqual(buildProfileUpdate(details, edited).changes, {
  ...edited,
  display_name: "After",
  qa_pairs: [{ question: "New?", answer: "Yes" }],
});

// Only changed fields are sent, and consent or status never are
assert.deepEqual(
  buildProfileUpdate(details, { ...toProfileForm(details), department: "EEE" }).changes,
  { department: "EEE" },
);

// Validation
const form = toProfileForm(details);
assert.equal(buildProfileUpdate(details, { ...form, display_name: "  " }).problem, "nameRequired");
assert.equal(
  buildProfileUpdate(details, { ...form, qa_pairs: [{ question: "Only?", answer: "" }] }).problem,
  "qaIncomplete",
);

// Proxy rules for the new routes
const allowed = (path, method, role) =>
  checkPermission(path, method, { uid: "u", role }).allowed;
for (const [path, method] of [
  ["/persons/abc/details", "GET"],
  ["/persons/abc/registration", "DELETE"],
]) {
  assert.equal(allowed(path, method, "admin"), true, `${method} ${path}`);
  assert.equal(allowed(path, method, "superAdmin"), false, `superAdmin ${path}`);
  assert.equal(allowed(path, "POST", "admin"), false, `POST ${path}`);
}

console.log("PASS: profile editing and registration routes");
