SELECT
    last_seen_at AS metric_date,
    role_family,
    region,
    COUNT(*) AS open_jobs,
    COUNT(*) FILTER (WHERE coalesce(remote_flag, false)) AS remote_jobs,
    COUNT(DISTINCT company_domain) AS companies_count
FROM {{ ref('int_job_history') }}
WHERE is_open = true
GROUP BY last_seen_at, role_family, region
ORDER BY metric_date ASC, role_family ASC, region ASC
