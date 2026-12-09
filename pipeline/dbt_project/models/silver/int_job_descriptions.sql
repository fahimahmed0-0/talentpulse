{{ config(
    materialized='external',
    location=var('state_next_dir') ~ '/job_descriptions.parquet',
    format='parquet'
) }}

WITH prev AS (
    SELECT
        content_hash,
        description_html,
        description_text,
        first_captured_date
    FROM {{ ref('src_prev_job_descriptions') }}
),
today_unique AS (
    SELECT
        content_hash,
        description_html,
        description_text,
        run_date AS first_captured_date
    FROM {{ ref('stg_jobs') }}
    WHERE content_hash IS NOT NULL
    QUALIFY row_number() OVER (
        PARTITION BY content_hash
        ORDER BY source ASC, source_job_id ASC
    ) = 1
),
new_only AS (
    SELECT
        t.content_hash,
        t.description_html,
        t.description_text,
        t.first_captured_date
    FROM today_unique AS t
    LEFT JOIN prev AS p
        ON t.content_hash = p.content_hash
    WHERE p.content_hash IS NULL
),
combined AS (
    SELECT * FROM prev
    UNION ALL
    SELECT * FROM new_only
)
SELECT
    content_hash,
    description_html,
    description_text,
    first_captured_date
FROM combined
ORDER BY content_hash ASC
