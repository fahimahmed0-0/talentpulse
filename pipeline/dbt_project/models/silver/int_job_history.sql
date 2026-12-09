{{ config(
    materialized='external',
    location=var('state_next_dir') ~ '/job_history.parquet',
    format='parquet'
) }}

WITH prev AS (
    SELECT * FROM {{ ref('src_prev_job_history') }}
),
today AS (
    SELECT * FROM {{ ref('stg_jobs') }}
),
merged AS (
    SELECT
        coalesce(t.source, p.source) AS source,
        coalesce(t.source_job_id, p.source_job_id) AS source_job_id,
        coalesce(t.company_raw, p.company_raw) AS company_raw,
        coalesce(t.company_domain, p.company_domain) AS company_domain,
        coalesce(t.region, p.region) AS region,
        coalesce(t.role_family, p.role_family) AS role_family,
        coalesce(t.title_raw, p.title_raw) AS title_raw,
        coalesce(t.location_raw, p.location_raw) AS location_raw,
        coalesce(t.remote_flag, p.remote_flag) AS remote_flag,
        coalesce(t.apply_url, p.apply_url) AS apply_url,
        coalesce(t.salary_raw, p.salary_raw) AS salary_raw,
        coalesce(t.source_posted_at, p.source_posted_at) AS source_posted_at,
        coalesce(t.content_hash, p.content_hash) AS content_hash,
        CASE
            WHEN p.first_seen_at IS NULL THEN t.run_date
            WHEN t.run_date IS NULL THEN p.first_seen_at
            ELSE least(p.first_seen_at, t.run_date)
        END AS first_seen_at,
        coalesce(t.run_date, p.last_seen_at) AS last_seen_at,
        (t.source_job_id IS NOT NULL) AS is_open
    FROM prev AS p
    FULL OUTER JOIN today AS t
        ON p.source = t.source
        AND p.source_job_id = t.source_job_id
)
SELECT
    source,
    source_job_id,
    company_raw,
    company_domain,
    region,
    role_family,
    title_raw,
    location_raw,
    remote_flag,
    apply_url,
    salary_raw,
    source_posted_at,
    content_hash,
    first_seen_at,
    last_seen_at,
    is_open
FROM merged
ORDER BY source ASC, source_job_id ASC
