/**
 * Renders the enrollment modal's duplicate warnings through the real next-intl translator
 * and the shipped message files, so ICU quoting mistakes cannot slip through.
 */
import assert from "node:assert/strict";
import fs from "node:fs";
import { createTranslator } from "next-intl";
import {
  commitConflictWarning,
  duplicateFaceWarning,
} from "../src/features/people/duplicate-warning.ts";

const translator = (locale) =>
  createTranslator({
    locale,
    messages: JSON.parse(
      fs.readFileSync(new URL(`../messages/${locale}.json`, import.meta.url), "utf8")
    ),
    namespace: "People",
    onError: (error) => {
      throw error;
    },
  });

const expected = {
  en: (name) => `This face is already registered as '${name}'.`,
  bn: (name) => `এই মুখটি ইতোমধ্যে '${name}' নামে নিবন্ধিত রয়েছে।`,
};

for (const locale of ["en", "bn"]) {
  const t = translator(locale);
  for (const name of ["Actual Person Name", "Nadia O'Brien", "ডা. আয়েশা"]) {
    assert.equal(duplicateFaceWarning(t, name), expected[locale](name));
    assert.equal(
      commitConflictWarning(t, {
        details: { error_code: "DUPLICATE_FACE", conflict_display_name: name },
      }),
      expected[locale](name)
    );
  }

  const generic = t("duplicateIdentityGenericWarning");
  for (const missing of [undefined, null, "", "   "]) {
    assert.equal(duplicateFaceWarning(t, missing), generic);
  }
  assert.equal(
    commitConflictWarning(t, { details: { error_code: "DUPLICATE_FACE" } }),
    generic
  );
  assert.equal(
    commitConflictWarning(t, { details: { error_code: "UNCERTAIN_DUPLICATE" } }),
    t("uncertainIdentityWarning")
  );
  assert.equal(commitConflictWarning(t, { error: "ConflictAppError" }), null);
  assert.ok(!/\{name\}/i.test(generic));
  console.log(`PASS duplicate warnings (${locale})`);
}
