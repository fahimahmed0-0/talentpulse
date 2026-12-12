import type { FilterRegion, FilterRole } from "@/components/layout/FilterContext";
import type { SkillDemandItem, SkillDemandPayload } from "@/types/market";

export interface SkillSliceMetrics {
  jobs: number;
  shareDenom: number;
  sharePct: number;
  nSalaries: number;
  medianUsd: number | null;
  medianInr: number | null;
  salaryMasked: boolean;
}

/**
 * Resolve exact job count, share denominator, and sample-gated median pay
 * for any combination of Track (`role`) x Region (`region`).
 *
 * Strictly prevents leaking Global medians into India or sub-slice views
 * when regional/track fields are sparse (< min_segment_n).
 */
export function getSkillSliceMetrics(
  skill: SkillDemandItem,
  demand: SkillDemandPayload,
  role: FilterRole,
  region: FilterRegion
): SkillSliceMetrics {
  const minN = demand.min_segment_n ?? 30;
  const totals = demand.segment_totals;

  let jobs = skill.job_count;
  let shareDenom = demand.total_open_jobs || 1;
  let nSalaries = skill.n_salaries;
  let medianUsd = skill.median_salary_usd;
  let medianInr = skill.median_salary_inr;

  if (region === "India") {
    shareDenom =
      role === "All"
        ? totals?.by_region?.India ?? 0
        : totals?.by_role_region?.[`${role}|India`] ?? 0;

    if (role === "All") {
      jobs = skill.india_jobs ?? 0;
      nSalaries = skill.india_n_salaries ?? 0;
      medianUsd = skill.india_median_salary_usd ?? null;
      medianInr = skill.india_median_salary_inr ?? null;
    } else if (role === "SWE / Full-Stack") {
      jobs = skill.india_swe_jobs ?? 0;
      nSalaries = Math.min(skill.india_n_salaries ?? 0, jobs);
      medianUsd = null;
      medianInr = null;
    } else if (role === "AI / ML") {
      jobs = skill.india_ai_ml_jobs ?? 0;
      nSalaries = Math.min(skill.india_n_salaries ?? 0, jobs);
      medianUsd = null;
      medianInr = null;
    } else {
      jobs = skill.india_data_cloud_jobs ?? 0;
      nSalaries = Math.min(skill.india_n_salaries ?? 0, jobs);
      medianUsd = null;
      medianInr = null;
    }

    // Never leak global salary into India if regional total < minN.
    if (nSalaries < minN) {
      medianUsd = null;
      medianInr = null;
    }
  } else if (region === "Global") {
    shareDenom =
      role === "All"
        ? totals?.by_region?.Global ?? 0
        : totals?.by_role_region?.[`${role}|Global`] ?? 0;

    if (role === "All") {
      jobs = skill.global_jobs ?? 0;
      nSalaries = skill.global_n_salaries ?? 0;
      medianUsd = skill.global_median_salary_usd ?? null;
      medianInr = skill.global_median_salary_inr ?? null;
    } else if (role === "SWE / Full-Stack") {
      jobs = skill.global_swe_jobs ?? 0;
      nSalaries = skill.global_swe_n_salaries ?? 0;
      medianUsd = skill.global_swe_median_salary_usd ?? null;
      medianInr = skill.global_swe_median_salary_inr ?? null;
    } else if (role === "AI / ML") {
      jobs = skill.global_ai_ml_jobs ?? 0;
      nSalaries = skill.global_ai_ml_n_salaries ?? 0;
      medianUsd = skill.global_ai_ml_median_salary_usd ?? null;
      medianInr = skill.global_ai_ml_median_salary_inr ?? null;
    } else {
      jobs = skill.global_data_cloud_jobs ?? 0;
      nSalaries = skill.global_data_cloud_n_salaries ?? 0;
      medianUsd = skill.global_data_cloud_median_salary_usd ?? null;
      medianInr = skill.global_data_cloud_median_salary_inr ?? null;
    }
  } else if (role !== "All") {
    shareDenom = totals?.by_role_family?.[role] ?? demand.total_open_jobs ?? 1;
    if (role === "SWE / Full-Stack") {
      jobs = skill.swe_jobs ?? 0;
      nSalaries = skill.swe_n_salaries ?? 0;
      medianUsd = skill.swe_median_salary_usd ?? null;
      medianInr = skill.swe_median_salary_inr ?? null;
    } else if (role === "AI / ML") {
      jobs = skill.ai_ml_jobs ?? 0;
      nSalaries = skill.ai_ml_n_salaries ?? 0;
      medianUsd = skill.ai_ml_median_salary_usd ?? null;
      medianInr = skill.ai_ml_median_salary_inr ?? null;
    } else {
      jobs = skill.data_cloud_jobs ?? 0;
      nSalaries = skill.data_cloud_n_salaries ?? 0;
      medianUsd = skill.data_cloud_median_salary_usd ?? null;
      medianInr = skill.data_cloud_median_salary_inr ?? null;
    }
  }

  const sharePct =
    role === "All" && region === "All"
      ? skill.share_pct
      : role === "All" && region === "India" && skill.india_share_pct != null
        ? skill.india_share_pct
        : role === "All" && region === "Global" && skill.global_share_pct != null
          ? skill.global_share_pct
          : shareDenom > 0
            ? jobs / shareDenom
            : 0;

  const salaryMasked = nSalaries < minN || medianUsd == null;

  return {
    jobs,
    shareDenom,
    sharePct,
    nSalaries,
    medianUsd: salaryMasked ? null : medianUsd,
    medianInr: salaryMasked ? null : medianInr,
    salaryMasked,
  };
}
