import Link from "next/link";

import { Badge, Card, Empty, PageHeader, Table, Td } from "@/components/ui";
import { adminApi } from "@/lib/api";
import { dateTime, num, usd } from "@/lib/format";
import type { LogEntry } from "@/lib/types";

export const dynamic = "force-dynamic";
const PAGE_SIZE = 50;
const FILTERS = ["all", "success", "error", "rejected"] as const;

export default async function LogsPage({ searchParams }: { searchParams: Promise<{ status?: string; page?: string }> }) {
  const sp = await searchParams;
  const status = FILTERS.includes(sp.status as (typeof FILTERS)[number]) && sp.status !== "all" ? sp.status : undefined;
  const page = Math.max(1, Number(sp.page ?? 1) || 1);
  const qs = new URLSearchParams({ limit: String(PAGE_SIZE), offset: String((page - 1) * PAGE_SIZE) });
  if (status) qs.set("status", status);
  const { logs, total } = await adminApi<{ logs: LogEntry[]; total: number }>(`/admin/logs?${qs}`);
  const pages = Math.max(1, Math.ceil(total / PAGE_SIZE));
  const link = (s: string | undefined, p: number) => `/logs?${new URLSearchParams({ ...(s ? { status: s } : {}), page: String(p) })}`;

  return (
    <>
      <PageHeader title="Request logs" subtitle="Metadata only - prompts and answers are never stored">
        <div className="flex gap-2">
          {FILTERS.map((f) => (
            <Link key={f} href={link(f === "all" ? undefined : f, 1)}
              className={`rounded-lg px-3 py-1.5 text-sm font-medium ${(status ?? "all") === f ? "bg-slate-900 text-white" : "bg-white text-slate-700 ring-1 ring-slate-200"}`}>
              {f}
            </Link>
          ))}
        </div>
      </PageHeader>
      <Card>
        {logs.length ? (
          <Table head={["Time", "Team", "Model", "Served by", "Status", "Attempts", "Tokens in/out", "Cost", "Latency"]}>
            {logs.map((l) => (
              <tr key={l.id} className="align-top">
                <Td className="text-slate-500">{dateTime(l.created_at)}</Td>
                <Td>{l.team ?? "—"}</Td>
                <Td><code className="text-xs">{l.model}</code></Td>
                <Td>
                  {l.served_by ?? "—"} {l.fallback_used && <Badge color="yellow">fallback</Badge>}
                </Td>
                <Td>
                  <Badge color={l.status === "success" ? "green" : l.status === "rejected" ? "yellow" : "red"}>
                    {l.http_status} {l.error_code ?? l.status}
                  </Badge>
                </Td>
                <Td className="text-xs text-slate-600">
                  {l.attempts.length
                    ? l.attempts.map((a, i) => (
                        <div key={i}>{a.deployment}: {a.outcome}{a.error_class ? ` (${a.error_class})` : ""}</div>
                      ))
                    : "—"}
                </Td>
                <Td>{num(l.input_tokens)} / {num(l.output_tokens)}</Td>
                <Td>{usd(l.cost_usd, 6)}</Td>
                <Td>{l.latency_ms} ms</Td>
              </tr>
            ))}
          </Table>
        ) : <Empty>No requests match this filter</Empty>}
        <div className="mt-4 flex items-center justify-between text-sm text-slate-500">
          <span>{num(total)} requests · page {page} of {pages}</span>
          <div className="flex gap-3">
            {page > 1 && <Link href={link(status, page - 1)} className="font-medium text-blue-600">← Newer</Link>}
            {page < pages && <Link href={link(status, page + 1)} className="font-medium text-blue-600">Older →</Link>}
          </div>
        </div>
      </Card>
    </>
  );
}
