import "server-only";

import { cookies } from "next/headers";
import { redirect } from "next/navigation";

/**
 * Server-side helper for calling the ModelFlow admin API.
 * The admin token lives in an httpOnly cookie: browser JavaScript can never read it,
 * and the backend URL is never exposed to the browser.
 */
export const SESSION_COOKIE = "mf_admin";
const API_URL = process.env.MODELFLOW_API_URL ?? "http://localhost:8000";

export class ApiError extends Error {
  constructor(public status: number, public code: string, message: string) {
    super(message);
  }
}

export async function rawApi(path: string, init: RequestInit = {}, token?: string): Promise<Response> {
  return fetch(`${API_URL}${path}`, {
    ...init,
    cache: "no-store",
    headers: {
      "Content-Type": "application/json",
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
      ...(init.headers ?? {}),
    },
  });
}

export async function adminApi<T>(path: string, init: RequestInit = {}): Promise<T> {
  const token = (await cookies()).get(SESSION_COOKIE)?.value;
  if (!token) redirect("/login");

  const res = await rawApi(path, init, token);
  if (res.status === 401) redirect("/login?expired=1");

  const body = await res.json().catch(() => ({}));
  if (!res.ok) {
    const err = body?.error ?? {};
    throw new ApiError(res.status, err.code ?? "error", err.message ?? `Request failed (${res.status})`);
  }
  return body as T;
}
