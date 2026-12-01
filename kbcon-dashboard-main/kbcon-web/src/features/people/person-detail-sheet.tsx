"use client";

import { useEffect, useState } from "react";
import { useTranslations } from "next-intl";
import {
  AlertTriangle,
  Calendar,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Clock,
  Edit2,
  History,
  Loader2,
  Plus,
  Save,
  ScanFace,
  Shield,
  ShieldAlert,
  ShieldCheck,
  Trash2,
  User,
  X,
  XCircle,
} from "lucide-react";
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
} from "@/components/ui/sheet";
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Badge } from "@/components/ui/badge";
import { Separator } from "@/components/ui/separator";
import { Textarea } from "@/components/ui/textarea";
import type {
  ConsentAuditRecord,
  ConsentStatus,
  PersonDetails,
  PersonProfile,
  UpdatePersonInput,
} from "./types";
import { buildProfileUpdate, toProfileForm, type ProfileForm } from "./profile-form";

interface PersonDetailSheetProps {
  person: PersonProfile | null;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onUpdate: (personId: string, data: UpdatePersonInput) => Promise<PersonProfile>;
  onUpdateConsent: (
    personId: string,
    status: string,
    notes?: string
  ) => Promise<{ person: PersonProfile; audit: ConsentAuditRecord }>;
  onGetConsentHistory: (personId: string) => Promise<ConsentAuditRecord[]>;
  onGetDetails: (personId: string) => Promise<PersonDetails>;
  onRequestReplaceFace: (person: PersonProfile) => void;
  robots?: Array<{ id: string; name: string }>;
}

const TEXT_FIELDS = [
  { key: "role", label: "role", maxLength: 200 },
  { key: "department", label: "department", maxLength: 200 },
  { key: "office_room", label: "officeRoom", maxLength: 100 },
  { key: "working_hours", label: "workingHours", maxLength: 200 },
] as const;

