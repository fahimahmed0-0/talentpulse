WITH open_jobs AS (
    SELECT
        j.source,
        j.source_job_id,
        j.role_family,
        j.region,
        s.salary_mid_usd,
        s.salary_mid_inr
    FROM {{ ref('int_deduped_jobs') }} AS j
    LEFT JOIN {{ ref('int_salaries_fx') }} AS s
        ON j.source = s.source
        AND j.source_job_id = s.source_job_id
    WHERE j.is_open = true
),
totals AS (
    SELECT
        COUNT(*) AS total_open_jobs,
        COUNT(*) FILTER (WHERE region = 'India') AS total_india_jobs,
        COUNT(*) FILTER (WHERE region = 'Global') AS total_global_jobs
    FROM open_jobs
),
skill_agg AS (
    SELECT
        k.canonical_skill,
        k.skill_category,
        COUNT(*) AS job_count,
        COUNT(*) FILTER (WHERE o.region = 'India') AS india_jobs,
        COUNT(*) FILTER (WHERE o.region = 'Global') AS global_jobs,
        COUNT(*) FILTER (WHERE o.role_family = 'SWE / Full-Stack') AS swe_jobs,
        COUNT(*) FILTER (WHERE o.role_family = 'AI / ML') AS ai_ml_jobs,
        COUNT(*) FILTER (WHERE o.role_family = 'Data / Cloud') AS data_cloud_jobs,
        COUNT(*) FILTER (WHERE o.region = 'India' AND o.role_family = 'SWE / Full-Stack') AS india_swe_jobs,
        COUNT(*) FILTER (WHERE o.region = 'India' AND o.role_family = 'AI / ML') AS india_ai_ml_jobs,
        COUNT(*) FILTER (WHERE o.region = 'India' AND o.role_family = 'Data / Cloud') AS india_data_cloud_jobs,
        COUNT(*) FILTER (WHERE o.region = 'Global' AND o.role_family = 'SWE / Full-Stack') AS global_swe_jobs,
        COUNT(*) FILTER (WHERE o.region = 'Global' AND o.role_family = 'AI / ML') AS global_ai_ml_jobs,
        COUNT(*) FILTER (WHERE o.region = 'Global' AND o.role_family = 'Data / Cloud') AS global_data_cloud_jobs,
        COUNT(o.salary_mid_usd) AS n_salaries,
        MEDIAN(o.salary_mid_usd) AS raw_median_usd,
        MEDIAN(o.salary_mid_inr) AS raw_median_inr,
        COUNT(o.salary_mid_usd) FILTER (WHERE o.region = 'India') AS india_n_salaries,
        MEDIAN(o.salary_mid_usd) FILTER (WHERE o.region = 'India') AS india_raw_median_usd,
        MEDIAN(o.salary_mid_inr) FILTER (WHERE o.region = 'India') AS india_raw_median_inr,
        COUNT(o.salary_mid_usd) FILTER (WHERE o.region = 'Global') AS global_n_salaries,
        MEDIAN(o.salary_mid_usd) FILTER (WHERE o.region = 'Global') AS global_raw_median_usd,
        MEDIAN(o.salary_mid_inr) FILTER (WHERE o.region = 'Global') AS global_raw_median_inr,
        COUNT(o.salary_mid_usd) FILTER (WHERE o.role_family = 'SWE / Full-Stack') AS swe_n_salaries,
        MEDIAN(o.salary_mid_usd) FILTER (WHERE o.role_family = 'SWE / Full-Stack') AS swe_raw_median_usd,
        MEDIAN(o.salary_mid_inr) FILTER (WHERE o.role_family = 'SWE / Full-Stack') AS swe_raw_median_inr,
        COUNT(o.salary_mid_usd) FILTER (WHERE o.role_family = 'AI / ML') AS ai_ml_n_salaries,
        MEDIAN(o.salary_mid_usd) FILTER (WHERE o.role_family = 'AI / ML') AS ai_ml_raw_median_usd,
        MEDIAN(o.salary_mid_inr) FILTER (WHERE o.role_family = 'AI / ML') AS ai_ml_raw_median_inr,
        COUNT(o.salary_mid_usd) FILTER (WHERE o.role_family = 'Data / Cloud') AS data_cloud_n_salaries,
        MEDIAN(o.salary_mid_usd) FILTER (WHERE o.role_family = 'Data / Cloud') AS data_cloud_raw_median_usd,
        MEDIAN(o.salary_mid_inr) FILTER (WHERE o.role_family = 'Data / Cloud') AS data_cloud_raw_median_inr,
        COUNT(o.salary_mid_usd) FILTER (WHERE o.region = 'Global' AND o.role_family = 'SWE / Full-Stack') AS global_swe_n_salaries,
        MEDIAN(o.salary_mid_usd) FILTER (WHERE o.region = 'Global' AND o.role_family = 'SWE / Full-Stack') AS global_swe_raw_median_usd,
        MEDIAN(o.salary_mid_inr) FILTER (WHERE o.region = 'Global' AND o.role_family = 'SWE / Full-Stack') AS global_swe_raw_median_inr,
        COUNT(o.salary_mid_usd) FILTER (WHERE o.region = 'Global' AND o.role_family = 'AI / ML') AS global_ai_ml_n_salaries,
        MEDIAN(o.salary_mid_usd) FILTER (WHERE o.region = 'Global' AND o.role_family = 'AI / ML') AS global_ai_ml_raw_median_usd,
        MEDIAN(o.salary_mid_inr) FILTER (WHERE o.region = 'Global' AND o.role_family = 'AI / ML') AS global_ai_ml_raw_median_inr,
        COUNT(o.salary_mid_usd) FILTER (WHERE o.region = 'Global' AND o.role_family = 'Data / Cloud') AS global_data_cloud_n_salaries,
        MEDIAN(o.salary_mid_usd) FILTER (WHERE o.region = 'Global' AND o.role_family = 'Data / Cloud') AS global_data_cloud_raw_median_usd,
        MEDIAN(o.salary_mid_inr) FILTER (WHERE o.region = 'Global' AND o.role_family = 'Data / Cloud') AS global_data_cloud_raw_median_inr
    FROM {{ ref('int_job_skills') }} AS k
    INNER JOIN open_jobs AS o
        ON k.source = o.source
        AND k.source_job_id = o.source_job_id
    GROUP BY k.canonical_skill, k.skill_category
)
SELECT
    a.canonical_skill,
    a.skill_category,
    a.job_count,
    ROUND(a.job_count * 1.0 / NULLIF(t.total_open_jobs, 0), 4) AS share_pct,
    a.india_jobs,
    a.global_jobs,
    ROUND(a.india_jobs * 1.0 / NULLIF(t.total_india_jobs, 0), 4) AS india_share_pct,
    ROUND(a.global_jobs * 1.0 / NULLIF(t.total_global_jobs, 0), 4) AS global_share_pct,
    a.swe_jobs,
    a.ai_ml_jobs,
    a.data_cloud_jobs,
    a.india_swe_jobs,
    a.india_ai_ml_jobs,
    a.india_data_cloud_jobs,
    a.global_swe_jobs,
    a.global_ai_ml_jobs,
    a.global_data_cloud_jobs,
    a.n_salaries,
    CASE
        WHEN a.n_salaries >= {{ var('min_segment_n', 30) }} THEN ROUND(a.raw_median_usd, 2)
        ELSE CAST(NULL AS DOUBLE)
    END AS median_salary_usd,
    CASE
        WHEN a.n_salaries >= {{ var('min_segment_n', 30) }} THEN ROUND(a.raw_median_inr, 2)
        ELSE CAST(NULL AS DOUBLE)
    END AS median_salary_inr,
    a.india_n_salaries,
    CASE
        WHEN a.india_n_salaries >= {{ var('min_segment_n', 30) }} THEN ROUND(a.india_raw_median_usd, 2)
        ELSE CAST(NULL AS DOUBLE)
    END AS india_median_salary_usd,
    CASE
        WHEN a.india_n_salaries >= {{ var('min_segment_n', 30) }} THEN ROUND(a.india_raw_median_inr, 2)
        ELSE CAST(NULL AS DOUBLE)
    END AS india_median_salary_inr,
    a.global_n_salaries,
    CASE
        WHEN a.global_n_salaries >= {{ var('min_segment_n', 30) }} THEN ROUND(a.global_raw_median_usd, 2)
        ELSE CAST(NULL AS DOUBLE)
    END AS global_median_salary_usd,
    CASE
        WHEN a.global_n_salaries >= {{ var('min_segment_n', 30) }} THEN ROUND(a.global_raw_median_inr, 2)
        ELSE CAST(NULL AS DOUBLE)
    END AS global_median_salary_inr,
    a.swe_n_salaries,
    CASE
        WHEN a.swe_n_salaries >= {{ var('min_segment_n', 30) }} THEN ROUND(a.swe_raw_median_usd, 2)
        ELSE CAST(NULL AS DOUBLE)
    END AS swe_median_salary_usd,
    CASE
        WHEN a.swe_n_salaries >= {{ var('min_segment_n', 30) }} THEN ROUND(a.swe_raw_median_inr, 2)
        ELSE CAST(NULL AS DOUBLE)
    END AS swe_median_salary_inr,
    a.ai_ml_n_salaries,
    CASE
        WHEN a.ai_ml_n_salaries >= {{ var('min_segment_n', 30) }} THEN ROUND(a.ai_ml_raw_median_usd, 2)
        ELSE CAST(NULL AS DOUBLE)
    END AS ai_ml_median_salary_usd,
    CASE
        WHEN a.ai_ml_n_salaries >= {{ var('min_segment_n', 30) }} THEN ROUND(a.ai_ml_raw_median_inr, 2)
        ELSE CAST(NULL AS DOUBLE)
    END AS ai_ml_median_salary_inr,
    a.data_cloud_n_salaries,
    CASE
        WHEN a.data_cloud_n_salaries >= {{ var('min_segment_n', 30) }} THEN ROUND(a.data_cloud_raw_median_usd, 2)
        ELSE CAST(NULL AS DOUBLE)
    END AS data_cloud_median_salary_usd,
    CASE
        WHEN a.data_cloud_n_salaries >= {{ var('min_segment_n', 30) }} THEN ROUND(a.data_cloud_raw_median_inr, 2)
        ELSE CAST(NULL AS DOUBLE)
    END AS data_cloud_median_salary_inr,
    a.global_swe_n_salaries,
    CASE
        WHEN a.global_swe_n_salaries >= {{ var('min_segment_n', 30) }} THEN ROUND(a.global_swe_raw_median_usd, 2)
        ELSE CAST(NULL AS DOUBLE)
    END AS global_swe_median_salary_usd,
    CASE
        WHEN a.global_swe_n_salaries >= {{ var('min_segment_n', 30) }} THEN ROUND(a.global_swe_raw_median_inr, 2)
        ELSE CAST(NULL AS DOUBLE)
    END AS global_swe_median_salary_inr,
    a.global_ai_ml_n_salaries,
    CASE
        WHEN a.global_ai_ml_n_salaries >= {{ var('min_segment_n', 30) }} THEN ROUND(a.global_ai_ml_raw_median_usd, 2)
        ELSE CAST(NULL AS DOUBLE)
    END AS global_ai_ml_median_salary_usd,
    CASE
        WHEN a.global_ai_ml_n_salaries >= {{ var('min_segment_n', 30) }} THEN ROUND(a.global_ai_ml_raw_median_inr, 2)
        ELSE CAST(NULL AS DOUBLE)
    END AS global_ai_ml_median_salary_inr,
    a.global_data_cloud_n_salaries,
    CASE
        WHEN a.global_data_cloud_n_salaries >= {{ var('min_segment_n', 30) }} THEN ROUND(a.global_data_cloud_raw_median_usd, 2)
        ELSE CAST(NULL AS DOUBLE)
    END AS global_data_cloud_median_salary_usd,
    CASE
        WHEN a.global_data_cloud_n_salaries >= {{ var('min_segment_n', 30) }} THEN ROUND(a.global_data_cloud_raw_median_inr, 2)
        ELSE CAST(NULL AS DOUBLE)
    END AS global_data_cloud_median_salary_inr,
    CAST(NULL AS DOUBLE) AS delta_30d_pct
FROM skill_agg AS a
CROSS JOIN totals AS t
ORDER BY a.job_count DESC, a.canonical_skill ASC
