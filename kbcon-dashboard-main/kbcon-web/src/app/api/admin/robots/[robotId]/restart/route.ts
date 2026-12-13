import { randomUUID } from "node:crypto";
import { NextResponse } from "next/server";
import { authenticateFirebaseToken } from "@/lib/dh360/auth";
import { getAdminFirestore, hasServerAdminCredentials } from "@/lib/server-admin";

// The robot checks in every 15 seconds; a robot silent this long cannot be reached.
const ONLINE_WINDOW_MS = 120 * 1000;
const ACTIONS = ["restart_software", "reboot"];

type Params = { params: Promise<{ robotId: string }> };

function fail(status: number, error: string) {
  return NextResponse.json({ success: false, error }, { status });
}

/** The signed-in user's robot, if they may restart it. */
async function authorizedRobot(request: Request, { params }: Params) {
  const { robotId } = await params;
  const auth = await authenticateFirebaseToken(request.headers.get("authorization"));
  if (!auth.success) return { response: fail(auth.status, auth.code) };
  if (!hasServerAdminCredentials()) return { response: fail(503, "UNAVAILABLE") };

  const db = await getAdminFirestore();
  const robot = await db.collection("robots").doc(robotId).get();
  if (!robot.exists) return { response: fail(404, "NOT_FOUND") };
  const data = robot.data() || {};
  const { role, uid } = auth.principal;
  if (role !== "superAdmin" && data.assignedAdminId !== uid) {
    return { response: fail(403, "FORBIDDEN") };
  }
  return { db, data, uid, command: db.collection("robotCommands").doc(robot.id) };
}

/** Ask the robot to restart. It picks the request up at its next check-in. */
export async function POST(request: Request, context: Params) {
  const body = (await request.json().catch(() => ({}))) as { action?: unknown };
  const action = String(body.action ?? "");
  if (!ACTIONS.includes(action)) return fail(400, "INVALID_ARGUMENT");

  const found = await authorizedRobot(request, context);
  if ("response" in found) return found.response;

  const seen = Date.parse(String(found.data.lastSeen ?? ""));
  if (!(Date.now() - seen <= ONLINE_WINDOW_MS)) return fail(409, "OFFLINE");

  const id = randomUUID();
  await found.command.set({
    id,
    action,
    requestedBy: found.uid,
    requestedAt: new Date().toISOString(),
  });
  return NextResponse.json({ success: true, id });
}

/** Whether a request is still waiting for the robot to collect it. */
export async function GET(request: Request, context: Params) {
  const found = await authorizedRobot(request, context);
  if ("response" in found) return found.response;
  const command = await found.command.get();
  return NextResponse.json({ success: true, pending: command.exists });
}
