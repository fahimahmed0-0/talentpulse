"""Async ATS job-board clients for Greenhouse, Lever, and Ashby.

All clients fetch public JSON endpoints using bounded concurrency, timeouts,
and exponential backoff retries, normalizing records into the unified Bronze schema.
"""

from __future__ import annotations

import asyncio
import hashlib
import html
import json
import logging
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

logger = logging.getLogger(__name__)

DEFAULT_USER_AGENT = "TalentPulse/0.1 (+https://github.com/talentpulse)"
DEFAULT_TIMEOUT = httpx.Timeout(20.0, connect=10.0)
MAX_CONCURRENCY = 8
MAX_RETRIES = 3
RETRYABLE_STATUS_CODES = {429, 500, 502, 503, 504}


@dataclass(frozen=True, slots=True)
class CompanyEntry:
    """Single employer board entry from config/companies_registry.json."""

    name: str
    ats: str
    token: str
    company_domain: str
    region: str


def load_companies_registry(
    registry_path: Path | str = Path("config/companies_registry.json"),
    ats: str | None = None,
) -> list[CompanyEntry]:
    """Load and optionally filter company entries by ATS provider."""
    raw = json.loads(Path(registry_path).read_text(encoding="utf-8"))
    entries = [
        CompanyEntry(
            name=item["name"],
            ats=item["ats"].lower(),
            token=item["token"],
            company_domain=item["company_domain"],
            region=item.get("region", "Global"),
        )
        for item in raw
    ]
    if ats is not None:
        target = ats.lower()
        entries = [entry for entry in entries if entry.ats == target]
    return entries


def compute_content_hash(
    title_raw: str,
    location_raw: str,
    description_html: str,
    salary_raw: str | None,
) -> str:
    """Compute a deterministic SHA-256 digest of job content fields."""
    canonical = json.dumps(
        [
            title_raw.strip(),
            location_raw.strip(),
            description_html.strip(),
            (salary_raw or "").strip(),
        ],
        ensure_ascii=False,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _to_iso_utc(value: Any) -> str | None:
    """Parse ISO-8601 strings or epoch milliseconds into a UTC ISO-8601 string."""
    if value is None or value == "":
        return None
    if isinstance(value, (int, float)):
        seconds = value / 1000.0 if value > 1e11 else float(value)
        return datetime.fromtimestamp(seconds, tz=UTC).isoformat()
    if isinstance(value, str):
        normalized = value.strip()
        if normalized.endswith("Z"):
            normalized = normalized[:-1] + "+00:00"
        try:
            dt = datetime.fromisoformat(normalized)
        except ValueError:
            return None
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=UTC)
        return dt.astimezone(UTC).isoformat()
    return None


def _build_bronze_record(
    *,
    source: str,
    source_job_id: str,
    company: CompanyEntry,
    title_raw: str,
    location_raw: str,
    remote_flag: bool | None,
    description_html: str,
    salary_raw: str | None,
    source_posted_at: str | None,
    apply_url: str,
    ingested_at: str,
) -> dict[str, Any]:
    """Build a canonical Bronze job posting dictionary."""
    clean_title = (title_raw or "").strip()
    clean_location = (location_raw or "").strip()
    clean_desc = (description_html or "").strip()
    return {
        "source": source,
        "source_job_id": str(source_job_id),
        "company_raw": company.name,
        "company_domain": company.company_domain,
        "region_hint": company.region,
        "title_raw": clean_title,
        "location_raw": clean_location,
        "remote_flag": remote_flag,
        "description_html": clean_desc,
        "salary_raw": salary_raw,
        "source_posted_at": source_posted_at,
        "apply_url": (apply_url or "").strip(),
        "ingested_at": ingested_at,
        "content_hash": compute_content_hash(
            clean_title, clean_location, clean_desc, salary_raw
        ),
    }


