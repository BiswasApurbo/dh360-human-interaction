/**
 * Targeted Unit Tests for Robot Management BFF API:
 * Role Permissions, Mandatory Categories, Admin Category Editing, and Safe Knowledge-Mode Clearing.
 */

import http from "node:http";
import assert from "node:assert/strict";
import { POST, PATCH, DELETE } from "../src/app/api/admin/robots/route.ts";
import { resetConfigCacheForTesting } from "../src/lib/dh360/proxy.ts";

function createMockJwt(payloadObj) {
  const header = Buffer.from(JSON.stringify({ alg: "none", typ: "JWT" })).toString("base64url");
  const payload = Buffer.from(JSON.stringify(payloadObj)).toString("base64url");
  return `${header}.${payload}.mockSignature`;
}

const nowSec = Math.floor(Date.now() / 1000);

const SUPER_ADMIN_TOKEN = createMockJwt({
  sub: "super-123",
  email: "super@kbcon.local",
  role: "superAdmin",
  exp: nowSec + 3600,
});

const ADMIN_TOKEN = createMockJwt({
  sub: "admin-456",
  email: "admin@kbcon.local",
  role: "admin",
  exp: nowSec + 3600,
});

const OTHER_ADMIN_TOKEN = createMockJwt({
  sub: "other-789",
  email: "other@kbcon.local",
  role: "admin",
  exp: nowSec + 3600,
});

let mockServer;
let mockPort;
let lastForwardedPayload = null;

async function startMockAuthServer() {
  return new Promise((resolve) => {
    mockServer = http.createServer((req, res) => {
      let body = "";
      req.on("data", (chunk) => (body += chunk));
      req.on("end", () => {
        if (req.url.startsWith("/identitytoolkit.googleapis.com/v1/accounts:lookup")) {
          try {
            const parsed = JSON.parse(body);
            const token = parsed.idToken;

            if (token === SUPER_ADMIN_TOKEN) {
              res.writeHead(200, { "Content-Type": "application/json" });
              res.end(
                JSON.stringify({
                  users: [
                    {
                      localId: "super-123",
                      email: "super@kbcon.local",
                      disabled: false,
                      customAttributes: JSON.stringify({ role: "superAdmin" }),
                    },
                  ],
                })
              );
              return;
            }

            if (token === ADMIN_TOKEN) {
              res.writeHead(200, { "Content-Type": "application/json" });
              res.end(
                JSON.stringify({
                  users: [
                    {
                      localId: "admin-456",
                      email: "admin@kbcon.local",
                      disabled: false,
                      customAttributes: JSON.stringify({ role: "admin" }),
                    },
                  ],
                })
              );
              return;
            }

            if (token === OTHER_ADMIN_TOKEN) {
              res.writeHead(200, { "Content-Type": "application/json" });
              res.end(
                JSON.stringify({
                  users: [
                    {
                      localId: "other-789",
                      email: "other@kbcon.local",
                      disabled: false,
                      customAttributes: JSON.stringify({ role: "admin" }),
                    },
                  ],
                })
              );
              return;
            }
          } catch {
            // fall through
          }
        }

        // Mock backend /admin/robots endpoint for forwarding tests
        if (req.url.startsWith("/admin/robots")) {
          try {
            lastForwardedPayload = body ? JSON.parse(body) : null;
          } catch {
            lastForwardedPayload = null;
          }
          res.writeHead(200, { "Content-Type": "application/json" });
          res.end(JSON.stringify({ success: true, forwarded: true, data: lastForwardedPayload }));
          return;
        }

        res.writeHead(404, { "Content-Type": "application/json" });
        res.end(JSON.stringify({ error: "NOT_FOUND" }));
      });
    });

    mockServer.listen(0, "127.0.0.1", () => {
      mockPort = mockServer.address().port;
      resolve();
    });
  });
}

