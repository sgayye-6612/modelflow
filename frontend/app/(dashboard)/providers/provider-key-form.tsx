"use client";

import { useActionState } from "react";

import { inputClass, secondaryButtonClass } from "@/components/ui";
import { setProviderKey, type KeyState } from "./actions";

export function ProviderKeyForm({ provider }: { provider: string }) {
  const [state, action, pending] = useActionState<KeyState, FormData>(setProviderKey, {});
  return (
    <form action={action} className="flex flex-wrap items-center gap-2">
      <input type="hidden" name="provider" value={provider} />
      <input name="api_key" type="password" required minLength={20} autoComplete="off"
        placeholder="Paste a new API key" className={`${inputClass} max-w-xs`} />
      <button disabled={pending} className={secondaryButtonClass}>{pending ? "Saving…" : "Save key"}</button>
      {state.error && <span className="text-sm text-red-600">{state.error}</span>}
      {state.ok && <span className="text-sm text-emerald-700">{state.ok}</span>}
    </form>
  );
}
