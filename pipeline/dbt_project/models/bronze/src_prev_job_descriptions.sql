SELECT
    CAST(content_hash AS VARCHAR) AS content_hash,
    CAST(description_html AS VARCHAR) AS description_html,
    CAST(description_text AS VARCHAR) AS description_text,
    CAST(first_captured_date AS DATE) AS first_captured_date
FROM read_parquet('{{ var("state_prev_dir") }}/job_descriptions.parquet')
