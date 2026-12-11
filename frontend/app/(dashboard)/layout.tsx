import Link from "next/link";

import { adminApi } from "@/lib/api";
import { logout } from "../login/actions";

const NAV = [
  { href: "/", label: "Overview" },
  { href: "/teams", label: "Teams & keys" },
  { href: "/providers", label: "Providers" },
  { href: "/logs", label: "Request logs" },
  { href: "/audit", label: "Audit log" },
];

export default async function DashboardLayout({ children }: { children: React.ReactNode }) {
  // Redirects to /login if there's no valid session
  const me = await adminApi<{ email: string }>("/admin/auth/me");

  return (
    <div className="flex min-h-screen">
      <aside className="hidden w-56 shrink-0 border-r border-slate-200 bg-white md:flex md:flex-col">
        <div className="px-5 py-5">
          <p className="text-lg font-semibold">ModelFlow</p>
          <p className="text-xs text-slate-500">LLM gateway admin</p>
        </div>
        <nav className="flex-1 space-y-1 px-3">
          {NAV.map((item) => (
            <Link key={item.href} href={item.href}
              className="block rounded-lg px-3 py-2 text-sm font-medium text-slate-700 hover:bg-slate-100">
              {item.label}
            </Link>
          ))}
        </nav>
        <div className="border-t border-slate-200 px-5 py-4">
          <p className="truncate text-xs text-slate-500">{me.email}</p>
          <form action={logout}>
            <button className="mt-2 text-sm font-medium text-slate-700 hover:text-red-600">Sign out</button>
          </form>
        </div>
      </aside>
      <div className="flex-1">
        <nav className="flex gap-3 overflow-x-auto border-b border-slate-200 bg-white px-4 py-3 md:hidden">
          {NAV.map((item) => (
            <Link key={item.href} href={item.href} className="whitespace-nowrap text-sm font-medium text-slate-700">
              {item.label}
            </Link>
          ))}
        </nav>
        <main className="mx-auto max-w-7xl px-4 py-8 md:px-8">{children}</main>
      </div>
    </div>
  );
}