function PersonDetailContent({
  person,
  onGetDetails,
  onRequestReplaceFace,
  robots,
  onUpdate,
  onUpdateConsent,
  onGetConsentHistory,
}: {
  onGetDetails: (personId: string) => Promise<PersonDetails>;
  onRequestReplaceFace: (person: PersonProfile) => void;
  robots: Array<{ id: string; name: string }>;
  person: PersonProfile;
  onUpdate: (personId: string, data: UpdatePersonInput) => Promise<PersonProfile>;
  onUpdateConsent: (
    personId: string,
    status: string,
    notes?: string
  ) => Promise<{ person: PersonProfile; audit: ConsentAuditRecord }>;
  onGetConsentHistory: (personId: string) => Promise<ConsentAuditRecord[]>;
}) {
  const t = useTranslations("People");

  // Profile metadata editing
  const [profile, setProfile] = useState<PersonProfile>(person);
  const [isEditing, setIsEditing] = useState(false);
  const [details, setDetails] = useState<PersonDetails | null>(null);
  const [form, setForm] = useState<ProfileForm | null>(null);
  const [saved, setSaved] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // Consent & Audit Trail State
  const [auditHistory, setAuditHistory] = useState<ConsentAuditRecord[]>([]);
  const [auditLoading, setAuditLoading] = useState(false);
  const [showHistory, setShowHistory] = useState(false);

  // Consent Actions Dialogs
  const [withdrawDialogOpen, setWithdrawDialogOpen] = useState(false);
  const [grantDialogOpen, setGrantDialogOpen] = useState(false);
  const [refuseDialogOpen, setRefuseDialogOpen] = useState(false);
  const [consentNotes, setConsentNotes] = useState("");
  const [consentActionLoading, setConsentActionLoading] = useState(false);

  // Load audit history
  useEffect(() => {
    let active = true;
    const fetchHistory = async () => {
      setAuditLoading(true);
      try {
        const history = await onGetConsentHistory(person.person_id);
        if (active) {
          setAuditHistory(history);
        }
      } catch (err) {
        console.warn("[PersonDetailSheet] Failed to load consent audit history:", err);
      } finally {
        if (active) {
          setAuditLoading(false);
        }
      }
    };
    void fetchHistory();
    return () => {
      active = false;
    };
  }, [person.person_id, onGetConsentHistory]);

  // Load every editable field; editing stays disabled until they are known.
  useEffect(() => {
    let active = true;
    onGetDetails(person.person_id)
      .then((loaded) => {
        if (!active) return;
        setDetails(loaded);
        setProfile(loaded);
      })
      .catch((err: unknown) => {
        if (active) {
          setError(err instanceof Error ? err.message : "Failed to load profile details");
        }
      });
    return () => {
      active = false;
    };
  }, [person.person_id, onGetDetails]);

  const updateForm = (changes: Partial<ProfileForm>) =>
    setForm((current) => (current ? { ...current, ...changes } : current));

  const handleStartEdit = () => {
    if (!details) return;
    setForm(toProfileForm(details));
    setSaved(false);
    setError(null);
    setIsEditing(true);
  };

  const handleCancelEdit = () => {
    setForm(null);
    setError(null);
    setIsEditing(false);
  };

  const handleSave = async () => {
    if (!form || !details) return;
    // NOTE: Profile editing must NOT silently mutate consent status.
    // Consent is managed strictly through dedicated auditable consent controls.
    const result = buildProfileUpdate(details, form);
    if (result.problem) {
      setError(t(result.problem));
      return;
    }
    if (!result.changes) {
      handleCancelEdit();
      return;
    }

    setSaving(true);
    setError(null);
    try {
      const updated = await onUpdate(profile.person_id, result.changes);
      setProfile(updated);
      setForm(null);
      setIsEditing(false);
      setSaved(true);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to update profile");
      setSaving(false);
      return;
    }
    try {
      // Show exactly what the backend stored.
      const fresh = await onGetDetails(profile.person_id);
      setDetails(fresh);
      setProfile(fresh);
    } catch {
      setDetails(null);
      setError(t("refreshFailed"));
    } finally {
      setSaving(false);
    }
  };

  const executeConsentChange = async (newStatus: ConsentStatus) => {
    setConsentActionLoading(true);
    setError(null);
    try {
      const res = await onUpdateConsent(
        profile.person_id,
        newStatus,
        consentNotes.trim() || undefined
      );
      setProfile(res.person);
      setAuditHistory((prev) => [res.audit, ...prev]);
      setConsentNotes("");
      setWithdrawDialogOpen(false);
      setGrantDialogOpen(false);
      setRefuseDialogOpen(false);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to record consent transition.");
    } finally {
      setConsentActionLoading(false);
    }
  };

  const getConsentBadge = (statusValue: string) => {
    switch (statusValue) {
      case "granted":
        return (
          <Badge
            variant="outline"
            className="border-emerald-500 bg-emerald-50 text-emerald-700 font-medium"
          >
            <ShieldCheck className="mr-1 size-3.5" />
            Granted
          </Badge>
        );
      case "withdrawn":
        return (
          <Badge
            variant="outline"
            className="border-red-400 bg-red-50 text-red-700 font-medium"
          >
            <ShieldAlert className="mr-1 size-3.5" />
            Withdrawn
          </Badge>
        );
      case "refused":
        return (
          <Badge
            variant="outline"
            className="border-slate-400 bg-slate-50 text-slate-700 font-medium"
          >
            <XCircle className="mr-1 size-3.5" />
            Refused
          </Badge>
        );
      case "pending":
      default:
        return (
          <Badge
            variant="outline"
            className="border-amber-400 bg-amber-50 text-amber-700 font-medium"
          >
            <AlertTriangle className="mr-1 size-3.5" />
            Pending
          </Badge>
        );
    }
  };

  return (
    <>
      <SheetHeader className="gap-1.5 px-4 pt-4 pb-4 sm:px-5">
        {/* Right padding keeps long names clear of the sheet's close button */}
        <SheetTitle className="flex items-start gap-2 pr-9 leading-snug">
          <User className="mt-0.5 size-5 shrink-0 text-sky-600" />
          <span className="min-w-0 wrap-anywhere">{profile.display_name}</span>
        </SheetTitle>
        <SheetDescription className="font-mono text-xs wrap-anywhere">
          ID: {profile.person_id}
        </SheetDescription>
        <div className="flex flex-wrap items-center gap-2 pt-1.5">
          {!isEditing ? (
            <>
              <Button
                variant="outline"
                size="sm"
                onClick={handleStartEdit}
                disabled={!details || saving}
                className="h-8 gap-1.5 text-xs border-sky-200 text-sky-800 hover:bg-sky-50"
              >
                <Edit2 className="size-3.5" />
                {t("editProfile")}
              </Button>
              <Button
                variant="outline"
                size="sm"
                onClick={() => onRequestReplaceFace(profile)}
                disabled={profile.consent_status !== "granted" || profile.status !== "active"}
                title={profile.consent_status !== "granted" ? t("grantConsentFirst") : t("replaceFaceHint")}
                className="h-8 gap-1.5 text-xs border-sky-200 text-sky-800 hover:bg-sky-50"
              >
                <ScanFace className="size-3.5" />
                {t("replaceFace")}
              </Button>
            </>
          ) : (
            <>
              <Button
                size="sm"
                onClick={handleSave}
                disabled={saving}
                className="h-8 gap-1.5 text-xs bg-sky-600 hover:bg-sky-700 text-white"
              >
                {saving ? (
                  <Loader2 className="size-3.5 animate-spin" />
                ) : (
                  <Save className="size-3.5" />
                )}
                {t("save")}
              </Button>
              <Button
                variant="outline"
                size="sm"
                onClick={handleCancelEdit}
                disabled={saving}
                className="h-8 gap-1.5 text-xs"
              >
                <X className="size-3.5" />
                {t("cancel")}
              </Button>
            </>
          )}
        </div>
      </SheetHeader>

      {error && (
        <div className="mx-4 mb-4 rounded-md border border-red-200 bg-red-50 p-2.5 text-xs text-red-600 wrap-anywhere sm:mx-5">
          {error}
        </div>
      )}

      {saved && !error && (
        <div role="status" className="mx-4 mb-4 rounded-md border border-emerald-200 bg-emerald-50 p-2.5 text-xs text-emerald-700 sm:mx-5">
          {t("profileSaved")}
        </div>
      )}

      <div className="space-y-5 px-4 pb-8 text-sm sm:px-5">
        {/* Status Badges */}
        <div className="flex flex-wrap items-center gap-2">
          <Badge
            variant="outline"
            className={
              profile.status === "active"
                ? "border-emerald-500 bg-emerald-50 text-emerald-700"
                : "border-slate-300 bg-slate-50 text-slate-600"
            }
          >
            <CheckCircle2 className="mr-1 size-3" />
            Status: {profile.status}
          </Badge>

          {getConsentBadge(profile.consent_status)}
        </div>

        <Separator />

        {/* Profile fields */}
        {isEditing && form ? (
          <div className="space-y-4">
            <div className="space-y-1.5">
              <Label htmlFor="edit-display_name" className="text-xs text-muted-foreground">
                {t("name")} *
              </Label>
              <Input
                id="edit-display_name"
                value={form.display_name}
                onChange={(e) => updateForm({ display_name: e.target.value })}
                className="h-9"
                required
              />
            </div>

            <div className="space-y-1.5">
              <Label htmlFor="edit-preferred_name" className="text-xs text-muted-foreground">
                {t("preferredName")}
              </Label>
              <Input
                id="edit-preferred_name"
                value={form.preferred_name}
                onChange={(e) => updateForm({ preferred_name: e.target.value })}
                className="h-9"
              />
            </div>

            <div className="space-y-1.5">
              <Label htmlFor="edit-robot_id" className="text-xs text-muted-foreground">
                {t("associatedRobot")}
              </Label>
              <select
                id="edit-robot_id"
                value={form.robot_id}
                onChange={(e) => updateForm({ robot_id: e.target.value })}
                className="h-9 w-full rounded-md border border-input bg-background px-3 text-sm outline-none focus:ring-2 focus:ring-ring"
              >
                <option value="">{t("allRobots")}</option>
                {form.robot_id && !robots.some((r) => r.id === form.robot_id) && (
                  <option value={form.robot_id}>{form.robot_id}</option>
                )}
                {robots.map((r) => (
                  <option key={r.id} value={r.id}>
                    {r.name} ({r.id})
                  </option>
                ))}
              </select>
            </div>

            {TEXT_FIELDS.map((field) => (
              <div key={field.key} className="space-y-1.5">
                <Label htmlFor={`edit-${field.key}`} className="text-xs text-muted-foreground">
                  {t(field.label)}
                </Label>
                <Input
                  id={`edit-${field.key}`}
                  value={form[field.key]}
                  maxLength={field.maxLength}
                  onChange={(e) => updateForm({ [field.key]: e.target.value })}
                  className="h-9"
                />
              </div>
            ))}

            <div className="space-y-1.5">
              <Label htmlFor="edit-profile_description" className="text-xs text-muted-foreground">
                {t("profileDescription")}
              </Label>
              <Textarea
                id="edit-profile_description"
                value={form.profile_description}
                maxLength={2000}
                onChange={(e) => updateForm({ profile_description: e.target.value })}
                rows={3}
              />
            </div>

            <div className="space-y-2">
              <div className="flex items-center justify-between gap-2">
                <Label className="text-xs text-muted-foreground">{t("qaPairs")}</Label>
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  onClick={() => updateForm({ qa_pairs: [...form.qa_pairs, { question: "", answer: "" }] })}
                  disabled={form.qa_pairs.length >= 20}
                  className="h-8 gap-1 text-xs"
                >
                  <Plus className="size-3.5" />
                  {t("addQa")}
                </Button>
              </div>
              {form.qa_pairs.map((qa, index) => (
                <div key={index} className="flex items-start gap-2 rounded-lg border bg-slate-50/50 p-2.5">
                  <div className="min-w-0 flex-1 space-y-2">
                    {(["question", "answer"] as const).map((part) => (
                      <Input
                        key={part}
                        aria-label={`${t(part)} ${index + 1}`}
                        placeholder={t(part)}
                        value={qa[part]}
                        onChange={(e) =>
                          updateForm({
                            qa_pairs: form.qa_pairs.map((item, i) =>
                              i === index ? { ...item, [part]: e.target.value } : item
                            ),
                          })
                        }
                        className="h-8 text-xs"
                      />
                    ))}
                  </div>
                  <Button
                    type="button"
                    variant="ghost"
                    size="icon"
                    aria-label={`${t("delete")} ${index + 1}`}
                    onClick={() => updateForm({ qa_pairs: form.qa_pairs.filter((_, i) => i !== index) })}
                    className="size-8 shrink-0 text-red-500 hover:text-red-700"
                  >
                    <Trash2 className="size-4" />
                  </Button>
                </div>
              ))}
            </div>
          </div>
        ) : (
          <dl className="space-y-3">
            {[
              [t("name"), profile.display_name],
              [t("preferredName"), profile.preferred_name],
              [
                t("associatedRobot"),
                profile.robot_id
                  ? (robots.find((r) => r.id === profile.robot_id)?.name ?? profile.robot_id)
                  : t("allRobots"),
              ],
              ...(details
                ? [
                    ...TEXT_FIELDS.map((field) => [t(field.label), details[field.key]]),
                    [t("profileDescription"), details.profile_description],
                    [
                      t("qaPairs"),
                      details.qa_pairs.map((qa) => `${qa.question} — ${qa.answer}`).join("\n"),
                    ],
                  ]
                : []),
            ].map(([label, value]) => (
              <div key={label} className="space-y-1">
                <dt className="text-xs text-muted-foreground">{label}</dt>
                <dd className="whitespace-pre-line text-slate-800 wrap-anywhere">{value || "—"}</dd>
              </div>
            ))}
          </dl>
        )}

        <Separator />

        {/* Dedicated Consent Management Section */}
        <div className="rounded-xl border border-sky-100 bg-gradient-to-b from-sky-50/50 to-white p-4 space-y-3.5 shadow-sm">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2 text-sky-950 font-bold text-sm">
              <Shield className="size-4 text-sky-600" />
              <span>Consent Management</span>
            </div>
            {getConsentBadge(profile.consent_status)}
          </div>

          <p className="text-xs text-slate-600 leading-relaxed">
            {profile.consent_status === "granted" &&
              "Explicit consent is recorded. This person is authorized for biometric identification and camera face-recognition on assigned robots."}
            {profile.consent_status === "pending" &&
              "Consent is currently pending. Biometric enrollment and active facial identification cannot be initiated until explicit consent is granted."}
            {profile.consent_status === "withdrawn" &&
              "Consent was withdrawn. Biometric recognition is strictly deactivated and camera enrollment is blocked."}
            {profile.consent_status === "refused" &&
              "Subject refused biometric processing. Biometric operations and identification are blocked."}
          </p>

          {profile.consent_timestamp && (
            <div className="text-[11px] text-slate-500 font-mono">
              Recorded at: {profile.consent_timestamp}
            </div>
          )}

          {/* Consent Control Buttons */}
          <div className="flex flex-wrap gap-2 pt-1">
            {profile.consent_status !== "granted" ? (
              <Button
                size="sm"
                onClick={() => {
                  setConsentNotes("");
                  setGrantDialogOpen(true);
                }}
                className="h-8 gap-1.5 bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-semibold shadow-sm"
              >
                <ShieldCheck className="size-3.5" />
                Grant Consent
              </Button>
            ) : (
              <Button
                variant="outline"
                size="sm"
                onClick={() => {
                  setConsentNotes("");
                  setWithdrawDialogOpen(true);
                }}
                className="h-8 gap-1.5 border-red-300 text-red-700 hover:bg-red-50 text-xs font-semibold"
              >
                <ShieldAlert className="size-3.5" />
                Withdraw Consent
              </Button>
            )}

            {profile.consent_status !== "refused" && profile.consent_status !== "withdrawn" && (
              <Button
                variant="ghost"
                size="sm"
                onClick={() => {
                  setConsentNotes("");
                  setRefuseDialogOpen(true);
                }}
                className="h-8 text-xs text-slate-600 hover:bg-slate-100"
              >
                Record Refusal
              </Button>
            )}
          </div>

          {/* Immutable Audit Trail Section */}
          <div className="pt-2 border-t border-sky-100/70">
            <button
              type="button"
              onClick={() => setShowHistory((prev) => !prev)}
              className="flex items-center justify-between w-full text-xs font-semibold text-sky-900 hover:text-sky-700 py-1"
            >
              <div className="flex items-center gap-1.5">
                <History className="size-3.5 text-sky-600" />
                <span>Consent Audit History</span>
                <span className="rounded-full bg-sky-100 px-1.5 py-0.2 text-[10px] text-sky-800">
                  {auditHistory.length}
                </span>
              </div>
              {showHistory ? (
                <ChevronUp className="size-3.5" />
              ) : (
                <ChevronDown className="size-3.5" />
              )}
            </button>

            {showHistory && (
              <div className="mt-2.5 space-y-2 max-h-48 overflow-y-auto pr-1">
                {auditLoading ? (
                  <div className="py-3 text-center text-xs text-slate-500">
                    <Loader2 className="inline size-3.5 animate-spin mr-1 text-sky-600" />
                    Loading audit trail...
                  </div>
                ) : auditHistory.length === 0 ? (
                  <p className="text-xs text-slate-500 italic py-1">
                    No consent transitions recorded in audit log.
                  </p>
                ) : (
                  auditHistory.map((entry) => (
                    <div
                      key={entry.audit_id}
                      className="rounded-lg border border-slate-200/80 bg-white p-2 text-xs space-y-1 shadow-2xs"
                    >
                      <div className="flex flex-wrap items-center justify-between gap-x-2 text-[11px] text-slate-500 wrap-anywhere">
                        <span className="font-mono">
                          {entry.timestamp.replace("T", " ").split(".")[0]}
                        </span>
                        <span className="font-medium text-slate-700">
                          by: {entry.changed_by_name || entry.changed_by_uid}
                        </span>
                      </div>
                      <div className="flex items-center gap-1.5 font-semibold text-slate-800">
                        <span className="capitalize">{entry.previous_status}</span>
                        <span className="text-slate-400">→</span>
                        <span className="capitalize font-bold text-sky-800">
                          {entry.new_status}
                        </span>
                      </div>
                      {entry.notes && (
                        <p className="text-[11px] text-slate-600 italic bg-slate-50 rounded px-1.5 py-0.5 wrap-anywhere">
                          &ldquo;{entry.notes}&rdquo;
                        </p>
                      )}
                    </div>
                  ))
                )}
              </div>
            )}
          </div>
        </div>

        <Separator />

        {/* Timestamps */}
        <div className="space-y-2 rounded-lg bg-slate-50 p-3 text-xs text-slate-600">
          <div className="flex items-center gap-2">
            <Calendar className="size-3.5 text-muted-foreground" />
            <span>Created: {profile.created_at || "—"}</span>
          </div>
          <div className="flex items-center gap-2">
            <Clock className="size-3.5 text-muted-foreground" />
            <span>Updated: {profile.updated_at || "—"}</span>
          </div>
        </div>
      </div>

      {/* Confirmation Dialog: Withdraw Consent */}
      <AlertDialog open={withdrawDialogOpen} onOpenChange={setWithdrawDialogOpen}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle className="flex items-center gap-2 text-red-600">
              <ShieldAlert className="size-5" />
              Withdraw Biometric Consent
            </AlertDialogTitle>
            <AlertDialogDescription className="text-slate-600 space-y-2">
              <span className="block font-medium text-slate-800">
                Are you sure you want to withdraw consent for {profile.display_name}?
              </span>
              <span className="block text-xs">
                Withdrawing consent disables facial identification and biometric enrollment for this person on all assigned robots. An immutable record of this withdrawal will be saved to the audit log.
              </span>
            </AlertDialogDescription>
          </AlertDialogHeader>
          <div className="py-2 space-y-1.5">
            <Label className="text-xs font-semibold text-slate-700">
              Reason / Notes (optional)
            </Label>
            <Textarea
              placeholder="e.g. Subject requested withdrawal via email"
              value={consentNotes}
              onChange={(e) => setConsentNotes(e.target.value)}
              className="text-xs min-h-[60px]"
            />
          </div>
          <AlertDialogFooter>
            <AlertDialogCancel disabled={consentActionLoading}>
              Cancel
            </AlertDialogCancel>
            <AlertDialogAction
              onClick={(e) => {
                e.preventDefault();
                void executeConsentChange("withdrawn");
              }}
              disabled={consentActionLoading}
              className="bg-red-600 hover:bg-red-700 text-white font-semibold"
            >
              {consentActionLoading ? (
                <Loader2 className="size-3.5 animate-spin mr-1" />
              ) : (
                <ShieldAlert className="size-3.5 mr-1" />
              )}
              Withdraw Consent
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>

      {/* Dialog: Grant Explicit Consent */}
      <Dialog open={grantDialogOpen} onOpenChange={setGrantDialogOpen}>
        <DialogContent className="sm:max-w-md">
          <DialogHeader>
            <DialogTitle className="flex items-center gap-2 text-emerald-700">
              <ShieldCheck className="size-5" />
              Record Granted Consent
            </DialogTitle>
            <DialogDescription className="text-xs text-slate-600">
              Confirm that {profile.display_name} has provided explicit agreement for biometric capture, facial feature storage, and recognition.
            </DialogDescription>
          </DialogHeader>
          <div className="py-2 space-y-1.5">
            <Label className="text-xs font-semibold text-slate-700">
              Consent Agreement Notes / Documentation (optional)
            </Label>
            <Textarea
              placeholder="e.g. Signed written form ref #2026-A12, verified in person"
              value={consentNotes}
              onChange={(e) => setConsentNotes(e.target.value)}
              className="text-xs min-h-[70px]"
            />
          </div>
          <DialogFooter>
            <Button
              variant="outline"
              size="sm"
              onClick={() => setGrantDialogOpen(false)}
              disabled={consentActionLoading}
              className="text-xs"
            >
              Cancel
            </Button>
            <Button
              size="sm"
              onClick={() => void executeConsentChange("granted")}
              disabled={consentActionLoading}
              className="bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-semibold"
            >
              {consentActionLoading ? (
                <Loader2 className="size-3.5 animate-spin mr-1" />
              ) : (
                <ShieldCheck className="size-3.5 mr-1" />
              )}
              Record Granted Consent
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      {/* Dialog: Record Refusal */}
      <Dialog open={refuseDialogOpen} onOpenChange={setRefuseDialogOpen}>
        <DialogContent className="sm:max-w-md">
          <DialogHeader>
            <DialogTitle className="flex items-center gap-2 text-slate-800">
              <XCircle className="size-5 text-slate-600" />
              Record Refused Consent
            </DialogTitle>
            <DialogDescription className="text-xs text-slate-600">
              Record that {profile.display_name} has explicitly declined consent for biometric feature extraction.
            </DialogDescription>
          </DialogHeader>
          <div className="py-2 space-y-1.5">
            <Label className="text-xs font-semibold text-slate-700">
              Notes (optional)
            </Label>
            <Textarea
              placeholder="e.g. Declined biometric enrollment during onboarding"
              value={consentNotes}
              onChange={(e) => setConsentNotes(e.target.value)}
              className="text-xs min-h-[60px]"
            />
          </div>
          <DialogFooter>
            <Button
              variant="outline"
              size="sm"
              onClick={() => setRefuseDialogOpen(false)}
              disabled={consentActionLoading}
              className="text-xs"
            >
              Cancel
            </Button>
            <Button
              size="sm"
              onClick={() => void executeConsentChange("refused")}
              disabled={consentActionLoading}
              className="bg-slate-700 hover:bg-slate-800 text-white text-xs font-semibold"
            >
              {consentActionLoading ? (
                <Loader2 className="size-3.5 animate-spin mr-1" />
              ) : null}
              Record Refusal
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  );
}

export function PersonDetailSheet({
  person,
  open,
  onOpenChange,
  onUpdate,
  onUpdateConsent,
  onGetConsentHistory,
  onGetDetails,
  onRequestReplaceFace,
  robots = [],
}: PersonDetailSheetProps) {
  if (!person) return null;

  return (
    <Sheet open={open} onOpenChange={onOpenChange}>
      {/* The side-specific variants are needed to override the sheet's default 3/4 width */}
      <SheetContent className="gap-0 overflow-y-auto data-[side=right]:w-full data-[side=right]:sm:max-w-md">
        <PersonDetailContent
          key={person.person_id}
          person={person}
          onUpdate={onUpdate}
          onUpdateConsent={onUpdateConsent}
          onGetConsentHistory={onGetConsentHistory}
          onGetDetails={onGetDetails}
          onRequestReplaceFace={onRequestReplaceFace}
          robots={robots}
        />
      </SheetContent>
    </Sheet>
  );
}
