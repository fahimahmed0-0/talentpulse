"""Async ATS job-board clients for Greenhouse, Lever, Ashby, SmartRecruiters, Workable, Recruitee.

All clients fetch public JSON endpoints using bounded concurrency, timeouts,
and exponential backoff retries, normalizing records into the unified Bronze schema.
"""

from __future__ import annotations

import asyncio
import hashlib
import html
import json
import logging
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

logger = logging.getLogger(__name__)

DEFAULT_USER_AGENT = "TalentPulse/0.2 (+https://github.com/talentpulse)"
DEFAULT_TIMEOUT = httpx.Timeout(20.0, connect=10.0)
MAX_CONCURRENCY = 8
MAX_RETRIES = 3
RETRYABLE_STATUS_CODES = {429, 500, 502, 503, 504}
MAX_DETAIL_FETCHES_PER_BOARD = 120

_TARGET_TITLE_RE = re.compile(
    r"\b(ai|ml|machine learning|deep learning|llm|nlp|computer vision|generative|"
    r"research scientist|research engineer|applied scientist|data scientist|"
    r"artificial intelligence|"
    r"data engineer|analytics engineer|data analyst|business intelligence|bi engineer|"
    r"devops|sre|site reliability|platform engineer|cloud engineer|infrastructure|mlops|kubernetes|"
    r"database|data platform|software|developer|frontend|front-end|backend|back-end|"
    r"full[- ]?stack|mobile|ios|android|react|node|python|java|golang|rust|typescript|"
    r"web|api|systems engineer|embedded|security engineer|solutions engineer|product engineer|"
    r"forward deployed|qa|sdet|test engineer|engineering manager|tech lead|staff engineer|"
    r"principal engineer)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True, slots=True)
class CompanyEntry:
    """Single employer board entry from config/companies_registry.json."""

    name: str
    ats: str
    token: str
    company_domain: str
    region: str


@dataclass(frozen=True, slots=True)
class BoardStatus:
    """Health telemetry for a single ATS company board fetch."""

    name: str
    ats: str
    token: str
    status: str  # "ok" | "zero_jobs" | "not_found" | "error"
    row_count: int
    status_code: int | None = None
    error: str | None = None


@dataclass(slots=True)
class AtsFetchResult:
    """Aggregated records, board errors, and board-level health from an ATS source."""

    records: list[dict[str, Any]]
    errors: list[str]
    board_statuses: list[BoardStatus]


def is_candidate_target_title(title: str) -> bool:
    """Return True when a title appears relevant to SWE, AI/ML, or Data/Cloud roles."""
    return bool(_TARGET_TITLE_RE.search(title or ""))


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


def to_iso_utc(value: Any) -> str | None:
    """Parse ISO-8601 strings, datetime-like strings, or epoch seconds/ms into UTC ISO-8601."""
    if value is None or value == "":
        return None
    if isinstance(value, (int, float)):
        seconds = value / 1000.0 if value > 1e11 else float(value)
        return datetime.fromtimestamp(seconds, tz=UTC).isoformat()
    if isinstance(value, str):
        normalized = value.strip()
        if normalized.endswith("Z"):
            normalized = normalized[:-1] + "+00:00"
        elif normalized.endswith(" UTC"):
            normalized = normalized[:-4].replace(" ", "T") + "+00:00"
        try:
            dt = datetime.fromisoformat(normalized)
        except ValueError:
            return None
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=UTC)
        return dt.astimezone(UTC).isoformat()
    return None


