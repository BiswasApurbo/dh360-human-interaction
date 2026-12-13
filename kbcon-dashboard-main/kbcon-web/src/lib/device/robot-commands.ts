import { hashToken } from "@/lib/device/provisioning";
import type { getAdminFirestore } from "@/lib/server-admin";

type Db = Awaited<ReturnType<typeof getAdminFirestore>>;

// A request the robot could not collect in time is dropped, never carried out late.
const EXPIRES_MS = 2 * 60 * 1000;

/** Hand a waiting command to the robot, once, if the caller holds its device token. */
export async function takeRobotCommand(db: Db, robotId: string, deviceId: string, token: string | null) {
  if (!deviceId || !token) return null;
  const device = await db.collection("devices").doc(deviceId).get();
  const data = device.data();
  if (!data || data.robotId !== robotId || data.deviceTokenHash !== hashToken(token)) return null;

  const ref = db.collection("robotCommands").doc(robotId);
  return db.runTransaction(async (tx) => {
    const snap = await tx.get(ref);
    const command = snap.data();
    if (!command) return null;
    tx.delete(ref);
    const age = Date.now() - Date.parse(String(command.requestedAt ?? ""));
    return age <= EXPIRES_MS ? { id: String(command.id), action: String(command.action) } : null;
  });
}
