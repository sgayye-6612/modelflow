import { LoginForm } from "./login-form";

export default async function LoginPage({ searchParams }: { searchParams: Promise<{ expired?: string }> }) {
  const { expired } = await searchParams;
  return (
    <main className="flex min-h-screen items-center justify-center px-4">
      <div className="w-full max-w-sm rounded-2xl border border-slate-200 bg-white p-8 shadow-sm">
        <h1 className="text-xl font-semibold">ModelFlow Admin</h1>
        <p className="mb-6 mt-1 text-sm text-slate-500">Sign in to manage teams, keys and providers.</p>
        {expired && (
          <p className="mb-4 rounded-lg bg-amber-50 px-3 py-2 text-sm text-amber-800">Your session expired. Please sign in again.</p>
        )}
        <LoginForm />
      </div>
    </main>
  );
}
