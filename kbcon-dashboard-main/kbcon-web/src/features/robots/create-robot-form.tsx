"use client";

import { useState } from "react";
import { useTranslations } from "next-intl";
import { motion } from "motion/react";
import { useForm } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import { z } from "zod";
import { Loader2 } from "lucide-react";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { auth } from "@/lib/firebase";
import { useAdmins } from "@/features/admins/use-admins";

export function CreateRobotForm({
  onDone,
  onCancel,
}: {
  onDone: (secret: string, robotId: string) => void;
  onCancel: () => void;
}) {
  const t = useTranslations("Robots");
  const [error, setError] = useState<string | null>(null);
  const { admins, loading: adminsLoading } = useAdmins(true);

  const schema = z.object({
    robotId: z
      .string()
      .trim()
      .regex(/^[A-Za-z0-9-]{3,32}$/, t("idInvalid")),
    name: z.string().trim().min(2, t("nameShort")),
    assignedAdminId: z.string().trim().min(1, "Please select an Admin owner for this robot"),
    category: z.enum(["institution", "healthcare"], {
      message: "Please select a robot category (Institution or Healthcare)",
    }),
    language: z.enum(["en", "bn"]),
  });
  type Values = z.infer<typeof schema>;

  const {
    register,
    handleSubmit,
    formState: { errors, isSubmitting },
  } = useForm<Values>({
    resolver: zodResolver(schema),
    defaultValues: { language: "bn", assignedAdminId: "", category: undefined as unknown as "institution" },
  });

  async function onSubmit(values: Values) {
    setError(null);
    try {
      const token = await auth.currentUser?.getIdToken(true);
      if (!token) {
        setError(t("createFailed"));
        return;
      }

      const res = await fetch("/api/admin/robots", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          Authorization: `Bearer ${token}`,
        },
        body: JSON.stringify(values),
      });

      if (res.ok) {
        const data = await res.json();
        onDone(data.secret, data.robotId);
        return;
      }

      if (res.status === 409) {
        setError(t("idExists"));
        return;
      }

      const errJson = await res.json().catch(() => ({}));
      const message =
        typeof errJson.detail === "string"
          ? errJson.detail
          : Array.isArray(errJson.detail)
            ? errJson.detail.map((d: { msg?: string }) => d.msg || "Validation error").join("; ")
            : (errJson.message || t("createFailed"));
      setError(message);
    } catch (err) {
      setError(err instanceof Error ? err.message : t("createFailed"));
    }
  }

  return (
    <form
      onSubmit={handleSubmit(onSubmit)}
      className="space-y-4 rounded-2xl border border-sky-200 bg-white/80 p-4 shadow-sm sm:p-5"
    >
      <div className="grid gap-4 sm:grid-cols-2">
        <div className="space-y-1.5">
          <Label htmlFor="robot-id" className="text-sky-900">
            {t("robotId")}
          </Label>
          <Input
            id="robot-id"
            placeholder="KB-001"
            autoComplete="off"
            className="h-10 border-sky-200 bg-white"
            {...register("robotId")}
          />
          <p className="text-[11px] text-sky-700">{t("robotIdHint")}</p>
          {errors.robotId && (
            <p className="text-xs text-red-600">{errors.robotId.message}</p>
          )}
        </div>

        <div className="space-y-1.5">
          <Label htmlFor="robot-name" className="text-sky-900">
            {t("name")}
          </Label>
          <Input
            id="robot-name"
            className="h-10 border-sky-200 bg-white"
            {...register("name")}
          />
          {errors.name && (
            <p className="text-xs text-red-600">{errors.name.message}</p>
          )}
        </div>

        <div className="space-y-1.5">
          <Label htmlFor="assigned-admin" className="text-sky-900">
            Admin Owner <span className="text-red-500">*</span>
          </Label>
          <select
            id="assigned-admin"
            className="h-10 w-full rounded-md border border-sky-200 bg-white px-3 text-sm text-sky-900 outline-none focus-visible:ring-2 focus-visible:ring-sky-400"
            {...register("assignedAdminId")}
          >
            <option value="">{adminsLoading ? "Loading Admins..." : "Select Admin Owner..."}</option>
            {admins
              .filter((a) => a.active)
              .map((admin) => (
                <option key={admin.uid} value={admin.uid}>
                  {admin.name ? `${admin.name} (${admin.email})` : admin.email}
                </option>
              ))}
          </select>
          {errors.assignedAdminId && (
            <p className="text-xs text-red-600">{errors.assignedAdminId.message}</p>
          )}
        </div>

        <div className="space-y-1.5">
          <Label htmlFor="robot-category" className="text-sky-900">
            Registration Category <span className="text-red-500">*</span>
          </Label>
          <select
            id="robot-category"
            className="h-10 w-full rounded-md border border-sky-200 bg-white px-3 text-sm text-sky-900 outline-none focus-visible:ring-2 focus-visible:ring-sky-400"
            {...register("category")}
          >
            <option value="">Select Category...</option>
            <option value="institution">Institution (University)</option>
            <option value="healthcare">Healthcare (Hospital)</option>
          </select>
          {errors.category && (
            <p className="text-xs text-red-600">{errors.category.message}</p>
          )}
        </div>

        <div className="space-y-1.5">
          <Label htmlFor="robot-language" className="text-sky-900">
            Initial Language <span className="text-red-500">*</span>
          </Label>
          <select
            id="robot-language"
            className="h-10 w-full rounded-md border border-sky-200 bg-white px-3 text-sm text-sky-900 outline-none focus-visible:ring-2 focus-visible:ring-sky-400"
            {...register("language")}
          >
            <option value="bn">{t("langBn")}</option>
            <option value="en">{t("langEn")}</option>
          </select>
          {errors.language && (
            <p className="text-xs text-red-600">{errors.language.message}</p>
          )}
        </div>
      </div>

      {error && (
        <motion.p
          initial={{ opacity: 0, y: -4 }}
          animate={{ opacity: 1, y: 0 }}
          className="rounded-lg bg-red-50 px-3 py-2 text-sm text-red-600 ring-1 ring-red-200"
        >
          {error}
        </motion.p>
      )}

      <div className="flex flex-wrap justify-end gap-2">
        <button
          type="button"
          onClick={onCancel}
          className="h-10 rounded-xl px-4 text-sm font-medium text-sky-800 ring-1 ring-sky-300 hover:bg-sky-50"
        >
          {t("cancel")}
        </button>
        <motion.button
          type="submit"
          disabled={isSubmitting}
          whileHover={{ scale: 1.03 }}
          whileTap={{ scale: 0.97 }}
          className="flex h-10 items-center gap-2 rounded-xl bg-gradient-to-r from-sky-500 to-sky-600 px-4 text-sm font-semibold text-white shadow-md shadow-sky-300/60 disabled:opacity-70"
        >
          {isSubmitting && <Loader2 className="size-4 animate-spin" />}
          {isSubmitting ? t("creating") : t("create")}
        </motion.button>
      </div>
    </form>
  );
}
