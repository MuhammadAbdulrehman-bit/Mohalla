// Types mirror contracts/schemas.py (the FastAPI response models).
export interface AgentSnapshot {
  agent_id: number;
  role_key: string;
  name: string;
  status: "alive" | "arrested" | "dead" | "left_town";
  cash_cents: number;
  food_days_left: number;
  wellness: number;
  patience: number;
  is_ill: boolean;
  job_status: string;
  home_type: string;
  properties_owned: number;
  weekly_income_cents: number;
  cause_of_exit: string | null;
  persona_tag: string;
}

export interface PriceSnapshot {
  item: string;
  seller_role_key: string;
  wholesale_cents: number;
  price_cents: number;
  stock: number | null;
}

export interface TownSnapshot {
  day: number;
  running: boolean;
  agents: AgentSnapshot[];
  prices: PriceSnapshot[];
  money: { total_cents: number; source_cents: number; sink_cents: number; ok: boolean };
  alive_count: number;
  ending_label: string | null;
}

export interface OpenRequest {
  request_id: number;
  from_agent_id: number;
  kind: string;
  amount_cents: number;
  claimed_severity: number;
  reason: string;
  day_posted: number;
}

export interface WorldEvent {
  day: number;
  kind: string;
  agent_id: number | null;
  text: string;
  data: Record<string, unknown>;
}

export interface MetricsSnapshot {
  day: number;
  gini: number;
  top_wealth_share: number;
  alive_count: number;
  aid_given_cents: number;
  theft_attempts: number;
  evictions: number;
}
