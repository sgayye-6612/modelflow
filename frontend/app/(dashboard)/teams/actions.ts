"use server";

import { revalidatePath } from "next/cache";

import { ApiError, adminApi } from "@/lib/api";

export type FormState = { error?: string; ok?: string; apiKey?: string };

function toNumber(v: FormDataEntryValue | null): number | undefined {
  const s = String(v ?? "").trim();
  return s === "" ? undefined : Number(s);
}

export async function createTeam(_prev: FormState, formData: FormData): Promise<FormState> {
  try {
    await adminApi("/admin/teams", {
      method: "POST",
      body: JSON.stringify({
        name: String(formData.get("name") ?? "").trim(),
        rpm_limit: toNumber(formData.get("rpm_limit")),
        tpm_limit: toNumber(formData.get("tpm_limit")),
        monthly_budget_usd: toNumber(formData.get("monthly_budget_usd")),
      }),
    });
  } catch (e) {
    return { error: e instanceof ApiError ? e.message : "Could not create team" };
  }
  revalidatePath("/teams");
  return { ok: "Team created" };
}

export async function updateTeam(_prev: FormState, formData: FormData): Promise<FormState> {
  const id = String(formData.get("id"));
  try {
    await adminApi(`/admin/teams/${id}`, {
      method: "PATCH",
      body: JSON.stringify({
        rpm_limit: toNumber(formData.get("rpm_limit")),
        tpm_limit: toNumber(formData.get("tpm_limit")),
        monthly_budget_usd: toNumber(formData.get("monthly_budget_usd")),
        status: formData.get("status") || undefined,
      }),
    });
  } catch (e) {
    return { error: e instanceof ApiError ? e.message : "Could not update team" };
  }
  revalidatePath("/teams");
  revalidatePath(`/teams/${id}`);
  return { ok: "Saved" };
}

export async function createKey(_prev: FormState, formData: FormData): Promise<FormState> {
  const teamId = String(formData.get("team_id"));
  try {
    const res = await adminApi<{ api_key: string }>(`/admin/teams/${teamId}/keys`, {
      method: "POST",
      body: JSON.stringify({ name: String(formData.get("name") ?? "").trim() }),
    });
    revalidatePath(`/teams/${teamId}`);
    return { ok: "Key created", apiKey: res.api_key }; // shown once, never stored by the dashboard
  } catch (e) {
    return { error: e instanceof ApiError ? e.message : "Could not create key" };
  }
}

export async function revokeKey(formData: FormData): Promise<void> {
  const keyId = String(formData.get("key_id"));
  const teamId = String(formData.get("team_id"));
  await adminApi(`/admin/keys/${keyId}/revoke`, { method: "POST" });
  revalidatePath(`/teams/${teamId}`);
}
