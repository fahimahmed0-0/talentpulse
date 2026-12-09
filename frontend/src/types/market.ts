export type RoleFamily = "SWE / Full-Stack" | "AI / ML" | "Data / Cloud";
export type MarketRegion = "India" | "Global";

export interface RoleFamilySummary {
  role_family: RoleFamily;
  open_jobs: number;
  remote_jobs: number;
}

export interface RegionSummary {
  region: MarketRegion;
  open_jobs: number;
  remote_jobs: number;
}

export interface DailySeriesPoint {
  metric_date: string;
  role_family: RoleFamily;
  region: MarketRegion;
  open_jobs: number;
  remote_jobs: number;
  companies_count: number;
}

export interface MarketPulsePayload {
  run_date: string;
  history_start_date: string;
  summary: {
    total_open_jobs: number;
    remote_jobs: number;
    companies_count: number;
    by_role_family: RoleFamilySummary[];
    by_region: RegionSummary[];
  };
  daily_series: DailySeriesPoint[];
}

export interface SourceSyncStatus {
  status: "ok" | "partial" | "error";
  row_count: number;
  error_count: number;
}

export interface SyncMetaPayload {
  run_date: string;
  ingested_at: string;
  history_start_date: string;
  total_bronze_rows: number;
  total_open_target_jobs: number;
  sources: Record<string, SourceSyncStatus>;
}
