/**
 * Enrollment camera preview. A route of its own so that vercel.json can cancel it,
 * and the robot's stream with it, as soon as the browser goes away.
 */
import { handleDh360ProxyRequest } from "../../../../../../../../lib/dh360/proxy.ts";

export const dynamic = "force-dynamic";

export async function GET(
  request: Request,
  context: { params: Promise<{ personId: string }> }
): Promise<Response> {
  const { personId } = await context.params;
  return handleDh360ProxyRequest(request, [
    "persons",
    personId,
    "enrollment",
    "sessions",
    "stream",
  ]);
}
