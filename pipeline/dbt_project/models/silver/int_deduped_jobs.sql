WITH ranked AS (
    SELECT
        *,
        CASE
            WHEN source IN ('greenhouse', 'lever', 'ashby', 'smartrecruiters', 'workable', 'recruitee') THEN 1
            ELSE 2
        END AS source_priority,
        MAX(
            CASE
                WHEN source IN ('greenhouse', 'lever', 'ashby', 'smartrecruiters', 'workable', 'recruitee') THEN 1
                ELSE 0
            END
        ) OVER (PARTITION BY cross_source_key, is_open) AS has_ats_in_group
    FROM {{ ref('int_job_history') }}
)
SELECT
    source,
    source_job_id,
    company_raw,
    company_domain,
    region,
    country,
    city,
    work_mode,
    remote_eligible_india,
    role_family,
    seniority,
    title_raw,
    location_raw,
    remote_flag,
    apply_url,
    salary_raw,
    source_posted_at,
    content_hash,
    cross_source_key,
    first_seen_at,
    last_seen_at,
    closed_at,
    is_open,
    days_open,
    edit_count,
    repost_count
FROM ranked
WHERE source_priority = 1 OR has_ats_in_group = 0
ORDER BY source ASC, source_job_id ASC
