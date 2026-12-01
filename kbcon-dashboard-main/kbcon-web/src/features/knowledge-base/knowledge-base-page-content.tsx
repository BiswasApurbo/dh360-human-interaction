"use client";

import { useEffect, useMemo, useState } from "react";
import { motion, AnimatePresence } from "motion/react";
import {
  GraduationCap,
  Hospital,
  Building2,
  BookOpen,
  MapPin,
  CheckCircle2,
  AlertCircle,
  Plus,
  RefreshCw,
  Search,
  Pencil,
  Trash2,
  X,
  Radio,
  Sliders,
  Sparkles,
} from "lucide-react";
import { useAuth } from "@/features/auth/use-auth";
import { useRole } from "@/features/auth/use-role";
import { auth } from "@/lib/firebase";
import { Link } from "@/i18n/navigation";
import { useRobots } from "@/features/robots/use-robots";
import {
  useKnowledgeModes,
  useModeItems,
  type KnowledgeMode,
  type ModeItem,
} from "./use-knowledge-modes";
import {
  findActiveMode,
  getModeCardState,
  isModeCompatible,
  robotCategoryForMode,
} from "./mode-assignment";

type TabFilter = "all" | "university" | "hospital" | "custom";

export function KnowledgeBasePageContent() {
  const { user } = useAuth();
  const { role } = useRole();
  const { robots, loading: robotsLoading } = useRobots(role);

  const [targetRobotId, setTargetRobotId] = useState<string>("");
  const [activeTab, setActiveTab] = useState<TabFilter>("all");
  const [search, setSearch] = useState("");
  const [actionSuccess, setActionSuccess] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [activatingId, setActivatingId] = useState<string | null>(null);

  // Hook for Knowledge Modes
  const {
    modes,
    loading: modesLoading,
    refresh: refreshModes,
    createMode,
    updateMode,
    deleteMode,
  } = useKnowledgeModes();

  // Selected mode for managing Q&A documents
  const [selectedModeForItems, setSelectedModeForItems] = useState<KnowledgeMode | null>(null);

  // Custom Mode Form (Create or Edit)
  const [editingMode, setEditingMode] = useState<KnowledgeMode | "new" | null>(null);
  const [formName, setFormName] = useState("");
  const [formShortName, setFormShortName] = useState("");
  const [formCategory, setFormCategory] = useState<"university" | "hospital">("university");
  const [formDescription, setFormDescription] = useState("");
  const [formLocation, setFormLocation] = useState("");
  const [formStatus, setFormStatus] = useState<"active" | "inactive">("active");
  const [modeSubmitting, setModeSubmitting] = useState(false);

  // Delete mode confirmation
  const [deletingMode, setDeletingMode] = useState<KnowledgeMode | null>(null);

  // Filtered modes
  const filteredModes = useMemo(() => {
    return modes.filter((m) => {
      // Tab filter
      if (activeTab === "university" && m.category !== "university") return false;
      if (activeTab === "hospital" && m.category !== "hospital") return false;
      if (activeTab === "custom" && m.is_builtin) return false;

      // Search keyword filter
      if (search.trim()) {
        const q = search.trim().toLowerCase();
        const matchesName = m.name.toLowerCase().includes(q);
        const matchesShort = m.short_name.toLowerCase().includes(q);
        const matchesLoc = m.location.toLowerCase().includes(q);
        const matchesDesc = m.description.toLowerCase().includes(q);
        return matchesName || matchesShort || matchesLoc || matchesDesc;
      }
      return true;
    });
  }, [modes, activeTab, search]);

  // Synchronize targetRobotId with persisted localStorage preference
  useEffect(() => {
    if (robots.length === 0) return;
    const storageKey = user ? `kbcon_target_robot_${user.uid}` : "kbcon_target_robot";
    let savedId: string | null = null;
    try {
      savedId = localStorage.getItem(storageKey);
    } catch {
      // ignore
    }

    if (savedId && robots.some((r) => r.id === savedId)) {
      if (targetRobotId !== savedId) {
        setTargetRobotId(savedId);
      }
    } else if (!targetRobotId || !robots.some((r) => r.id === targetRobotId)) {
      setTargetRobotId(robots[0].id);
    }
  }, [robots, user, targetRobotId]);

  const handleSelectRobot = (id: string) => {
    setTargetRobotId(id);
    const storageKey = user ? `kbcon_target_robot_${user.uid}` : "kbcon_target_robot";
    try {
      localStorage.setItem(storageKey, id);
    } catch {
      // ignore
    }
  };

  // Select target robot or first assigned robot by default
  const selectedRobot = useMemo(() => {
    return robots.find((r) => r.id === targetRobotId) ?? robots[0] ?? null;
  }, [robots, targetRobotId]);

  // The active mode is always the selected robot's persisted assignment
  const activeMode = useMemo(() => findActiveMode(selectedRobot, modes), [selectedRobot, modes]);

  // Assign the mode to the selected robot. The robots subscription then moves the
  // Active Mode badge here and updates the Robots page.
  const handleActivate = async (mode: KnowledgeMode) => {
    if (!selectedRobot) return;
    setActivatingId(mode.mode_id);
    setActionError(null);
    setActionSuccess(null);
    try {
      const category = robotCategoryForMode(mode.category);
      const categoryChanged = !isModeCompatible(selectedRobot.category, mode.category);

      const token = await auth.currentUser?.getIdToken();
      const res = await fetch("/api/admin/robots", {
        method: "PATCH",
        headers: {
          "Content-Type": "application/json",
          Authorization: `Bearer ${token}`,
        },
        body: JSON.stringify({
          robotId: selectedRobot.id,
          knowledgeModeId: mode.mode_id,
          category,
        }),
      });

      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        throw new Error(data.message || data.error || "Failed to assign knowledge mode to robot.");
      }

      setActionSuccess(
        `Successfully activated "${mode.name}" (${mode.short_name}) for robot "${selectedRobot.name || selectedRobot.id}" (${selectedRobot.id}).` +
          (categoryChanged
            ? ` Robot category changed to ${category === "healthcare" ? "Healthcare" : "Institution"}.`
            : "")
      );
      setTimeout(() => setActionSuccess(null), 5000);
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "Failed to activate knowledge mode");
    } finally {
      setActivatingId(null);
    }
  };

  // Open Create Mode Modal
  const handleOpenCreateMode = () => {
    setEditingMode("new");
    setFormName("");
    setFormShortName("");
    setFormCategory("university");
    setFormDescription("");
    setFormLocation("");
    setFormStatus("active");
    setActionError(null);
  };

  // Open Edit Mode Modal
  const handleOpenEditMode = (mode: KnowledgeMode) => {
    setEditingMode(mode);
    setFormName(mode.name);
    setFormShortName(mode.short_name);
    setFormCategory(mode.category);
    setFormDescription(mode.description);
    setFormLocation(mode.location);
    setFormStatus(mode.status);
    setActionError(null);
  };

  // Save Mode
  const handleSaveMode = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!formName.trim() || !formShortName.trim()) {
      setActionError("Institution Name and Short Code are required.");
      return;
    }
    setModeSubmitting(true);
    setActionError(null);
    try {
      if (editingMode === "new") {
        await createMode({
          name: formName.trim(),
          short_name: formShortName.trim(),
          category: formCategory,
          description: formDescription.trim(),
          location: formLocation.trim(),
          status: formStatus,
        });
        setActionSuccess(`Created custom institution mode "${formName.trim()}".`);
      } else if (editingMode) {
        await updateMode(editingMode.mode_id, {
          name: formName.trim(),
          short_name: formShortName.trim(),
          category: formCategory,
          description: formDescription.trim(),
          location: formLocation.trim(),
          status: formStatus,
        });
        setActionSuccess(`Updated institution mode "${formName.trim()}".`);
      }
      setEditingMode(null);
      setTimeout(() => setActionSuccess(null), 4000);
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "Failed to save mode");
    } finally {
      setModeSubmitting(false);
    }
  };

  // Delete Mode
  const handleDeleteMode = async () => {
    if (!deletingMode) return;
    setActionError(null);
    try {
      await deleteMode(deletingMode.mode_id);
      setActionSuccess(`Deleted custom mode "${deletingMode.name}".`);
      setDeletingMode(null);
      setTimeout(() => setActionSuccess(null), 4000);
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "Failed to delete mode");
    }
  };

  if (role === "superAdmin") {
    return (
      <div className="flex flex-col items-center justify-center py-20 px-4">
        <div className="max-w-md w-full rounded-2xl border border-rose-200 bg-rose-50 p-6 text-center space-y-4 shadow-sm">
          <div className="mx-auto flex size-12 items-center justify-center rounded-full bg-rose-100 text-rose-600">
            <AlertCircle className="size-6" />
          </div>
          <h2 className="text-lg font-bold text-rose-900">Access Restricted</h2>
          <p className="text-sm text-rose-700 leading-relaxed">
            Superadmin accounts do not have access to the Knowledge Base.
            Knowledge Base management and institution mode assignments are managed exclusively by Admins and their assigned robots.
          </p>
          <div className="pt-2">
            <Link
              href="/dashboard"
              className="inline-flex h-9 items-center justify-center rounded-xl bg-rose-600 px-4 text-xs font-semibold text-white shadow-sm hover:bg-rose-700 transition-colors"
            >
              Return to Dashboard
            </Link>
          </div>
        </div>
      </div>
    );
  }

  return (
    <div className="space-y-6">
      {/* Top Page Header */}
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <div className="flex items-center gap-2.5">
            <h1 className="text-2xl font-bold tracking-tight text-sky-950 sm:text-3xl">
              Institution Knowledge Modes
            </h1>
            <span className="inline-flex items-center gap-1 rounded-xl bg-sky-100 px-3 py-1 text-xs font-extrabold text-sky-800 ring-1 ring-sky-300">
              <Sparkles className="size-3.5 text-sky-600" />
              Mode-Aware AI
            </span>
          </div>
          <p className="mt-1 text-sm text-sky-800/80">
            Select and manage researched knowledge bases for universities and hospitals. The active mode configures robot persona, context retrieval, and institution advocacy.
          </p>
        </div>

        {/* Global Action Buttons */}
        <div className="flex flex-wrap items-center gap-2.5">
          <button
            type="button"
            onClick={() => refreshModes()}
            disabled={modesLoading}
            className="flex h-10 items-center gap-2 rounded-xl border border-sky-300 bg-white px-3.5 text-xs sm:text-sm font-semibold text-sky-800 shadow-sm transition hover:bg-sky-50 disabled:opacity-60"
            title="Refresh Knowledge Modes"
          >
            <RefreshCw className={`size-4 ${modesLoading ? "animate-spin text-sky-500" : "text-sky-600"}`} />
            Refresh
          </button>

          {role === "admin" && (
            <button
              type="button"
              onClick={handleOpenCreateMode}
              className="flex h-10 items-center gap-2 rounded-xl bg-gradient-to-r from-sky-500 to-sky-600 px-4 text-xs sm:text-sm font-semibold text-white shadow-md shadow-sky-300/60 transition hover:from-sky-600 hover:to-sky-700"
            >
              <Plus className="size-4" />
              New Custom Mode
            </button>
          )}
        </div>
      </div>

      {/* Target Assigned Robot Selector or Empty State for Admin */}
      {!robotsLoading && robots.length === 0 ? (
        <div className="flex items-center gap-3 rounded-2xl border border-amber-200 bg-amber-50/90 p-4 shadow-sm">
          <div className="flex size-10 items-center justify-center rounded-xl bg-amber-100 text-amber-700">
            <AlertCircle className="size-5" />
          </div>
          <div>
            <div className="flex items-center gap-2">
              <span className="text-xs font-bold uppercase tracking-wider text-amber-900">
                No Robots Assigned
              </span>
            </div>
            <p className="text-xs text-amber-800">
              You currently have no robots assigned to your admin account. Please contact a Superadmin to assign a robot before configuring knowledge modes.
            </p>
          </div>
        </div>
      ) : robots.length > 0 ? (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-sky-200 bg-white/90 p-4 shadow-sm backdrop-blur-md">
          <div className="flex items-center gap-3">
            <div className="flex size-10 items-center justify-center rounded-xl bg-sky-100 text-sky-700">
              <Radio className="size-5" />
            </div>
            <div>
              <div className="flex items-center gap-2">
                <span className="text-xs font-bold uppercase tracking-wider text-sky-800">
                  Target Assigned Robot
                </span>
                {selectedRobot && (
                  <span
                    className={`rounded-full px-2 py-0.5 text-[10px] font-bold uppercase border ${
                      selectedRobot.category === "institution"
                        ? "bg-blue-50 text-blue-700 border-blue-200"
                        : "bg-emerald-50 text-emerald-700 border-emerald-200"
                    }`}
                  >
                    {selectedRobot.category}
                  </span>
                )}
              </div>
              <p className="text-xs text-slate-500">
                Activating an institution mode will assign it directly to your selected robot.
              </p>
            </div>
          </div>
          <div className="flex w-full min-w-0 items-center gap-2 sm:w-auto sm:max-w-full">
            <select
              value={selectedRobot?.id ?? ""}
              onChange={(e) => handleSelectRobot(e.target.value)}
              className="h-9 w-full min-w-0 truncate rounded-xl border border-sky-200 bg-white px-3 text-xs font-semibold text-sky-950 outline-none focus-visible:ring-2 focus-visible:ring-sky-400 cursor-pointer sm:w-auto sm:max-w-full"
            >
              {robots.map((r) => (
                <option key={r.id} value={r.id}>
                  {r.name ? `${r.name} (${r.id})` : r.id} — {r.category === "institution" ? "Institution" : "Healthcare"}
                </option>
              ))}
            </select>
          </div>
        </div>
      ) : null}

      {/* Global Alerts / Toasts */}
      {actionSuccess && (
        <motion.div
          initial={{ opacity: 0, y: -10 }}
          animate={{ opacity: 1, y: 0 }}
          className="flex items-center gap-2.5 rounded-2xl bg-emerald-50 px-4 py-3 text-sm font-semibold text-emerald-900 ring-1 ring-emerald-300 shadow-sm"
        >
          <CheckCircle2 className="size-4 shrink-0 text-emerald-600" />
          <span>{actionSuccess}</span>
        </motion.div>
      )}
      {actionError && (
        <motion.div
          initial={{ opacity: 0, y: -10 }}
          animate={{ opacity: 1, y: 0 }}
          className="flex items-center gap-2.5 rounded-2xl bg-red-50 px-4 py-3 text-sm font-semibold text-red-900 ring-1 ring-red-300 shadow-sm"
        >
          <AlertCircle className="size-4 shrink-0 text-red-600" />
          <span>{actionError}</span>
        </motion.div>
      )}

      {/* Active Mode Highlight Banner */}
      {activeMode && (
        <motion.div
          initial={{ opacity: 0, scale: 0.98 }}
          animate={{ opacity: 1, scale: 1 }}
          className="relative overflow-hidden rounded-2xl border-2 border-emerald-500/40 bg-gradient-to-br from-emerald-50/90 via-white to-sky-50/70 p-5 shadow-md shadow-emerald-900/5 backdrop-blur-md"
        >
          <div className="flex flex-wrap items-center justify-between gap-4">
            <div className="flex items-start gap-4">
              <div className="flex size-14 shrink-0 items-center justify-center rounded-2xl bg-gradient-to-br from-emerald-500 to-teal-600 text-white shadow-md shadow-emerald-500/30">
                {activeMode.category === "university" ? (
                  <GraduationCap className="size-7" />
                ) : (
                  <Hospital className="size-7" />
                )}
              </div>
              <div>
                <div className="flex flex-wrap items-center gap-2.5">
                  <span className="flex items-center gap-1.5 rounded-full bg-emerald-100 px-3 py-0.5 text-xs font-bold text-emerald-800 ring-1 ring-emerald-300">
                    <span className="size-2 rounded-full bg-emerald-500 animate-pulse" />
                    Active Robot Operating Mode
                  </span>
                  <span className="rounded-lg bg-sky-100 px-2.5 py-0.5 text-xs font-bold text-sky-800">
                    {activeMode.short_name}
                  </span>
                </div>
                <h2 className="mt-1 text-xl font-bold text-slate-900 sm:text-2xl">
                  {activeMode.name}
                </h2>
                <div className="mt-1 flex flex-wrap items-center gap-4 text-xs font-medium text-slate-600">
                  <span className="flex items-center gap-1 text-slate-700">
                    <MapPin className="size-3.5 text-slate-400" />
                    {activeMode.location}
                  </span>
                  <span className="flex items-center gap-1 text-slate-700">
                    <BookOpen className="size-3.5 text-slate-400" />
                    {activeMode.item_count} Researched Documents
                  </span>
                </div>
              </div>
            </div>

            <div className="flex items-center gap-2.5">
              <button
                type="button"
                onClick={() => setSelectedModeForItems(activeMode)}
                className="flex items-center gap-2 rounded-xl bg-white px-4 py-2 text-xs sm:text-sm font-semibold text-emerald-800 ring-1 ring-emerald-300 shadow-sm transition hover:bg-emerald-50"
              >
                <BookOpen className="size-4 text-emerald-600" />
                Manage Documents
              </button>
            </div>
          </div>
        </motion.div>
      )}

      {selectedRobot && !activeMode && !modesLoading && (
        <div className="flex items-center gap-3 rounded-2xl border-2 border-dashed border-amber-300 bg-amber-50/70 p-5">
          <AlertCircle className="size-6 shrink-0 text-amber-600" />
          <div>
            <h2 className="text-base font-bold text-amber-900">No Active Mode</h2>
            <p className="text-xs text-amber-800">
              Robot &quot;{selectedRobot.name || selectedRobot.id}&quot; ({selectedRobot.id}) has no institution knowledge
              mode. Activate a compatible mode below.
            </p>
          </div>
        </div>
      )}

      {/* Tabs & Search Toolbar */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-sky-200 bg-white/90 p-3 shadow-sm backdrop-blur-md">
        {/* Category Navigation Tabs */}
        <div className="flex flex-wrap items-center gap-1.5">
          <button
            type="button"
            onClick={() => setActiveTab("all")}
            className={`flex items-center gap-1.5 rounded-xl px-3.5 py-2 text-xs sm:text-sm font-semibold transition ${
              activeTab === "all"
                ? "bg-sky-600 text-white shadow-sm"
                : "text-slate-600 hover:bg-sky-50 hover:text-sky-900"
            }`}
          >
            <Building2 className="size-4" />
            All Institutions ({modes.length})
          </button>
          <button
            type="button"
            onClick={() => setActiveTab("university")}
            className={`flex items-center gap-1.5 rounded-xl px-3.5 py-2 text-xs sm:text-sm font-semibold transition ${
              activeTab === "university"
                ? "bg-indigo-600 text-white shadow-sm"
                : "text-slate-600 hover:bg-indigo-50 hover:text-indigo-900"
            }`}
          >
            <GraduationCap className="size-4" />
            Universities ({modes.filter((m) => m.category === "university").length})
          </button>
          <button
            type="button"
            onClick={() => setActiveTab("hospital")}
            className={`flex items-center gap-1.5 rounded-xl px-3.5 py-2 text-xs sm:text-sm font-semibold transition ${
              activeTab === "hospital"
                ? "bg-teal-600 text-white shadow-sm"
                : "text-slate-600 hover:bg-teal-50 hover:text-teal-900"
            }`}
          >
            <Hospital className="size-4" />
            Hospitals ({modes.filter((m) => m.category === "hospital").length})
          </button>
          <button
            type="button"
            onClick={() => setActiveTab("custom")}
            className={`flex items-center gap-1.5 rounded-xl px-3.5 py-2 text-xs sm:text-sm font-semibold transition ${
              activeTab === "custom"
                ? "bg-purple-600 text-white shadow-sm"
                : "text-slate-600 hover:bg-purple-50 hover:text-purple-900"
            }`}
          >
            <Sliders className="size-4" />
            Custom Modes ({modes.filter((m) => !m.is_builtin).length})
          </button>
        </div>

        {/* Search Bar */}
        <div className="relative min-w-[220px] flex-1 sm:max-w-xs">
          <Search className="absolute left-3 top-1/2 size-4 -translate-y-1/2 text-slate-400" />
          <input
            type="text"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Search institutions..."
            className="h-9 w-full rounded-xl border border-slate-200 bg-slate-50/50 pl-9 pr-3 text-xs sm:text-sm text-slate-900 outline-none transition focus:border-sky-400 focus:bg-white focus:ring-2 focus:ring-sky-200"
          />
          {search && (
            <button
              type="button"
              onClick={() => setSearch("")}
              className="absolute right-2.5 top-1/2 -translate-y-1/2 text-slate-400 hover:text-slate-600"
            >
              <X className="size-3.5" />
            </button>
          )}
        </div>
      </div>

      {/* Modes Grid */}
      {modesLoading ? (
        <div className="flex min-h-[260px] items-center justify-center rounded-2xl border border-sky-100 bg-white/70">
          <div className="flex items-center gap-2.5 text-sky-700">
            <RefreshCw className="size-5 animate-spin" />
            <span className="text-sm font-semibold">Loading knowledge modes...</span>
          </div>
        </div>
      ) : filteredModes.length === 0 ? (
        <div className="flex min-h-[220px] flex-col items-center justify-center rounded-2xl border border-dashed border-slate-200 bg-white/50 p-8 text-center">
          <Building2 className="size-10 text-slate-300" />
          <h3 className="mt-3 text-base font-bold text-slate-800">No institutions found</h3>
          <p className="mt-1 text-xs text-slate-500">
            {search ? "No institutions match your search query." : "No modes match the selected tab filter."}
          </p>
        </div>
      ) : (
        <div className="grid grid-cols-1 gap-5 md:grid-cols-2 lg:grid-cols-3">
          {filteredModes.map((mode) => {
            const cardState = getModeCardState(selectedRobot, mode, modes);
            const isActive = cardState === "active";
            const isActivating = activatingId === mode.mode_id;
            const isAssignedToAnyRobot = robots.some((r) => r.knowledgeModeId === mode.mode_id);

            return (
              <motion.div
                key={mode.mode_id}
                layout
                initial={{ opacity: 0, y: 15 }}
                animate={{ opacity: 1, y: 0 }}
                className={`relative flex flex-col justify-between overflow-hidden rounded-2xl border bg-white p-5 shadow-sm transition hover:shadow-md ${
                  isActive
                    ? "border-emerald-400 ring-2 ring-emerald-300/60"
                    : "border-slate-200/90 hover:border-sky-300"
                }`}
              >
                {/* Active Indicator Ribbon */}
                {isActive && (
                  <div className="absolute right-0 top-0 rounded-bl-xl bg-gradient-to-r from-emerald-500 to-teal-600 px-3 py-1 text-[11px] font-extrabold uppercase tracking-wider text-white shadow-sm">
                    Active Mode
                  </div>
                )}

                <div>
                  {/* Top Meta Header */}
                  {/* Extra top space keeps the "Active Mode" ribbon off the badges and title */}
                  <div className={`flex items-start gap-3 ${isActive ? "pt-4" : ""}`}>
                    <div
                      className={`flex size-12 shrink-0 items-center justify-center rounded-xl text-white shadow-sm ${
                        mode.category === "university"
                          ? "bg-gradient-to-br from-indigo-500 to-blue-600"
                          : "bg-gradient-to-br from-teal-500 to-emerald-600"
                      }`}
                    >
                      {mode.category === "university" ? (
                        <GraduationCap className="size-6" />
                      ) : (
                        <Hospital className="size-6" />
                      )}
                    </div>
                    <div className="min-w-0">
                      <div className="flex flex-wrap items-center gap-1.5">
                        <span
                          className={`rounded-md px-2 py-0.5 text-[10px] font-extrabold uppercase ${
                            mode.category === "university"
                              ? "bg-indigo-50 text-indigo-700 ring-1 ring-indigo-200"
                              : "bg-teal-50 text-teal-700 ring-1 ring-teal-200"
                          }`}
                        >
                          {mode.category}
                        </span>
                        <span className="rounded-md bg-slate-100 px-1.5 py-0.5 text-[10px] font-bold text-slate-700">
                          {mode.short_name}
                        </span>
                      </div>
                      <h3 className="mt-1 text-base leading-snug font-bold text-slate-900 wrap-break-word" title={mode.name}>
                        {mode.name}
                      </h3>
                    </div>
                  </div>

                  {/* Location & Details */}
                  <div className="mt-3.5 space-y-2 text-xs text-slate-600">
                    <p className="flex items-start gap-1.5 font-medium text-slate-700 wrap-break-word">
                      <MapPin className="mt-0.5 size-3.5 shrink-0 text-slate-400" />
                      {mode.location || "Location not recorded"}
                    </p>
                    <p className="line-clamp-2 text-slate-500 leading-relaxed text-[11px]">
                      {mode.description}
                    </p>
                  </div>

                  {/* Stats Bar */}
                  <div className="mt-4 flex items-center justify-between rounded-xl bg-slate-50/80 px-3 py-2 text-xs font-semibold text-slate-700 ring-1 ring-slate-200/60">
                    <span className="flex items-center gap-1.5">
                      <BookOpen className="size-3.5 text-sky-600" />
                      <span>{mode.item_count} Documents</span>
                    </span>
                    <span
                      className={`text-[11px] font-bold ${
                        mode.is_builtin ? "text-slate-500" : "text-purple-700"
                      }`}
                    >
                      {mode.is_builtin ? "Official System Profile" : "Custom Mode"}
                    </span>
                  </div>
                </div>

                {/* Card Action Buttons */}
                <div className="mt-5 flex items-center justify-between gap-2 border-t border-slate-100 pt-4">
                  <div className="flex items-center gap-1.5">
                    {/* View/Manage Documents Button */}
                    <button
                      type="button"
                      onClick={() => setSelectedModeForItems(mode)}
                      className="flex items-center gap-1 rounded-xl bg-slate-100 px-3 py-1.5 text-xs font-semibold text-slate-700 transition hover:bg-sky-50 hover:text-sky-800"
                    >
                      <BookOpen className="size-3.5" />
                      Documents
                    </button>

                    {/* Edit Custom Mode */}
                    {!mode.is_builtin && role === "admin" && (
                      <button
                        type="button"
                        onClick={() => handleOpenEditMode(mode)}
                        className="rounded-lg p-1.5 text-slate-400 transition hover:bg-slate-100 hover:text-slate-700"
                        title="Edit Custom Mode"
                      >
                        <Pencil className="size-3.5" />
                      </button>
                    )}

                    {/* Delete Custom Mode */}
                    {!mode.is_builtin && role === "admin" && !isAssignedToAnyRobot && (
                      <button
                        type="button"
                        onClick={() => setDeletingMode(mode)}
                        className="rounded-lg p-1.5 text-slate-400 transition hover:bg-red-50 hover:text-red-600"
                        title="Delete Custom Mode"
                      >
                        <Trash2 className="size-3.5" />
                      </button>
                    )}
                  </div>

                  {/* Activate / Assign Mode Button */}
                  <div>
                    {cardState === "active" ? (
                      <span className="flex items-center gap-1 text-xs font-bold text-emerald-700 bg-emerald-50 px-2.5 py-1 rounded-xl border border-emerald-200">
                        <CheckCircle2 className="size-3.5 text-emerald-600" />
                        Active Mode
                      </span>
                    ) : cardState === "no-robot" ? null : (
                      <button
                        type="button"
                        onClick={() => handleActivate(mode)}
                        disabled={activatingId !== null}
                        title={
                          cardState === "switch"
                            ? `Also changes this robot's category to ${
                                mode.category === "hospital" ? "Healthcare" : "Institution"
                              }`
                            : undefined
                        }
                        className="flex items-center gap-1.5 rounded-xl bg-gradient-to-r from-sky-500 to-sky-600 px-3.5 py-1.5 text-xs font-bold text-white shadow-sm transition hover:from-sky-600 hover:to-sky-700 disabled:opacity-60"
                      >
                        {isActivating ? (
                          <>
                            <RefreshCw className="size-3.5 animate-spin" />
                            Saving...
                          </>
                        ) : (
                          <>
                            <Radio className="size-3.5" />
                            {cardState === "change"
                              ? "Change Mode"
                              : cardState === "switch"
                                ? "Switch & Activate"
                                : "Activate Mode"}
                          </>
                        )}
                      </button>
                    )}
                  </div>
                </div>
              </motion.div>
            );
          })}
        </div>
      )}

      {/* Mode Q&A Documents Drawer / Modal */}
      <AnimatePresence>
        {selectedModeForItems && (
          <ModeDocumentsDrawer
            mode={selectedModeForItems}
            onClose={() => {
              setSelectedModeForItems(null);
              refreshModes();
            }}
          />
        )}
      </AnimatePresence>

      {/* Create / Edit Custom Mode Modal */}
      <AnimatePresence>
        {editingMode && (
          <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/60 p-4 backdrop-blur-sm">
            <motion.div
              initial={{ opacity: 0, scale: 0.95 }}
              animate={{ opacity: 1, scale: 1 }}
              exit={{ opacity: 0, scale: 0.95 }}
              className="max-h-full w-full max-w-lg overflow-y-auto rounded-2xl bg-white shadow-2xl ring-1 ring-slate-200"
            >
              <div className="flex items-center justify-between border-b border-slate-100 bg-sky-50/50 px-6 py-4">
                <div className="flex items-center gap-2">
                  <Building2 className="size-5 text-sky-600" />
                  <h3 className="text-lg font-bold text-slate-900">
                    {editingMode === "new" ? "Create Custom Knowledge Mode" : `Edit ${editingMode.name}`}
                  </h3>
                </div>
                <button
                  type="button"
                  onClick={() => setEditingMode(null)}
                  className="rounded-lg p-1 text-slate-400 hover:bg-slate-100 hover:text-slate-600"
                >
                  <X className="size-4" />
                </button>
              </div>

              <form onSubmit={handleSaveMode} className="p-6 space-y-4">
                {/* Name */}
                <div>
                  <label className="block text-xs font-bold uppercase tracking-wider text-slate-700">
                    Full Institution Name *
                  </label>
                  <input
                    type="text"
                    required
                    value={formName}
                    onChange={(e) => setFormName(e.target.value)}
                    placeholder="e.g. Bangladesh University of Engineering and Technology"
                    className="mt-1 h-10 w-full rounded-xl border border-slate-200 bg-slate-50 px-3 text-sm text-slate-900 outline-none transition focus:border-sky-400 focus:bg-white focus:ring-2 focus:ring-sky-200"
                  />
                </div>

                {/* Short Name & Category Grid */}
                <div className="grid grid-cols-2 gap-4">
                  <div>
                    <label className="block text-xs font-bold uppercase tracking-wider text-slate-700">
                      Short Code / Acronym *
                    </label>
                    <input
                      type="text"
                      required
                      value={formShortName}
                      onChange={(e) => setFormShortName(e.target.value)}
                      placeholder="e.g. BUET"
                      className="mt-1 h-10 w-full rounded-xl border border-slate-200 bg-slate-50 px-3 text-sm text-slate-900 outline-none transition focus:border-sky-400 focus:bg-white focus:ring-2 focus:ring-sky-200"
                    />
                  </div>

                  <div>
                    <label className="block text-xs font-bold uppercase tracking-wider text-slate-700">
                      Category *
                    </label>
                    <select
                      value={formCategory}
                      onChange={(e) => setFormCategory(e.target.value as "university" | "hospital")}
                      className="mt-1 h-10 w-full rounded-xl border border-slate-200 bg-slate-50 px-3 text-sm text-slate-900 outline-none transition focus:border-sky-400 focus:bg-white focus:ring-2 focus:ring-sky-200"
                    >
                      <option value="university">University</option>
                      <option value="hospital">Hospital</option>
                    </select>
                  </div>
                </div>

                {/* Location */}
                <div>
                  <label className="block text-xs font-bold uppercase tracking-wider text-slate-700">
                    Location / Campus Address
                  </label>
                  <input
                    type="text"
                    value={formLocation}
                    onChange={(e) => setFormLocation(e.target.value)}
                    placeholder="e.g. Palashi, Dhaka-1000, Bangladesh"
                    className="mt-1 h-10 w-full rounded-xl border border-slate-200 bg-slate-50 px-3 text-sm text-slate-900 outline-none transition focus:border-sky-400 focus:bg-white focus:ring-2 focus:ring-sky-200"
                  />
                </div>

                {/* Description */}
                <div>
                  <label className="block text-xs font-bold uppercase tracking-wider text-slate-700">
                    Description
                  </label>
                  <textarea
                    rows={3}
                    value={formDescription}
                    onChange={(e) => setFormDescription(e.target.value)}
                    placeholder="Brief institutional overview, history, or key specialties..."
                    className="mt-1 w-full rounded-xl border border-slate-200 bg-slate-50 p-3 text-sm text-slate-900 outline-none transition focus:border-sky-400 focus:bg-white focus:ring-2 focus:ring-sky-200"
                  />
                </div>

                {/* Actions */}
                <div className="flex items-center justify-end gap-2.5 pt-3 border-t border-slate-100">
                  <button
                    type="button"
                    onClick={() => setEditingMode(null)}
                    className="rounded-xl border border-slate-200 px-4 py-2 text-xs sm:text-sm font-semibold text-slate-600 transition hover:bg-slate-100"
                  >
                    Cancel
                  </button>
                  <button
                    type="submit"
                    disabled={modeSubmitting}
                    className="flex items-center gap-1.5 rounded-xl bg-gradient-to-r from-sky-500 to-sky-600 px-5 py-2 text-xs sm:text-sm font-bold text-white shadow-sm transition hover:from-sky-600 hover:to-sky-700 disabled:opacity-60"
                  >
                    {modeSubmitting ? "Saving..." : "Save Mode"}
                  </button>
                </div>
              </form>
            </motion.div>
          </div>
        )}
      </AnimatePresence>

      {/* Delete Confirmation Modal */}
      <AnimatePresence>
        {deletingMode && (
          <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/60 p-4 backdrop-blur-sm">
            <motion.div
              initial={{ opacity: 0, scale: 0.95 }}
              animate={{ opacity: 1, scale: 1 }}
              exit={{ opacity: 0, scale: 0.95 }}
              className="max-h-full w-full max-w-md overflow-y-auto rounded-2xl bg-white p-6 shadow-2xl ring-1 ring-slate-200"
            >
              <div className="flex items-center gap-3 text-red-600">
                <AlertCircle className="size-6 shrink-0" />
                <h3 className="text-lg font-bold text-slate-900">Delete Knowledge Mode?</h3>
              </div>
              <p className="mt-2 text-sm text-slate-600">
                Are you sure you want to delete <span className="font-bold text-slate-900">&ldquo;{deletingMode.name}&rdquo;</span>? All associated Q&A items will be permanently removed.
              </p>
              <div className="mt-5 flex items-center justify-end gap-2.5">
                <button
                  type="button"
                  onClick={() => setDeletingMode(null)}
                  className="rounded-xl border border-slate-200 px-4 py-2 text-xs sm:text-sm font-semibold text-slate-600 hover:bg-slate-100"
                >
                  Cancel
                </button>
                <button
                  type="button"
                  onClick={handleDeleteMode}
                  className="rounded-xl bg-red-600 px-4 py-2 text-xs sm:text-sm font-bold text-white hover:bg-red-700 shadow-sm"
                >
                  Confirm Delete
                </button>
              </div>
            </motion.div>
          </div>
        )}
      </AnimatePresence>
    </div>
  );
}