def normalize_greenhouse_jobs(
    payload: dict[str, Any],
    company: CompanyEntry,
    ingested_at: str,
) -> list[dict[str, Any]]:
    """Map a Greenhouse board JSON response into Bronze posting records."""
    records: list[dict[str, Any]] = []
    for job in payload.get("jobs") or []:
        location_raw = ((job.get("location") or {}).get("name") or "").strip()
        remote_flag = True if "remote" in location_raw.lower() else None
        description_html = html.unescape(job.get("content") or "")

        pay_ranges = job.get("pay_input_ranges")
        salary_raw = (
            json.dumps(pay_ranges, sort_keys=True) if pay_ranges else None
        )
        posted_at = _to_iso_utc(job.get("first_published") or job.get("updated_at"))

        records.append(
            _build_bronze_record(
                source="greenhouse",
                source_job_id=str(job["id"]),
                company=company,
                title_raw=job.get("title") or "",
                location_raw=location_raw,
                remote_flag=remote_flag,
                description_html=description_html,
                salary_raw=salary_raw,
                source_posted_at=posted_at,
                apply_url=job.get("absolute_url") or "",
                ingested_at=ingested_at,
            )
        )
    return records


def normalize_lever_jobs(
    payload: list[dict[str, Any]],
    company: CompanyEntry,
    ingested_at: str,
) -> list[dict[str, Any]]:
    """Map a Lever postings JSON array into Bronze posting records."""
    records: list[dict[str, Any]] = []
    for job in payload:
        categories = job.get("categories") or {}
        all_locations = categories.get("allLocations") or []
        location_raw = (
            categories.get("location")
            or ("; ".join(str(loc) for loc in all_locations if loc))
            or ""
        )
        workplace = (job.get("workplaceType") or "").lower()
        if workplace == "remote":
            remote_flag: bool | None = True
        elif workplace in {"onsite", "hybrid"}:
            remote_flag = False
        else:
            remote_flag = True if "remote" in location_raw.lower() else None

        body_parts = [job.get("descriptionBody") or job.get("description") or ""]
        for section in job.get("lists") or []:
            header = html.escape(section.get("text") or "")
            items_html = section.get("content") or ""
            if header or items_html:
                body_parts.append(f"<h3>{header}</h3><ul>{items_html}</ul>")
        if job.get("additional"):
            body_parts.append(job["additional"])
        description_html = "\n".join(part for part in body_parts if part)

        salary_range = job.get("salaryRange")
        salary_raw = (
            json.dumps(salary_range, sort_keys=True) if salary_range else None
        )

        records.append(
            _build_bronze_record(
                source="lever",
                source_job_id=str(job["id"]),
                company=company,
                title_raw=job.get("text") or "",
                location_raw=location_raw,
                remote_flag=remote_flag,
                description_html=description_html,
                salary_raw=salary_raw,
                source_posted_at=_to_iso_utc(job.get("createdAt")),
                apply_url=job.get("hostedUrl") or job.get("applyUrl") or "",
                ingested_at=ingested_at,
            )
        )
    return records


def normalize_ashby_jobs(
    payload: dict[str, Any],
    company: CompanyEntry,
    ingested_at: str,
) -> list[dict[str, Any]]:
    """Map an Ashby job-board JSON payload into Bronze posting records."""
    records: list[dict[str, Any]] = []
    for job in payload.get("jobs") or []:
        if job.get("isListed") is False:
            continue

        primary_loc = (job.get("location") or "").strip()
        secondary = [
            (item.get("location") or "").strip()
            for item in (job.get("secondaryLocations") or [])
            if isinstance(item, dict) and item.get("location")
        ]
        loc_parts = [loc for loc in [primary_loc, *secondary] if loc]
        location_raw = " | ".join(dict.fromkeys(loc_parts))

        is_remote = job.get("isRemote")
        if isinstance(is_remote, bool):
            remote_flag: bool | None = is_remote
        elif (job.get("workplaceType") or "").lower() == "remote":
            remote_flag = True
        else:
            remote_flag = None

        comp = job.get("compensation") or {}
        has_comp = any(
            bool(comp.get(k))
            for k in (
                "compensationTierSummary",
                "scrapeableCompensationSalarySummary",
                "compensationTiers",
                "summaryComponents",
            )
        )
        salary_raw = json.dumps(comp, sort_keys=True) if has_comp else None

        records.append(
            _build_bronze_record(
                source="ashby",
                source_job_id=str(job["id"]),
                company=company,
                title_raw=job.get("title") or "",
                location_raw=location_raw,
                remote_flag=remote_flag,
                description_html=job.get("descriptionHtml") or "",
                salary_raw=salary_raw,
                source_posted_at=_to_iso_utc(job.get("publishedAt")),
                apply_url=job.get("jobUrl") or job.get("applyUrl") or "",
                ingested_at=ingested_at,
            )
        )
    return records


