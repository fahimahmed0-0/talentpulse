"""Job-board aggregator clients for Himalayas, Remotive, and Adzuna (IN / US).

Respects upstream usage rules:
- Remotive is queried at most once per run and preserves backlink attribution URLs.
- Himalayas uses cursor pagination and preserves applicationLink attribution.
- Adzuna skips cleanly when ADZUNA_APP_ID / ADZUNA_APP_KEY are unset and preserves
  salary_is_predicted inside salary_raw JSON so Silver can drop predicted figures.
"""

from __future__ import annotations

import html
import json
import logging
import re
from datetime import UTC, datetime
from typing import Any
from urllib.parse import quote_plus

import httpx

from config.settings import Settings
from pipeline.ingestion.ats_clients import (
    DEFAULT_TIMEOUT,
    DEFAULT_USER_AGENT,
    MAX_RETRIES,
    build_bronze_record,
    fetch_json_with_retries,
    to_iso_utc,
)

logger = logging.getLogger(__name__)

BOARD_SOURCES = ("himalayas", "remotive", "arbeitnow", "hn_hiring", "adzuna", "jooble")

ATTRIBUTION_REQUIRED: dict[str, dict[str, str]] = {
    "himalayas": {
        "name": "Himalayas",
        "url": "https://himalayas.app",
    },
    "remotive": {
        "name": "Remotive",
        "url": "https://remotive.com",
    },
    "arbeitnow": {
        "name": "Arbeitnow",
        "url": "https://www.arbeitnow.com",
    },
    "hn_hiring": {
        "name": "Hacker News (Algolia)",
        "url": "https://news.ycombinator.com",
    },
    "jooble": {
        "name": "Jooble India",
        "url": "https://in.jooble.org",
    },
}

DEFAULT_ADZUNA_COUNTRIES = ("in", "us")
DEFAULT_ADZUNA_QUERIES = ("software engineer", "data engineer", "machine learning")
DEFAULT_JOOBLE_LOCATION = "India"
DEFAULT_JOOBLE_QUERIES = ("software engineer", "data engineer", "machine learning")
_INDIA_LOC_TOKENS = (
    "india",
    "bengaluru",
    "bangalore",
    "hyderabad",
    "pune",
    "mumbai",
    "chennai",
    "gurugram",
    "gurgaon",
    "noida",
    "delhi",
)

_HN_SALARY_HINT_RE = re.compile(
    r"(?:[$€£₹]\s*\d|\b\d{2,3}\s*k\b|\b\d+(?:\.\d+)?\s*lpa\b|\bcomp(?:ensation)?\b)",
    re.IGNORECASE,
)
_HN_LOCATION_HINT_RE = re.compile(
    r"\b(remote|onsite|on-site|hybrid|san francisco|sf|nyc|new york|london|berlin|"
    r"europe|eu|usa|us|uk|canada|toronto|seattle|austin|boston|bengaluru|bangalore|"
    r"india|worldwide|anywhere|apac|emea)\b",
    re.IGNORECASE,
)
_HN_PROSE_HIRING_RE = re.compile(
    r"^([A-Z][A-Za-z0-9 .&'-]{1,45}?)\s+(?:is|are)\s+hiring\s+(?:a|an)?\s*([^.!?\n]{5,90})",
    re.IGNORECASE,
)


