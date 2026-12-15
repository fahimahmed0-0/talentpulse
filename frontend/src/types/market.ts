export type RoleFamily = "SWE / Full-Stack" | "AI / ML" | "Data / Cloud";
export type MarketRegion = "India" | "Global";
export type CurrencyCode = "USD" | "INR";

export interface RoleFamilySummary {
  role_family: RoleFamily;
  open_jobs: number;
  remote_jobs: number;
  companies_count?: number;
  n_salaries?: number;
  disclosure_rate?: number;
  median_salary_usd?: number | null;
  median_salary_inr?: number | null;
}

export interface RegionSummary {
  region: MarketRegion;
  open_jobs: number;
  remote_jobs: number;
  companies_count?: number;
  n_salaries?: number;
  disclosure_rate?: number;
  median_salary_usd?: number | null;
  median_salary_inr?: number | null;
}

export interface RoleRegionSummary {
  role_family: RoleFamily;
  region: MarketRegion;
  open_jobs: number;
  remote_jobs: number;
  companies_count?: number;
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
    by_role_region?: RoleRegionSummary[];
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
  registry_health?: {
    total_boards: number;
    ok_boards: number;
    dead_tokens: Array<Record<string, string>>;
    zero_job_tokens: Array<Record<string, string>>;
    error_tokens: Array<Record<string, string>>;
  };
  attributions?: AttributionLink[];
  sources: Record<string, SourceSyncStatus>;
}

export interface SkillDemandItem {
  canonical_skill: string;
  skill_category: string;
  job_count: number;
  share_pct: number;
  india_jobs: number;
  global_jobs: number;
  india_share_pct: number;
  global_share_pct: number;
  swe_jobs: number;
  ai_ml_jobs: number;
  data_cloud_jobs: number;
  india_swe_jobs?: number;
  india_ai_ml_jobs?: number;
  india_data_cloud_jobs?: number;
  global_swe_jobs?: number;
  global_ai_ml_jobs?: number;
  global_data_cloud_jobs?: number;
  n_salaries: number;
  median_salary_usd: number | null;
  median_salary_inr: number | null;
  india_n_salaries?: number;
  india_median_salary_usd?: number | null;
  india_median_salary_inr?: number | null;
  global_n_salaries?: number;
  global_median_salary_usd?: number | null;
  global_median_salary_inr?: number | null;
  swe_n_salaries?: number;
  swe_median_salary_usd?: number | null;
  swe_median_salary_inr?: number | null;
  ai_ml_n_salaries?: number;
  ai_ml_median_salary_usd?: number | null;
  ai_ml_median_salary_inr?: number | null;
  data_cloud_n_salaries?: number;
  data_cloud_median_salary_usd?: number | null;
  data_cloud_median_salary_inr?: number | null;
  global_swe_n_salaries?: number;
  global_swe_median_salary_usd?: number | null;
  global_swe_median_salary_inr?: number | null;
  global_ai_ml_n_salaries?: number;
  global_ai_ml_median_salary_usd?: number | null;
  global_ai_ml_median_salary_inr?: number | null;
  global_data_cloud_n_salaries?: number;
  global_data_cloud_median_salary_usd?: number | null;
  global_data_cloud_median_salary_inr?: number | null;
  delta_30d_pct: number | null;
}

export interface SkillDemandPayload {
  generated_at: string;
  min_segment_n: number;
  total_open_jobs: number;
  segment_totals?: {
    overall: number;
    by_region: Record<string, number>;
    by_role_family: Record<string, number>;
    by_role_region: Record<string, number>;
  };
  skill_count: number;
  skills: SkillDemandItem[];
}

export interface SkillGraphNode {
  id: string;
  label: string;
  category: string;
  job_count: number;
  median_salary_usd: number | null;
  cluster: number;
  centrality: number;
  degree: number;
}

export interface SkillGraphLink {
  source: string;
  target: string;
  co_count: number;
  npmi: number;
}

