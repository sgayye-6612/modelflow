"use client";

import { Bar, BarChart, CartesianGrid, Legend, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";

import type { DailyUsage } from "@/lib/types";

export function RequestsChart({ data }: { data: DailyUsage[] }) {
  const rows = data.map((d) => ({ ...d, ok: d.requests - d.errors - d.rejected }));
  return (
    <ResponsiveContainer width="100%" height={260}>
      <BarChart data={rows} margin={{ top: 8, right: 8, left: -16, bottom: 0 }}>
        <CartesianGrid strokeDasharray="3 3" vertical={false} stroke="#e2e8f0" />
        <XAxis dataKey="day" tick={{ fontSize: 12 }} />
        <YAxis allowDecimals={false} tick={{ fontSize: 12 }} />
        <Tooltip />
        <Legend wrapperStyle={{ fontSize: 12 }} />
        <Bar dataKey="ok" name="Success" stackId="a" fill="#10b981" isAnimationActive={false} maxBarSize={48} />
        <Bar dataKey="errors" name="Errors" stackId="a" fill="#ef4444" isAnimationActive={false} maxBarSize={48} />
        <Bar dataKey="rejected" name="Rejected" stackId="a" fill="#f59e0b" isAnimationActive={false} maxBarSize={48} />
      </BarChart>
    </ResponsiveContainer>
  );
}

export function CostChart({ data }: { data: DailyUsage[] }) {
  return (
    <ResponsiveContainer width="100%" height={260}>
      <LineChart data={data} margin={{ top: 8, right: 8, left: 0, bottom: 0 }}>
        <CartesianGrid strokeDasharray="3 3" vertical={false} stroke="#e2e8f0" />
        <XAxis dataKey="day" tick={{ fontSize: 12 }} />
        <YAxis width={80} tick={{ fontSize: 12 }} tickFormatter={(v: number) => `$${v}`} />
        <Tooltip formatter={(v) => `$${Number(v).toFixed(6)}`} />
        <Line type="monotone" dataKey="cost_usd" name="Cost (USD)" stroke="#2563eb" strokeWidth={2} dot={data.length < 4} isAnimationActive={false} />
      </LineChart>
    </ResponsiveContainer>
  );
}