def normalize_himalayas_jobs(
    payload: dict[str, Any],
    ingested_at: str,
) -> list[dict[str, Any]]:
    """Map a Himalayas jobs API payload page into Bronze records."""
    records: list[dict[str, Any]] = []
    for job in payload.get("jobs") or []:
        restrictions = job.get("locationRestrictions") or []
        location_raw = (
            ", ".join(str(loc).strip() for loc in restrictions if loc)
            if isinstance(restrictions, list)
            else str(restrictions)
        )
        if not location_raw:
            location_raw = "Remote - Worldwide"
        elif "remote" not in location_raw.lower():
            location_raw = f"Remote - {location_raw}"

        region_hint = (
            "India"
            if "india" in location_raw.lower() or "apac" in location_raw.lower()
            else "Global"
        )

        min_sal = job.get("minSalary")
        max_sal = job.get("maxSalary")
        salary_raw: str | None = None
        if min_sal is not None or max_sal is not None:
            salary_raw = json.dumps(
                {
                    "min": min_sal,
                    "max": max_sal,
                    "currency": job.get("currency") or "USD",
                    "period": job.get("salaryPeriod") or "year",
                },
                sort_keys=True,
            )

        slug = (job.get("companySlug") or "").strip()
        company_name = (job.get("companyName") or "").strip()
        job_id = str(job.get("guid") or job.get("applicationLink") or f"{slug}:{job.get('title')}")

        records.append(
            build_bronze_record(
                source="himalayas",
                source_job_id=job_id,
                company_raw=company_name,
                company_domain=f"{slug}.himalayas" if slug else "",
                region_hint=region_hint,
                title_raw=job.get("title") or "",
                location_raw=location_raw,
                remote_flag=True,
                description_html=job.get("description") or job.get("excerpt") or "",
                salary_raw=salary_raw,
                source_posted_at=to_iso_utc(job.get("pubDate")),
                apply_url=job.get("applicationLink") or job.get("guid") or "",
                ingested_at=ingested_at,
            )
        )
    return records


def normalize_remotive_jobs(
    payload: dict[str, Any],
    ingested_at: str,
) -> list[dict[str, Any]]:
    """Map a Remotive /api/remote-jobs payload into Bronze records."""
    records: list[dict[str, Any]] = []
    for job in payload.get("jobs") or []:
        req_loc = (job.get("candidate_required_location") or "Worldwide").strip()
        location_raw = req_loc if "remote" in req_loc.lower() else f"Remote - {req_loc}"
        region_hint = (
            "India"
            if any(tok in req_loc.lower() for tok in ("india", "apac", "asia"))
            else "Global"
        )
        sal_text = (job.get("salary") or "").strip()
        salary_raw = json.dumps({"text": sal_text}, sort_keys=True) if sal_text else None

        records.append(
            build_bronze_record(
                source="remotive",
                source_job_id=str(job["id"]),
                company_raw=job.get("company_name") or "",
                company_domain="",
                region_hint=region_hint,
                title_raw=job.get("title") or "",
                location_raw=location_raw,
                remote_flag=True,
                description_html=job.get("description") or "",
                salary_raw=salary_raw,
                source_posted_at=to_iso_utc(job.get("publication_date")),
                apply_url=job.get("url") or "",
                ingested_at=ingested_at,
            )
        )
    return records


def normalize_adzuna_jobs(
    payload: dict[str, Any],
    country: str,
    ingested_at: str,
) -> list[dict[str, Any]]:
    """Map an Adzuna v1 search payload into Bronze records."""
    country_key = country.lower()
    currency = "INR" if country_key == "in" else "USD"
    region_hint = "India" if country_key == "in" else "Global"

    records: list[dict[str, Any]] = []
    for job in payload.get("results") or []:
        sal_min = job.get("salary_min")
        sal_max = job.get("salary_max")
        is_pred_raw = job.get("salary_is_predicted")
        is_predicted = str(is_pred_raw).strip().lower() in {"1", "true"}

        salary_raw: str | None = None
        if sal_min is not None or sal_max is not None:
            salary_raw = json.dumps(
                {
                    "min": sal_min,
                    "max": sal_max,
                    "currency": currency,
                    "period": "year",
                    "salary_is_predicted": is_predicted,
                },
                sort_keys=True,
            )

        company_name = ((job.get("company") or {}).get("display_name") or "").strip()
        loc_display = ((job.get("location") or {}).get("display_name") or "").strip()
        if country_key == "in" and "india" not in loc_display.lower():
            loc_display = f"{loc_display}, India" if loc_display else "India"

        title_raw = job.get("title") or ""
        desc = job.get("description") or ""
        remote_flag = (
            True if "remote" in title_raw.lower() or "remote" in loc_display.lower() else None
        )

        records.append(
            build_bronze_record(
                source="adzuna",
                source_job_id=f"{country_key}:{job['id']}",
                company_raw=company_name,
                company_domain="",
                region_hint=region_hint,
                title_raw=title_raw,
                location_raw=loc_display,
                remote_flag=remote_flag,
                description_html=desc,
                salary_raw=salary_raw,
                source_posted_at=to_iso_utc(job.get("created")),
                apply_url=job.get("redirect_url") or "",
                ingested_at=ingested_at,
            )
        )
    return records


