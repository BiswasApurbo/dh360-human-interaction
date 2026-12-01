/**
 * Pure rules for showing a robot's institution knowledge mode.
 *
 * The robot's persisted `knowledgeModeId` is the only source of truth for which
 * mode is active. There is deliberately no global "active mode" input here.
 */

export type AssignableRobot = {
  category: "institution" | "healthcare";
  knowledgeModeId: string | null;
};

export type AssignableMode = {
  mode_id: string;
  category: "university" | "hospital";
};

export type ModeCardState =
  | "active" // this is the selected robot's assigned mode
  | "change" // compatible; the robot currently uses another mode
  | "activate" // compatible; the robot has no active mode
  | "switch" // other category; assigning it also changes the robot's category
  | "no-robot";

/** The robot category that goes with a mode. Assignment saves both together. */
export function robotCategoryForMode(
  modeCategory: AssignableMode["category"],
): AssignableRobot["category"] {
  return modeCategory === "hospital" ? "healthcare" : "institution";
}

export function isModeCompatible(
  robotCategory: AssignableRobot["category"],
  modeCategory: AssignableMode["category"],
): boolean {
  return robotCategory === robotCategoryForMode(modeCategory);
}

/** The robot's assigned mode, or null when unset, unknown or incompatible. */
export function findActiveMode<M extends AssignableMode>(
  robot: AssignableRobot | null,
  modes: readonly M[],
): M | null {
  if (!robot?.knowledgeModeId) return null;
  const mode = modes.find((m) => m.mode_id === robot.knowledgeModeId);
  return mode && isModeCompatible(robot.category, mode.category) ? mode : null;
}

export function getModeCardState<M extends AssignableMode>(
  robot: AssignableRobot | null,
  mode: M,
  modes: readonly M[],
): ModeCardState {
  if (!robot) return "no-robot";
  if (!isModeCompatible(robot.category, mode.category)) return "switch";
  const active = findActiveMode(robot, modes);
  if (active?.mode_id === mode.mode_id) return "active";
  return active ? "change" : "activate";
}
