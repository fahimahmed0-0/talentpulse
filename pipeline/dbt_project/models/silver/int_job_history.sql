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
        coalesce(nullif(t.company_domain, ''), p.company_domain) AS company_domain,
        coalesce(t.region, p.region) AS region,
        coalesce(t.country, p.country) AS country,
        coalesce(t.city, p.city) AS city,
        coalesce(t.work_mode, p.work_mode) AS work_mode,
        coalesce(t.remote_eligible_india, p.remote_eligible_india) AS remote_eligible_india,
        coalesce(t.role_family, p.role_family) AS role_family,
        coalesce(t.seniority, p.seniority) AS seniority,
        coalesce(t.title_raw, p.title_raw) AS title_raw,
        coalesce(t.location_raw, p.location_raw) AS location_raw,
        coalesce(t.remote_flag, p.remote_flag) AS remote_flag,
        coalesce(t.apply_url, p.apply_url) AS apply_url,
        coalesce(t.salary_raw, p.salary_raw) AS salary_raw,
        coalesce(t.source_posted_at, p.source_posted_at) AS source_posted_at,
        coalesce(t.content_hash, p.content_hash) AS content_hash,
        coalesce(
            t.cross_source_key,
            p.cross_source_key,
            md5(
                lower(regexp_replace(coalesce(t.company_raw, p.company_raw, ''), '[^a-zA-Z0-9]', '', 'g'))
                || '|'
                || lower(regexp_replace(trim(coalesce(t.title_raw, p.title_raw, '')), '\s+', ' ', 'g'))
                || '|'
                || lower(coalesce(nullif(t.city, ''), nullif(p.city, ''), nullif(t.country, ''), nullif(p.country, ''), 'unknown'))
            )
        ) AS cross_source_key,
        CASE
            WHEN t.run_date IS NULL THEN p.first_seen_at
            WHEN p.first_seen_at IS NULL THEN
                least(coalesce(CAST(t.source_posted_at AS DATE), t.run_date), t.run_date)
            ELSE
                least(p.first_seen_at, coalesce(CAST(t.source_posted_at AS DATE), t.run_date), t.run_date)
        END AS first_seen_at,
        coalesce(t.run_date, p.last_seen_at) AS last_seen_at,
        CASE
            WHEN t.source_job_id IS NOT NULL THEN CAST(NULL AS DATE)
            ELSE coalesce(p.closed_at, CAST('{{ var("run_date") }}' AS DATE))
        END AS closed_at,
        (t.source_job_id IS NOT NULL) AS is_open,
        CASE
            WHEN p.content_hash IS NOT NULL
                AND t.content_hash IS NOT NULL
                AND p.content_hash <> t.content_hash
            THEN coalesce(p.edit_count, 0) + 1
            ELSE coalesce(p.edit_count, 0)
        END AS edit_count,
        coalesce(p.repost_count, 0) AS prev_repost_count,
        (p.source_job_id IS NULL AND t.source_job_id IS NOT NULL) AS is_brand_new_today
    FROM prev AS p
    FULL OUTER JOIN today AS t
        ON p.source = t.source
        AND p.source_job_id = t.source_job_id
),
recent_closes AS (
    SELECT
        m.source,
        m.source_job_id,
        COUNT(DISTINCT (p_closed.source || ':' || p_closed.source_job_id)) AS close_matches
    FROM merged AS m
    JOIN prev AS p_closed
        ON m.cross_source_key = p_closed.cross_source_key
        AND p_closed.is_open = false
        AND p_closed.closed_at IS NOT NULL
        AND p_closed.closed_at >= m.first_seen_at - INTERVAL 60 DAY
        AND p_closed.closed_at <= m.first_seen_at
        AND NOT (p_closed.source = m.source AND p_closed.source_job_id = m.source_job_id)
    WHERE m.is_brand_new_today
    GROUP BY m.source, m.source_job_id
)
SELECT
    m.source,
    m.source_job_id,
    m.company_raw,
    m.company_domain,
    m.region,
    m.country,
    m.city,
    m.work_mode,
    m.remote_eligible_india,
    m.role_family,
    m.seniority,
    m.title_raw,
    m.location_raw,
    m.remote_flag,
    m.apply_url,
    m.salary_raw,
    m.source_posted_at,
    m.content_hash,
    m.cross_source_key,
    m.first_seen_at,
    m.last_seen_at,
    m.closed_at,
    m.is_open,
    CAST(greatest(datediff('day', m.first_seen_at, m.last_seen_at), 0) AS INTEGER) AS days_open,
    CAST(m.edit_count AS INTEGER) AS edit_count,
    CAST(greatest(m.prev_repost_count, coalesce(rc.close_matches, 0)) AS INTEGER) AS repost_count
FROM merged AS m
LEFT JOIN recent_closes AS rc
    ON m.source = rc.source AND m.source_job_id = rc.source_job_id
ORDER BY m.source ASC, m.source_job_id ASC
