"""Unit tests for expanded India ATS coverage, Jooble India API client, and survey quantiles."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import httpx
import pytest

from config.settings import Settings
from pipeline.ingestion.board_clients import (
    ATTRIBUTION_REQUIRED,
    BOARD_SOURCES,
    fetch_jooble,
    normalize_jooble_jobs,
)
from pipeline.ingestion.salary_parser import parse_salary
from pipeline.ml.build_india_survey_benchmark import compute_india_survey_benchmark


def test_settings_jooble_defaults_and_override(monkeypatch, tmp_path: Path) -> None:
    """JOOBLE_API_KEY must be optional and default JOOBLE_COUNTRY_HOST to in.jooble.org."""
    monkeypatch.delenv("JOOBLE_API_KEY", raising=False)
    monkeypatch.delenv("JOOBLE_COUNTRY_HOST", raising=False)

    cfg = Settings(_env_file=tmp_path / "none.env")
    assert cfg.JOOBLE_API_KEY is None
    assert cfg.JOOBLE_COUNTRY_HOST == "in.jooble.org"

    cfg_override = Settings(
        JOOBLE_API_KEY="test-key",
        JOOBLE_COUNTRY_HOST="https://jooble.org/",
        _env_file=tmp_path / "none.env",
    )
    assert cfg_override.JOOBLE_API_KEY == "test-key"
    assert cfg_override.JOOBLE_COUNTRY_HOST == "https://jooble.org/"


def test_companies_registry_includes_verified_india_boards() -> None:
    """Registry must remain unique by (ats, token) and include verified Indian hiring boards."""
    entries = json.loads(Path("config/companies_registry.json").read_text(encoding="utf-8"))
    keys = [(entry["ats"], entry["token"].lower()) for entry in entries]
    assert len(keys) == len(set(keys))
    assert all(entry["region"] in {"India", "Global"} for entry in entries)

    by_name = {entry["name"]: entry for entry in entries}
    for company in (
        "PhonePe",
        "Swiggy",
        "Freshworks",
        "Glean",
        "Tower Research Capital",
        "Observe.AI",
        "FamPay",
        "Pocket FM",
        "Atlan",
    ):
        assert company in by_name
        assert by_name[company]["token"]


def test_normalize_jooble_jobs_maps_fields_and_attribution() -> None:
    """normalize_jooble_jobs preserves HTML snippet, wrapped salary, and India region hint."""
    assert "jooble" in BOARD_SOURCES
    assert "jooble" in ATTRIBUTION_REQUIRED

    payload = {
        "totalCount": 2,
        "jobs": [
            {
                "id": 998877,
                "title": "Senior Backend Engineer (Remote)",
                "location": "Bengaluru, Karnataka",
                "snippet": "Build distributed systems with <b>Python</b> and Go.",
                "salary": "20 - 30 LPA",
                "type": "Full-time",
                "link": "https://in.jooble.org/desc/998877",
                "company": "FinPay Tech",
                "updated": "2026-12-14T10:30:00Z",
            },
            {
                "id": "",
                "title": "Empty ID Skipped",
                "link": "",
            },
        ],
    }

    records = normalize_jooble_jobs(payload, "in.jooble.org", "2026-12-15T00:00:00+00:00")
    assert len(records) == 1
    rec = records[0]
    assert rec["source"] == "jooble"
    assert rec["source_job_id"] == "998877"
    assert rec["company_raw"] == "FinPay Tech"
    assert rec["region_hint"] == "India"
    assert rec["remote_flag"] is True
    assert "<b>Python</b>" in rec["description_html"]
    assert "Full-time" in rec["description_html"]
    assert json.loads(rec["salary_raw"]) == {"text": "20 - 30 LPA"}
    assert rec["apply_url"] == "https://in.jooble.org/desc/998877"


@pytest.mark.parametrize("key_value", [None, "", "   "])
def test_fetch_jooble_skips_cleanly_without_network(tmp_path: Path, key_value: str | None) -> None:
    """Missing or blank secrets from CI must skip Jooble with zero HTTP requests."""
    called = False

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal called
        called = True
        return httpx.Response(200, json={"jobs": []})

    cfg = Settings(
        DATA_DIR=tmp_path / "data",
        JOOBLE_API_KEY=key_value,
        _env_file=tmp_path / "none.env",
    )

    async def _run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await fetch_jooble(cfg, client=client)

    records, skipped = asyncio.run(_run())
    assert skipped is True
    assert records == []
    assert called is False


def test_fetch_jooble_posts_dedupes_and_stops_on_empty(tmp_path: Path) -> None:
    """fetch_jooble sends bounded POST queries, stops on empty page, and dedupes IDs."""
    calls: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "POST"
        assert request.url.host == "in.jooble.org"
        body = json.loads(request.content.decode("utf-8"))
        calls.append(body)
        if body["page"] == 1:
            return httpx.Response(
                200,
                json={
                    "jobs": [
                        {
                            "id": 101,
                            "title": "Software Engineer",
                            "location": "Hyderabad, India",
                            "snippet": "Python FastAPI microservices",
                            "salary": "1800000 - 2400000 INR",
                            "link": "https://in.jooble.org/desc/101",
                            "company": "Deccan Cloud",
                            "updated": "2026-12-14T08:00:00Z",
                        }
                    ]
                },
            )
        return httpx.Response(200, json={"jobs": []})

    cfg = Settings(
        DATA_DIR=tmp_path / "data",
        JOOBLE_API_KEY="secret-jooble-token",
        _env_file=tmp_path / "none.env",
    )

    async def _run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await fetch_jooble(
                cfg,
                client=client,
                queries=("software engineer", "data engineer"),
                max_pages_per_query=2,
                max_retries=0,
                base_delay=0.0,
            )

    records, skipped = asyncio.run(_run())
    assert skipped is False
    assert len(records) == 1
    assert len(calls) == 4
    assert calls[0]["location"] == "India"


def test_fetch_jooble_redacts_api_key_in_error_message(tmp_path: Path) -> None:
    """HTTP error raised when all Jooble calls fail must never expose JOOBLE_API_KEY."""
    secret = "super-secret-jooble-xyz"

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, json={"error": "upstream error"})

    cfg = Settings(
        DATA_DIR=tmp_path / "data",
        JOOBLE_API_KEY=secret,
        _env_file=tmp_path / "none.env",
    )

    async def _run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await fetch_jooble(
                cfg,
                client=client,
                queries=("software engineer",),
                max_pages_per_query=1,
                max_retries=0,
                base_delay=0.0,
            )

    with pytest.raises(RuntimeError) as exc_info:
        asyncio.run(_run())
    assert secret not in str(exc_info.value)


def test_trailing_iso_salary_formats_from_jooble() -> None:
    """Trailing ISO ranges like '120000 - 150000 USD' and INR strings parse accurately."""
    fx = {"USD": 1.0, "INR": 90.0}

    usd_parsed = parse_salary(json.dumps({"text": "120000 - 150000 USD"}), None, fx)
    assert usd_parsed is not None
    assert usd_parsed.salary_mid_usd == 135_000.0
    assert usd_parsed.salary_currency_orig == "USD"

    inr_parsed = parse_salary(json.dumps({"text": "1800000 - 2700000 INR"}), None, fx)
    assert inr_parsed is not None
    assert inr_parsed.salary_currency_orig == "INR"
    assert inr_parsed.salary_mid_usd == 25_000.0
    assert inr_parsed.salary_mid_inr == 2_250_000.0

    year_noise = parse_salary(json.dumps({"text": "Target release 2026 USD"}), None, fx)
    assert year_noise is None


def test_compute_india_survey_benchmark_enforces_filters_and_masking(tmp_path: Path) -> None:
    """Survey benchmark filters employed INR annual rows and masks slices < min_segment_n."""
    csv_path = tmp_path / "survey.csv"
    csv_path.write_text(
        "\n".join(
            [
                "Country,Employment,Currency,Compensation,WorkExp,Role",
                "India,Employed,INR Indian rupee,600000,1,\"Developer, full-stack\"",
                "India,Employed,INR Indian rupee,1200000,4,\"Developer, back-end\"",
                "India,Employed,INR Indian rupee,2400000,7,\"Data engineer\"",
                "India,Employed,INR Indian rupee,50000,2,\"Developer, full-stack\"",
                "India,Not employed,INR Indian rupee,900000,2,\"Developer, full-stack\"",
                "United States,Employed,USD United States dollar,200000,5,\"AI/ML engineer\"",
            ]
        ),
        encoding="utf-8",
    )

    masked_payload = compute_india_survey_benchmark(csv_path, min_segment_n=30)
    assert masked_payload["total_india_employed"] == 4
    assert masked_payload["overall"]["n_responses"] == 3
    assert masked_payload["overall"]["masked"] is True
    assert masked_payload["overall"]["p50_lpa"] is None

    unmasked = compute_india_survey_benchmark(csv_path, min_segment_n=2)
    assert unmasked["overall"]["masked"] is False
    assert unmasked["overall"]["p50_lpa"] == 12.0
    swe_track = next(row for row in unmasked["by_track"] if row["segment"] == "SWE / Full-Stack")
    assert swe_track["n_responses"] == 2
    assert swe_track["masked"] is False
    assert swe_track["p50_lpa"] == 9.0
    data_track = next(row for row in unmasked["by_track"] if row["segment"] == "Data / Cloud")
    assert data_track["n_responses"] == 1
    assert data_track["masked"] is True
