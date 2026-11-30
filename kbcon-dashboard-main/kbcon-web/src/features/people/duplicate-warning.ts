/** Operator-facing text for duplicate-face conflicts, built only from structured fields. */

type Translate = (key: string, values?: Record<string, string>) => string;

/** Error body returned by the backend when a commit is rejected. */
export interface EnrollmentErrorBody {
  details?: {
    error_code?: string | null;
    conflict_display_name?: string | null;
  } | null;
}

export function duplicateFaceWarning(t: Translate, displayName?: string | null): string {
  const name = displayName?.trim();
  return name
    ? t("duplicateIdentityWarning", { name })
    : t("duplicateIdentityGenericWarning");
}

/** Returns the warning for a duplicate rejection, or null for any other error. */
export function commitConflictWarning(
  t: Translate,
  body: EnrollmentErrorBody
): string | null {
  switch (body.details?.error_code) {
    case "DUPLICATE_FACE":
      return duplicateFaceWarning(t, body.details.conflict_display_name);
    case "UNCERTAIN_DUPLICATE":
      return t("uncertainIdentityWarning");
    default:
      return null;
  }
}
