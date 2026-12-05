/**
 * Authorization camera preview. A route of its own so that vercel.json can cancel it,
 * and the robot's stream with it, as soon as the browser goes away.
 */
import { handleDh360ProxyRequest } from "../../../../../../lib/dh360/proxy.ts";

export const dynamic = "force-dynamic";

export function GET(request: Request): Promise<Response> {
  return handleDh360ProxyRequest(request, ["authorization", "sessions", "stream"]);
}