async def fetch_himalayas(
    *,
    ingested_at: str | None = None,
    client: httpx.AsyncClient | None = None,
    max_pages: int = 25,
    page_limit: int = 20,
    max_retries: int = MAX_RETRIES,
    base_delay: float = 1.0,
) -> list[dict[str, Any]]:
    """Fetch remote jobs from Himalayas using cursor pagination."""
    run_ts = ingested_at or datetime.now(tz=UTC).isoformat()
    owns_client = client is None
    active_client = client or httpx.AsyncClient(
        headers={"User-Agent": DEFAULT_USER_AGENT},
        timeout=DEFAULT_TIMEOUT,
        follow_redirects=True,
    )
    records: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    cursor: str | None = None
    try:
        for _ in range(max_pages):
            url = f"https://himalayas.app/jobs/api?limit={page_limit}"
            if cursor:
                url += f"&cursor={quote_plus(cursor)}"
            payload = await fetch_json_with_retries(
                active_client, url, max_retries=max_retries, base_delay=base_delay
            )
            page_records = normalize_himalayas_jobs(payload, run_ts)
            for rec in page_records:
                if rec["source_job_id"] not in seen_ids:
                    seen_ids.add(rec["source_job_id"])
                    records.append(rec)
            cursor = payload.get("nextCursor")
            if not cursor or not page_records:
                break
    finally:
        if owns_client:
            await active_client.aclose()
    return records


async def fetch_remotive(
    *,
    ingested_at: str | None = None,
    client: httpx.AsyncClient | None = None,
    max_retries: int = MAX_RETRIES,
    base_delay: float = 1.0,
) -> list[dict[str, Any]]:
    """Fetch remote jobs from Remotive in a single daily request."""
    run_ts = ingested_at or datetime.now(tz=UTC).isoformat()
    owns_client = client is None
    active_client = client or httpx.AsyncClient(
        headers={"User-Agent": DEFAULT_USER_AGENT},
        timeout=DEFAULT_TIMEOUT,
        follow_redirects=True,
    )
    try:
        payload = await fetch_json_with_retries(
            active_client,
            "https://remotive.com/api/remote-jobs",
            max_retries=max_retries,
            base_delay=base_delay,
        )
        return normalize_remotive_jobs(payload, run_ts)
    finally:
        if owns_client:
            await active_client.aclose()


