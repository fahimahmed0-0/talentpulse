"""Job-board aggregator clients for Himalayas, Remotive, and Adzuna (IN / US).

Respects upstream usage rules:
- Remotive is queried at most once per run and preserves backlink attribution URLs.
- Himalayas uses cursor pagination and preserves applicationLink attribution.
- Adzuna skips cleanly when ADZUNA_APP_ID / ADZUNA_APP_KEY are unset and preserves
  salary_is_predicted inside salary_raw JSON so Silver can drop predicted figures.
"""

from __future__ import annotations

import json
import logging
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

BOARD_SOURCES = ("himalayas", "remotive", "adzuna")

ATTRIBUTION_REQUIRED: dict[str, dict[str, str]] = {
    "himalayas": {
        "name": "Himalayas",
        "url": "https://himalayas.app",
    },
    "remotive": {
        "name": "Remotive",
        "url": "https://remotive.com",
    },
}

DEFAULT_ADZUNA_COUNTRIES = ("in", "us")
DEFAULT_ADZUNA_QUERIES = ("software engineer", "data engineer", "machine learning")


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
