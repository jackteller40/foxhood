"use client";

import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { money } from "@/lib/today";

const label = (ym: string) => {
  const [y, m] = ym.split("-").map(Number);
  return new Date(y, m - 1, 1).toLocaleDateString("en-US", { month: "short", year: "2-digit" });
};

// Spending per month for the last year (transfers, card payments and income left out).
export function SpendingChart({ months }: { months: { group: string; total: number }[] }) {
  if (months.length === 0) return <p className="text-ink-muted">No spending yet.</p>;
  return (
    <div className="h-56 w-full">
      <ResponsiveContainer>
        <BarChart data={months} margin={{ top: 8, right: 0, left: 0, bottom: 0 }}>
          <CartesianGrid vertical={false} stroke="var(--color-rule)" />
          <XAxis dataKey="group" tickFormatter={label} tickLine={false} axisLine={false} fontSize={12} />
          <YAxis tickFormatter={(n: number) => (n >= 1000 ? `$${Math.round(n / 1000)}k` : `$${n}`)} tickLine={false} axisLine={false} width={44} fontSize={12} />
          <Tooltip
            cursor={{ fill: "var(--color-muted)" }}
            formatter={(v) => [money(Number(v)), "Spent"]}
            labelFormatter={(l) => label(String(l))}
            contentStyle={{ borderRadius: 8, border: "1px solid var(--color-rule-strong)", background: "var(--color-paper-raised)" }}
          />
          <Bar dataKey="total" fill="var(--color-ink)" radius={[3, 3, 0, 0]} />
        </BarChart>
      </ResponsiveContainer>
    </div>
  );
}