def _ats_url(ats: str, token: str) -> str:
    if ats == "greenhouse":
        return f"https://boards-api.greenhouse.io/v1/boards/{token}/jobs?content=true"
    if ats == "lever":
        return f"https://api.lever.co/v0/postings/{token}?mode=json"
    if ats == "ashby":
        return f"https://api.ashbyhq.com/posting-api/job-board/{token}?includeCompensation=true"
    raise ValueError(f"Unsupported ATS provider: {ats}")


_NORMALIZERS = {
    "greenhouse": normalize_greenhouse_jobs,
    "lever": normalize_lever_jobs,
    "ashby": normalize_ashby_jobs,
}


async def fetch_json_with_retries(
    client: httpx.AsyncClient,
    url: str,
    *,
    max_retries: int = MAX_RETRIES,
    base_delay: float = 1.0,
) -> Any:
    """GET JSON from url with exponential backoff on transient HTTP/network failures."""
    last_exc: Exception | None = None
    for attempt in range(max_retries + 1):
        try:
            response = await client.get(url)
            if response.status_code in RETRYABLE_STATUS_CODES:
                raise httpx.HTTPStatusError(
                    f"Retryable status {response.status_code}",
                    request=response.request,
                    response=response,
                )
            response.raise_for_status()
            return response.json()
        except (httpx.TimeoutException, httpx.TransportError, httpx.HTTPStatusError) as exc:
            is_retryable_http = (
                isinstance(exc, httpx.HTTPStatusError)
                and exc.response.status_code not in RETRYABLE_STATUS_CODES
            )
            if is_retryable_http or attempt >= max_retries:
                raise
            last_exc = exc
            delay = base_delay * (2**attempt)
            if (
                isinstance(exc, httpx.HTTPStatusError)
                and exc.response.status_code == 429
                and (retry_after := exc.response.headers.get("Retry-After"))
            ):
                try:
                    delay = max(delay, float(retry_after))
                except ValueError:
                    pass
            await asyncio.sleep(delay)
    if last_exc is not None:
        raise last_exc
    raise RuntimeError(f"Failed to fetch {url}")


async def fetch_ats_source(
    source: str,
    companies: list[CompanyEntry],
    *,
    ingested_at: str | None = None,
    client: httpx.AsyncClient | None = None,
    max_concurrency: int = MAX_CONCURRENCY,
    max_retries: int = MAX_RETRIES,
    base_delay: float = 1.0,
) -> tuple[list[dict[str, Any]], list[str]]:
    """Fetch and normalize all company boards for a single ATS source.

    Returns (records, per_company_errors). Raises RuntimeError if every company
    board for this ATS failed so the caller can mark the source as failed.
    """
    source_key = source.lower()
    if source_key not in _NORMALIZERS:
        raise ValueError(f"Unsupported ATS source: {source}")

    target_companies = [c for c in companies if c.ats == source_key]
    if not target_companies:
        return [], []

    run_ts = ingested_at or datetime.now(tz=UTC).isoformat()
    normalizer = _NORMALIZERS[source_key]
    semaphore = asyncio.Semaphore(max_concurrency)

    async def _fetch_one(
        http_client: httpx.AsyncClient, company: CompanyEntry
    ) -> tuple[list[dict[str, Any]], str | None]:
        url = _ats_url(source_key, company.token)
        async with semaphore:
            try:
                payload = await fetch_json_with_retries(
                    http_client,
                    url,
                    max_retries=max_retries,
                    base_delay=base_delay,
                )
                return normalizer(payload, company, run_ts), None
            except Exception as exc:
                msg = f"{company.name} ({company.token}): {exc}"
                logger.warning("Failed fetching %s board %s: %s", source_key, company.token, exc)
                return [], msg

    owns_client = client is None
    active_client = client or httpx.AsyncClient(
        headers={"User-Agent": DEFAULT_USER_AGENT},
        timeout=DEFAULT_TIMEOUT,
        follow_redirects=True,
    )
    try:
        results = await asyncio.gather(*(_fetch_one(active_client, c) for c in target_companies))
    finally:
        if owns_client:
            await active_client.aclose()

    records: list[dict[str, Any]] = []
    errors: list[str] = []
    for company_records, err in results:
        records.extend(company_records)
        if err is not None:
            errors.append(err)

    if len(errors) == len(target_companies):
        raise RuntimeError(
            f"All {len(target_companies)} {source_key} boards failed: {errors[0]}"
        )

    return records, errors