/**
 * Slide-over Drawer for Managing Q&A Documents of a Specific Knowledge Mode
 */
function ModeDocumentsDrawer({
  mode,
  onClose,
}: {
  mode: KnowledgeMode;
  onClose: () => void;
}) {
  const [docSearch, setDocSearch] = useState("");
  const { items, total, loading, createItem, updateItem, deleteItem } = useModeItems(
    mode.mode_id,
    docSearch
  );

  const [editingItem, setEditingItem] = useState<ModeItem | "new" | null>(null);
  const [formQEn, setFormQEn] = useState("");
  const [formAEn, setFormAEn] = useState("");
  const [formQBn, setFormQBn] = useState("");
  const [formABn, setFormABn] = useState("");
  const [formCategory, setFormCategory] = useState("general");
  const [docSubmitting, setDocSubmitting] = useState(false);
  const [itemError, setItemError] = useState<string | null>(null);

  const handleOpenEditItem = (it: ModeItem) => {
    setEditingItem(it);
    setFormQEn(it.question_en);
    setFormAEn(it.answer_en);
    setFormQBn(it.question_bn);
    setFormABn(it.answer_bn);
    setFormCategory(it.category);
    setItemError(null);
  };

  const handleOpenNewItem = () => {
    setEditingItem("new");
    setFormQEn("");
    setFormAEn("");
    setFormQBn("");
    setFormABn("");
    setFormCategory("general");
    setItemError(null);
  };

  const handleSaveItem = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!((formQEn.trim() && formAEn.trim()) || (formQBn.trim() && formABn.trim()))) {
      setItemError("Please provide a question and answer in at least English or Bangla.");
      return;
    }
    setDocSubmitting(true);
    setItemError(null);
    try {
      if (editingItem === "new") {
        await createItem({
          question_en: formQEn.trim(),
          answer_en: formAEn.trim(),
          question_bn: formQBn.trim(),
          answer_bn: formABn.trim(),
          category: formCategory.trim(),
        });
      } else if (editingItem) {
        await updateItem(editingItem.item_id, {
          question_en: formQEn.trim(),
          answer_en: formAEn.trim(),
          question_bn: formQBn.trim(),
          answer_bn: formABn.trim(),
          category: formCategory.trim(),
        });
      }
      setEditingItem(null);
    } catch (err) {
      setItemError(err instanceof Error ? err.message : "Failed to save document");
    } finally {
      setDocSubmitting(false);
    }
  };

  const handleDeleteItem = async (itemId: string) => {
    if (!confirm("Delete this Q&A document?")) return;
    try {
      await deleteItem(itemId);
    } catch (err) {
      alert(err instanceof Error ? err.message : "Failed to delete document");
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex justify-end bg-slate-950/50 backdrop-blur-sm">
      <motion.div
        initial={{ x: "100%" }}
        animate={{ x: 0 }}
        exit={{ x: "100%" }}
        transition={{ type: "spring", damping: 25, stiffness: 200 }}
        className="flex h-full w-full max-w-2xl flex-col bg-white shadow-2xl"
      >
        {/* Drawer Header */}
        <div className="flex items-center justify-between border-b border-slate-100 bg-sky-50/60 px-6 py-4">
          <div className="flex items-center gap-3">
            <div
              className={`flex size-10 shrink-0 items-center justify-center rounded-xl text-white ${
                mode.category === "university"
                  ? "bg-gradient-to-br from-indigo-500 to-blue-600"
                  : "bg-gradient-to-br from-teal-500 to-emerald-600"
              }`}
            >
              {mode.category === "university" ? (
                <GraduationCap className="size-5" />
              ) : (
                <Hospital className="size-5" />
              )}
            </div>
            <div>
              <div className="flex items-center gap-2">
                <h2 className="text-lg font-bold text-slate-900">{mode.name}</h2>
                <span className="rounded bg-sky-100 px-2 py-0.5 text-xs font-bold text-sky-800">
                  {mode.short_name}
                </span>
              </div>
              <p className="text-xs text-slate-500">{total} Verified Q&A Documents</p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-100 hover:text-slate-600"
          >
            <X className="size-5" />
          </button>
        </div>

        {/* Search & Add Bar */}
        <div className="flex items-center justify-between gap-3 border-b border-slate-100 px-6 py-3 bg-white">
          <div className="relative flex-1">
            <Search className="absolute left-3 top-1/2 size-4 -translate-y-1/2 text-slate-400" />
            <input
              type="text"
              value={docSearch}
              onChange={(e) => setDocSearch(e.target.value)}
              placeholder="Search documents inside this mode..."
              className="h-9 w-full rounded-xl border border-slate-200 bg-slate-50 pl-9 pr-3 text-xs text-slate-900 outline-none focus:border-sky-400 focus:bg-white"
            />
          </div>
          <button
            type="button"
            onClick={handleOpenNewItem}
            className="flex h-9 items-center gap-1.5 rounded-xl bg-sky-600 px-3.5 text-xs font-semibold text-white shadow-sm hover:bg-sky-700"
          >
            <Plus className="size-3.5" />
            Add Document
          </button>
        </div>

        {/* Document Items List */}
        <div className="flex-1 overflow-y-auto p-6 space-y-4">
          {loading ? (
            <div className="flex h-40 items-center justify-center text-xs font-semibold text-sky-700">
              <RefreshCw className="size-4 animate-spin mr-2" />
              Loading documents...
            </div>
          ) : items.length === 0 ? (
            <div className="flex h-40 flex-col items-center justify-center text-center text-slate-400">
              <BookOpen className="size-8 text-slate-300 mb-2" />
              <p className="text-sm font-semibold">No documents found</p>
            </div>
          ) : (
            items.map((item) => (
              <div
                key={item.item_id}
                className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm hover:border-sky-300 transition"
              >
                <div className="flex items-start justify-between gap-3">
                  <span className="rounded-md bg-sky-50 px-2 py-0.5 text-[10px] font-bold uppercase tracking-wider text-sky-700 ring-1 ring-sky-200">
                    {item.category || "general"}
                  </span>
                  <div className="flex items-center gap-1">
                    <button
                      type="button"
                      onClick={() => handleOpenEditItem(item)}
                      className="rounded p-1 text-slate-400 hover:bg-slate-100 hover:text-slate-600"
                      title="Edit"
                    >
                      <Pencil className="size-3.5" />
                    </button>
                    <button
                      type="button"
                      onClick={() => handleDeleteItem(item.item_id)}
                      className="rounded p-1 text-slate-400 hover:bg-red-50 hover:text-red-600"
                      title="Delete"
                    >
                      <Trash2 className="size-3.5" />
                    </button>
                  </div>
                </div>

                {/* English Q&A */}
                {item.question_en && (
                  <div className="mt-2.5">
                    <p className="text-xs font-bold text-slate-900">Q (EN): {item.question_en}</p>
                    <p className="mt-1 text-xs text-slate-600 leading-relaxed">A: {item.answer_en}</p>
                  </div>
                )}

                {/* Bangla Q&A */}
                {item.question_bn && (
                  <div className="mt-3 border-t border-slate-100 pt-2.5">
                    <p className="text-xs font-bold text-slate-900">প্রশ্ন (বাংলা): {item.question_bn}</p>
                    <p className="mt-1 text-xs text-slate-600 leading-relaxed">উত্তর: {item.answer_bn}</p>
                  </div>
                )}
              </div>
            ))
          )}
        </div>

        {/* Add/Edit Document Modal inside Drawer */}
        <AnimatePresence>
          {editingItem && (
            <div className="absolute inset-0 z-50 flex items-center justify-center bg-slate-950/60 p-4 backdrop-blur-sm">
              <motion.div
                initial={{ opacity: 0, scale: 0.95 }}
                animate={{ opacity: 1, scale: 1 }}
                exit={{ opacity: 0, scale: 0.95 }}
                className="w-full max-w-lg rounded-2xl bg-white p-6 shadow-2xl ring-1 ring-slate-200"
              >
                <div className="flex items-center justify-between border-b border-slate-100 pb-3">
                  <h3 className="text-base font-bold text-slate-900">
                    {editingItem === "new" ? "Add Q&A Document" : "Edit Q&A Document"}
                  </h3>
                  <button
                    type="button"
                    onClick={() => setEditingItem(null)}
                    className="rounded p-1 text-slate-400 hover:bg-slate-100"
                  >
                    <X className="size-4" />
                  </button>
                </div>

                {itemError && (
                  <div className="mt-3 rounded-lg bg-red-50 p-2 text-xs font-semibold text-red-700">
                    {itemError}
                  </div>
                )}

                <form onSubmit={handleSaveItem} className="mt-4 space-y-3">
                  <div>
                    <label className="block text-[11px] font-bold uppercase text-slate-700">
                      Question (English)
                    </label>
                    <input
                      type="text"
                      value={formQEn}
                      onChange={(e) => setFormQEn(e.target.value)}
                      placeholder="e.g. When was the institution established?"
                      className="mt-1 h-9 w-full rounded-xl border border-slate-200 bg-slate-50 px-3 text-xs text-slate-900 outline-none focus:border-sky-400 focus:bg-white"
                    />
                  </div>
                  <div>
                    <label className="block text-[11px] font-bold uppercase text-slate-700">
                      Answer (English)
                    </label>
                    <textarea
                      rows={2}
                      value={formAEn}
                      onChange={(e) => setFormAEn(e.target.value)}
                      placeholder="Official verified answer in English..."
                      className="mt-1 w-full rounded-xl border border-slate-200 bg-slate-50 p-2.5 text-xs text-slate-900 outline-none focus:border-sky-400 focus:bg-white"
                    />
                  </div>

                  <div>
                    <label className="block text-[11px] font-bold uppercase text-slate-700">
                      প্রশ্ন (বাংলা)
                    </label>
                    <input
                      type="text"
                      value={formQBn}
                      onChange={(e) => setFormQBn(e.target.value)}
                      placeholder="যেমন: প্রতিষ্ঠানটি কবে প্রতিষ্ঠিত হয়?"
                      className="mt-1 h-9 w-full rounded-xl border border-slate-200 bg-slate-50 px-3 text-xs text-slate-900 outline-none focus:border-sky-400 focus:bg-white"
                    />
                  </div>
                  <div>
                    <label className="block text-[11px] font-bold uppercase text-slate-700">
                      উত্তর (বাংলা)
                    </label>
                    <textarea
                      rows={2}
                      value={formABn}
                      onChange={(e) => setFormABn(e.target.value)}
                      placeholder="বাংলায় আনুষ্ঠানিক উত্তর..."
                      className="mt-1 w-full rounded-xl border border-slate-200 bg-slate-50 p-2.5 text-xs text-slate-900 outline-none focus:border-sky-400 focus:bg-white"
                    />
                  </div>

                  <div>
                    <label className="block text-[11px] font-bold uppercase text-slate-700">
                      Category Tag
                    </label>
                    <input
                      type="text"
                      value={formCategory}
                      onChange={(e) => setFormCategory(e.target.value)}
                      placeholder="e.g. admissions, leadership, campus, contact, recommendation"
                      className="mt-1 h-9 w-full rounded-xl border border-slate-200 bg-slate-50 px-3 text-xs text-slate-900 outline-none focus:border-sky-400 focus:bg-white"
                    />
                  </div>

                  <div className="flex items-center justify-end gap-2 pt-3 border-t border-slate-100">
                    <button
                      type="button"
                      onClick={() => setEditingItem(null)}
                      className="rounded-xl border border-slate-200 px-3 py-1.5 text-xs font-semibold text-slate-600 hover:bg-slate-100"
                    >
                      Cancel
                    </button>
                    <button
                      type="submit"
                      disabled={docSubmitting}
                      className="rounded-xl bg-sky-600 px-4 py-1.5 text-xs font-bold text-white hover:bg-sky-700 disabled:opacity-60"
                    >
                      {docSubmitting ? "Saving..." : "Save Document"}
                    </button>
                  </div>
                </form>
              </motion.div>
            </div>
          )}
        </AnimatePresence>
      </motion.div>
    </div>
  );
}
