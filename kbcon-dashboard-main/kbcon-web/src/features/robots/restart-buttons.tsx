"use client";

import { useState } from "react";
import { useTranslations } from "next-intl";
import { Loader2, Power, RotateCw } from "lucide-react";
import { auth } from "@/lib/firebase";

type Action = "restart_software" | "reboot";

const POLL_MS = 5000;
const POLLS = 12;

export function RestartButtons({ robotId }: { robotId: string }) {
  const t = useTranslations("Robots");
  const [busy, setBusy] = useState<Action | null>(null);
  const [message, setMessage] = useState<{ ok: boolean; text: string } | null>(null);

  async function call(init?: RequestInit) {
    const token = await auth.currentUser?.getIdToken();
    const res = await fetch(`/api/admin/robots/${robotId}/restart`, {
      ...init,
      headers: { "Content-Type": "application/json", Authorization: `Bearer ${token}` },
    });
    return { res, data: await res.json().catch(() => ({})) };
  }

  async function restart(action: Action) {
    if (!confirm(t(action === "reboot" ? "confirmReboot" : "confirmRestart"))) return;
    setBusy(action);
    setMessage(null);
    try {
      const { res, data } = await call({ method: "POST", body: JSON.stringify({ action }) });
      if (!res.ok) {
        setMessage({ ok: false, text: t(data.error === "OFFLINE" ? "restartOffline" : "restartFailed") });
        return;
      }
      setMessage({ ok: true, text: t("restartSent") });
      for (let i = 0; i < POLLS; i++) {
        await new Promise((resolve) => setTimeout(resolve, POLL_MS));
        const status = await call();
        if (status.res.ok && status.data.pending === false) {
          setMessage({ ok: true, text: t("restartAccepted") });
          return;
        }
      }
      setMessage({ ok: false, text: t("restartNotCollected") });
    } catch {
      setMessage({ ok: false, text: t("restartFailed") });
    } finally {
      setBusy(null);
    }
  }

  const button = (action: Action, label: string, Icon: typeof Power, style: string) => (
    <button
      type="button"
      disabled={busy !== null}
      onClick={() => restart(action)}
      className={`inline-flex h-9 items-center gap-2 rounded-xl border px-3.5 text-xs font-semibold shadow-sm disabled:opacity-60 ${style}`}
    >
      {busy === action ? <Loader2 className="size-3.5 animate-spin" /> : <Icon className="size-3.5" />}
      {label}
    </button>
  );

  return (
    <div className="flex flex-col items-start gap-2">
      <div className="flex flex-wrap gap-2">
        {button("restart_software", t("restartSoftware"), RotateCw, "border-amber-300 bg-amber-50 text-amber-800 hover:bg-amber-100")}
        {button("reboot", t("rebootRobot"), Power, "border-red-200 bg-red-50 text-red-700 hover:bg-red-100")}
      </div>
      {message && (
        <p role="status" className={`text-xs font-medium ${message.ok ? "text-emerald-700" : "text-red-700"}`}>
          {message.text}
        </p>
      )}
    </div>
  );
}