async def fetch_adzuna(
    settings: Settings,
    *,
    ingested_at: str | None = None,
    client: httpx.AsyncClient | None = None,
    countries: tuple[str, ...] = DEFAULT_ADZUNA_COUNTRIES,
    queries: tuple[str, ...] = DEFAULT_ADZUNA_QUERIES,
    results_per_page: int = 50,
    max_pages: int = 2,
    max_retries: int = MAX_RETRIES,
    base_delay: float = 1.0,
) -> tuple[list[dict[str, Any]], bool]:
    """Fetch jobs from Adzuna IN/US when credentials exist; otherwise return ([], True)."""
    if not settings.ADZUNA_APP_ID or not settings.ADZUNA_APP_KEY:
        logger.info("Adzuna credentials unset; skipping Adzuna source.")
        return [], True

    run_ts = ingested_at or datetime.now(tz=UTC).isoformat()
    owns_client = client is None
    active_client = client or httpx.AsyncClient(
        headers={"User-Agent": DEFAULT_USER_AGENT},
        timeout=DEFAULT_TIMEOUT,
        follow_redirects=True,
    )
    records: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    try:
        for country in countries:
            for query in queries:
                for page in range(1, max_pages + 1):
                    url = (
                        f"https://api.adzuna.com/v1/api/jobs/{country}/search/{page}"
                        f"?app_id={quote_plus(settings.ADZUNA_APP_ID)}"
                        f"&app_key={quote_plus(settings.ADZUNA_APP_KEY)}"
                        f"&results_per_page={results_per_page}"
                        f"&what={quote_plus(query)}"
                        f"&content-type=application/json"
                    )
                    payload = await fetch_json_with_retries(
                        active_client,
                        url,
                        max_retries=max_retries,
                        base_delay=base_delay,
                    )
                    batch = normalize_adzuna_jobs(payload, country, run_ts)
                    for rec in batch:
                        if rec["source_job_id"] not in seen_ids:
                            seen_ids.add(rec["source_job_id"])
                            records.append(rec)
                    if len(batch) < results_per_page:
                        break
    finally:
        if owns_client:
            await active_client.aclose()
    return records, False


def _strip_html_lines(raw_html: str) -> list[str]:
    """Convert raw HTML comment into cleaned non-empty plain-text lines."""
    normalized = re.sub(r"</?(?:p|br|div|li|tr)\b[^>]*>", "\n", raw_html or "", flags=re.IGNORECASE)
    normalized = re.sub(r"<[^>]+>", " ", normalized)
    text = html.unescape(normalized)
    lines: list[str] = []
    for raw_line in text.splitlines():
        compact = " ".join(raw_line.split()).strip()
        if compact:
            lines.append(compact)
    return lines


def parse_hn_hiring_comment(html_text: str) -> dict[str, Any] | None:
    """Parse an HN Who-is-Hiring top-level comment into structured posting fields.

    Returns None for meta discussion, flagged/dead entries, or short non-job replies.
    """
    lines = _strip_html_lines(html_text)
    if not lines:
        return None

    full_text = "\n".join(lines)
    if len(full_text) < 40 or full_text.lower().startswith(("[dead]", "[flagged]", "[delayed]")):
        return None

    header = lines[0]
    company_raw = ""
    title_raw = ""
    location_parts: list[str] = []
    salary_parts: list[str] = []

    if "|" in header:
        parts = [part.strip() for part in header.split("|") if part.strip()]
        if len(parts) < 2:
            return None
        company_raw = parts[0][:100]
        role_candidates: list[str] = []
        for token in parts[1:]:
            if _HN_SALARY_HINT_RE.search(token):
                salary_parts.append(token)
            elif _HN_LOCATION_HINT_RE.search(token) and not re.search(
                r"\b(engineer|developer|scientist|architect|manager|lead|analyst)\b",
                token,
                re.IGNORECASE,
            ):
                location_parts.append(token)
            elif token.lower().startswith(("http://", "https://")):
                continue
            else:
                role_candidates.append(token)
        title_raw = role_candidates[0][:140] if role_candidates else parts[1][:140]
    else:
        prose_match = _HN_PROSE_HIRING_RE.match(header)
        if not prose_match:
            return None
        company_raw = prose_match.group(1).strip()[:100]
        title_raw = prose_match.group(2).strip()[:140]
        if _HN_LOCATION_HINT_RE.search(header):
            location_parts.append(" ".join(_HN_LOCATION_HINT_RE.findall(header)))

    if not company_raw or not title_raw:
        return None

    location_raw = ", ".join(location_parts) if location_parts else "Remote / Unspecified"
    lower_header_and_loc = f"{header} {location_raw}".lower()
    remote_flag = True if "remote" in lower_header_and_loc else None
    region_hint = (
        "India"
        if any(tok in lower_header_and_loc for tok in ("india", "bengaluru", "bangalore"))
        else "Global"
    )
    salary_text = " | ".join(salary_parts).strip() or None

    return {
        "company_raw": company_raw,
        "title_raw": title_raw,
        "location_raw": location_raw,
        "remote_flag": remote_flag,
        "region_hint": region_hint,
        "salary_text": salary_text,
    }