export interface SkillGraphPayload {
  generated_at: string;
  min_co_occurrence: number;
  n_jobs_with_skills: number;
  node_count: number;
  edge_count: number;
  community_count: number;
  nodes: SkillGraphNode[];
  links: SkillGraphLink[];
}

export interface CompanyVelocityItem {
  company_raw: string;
  company_domain: string;
  primary_region: MarketRegion;
  open_roles: number;
  india_roles: number;
  global_roles: number;
  fresh_roles: number;
  watch_roles: number;
  stale_roles: number;
  avg_days_open: number;
  max_days_open: number;
  repost_rate: number;
  avg_edit_count: number;
  pct_missing_salary: number;
  avg_skill_count: number;
  avg_staleness_score: number;
  by_region?: Partial<
    Record<
      MarketRegion,
      {
        open_roles: number;
        fresh_roles: number;
        watch_roles: number;
        stale_roles: number;
        avg_days_open: number;
        max_days_open: number;
        repost_rate: number;
        avg_edit_count: number;
        pct_missing_salary: number;
        avg_skill_count: number;
        avg_staleness_score: number;
      }
    >
  >;
}

export interface VelocitySummarySlice {
  total_open_roles: number;
  total_companies: number;
  fresh_roles: number;
  watch_roles: number;
  stale_roles: number;
  avg_staleness_score: number;
}

export interface CompanyVelocityPayload {
  generated_at: string;
  history_start_date: string | null;
  history_days: number;
  methodology_note: string;
  summary: VelocitySummarySlice;
  region_summaries?: Record<string, VelocitySummarySlice>;
  companies: CompanyVelocityItem[];
}

export interface ModelEvalMetrics {
  rmse_log: number;
  mae_log: number;
  r2_log: number;
  rmse_usd: number;
  mae_usd: number;
}

export interface SkillAssociationItem {
  canonical_skill: string;
  skill_category: string;
  association_pct: number;
  ridge_association_pct: number;
  log_effect: number;
  n_salaried_jobs: number;
  open_job_count: number;
  raw_median_usd: number | null;
}

export interface SegmentBaselineItem {
  segment: string;
  n_salaries: number;
  median_usd: number | null;
  p10_usd?: number | null;
  p25_usd?: number | null;
  p75_usd?: number | null;
  p90_usd?: number | null;
}

export interface SalaryModelPayload {
  generated_at: string;
  target: string;
  cv_strategy: string;
  n_training_rows: number;
  n_company_groups: number;
  n_skill_features: number;
  baseline_median_usd: number;
  chosen_model: "ridge" | "lightgbm";
  effect_method: string;
  methodology_note: string;
  models: {
    ridge: ModelEvalMetrics;
    lightgbm: ModelEvalMetrics;
  };
  categories: {
    role_family: RoleFamily[];
    seniority: string[];
    region: MarketRegion[];
    work_mode: string[];
  };
  top_skills: string[];
  skill_associations: SkillAssociationItem[];
  top_positive_skills: SkillAssociationItem[];
  top_negative_skills: SkillAssociationItem[];
  segment_baselines: Record<string, SegmentBaselineItem[]>;
}

export interface JobExplorerRow {
  source: string;
  source_job_id: string;
  company_raw: string;
  company_domain: string;
  title_raw: string;
  role_family: RoleFamily;
  seniority: string;
  region: MarketRegion;
  country: string | null;
  city: string | null;
  work_mode: string;
  remote_eligible_india: string;
  salary_mid_usd: number | null;
  salary_mid_inr: number | null;
  salary_currency_orig: string | null;
  skills: string[];
  skill_count: number;
  days_open: number;
  repost_count: number;
  staleness_score: number;
  apply_url: string;
}

export interface ApiHealthResponse {
  status: string;
  artifact_date: string | null;
  loaded_jobs: number;
  loaded_embeddings: number;
  salary_model_loaded: boolean;
  chosen_salary_model: string | null;
  llm_configured: boolean;
  llm_model?: string | null;
}

export interface SalarySimulateRequest {
  role_family: RoleFamily;
  seniority: string;
  region: MarketRegion;
  work_mode: string;
  skills: string[];
}