def build_bronze_record(
    *,
    source: str,
    source_job_id: str,
    company_raw: str,
    company_domain: str,
    region_hint: str,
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
        "company_raw": (company_raw or "").strip(),
        "company_domain": (company_domain or "").strip(),
        "region_hint": region_hint or "Global",
        "title_raw": clean_title,
        "location_raw": clean_location,
        "remote_flag": remote_flag,
        "description_html": clean_desc,
        "salary_raw": salary_raw,
        "source_posted_at": source_posted_at,
        "apply_url": (apply_url or "").strip(),
        "ingested_at": ingested_at,
        "content_hash": compute_content_hash(clean_title, clean_location, clean_desc, salary_raw),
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
        salary_raw = json.dumps(pay_ranges, sort_keys=True) if pay_ranges else None
        posted_at = to_iso_utc(job.get("first_published") or job.get("updated_at"))

        records.append(
            build_bronze_record(
                source="greenhouse",
                source_job_id=str(job["id"]),
                company_raw=company.name,
                company_domain=company.company_domain,
                region_hint=company.region,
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
        salary_raw = json.dumps(salary_range, sort_keys=True) if salary_range else None

        records.append(
            build_bronze_record(
                source="lever",
                source_job_id=str(job["id"]),
                company_raw=company.name,
                company_domain=company.company_domain,
                region_hint=company.region,
                title_raw=job.get("text") or "",
                location_raw=location_raw,
                remote_flag=remote_flag,
                description_html=description_html,
                salary_raw=salary_raw,
                source_posted_at=to_iso_utc(job.get("createdAt")),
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
            build_bronze_record(
                source="ashby",
                source_job_id=str(job["id"]),
                company_raw=company.name,
                company_domain=company.company_domain,
                region_hint=company.region,
                title_raw=job.get("title") or "",
                location_raw=location_raw,
                remote_flag=remote_flag,
                description_html=job.get("descriptionHtml") or "",
                salary_raw=salary_raw,
                source_posted_at=to_iso_utc(job.get("publishedAt")),
                apply_url=job.get("jobUrl") or job.get("applyUrl") or "",
                ingested_at=ingested_at,
            )
        )
    return records


def _format_sr_location(loc: dict[str, Any] | None) -> str:
    if not isinstance(loc, dict):
        return ""
    if loc.get("fullLocation"):
        return str(loc["fullLocation"]).strip()
    parts = [str(loc[k]).strip() for k in ("city", "region", "country") if loc.get(k)]
    base = ", ".join(parts)
    if loc.get("remote") and "remote" not in base.lower():
        return f"Remote - {base}" if base else "Remote"
    return base


def normalize_smartrecruiters_jobs(
    items: list[dict[str, Any]],
    details_by_id: dict[str, dict[str, Any]],
    company: CompanyEntry,
    ingested_at: str,
) -> list[dict[str, Any]]:
    """Map SmartRecruiters postings list + detail payloads into Bronze records."""
    records: list[dict[str, Any]] = []
    for item in items:
        job_id = str(item["id"])
        detail = details_by_id.get(job_id) or {}
        loc_obj = detail.get("location") or item.get("location") or {}
        location_raw = _format_sr_location(loc_obj)
        remote_flag: bool | None = (
            bool(loc_obj["remote"]) if isinstance(loc_obj.get("remote"), bool) else None
        )

        sections = ((detail.get("jobAd") or {}).get("sections")) or {}
        desc_parts = [
            sections.get(k, {}).get("text") or ""
            for k in (
                "companyDescription",
                "jobDescription",
                "qualifications",
                "additionalInformation",
            )
            if isinstance(sections.get(k), dict)
        ]
        description_html = "\n".join(p for p in desc_parts if p)

        comp = detail.get("compensation")
        salary_raw = json.dumps(comp, sort_keys=True) if comp else None
        apply_url = (
            detail.get("postingUrl")
            or detail.get("applyUrl")
            or f"https://jobs.smartrecruiters.com/{company.token}/{job_id}"
        )

        records.append(
            build_bronze_record(
                source="smartrecruiters",
                source_job_id=job_id,
                company_raw=company.name,
                company_domain=company.company_domain,
                region_hint=company.region,
                title_raw=detail.get("name") or item.get("name") or "",
                location_raw=location_raw,
                remote_flag=remote_flag,
                description_html=description_html,
                salary_raw=salary_raw,
                source_posted_at=to_iso_utc(detail.get("releasedDate") or item.get("releasedDate")),
                apply_url=apply_url,
                ingested_at=ingested_at,
            )
        )
    return records


def normalize_workable_jobs(
    list_payload: dict[str, Any],
    details_by_shortcode: dict[str, dict[str, Any]],
    company: CompanyEntry,
    ingested_at: str,
) -> list[dict[str, Any]]:
    """Map Workable v1 widget list + v2 detail payloads into Bronze records."""
    records: list[dict[str, Any]] = []
    for item in list_payload.get("jobs") or []:
        shortcode = str(item.get("shortcode") or "")
        if not shortcode:
            continue
        detail = details_by_shortcode.get(shortcode) or {}

        city = (item.get("city") or "").strip()
        country = (item.get("country") or "").strip()
        loc_parts = [p for p in (city, country) if p]
        location_raw = ", ".join(loc_parts)
        telecommuting = item.get("telecommuting")
        remote_flag: bool | None = bool(telecommuting) if isinstance(telecommuting, bool) else None
        if remote_flag and "remote" not in location_raw.lower():
            location_raw = f"Remote - {location_raw}" if location_raw else "Remote"

        desc_parts = [
            detail.get("description") or "",
            detail.get("requirements") or "",
            detail.get("benefits") or "",
        ]
        description_html = "\n".join(p for p in desc_parts if p)

        records.append(
            build_bronze_record(
                source="workable",
                source_job_id=shortcode,
                company_raw=company.name,
                company_domain=company.company_domain,
                region_hint=company.region,
                title_raw=item.get("title") or detail.get("title") or "",
                location_raw=location_raw,
                remote_flag=remote_flag,
                description_html=description_html,
                salary_raw=None,
                source_posted_at=to_iso_utc(
                    detail.get("published") or item.get("published_on") or item.get("created_at")
                ),
                apply_url=item.get("url") or item.get("application_url") or "",
                ingested_at=ingested_at,
            )
        )
    return records


def normalize_recruitee_jobs(
    payload: dict[str, Any],
    company: CompanyEntry,
    ingested_at: str,
) -> list[dict[str, Any]]:
    """Map a Recruitee public offers payload into Bronze records."""
    records: list[dict[str, Any]] = []
    for offer in payload.get("offers") or []:
        location_raw = (offer.get("location") or "").strip()
        if not location_raw:
            parts = [str(offer[k]).strip() for k in ("city", "country") if offer.get(k)]
            location_raw = ", ".join(parts)

        is_remote = offer.get("remote")
        remote_flag: bool | None = bool(is_remote) if isinstance(is_remote, bool) else None
        if remote_flag and "remote" not in location_raw.lower():
            location_raw = f"Remote - {location_raw}" if location_raw else "Remote"

        desc_parts = [offer.get("description") or "", offer.get("requirements") or ""]
        description_html = "\n".join(p for p in desc_parts if p)

        salary_obj = offer.get("salary")
        has_salary = isinstance(salary_obj, dict) and any(
            salary_obj.get(k) is not None for k in ("min", "max")
        )
        salary_raw = json.dumps(salary_obj, sort_keys=True) if has_salary else None

        records.append(
            build_bronze_record(
                source="recruitee",
                source_job_id=str(offer["id"]),
                company_raw=company.name,
                company_domain=company.company_domain,
                region_hint=company.region,
                title_raw=offer.get("title") or "",
                location_raw=location_raw,
                remote_flag=remote_flag,
                description_html=description_html,
                salary_raw=salary_raw,
                source_posted_at=to_iso_utc(offer.get("published_at") or offer.get("created_at")),
                apply_url=offer.get("careers_url") or offer.get("careers_apply_url") or "",
                ingested_at=ingested_at,
            )
        )
    return records


def _ats_url(ats: str, token: str) -> str:
    if ats == "greenhouse":
        return (
            f"https://boards-api.greenhouse.io/v1/boards/{token}/jobs"
            "?content=true&pay_transparency=true"
        )
    if ats == "lever":
        return f"https://api.lever.co/v0/postings/{token}?mode=json"
    if ats == "ashby":
        return f"https://api.ashbyhq.com/posting-api/job-board/{token}?includeCompensation=true"
    if ats == "smartrecruiters":
        return f"https://api.smartrecruiters.com/v1/companies/{token}/postings?limit=100"
    if ats == "workable":
        return f"https://apply.workable.com/api/v1/widget/accounts/{token}"
    if ats == "recruitee":
        return f"https://{token}.recruitee.com/api/offers/"
    raise ValueError(f"Unsupported ATS provider: {ats}")


_SIMPLE_NORMALIZERS = {
    "greenhouse": normalize_greenhouse_jobs,
    "lever": normalize_lever_jobs,
    "ashby": normalize_ashby_jobs,
    "recruitee": normalize_recruitee_jobs,
}

SUPPORTED_ATS_SOURCES = (*_SIMPLE_NORMALIZERS.keys(), "smartrecruiters", "workable")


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


async def _fetch_smartrecruiters_board(
    client: httpx.AsyncClient,
    company: CompanyEntry,
    run_ts: str,
    semaphore: asyncio.Semaphore,
    max_retries: int,
    base_delay: float,
) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    offset = 0
    while offset < 500:
        url = (
            f"https://api.smartrecruiters.com/v1/companies/{company.token}/postings"
            f"?limit=100&offset={offset}"
        )
        async with semaphore:
            page = await fetch_json_with_retries(
                client, url, max_retries=max_retries, base_delay=base_delay
            )
        batch = page.get("content") or []
        items.extend(batch)
        total = int(page.get("totalFound") or len(items))
        if not batch or len(items) >= total:
            break
        offset += len(batch)

    target_items = [item for item in items if is_candidate_target_title(item.get("name") or "")][
        :MAX_DETAIL_FETCHES_PER_BOARD
    ]

    async def _get_detail(job_id: str) -> tuple[str, dict[str, Any]]:
        detail_url = (
            f"https://api.smartrecruiters.com/v1/companies/{company.token}/postings/{job_id}"
        )
        async with semaphore:
            try:
                data = await fetch_json_with_retries(
                    client, detail_url, max_retries=max_retries, base_delay=base_delay
                )
                return job_id, data
            except Exception as exc:
                logger.debug("SmartRecruiters detail %s failed: %s", job_id, exc)
                return job_id, {}

    detail_pairs = await asyncio.gather(*(_get_detail(str(item["id"])) for item in target_items))
    details_by_id = dict(detail_pairs)
    return normalize_smartrecruiters_jobs(target_items, details_by_id, company, run_ts)


async def _fetch_workable_board(
    client: httpx.AsyncClient,
    company: CompanyEntry,
    run_ts: str,
    semaphore: asyncio.Semaphore,
    max_retries: int,
    base_delay: float,
) -> list[dict[str, Any]]:
    list_url = _ats_url("workable", company.token)
    async with semaphore:
        list_payload = await fetch_json_with_retries(
            client, list_url, max_retries=max_retries, base_delay=base_delay
        )
    all_jobs = list_payload.get("jobs") or []
    target_jobs = [j for j in all_jobs if is_candidate_target_title(j.get("title") or "")][
        :MAX_DETAIL_FETCHES_PER_BOARD
    ]

    async def _get_detail(shortcode: str) -> tuple[str, dict[str, Any]]:
        detail_url = f"https://apply.workable.com/api/v2/accounts/{company.token}/jobs/{shortcode}"
        async with semaphore:
            try:
                data = await fetch_json_with_retries(
                    client, detail_url, max_retries=max_retries, base_delay=base_delay
                )
                return shortcode, data
            except Exception as exc:
                logger.debug("Workable detail %s failed: %s", shortcode, exc)
                return shortcode, {}

    detail_pairs = await asyncio.gather(
        *(_get_detail(str(j["shortcode"])) for j in target_jobs if j.get("shortcode"))
    )
    return normalize_workable_jobs({"jobs": target_jobs}, dict(detail_pairs), company, run_ts)


async def fetch_ats_source_detailed(
    source: str,
    companies: list[CompanyEntry],
    *,
    ingested_at: str | None = None,
    client: httpx.AsyncClient | None = None,
    max_concurrency: int = MAX_CONCURRENCY,
    max_retries: int = MAX_RETRIES,
    base_delay: float = 1.0,
) -> AtsFetchResult:
    """Fetch and normalize all boards for an ATS source, returning records + board statuses."""
    source_key = source.lower()
    if source_key not in SUPPORTED_ATS_SOURCES:
        raise ValueError(f"Unsupported ATS source: {source}")

    target_companies = [c for c in companies if c.ats == source_key]
    if not target_companies:
        return AtsFetchResult(records=[], errors=[], board_statuses=[])

    run_ts = ingested_at or datetime.now(tz=UTC).isoformat()
    semaphore = asyncio.Semaphore(max_concurrency)

    async def _fetch_one(
        http_client: httpx.AsyncClient, company: CompanyEntry
    ) -> tuple[list[dict[str, Any]], str | None, BoardStatus]:
        try:
            if source_key == "smartrecruiters":
                recs = await _fetch_smartrecruiters_board(
                    http_client, company, run_ts, semaphore, max_retries, base_delay
                )
            elif source_key == "workable":
                recs = await _fetch_workable_board(
                    http_client, company, run_ts, semaphore, max_retries, base_delay
                )
            else:
                url = _ats_url(source_key, company.token)
                async with semaphore:
                    payload = await fetch_json_with_retries(
                        http_client,
                        url,
                        max_retries=max_retries,
                        base_delay=base_delay,
                    )
                recs = _SIMPLE_NORMALIZERS[source_key](payload, company, run_ts)

            b_status = "ok" if recs else "zero_jobs"
            return (
                recs,
                None,
                BoardStatus(
                    name=company.name,
                    ats=source_key,
                    token=company.token,
                    status=b_status,
                    row_count=len(recs),
                    status_code=200,
                ),
            )
        except httpx.HTTPStatusError as exc:
            code = exc.response.status_code
            msg = f"{company.name} ({company.token}): HTTP {code}"
            logger.warning("Failed fetching %s board %s: %s", source_key, company.token, msg)
            b_status = "not_found" if code == 404 else "error"
            return (
                [],
                msg,
                BoardStatus(
                    name=company.name,
                    ats=source_key,
                    token=company.token,
                    status=b_status,
                    row_count=0,
                    status_code=code,
                    error=str(exc),
                ),
            )
        except Exception as exc:
            msg = f"{company.name} ({company.token}): {exc}"
            logger.warning("Failed fetching %s board %s: %s", source_key, company.token, exc)
            return (
                [],
                msg,
                BoardStatus(
                    name=company.name,
                    ats=source_key,
                    token=company.token,
                    status="error",
                    row_count=0,
                    error=str(exc),
                ),
            )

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
    board_statuses: list[BoardStatus] = []
    for company_records, err, b_stat in results:
        records.extend(company_records)
        board_statuses.append(b_stat)
        if err is not None:
            errors.append(err)

    if len(errors) == len(target_companies):
        raise RuntimeError(f"All {len(target_companies)} {source_key} boards failed: {errors[0]}")

    return AtsFetchResult(records=records, errors=errors, board_statuses=board_statuses)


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
    """Backwards-compatible wrapper returning (records, errors)."""
    result = await fetch_ats_source_detailed(
        source,
        companies,
        ingested_at=ingested_at,
        client=client,
        max_concurrency=max_concurrency,
        max_retries=max_retries,
        base_delay=base_delay,
    )
    return result.records, result.errors
