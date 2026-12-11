export type Overview = {
  last_24h: {
    requests: number;
    success: number;
    errors: number;
    rejected: number;
    success_rate_pct: number | null;
    fallbacks: number;
    tokens: number;
    latency_p50_ms: number | null;
    latency_p95_ms: number | null;
  };
  spend_this_month_usd: number;
};

export type Team = {
  id: string;
  name: string;
  status: "active" | "suspended";
  rpm_limit: number;
  tpm_limit: number;
  monthly_budget_usd: number | null;
  spent_this_month_usd: number;
  active_keys: number;
  created_at: string | null;
};

export type ApiKey = {
  id: string;
  name: string;
  prefix: string;
  status: "active" | "revoked";
  created_at: string | null;
  revoked_at: string | null;
};

export type Deployment = {
  id: string;
  name: string;
  provider_model: string;
  enabled: boolean;
  timeout_ms: number;
  circuit: "closed" | "half_open" | "open";
  price_input_per_mtok_usd: number | null;
  price_output_per_mtok_usd: number | null;
};

export type Provider = {
  name: string;
  base_url: string;
  enabled: boolean;
  requires_api_key: boolean;
  api_key_hint: string | null;
  deployments: Deployment[];
};

export type DailyUsage = {
  day: string;
  requests: number;
  errors: number;
  rejected: number;
  fallbacks: number;
  input_tokens: number;
  output_tokens: number;
  cost_usd: number;
};

export type Usage = {
  days: number;
  daily: DailyUsage[];
  by_team: { team: string; requests: number; cost_usd: number }[];
  by_deployment: { deployment: string; requests: number; cost_usd: number; tokens: number }[];
};

export type LogEntry = {
  id: string;
  created_at: string;
  team: string | null;
  model: string;
  served_by: string | null;
  status: "success" | "error" | "rejected";
  http_status: number;
  error_code: string | null;
  input_tokens: number;
  output_tokens: number;
  cost_usd: number;
  latency_ms: number;
  fallback_used: boolean;
  attempts: { deployment: string | null; attempt_no: number; outcome: string; error_class: string | null; latency_ms: number }[];
};

export type AuditEntry = {
  at: string;
  admin: string | null;
  action: string;
  entity: string;
  entity_id: string | null;
  details: string | null;
};
