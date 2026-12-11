import { Card, PageHeader, Stat, Table, Td, Empty } from "@/components/ui";
import { CostChart, RequestsChart } from "@/components/usage-chart";
import { adminApi } from "@/lib/api";
import { num, usd } from "@/lib/format";
import type { Overview, Usage } from "@/lib/types";

export const dynamic = "force-dynamic";

export default async function OverviewPage() {
  const [overview, usage] = await Promise.all([
    adminApi<Overview>("/admin/overview"),
    adminApi<Usage>("/admin/usage?days=14"),
  ]);
  const o = overview.last_24h;

  return (
    <>
      <PageHeader title="Overview" subtitle="Last 24 hours unless stated otherwise" />
      <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
        <Stat label="Requests" value={num(o.requests)} hint={`${num(o.rejected)} rejected by limits`} />
        <Stat label="Success rate" value={o.success_rate_pct == null ? "—" : `${o.success_rate_pct}%`} hint="of requests sent to providers" />
        <Stat label="Latency p50 / p95" value={o.latency_p50_ms == null ? "—" : `${o.latency_p50_ms} / ${o.latency_p95_ms} ms`} />
        <Stat label="Spend this month" value={usd(overview.spend_this_month_usd)} hint={`${num(o.fallbacks)} fallbacks in 24h`} />
      </div>

      <div className="mt-6 grid gap-6 lg:grid-cols-2">
        <Card title="Requests per day (14 days)">
          {usage.daily.length ? <RequestsChart data={usage.daily} /> : <Empty>No traffic yet</Empty>}
        </Card>
        <Card title="Estimated cost per day">
          {usage.daily.length ? <CostChart data={usage.daily} /> : <Empty>No traffic yet</Empty>}
        </Card>
      </div>

      <div className="mt-6 grid gap-6 lg:grid-cols-2">
        <Card title="By deployment (14 days)">
          {usage.by_deployment.length ? (
            <Table head={["Deployment", "Requests", "Tokens", "Cost"]}>
              {usage.by_deployment.map((d) => (
                <tr key={d.deployment}>
                  <Td className="font-medium">{d.deployment}</Td>
                  <Td>{num(d.requests)}</Td>
                  <Td>{num(d.tokens)}</Td>
                  <Td>{usd(d.cost_usd, 6)}</Td>
                </tr>
              ))}
            </Table>
          ) : <Empty>No traffic yet</Empty>}
        </Card>
        <Card title="By team (14 days)">
          {usage.by_team.length ? (
            <Table head={["Team", "Requests", "Cost"]}>
              {usage.by_team.map((t) => (
                <tr key={t.team}>
                  <Td className="font-medium">{t.team}</Td>
                  <Td>{num(t.requests)}</Td>
                  <Td>{usd(t.cost_usd, 6)}</Td>
                </tr>
              ))}
            </Table>
          ) : <Empty>No traffic yet</Empty>}
        </Card>
      </div>
    </>
  );
}
