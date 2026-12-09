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
        COUNT(o.salary_mid_usd) AS n_salaries,
        MEDIAN(o.salary_mid_usd) AS raw_median_usd,
        MEDIAN(o.salary_mid_inr) AS raw_median_inr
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
    a.n_salaries,
    CASE
        WHEN a.n_salaries >= {{ var('min_segment_n', 30) }} THEN ROUND(a.raw_median_usd, 2)
        ELSE CAST(NULL AS DOUBLE)
    END AS median_salary_usd,
    CASE
        WHEN a.n_salaries >= {{ var('min_segment_n', 30) }} THEN ROUND(a.raw_median_inr, 2)
        ELSE CAST(NULL AS DOUBLE)
    END AS median_salary_inr,
    CAST(NULL AS DOUBLE) AS delta_30d_pct
FROM skill_agg AS a
CROSS JOIN totals AS t
ORDER BY a.job_count DESC, a.canonical_skill ASC
