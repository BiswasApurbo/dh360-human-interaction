/**
 * Which robots an admin is assigned to.
 *
 * Registered people and knowledge belong to a robot, not to the admin who added them,
 * so an admin reaches them only through a current robot assignment.
 */

export type RobotLookup = (uid: string, idToken: string) => Promise<string[]>;

/** Paths that read or use a robot's people and knowledge. */
export const ROBOT_OWNED_PATH = /^\/(persons|knowledge|authorization|dialogue)(\/|$)/;

// Enrollment screens poll several times a second; a new assignment shows within this time.
const CACHE_MS = 15_000;
const cache = new Map<string, { robots: string[]; expires: number }>();
let override: RobotLookup | null = null;

export function setRobotLookupForTesting(lookup: RobotLookup | null): void {
  override = lookup;
  cache.clear();
}

function tokenProject(idToken: string): string | null {
  try {
    const payload = JSON.parse(Buffer.from(idToken.split(".")[1], "base64url").toString("utf-8"));
    return typeof payload.aud === "string" ? payload.aud : null;
  } catch {
    return null;
  }
}

/** Read the assignments as the caller, so Firestore's own rules apply. */
async function queryFirestore(uid: string, idToken: string): Promise<string[]> {
  const project =
    tokenProject(idToken) ||
    process.env.FIREBASE_PROJECT_ID ||
    process.env.NEXT_PUBLIC_FIREBASE_PROJECT_ID;
  const emulator = process.env.FIRESTORE_EMULATOR_HOST;
  const base = emulator ? `http://${emulator}/v1` : "https://firestore.googleapis.com/v1";
  const response = await fetch(
    `${base}/projects/${project}/databases/(default)/documents:runQuery`,
    {
      method: "POST",
      headers: { Authorization: `Bearer ${idToken}`, "Content-Type": "application/json" },
      body: JSON.stringify({
        structuredQuery: {
          from: [{ collectionId: "robots" }],
          where: {
            fieldFilter: {
              field: { fieldPath: "assignedAdminId" },
              op: "EQUAL",
              value: { stringValue: uid },
            },
          },
        },
      }),
      cache: "no-store",
      signal: AbortSignal.timeout(8000),
    }
  );
  if (!response.ok) {
    throw new Error(`Robot assignment lookup failed with status ${response.status}`);
  }
  const rows = (await response.json()) as Array<{ document?: { name: string } }>;
  return rows.flatMap((row) => (row.document ? [row.document.name.split("/").pop()!] : []));
}

export async function assignedRobotIds(uid: string, idToken: string): Promise<string[]> {
  if (override) return override(uid, idToken);
  const hit = cache.get(uid);
  if (hit && hit.expires > Date.now()) return hit.robots;
  const robots = await queryFirestore(uid, idToken);
  // An empty answer is not kept, so a new assignment works at once.
  if (robots.length) cache.set(uid, { robots, expires: Date.now() + CACHE_MS });
  else cache.delete(uid);
  return robots;
}
