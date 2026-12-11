import { Badge, Card, Empty, PageHeader, Table, Td, secondaryButtonClass } from "@/components/ui";
import { adminApi } from "@/lib/api";
import { usd } from "@/lib/format";
import type { Deployment, Provider } from "@/lib/types";
import { resetCircuit } from "./actions";
import { ProviderKeyForm } from "./provider-key-form";

export const dynamic = "force-dynamic";

const CIRCUIT: Record<Deployment["circuit"], { color: "green" | "yellow" | "red"; label: string }> = {
  closed: { color: "green", label: "closed (healthy)" },
  half_open: { color: "yellow", label: "half-open (probing)" },
  open: { color: "red", label: "open (skipped)" },
};

export default async function ProvidersPage() {
  const { providers } = await adminApi<{ providers: Provider[] }>("/admin/providers");
  return (
    <>
      <PageHeader title="Providers" subtitle="Circuit-breaker state, prices and API keys. Keys are write-only: only the last 4 characters are ever shown." />
      {providers.length === 0 && <Empty>No providers - enable them in config/providers.yaml and run sync_config</Empty>}
      <div className="space-y-6">
        {providers.map((p) => (
          <Card key={p.name}>
            <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
              <div className="flex items-center gap-3">
                <h2 className="text-lg font-semibold">{p.name}</h2>
                <Badge color={p.enabled ? "green" : "gray"}>{p.enabled ? "enabled" : "disabled"}</Badge>
                {p.name === "fake" && <Badge color="blue">SIMULATED</Badge>}
              </div>
              <code className="text-xs text-slate-500">{p.base_url}</code>
            </div>
            {p.requires_api_key && (
              <div className="mb-4 rounded-lg bg-slate-50 p-3">
                <p className="mb-2 text-sm text-slate-600">
                  API key: {p.api_key_hint ? <code>{p.api_key_hint}</code> : <span className="text-red-600">not set</span>}
                </p>
                <ProviderKeyForm provider={p.name} />
              </div>
            )}
            <Table head={["Deployment", "Provider model", "Circuit", "Price in / out (per 1M tokens)", "Timeout", ""]}>
              {p.deployments.map((d) => (
                <tr key={d.id}>
                  <Td className="font-medium">{d.name}</Td>
                  <Td><code className="text-xs">{d.provider_model}</code></Td>
                  <Td><Badge color={CIRCUIT[d.circuit].color}>{CIRCUIT[d.circuit].label}</Badge></Td>
                  <Td>{usd(d.price_input_per_mtok_usd, 2)} / {usd(d.price_output_per_mtok_usd, 2)}</Td>
                  <Td>{d.timeout_ms / 1000}s</Td>
                  <Td>
                    {d.circuit !== "closed" && (
                      <form action={resetCircuit}>
                        <input type="hidden" name="deployment_id" value={d.id} />
                        <button className={secondaryButtonClass}>Reset circuit</button>
                      </form>
                    )}
                  </Td>
                </tr>
              ))}
            </Table>
          </Card>
        ))}
      </div>
    </>
  );
}
