WITH registry AS (
    SELECT
        lower(CAST(ats AS VARCHAR)) AS ats,
        CAST(name AS VARCHAR) AS company_name,
        CAST(company_domain AS VARCHAR) AS registry_domain,
        CAST(region AS VARCHAR) AS registry_region
    FROM read_json_auto('{{ var("registry_path") }}')
),
parsed AS (
    SELECT
        b.source,
        b.source_job_id,
        b.company_raw,
        coalesce(r.registry_domain, b.company_domain) AS company_domain,
        CASE
            WHEN coalesce(r.registry_region, b.region_hint) = 'India' THEN 'India'
            WHEN regexp_matches(
                lower(coalesce(b.location_raw, '')),
                '\b(india|bengaluru|bangalore|hyderabad|mumbai|pune|chennai|delhi|ncr|gurgaon|gurugram|noida|kolkata)\b'
            ) THEN 'India'
            ELSE 'Global'
        END AS region,
        CASE
            WHEN regexp_matches(
                lower(coalesce(b.title_raw, '')),
                '\b(ai|ml|machine learning|deep learning|llm|nlp|computer vision|generative|research scientist|research engineer|applied scientist|data scientist|artificial intelligence)\b'
            ) THEN 'AI / ML'
            WHEN regexp_matches(
                lower(coalesce(b.title_raw, '')),
                '\b(data engineer|analytics engineer|data analyst|business intelligence|bi engineer|devops|sre|site reliability|platform engineer|cloud engineer|infrastructure|mlops|kubernetes|database|data platform)\b'
            ) THEN 'Data / Cloud'
            WHEN regexp_matches(
                lower(coalesce(b.title_raw, '')),
                '\b(software|developer|frontend|front-end|backend|back-end|full[- ]?stack|mobile|ios|android|react|node|python|java|golang|rust|typescript|web|api|systems engineer|embedded|security engineer|solutions engineer|product engineer|forward deployed|qa|sdet|test engineer|engineering manager|tech lead|staff engineer|principal engineer)\b'
            ) THEN 'SWE / Full-Stack'
            ELSE NULL
        END AS role_family,
        b.title_raw,
        b.location_raw,
        coalesce(
            b.remote_flag,
            regexp_matches(lower(coalesce(b.location_raw, '')), '\bremote\b')
        ) AS remote_flag,
        b.description_html,
        trim(
            regexp_replace(
                regexp_replace(coalesce(b.description_html, ''), '<[^>]+>', ' ', 'g'),
                '\s+',
                ' ',
                'g'
            )
        ) AS description_text,
        b.salary_raw,
        try_cast(b.source_posted_at AS TIMESTAMPTZ) AS source_posted_at,
        b.apply_url,
        try_cast(b.ingested_at AS TIMESTAMPTZ) AS ingested_at,
        CAST('{{ var("run_date") }}' AS DATE) AS run_date,
        b.content_hash
    FROM {{ ref('src_bronze_postings') }} AS b
    LEFT JOIN registry AS r
        ON lower(b.source) = r.ats
        AND b.company_raw = r.company_name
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
    description_html,
    description_text,
    salary_raw,
    source_posted_at,
    apply_url,
    ingested_at,
    run_date,
    content_hash
FROM parsed
WHERE role_family IS NOT NULL
QUALIFY row_number() OVER (
    PARTITION BY source, source_job_id
    ORDER BY ingested_at DESC NULLS LAST, content_hash ASC
) = 1
