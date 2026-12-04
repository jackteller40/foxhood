import { errorMessage } from "@/lib/stream";

// Shapes of the owner-only /money API (see apps/api/app/routes/money.py and money/analysis.py).

export type MoneyItem = {
  id: string;
  institution: string;
  status: "ok" | "login_required" | "error";
  error_code: string | null;
  last_synced_at: string | null;
  accounts: { name: string; mask: string | null; type: string; subtype: string | null }[];
};

export type MoneyStatus = {
  available: boolean;
  can_connect: boolean;   // false on the demo account: its data is made up and it can't use Plaid
  demo: boolean;
  connections_used: number;
  connections_allowed: number;
  items: MoneyItem[];
};

export type BalanceRow = { institution: string; name: string; mask: string | null; subtype: string | null; balance: number };
export type CardRow = BalanceRow & {
  limit: number | null;
  purchase_apr: number | null;
  utilization_pct: number | null;
  minimum_payment: number | null;
  next_due: string | null;
  is_overdue: boolean | null;
};

export type Spending = {
  start: string;
  end: string;
  group_by: string;
  total_spent: number;
  income: number;
  groups: { group: string; total: number; transactions: number }[];
};

export type Txn = { date: string; merchant: string; amount: number; category: string; pending: boolean };

export type MoneyOverview = {
  balances: {
    cash: BalanceRow[];
    cards: CardRow[];
    loans: BalanceRow[];
    not_counted: BalanceRow[];
    total_cash: number;
    total_debt: number;
    investments: number;
    net_worth: number;
  };
  this_month: Spending;
  last_month: Spending;
  by_month: Spending;
  recent: Txn[];
  items: { id: string; institution: string; status: string; last_synced_at: string | null; accounts: number }[];
  demo: boolean;
};

export async function moneyCall<T>(path: string, method: "GET" | "POST" | "DELETE" = "GET", body?: unknown): Promise<{ data?: T; error?: string }> {
  try {
    const res = await fetch(`/api/foxhood/${path}`, {
      method,
      headers: body === undefined ? undefined : { "Content-Type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
    if (!res.ok) return { error: await errorMessage(res) };
    return { data: (await res.json()) as T };
  } catch {
    return { error: "Couldn't reach Foxhood. Check your connection and try again." };
  }
}
