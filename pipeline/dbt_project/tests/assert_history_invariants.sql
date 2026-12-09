-- Ensure unique (source, source_job_id), valid date ordering, and open/closed invariants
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
       OR days_open < 0
       OR (is_open = true AND closed_at IS NOT NULL)
       OR (is_open = false AND closed_at IS NULL)
)
SELECT * FROM duplicates
UNION ALL
SELECT * FROM bad_dates
