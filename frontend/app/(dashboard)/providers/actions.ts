"use server";

import { revalidatePath } from "next/cache";

import { ApiError, adminApi } from "@/lib/api";

export type KeyState = { error?: string; ok?: string };

export async function setProviderKey(_prev: KeyState, formData: FormData): Promise<KeyState> {
  const name = String(formData.get("provider"));
  try {
    const res = await adminApi<{ api_key_hint: string }>(`/admin/providers/${name}/key`, {
      method: "PUT",
      body: JSON.stringify({ api_key: String(formData.get("api_key") ?? "") }),
    });
    revalidatePath("/providers");
    return { ok: `Saved (encrypted). Key ends with ${res.api_key_hint}` };
  } catch (e) {
    return { error: e instanceof ApiError ? e.message : "Could not save key" };
  }
}

export async function resetCircuit(formData: FormData): Promise<void> {
  await adminApi(`/admin/deployments/${String(formData.get("deployment_id"))}/circuit/reset`, { method: "POST" });
  revalidatePath("/providers");
}
