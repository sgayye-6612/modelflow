import { Card, Empty, PageHeader, Table, Td } from "@/components/ui";
import { adminApi } from "@/lib/api";
import { dateTime } from "@/lib/format";
import type { AuditEntry } from "@/lib/types";

export const dynamic = "force-dynamic";

export default async function AuditPage() {
  const { entries } = await adminApi<{ entries: AuditEntry[] }>("/admin/audit?limit=100");
  return (
    <>
      <PageHeader title="Audit log" subtitle="Every change made in this dashboard" />
      <Card>
        {entries.length ? (
          <Table head={["When", "Admin", "Action", "Details"]}>
            {entries.map((e, i) => (
              <tr key={i}>
                <Td className="text-slate-500">{dateTime(e.at)}</Td>
                <Td>{e.admin ?? "—"}</Td>
                <Td><code className="text-xs">{e.action}</code></Td>
                <Td className="text-slate-600">{e.details}</Td>
              </tr>
            ))}
          </Table>
        ) : <Empty>No changes yet</Empty>}
      </Card>
    </>
  );
}
