"use client";

import { useState } from "react";
import { useTranslations } from "next-intl";
import { AnimatePresence, motion } from "motion/react";
import { Check, Copy, Cpu, KeyRound, Loader2, Plus, RefreshCw, Trash2, Settings2 } from "lucide-react";
import { auth } from "@/lib/firebase";
import { useAuth } from "@/features/auth/use-auth";
import { useRole } from "@/features/auth/use-role";
import { useAdmins } from "@/features/admins/use-admins";
import { useKnowledgeModes } from "@/features/knowledge-base/use-knowledge-modes";
import { useRobots, type RobotRow } from "./use-robots";
import { CreateRobotForm } from "./create-robot-form";
import { DeviceRegistry } from "./device-registry";
import { effectiveStatus } from "@/lib/robot-status";
import { useNow } from "@/hooks/use-now";
import { RobotConfigForm } from "./robot-config-form";
import { DeleteRobotModal } from "./delete-robot-modal";
import { Link } from "@/i18n/navigation";

const BUILTIN_UNIVERSITY_MODES = [
  { id: "univ-ewu", name: "East West University (EWU)" },
  { id: "univ-bup", name: "Bangladesh University of Professionals (BUP)" },
  { id: "univ-buhs", name: "Bangladesh University of Health Sciences (BUHS)" },
];

const BUILTIN_HOSPITAL_MODES = [
  { id: "hosp-square", name: "Square Hospitals" },
  { id: "hosp-greenlife", name: "Green Life" },
  { id: "hosp-ewmch", name: "East West Medical College Hospital" },
];

const statusStyle = {
  online: "bg-emerald-100 text-emerald-700",
  offline: "bg-slate-200 text-slate-600",
  connecting: "bg-amber-100 text-amber-700",
  error: "bg-red-100 text-red-700",
} as const;

