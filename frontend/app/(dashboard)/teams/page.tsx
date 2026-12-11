import Link from "next/link";

import { Badge, Card, Empty, PageHeader, Table, Td } from "@/components/ui";
import { adminApi } from "@/lib/api";
import { num, usd } from "@/lib/format";
import type { Team } from "@/lib/types";
import { CreateTeamForm } from "./team-forms";

export const dynamic = "force-dynamic";

function BudgetBar({ team }: { team: Team }) {
  if (team.monthly_budget_usd == null) return <span className="text-slate-400">no budget</span>;
  const pct = team.monthly_budget_usd > 0 ? Math.min(100, (team.spent_this_month_usd / team.monthly_budget_usd) * 100) : 100;
  const color = pct >= 90 ? "bg-red-500" : pct >= 70 ? "bg-amber-500" : "bg-emerald-500";
  return (
    <div className="w-40">
      <div className="h-2 rounded-full bg-slate-100"><div className={`h-2 rounded-full ${color}`} style={{ width: `${pct}%` }} /></div>
      <p className="mt-1 text-xs text-slate-500">{usd(team.spent_this_month_usd)} of {usd(team.monthly_budget_usd, 2)}</p>
    </div>
  );
}

export default async function TeamsPage() {
  const { teams } = await adminApi<{ teams: Team[] }>("/admin/teams");
  return (
    <>
      <PageHeader title="Teams & keys" subtitle="Each team has its own rate limits, monthly budget and API keys" />
      <Card title="Create team" className="mb-6"><CreateTeamForm /></Card>
      <Card>
        {teams.length ? (
          <Table head={["Team", "Status", "Limits", "Budget this month", "Keys", ""]}>
            {teams.map((t) => (
              <tr key={t.id}>
                <Td className="font-medium">{t.name}</Td>
                <Td><Badge color={t.status === "active" ? "green" : "red"}>{t.status}</Badge></Td>
                <Td className="text-slate-600">{num(t.rpm_limit)} req/min · {num(t.tpm_limit)} tok/min</Td>
                <Td><BudgetBar team={t} /></Td>
                <Td>{t.active_keys}</Td>
                <Td><Link href={`/teams/${t.id}`} className="text-sm font-medium text-blue-600 hover:underline">Manage →</Link></Td>
              </tr>
            ))}
          </Table>
        ) : <Empty>No teams yet</Empty>}
      </Card>
    </>
  );
}
