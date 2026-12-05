"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { useTranslations } from "next-intl";
import {
  AlertCircle,
  Camera,
  CheckCircle2,
  Loader2,
  Pause,
  Play,
  RotateCcw,
  Shield,
  Sparkles,
  UserCheck,
  X,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { useAuth } from "@/features/auth/use-auth";
import type { PersonProfile } from "./types";
import { commitConflictWarning, duplicateFaceWarning } from "./duplicate-warning";
import { createLagGuard, createMjpegParser, createPreviewStats } from "./mjpeg";

interface EnrollmentProgress {
  session_id: string;
  enrollment_batch_id?: string;
  person_id: string;
  display_name: string;
  mode: string;
  state: string;
  samples_collected: number;
  target_samples: number;
  minimum_samples?: number;
  total_attempts?: number;
  current_direction?: string | null;
  last_accepted_direction?: string | null;
  direction_counts?: Record<string, number>;
  direction_targets?: Record<string, number>;
  face_detected?: boolean;
  is_viable: boolean;
  is_complete: boolean;
  last_rejection_reason?: string | null;
  last_rejection_details?: string | null;
  conflict_person_id?: string | null;
  conflict_display_name?: string | null;
  conflict_similarity?: number | null;
  /** Present while, and after, the robot runs the capture loop itself. */
  capture?: CaptureStatus;
}

interface CaptureStatus {
  phase: "capturing" | "paused" | "saving" | "completed" | "failed" | "cancelled";
  error?: string | null;
  error_code?: string | null;
  conflict_display_name?: string | null;
}

const POLL_INTERVAL_MS = 1000;
const POLL_TIMEOUT_MS = 8000;
const PREVIEW_MAX_LAG_SECONDS = 2.5;
// A connection that is always slow must not be reopened continuously.
const PREVIEW_MIN_CONNECTION_MS = 5000;
const PREVIEW_RETRY_MS = 500;
interface EnrollmentDialogProps {
  person: PersonProfile | null;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onSuccess: () => void;
  /** Optional note shown above the capture, e.g. during a new registration. */
  note?: string;
}

interface EnrollmentDialogContentProps {
  note?: string;
  person: PersonProfile;
  onClose: () => void;
  onSuccess: () => void;
}

function EnrollmentDialogContent({
  person,
  onClose,
  onSuccess,
  note,
}: EnrollmentDialogContentProps) {
  const t = useTranslations("People");
  const { user, loading: authLoading } = useAuth();

  const [progress, setProgress] = useState<EnrollmentProgress | null>(null);
  const [streaming, setStreaming] = useState(false);
  const [hasFrame, setHasFrame] = useState(false);
  const previewRef = useRef<HTMLImageElement | null>(null);
  const statsRef = useRef<ReturnType<typeof createPreviewStats> | null>(null);
  const [loading, setLoading] = useState(false);
  const [isPaused, setIsPaused] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState(false);
  const [lastFeedback, setLastFeedback] = useState<string | null>(null);

  const pollTimerRef = useRef<NodeJS.Timeout | null>(null);
  // Bumped whenever polling stops, so late responses from an older session are ignored.
  const pollGenerationRef = useRef(0);
  const startedRef = useRef(false);
  const startingRef = useRef(false);
  const activeRef = useRef(true);

  const stopPolling = useCallback(() => {
    pollGenerationRef.current += 1;
    if (pollTimerRef.current) {
      clearTimeout(pollTimerRef.current);
      pollTimerRef.current = null;
    }
  }, []);

  const getHeaders = useCallback(async (): Promise<HeadersInit> => {
    const headers: Record<string, string> = {
      "Content-Type": "application/json",
    };
    if (user) {
      try {
        const token = await user.getIdToken();
        headers["Authorization"] = `Bearer ${token}`;
      } catch {
        // Fallback
      }
    }
    return headers;
  }, [user]);

  useEffect(() => {
    activeRef.current = true;
    return () => {
      activeRef.current = false;
    };
  }, []);

  // Live preview: one connection, newest frame only, closed as soon as it is not needed.
  useEffect(() => {
    if (!streaming || !user) return;
    const dialog = new AbortController();
    const viewer = Math.random().toString(36).slice(2);
    const isLagging = createLagGuard(PREVIEW_MAX_LAG_SECONDS);
    let shownUrl: string | null = null;
    const stats = createPreviewStats();
    statsRef.current = stats;

    const show = (jpeg: Uint8Array<ArrayBuffer>) => {
      const image = previewRef.current;
      if (!image) return;
      const url = URL.createObjectURL(new Blob([jpeg], { type: "image/jpeg" }));
      image.src = url;
      if (shownUrl) URL.revokeObjectURL(shownUrl);
      shownUrl = url;
      setHasFrame(true);
    };

    const readStream = async (connection: AbortController) => {
      const token = await user.getIdToken();
      const res = await fetch(
        `/api/dh360/persons/${person.person_id}/enrollment/sessions/stream?viewer=${viewer}`,
        {
          headers: { Authorization: `Bearer ${token}`, Accept: "multipart/x-mixed-replace" },
          cache: "no-store",
          signal: connection.signal,
        }
      );
      if (!res.ok || !res.body) return;
      stats.connected();
      const openedAt = Date.now();
      const parse = createMjpegParser();
      const reader = res.body.getReader();
      for (;;) {
        const { done, value } = await reader.read();
        if (done) return;
        const frames = parse(value);
        for (const each of frames) stats.frame(each.jpeg.length, each.capturedAt);
        // Frames that arrived together are already old except the last one.
        const frame = frames.at(-1);
        if (!frame) continue;
        show(frame.jpeg);
        const lagging = isLagging(frame.capturedAt, Date.now());
        if (lagging && Date.now() - openedAt > PREVIEW_MIN_CONNECTION_MS) return;
      }
    };

    void (async () => {
      while (!dialog.signal.aborted) {
        const connection = new AbortController();
        const close = () => connection.abort();
        dialog.signal.addEventListener("abort", close, { once: true });
        try {
          await readStream(connection);
        } catch {
          // Closed or interrupted; reconnect below unless the dialog is done.
        }
        connection.abort();
        dialog.signal.removeEventListener("abort", close);
        await new Promise((resolve) => setTimeout(resolve, PREVIEW_RETRY_MS));
      }
    })();

    return () => {
      dialog.abort();
      statsRef.current = null;
      if (shownUrl) URL.revokeObjectURL(shownUrl);
      setHasFrame(false);
    };
  }, [streaming, user, person.person_id]);

  // Polling stops with the dialog; the robot then cancels an unwatched capture.
  useEffect(() => stopPolling, [stopPolling]);

  const sendCancel = useCallback(async () => {
    try {
      const headers = await getHeaders();
      await fetch(`/api/dh360/persons/${person.person_id}/enrollment/sessions/cancel`, {
        method: "POST",
        headers,
        keepalive: true,
      });
    } catch {
      // The robot also cancels on its own once progress stops being read.
    }
  }, [getHeaders, person.person_id]);

  /** Show the robot's latest state. Returns false once there is nothing left to poll. */
  const applyProgress = useCallback(
    (data: EnrollmentProgress): boolean => {
      setProgress(data);
      const capture = data.capture;
      const phase = capture?.phase ?? "capturing";
      setIsPaused(phase === "paused");
      setSaving(phase === "saving");

      if (phase === "completed" || phase === "failed" || phase === "cancelled") {
        setStreaming(false);
      }
      if (phase === "completed") {
        setError(null);
        setSuccess(true);
        onSuccess();
        setTimeout(onClose, 1600);
        return false;
      }
      if (phase === "failed" || phase === "cancelled") {
        const warning = commitConflictWarning(t, { details: capture });
        setError(warning || capture?.error || t("enrollFailed"));
        setLastFeedback(null);
        return false;
      }

      const reason = data.last_rejection_reason;
      const conflict =
        reason === "identity_conflict"
          ? duplicateFaceWarning(t, data.conflict_display_name)
          : reason === "uncertain_identity"
            ? t("uncertainIdentityWarning")
            : null;
      setError(conflict);

      if (conflict) {
        setLastFeedback(conflict);
      } else if (phase === "saving" || data.is_complete) {
        setLastFeedback(t("allCompletedReady"));
      } else if (!data.face_detected) {
        setLastFeedback(t("waitingForFace"));
      } else if (reason === "wrong_direction" || reason === "direction_quota_full") {
        if (data.current_direction === "right") {
          setLastFeedback(t("turnRightHint"));
        } else if (data.current_direction === "left") {
          setLastFeedback(t("turnLeftHint"));
        } else {
          setLastFeedback(t("lookFrontHint"));
        }
      } else if (reason === "duplicate_sample") {
        setLastFeedback(t("duplicateHint"));
      } else if (reason === "quality_rejected") {
        setLastFeedback(t("lightingWarning"));
      } else if (reason === "multiple_faces") {
        setLastFeedback(t("multipleFacesWarning"));
      } else {
        setLastFeedback(t("holdSteady"));
      }
      return true;
    },
    [onClose, onSuccess, t]
  );

  // The robot captures on its own; the dashboard only reads progress.
  const startPolling = useCallback(() => {
    stopPolling();
    const generation = pollGenerationRef.current;
    let failures = 0;

    const poll = async () => {
      let keepPolling = true;
      try {
        const headers = await getHeaders();
        const report = statsRef.current?.take();
        const query = report ? `?${new URLSearchParams(report)}` : "";
        const res = await fetch(`/api/dh360/persons/${person.person_id}/enrollment/sessions${query}`, {
          headers,
          cache: "no-store",
          signal: AbortSignal.timeout(POLL_TIMEOUT_MS),
        });
        if (generation !== pollGenerationRef.current) return;
        if (res.status === 404) {
          // The robot no longer knows the session, for example after a restart.
          setError(t("enrollFailed"));
          return;
        }
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        const data: EnrollmentProgress = await res.json();
        if (generation !== pollGenerationRef.current) return;
        failures = 0;
        keepPolling = applyProgress(data);
      } catch {
        if (generation !== pollGenerationRef.current) return;
        failures += 1;
        if (failures >= 3) setLastFeedback(t("connectionRetry"));
      }
      if (keepPolling) {
        pollTimerRef.current = setTimeout(() => void poll(), POLL_INTERVAL_MS);
      }
    };

    pollTimerRef.current = setTimeout(() => void poll(), POLL_INTERVAL_MS);
  }, [applyProgress, getHeaders, person.person_id, stopPolling, t]);

  // One request starts the capture on the robot
  const startSession = useCallback(
    async (mode: "replace" | "add_samples" = "replace") => {
      if (person.consent_status !== "granted") {
        setError("Biometric enrollment requires explicit granted consent.");
        return;
      }
      if (startingRef.current) return;
      startingRef.current = true;
      setLoading(true);
      setError(null);
      setIsPaused(false);
      setSaving(false);
      try {
        const headers = await getHeaders();
        const res = await fetch(`/api/dh360/persons/${person.person_id}/enrollment/sessions`, {
          method: "POST",
          headers,
          body: JSON.stringify({ mode, auto_capture: true }),
        });
        if (!res.ok) {
          const errData = await res.json().catch(() => ({}));
          throw new Error(errData.detail || errData.error || `HTTP ${res.status}`);
        }
        const data: EnrollmentProgress = await res.json();
        if (!activeRef.current) {
          // Closed while starting: do not leave the robot capturing.
          void sendCancel();
          return;
        }
        setProgress(data);
        setStreaming(true);
        startPolling();
      } catch (err: unknown) {
        setError(err instanceof Error ? err.message : t("enrollFailed"));
      } finally {
        startingRef.current = false;
        setLoading(false);
      }
    },
    [getHeaders, person.person_id, person.consent_status, sendCancel, startPolling, t]
  );

  // Auto-start session immediately when modal opens (once, never again after a failure)
  useEffect(() => {
    if (!user || authLoading || startedRef.current) return;
    startedRef.current = true;
    void startSession("replace");
  }, [user, authLoading, startSession]);

  // Pause or resume the robot's capture loop
  const togglePause = useCallback(async () => {
    const resuming = isPaused;
    stopPolling();
    setIsPaused(!resuming);
    if (resuming) {
      setError(null);
      setLastFeedback(null);
    }
    try {
      const headers = await getHeaders();
      await fetch(
        `/api/dh360/persons/${person.person_id}/enrollment/sessions/${resuming ? "resume" : "pause"}`,
        { method: "POST", headers }
      );
    } catch {
      // The next poll shows the robot's real state.
    }
    startPolling();
  }, [isPaused, getHeaders, person.person_id, startPolling, stopPolling]);

  // Restart session from 0
  const restartSession = useCallback(async () => {
    stopPolling();
    setStreaming(false);
    setError(null);
    setProgress(null);
    setIsPaused(false);
    setLastFeedback(null);
    await sendCancel();
    void startSession("replace");
  }, [sendCancel, startSession, stopPolling]);

  // Instantaneous cancellation (< 10ms UI response)
  const cancelSession = useCallback(() => {
    activeRef.current = false;
    stopPolling();
    setStreaming(false);
    onClose();
    // Notify the robot in the background (fire-and-forget)
    void sendCancel();
  }, [onClose, sendCancel, stopPolling]);

  // Directional metrics
  const target = progress?.target_samples ?? 30;
  const collected = progress?.samples_collected ?? 0;
  const progressPercent = Math.min(100, Math.round((collected / target) * 100));

  const dirCounts = progress?.direction_counts || {};
  const frontCount = dirCounts["front"] ?? 0;
  const rightCount = dirCounts["right"] ?? 0;
  const leftCount = dirCounts["left"] ?? 0;

  const currentDir = progress?.current_direction || "front";
  const isFrontDone = frontCount >= 10;
  const isRightDone = rightCount >= 10;
  const isLeftDone = leftCount >= 10;
  const isReadyToSave = saving || !!progress?.is_complete;

  const getStageHeader = () => {
    if (isReadyToSave) {
      return {
        stageNum: "✓",
        title: t("readyToCommit"),
        desc: t("allCompletedReady"),
        badgeColor: "bg-emerald-500",
      };
    }
    if (!isFrontDone) {
      return {
        stageNum: "1 / 3",
        title: t("stageFront"),
        desc: t("lookFrontHint"),
        badgeColor: "bg-sky-500",
      };
    }
    if (!isRightDone) {
      return {
        stageNum: "2 / 3",
        title: t("stageRight"),
        desc: t("turnRightHint"),
        badgeColor: "bg-blue-600",
      };
    }
    return {
      stageNum: "3 / 3",
      title: t("stageLeft"),
      desc: t("turnLeftHint"),
      badgeColor: "bg-indigo-600",
    };
  };

  const stageInfo = getStageHeader();

  if (person.consent_status !== "granted") {
    return (
      <div
        role="dialog"
        aria-modal="true"
        className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-slate-900/60 backdrop-blur-sm"
      >
        <div className="relative w-full max-w-md rounded-2xl bg-white shadow-2xl border border-amber-200 overflow-hidden flex flex-col p-6 space-y-4">
          <div className="flex items-center gap-3 text-amber-600">
            <div className="flex size-10 items-center justify-center rounded-xl bg-amber-100 text-amber-700">
              <Shield className="size-6" />
            </div>
            <div>
              <h3 className="text-base font-bold text-slate-900">
                Consent Required for Enrollment
              </h3>
              <p className="text-xs text-slate-500">
                {person.display_name} • Status: <span className="font-semibold capitalize">{person.consent_status}</span>
              </p>
            </div>
          </div>
          <p className="text-xs text-slate-600 leading-relaxed">
            Biometric facial enrollment and identification require explicit granted consent under data protection policies.
            Please open the person&apos;s profile and grant consent before proceeding with biometric enrollment.
          </p>
          <div className="flex justify-end pt-2">
            <Button variant="outline" size="sm" onClick={onClose} className="text-xs">
              Close
            </Button>
          </div>
        </div>
      </div>
    );
  }

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-labelledby="enrollment-dialog-title"
      className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-slate-900/60 backdrop-blur-sm"
    >
      <div className="relative w-full max-w-xl rounded-2xl bg-white shadow-2xl border border-sky-100 overflow-hidden flex flex-col max-h-[92vh]">
        {/* Header */}
        <div className="flex items-center justify-between border-b border-sky-100 px-6 py-4 bg-gradient-to-r from-sky-50/70 via-sky-50/30 to-white">
          <div className="flex items-center gap-2.5">
            <div className="flex size-9 items-center justify-center rounded-xl bg-gradient-to-tr from-sky-500 to-sky-600 text-white shadow-sm shadow-sky-300">
              <Camera className="size-5" />
            </div>
            <div>
              <h2
                id="enrollment-dialog-title"
                className="text-base font-bold text-sky-950"
              >
                {t("enrollmentTitle")}
              </h2>
              <p className="text-xs text-sky-700/80">
                {person.display_name} • ID: {person.person_id}
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={cancelSession}
            aria-label={t("cancelEnrollment")}
            className="rounded-lg p-1.5 text-sky-600 hover:bg-sky-100 hover:text-sky-900 transition-colors"
          >
            <X className="size-5" />
          </button>
        </div>

        {/* Content Body */}
        <div className="p-6 space-y-4 overflow-y-auto">
          {note && !success && (
            <p className="rounded-xl bg-amber-50 p-3 text-xs font-medium text-amber-800 ring-1 ring-amber-200">
              {note}
            </p>
          )}

          {error && (
            <div className="flex items-center gap-2 rounded-xl bg-red-50 p-3 text-xs font-medium text-red-700 ring-1 ring-red-200">
              <AlertCircle className="size-4 shrink-0" />
              <span className="break-words">{error}</span>
            </div>
          )}

          {success && (
            <div className="flex flex-col items-center justify-center p-8 text-center space-y-3 bg-emerald-50 rounded-2xl border border-emerald-200">
              <div className="size-14 rounded-full bg-emerald-500 text-white flex items-center justify-center shadow-lg shadow-emerald-300 animate-bounce">
                <CheckCircle2 className="size-8" />
              </div>
              <h3 className="text-base font-bold text-emerald-950">
                {t("enrollSuccess")}
              </h3>
              <p className="text-xs text-emerald-700">
                30 facial template angles securely enrolled into edge biometric gallery.
              </p>
            </div>
          )}

          {!success && (
            <div className="space-y-4">
              {/* Active Stage & Guidance Banner */}
              <div className="rounded-2xl border border-sky-200/80 bg-gradient-to-r from-sky-50/80 via-white to-sky-50/50 p-3.5 shadow-sm">
                <div className="flex items-center justify-between gap-3">
                  <div className="flex items-center gap-2.5">
                    <span
                      className={`inline-flex items-center justify-center rounded-lg px-2 py-0.5 text-[11px] font-bold text-white shadow-sm ${stageInfo.badgeColor}`}
                    >
                      {stageInfo.stageNum}
                    </span>
                    <h3 className="text-sm font-bold text-sky-950">
                      {stageInfo.title}
                    </h3>
                  </div>
                  {isPaused ? (
                    <span className="inline-flex items-center gap-1 rounded-full bg-amber-100 px-2.5 py-0.5 text-[11px] font-bold text-amber-800 ring-1 ring-amber-300">
                      <Pause className="size-3" />
                      {t("paused")}
                    </span>
                  ) : isReadyToSave ? (
                    <span className="inline-flex items-center gap-1 rounded-full bg-emerald-100 px-2.5 py-0.5 text-[11px] font-bold text-emerald-800 ring-1 ring-emerald-300 animate-pulse">
                      <Sparkles className="size-3" />
                      {t("targetReached")}
                    </span>
                  ) : (
                    <span className="inline-flex items-center gap-1.5 rounded-full bg-sky-100 px-2.5 py-0.5 text-[11px] font-semibold text-sky-800">
                      <span className="size-2 rounded-full bg-sky-500 animate-ping" />
                      {t("autoCapturing")}
                    </span>
                  )}
                </div>
                <p className="mt-1 text-xs text-sky-800">
                  {stageInfo.desc}
                </p>
              </div>

              {/* Live Camera Preview with Head-Up Display (HUD) */}
              <div className="relative aspect-[4/3] max-h-[360px] w-full mx-auto overflow-hidden rounded-2xl bg-slate-950 border border-sky-300/60 shadow-inner flex items-center justify-center group">
                {/* eslint-disable-next-line @next/next/no-img-element */}
                <img
                  ref={previewRef}
                  onLoad={() => statsRef.current?.drawn()}
                  alt="Robot camera live preview"
                  className={`h-full w-full object-contain ${hasFrame ? "" : "hidden"}`}
                />
                {!hasFrame && (
                  <div className="text-center p-4">
                    <Loader2 className="mx-auto size-8 animate-spin text-sky-400 mb-2" />
                    <p className="text-xs font-medium text-sky-200">
                      {loading || streaming ? t("autoCapturing") : t("noCamera")}
                    </p>
                  </div>
                )}

                {/* Face Targeting Oval Guide (HUD) */}
                <div className="absolute inset-0 pointer-events-none flex items-center justify-center">
                  <div
                    className={`w-44 h-56 rounded-[50%] border-2 border-dashed transition-all duration-300 ${
                      progress?.face_detected
                        ? "border-emerald-400/60 shadow-[0_0_20px_rgba(52,211,153,0.2)]"
                        : "border-sky-300/30"
                    }`}
                  />
                </div>

                {/* Top Overlay: Pose badge & pause toggle */}
                <div className="absolute top-3 inset-x-3 flex items-center justify-between pointer-events-none">
                  <div className="flex items-center gap-1.5 rounded-xl bg-black/65 px-3 py-1.5 backdrop-blur-md pointer-events-auto border border-white/10 shadow-sm">
                    <span
                      className={`size-2.5 rounded-full ${
                        isReadyToSave
                          ? "bg-emerald-400"
                          : isPaused
                          ? "bg-amber-400"
                          : progress?.face_detected
                          ? "bg-emerald-400 animate-pulse"
                          : "bg-amber-400 animate-ping"
                      }`}
                    />
                    <span className="text-xs font-semibold text-white tracking-wide">
                      {stageInfo.title}
                    </span>
                  </div>

                  <div className="flex items-center gap-1.5 pointer-events-auto">
                    <button
                      type="button"
                      onClick={togglePause}
                      disabled={isReadyToSave}
                      title={isPaused ? t("resume") : t("pause")}
                      className="rounded-xl bg-black/65 px-2.5 py-1.5 text-xs font-semibold text-white backdrop-blur-md border border-white/10 hover:bg-black/80 transition-colors disabled:opacity-40"
                    >
                      {isPaused ? (
                        <span className="flex items-center gap-1">
                          <Play className="size-3 text-emerald-400" />
                          {t("resume")}
                        </span>
                      ) : (
                        <span className="flex items-center gap-1">
                          <Pause className="size-3 text-amber-300" />
                          {t("pause")}
                        </span>
                      )}
                    </button>
                  </div>
                </div>

                {/* Bottom Overlay: Real-time feedback status badge */}
                <div className="absolute bottom-3 inset-x-3 flex justify-center pointer-events-none">
                  <div className="flex items-center gap-2 rounded-xl bg-black/75 px-3.5 py-1.5 backdrop-blur-md border border-white/15 shadow-md">
                    {progress?.face_detected ? (
                      <UserCheck className="size-3.5 text-emerald-400 shrink-0" />
                    ) : (
                      <span className="size-2 rounded-full bg-amber-400 animate-ping shrink-0" />
                    )}
                    <span className="text-xs font-medium text-slate-100 max-w-sm truncate text-center">
                      {isPaused
                        ? t("paused")
                        : lastFeedback || (progress?.face_detected ? t("holdSteady") : t("waitingForFace"))}
                    </span>
                  </div>
                </div>
              </div>

              {/* 3-Direction Progress Matrix */}
              <div className="grid grid-cols-3 gap-2.5">
                {/* Front (10) */}
                <div
                  className={`rounded-xl border p-2.5 transition-all ${
                    isFrontDone
                      ? "border-emerald-300 bg-emerald-50/70"
                      : currentDir === "front" && !isReadyToSave
                      ? "border-sky-400 bg-sky-50 shadow-sm ring-1 ring-sky-300"
                      : "border-slate-200 bg-slate-50/60"
                  }`}
                >
                  <div className="flex items-center justify-between text-xs">
                    <span className="font-semibold text-slate-700">
                      {t("frontStage")}
                    </span>
                    {isFrontDone ? (
                      <CheckCircle2 className="size-3.5 text-emerald-600" />
                    ) : (
                      <span className="text-[10px] text-slate-500 font-mono">
                        {frontCount}/10
                      </span>
                    )}
                  </div>
                  <div className="mt-1.5 h-1.5 w-full overflow-hidden rounded-full bg-slate-200">
                    <div
                      className={`h-full transition-all duration-300 ${
                        isFrontDone ? "bg-emerald-500" : "bg-sky-500"
                      }`}
                      style={{
                        width: `${Math.min(100, (frontCount / 10) * 100)}%`,
                      }}
                    />
                  </div>
                </div>

                {/* Right (10) */}
                <div
                  className={`rounded-xl border p-2.5 transition-all ${
                    isRightDone
                      ? "border-emerald-300 bg-emerald-50/70"
                      : currentDir === "right" && !isReadyToSave
                      ? "border-blue-400 bg-blue-50 shadow-sm ring-1 ring-blue-300"
                      : "border-slate-200 bg-slate-50/60"
                  }`}
                >
                  <div className="flex items-center justify-between text-xs">
                    <span className="font-semibold text-slate-700">
                      {t("rightStage")}
                    </span>
                    {isRightDone ? (
                      <CheckCircle2 className="size-3.5 text-emerald-600" />
                    ) : (
                      <span className="text-[10px] text-slate-500 font-mono">
                        {rightCount}/10
                      </span>
                    )}
                  </div>
                  <div className="mt-1.5 h-1.5 w-full overflow-hidden rounded-full bg-slate-200">
                    <div
                      className={`h-full transition-all duration-300 ${
                        isRightDone ? "bg-emerald-500" : "bg-blue-600"
                      }`}
                      style={{
                        width: `${Math.min(100, (rightCount / 10) * 100)}%`,
                      }}
                    />
                  </div>
                </div>

                {/* Left (10) */}
                <div
                  className={`rounded-xl border p-2.5 transition-all ${
                    isLeftDone
                      ? "border-emerald-300 bg-emerald-50/70"
                      : currentDir === "left" && !isReadyToSave
                      ? "border-indigo-400 bg-indigo-50 shadow-sm ring-1 ring-indigo-300"
                      : "border-slate-200 bg-slate-50/60"
                  }`}
                >
                  <div className="flex items-center justify-between text-xs">
                    <span className="font-semibold text-slate-700">
                      {t("leftStage")}
                    </span>
                    {isLeftDone ? (
                      <CheckCircle2 className="size-3.5 text-emerald-600" />
                    ) : (
                      <span className="text-[10px] text-slate-500 font-mono">
                        {leftCount}/10
                      </span>
                    )}
                  </div>
                  <div className="mt-1.5 h-1.5 w-full overflow-hidden rounded-full bg-slate-200">
                    <div
                      className={`h-full transition-all duration-300 ${
                        isLeftDone ? "bg-emerald-500" : "bg-indigo-600"
                      }`}
                      style={{
                        width: `${Math.min(100, (leftCount / 10) * 100)}%`,
                      }}
                    />
                  </div>
                </div>
              </div>

              {/* Total Progress Bar */}
              <div className="space-y-1.5 pt-1">
                <div className="flex justify-between text-xs font-semibold text-sky-950">
                  <span>{t("samplesCollected")}</span>
                  <span className="font-mono">
                    {collected} / {target} ({progressPercent}%)
                  </span>
                </div>
                <div className="h-2.5 w-full overflow-hidden rounded-full bg-slate-100 border border-slate-200">
                  <div
                    className="h-full bg-gradient-to-r from-sky-500 via-blue-500 to-emerald-500 transition-all duration-300"
                    style={{ width: `${progressPercent}%` }}
                  />
                </div>
              </div>

              {/* Bottom Actions Bar */}
              <div className="flex flex-wrap items-center justify-between gap-3 pt-3 border-t border-slate-100">
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    onClick={cancelSession}
                    className="rounded-xl px-3.5 py-2 text-xs font-semibold text-slate-700 ring-1 ring-slate-300 hover:bg-slate-100 transition-colors"
                  >
                    {t("cancelEnrollment")}
                  </button>
                  <button
                    type="button"
                    onClick={restartSession}
                    title={t("restart")}
                    className="flex items-center gap-1 rounded-xl px-3 py-2 text-xs font-semibold text-slate-600 ring-1 ring-slate-300 hover:bg-slate-100 transition-colors"
                  >
                    <RotateCcw className="size-3.5" />
                    <span>{t("restart")}</span>
                  </button>
                </div>

                <p className="flex items-center gap-2 text-xs font-semibold text-sky-800" role="status">
                  {saving && <Loader2 className="size-4 animate-spin" />}
                  <span>{saving ? t("saving") : t("autoSaveNote")}</span>
                </p>
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

export function EnrollmentDialog({
  person,
  open,
  onOpenChange,
  onSuccess,
  note,
}: EnrollmentDialogProps) {
  if (!open || !person) return null;

  return (
    <EnrollmentDialogContent
      key={person.person_id}
      person={person}
      onClose={() => onOpenChange(false)}
      onSuccess={onSuccess}
      note={note}
    />
  );
}
