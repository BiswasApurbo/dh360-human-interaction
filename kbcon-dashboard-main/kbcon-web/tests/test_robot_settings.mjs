/**
 * Robots page: the table has no inline editors, and each role's Configure save
 * stays within what that role may change.
 */
import assert from "node:assert/strict";
import fs from "node:fs";
import {
  getAllowedModes,
  getModeName,
  roleSettingsUpdate,
} from "../src/features/robots/robot-settings.ts";

const read = (name) =>
  fs.readFileSync(new URL(`../src/features/robots/${name}`, import.meta.url), "utf8");
const page = read("robots-page-content.tsx");
assert.equal(page.includes("<select"), false, "table has no dropdowns");
assert.equal(page.includes('method: "PATCH"'), false, "table never saves robot settings itself");
assert.equal(read("robot-config-form.tsx").match(/method: "PATCH"/g).length, 1);

const stored = { category: "institution", knowledgeModeId: "univ-ewu" };
const form = { category: "institution", assignedAdminId: "admin-1", knowledgeModeId: "univ-ewu" };

// Super Admin: category and ownership, never the knowledge mode
assert.deepEqual(roleSettingsUpdate(true, stored, { ...form, category: "healthcare" }), {
  category: "healthcare",
  adminId: "admin-1",
});
assert.equal(roleSettingsUpdate(true, stored, { ...form, assignedAdminId: "" }).adminId, null);

// Admin: only edited values, never ownership
assert.deepEqual(roleSettingsUpdate(false, stored, form), {});
assert.deepEqual(roleSettingsUpdate(false, stored, { ...form, knowledgeModeId: "univ-bup" }), {
  knowledgeModeId: "univ-bup",
});
assert.deepEqual(
  roleSettingsUpdate(false, stored, { ...form, category: "healthcare", knowledgeModeId: "" }),
  { category: "healthcare", knowledgeModeId: null },
);
assert.deepEqual(
  roleSettingsUpdate(false, stored, {
    ...form,
    category: "healthcare",
    knowledgeModeId: "hosp-square",
  }),
  { category: "healthcare", knowledgeModeId: "hosp-square" },
);

// Mode choices follow the category, including custom modes
const custom = [
  { mode_id: "c1", name: "My Clinic", short_name: "MC", category: "hospital", is_builtin: false },
];
const ids = (category) => getAllowedModes(category, custom).map((m) => m.id);
assert.ok(ids("healthcare").includes("c1") && !ids("healthcare").includes("univ-ewu"));
assert.ok(ids("institution").includes("univ-ewu") && !ids("institution").includes("c1"));
assert.equal(getModeName("c1", custom), "My Clinic (MC)");
assert.equal(getModeName("unknown-id", custom), "unknown-id");

console.log("PASS: robots page settings");
