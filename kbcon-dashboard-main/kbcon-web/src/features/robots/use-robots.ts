"use client";

import { useEffect, useState } from "react";
import {
  collection,
  onSnapshot,
  query,
  where,
  type Query,
} from "firebase/firestore";
import { db } from "@/lib/firebase";
import { useAuth } from "@/features/auth/use-auth";
import type { Role } from "@/features/auth/use-role";
import type { RobotStatus } from "@/lib/robot-status";

export type RobotCategory = "institution" | "healthcare";

export type RobotRow = {
  id: string;
  name: string;
  type: string;
  category: RobotCategory;
  language?: "en" | "bn";
  mode: "education" | "healthcare";
  status: RobotStatus;
  lastSeen: string | null;
  assignedAdminId: string | null;
  assignedAdminName: string | null;
  config: Record<string, unknown>;
  firmwareVersion: string | null;
  knowledgeBaseId: string | null;
  knowledgeModeId: string | null;
  deviceId?: string | null;
  deviceStatus?: "paired" | "unpaired" | null;
};

export function useRobots(role: Role) {
  const { user } = useAuth();
  const [robots, setRobots] = useState<RobotRow[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(false);

  useEffect(() => {
    if (!user || !role) return;

    // Super Admin সব দেখবে, Admin শুধু নিজের (Rules-এর সাথে মিল রাখতে)
    const base = collection(db, "robots");
    const q: Query =
      role === "superAdmin"
        ? base
        : query(base, where("assignedAdminId", "==", user.uid));

    const unsub = onSnapshot(
      q,
      (snap) => {
        setRobots(
          snap.docs.map((d) => {
            const x = d.data();
            const rawKMode =
              typeof x.knowledgeModeId === "string"
                ? x.knowledgeModeId.trim()
                : typeof x.knowledge_mode_id === "string"
                  ? x.knowledge_mode_id.trim()
                  : null;

            // Determine authoritative robot category
            let resolvedCategory: RobotCategory = "institution";
            if (x.category === "healthcare" || x.category === "institution") {
              resolvedCategory = x.category;
            } else if (rawKMode?.startsWith("hosp-")) {
              resolvedCategory = "healthcare";
            } else if (rawKMode?.startsWith("univ-")) {
              resolvedCategory = "institution";
            } else if (x.mode === "healthcare") {
              resolvedCategory = "healthcare";
            }

            return {
              id: d.id,
              name: x.name ?? "",
              type: x.type ?? "Humanoid",
              category: resolvedCategory,
              language: x.language === "en" ? "en" : "bn",
              mode: resolvedCategory === "healthcare" ? "healthcare" : "education",
              status: x.status ?? "offline",
              lastSeen: typeof x.lastSeen === "string" ? x.lastSeen : null,
              assignedAdminId: x.assignedAdminId ?? null,
              assignedAdminName: x.assignedAdminName ?? null,
              config: (x.config ?? {}) as Record<string, unknown>,
              firmwareVersion:
                typeof x.firmwareVersion === "string"
                  ? x.firmwareVersion
                  : null,
              knowledgeBaseId:
                typeof x.knowledgeBaseId === "string"
                  ? x.knowledgeBaseId
                  : null,
              knowledgeModeId: rawKMode,
              deviceId: typeof x.deviceId === "string" ? x.deviceId : null,
              deviceStatus:
                typeof x.deviceStatus === "string"
                  ? (x.deviceStatus as "paired" | "unpaired")
                  : null,
            };
          }),
        );
        setError(false);
        setLoading(false);
      },
      () => {
        setError(true);
        setLoading(false);
      },
    );
    return () => unsub();
  }, [user, role]);

  return { robots, loading, error };
}
