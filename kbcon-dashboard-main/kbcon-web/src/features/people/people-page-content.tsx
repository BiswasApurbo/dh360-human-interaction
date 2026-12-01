"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { useTranslations } from "next-intl";
import { motion } from "motion/react";
import { Plus, RefreshCw, AlertCircle, ShieldAlert, Bot, Loader2 } from "lucide-react";
import { Button } from "@/components/ui/button";
import { useRole } from "@/features/auth/use-role";
import { useRobots } from "@/features/robots/use-robots";
import { usePeople } from "./use-people";
import { PeopleTable } from "./people-table";
import { CreatePersonDialog } from "./create-person-dialog";
import { DeletePersonDialog } from "./delete-person-dialog";
import { ResetBiometricsDialog } from "./reset-biometrics-dialog";
import { PersonDetailSheet } from "./person-detail-sheet";
import { EnrollmentDialog } from "./enrollment-dialog";
import { AuthorizationDialog } from "./authorization-dialog";
import type { CreatePersonInput, PersonProfile } from "./types";

export function PeoplePageContent() {
  const t = useTranslations("People");
  const { role, loading: roleLoading } = useRole();
  const { robots } = useRobots(role);
  const [selectedRobotFilter, setSelectedRobotFilter] = useState<string>("");

  const {
    people,
    loading,
    error,
    refresh,
    createPerson,
    abandonRegistration,
    getPersonDetails,
    updatePerson,
    updateConsent,
    getConsentHistory,
    resetBiometrics,
    deletePerson,
  } = usePeople(selectedRobotFilter || undefined);

  const [createOpen, setCreateOpen] = useState(false);
  const [selectedPerson, setSelectedPerson] = useState<PersonProfile | null>(null);
  const [sheetOpen, setSheetOpen] = useState(false);
  const [personToReset, setPersonToReset] = useState<PersonProfile | null>(null);
  const [resetOpen, setResetOpen] = useState(false);
  const [personToDelete, setPersonToDelete] = useState<PersonProfile | null>(null);
  const [deleteOpen, setDeleteOpen] = useState(false);
  const [personToEnroll, setPersonToEnroll] = useState<PersonProfile | null>(null);
  const [enrollOpen, setEnrollOpen] = useState(false);
  const [authOpen, setAuthOpen] = useState(false);
  const [registrationNotice, setRegistrationNotice] = useState<string | null>(null);
  const [registeringId, setRegisteringId] = useState<string | null>(null);
  const [createFormKey, setCreateFormKey] = useState(0);
  // The person whose registration still depends on face capture succeeding.
  const pendingRegistrationRef = useRef<string | null>(null);

  const abandonRef = useRef(abandonRegistration);
  useEffect(() => {
    abandonRef.current = abandonRegistration;
  }, [abandonRegistration]);

  // Leaving the page mid-capture discards the unfinished registration. The backend
  // refuses to remove a completed person and cleans up anything this request misses.
  useEffect(() => {
    const discard = () => {
      const personId = pendingRegistrationRef.current;
      if (personId) void abandonRef.current(personId).catch(() => {});
    };
    window.addEventListener("pagehide", discard);
    return () => {
      window.removeEventListener("pagehide", discard);
      discard();
    };
  }, []);

  const handleRegister = async (input: CreatePersonInput) => {
    const person = await createPerson(input);
    pendingRegistrationRef.current = person.person_id;
    setRegisteringId(person.person_id);
    setRegistrationNotice(null);
    setCreateOpen(false);
    setPersonToEnroll(person);
    setEnrollOpen(true);
  };

  const handleEnrollSuccess = useCallback(() => {
    if (pendingRegistrationRef.current) {
      pendingRegistrationRef.current = null;
      setCreateFormKey((key) => key + 1); // start the next registration with an empty form
    }
    void refresh();
  }, [refresh]);

  const handleEnrollOpenChange = (open: boolean) => {
    setEnrollOpen(open);
    if (open) return;
    const unfinishedId = pendingRegistrationRef.current;
    pendingRegistrationRef.current = null;
    setRegisteringId(null);
    if (!unfinishedId) return;
    void (async () => {
      try {
        if (await abandonRegistration(unfinishedId)) {
          setRegistrationNotice(t("registrationDiscarded"));
          setCreateOpen(true);
          return;
        }
        setCreateFormKey((key) => key + 1);
      } catch {
        setRegistrationNotice(t("registrationDiscardFailed"));
        setCreateOpen(true);
      }
      await refresh();
    })();
  };

  const handleSelectPerson = (person: PersonProfile) => {
    setSelectedPerson(person);
    setSheetOpen(true);
  };

  const handleRequestDeletePerson = (person: PersonProfile) => {
    setPersonToDelete(person);
    setDeleteOpen(true);
  };

  const handleRequestResetBiometrics = (person: PersonProfile) => {
    setPersonToReset(person);
    setResetOpen(true);
  };

  const handleRequestEnroll = (person: PersonProfile) => {
    setPersonToEnroll(person);
    setEnrollOpen(true);
  };

  if (roleLoading) {
    return (
      <div className="flex justify-center py-16">
        <Loader2 className="size-8 animate-spin text-sky-500" />
      </div>
    );
  }

  if (role === "superAdmin") {
    return (
      <div className="flex items-start gap-3 rounded-2xl bg-amber-50 p-6 text-sm text-amber-900 ring-1 ring-amber-200">
        <ShieldAlert className="size-6 shrink-0 text-amber-600 mt-0.5" />
        <div>
          <h3 className="font-bold text-base text-amber-950 mb-1">
            Access Restricted to Super Admin
          </h3>
          <p className="text-amber-800 leading-relaxed">
            Super Admins are restricted from accessing tenant-private People and biometric records. Company/tenant individuals and biometrics are managed exclusively by designated tenant Admins.
          </p>
        </div>
      </div>
    );
  }

  return (
    <div className="space-y-5">
      {/* Page Header */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-bold text-sky-900 sm:text-2xl">
            {t("title")}
          </h1>
          <p className="text-sm text-sky-800/80">{t("subtitle")}</p>
        </div>

        <div className="flex min-w-0 max-w-full flex-wrap items-center gap-2">
          {robots.length > 0 && (
            <div className="flex min-w-0 max-w-full items-center gap-1.5 rounded-xl border border-sky-300 bg-white px-2.5 py-1.5 text-xs text-sky-900 shadow-sm">
              <Bot className="size-3.5 shrink-0 text-sky-600" />
              <select
                value={selectedRobotFilter}
                onChange={(e) => setSelectedRobotFilter(e.target.value)}
                className="min-w-0 max-w-full flex-1 truncate bg-transparent font-medium outline-none cursor-pointer"
              >
                <option value="">All Assigned Robots</option>
                {robots.map((r) => (
                  <option key={r.id} value={r.id}>
                    {r.name} ({r.id})
                  </option>
                ))}
              </select>
            </div>
          )}

          <motion.button
            type="button"
            onClick={() => refresh()}
            disabled={loading}
            whileHover={{ scale: 1.04 }}
            whileTap={{ scale: 0.96 }}
            className="flex h-10 items-center gap-2 rounded-xl border border-sky-300 bg-white px-3.5 text-sm font-semibold text-sky-800 shadow-sm hover:bg-sky-50 disabled:opacity-60"
          >
            <RefreshCw
              className={`size-4 ${loading ? "animate-spin text-sky-500" : "text-sky-600"}`}
            />
            {t("refresh")}
          </motion.button>

          <motion.button
            type="button"
            onClick={() => setCreateOpen(true)}
            whileHover={{ scale: 1.04 }}
            whileTap={{ scale: 0.96 }}
            className="flex h-10 items-center gap-2 rounded-xl bg-gradient-to-r from-sky-500 to-sky-600 px-4 text-sm font-semibold text-white shadow-md shadow-sky-300/60"
          >
            <Plus className="size-4" />
            {t("registerPerson")}
          </motion.button>
        </div>
      </div>

      {/* Error Alert if any */}
      {error && (
        <div className="rounded-xl border border-red-200 bg-red-50/80 p-4 text-sm text-red-700 flex items-start gap-3">
          <AlertCircle className="size-5 shrink-0 text-red-500 mt-0.5" />
          <div className="flex-1">
            <p className="font-semibold">Connection Notice</p>
            <p className="text-xs text-red-600 mt-0.5">{error}</p>
          </div>
          <Button
            variant="outline"
            size="sm"
            onClick={refresh}
            className="h-7 text-xs bg-white"
          >
            Retry
          </Button>
        </div>
      )}

      {/* Main Table */}
      <PeopleTable
        people={people}
        loading={loading}
        onSelectPerson={handleSelectPerson}
        onRequestResetBiometrics={handleRequestResetBiometrics}
        onRequestDeletePerson={handleRequestDeletePerson}
        onRequestEnroll={handleRequestEnroll}
        onOpenAuthorization={() => setAuthOpen(true)}
        onRequestRegister={() => setCreateOpen(true)}
      />

      {/* Dialogs & Sheets */}
      <CreatePersonDialog
        key={createFormKey}
        open={createOpen}
        onOpenChange={(open) => {
          if (!open) setRegistrationNotice(null);
          setCreateOpen(open);
        }}
        onSubmit={handleRegister}
        notice={registrationNotice}
        robots={robots}
      />

      <PersonDetailSheet
        person={selectedPerson}
        open={sheetOpen}
        onOpenChange={setSheetOpen}
        onUpdate={async (personId, data) => {
          const updated = await updatePerson(personId, data);
          // Refresh so a changed robot is reflected in a filtered list.
          void refresh();
          return updated;
        }}
        onGetDetails={getPersonDetails}
        onRequestReplaceFace={(person) => {
          // The capture window replaces the profile panel, which would block its clicks.
          setSheetOpen(false);
          handleRequestEnroll(person);
        }}
        robots={robots}
        onUpdateConsent={updateConsent}
        onGetConsentHistory={getConsentHistory}
      />

      <ResetBiometricsDialog
        person={personToReset}
        open={resetOpen}
        onOpenChange={setResetOpen}
        onConfirm={resetBiometrics}
      />

      <DeletePersonDialog
        person={personToDelete}
        open={deleteOpen}
        onOpenChange={setDeleteOpen}
        onConfirm={async (personId) => {
          await deletePerson(personId);
          await refresh();
        }}
      />

      <EnrollmentDialog
        person={personToEnroll}
        open={enrollOpen}
        onOpenChange={handleEnrollOpenChange}
        onSuccess={handleEnrollSuccess}
        note={registeringId && personToEnroll?.person_id === registeringId ? t("registrationPending") : undefined}
      />

      <AuthorizationDialog
        open={authOpen}
        onOpenChange={setAuthOpen}
      />
    </div>
  );
}
