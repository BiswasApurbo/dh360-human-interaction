"use client";

import { useEffect, useState, useCallback } from "react";
import { useAuth } from "@/features/auth/use-auth";
import { useRole } from "@/features/auth/use-role";

export interface KnowledgeMode {
  mode_id: string;
  name: string;
  short_name: string;
  category: "university" | "hospital";
  description: string;
  location: string;
  status: "active" | "inactive";
  is_builtin: boolean;
  logo_url: string | null;
  item_count: number;
  is_active: boolean;
  created_at: string;
  updated_at: string;
}

export interface ModeItem {
  item_id: string;
  mode_id: string | null;
  question_en: string;
  answer_en: string;
  question_bn: string;
  answer_bn: string;
  category: string;
  tenant_id: string | null;
  robot_id: string | null;
  created_at: string;
  updated_at: string;
}

export function useKnowledgeModes(categoryFilter?: string, statusFilter?: string) {
  const { user, loading: authLoading } = useAuth();
  const { role, loading: roleLoading } = useRole();
  const [modes, setModes] = useState<KnowledgeMode[]>([]);
  const [activeModeId, setActiveModeId] = useState<string | null>(null);
  const [total, setTotal] = useState<number>(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const getAuthHeaders = useCallback(async () => {
    const headers: Record<string, string> = {
      "Content-Type": "application/json",
    };
    if (user) {
      try {
        const token = await user.getIdToken();
        headers["Authorization"] = `Bearer ${token}`;
      } catch (err) {
        console.warn("[useKnowledgeModes] Failed to obtain Firebase ID token:", err);
      }
    }
    return headers;
  }, [user]);

  const loadModes = useCallback(async () => {
    if (authLoading || roleLoading) return;
    if (role === "superAdmin") {
      setModes([]);
      setActiveModeId(null);
      setTotal(0);
      setLoading(false);
      return;
    }
    setLoading(true);
    setError(null);
    try {
      const headers = await getAuthHeaders();
      const params = new URLSearchParams();
      if (categoryFilter && categoryFilter !== "all") {
        params.set("category", categoryFilter);
      }
      if (statusFilter && statusFilter !== "all") {
        params.set("status", statusFilter);
      }

      const res = await fetch(`/api/dh360/knowledge/modes?${params.toString()}`, {
        headers,
      });

      if (!res.ok) {
        throw new Error(`Failed to load knowledge modes: HTTP ${res.status}`);
      }

      const data = await res.json();
      setModes(data.modes ?? []);
      setActiveModeId(data.active_mode_id ?? null);
      setTotal(data.total ?? 0);
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Error fetching knowledge modes";
      setError(msg);
    } finally {
      setLoading(false);
    }
  }, [authLoading, roleLoading, role, categoryFilter, statusFilter, getAuthHeaders]);

  useEffect(() => {
    void loadModes();
  }, [loadModes]);

  const activateMode = async (modeId: string) => {
    const headers = await getAuthHeaders();
    const res = await fetch(`/api/dh360/knowledge/modes/${encodeURIComponent(modeId)}/activate`, {
      method: "POST",
      headers,
    });
    if (!res.ok) {
      const errData = await res.json().catch(() => ({}));
      throw new Error(errData.detail || `Failed to activate mode: HTTP ${res.status}`);
    }
    const data = await res.json();
    setActiveModeId(data.active_mode_id);
    await loadModes();
    return data;
  };

  const createMode = async (payload: {
    name: string;
    short_name: string;
    category: "university" | "hospital";
    description?: string;
    location?: string;
    logo_url?: string;
    status?: "active" | "inactive";
  }) => {
    const headers = await getAuthHeaders();
    const res = await fetch("/api/dh360/knowledge/modes", {
      method: "POST",
      headers,
      body: JSON.stringify(payload),
    });
    if (!res.ok) {
      const errData = await res.json().catch(() => ({}));
      throw new Error(errData.detail || `Failed to create mode: HTTP ${res.status}`);
    }
    const created = await res.json();
    await loadModes();
    return created;
  };

  const updateMode = async (
    modeId: string,
    payload: {
      name?: string;
      short_name?: string;
      category?: "university" | "hospital";
      description?: string;
      location?: string;
      logo_url?: string;
      status?: "active" | "inactive";
    }
  ) => {
    const headers = await getAuthHeaders();
    const res = await fetch(`/api/dh360/knowledge/modes/${encodeURIComponent(modeId)}`, {
      method: "PUT",
      headers,
      body: JSON.stringify(payload),
    });
    if (!res.ok) {
      const errData = await res.json().catch(() => ({}));
      throw new Error(errData.detail || `Failed to update mode: HTTP ${res.status}`);
    }
    const updated = await res.json();
    await loadModes();
    return updated;
  };

  const deleteMode = async (modeId: string) => {
    const headers = await getAuthHeaders();
    const res = await fetch(`/api/dh360/knowledge/modes/${encodeURIComponent(modeId)}`, {
      method: "DELETE",
      headers,
    });
    if (!res.ok) {
      const errData = await res.json().catch(() => ({}));
      throw new Error(errData.detail || `Failed to delete mode: HTTP ${res.status}`);
    }
    await loadModes();
  };

  return {
    modes,
    activeModeId,
    total,
    loading,
    error,
    refresh: loadModes,
    activateMode,
    createMode,
    updateMode,
    deleteMode,
  };
}

export function useModeItems(modeId: string | null, search = "") {
  const { user, loading: authLoading } = useAuth();
  const [items, setItems] = useState<ModeItem[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const getAuthHeaders = useCallback(async () => {
    const headers: Record<string, string> = {
      "Content-Type": "application/json",
    };
    if (user) {
      try {
        const token = await user.getIdToken();
        headers["Authorization"] = `Bearer ${token}`;
      } catch (err) {
        console.warn("[useModeItems] Failed to obtain Firebase ID token:", err);
      }
    }
    return headers;
  }, [user]);

  const loadItems = useCallback(async () => {
    if (!modeId || authLoading) return;
    setLoading(true);
    setError(null);
    try {
      const headers = await getAuthHeaders();
      const params = new URLSearchParams();
      if (search.trim()) params.set("query", search.trim());

      const res = await fetch(
        `/api/dh360/knowledge/modes/${encodeURIComponent(modeId)}/items?${params.toString()}`,
        { headers }
      );
      if (!res.ok) {
        throw new Error(`Failed to load items: HTTP ${res.status}`);
      }
      const data = await res.json();
      setItems(data.items ?? []);
      setTotal(data.total ?? 0);
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Error fetching items";
      setError(msg);
    } finally {
      setLoading(false);
    }
  }, [modeId, authLoading, search, getAuthHeaders]);

  useEffect(() => {
    void loadItems();
  }, [loadItems]);

  const createItem = async (payload: {
    question_en: string;
    answer_en: string;
    question_bn: string;
    answer_bn: string;
    category?: string;
  }) => {
    if (!modeId) return;
    const headers = await getAuthHeaders();
    const res = await fetch(`/api/dh360/knowledge/modes/${encodeURIComponent(modeId)}/items`, {
      method: "POST",
      headers,
      body: JSON.stringify(payload),
    });
    if (!res.ok) {
      const errData = await res.json().catch(() => ({}));
      throw new Error(errData.detail || `Failed to create item: HTTP ${res.status}`);
    }
    const created = await res.json();
    await loadItems();
    return created;
  };

  const updateItem = async (
    itemId: string,
    payload: {
      question_en?: string;
      answer_en?: string;
      question_bn?: string;
      answer_bn?: string;
      category?: string;
    }
  ) => {
    if (!modeId) return;
    const headers = await getAuthHeaders();
    const res = await fetch(
      `/api/dh360/knowledge/modes/${encodeURIComponent(modeId)}/items/${encodeURIComponent(itemId)}`,
      {
        method: "PUT",
        headers,
        body: JSON.stringify(payload),
      }
    );
    if (!res.ok) {
      const errData = await res.json().catch(() => ({}));
      throw new Error(errData.detail || `Failed to update item: HTTP ${res.status}`);
    }
    const updated = await res.json();
    await loadItems();
    return updated;
  };

  const deleteItem = async (itemId: string) => {
    if (!modeId) return;
    const headers = await getAuthHeaders();
    const res = await fetch(
      `/api/dh360/knowledge/modes/${encodeURIComponent(modeId)}/items/${encodeURIComponent(itemId)}`,
      {
        method: "DELETE",
        headers,
      }
    );
    if (!res.ok) {
      const errData = await res.json().catch(() => ({}));
      throw new Error(errData.detail || `Failed to delete item: HTTP ${res.status}`);
    }
    await loadItems();
  };

  return {
    items,
    total,
    loading,
    error,
    refresh: loadItems,
    createItem,
    updateItem,
    deleteItem,
  };
}
