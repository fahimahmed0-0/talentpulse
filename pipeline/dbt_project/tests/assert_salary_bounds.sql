-- Ensure every extracted salary satisfies USD annualized bounds and ordering
SELECT source, source_job_id, salary_min_usd, salary_max_usd, salary_mid_usd, salary_mid_inr
FROM {{ ref('int_salaries_fx') }}
WHERE salary_mid_usd < 3000
   OR salary_mid_usd > 1500000
   OR salary_min_usd > salary_max_usd
   OR salary_mid_inr <= 0