def _normalize_jooble_host(raw_host: str | None) -> str:
    host = (raw_host or "in.jooble.org").strip()
    host = re.sub(r"^https?://", "", host, flags=re.IGNORECASE).strip("/")
    return host or "in.jooble.org"


def normalize_jooble_jobs(
    payload: dict[str, Any],
    country_host: str,
    ingested_at: str,
) -> list[dict[str, Any]]:
    """Map a Jooble REST API search response into unified Bronze posting records."""
    records: list[dict[str, Any]] = []
    clean_host = _normalize_jooble_host(country_host).lower()
    for job in payload.get("jobs") or []:
        link = str(job.get("link") or "").strip()
        raw_id = str(job.get("id") or "").strip()
        source_job_id = raw_id or link[:120]
        if not source_job_id:
            continue

        location_raw = str(job.get("location") or "India").strip()
        title_raw = str(job.get("title") or "").strip()
        lower_text = f"{location_raw} {title_raw}".lower()
        remote_flag: bool | None = True if "remote" in lower_text else None
        region_hint = (
            "India"
            if clean_host.startswith("in.") or any(tok in lower_text for tok in _INDIA_LOC_TOKENS)
            else "Global"
        )

        snippet = str(job.get("snippet") or "").strip()
        job_type = str(job.get("type") or "").strip()
        desc_parts: list[str] = []
        if job_type:
            desc_parts.append(f"<p>Employment: {html.escape(job_type)}</p>")
        if snippet:
            desc_parts.append(snippet if "<" in snippet else f"<p>{html.escape(snippet)}</p>")
        description_html = "\n".join(desc_parts)

        sal_text = str(job.get("salary") or "").strip()
        salary_raw = json.dumps({"text": sal_text}) if sal_text else None

        records.append(
            build_bronze_record(
                source="jooble",
                source_job_id=source_job_id,
                company_raw=str(job.get("company") or "").strip(),
                company_domain="",
                region_hint=region_hint,
                title_raw=title_raw,
                location_raw=location_raw,
                remote_flag=remote_flag,
                description_html=description_html,
                salary_raw=salary_raw,
                source_posted_at=to_iso_utc(job.get("updated")),
                apply_url=link,
                ingested_at=ingested_at,
            )
        )
    return records


async def _post_json_with_retries(
    client: httpx.AsyncClient,
    url: str,
    json_body: dict[str, Any],
    *,
    api_key: str,
    max_retries: int = 3,
    base_delay: float = 1.0,
) -> dict[str, Any]:
    """POST JSON with retry/backoff while redacting the Jooble key from exceptions."""
    import asyncio

    last_exc: Exception | None = None
    for attempt in range(max_retries + 1):
        try:
            resp = await client.post(
                url,
                json=json_body,
                headers={"Content-Type": "application/json", "Accept": "application/json"},
            )
            if resp.status_code in {429, 500, 502, 503, 504} and attempt < max_retries:
                delay = base_delay * (2**attempt)
                await asyncio.sleep(delay)
                continue
            resp.raise_for_status()
            return resp.json()
        except httpx.HTTPError as exc:
            last_exc = exc
            if attempt < max_retries:
                await asyncio.sleep(base_delay * (2**attempt))
                continue
            safe_msg = str(exc).replace(api_key, "***")
            raise RuntimeError(f"Jooble POST failed: {safe_msg}") from None
    raise RuntimeError(f"Jooble POST failed: {str(last_exc).replace(api_key, '***')}")


