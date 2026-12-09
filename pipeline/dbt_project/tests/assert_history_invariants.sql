-- Ensure unique (source, source_job_id) and valid date ordering in job history
WITH duplicates AS (
    SELECT source, source_job_id
    FROM {{ ref('int_job_history') }}
    GROUP BY source, source_job_id
    HAVING COUNT(*) > 1
),
bad_dates AS (
    SELECT source, source_job_id
    FROM {{ ref('int_job_history') }}
    WHERE first_seen_at > last_seen_at
)
SELECT * FROM duplicates
UNION ALL
SELECT * FROM bad_dates
