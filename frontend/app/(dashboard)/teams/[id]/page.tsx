import Link from "next/link";
import { notFound } from "next/navigation";

import { Badge, Card, Empty, PageHeader, Table, Td, dangerButtonClass } from "@/components/ui";
import { adminApi } from "@/lib/api";
import { dateTime } from "@/lib/format";
import type { ApiKey, Team } from "@/lib/types";
import { revokeKey } from "../actions";
import { CreateKeyForm, EditTeamForm } from "../team-forms";

export const dynamic = "force-dynamic";

export default async function TeamPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  const [{ teams }, { keys }] = await Promise.all([
    adminApi<{ teams: Team[] }>("/admin/teams"),
    adminApi<{ keys: ApiKey[] }>(`/admin/teams/${id}/keys`),
  ]);
  const team = teams.find((t) => t.id === id);
  if (!team) notFound();

  return (
    <>
      <Link href="/teams" className="text-sm text-slate-500 hover:underline">← All teams</Link>
      <PageHeader title={team.name} subtitle="Limits, budget and API keys for this team" />
      <Card title="Limits & budget" className="mb-6"><EditTeamForm team={team} /></Card>
      <Card title="API keys">
        <div className="mb-6"><CreateKeyForm teamId={team.id} /></div>
        {keys.length ? (
          <Table head={["Name", "Key", "Status", "Created", ""]}>
            {keys.map((k) => (
              <tr key={k.id}>
                <Td className="font-medium">{k.name}</Td>
                <Td><code className="text-xs">{k.prefix}…</code></Td>
                <Td><Badge color={k.status === "active" ? "green" : "gray"}>{k.status}</Badge></Td>
                <Td className="text-slate-500">{dateTime(k.created_at)}</Td>
                <Td>
                  {k.status === "active" && (
                    <form action={revokeKey}>
                      <input type="hidden" name="key_id" value={k.id} />
                      <input type="hidden" name="team_id" value={team.id} />
                      <button className={dangerButtonClass}>Revoke</button>
                    </form>
                  )}
                </Td>
              </tr>
            ))}
          </Table>
        ) : <Empty>No keys yet</Empty>}
      </Card>
    </>
  );
}