async def fetch_jooble(
    settings: Settings,
    *,
    ingested_at: str | None = None,
    client: httpx.AsyncClient | None = None,
    queries: tuple[str, ...] = DEFAULT_JOOBLE_QUERIES,
    location: str = DEFAULT_JOOBLE_LOCATION,
    max_pages_per_query: int = 2,
    max_retries: int = 3,
    base_delay: float = 1.0,
) -> tuple[list[dict[str, Any]], bool]:
    """Fetch India engineering roles from Jooble REST API; skip cleanly when key is unset."""
    api_key = (settings.JOOBLE_API_KEY or "").strip()
    if not api_key:
        logger.info("Jooble API key unset; skipping Jooble source.")
        return [], True

    host = _normalize_jooble_host(settings.JOOBLE_COUNTRY_HOST)
    endpoint = f"https://{host}/api/{quote_plus(api_key)}"
    run_ts = ingested_at or datetime.now(tz=UTC).isoformat()

    owns_client = client is None
    if client is None:
        client = httpx.AsyncClient(timeout=30.0)

    seen_ids: set[str] = set()
    records: list[dict[str, Any]] = []
    last_error: Exception | None = None

    try:
        for query in queries:
            for page in range(1, max_pages_per_query + 1):
                try:
                    payload = await _post_json_with_retries(
                        client,
                        endpoint,
                        {"keywords": query, "location": location, "page": page},
                        api_key=api_key,
                        max_retries=max_retries,
                        base_delay=base_delay,
                    )
                except Exception as exc:
                    last_error = exc
                    logger.warning("Jooble query=%r page=%d failed: %s", query, page, exc)
                    break

                batch = normalize_jooble_jobs(payload, host, run_ts)
                if not batch:
                    break
                for rec in batch:
                    jid = rec["source_job_id"]
                    if jid not in seen_ids:
                        seen_ids.add(jid)
                        records.append(rec)
    finally:
        if owns_client:
            await client.aclose()

    if last_error is not None and not records:
        raise last_error

    return records, False


def normalize_arbeitnow_jobs(
    payload: dict[str, Any],
    ingested_at: str,
) -> list[dict[str, Any]]:
    """Map an Arbeitnow public JSON page into unified Bronze records."""
    records: list[dict[str, Any]] = []
    for job in payload.get("data") or []:
        slug = str(job.get("slug") or "").strip()
        if not slug:
            continue
        location_raw = (job.get("location") or "Europe").strip()
        remote_raw = job.get("remote")
        remote_flag = (
            bool(remote_raw)
            if isinstance(remote_raw, bool)
            else ("remote" in location_raw.lower() or None)
        )
        region_hint = "India" if "india" in location_raw.lower() else "Global"
        tags = [str(t).strip() for t in (job.get("tags") or []) if t]
        tag_prefix = f"<p>Tags: {', '.join(tags)}</p>\n" if tags else ""
        desc = f"{tag_prefix}{job.get('description') or ''}"

        records.append(
            build_bronze_record(
                source="arbeitnow",
                source_job_id=slug,
                company_raw=job.get("company_name") or "",
                company_domain="",
                region_hint=region_hint,
                title_raw=job.get("title") or "",
                location_raw=location_raw,
                remote_flag=remote_flag,
                description_html=desc,
                salary_raw=None,
                source_posted_at=to_iso_utc(job.get("created_at")),
                apply_url=job.get("url") or "",
                ingested_at=ingested_at,
            )
        )
    return records