async function runTests() {
  console.log("Starting Robot Management BFF RBAC & Category Verification Suite...\n");

  await startMockAuthServer();
  process.env.FIREBASE_AUTH_EMULATOR_HOST = `127.0.0.1:${mockPort}`;
  process.env.NEXT_PUBLIC_USE_EMULATOR = "true";
  process.env.MOCK_FORWARD_BACKEND = "true";
  process.env.NODE_ENV = "development";
  process.env.DH360_API_URL = `http://127.0.0.1:${mockPort}`;
  process.env.DH360_OPERATOR_TOKEN = "test-token";
  resetConfigCacheForTesting();

  let passed = 0;
  let failed = 0;

  async function test(name, fn) {
    try {
      await fn();
      console.log(`✓ ${name}`);
      passed++;
    } catch (err) {
      console.error(`✗ ${name}`);
      console.error(err);
      failed++;
    }
  }

  // 1. Robot Creation Restrictions
  await test("1.1 Admin cannot create robots -> HTTP 403 Forbidden", async () => {
    const req = new Request("http://localhost:3000/api/admin/robots", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Authorization: `Bearer ${ADMIN_TOKEN}`,
      },
      body: JSON.stringify({
        robotId: "Kb-999",
        name: "Test Robot",
        category: "institution",
        assignedAdminId: "admin-456",
      }),
    });
    const res = await POST(req);
    assert.equal(res.status, 403);
    const data = await res.json();
    assert.equal(data.error, "FORBIDDEN");
  });

  await test("1.2 Superadmin POST without category is rejected -> HTTP 400", async () => {
    const req = new Request("http://localhost:3000/api/admin/robots", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Authorization: `Bearer ${SUPER_ADMIN_TOKEN}`,
      },
      body: JSON.stringify({
        robotId: "Kb-999",
        name: "Test Robot",
        assignedAdminId: "admin-456",
      }),
    });
    const res = await POST(req);
    assert.equal(res.status, 400);
    const data = await res.json();
    assert.equal(data.error, "INVALID_ARGUMENT");
    assert.ok(data.message.includes("category is mandatory"));
  });

  await test("1.3 Superadmin POST with invalid category is rejected -> HTTP 400", async () => {
    const req = new Request("http://localhost:3000/api/admin/robots", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Authorization: `Bearer ${SUPER_ADMIN_TOKEN}`,
      },
      body: JSON.stringify({
        robotId: "Kb-999",
        name: "Test Robot",
        category: "invalid-category",
        assignedAdminId: "admin-456",
      }),
    });
    const res = await POST(req);
    assert.equal(res.status, 400);
    const data = await res.json();
    assert.equal(data.error, "INVALID_ARGUMENT");
    assert.ok(data.message.includes("category is mandatory"));
  });

  await test("1.4 Superadmin POST without assignedAdminId is rejected -> HTTP 400", async () => {
    const req = new Request("http://localhost:3000/api/admin/robots", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Authorization: `Bearer ${SUPER_ADMIN_TOKEN}`,
      },
      body: JSON.stringify({
        robotId: "Kb-999",
        name: "Test Robot",
        category: "institution",
      }),
    });
    const res = await POST(req);
    assert.equal(res.status, 400);
    const data = await res.json();
    assert.equal(data.error, "INVALID_ARGUMENT");
    assert.ok(data.message.includes("Admin ownership assignment is mandatory"));
  });

  // 2. Robot Deletion Restrictions
  await test("2.1 Admin cannot delete robots -> HTTP 403 Forbidden", async () => {
    const req = new Request("http://localhost:3000/api/admin/robots", {
      method: "DELETE",
      headers: {
        "Content-Type": "application/json",
        Authorization: `Bearer ${ADMIN_TOKEN}`,
      },
      body: JSON.stringify({ robotId: "Kb-001" }),
    });
    const res = await DELETE(req);
    assert.equal(res.status, 403);
    const data = await res.json();
    assert.equal(data.error, "FORBIDDEN");
  });

  await test("2.2 Superadmin DELETE without robotId is rejected -> HTTP 400", async () => {
    const req = new Request("http://localhost:3000/api/admin/robots", {
      method: "DELETE",
      headers: {
        "Content-Type": "application/json",
        Authorization: `Bearer ${SUPER_ADMIN_TOKEN}`,
      },
      body: JSON.stringify({}),
    });
    const res = await DELETE(req);
    assert.equal(res.status, 400);
    const data = await res.json();
    assert.equal(data.error, "INVALID_ARGUMENT");
  });

  // 3. Robot PATCH & Knowledge Mode Role Restrictions
  await test("3.1 Superadmin is strictly forbidden from changing knowledgeModeId -> HTTP 403", async () => {
    const req = new Request("http://localhost:3000/api/admin/robots", {
      method: "PATCH",
      headers: {
        "Content-Type": "application/json",
        Authorization: `Bearer ${SUPER_ADMIN_TOKEN}`,
      },
      body: JSON.stringify({
        robotId: "Kb-001",
        knowledgeModeId: "univ-bup",
      }),
    });
    const res = await PATCH(req);
    assert.equal(res.status, 403);
    const data = await res.json();
    assert.equal(data.error, "FORBIDDEN");
    assert.ok(data.message.includes("Super Admin is not authorized to assign or change institution knowledge modes"));
  });

  await test("3.2 Admin cannot reassign robot owner (adminId) -> HTTP 403 Forbidden", async () => {
    const req = new Request("http://localhost:3000/api/admin/robots", {
      method: "PATCH",
      headers: {
        "Content-Type": "application/json",
        Authorization: `Bearer ${ADMIN_TOKEN}`,
      },
      body: JSON.stringify({
        robotId: "Kb-001",
        adminId: "other-admin",
      }),
    });
    const res = await PATCH(req);
    assert.equal(res.status, 403);
    const data = await res.json();
    assert.equal(data.error, "FORBIDDEN");
  });

  await test("3.3 Admin CAN update category of assigned robot -> HTTP 200", async () => {
    lastForwardedPayload = null;
    const req = new Request("http://localhost:3000/api/admin/robots", {
      method: "PATCH",
      headers: {
        "Content-Type": "application/json",
        Authorization: `Bearer ${ADMIN_TOKEN}`,
      },
      body: JSON.stringify({
        robotId: "Kb-001",
        category: "healthcare",
      }),
    });
    const res = await PATCH(req);
    const data = await res.json();
    assert.equal(res.status, 200);
    assert.equal(data.success, true);
    assert.equal(lastForwardedPayload.category, "healthcare");
  });

  await test("3.3b Admin CAN switch category and knowledge mode in one request -> HTTP 200", async () => {
    lastForwardedPayload = null;
    const req = new Request("http://localhost:3000/api/admin/robots", {
      method: "PATCH",
      headers: {
        "Content-Type": "application/json",
        Authorization: `Bearer ${ADMIN_TOKEN}`,
      },
      body: JSON.stringify({
        robotId: "Kb-001",
        category: "healthcare",
        knowledgeModeId: "hosp-square",
      }),
    });
    const res = await PATCH(req);
    assert.equal(res.status, 200);
    assert.equal(lastForwardedPayload.category, "healthcare");
    assert.equal(lastForwardedPayload.knowledgeModeId, "hosp-square");
    assert.equal(lastForwardedPayload.adminId, undefined);
  });

  await test("3.4 Admin CAN update language of assigned robot -> HTTP 200", async () => {
    lastForwardedPayload = null;
    const req = new Request("http://localhost:3000/api/admin/robots", {
      method: "PATCH",
      headers: {
        "Content-Type": "application/json",
        Authorization: `Bearer ${ADMIN_TOKEN}`,
      },
      body: JSON.stringify({
        robotId: "Kb-001",
        language: "en",
      }),
    });
    const res = await PATCH(req);
    const data = await res.json();
    assert.equal(res.status, 200);
    assert.equal(data.success, true);
    assert.equal(lastForwardedPayload.language, "en");
  });

  await test("3.5 Admin CAN assign compatible knowledge mode to assigned robot -> HTTP 200", async () => {
    lastForwardedPayload = null;
    const req = new Request("http://localhost:3000/api/admin/robots", {
      method: "PATCH",
      headers: {
        "Content-Type": "application/json",
        Authorization: `Bearer ${ADMIN_TOKEN}`,
      },
      body: JSON.stringify({
        robotId: "Kb-001",
        knowledgeModeId: "univ-ewu",
      }),
    });
    const res = await PATCH(req);
    const data = await res.json();
    assert.equal(res.status, 200);
    assert.equal(data.success, true);
    assert.equal(lastForwardedPayload.knowledgeModeId, "univ-ewu");
  });

  mockServer.close();

  console.log(`\n========================================`);
  console.log(`Robot Management Tests: ${passed} passed, ${failed} failed`);
  console.log(`========================================\n`);

  if (failed > 0) process.exit(1);
}

runTests().catch((err) => {
  console.error(err);
  process.exit(1);
});
