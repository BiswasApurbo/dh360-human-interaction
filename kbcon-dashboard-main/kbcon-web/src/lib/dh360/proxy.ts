/**
 * DH360 Request Forwarding & Streaming Proxy Engine.
 *
 * Implements:
 * 1. Server-side token validation & role-based access control.
 * 2. SSRF prevention and strict path boundary checks.
 * 3. Operator Bearer token injection (held exclusively on server).
 * 4. Streaming pipes for Server-Sent Events (SSE) and binary JPEG frames.
 * 5. Sanitized error handling preventing credential leakage.
 */

import { authenticateFirebaseToken } from "./auth.ts";
import { ConfigurationError, getDh360Config, resetConfigCacheForTesting } from "./config.ts";
import { checkPermission } from "./permissions.ts";
import { assignedRobotIds, ROBOT_OWNED_PATH, setRobotLookupForTesting } from "./robot-scope.ts";

export { resetConfigCacheForTesting, setRobotLookupForTesting };

const MAX_BODY_BYTES = 4 * 1024 * 1024; // 4MB limit for JSON bodies (supports audio uploads)

/**
 * Handle incoming Next.js API requests to the DH360 BFF.
 */
export async function handleDh360ProxyRequest(
  request: Request,
  rawPathSegments: string[]
): Promise<Response> {
  const method = request.method.toUpperCase();

  // 1. Path normalization and traversal protection
  const subpath = "/" + rawPathSegments.join("/").replace(/\/+/g, "/");
  if (subpath.includes("..") || subpath.includes("\\")) {
    return Response.json(
      { error: "BAD_REQUEST", message: "Invalid path segments." },
      { status: 400 }
    );
  }

  // 2. Authenticate the caller's Firebase identity
  const incomingUrl = new URL(request.url);
  const tokenParam =
    incomingUrl.searchParams.get("token") ||
    incomingUrl.searchParams.get("access_token");
  const authHeader =
    request.headers.get("authorization") ||
    (tokenParam ? `Bearer ${tokenParam}` : null);
  const authResult = await authenticateFirebaseToken(authHeader);
  if (!authResult.success) {
    return Response.json(
      {
        error: authResult.code,
        message: authResult.message,
      },
      {
        status: authResult.status,
        ...(authResult.status === 401
          ? { headers: { "WWW-Authenticate": "Bearer" } }
          : {}),
      }
    );
  }

  const principal = authResult.principal;

  // 2.1 Enforce mandatory password change for bootstrap accounts
  if (principal.mustChangePassword) {
    return Response.json(
      {
        error: "PASSWORD_CHANGE_REQUIRED",
        message: "Mandatory password change required before accessing DH360 APIs.",
      },
      { status: 403 }
    );
  }

  // 3. Inspect request body for PATCH / POST / PUT
  let requestBodyObj: Record<string, unknown> | null = null;
  let rawBodyText: string | null = null;

  if (method === "POST" || method === "PATCH" || method === "PUT") {
    const contentType = request.headers.get("content-type") || "";
    const contentLength = parseInt(request.headers.get("content-length") || "0", 10);

    // If a body is present or advertised, enforce application/json
    if (contentLength > 0 || contentType) {
      if (!contentType.toLowerCase().includes("application/json")) {
        return Response.json(
          {
            error: "UNSUPPORTED_MEDIA_TYPE",
            message: "Content-Type must be application/json for request bodies.",
          },
          { status: 415 }
        );
      }

      try {
        const text = await request.text();
        if (text.length > MAX_BODY_BYTES) {
          return Response.json(
            { error: "PAYLOAD_TOO_LARGE", message: "Request body exceeds 1MB limit." },
            { status: 413 }
          );
        }
        rawBodyText = text;
        if (text.trim().length > 0) {
          requestBodyObj = JSON.parse(text) as Record<string, unknown>;
        }
      } catch {
        return Response.json(
          { error: "INVALID_JSON", message: "Malformed JSON payload." },
          { status: 400 }
        );
      }
    }
  }

  // 4. Validate permissions against the explicit allowlist
  const permCheck = checkPermission(subpath, method, principal, requestBodyObj);
  if (!permCheck.allowed) {
    return Response.json(
      {
        error: permCheck.httpStatus === 403 ? "FORBIDDEN" : "NOT_FOUND",
        message: permCheck.reason || "Operation not permitted.",
      },
      { status: permCheck.httpStatus || 403 }
    );
  }

  // 4.1 People and knowledge belong to robots: an admin needs a current assignment
  let robotScope: string[] | null = null;
  const requestedRobot =
    request.headers.get("x-robot-id") ||
    incomingUrl.searchParams.get("robot_id") ||
    (typeof requestBodyObj?.robot_id === "string" ? requestBodyObj.robot_id : null);
  if (principal.role === "admin" && ROBOT_OWNED_PATH.test(subpath)) {
    try {
      robotScope = await assignedRobotIds(principal.uid, authHeader!.replace(/^Bearer\s+/i, ""));
    } catch (err: unknown) {
      console.error("[dh360] robot assignment lookup failed:", err);
      return Response.json(
        {
          error: "ASSIGNMENT_UNAVAILABLE",
          message: "Could not check your robot assignment. Please try again.",
        },
        { status: 503 }
      );
    }
    if (robotScope.length === 0) {
      return Response.json(
        {
          error: "NO_ROBOT_ASSIGNED",
          message: "No robot is assigned to your account. Ask the Super Admin to assign one.",
        },
        { status: 403 }
      );
    }
    if (requestedRobot && !robotScope.includes(requestedRobot)) {
      return Response.json(
        { error: "FORBIDDEN", message: "That robot is not assigned to your account." },
        { status: 403 }
      );
    }
  }

  // 5. Construct upstream destination URL safely
  let config: ReturnType<typeof getDh360Config>;
  try {
    config = getDh360Config();
  } catch (err: unknown) {
    return Response.json(
      {
        error: "CONFIGURATION_ERROR",
        message:
          err instanceof ConfigurationError || err instanceof Error
            ? err.message
            : "Invalid DH360 BFF configuration.",
      },
      { status: 503 }
    );
  }

  const upstreamUrl = new URL(subpath, config.apiUrl);
  upstreamUrl.search = incomingUrl.search; // Preserve query parameters safely

  // Verify that destination does not deviate from the configured API origin (Anti-SSRF)
  if (upstreamUrl.origin !== config.apiUrl) {
    return Response.json(
      { error: "SECURITY_VIOLATION", message: "Target origin mismatch." },
      { status: 400 }
    );
  }

  // 6. Build upstream request headers with caller and robot context
  const upstreamHeaders = new Headers();
  upstreamHeaders.set("Authorization", `Bearer ${config.operatorToken}`);
  upstreamHeaders.set("Connection", "keep-alive");
  upstreamHeaders.set("X-User-Role", principal.role);
  upstreamHeaders.set("X-User-ID", principal.uid);
  if (principal.email) {
    upstreamHeaders.set("X-User-Email", principal.email);
    upstreamHeaders.set("X-User-Name", principal.email.split("@")[0]);
  }
  const clientUserName = request.headers.get("x-user-name");
  if (clientUserName) {
    upstreamHeaders.set("X-User-Name", clientUserName);
  }

  // The robot refuses an admin whose assignments do not include it
  if (robotScope) {
    upstreamHeaders.set("X-Robot-Scope", robotScope.join(","));
  }
  const robotIdHeader =
    request.headers.get("x-robot-id") ||
    (robotScope?.length === 1 ? robotScope[0] : null);
  if (robotIdHeader) {
    upstreamHeaders.set("X-Robot-ID", robotIdHeader);
  }

  // Forward client Accept header (crucial for text/event-stream and image/jpeg)
  const accept = request.headers.get("accept");
  if (accept) {
    upstreamHeaders.set("Accept", accept);
  }

  // Forward Content-Type if present
  if (request.headers.get("content-type")) {
    upstreamHeaders.set("Content-Type", request.headers.get("content-type")!);
  }

  // Forward Last-Event-ID for SSE resumption
  const lastEventId = request.headers.get("last-event-id");
  if (lastEventId) {
    upstreamHeaders.set("Last-Event-ID", lastEventId);
  }

  // 7. Execute upstream fetch with appropriate timeout and client disconnect linking
  const isSse =
    subpath === "/interaction/events" ||
    subpath.includes("/stream") ||
    accept?.includes("text/event-stream") ||
    accept?.includes("multipart/x-mixed-replace");
  const timeoutController = new AbortController();
  const timeoutMs = isSse ? 0 : 30000;
  let timeoutId: NodeJS.Timeout | null = null;

  if (timeoutMs > 0) {
    timeoutId = setTimeout(() => timeoutController.abort(), timeoutMs);
  }

  // Abort upstream immediately if either the timeout fires or client disconnects
  const fetchSignal = request.signal
    ? AbortSignal.any([request.signal, timeoutController.signal])
    : timeoutController.signal;

  try {
    const upstreamResponse = await fetch(upstreamUrl.toString(), {
      method,
      headers: upstreamHeaders,
      body: rawBodyText !== null ? rawBodyText : undefined,
      signal: fetchSignal,
      cache: "no-store",
    });

    if (timeoutId) clearTimeout(timeoutId);

    // 8. Stream or forward response based on content-type
    const contentType = upstreamResponse.headers.get("content-type") || "";

    // SSE Stream forwarding
    if (contentType.includes("text/event-stream")) {
      return new Response(upstreamResponse.body, {
        status: upstreamResponse.status,
        headers: {
          "Content-Type": "text/event-stream; charset=utf-8",
          "Cache-Control": "no-cache, no-transform",
          "Connection": "keep-alive",
          "X-Accel-Buffering": "no",
        },
      });
    }

    // MJPEG Video Stream forwarding (15-30 FPS multipart stream)
    if (contentType.includes("multipart/x-mixed-replace")) {
      return new Response(upstreamResponse.body, {
        status: upstreamResponse.status,
        headers: {
          "Content-Type": contentType,
          "Cache-Control": "no-store, no-cache, must-revalidate, max-age=0",
          "Connection": "keep-alive",
          "X-Accel-Buffering": "no",
        },
      });
    }

    // Binary Image Stream forwarding (JPEG preview)
    if (contentType.includes("image/jpeg") || contentType.includes("image/")) {
      return new Response(upstreamResponse.body, {
        status: upstreamResponse.status,
        headers: {
          "Content-Type": contentType,
          "Cache-Control": "no-store, no-cache, must-revalidate, proxy-revalidate, max-age=0",
          "Pragma": "no-cache",
          "Expires": "0",
          "Surrogate-Control": "no-store",
          "Connection": "keep-alive",
          "X-Accel-Buffering": "no",
        },
      });
    }

    // Handle upstream operator credential rejection (502 Bad Gateway)
    // Distinguishes an upstream token mismatch from a caller identity failure
    if (upstreamResponse.status === 401 || upstreamResponse.status === 403) {
      const errText = await upstreamResponse.text().catch(() => "");
      return Response.json(
        {
          error: "UPSTREAM_AUTH_ERROR",
          message: "DH360 backend rejected operator credentials. Please check DH360_OPERATOR_TOKEN configuration.",
          upstreamStatus: upstreamResponse.status,
          upstreamDetail: errText ? JSON.parse(errText).detail || errText : undefined,
        },
        { status: 502 }
      );
    }

    // Handle null-body HTTP statuses (204 No Content, 205 Reset Content, 304 Not Modified)
    if (upstreamResponse.status === 204 || upstreamResponse.status === 205 || upstreamResponse.status === 304) {
      return new Response(null, {
        status: upstreamResponse.status,
      });
    }

    // Standard JSON / text forwarding
    const responseBody = await upstreamResponse.text();
    return new Response(responseBody, {
      status: upstreamResponse.status,
      headers: {
        "Content-Type": contentType || "application/json",
      },
    });
  } catch (err: unknown) {
    if (timeoutId) clearTimeout(timeoutId);

    const isAbort =
      err instanceof Error &&
      (err.name === "AbortError" || err.name === "TimeoutError");

    if (isAbort) {
      return Response.json(
        {
          error: "GATEWAY_TIMEOUT",
          message: "DH360 upstream service timed out.",
        },
        { status: 504 }
      );
    }

    const errCause = (err as { cause?: { code?: string } })?.cause?.code;
    const isConnRefused = errCause === "ECONNREFUSED";

    // Upstream connection error / service unreachable
    return Response.json(
      {
        error: "UPSTREAM_UNAVAILABLE",
        message: isConnRefused
          ? `Could not connect to DH360 backend at ${config.apiUrl}. Please verify the backend service is running on port 8000.`
          : "DH360 Human Interaction service is currently unreachable.",
        endpoint: config.apiUrl,
        code: isConnRefused ? "ECONNREFUSED" : undefined,
      },
      { status: 503 }
    );
  }
}
