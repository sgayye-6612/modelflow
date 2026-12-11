"use server";

import { cookies } from "next/headers";
import { redirect } from "next/navigation";

import { SESSION_COOKIE, rawApi } from "@/lib/api";

export type LoginState = { error?: string; email?: string };

export async function login(_prev: LoginState, formData: FormData): Promise<LoginState> {
  const email = String(formData.get("email") ?? "").trim();
  const password = String(formData.get("password") ?? "");
  if (!email || !password) return { error: "Enter your email and password.", email };

  let res: Response;
  try {
    res = await rawApi("/admin/auth/login", { method: "POST", body: JSON.stringify({ email, password }) });
  } catch {
    return { error: "Can't reach the ModelFlow backend. Is it running?", email };
  }
  const body = await res.json().catch(() => ({}));
  if (!res.ok) return { error: body?.error?.message ?? "Login failed.", email };

  (await cookies()).set(SESSION_COOKIE, body.token, {
    httpOnly: true, // JavaScript in the browser can't read it (protects against XSS token theft)
    secure: process.env.NODE_ENV === "production", // HTTPS only in production
    sameSite: "lax",
    path: "/",
    expires: new Date(body.expires_at),
  });
  redirect("/");
}

export async function logout() {
  (await cookies()).delete(SESSION_COOKIE);
  redirect("/login");
}
