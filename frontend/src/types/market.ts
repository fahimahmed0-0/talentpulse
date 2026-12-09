export type RoleFamily = "SWE / Full-Stack" | "AI / ML" | "Data / Cloud";
export type MarketRegion = "India" | "Global";

export interface RoleFamilySummary {
  role_family: RoleFamily;
  open_jobs: number;
  remote_jobs: number;
  n_salaries?: number;
  disclosure_rate?: number;
  median_salary_usd?: number | null;
  median_salary_inr?: number | null;
}

export interface RegionSummary {
  region: MarketRegion;
  open_jobs: number;
  remote_jobs: number;
  n_salaries?: number;
  disclosure_rate?: number;
  median_salary_usd?: number | null;
  median_salary_inr?: number | null;
}

export interface DailySeriesPoint {
  metric_date: string;
  role_family: RoleFamily;
  region: MarketRegion;
  open_jobs: number;
  remote_jobs: number;
  companies_count: number;
  n_salaries?: number;
  disclosure_rate?: number;
  median_salary_usd?: number | null;
  median_salary_inr?: number | null;
  remote_eligible_india_share?: number;
}

export interface MarketPulsePayload {
  run_date: string;
  history_start_date: string;
  min_segment_n?: number;
  summary: {
    total_open_jobs: number;
    remote_jobs: number;
    companies_count: number;
    n_salaries?: number;
    disclosure_rate?: number;
    median_salary_usd?: number | null;
    median_salary_inr?: number | null;
    by_role_family: RoleFamilySummary[];
    by_region: RegionSummary[];
  };
  daily_series: DailySeriesPoint[];
}

export interface SourceSyncStatus {
  status: "ok" | "partial" | "skipped" | "error";
  row_count: number;
  error_count: number;
}

export interface AttributionLink {
  name: string;
  url: string;
}

export interface SyncMetaPayload {
  run_date: string;
  ingested_at: string;
  history_start_date: string;
  total_bronze_rows: number;
  total_open_target_jobs: number;
  fx?: {
    source: string;
    date: string;
    inr_per_usd?: number | null;
  } | null;
  attributions?: AttributionLink[];
  sources: Record<string, SourceSyncStatus>;
}
