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
  | "incompatible"
  | "no-robot";

export function isModeCompatible(
  robotCategory: AssignableRobot["category"],
  modeCategory: AssignableMode["category"],
): boolean {
  return robotCategory === "healthcare"
    ? modeCategory === "hospital"
    : modeCategory === "university";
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
  if (!isModeCompatible(robot.category, mode.category)) return "incompatible";
  const active = findActiveMode(robot, modes);
  if (active?.mode_id === mode.mode_id) return "active";
  return active ? "change" : "activate";
}
