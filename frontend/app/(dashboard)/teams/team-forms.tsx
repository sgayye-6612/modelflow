"use client";

import { useActionState, useState } from "react";

import { buttonClass, inputClass, secondaryButtonClass } from "@/components/ui";
import type { Team } from "@/lib/types";
import { createKey, createTeam, updateTeam, type FormState } from "./actions";

function Message({ state }: { state: FormState }) {
  if (state.error) return <p className="text-sm text-red-600">{state.error}</p>;
  if (state.ok) return <p className="text-sm text-emerald-700">{state.ok}</p>;
  return null;
}

export function CreateTeamForm() {
  const [state, action, pending] = useActionState<FormState, FormData>(createTeam, {});
  return (
    <form action={action} className="grid gap-3 sm:grid-cols-5 sm:items-end">
      <div className="sm:col-span-2">
        <label className="mb-1 block text-xs font-medium text-slate-600">Team name</label>
        <input name="name" required minLength={2} placeholder="e.g. search-team" className={inputClass} />
      </div>
      <div>
        <label className="mb-1 block text-xs font-medium text-slate-600">Requests / min</label>
        <input name="rpm_limit" type="number" min={1} defaultValue={60} className={inputClass} />
      </div>
      <div>
        <label className="mb-1 block text-xs font-medium text-slate-600">Budget $ / month</label>
        <input name="monthly_budget_usd" type="number" min={0} step="0.01" defaultValue={10} className={inputClass} />
      </div>
      <button disabled={pending} className={buttonClass}>{pending ? "Creating…" : "Create team"}</button>
      <div className="sm:col-span-5"><Message state={state} /></div>
    </form>
  );
}

export function EditTeamForm({ team }: { team: Team }) {
  const [state, action, pending] = useActionState<FormState, FormData>(updateTeam, {});
  return (
    <form action={action} className="grid gap-3 sm:grid-cols-5 sm:items-end">
      <input type="hidden" name="id" value={team.id} />
      <div>
        <label className="mb-1 block text-xs font-medium text-slate-600">Requests / min</label>
        <input name="rpm_limit" type="number" min={1} defaultValue={team.rpm_limit} className={inputClass} />
      </div>
      <div>
        <label className="mb-1 block text-xs font-medium text-slate-600">Tokens / min</label>
        <input name="tpm_limit" type="number" min={100} defaultValue={team.tpm_limit} className={inputClass} />
      </div>
      <div>
        <label className="mb-1 block text-xs font-medium text-slate-600">Budget $ / month</label>
        <input name="monthly_budget_usd" type="number" min={0} step="0.01" defaultValue={team.monthly_budget_usd ?? ""} className={inputClass} />
      </div>
      <div>
        <label className="mb-1 block text-xs font-medium text-slate-600">Status</label>
        <select name="status" defaultValue={team.status} className={inputClass}>
          <option value="active">active</option>
          <option value="suspended">suspended</option>
        </select>
      </div>
      <button disabled={pending} className={secondaryButtonClass}>{pending ? "Saving…" : "Save changes"}</button>
      <div className="sm:col-span-5"><Message state={state} /></div>
    </form>
  );
}

export function CreateKeyForm({ teamId }: { teamId: string }) {
  const [state, action, pending] = useActionState<FormState, FormData>(createKey, {});
  const [copied, setCopied] = useState(false);
  return (
    <div className="space-y-3">
      <form action={action} className="flex flex-wrap items-end gap-3">
        <input type="hidden" name="team_id" value={teamId} />
        <div className="min-w-56 flex-1">
          <label className="mb-1 block text-xs font-medium text-slate-600">Key name</label>
          <input name="name" required placeholder="e.g. production-backend" className={inputClass} />
        </div>
        <button disabled={pending} className={buttonClass}>{pending ? "Creating…" : "Create API key"}</button>
      </form>
      {state.error && <p className="text-sm text-red-600">{state.error}</p>}
      {state.apiKey && (
        <div className="rounded-lg border border-amber-300 bg-amber-50 p-4">
          <p className="text-sm font-medium text-amber-900">Copy this key now - it will never be shown again.</p>
          <div className="mt-2 flex flex-wrap items-center gap-2">
            <code className="break-all rounded bg-white px-2 py-1 text-sm">{state.apiKey}</code>
            <button
              type="button"
              className={secondaryButtonClass}
              onClick={() => navigator.clipboard.writeText(state.apiKey!).then(() => setCopied(true))}
            >
              {copied ? "Copied" : "Copy"}
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