export function RobotsPageContent() {
  const t = useTranslations("Robots");
  const { user } = useAuth();
  const { role, loading: roleLoading } = useRole();
  const isSuper = role === "superAdmin";
  const { robots, loading, error } = useRobots(role);
  const { admins } = useAdmins(isSuper);
  const { modes } = useKnowledgeModes();
  const now = useNow();
  const [showForm, setShowForm] = useState(false);
  const [showPairForm, setShowPairForm] = useState(false);
  const [secret, setSecret] = useState<{ id: string; key: string } | null>(
    null,
  );

  const [configId, setConfigId] = useState<string | null>(null);
  const configRobot = robots.find((r) => r.id === configId) ?? null;
  const [deleteTarget, setDeleteTarget] = useState<RobotRow | null>(null);
  const [copied, setCopied] = useState(false);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [busyLangId, setBusyLangId] = useState<string | null>(null);
  const [busyModeId, setBusyModeId] = useState<string | null>(null);
  const [busyCategoryId, setBusyCategoryId] = useState<string | null>(null);
  const [reconnectingId, setReconnectingId] = useState<string | null>(null);
  const [message, setMessage] = useState<{ ok: boolean; text: string } | null>(
    null,
  );

  async function updateCategory(robotId: string, category: "institution" | "healthcare") {
    setBusyCategoryId(robotId);
    setMessage(null);
    try {
      const token = await auth.currentUser?.getIdToken();
      const res = await fetch("/api/admin/robots", {
        method: "PATCH",
        headers: {
          "Content-Type": "application/json",
          Authorization: `Bearer ${token}`,
        },
        body: JSON.stringify({ robotId, category }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        throw new Error(data.message || data.error || "Failed to update category");
      }
      setMessage({
        ok: true,
        text: `Updated category for robot ${robotId} to ${category === "institution" ? "Institution" : "Healthcare"}.`,
      });
    } catch (err: unknown) {
      setMessage({
        ok: false,
        text: err instanceof Error ? err.message : "Failed to update category",
      });
    } finally {
      setBusyCategoryId(null);
    }
  }

  async function updateLanguage(robotId: string, language: "en" | "bn") {
    setBusyLangId(robotId);
    setMessage(null);
    try {
      const token = await auth.currentUser?.getIdToken();
      const res = await fetch("/api/admin/robots", {
        method: "PATCH",
        headers: {
          "Content-Type": "application/json",
          Authorization: `Bearer ${token}`,
        },
        body: JSON.stringify({ robotId, language }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        throw new Error(data.message || data.error || "Failed to update language");
      }
      setMessage({
        ok: true,
        text: `Updated language for ${robotId} to ${language === "en" ? "English" : "বাংলা"}.`,
      });
    } catch (err: unknown) {
      setMessage({
        ok: false,
        text: err instanceof Error ? err.message : "Failed to update language",
      });
    } finally {
      setBusyLangId(null);
    }
  }

  async function updateKnowledgeMode(robotId: string, modeId: string) {
    setBusyModeId(robotId);
    setMessage(null);
    try {
      const token = await auth.currentUser?.getIdToken();
      const res = await fetch("/api/admin/robots", {
        method: "PATCH",
        headers: {
          "Content-Type": "application/json",
          Authorization: `Bearer ${token}`,
        },
        body: JSON.stringify({
          robotId,
          knowledgeModeId: modeId === "" ? null : modeId,
        }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        throw new Error(data.message || data.error || "Failed to update knowledge mode");
      }
      setMessage({
        ok: true,
        text: `Updated knowledge mode for robot ${robotId}.`,
      });
    } catch (err: unknown) {
      setMessage({
        ok: false,
        text: err instanceof Error ? err.message : "Failed to update knowledge mode",
      });
    } finally {
      setBusyModeId(null);
    }
  }

  function getAllowedModes(r: RobotRow) {
    if (r.category === "institution") {
      const customUniv = modes
        .filter((m) => m.category === "university" && !m.is_builtin)
        .map((m) => ({ id: m.mode_id, name: `${m.name} (${m.short_name})` }));
      return [...BUILTIN_UNIVERSITY_MODES, ...customUniv];
    } else {
      const customHosp = modes
        .filter((m) => m.category === "hospital" && !m.is_builtin)
        .map((m) => ({ id: m.mode_id, name: `${m.name} (${m.short_name})` }));
      return [...BUILTIN_HOSPITAL_MODES, ...customHosp];
    }
  }

  async function reconnectRobot(robotId: string) {
    setReconnectingId(robotId);
    setMessage(null);
    try {
      const token = await auth.currentUser?.getIdToken();
      const res = await fetch(`/api/admin/robots/${robotId}/reconnect`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          Authorization: `Bearer ${token}`,
        },
      });
      const data = await res.json().catch(() => ({}));
      if (res.ok && data.success) {
        setMessage({
          ok: true,
          text: data.message || `Robot ${robotId} successfully reconnected and online.`,
        });
      } else {
        setMessage({
          ok: false,
          text:
            data.message ||
            `Reconnection probe failed for ${robotId}. Device is unreachable.`,
        });
      }
    } catch (err: unknown) {
      setMessage({
        ok: false,
        text: err instanceof Error ? err.message : "Failed to reconnect to robot.",
      });
    } finally {
      setReconnectingId(null);
    }
  }

  async function assign(robotId: string, adminId: string) {
    setBusyId(robotId);
    setMessage(null);
    try {
      const token = await auth.currentUser?.getIdToken();
      const res = await fetch("/api/admin/robots", {
        method: "PATCH",
        headers: {
          "Content-Type": "application/json",
          Authorization: `Bearer ${token}`,
        },
        body: JSON.stringify({ robotId, adminId: adminId === "" ? null : adminId }),
      });
      if (!res.ok) throw new Error("Failed to assign robot");
      setMessage({ ok: true, text: t("assigned") });
    } catch {
      setMessage({ ok: false, text: t("assignFailed") });
    } finally {
      setBusyId(null);
    }
  }

  async function copyKey() {
    if (!secret) return;
    try {
      await navigator.clipboard.writeText(secret.key);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch {
      // কপি ব্যর্থ হলে ব্যবহারকারী হাতে কপি করবেন
    }
  }

  if (roleLoading) {
    return (
      <div className="flex justify-center py-16">
        <Loader2 className="size-7 animate-spin text-sky-500" />
      </div>
    );
  }

  const colSpan = 8;

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-bold text-sky-900 sm:text-2xl">
            {t("title")}
          </h1>
          <p className="text-sm text-sky-800/80">
            {isSuper ? t("subtitle") : t("mySubtitle")}
          </p>
        </div>
        {isSuper && !showForm && !showPairForm && (
          <div className="flex flex-wrap items-center gap-2">
            <motion.button
              type="button"
              onClick={() => {
                setShowPairForm(true);
                setShowForm(false);
                setMessage(null);
              }}
              whileHover={{ scale: 1.04 }}
              whileTap={{ scale: 0.96 }}
              className="flex h-10 items-center gap-2 rounded-xl border border-sky-300 bg-white px-3.5 text-sm font-semibold text-sky-800 shadow-sm hover:bg-sky-50"
            >
              <Cpu className="size-4 text-sky-600" />
              Device Registry
            </motion.button>
            <motion.button
              type="button"
              onClick={() => {
                setShowForm(true);
                setShowPairForm(false);
                setMessage(null);
              }}
              whileHover={{ scale: 1.04 }}
              whileTap={{ scale: 0.96 }}
              className="flex h-10 items-center gap-2 rounded-xl bg-gradient-to-r from-sky-500 to-sky-600 px-4 text-sm font-semibold text-white shadow-md shadow-sky-300/60"
            >
              <Plus className="size-4" />
              {t("newRobot")}
            </motion.button>
          </div>
        )}
      </div>

      <AnimatePresence>
        {isSuper && showPairForm && (
          <motion.div
            initial={{ opacity: 0, y: -8 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: -8 }}
          >
            <DeviceRegistry
              robots={robots}
              onClose={() => setShowPairForm(false)}
              onDone={(msg) => {
                setShowPairForm(false);
                setMessage({ ok: true, text: msg });
              }}
            />
          </motion.div>
        )}
        {isSuper && showForm && (
          <motion.div
            initial={{ opacity: 0, y: -8 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: -8 }}
          >
            <CreateRobotForm
              onCancel={() => setShowForm(false)}
              onDone={(key, id) => {
                setShowForm(false);
                setSecret({ id, key });
              }}
            />
          </motion.div>
        )}
      </AnimatePresence>

      {secret && (
        <div className="space-y-3 rounded-2xl border border-amber-300 bg-amber-50 p-4">
          <div className="flex items-center gap-2 text-amber-800">
            <KeyRound className="size-5" />
            <h2 className="text-sm font-bold">
              {t("secretTitle")} ({secret.id})
            </h2>
          </div>
          <p className="text-xs text-amber-800">{t("secretWarn")}</p>
          <code className="block break-all rounded-lg bg-white px-3 py-2 text-sm text-slate-800 ring-1 ring-amber-200">
            {secret.key}
          </code>
          <div className="flex flex-wrap gap-2">
            <button
              type="button"
              onClick={copyKey}
              className="inline-flex h-9 items-center gap-2 rounded-lg bg-white px-3 text-xs font-semibold text-amber-800 ring-1 ring-amber-300 hover:bg-amber-100"
            >
              {copied ? (
                <Check className="size-4" />
              ) : (
                <Copy className="size-4" />
              )}
              {copied ? t("copied") : t("copy")}
            </button>
            <button
              type="button"
              onClick={() => setSecret(null)}
              className="inline-flex h-9 items-center rounded-lg px-3 text-xs font-semibold text-amber-800 ring-1 ring-amber-300 hover:bg-amber-100"
            >
              {t("done")}
            </button>
          </div>
        </div>
      )}

      {configRobot && (
        <RobotConfigForm
          key={configRobot.id}
          robot={configRobot}
          onClose={() => setConfigId(null)}
        />
      )}

      {deleteTarget && (
        <DeleteRobotModal
          robot={deleteTarget}
          isOpen={!!deleteTarget}
          onClose={() => setDeleteTarget(null)}
          onDeleted={() => {
            setDeleteTarget(null);
            setMessage({ ok: true, text: t("deleteRobotSuccess") });
          }}
        />
      )}

      {message && (
        <p
          className={`rounded-lg px-3 py-2 text-sm ring-1 ${
            message.ok
              ? "bg-emerald-50 text-emerald-700 ring-emerald-200"
              : "bg-red-50 text-red-600 ring-red-200"
          }`}
        >
          {message.text}
        </p>
      )}

      <div className="overflow-x-auto rounded-2xl border border-sky-200 bg-white/80 shadow-sm">
        <table className="w-full min-w-[640px] text-left text-sm">
          <thead className="bg-sky-100 text-sky-900">
            <tr>
              <th className="whitespace-nowrap px-2 py-3 font-semibold">{t("robotId")}</th>
              <th className="whitespace-nowrap px-2 py-3 font-semibold">{t("name")}</th>
              <th className="whitespace-nowrap px-2 py-3 font-semibold">Category</th>
              <th className="whitespace-nowrap px-2 py-3 font-semibold">{t("language")}</th>
              {!isSuper && (
                <th className="whitespace-nowrap px-2 py-3 font-semibold">Knowledge Mode</th>
              )}
              <th className="whitespace-nowrap px-2 py-3 font-semibold">{t("status")}</th>
              {isSuper && (
                <th className="whitespace-nowrap px-2 py-3 font-semibold">{t("assignedTo")}</th>
              )}
              <th className="whitespace-nowrap px-2 py-3 font-semibold">{t("firmware")}</th>
              <th className="bg-sky-100 px-2 py-3 text-right font-semibold md:sticky md:right-0">Actions</th>
            </tr>
          </thead>
          <tbody>
            {loading && (
              <tr>
                <td colSpan={colSpan} className="px-4 py-8 text-center">
                  <Loader2 className="mx-auto size-6 animate-spin text-sky-500" />
                </td>
              </tr>
            )}
            {!loading && error && (
              <tr>
                <td
                  colSpan={colSpan}
                  className="px-4 py-8 text-center text-red-600"
                >
                  {t("loadFailed")}
                </td>
              </tr>
            )}
            {!loading && !error && robots.length === 0 && (
              <tr>
                <td
                  colSpan={colSpan}
                  className="px-4 py-8 text-center text-sky-700"
                >
                  {t("empty")}
                </td>
              </tr>
            )}
            {robots.map((r) => (
              <motion.tr
                key={r.id}
                initial={{ opacity: 0 }}
                animate={{ opacity: 1 }}
                className="border-t border-sky-100"
              >
                <td className="whitespace-nowrap px-2 py-3 font-mono text-xs font-semibold text-sky-900">
                  <Link
                    href={`/robots/${r.id}`}
                    className="text-sky-700 underline-offset-2 hover:underline"
                  >
                    {r.id}
                  </Link>
                </td>
                <td className="px-2 py-3 font-medium text-sky-900">
                  <div className="min-w-32 max-w-64 wrap-anywhere">{r.name}</div>
                </td>
                <td className="px-2 py-3">
                  {isSuper ? (
                    r.category === "institution" ? (
                      <span className="inline-flex items-center gap-1 rounded-full bg-blue-50 px-2.5 py-0.5 text-xs font-semibold text-blue-700 border border-blue-200">
                        Institution
                      </span>
                    ) : (
                      <span className="inline-flex items-center gap-1 rounded-full bg-emerald-50 px-2.5 py-0.5 text-xs font-semibold text-emerald-700 border border-emerald-200">
                        Healthcare
                      </span>
                    )
                  ) : (
                    <div className="flex items-center gap-1.5">
                      <select
                        value={r.category || "institution"}
                        disabled={busyCategoryId === r.id || r.assignedAdminId !== user?.uid}
                        onChange={(e) => updateCategory(r.id, e.target.value as "institution" | "healthcare")}
                        className="h-8 rounded-lg border border-sky-200 bg-white px-2 text-xs font-medium text-sky-900 outline-none focus-visible:ring-2 focus-visible:ring-sky-400 disabled:opacity-60 cursor-pointer"
                      >
                        <option value="institution">Institution</option>
                        <option value="healthcare">Healthcare</option>
                      </select>
                      {busyCategoryId === r.id ? (
                        <Loader2 className="size-3.5 animate-spin text-sky-500" />
                      ) : (
                        <span
                          className={`inline-flex items-center rounded-full px-2 py-0.5 text-[10px] font-bold uppercase border ${
                            r.category === "institution"
                              ? "bg-blue-50 text-blue-700 border-blue-200"
                              : "bg-emerald-50 text-emerald-700 border-emerald-200"
                          }`}
                        >
                          {r.category === "institution" ? "Univ" : "Hosp"}
                        </span>
                      )}
                    </div>
                  )}
                </td>
                <td className="px-2 py-3">
                  <div className="flex items-center gap-1.5">
                    <select
                      value={r.language === "en" ? "en" : "bn"}
                      disabled={busyLangId === r.id || (!isSuper && r.assignedAdminId !== user?.uid)}
                      onChange={(e) => updateLanguage(r.id, e.target.value as "en" | "bn")}
                      className="h-8 rounded-lg border border-sky-200 bg-white px-2 text-xs font-medium text-sky-900 outline-none focus-visible:ring-2 focus-visible:ring-sky-400 disabled:opacity-60 cursor-pointer"
                    >
                      <option value="en">English (EN)</option>
                      <option value="bn">বাংলা (BN)</option>
                    </select>
                    {busyLangId === r.id && (
                      <Loader2 className="size-3.5 animate-spin text-sky-500" />
                    )}
                  </div>
                </td>
                {!isSuper && (
                  <td className="px-2 py-3">
                    <div className="flex items-center gap-1.5">
                      <select
                        value={r.knowledgeModeId ?? ""}
                        disabled={busyModeId === r.id || r.assignedAdminId !== user?.uid}
                        onChange={(e) => updateKnowledgeMode(r.id, e.target.value)}
                        className="h-8 w-40 rounded-lg border border-sky-200 bg-white px-2 text-xs font-medium text-sky-900 outline-none focus-visible:ring-2 focus-visible:ring-sky-400 disabled:opacity-60 cursor-pointer"
                      >
                        <option value="">Default (None)</option>
                        {getAllowedModes(r).map((m) => (
                          <option key={m.id} value={m.id}>
                            {m.name}
                          </option>
                        ))}
                      </select>
                      {busyModeId === r.id && (
                        <Loader2 className="size-3.5 animate-spin text-sky-500" />
                      )}
                    </div>
                  </td>
                )}
                <td className="px-2 py-3">
                  <div className="flex flex-col gap-1 items-start">
                    <span
                      className={`rounded-full px-2.5 py-1 text-xs font-semibold ${statusStyle[effectiveStatus(r, now)]}`}
                    >
                      {t(effectiveStatus(r, now))}
                    </span>
                    {r.deviceId ? (
                      <span
                        className="inline-flex items-center gap-1 text-[10px] font-mono text-emerald-800 bg-emerald-50 px-1.5 py-0.5 rounded border border-emerald-200"
                        title={`Bound Device: ${r.deviceId}`}
                      >
                        <Cpu className="size-2.5 text-emerald-600" />
                        Paired
                      </span>
                    ) : (
                      <span className="inline-flex items-center gap-1 text-[10px] font-mono text-slate-500 bg-slate-50 px-1.5 py-0.5 rounded border border-slate-200">
                        Unpaired
                      </span>
                    )}
                  </div>
                </td>
                {isSuper && (
                  <td className="px-2 py-3">
                    <div className="flex items-center gap-2">
                      <select
                        value={r.assignedAdminId ?? ""}
                        disabled={busyId === r.id}
                        onChange={(e) => assign(r.id, e.target.value)}
                        className="h-8 w-36 truncate rounded-lg border border-sky-200 bg-white px-2 text-xs text-sky-900 outline-none focus-visible:ring-2 focus-visible:ring-sky-400 disabled:opacity-60"
                      >
                        <option value="">{t("unassigned")}</option>
                        {admins
                          .filter(
                            (a) => a.active || a.uid === r.assignedAdminId,
                          )
                          .map((a) => (
                            <option key={a.uid} value={a.uid}>
                              {a.name}
                            </option>
                          ))}
                      </select>
                      {busyId === r.id && (
                        <Loader2 className="size-4 animate-spin text-sky-500" />
                      )}
                    </div>
                  </td>
                )}
                <td className="px-2 py-3 font-mono text-[11px] text-sky-800">
                  <div className="min-w-20 max-w-32 wrap-anywhere">{r.firmwareVersion ?? "—"}</div>
                </td>
                <td className="bg-white px-2 py-3 text-right md:sticky md:right-0 md:border-l md:border-sky-100">
                  {/* Icons keep the column narrow; labels appear when there is room. */}
                  <div className="flex items-center justify-end gap-1.5">
                    {(isSuper || (user && r.assignedAdminId === user.uid)) && (
                      <button
                        type="button"
                        disabled={reconnectingId === r.id}
                        onClick={() => reconnectRobot(r.id)}
                        className="inline-flex h-8 min-w-8 items-center justify-center gap-1.5 rounded-lg px-2 text-xs font-semibold text-sky-800 ring-1 ring-sky-300 hover:bg-sky-50 disabled:opacity-60"
                        title="Probe and reconnect robot"
                        aria-label="Reconnect"
                      >
                        {reconnectingId === r.id ? (
                          <>
                            <Loader2 className="size-3.5 animate-spin text-sky-600" />
                            <span className="hidden 2xl:inline">Reconnecting...</span>
                          </>
                        ) : (
                          <>
                            <RefreshCw className="size-3.5 text-sky-600" />
                            <span className="hidden 2xl:inline">Reconnect</span>
                          </>
                        )}
                      </button>
                    )}
                    {isSuper && (
                      <>
                        <button
                          type="button"
                          onClick={() => setConfigId(r.id)}
                          className="inline-flex h-8 min-w-8 items-center justify-center gap-1.5 rounded-lg px-2 text-xs font-semibold text-sky-800 ring-1 ring-sky-300 hover:bg-sky-50"
                          title={t("configure")}
                          aria-label={t("configure")}
                        >
                          <Settings2 className="size-3.5 text-sky-600" />
                          <span className="hidden 2xl:inline">{t("configure")}</span>
                        </button>
                        <button
                          type="button"
                          onClick={() => setDeleteTarget(r)}
                          className="inline-flex h-8 min-w-8 items-center justify-center gap-1 rounded-lg px-2 text-xs font-semibold text-rose-700 ring-1 ring-rose-300 hover:bg-rose-50"
                          title={t("deleteRobot")}
                          aria-label={t("deleteRobot")}
                        >
                          <Trash2 className="size-3.5 text-rose-600" />
                          <span className="hidden 2xl:inline">{t("deleteRobot")}</span>
                        </button>
                      </>
                    )}
                  </div>
                </td>
              </motion.tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
