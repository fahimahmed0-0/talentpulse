SELECT
    CAST(source AS VARCHAR) AS source,
    CAST(source_job_id AS VARCHAR) AS source_job_id,
    CAST(company_raw AS VARCHAR) AS company_raw,
    CAST(company_domain AS VARCHAR) AS company_domain,
    CAST(region_hint AS VARCHAR) AS region_hint,
    CAST(title_raw AS VARCHAR) AS title_raw,
    CAST(location_raw AS VARCHAR) AS location_raw,
    CAST(remote_flag AS BOOLEAN) AS remote_flag,
    CAST(description_html AS VARCHAR) AS description_html,
    CAST(salary_raw AS VARCHAR) AS salary_raw,
    CAST(source_posted_at AS VARCHAR) AS source_posted_at,
    CAST(apply_url AS VARCHAR) AS apply_url,
    CAST(ingested_at AS VARCHAR) AS ingested_at,
    CAST(content_hash AS VARCHAR) AS content_hash
FROM read_parquet('{{ var("bronze_glob") }}', union_by_name=true)
