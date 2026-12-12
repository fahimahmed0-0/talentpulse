WITH registry AS (
    SELECT
        lower(CAST(ats AS VARCHAR)) AS ats,
        CAST(name AS VARCHAR) AS company_name,
        CAST(company_domain AS VARCHAR) AS registry_domain,
        CAST(region AS VARCHAR) AS registry_region
    FROM read_json(
        '{{ var("registry_path") }}',
        format='array',
        columns={'ats': 'VARCHAR', 'name': 'VARCHAR', 'company_domain': 'VARCHAR', 'region': 'VARCHAR'}
    )
),
base AS (
    SELECT
        b.source,
        b.source_job_id,
        b.company_raw,
        coalesce(nullif(r.registry_domain, ''), nullif(b.company_domain, ''), '') AS company_domain,
        coalesce(r.registry_region, b.region_hint, 'Global') AS hint_region,
        b.title_raw,
        coalesce(b.location_raw, '') AS location_raw,
        lower(coalesce(b.location_raw, '')) AS lower_loc,
        coalesce(
            b.remote_flag,
            regexp_matches(lower(coalesce(b.location_raw, '')), '\b(remote|work from home|wfh|distributed|anywhere)\b')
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
    QUALIFY row_number() OVER (
        PARTITION BY b.source, b.source_job_id
        ORDER BY try_cast(b.ingested_at AS TIMESTAMPTZ) DESC NULLS LAST, b.content_hash ASC
    ) = 1
),
role_match AS (
    SELECT
        base.source,
        base.source_job_id,
        rf.role_family
    FROM base
    JOIN {{ ref('role_family_patterns') }} AS rf
        ON regexp_matches(lower(coalesce(base.title_raw, '')), rf.pattern)
    WHERE NOT regexp_matches(
        lower(coalesce(base.title_raw, '')),
        '\b(sales manager|sales director|account executive|account director|account marketing|business development|sdr|bdr|product marketing|field marketing|marketing manager|marketing director|revops|revenue operations|head of people|people operations|human resources|recruiter|recruiting|talent acquisition|strategy & operations|strategy & planning|strategic finance|partnerships|client value|visual designer|product specialist|outcomes manager|legal counsel|corporate counsel|product manager|program manager|curriculum developer|language specialist)\b'
    )
    QUALIFY row_number() OVER (
        PARTITION BY base.source, base.source_job_id
        ORDER BY rf.priority ASC
    ) = 1
),
seniority_match AS (
    SELECT
        base.source,
        base.source_job_id,
        sp.seniority
    FROM base
    JOIN {{ ref('seniority_patterns') }} AS sp
        ON regexp_matches(lower(coalesce(base.title_raw, '')), sp.pattern)
    QUALIFY row_number() OVER (
        PARTITION BY base.source, base.source_job_id
        ORDER BY sp.priority ASC
    ) = 1
),
location_match AS (
    SELECT
        base.source,
        base.source_job_id,
        la.canonical_city,
        la.country AS alias_country,
        la.region AS alias_region
    FROM base
    JOIN {{ ref('location_aliases') }} AS la
        ON regexp_matches(base.lower_loc, '\b' || la.alias || '\b')
    QUALIFY row_number() OVER (
        PARTITION BY base.source, base.source_job_id
        ORDER BY
            strpos(base.lower_loc, la.alias) ASC,
            length(la.alias) DESC
    ) = 1
),
enriched AS (
    SELECT
        b.*,
        rm.role_family,
        coalesce(sm.seniority, 'unknown') AS seniority,
        lm.canonical_city AS city,
        coalesce(
            lm.alias_country,
            CASE
                WHEN regexp_matches(b.lower_loc, '\b(india|telangana|karnataka|maharashtra|tamil nadu|uttar pradesh|haryana|gujarat|kerala)\b')
                 AND NOT regexp_matches(b.lower_loc, '\b(united states|usa|u\.s\.|australia|canada|united kingdom|uk|germany|france|netherlands|singapore|japan)\b')
                    THEN 'India'
                WHEN regexp_matches(b.lower_loc, '\b(india|telangana|karnataka|maharashtra|tamil nadu|uttar pradesh|haryana|gujarat|kerala)\b')
                 AND (
                     SELECT MIN(pos) FROM (VALUES
                         (NULLIF(strpos(b.lower_loc, 'india'), 0)),
                         (NULLIF(strpos(b.lower_loc, 'telangana'), 0)),
                         (NULLIF(strpos(b.lower_loc, 'karnataka'), 0)),
                         (NULLIF(strpos(b.lower_loc, 'maharashtra'), 0)),
                         (NULLIF(strpos(b.lower_loc, 'tamil nadu'), 0)),
                         (NULLIF(strpos(b.lower_loc, 'uttar pradesh'), 0)),
                         (NULLIF(strpos(b.lower_loc, 'haryana'), 0)),
                         (NULLIF(strpos(b.lower_loc, 'gujarat'), 0)),
                         (NULLIF(strpos(b.lower_loc, 'kerala'), 0))
                     ) AS t(pos)
                 ) < COALESCE((
                     SELECT MIN(pos) FROM (VALUES
                         (NULLIF(strpos(b.lower_loc, 'united states'), 0)),
                         (NULLIF(strpos(b.lower_loc, 'usa'), 0)),
                         (NULLIF(strpos(b.lower_loc, 'u.s.'), 0)),
                         (NULLIF(strpos(b.lower_loc, 'australia'), 0)),
                         (NULLIF(strpos(b.lower_loc, 'canada'), 0)),
                         (NULLIF(strpos(b.lower_loc, 'united kingdom'), 0)),
                         (NULLIF(strpos(b.lower_loc, 'germany'), 0)),
                         (NULLIF(strpos(b.lower_loc, 'france'), 0)),
                         (NULLIF(strpos(b.lower_loc, 'netherlands'), 0)),
                         (NULLIF(strpos(b.lower_loc, 'singapore'), 0)),
                         (NULLIF(strpos(b.lower_loc, 'japan'), 0))
                     ) AS g(pos)
                 ), 999999)
                    THEN 'India'
                WHEN regexp_matches(b.lower_loc, '\b(united states|usa|u\.s\.|us|sf|california|new york|texas|washington|massachusetts|colorado|illinois|florida|virginia|georgia|oregon|arizona|north carolina|amer)\b')
                  OR regexp_matches(b.lower_loc, ',\s*(ca|ny|wa|tx|ma|il|co|fl|ga|va|nc|or|az|nj|pa|md|oh|mn|ut|tn)\b') THEN 'United States'
                WHEN regexp_matches(b.lower_loc, '\b(united kingdom|uk|england|scotland)\b') THEN 'United Kingdom'
                WHEN regexp_matches(b.lower_loc, '\b(canada|ontario|british columbia|quebec|alberta)\b') THEN 'Canada'
                WHEN regexp_matches(b.lower_loc, '\bgermany\b') THEN 'Germany'
                WHEN regexp_matches(b.lower_loc, '\bfrance\b') THEN 'France'
                WHEN regexp_matches(b.lower_loc, '\bnetherlands\b') THEN 'Netherlands'
                WHEN regexp_matches(b.lower_loc, '\bsingapore\b') THEN 'Singapore'
                WHEN regexp_matches(b.lower_loc, '\baustralia\b') THEN 'Australia'
                WHEN regexp_matches(b.lower_loc, '\bjapan\b') THEN 'Japan'
                WHEN regexp_matches(b.lower_loc, '\b(emea|europe)\b') THEN 'Europe'
                WHEN regexp_matches(b.lower_loc, '\b(worldwide|global|anywhere)\b') THEN 'Global'
                ELSE NULL
            END
        ) AS country,
        CASE
            WHEN regexp_matches(b.lower_loc, '\bhybrid\b') THEN 'hybrid'
            WHEN b.remote_flag THEN 'remote'
            ELSE 'onsite'
        END AS work_mode,
        lm.alias_region
    FROM base AS b
    INNER JOIN role_match AS rm
        ON b.source = rm.source AND b.source_job_id = rm.source_job_id
    LEFT JOIN seniority_match AS sm
        ON b.source = sm.source AND b.source_job_id = sm.source_job_id
    LEFT JOIN location_match AS lm
        ON b.source = lm.source AND b.source_job_id = lm.source_job_id
),
final AS (
    SELECT
        source,
        source_job_id,
        company_raw,
        company_domain,
        CASE
            WHEN country = 'India' THEN 'India'
            WHEN country IS NULL AND alias_region = 'India' THEN 'India'
            WHEN country IS NULL AND trim(location_raw) = '' AND hint_region = 'India' THEN 'India'
            ELSE 'Global'
        END AS region,
        country,
        city,
        work_mode,
        CASE
            WHEN work_mode <> 'remote' THEN 'false'
            WHEN regexp_matches(
                lower_loc,
                '\b(india|bengaluru|bangalore|hyderabad|mumbai|pune|chennai|delhi|ncr|gurgaon|gurugram|noida|kolkata|apac|asia|worldwide|global|anywhere)\b'
            ) THEN 'true'
            WHEN regexp_matches(
                lower_loc,
                '\b(us|usa|u\.s\.|united states|us only|amer|north america|canada|latam|emea|europe|uk|united kingdom|germany|france|japan|australia|new zealand|singapore|brazil|mexico|california|new york|texas|washington|massachusetts|florida|illinois|colorado|virginia|ontario)\b'
            ) THEN 'false'
            WHEN hint_region = 'India' THEN 'true'
            ELSE 'unknown'
        END AS remote_eligible_india,
        role_family,
        seniority,
        title_raw,
        location_raw,
        (work_mode = 'remote') AS remote_flag,
        description_html,
        description_text,
        salary_raw,
        source_posted_at,
        apply_url,
        ingested_at,
        run_date,
        content_hash,
        md5(
            lower(regexp_replace(coalesce(company_raw, ''), '[^a-zA-Z0-9]', '', 'g'))
            || '|'
            || lower(regexp_replace(trim(coalesce(title_raw, '')), '\s+', ' ', 'g'))
            || '|'
            || lower(coalesce(nullif(city, ''), nullif(country, ''), 'unknown'))
        ) AS cross_source_key
    FROM enriched
)
SELECT * FROM final
