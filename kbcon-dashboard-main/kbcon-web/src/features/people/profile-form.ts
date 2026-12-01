import type { PersonDetails, QAPair, UpdatePersonInput } from "./types";

const TEXT_KEYS = [
  "display_name",
  "preferred_name",
  "robot_id",
  "role",
  "department",
  "office_room",
  "working_hours",
  "profile_description",
] as const;

export type ProfileForm = Record<(typeof TEXT_KEYS)[number], string> & { qa_pairs: QAPair[] };

export function toProfileForm(details: PersonDetails): ProfileForm {
  const form = { qa_pairs: details.qa_pairs.map((qa) => ({ ...qa })) } as ProfileForm;
  for (const key of TEXT_KEYS) form[key] = details[key] ?? "";
  return form;
}

export type ProfileUpdateResult =
  | { problem: "nameRequired" | "qaIncomplete"; changes?: undefined }
  | { problem?: undefined; changes: UpdatePersonInput | null };

/**
 * Validate the form and return only what changed, so one save updates every edited
 * field. An empty string clears an optional field.
 */
export function buildProfileUpdate(details: PersonDetails, form: ProfileForm): ProfileUpdateResult {
  if (!form.display_name.trim()) return { problem: "nameRequired" };

  const qaPairs = form.qa_pairs
    .map((qa) => ({ question: qa.question.trim(), answer: qa.answer.trim() }))
    .filter((qa) => qa.question || qa.answer);
  if (qaPairs.some((qa) => !qa.question || !qa.answer)) return { problem: "qaIncomplete" };

  const changes: Record<string, unknown> = {};
  for (const key of TEXT_KEYS) {
    const value = form[key].trim();
    if (value !== (details[key] ?? "")) changes[key] = value;
  }
  const before = details.qa_pairs.map(({ question, answer }) => ({ question, answer }));
  if (JSON.stringify(qaPairs) !== JSON.stringify(before)) changes.qa_pairs = qaPairs;

  return { changes: Object.keys(changes).length ? (changes as UpdatePersonInput) : null };
}
