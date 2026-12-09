WITH joined AS (
    SELECT
        j.last_seen_at AS metric_date,
        j.role_family,
        j.region,
        j.company_domain,
        j.remote_flag,
        j.work_mode,
        j.remote_eligible_india,
        s.salary_mid_usd,
        s.salary_mid_inr
    FROM {{ ref('int_deduped_jobs') }} AS j
    LEFT JOIN {{ ref('int_salaries_fx') }} AS s
        ON j.source = s.source
        AND j.source_job_id = s.source_job_id
    WHERE j.is_open = true
),
agg AS (
    SELECT
        metric_date,
        role_family,
        region,
        COUNT(*) AS open_jobs,
        COUNT(*) FILTER (WHERE coalesce(remote_flag, false)) AS remote_jobs,
        COUNT(DISTINCT nullif(company_domain, '')) AS companies_count,
        COUNT(salary_mid_usd) AS n_salaries,
        ROUND(COUNT(salary_mid_usd) * 1.0 / NULLIF(COUNT(*), 0), 4) AS disclosure_rate,
        MEDIAN(salary_mid_usd) AS raw_median_usd,
        MEDIAN(salary_mid_inr) AS raw_median_inr,
        coalesce(
            ROUND(
                COUNT(*) FILTER (WHERE work_mode = 'remote' AND remote_eligible_india = 'true') * 1.0
                / NULLIF(COUNT(*) FILTER (WHERE work_mode = 'remote'), 0),
                4
            ),
            0.0
        ) AS remote_eligible_india_share
    FROM joined
    GROUP BY metric_date, role_family, region
)
SELECT
    metric_date,
    role_family,
    region,
    open_jobs,
    remote_jobs,
    companies_count,
    n_salaries,
    disclosure_rate,
    CASE
        WHEN n_salaries >= {{ var('min_segment_n', 30) }} THEN ROUND(raw_median_usd, 2)
        ELSE CAST(NULL AS DOUBLE)
    END AS median_salary_usd,
    CASE
        WHEN n_salaries >= {{ var('min_segment_n', 30) }} THEN ROUND(raw_median_inr, 2)
        ELSE CAST(NULL AS DOUBLE)
    END AS median_salary_inr,
    remote_eligible_india_share
FROM agg
ORDER BY metric_date ASC, role_family ASC, region ASC