export interface SalarySimulateResponse {
  point_estimate_usd: number;
  low_estimate_usd: number;
  high_estimate_usd: number;
  point_estimate_inr: number | null;
  low_estimate_inr: number | null;
  high_estimate_inr: number | null;
  inr_per_usd: number | null;
  chosen_model: string;
  cv_rmse_log: number;
  n_training_rows: number;
  segment_n_salaries: number | null;
  region_n_salaries?: number | null;
  is_region_extrapolated?: boolean;
  matched_skills: string[];
  matched_skill_associations: Array<{ canonical_skill: string; association_pct: number }>;
  sample_size_note: string;
  disclaimer: string;
}

export interface GhostAnalyzeRequest {
  title: string;
  company?: string;
  description: string;
  salary_disclosed: boolean;
  days_open: number;
  repost_count: number;
  edit_count: number;
}

export interface GhostAnalyzeResponse {
  staleness_score: number;
  staleness_band: "fresh" | "watch" | "stale";
  word_count: number;
  reasons: string[];
  extracted_skills: string[];
  seen_before_count: number;
  history_matches: Array<{
    source: string;
    source_job_id: string;
    company_raw: string;
    title_raw: string;
    region: string;
    days_open: number;
    repost_count: number;
    staleness_score: number;
    apply_url: string;
  }>;
  company_velocity: CompanyVelocityItem | null;
  methodology_note: string;
}

export interface MatchedJobItem {
  source: string;
  source_job_id: string;
  company_raw: string;
  title_raw: string;
  role_family: string;
  seniority: string;
  region: string;
  work_mode: string;
  salary_mid_usd: number | null;
  salary_mid_inr: number | null;
  staleness_score: number;
  apply_url: string;
  matched_skills: string[];
  missing_skills: string[];
  snippet_preview: string;
  rrf_score: number;
  dense_similarity: number;
}

export interface SkillGapItem {
  canonical_skill: string;
  skill_category: string;
  open_jobs: number;
  market_share_pct: number;
  association_pct: number | null;
}

export interface ResumeMatchResponse {
  redaction_counts: Record<string, number>;
  redacted_text?: string | null;
  extracted_skills: string[];
  target_role_family: string | null;
  matched_jobs: MatchedJobItem[];
  skill_gaps: SkillGapItem[];
}

export type HypeQuadrant =
  | "Core Standard"
  | "Silent Workhorse"
  | "Early Hype"
  | "Niche Specialist";

export interface HypeVsHiringItem {
  canonical_skill: string;
  skill_category: string;
  open_jobs: number;
  share_pct: number;
  n_salaries: number;
  median_salary_usd: number | null;
  pypi_package: string | null;
  npm_package: string | null;
  github_repo: string | null;
  pypi_downloads_30d: number | null;
  npm_downloads_30d: number | null;
  ecosystem_downloads_30d: number;
  github_stars: number | null;
  hype_score: number;
  hiring_score: number;
  quadrant: HypeQuadrant;
}

export interface HypeVsHiringPayload {
  generated_at: string;
  github_authenticated: boolean;
  github_rate_limited: boolean;
  tracked_skill_count: number;
  hype_median: number;
  hiring_median: number;
  telemetry_sources: string[];
  methodology_note: string;
  items: HypeVsHiringItem[];
}

export interface IndiaSurveyBucket {
  segment: string;
  n_responses: number;
  masked: boolean;
  p25_lpa: number | null;
  p50_lpa: number | null;
  p75_lpa: number | null;
}

export interface IndiaSurveyBenchmarkPayload {
  generated_at: string;
  source_name: string;
  source_url: string;
  archive_csv_url: string;
  license: string;
  license_url: string;
  survey_year: number;
  min_segment_n: number;
  total_india_employed: number;
  overall: IndiaSurveyBucket;
  by_experience: IndiaSurveyBucket[];
  by_track: IndiaSurveyBucket[];
  methodology_note: string;
}
