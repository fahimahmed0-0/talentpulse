SELECT
    CAST(source AS VARCHAR) AS source,
    CAST(source_job_id AS VARCHAR) AS source_job_id,
    CAST(company_raw AS VARCHAR) AS company_raw,
    CAST(company_domain AS VARCHAR) AS company_domain,
    CAST(region AS VARCHAR) AS region,
    CAST(role_family AS VARCHAR) AS role_family,
    CAST(title_raw AS VARCHAR) AS title_raw,
    CAST(location_raw AS VARCHAR) AS location_raw,
    CAST(remote_flag AS BOOLEAN) AS remote_flag,
    CAST(apply_url AS VARCHAR) AS apply_url,
    CAST(salary_raw AS VARCHAR) AS salary_raw,
    CAST(source_posted_at AS TIMESTAMPTZ) AS source_posted_at,
    CAST(content_hash AS VARCHAR) AS content_hash,
    CAST(first_seen_at AS DATE) AS first_seen_at,
    CAST(last_seen_at AS DATE) AS last_seen_at,
    CAST(is_open AS BOOLEAN) AS is_open
FROM read_parquet('{{ var("state_prev_dir") }}/job_history.parquet')
