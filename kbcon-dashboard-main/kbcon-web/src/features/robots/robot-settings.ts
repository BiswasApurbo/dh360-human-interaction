/** Shared robot settings rules for the table (display) and Configure (editing). */

export type SettingsCategory = "institution" | "healthcare";

export type SettingsMode = {
  mode_id: string;
  name: string;
  short_name: string;
  category: "university" | "hospital";
  is_builtin: boolean;
};

export type ModeOption = { id: string; name: string };

const BUILTIN_UNIVERSITY_MODES: ModeOption[] = [
  { id: "univ-ewu", name: "East West University (EWU)" },
  { id: "univ-bup", name: "Bangladesh University of Professionals (BUP)" },
  { id: "univ-buhs", name: "Bangladesh University of Health Sciences (BUHS)" },
];

const BUILTIN_HOSPITAL_MODES: ModeOption[] = [
  { id: "hosp-square", name: "Square Hospitals" },
  { id: "hosp-greenlife", name: "Green Life" },
  { id: "hosp-ewmch", name: "East West Medical College Hospital" },
];

export function getAllowedModes(
  category: SettingsCategory,
  modes: readonly SettingsMode[],
): ModeOption[] {
  const modeCategory = category === "healthcare" ? "hospital" : "university";
  const builtin = category === "healthcare" ? BUILTIN_HOSPITAL_MODES : BUILTIN_UNIVERSITY_MODES;
  const custom = modes
    .filter((m) => m.category === modeCategory && !m.is_builtin)
    .map((m) => ({ id: m.mode_id, name: `${m.name} (${m.short_name})` }));
  return [...builtin, ...custom];
}

/** The display name of a stored mode, falling back to its id when unknown. */
export function getModeName(modeId: string, modes: readonly SettingsMode[]): string {
  const known = [...getAllowedModes("institution", modes), ...getAllowedModes("healthcare", modes)];
  return known.find((m) => m.id === modeId)?.name ?? modeId;
}

/**
 * The role-dependent part of a Configure save. Super Admin changes category and
 * ownership but never the knowledge mode. An owning Admin changes category and
 * knowledge mode, sent only when edited, and never ownership.
 */
export function roleSettingsUpdate(
  isSuper: boolean,
  stored: { category: SettingsCategory; knowledgeModeId: string | null },
  form: { category: SettingsCategory; assignedAdminId: string; knowledgeModeId: string },
): Record<string, unknown> {
  if (isSuper) {
    return { category: form.category, adminId: form.assignedAdminId.trim() || null };
  }
  const update: Record<string, unknown> = {};
  const categoryChanged = form.category !== stored.category;
  if (categoryChanged) update.category = form.category;
  if (categoryChanged || form.knowledgeModeId !== (stored.knowledgeModeId ?? "")) {
    update.knowledgeModeId = form.knowledgeModeId || null;
  }
  return update;
}