def normalize_hn_hiring_items(
    item_payload: dict[str, Any],
    ingested_at: str,
    *,
    max_items: int = 500,
) -> list[dict[str, Any]]:
    """Map Algolia HN item children from the monthly Who-is-Hiring thread into Bronze records."""
    records: list[dict[str, Any]] = []
    for child in (item_payload.get("children") or [])[:max_items]:
        child_id = child.get("id")
        raw_text = child.get("text") or ""
        if not child_id or not raw_text:
            continue
        parsed = parse_hn_hiring_comment(raw_text)
        if parsed is None:
            continue

        salary_raw = (
            json.dumps({"text": parsed["salary_text"]}, sort_keys=True)
            if parsed["salary_text"]
            else None
        )
        posted_ts = child.get("created_at_i") or child.get("created_at")

        records.append(
            build_bronze_record(
                source="hn_hiring",
                source_job_id=str(child_id),
                company_raw=parsed["company_raw"],
                company_domain="",
                region_hint=parsed["region_hint"],
                title_raw=parsed["title_raw"],
                location_raw=parsed["location_raw"],
                remote_flag=parsed["remote_flag"],
                description_html=raw_text,
                salary_raw=salary_raw,
                source_posted_at=to_iso_utc(posted_ts),
                apply_url=f"https://news.ycombinator.com/item?id={child_id}",
                ingested_at=ingested_at,
            )
        )
    return records


async def fetch_arbeitnow(
    *,
    ingested_at: str | None = None,
    client: httpx.AsyncClient | None = None,
    max_pages: int = 3,
    max_retries: int = MAX_RETRIES,
    base_delay: float = 1.0,
) -> list[dict[str, Any]]:
    """Fetch public EU-focused tech jobs from Arbeitnow JSON API."""
    run_ts = ingested_at or datetime.now(tz=UTC).isoformat()
    owns_client = client is None
    active_client = client or httpx.AsyncClient(
        headers={"User-Agent": DEFAULT_USER_AGENT},
        timeout=DEFAULT_TIMEOUT,
        follow_redirects=True,
    )
    records: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    try:
        for page in range(1, max_pages + 1):
            url = f"https://www.arbeitnow.com/api/job-board-api?page={page}"
            payload = await fetch_json_with_retries(
                active_client, url, max_retries=max_retries, base_delay=base_delay
            )
            batch = normalize_arbeitnow_jobs(payload, run_ts)
            for rec in batch:
                if rec["source_job_id"] not in seen_ids:
                    seen_ids.add(rec["source_job_id"])
                    records.append(rec)
            next_link = (payload.get("links") or {}).get("next")
            if not next_link or not batch:
                break
    finally:
        if owns_client:
            await active_client.aclose()
    return records


async def fetch_hn_hiring(
    *,
    ingested_at: str | None = None,
    client: httpx.AsyncClient | None = None,
    max_items: int = 500,
    max_retries: int = MAX_RETRIES,
    base_delay: float = 1.0,
) -> list[dict[str, Any]]:
    """Fetch the latest Ask HN: Who is hiring? thread via Algolia API."""
    run_ts = ingested_at or datetime.now(tz=UTC).isoformat()
    owns_client = client is None
    active_client = client or httpx.AsyncClient(
        headers={"User-Agent": DEFAULT_USER_AGENT},
        timeout=DEFAULT_TIMEOUT,
        follow_redirects=True,
    )
    try:
        search_url = (
            "https://hn.algolia.com/api/v1/search_by_date"
            "?query=Ask%20HN%3A%20Who%20is%20hiring"
            "&tags=story,author_whoishiring&hitsPerPage=1"
        )
        search_payload = await fetch_json_with_retries(
            active_client, search_url, max_retries=max_retries, base_delay=base_delay
        )
        hits = search_payload.get("hits") or []
        if not hits or not hits[0].get("objectID"):
            return []
        story_id = str(hits[0]["objectID"])
        item_url = f"https://hn.algolia.com/api/v1/items/{story_id}"
        item_payload = await fetch_json_with_retries(
            active_client, item_url, max_retries=max_retries, base_delay=base_delay
        )
        return normalize_hn_hiring_items(item_payload, run_ts, max_items=max_items)
    finally:
        if owns_client:
            await active_client.aclose()
