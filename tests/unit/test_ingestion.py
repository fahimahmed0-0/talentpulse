"""Unit tests for Phase 1B ATS clients and dlt Bronze ingestion."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import duckdb
import httpx

from config.settings import Settings
from pipeline.ingestion.ats_clients import (
    CompanyEntry,
    compute_content_hash,
    fetch_json_with_retries,
    normalize_ashby_jobs,
    normalize_greenhouse_jobs,
    normalize_lever_jobs,
)
from pipeline.ingestion.run_ingestion import run_ingestion

FIXTURES_DIR = Path(__file__).resolve().parents[1] / "fixtures" / "ats"


def _load_fixture(filename: str):
    return json.loads((FIXTURES_DIR / filename).read_text(encoding="utf-8"))


def test_greenhouse_mapping_and_unescaping() -> None:
    """Greenhouse payloads map cleanly and unescape HTML entities."""
    payload = _load_fixture("greenhouse_sample.json")
    company = CompanyEntry("Vercel", "greenhouse", "vercel", "vercel.com", "Global")
    records = normalize_greenhouse_jobs(payload, company, "2026-12-09T00:00:00+00:00")

    assert len(records) == 2
    first = records[0]
    assert first["source"] == "greenhouse"
    assert first["company_domain"] == "vercel.com"
    assert first["source_job_id"] == str(payload["jobs"][0]["id"])
    assert first["title_raw"] == payload["jobs"][0]["title"]
    assert "<" in first["description_html"]
    assert "&lt;" not in first["description_html"]
    assert first["source_posted_at"].endswith("+00:00")
    assert len(first["content_hash"]) == 64


def test_lever_mapping_and_salary_range() -> None:
    """Lever payloads map categories, epoch timestamps, and optional salaryRange."""
    payload = _load_fixture("lever_sample.json")
    payload[0]["salaryRange"] = {"min": 1800000, "max": 2400000, "currency": "INR"}
    company = CompanyEntry("Meesho", "lever", "meesho", "meesho.com", "India")
    records = normalize_lever_jobs(payload, company, "2026-12-09T00:00:00+00:00")

    assert len(records) == 2
    assert records[0]["source"] == "lever"
    assert records[0]["remote_flag"] is False
    assert records[0]["salary_raw"] is not None
    assert "1800000" in records[0]["salary_raw"]
    assert records[0]["source_posted_at"].endswith("+00:00")
    assert records[1]["salary_raw"] is None


def test_ashby_mapping_filters_unlisted_and_captures_compensation() -> None:
    """Ashby mapping skips unlisted postings and preserves structured compensation."""
    payload = _load_fixture("ashby_sample.json")
    payload["jobs"].append(
        {
            "id": "hidden-1",
            "title": "Hidden Role",
            "isListed": False,
            "location": "Remote",
            "descriptionHtml": "<p>Hidden</p>",
        }
    )
    payload["jobs"][0]["compensation"] = {
        "compensationTierSummary": "$180K – $220K",
        "compensationTiers": [],
    }
    company = CompanyEntry("Supabase", "ashby", "supabase", "supabase.com", "Global")
    records = normalize_ashby_jobs(payload, company, "2026-12-09T00:00:00+00:00")

    assert len(records) == 1
    assert records[0]["source"] == "ashby"
    assert records[0]["remote_flag"] is True
    assert "$180K" in (records[0]["salary_raw"] or "")


def test_content_hash_stability_across_runs() -> None:
    """Unchanged job content produces identical content_hash across runs."""
    payload = _load_fixture("greenhouse_sample.json")
    company = CompanyEntry("Vercel", "greenhouse", "vercel", "vercel.com", "Global")

    run1 = normalize_greenhouse_jobs(payload, company, "2026-12-09T01:00:00+00:00")
    run2 = normalize_greenhouse_jobs(payload, company, "2026-12-10T01:00:00+00:00")

    assert run1[0]["content_hash"] == run2[0]["content_hash"]
    changed_hash = compute_content_hash(
        run1[0]["title_raw"] + " II",
        run1[0]["location_raw"],
        run1[0]["description_html"],
        run1[0]["salary_raw"],
    )
    assert changed_hash != run1[0]["content_hash"]


def test_retry_recovers_from_transient_429() -> None:
    """fetch_json_with_retries retries on 429 and returns JSON on recovery."""
    attempts = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            return httpx.Response(429, headers={"Retry-After": "0"})
        return httpx.Response(200, json={"ok": True})

    async def _run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await fetch_json_with_retries(
                client, "https://example.test/jobs", max_retries=2, base_delay=0.0
            )

    result = asyncio.run(_run())
    assert result == {"ok": True}
    assert attempts == 2


def test_run_ingestion_isolates_failing_source(tmp_path: Path) -> None:
    """One failing ATS source must not stop other sources from writing Parquet."""
    gh_payload = _load_fixture("greenhouse_sample.json")
    lv_payload = _load_fixture("lever_sample.json")
    ab_payload = _load_fixture("ashby_sample.json")

    registry_file = tmp_path / "companies.json"
    registry_file.write_text(
        json.dumps(
            [
                {
                    "name": "Vercel",
                    "ats": "greenhouse",
                    "token": "vercel",
                    "company_domain": "vercel.com",
                    "region": "Global",
                },
                {
                    "name": "Meesho",
                    "ats": "lever",
                    "token": "meesho",
                    "company_domain": "meesho.com",
                    "region": "India",
                },
                {
                    "name": "Supabase",
                    "ats": "ashby",
                    "token": "supabase",
                    "company_domain": "supabase.com",
                    "region": "Global",
                },
            ]
        ),
        encoding="utf-8",
    )

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "greenhouse.io" in url:
            return httpx.Response(500, json={"error": "upstream down"})
        if "lever.co" in url:
            return httpx.Response(200, json=lv_payload)
        if "ashbyhq.com" in url:
            return httpx.Response(200, json=ab_payload)
        return httpx.Response(404)

    settings = Settings(DATA_DIR=tmp_path / "data", _env_file=tmp_path / "none.env")

    # Verify greenhouse fixture separately isn't accidentally empty
    assert len(gh_payload["jobs"]) == 2

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    try:
        meta = run_ingestion(
            settings=settings,
            registry_path=registry_file,
            run_date="2026-12-09",
            client=client,
            max_retries=0,
            base_delay=0.0,
        )
    finally:
        asyncio.run(client.aclose())

    assert meta["sources"]["greenhouse"]["status"] == "error"
    assert meta["sources"]["greenhouse"]["row_count"] == 0
    assert meta["sources"]["lever"]["status"] == "ok"
    assert meta["sources"]["lever"]["row_count"] == 2
    assert meta["sources"]["ashby"]["status"] == "ok"
    assert meta["sources"]["ashby"]["row_count"] == 1
    assert meta["total_rows"] == 3

    meta_disk = json.loads((settings.DATA_DIR / "run_meta.json").read_text(encoding="utf-8"))
    assert meta_disk["total_rows"] == 3

    lever_parquets = list((settings.bronze_dir / "lever" / "2026-12-09").glob("*.parquet"))
    ashby_parquets = list((settings.bronze_dir / "ashby" / "2026-12-09").glob("*.parquet"))
    assert len(lever_parquets) == 1
    assert len(ashby_parquets) == 1

    rows = duckdb.sql(
        f"SELECT count(*) FROM read_parquet('{lever_parquets[0].as_posix()}')"
    ).fetchall()
    assert rows[0][0] == 2

    schema_cols = {
        row[0]
        for row in duckdb.sql(
            f"DESCRIBE SELECT * FROM read_parquet('{lever_parquets[0].as_posix()}')"
        ).fetchall()
    }
    assert {
        "source",
        "source_job_id",
        "company_domain",
        "title_raw",
        "salary_raw",
        "remote_flag",
        "content_hash",
    }.issubset(schema_cols)
