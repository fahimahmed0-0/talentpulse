"""Integration tests for Phase 1C end-to-end dbt pipeline & idempotency."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import duckdb
import httpx

from config.settings import Settings
from pipeline.ingestion.state_store import pull_state
from pipeline.run_all import run_all, run_dbt_build


def _make_sample_registry(path: Path) -> Path:
    path.write_text(
        json.dumps(
            [
                {
                    "name": "AcmeIndia",
                    "ats": "greenhouse",
                    "token": "acmeindia",
                    "company_domain": "acmeindia.example",
                    "region": "India",
                },
                {
                    "name": "GlobalAI",
                    "ats": "ashby",
                    "token": "globalai",
                    "company_domain": "globalai.example",
                    "region": "Global",
                },
            ]
        ),
        encoding="utf-8",
    )
    return path


def _day1_payloads():
    gh = {
        "jobs": [
            {
                "id": 101,
                "title": "Senior Backend Software Engineer",
                "location": {"name": "Bengaluru, India"},
                "content": "&lt;p&gt;Build Python and FastAPI microservices.&lt;/p&gt;",
                "first_published": "2026-12-08T10:00:00Z",
                "absolute_url": "https://boards.greenhouse.io/acmeindia/jobs/101",
            },
            {
                "id": 102,
                "title": "Account Executive",
                "location": {"name": "Mumbai, India"},
                "content": "<p>Enterprise sales role.</p>",
                "first_published": "2026-12-08T10:00:00Z",
                "absolute_url": "https://boards.greenhouse.io/acmeindia/jobs/102",
            },
        ]
    }
    ab = {
        "jobs": [
            {
                "id": "ai-1",
                "title": "Machine Learning Engineer",
                "location": "Remote",
                "isRemote": True,
                "isListed": True,
                "publishedAt": "2026-12-08T12:00:00Z",
                "jobUrl": "https://jobs.ashbyhq.com/globalai/ai-1",
                "descriptionHtml": "<p>Train LLM pipelines in PyTorch.</p>",
                "compensation": {},
            },
            {
                "id": "de-1",
                "title": "Data Engineer",
                "location": "Remote",
                "isRemote": True,
                "isListed": True,
                "publishedAt": "2026-12-08T12:00:00Z",
                "jobUrl": "https://jobs.ashbyhq.com/globalai/de-1",
                "descriptionHtml": "<p>Maintain dbt and DuckDB pipelines.</p>",
                "compensation": {},
            },
        ]
    }
    return gh, ab


def _read_history(parquet_path: Path) -> list[tuple]:
    return duckdb.sql(
        "SELECT source, source_job_id, CAST(first_seen_at AS VARCHAR), "
        "CAST(last_seen_at AS VARCHAR), is_open "
        f"FROM read_parquet('{parquet_path.as_posix()}')"
    ).fetchall()


def _read_descriptions(parquet_path: Path) -> list[tuple]:
    return duckdb.sql(
        f"SELECT content_hash, description_text FROM read_parquet('{parquet_path.as_posix()}')"
    ).fetchall()


def test_run_all_idempotent_same_day_and_advances_next_day(tmp_path: Path) -> None:
    """Verify Gate 1 invariants: same-day idempotency & multi-day history tracking."""
    registry = _make_sample_registry(tmp_path / "registry.json")
    settings = Settings(DATA_DIR=tmp_path / "data", _env_file=tmp_path / "none.env")
    public_data_dir = tmp_path / "public_data"
    hist_parquet = settings.state_next_dir / "job_history.parquet"
    desc_parquet = settings.state_next_dir / "job_descriptions.parquet"
    pulse_file = public_data_dir / "mart_market_pulse.json"

    gh_day1, ab_day1 = _day1_payloads()
    current_gh = gh_day1
    current_ab = ab_day1

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "greenhouse.io" in url:
            return httpx.Response(200, json=current_gh)
        if "ashbyhq.com" in url:
            return httpx.Response(200, json=current_ab)
        return httpx.Response(404)

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    try:
        # Day 1 - Run 1
        run_all(
            settings=settings,
            registry_path=registry,
            public_data_dir=public_data_dir,
            run_date="2026-12-09",
            sources=("greenhouse", "ashby"),
            client=client,
            run_ml_stage=False,
        )

        hist_1 = _read_history(hist_parquet)
        desc_1 = _read_descriptions(desc_parquet)
        pulse_1 = json.loads(pulse_file.read_text("utf-8"))

        # Account Executive filtered out -> 3 tech jobs remain
        assert len(hist_1) == 3
        assert len(desc_1) == 3
        # Phase 2.9: first_seen_at uses earlier source_posted_at (2026-12-08)
        assert all(row[2] == "2026-12-08" and row[3] == "2026-12-09" and row[4] for row in hist_1)

        # Day 1 - Run 2 (must produce identical state & mart output)
        run_all(
            settings=settings,
            registry_path=registry,
            public_data_dir=public_data_dir,
            run_date="2026-12-09",
            sources=("greenhouse", "ashby"),
            client=client,
            run_ml_stage=False,
        )
        assert _read_history(hist_parquet) == hist_1
        assert _read_descriptions(desc_parquet) == desc_1
        assert json.loads(pulse_file.read_text("utf-8")) == pulse_1

        # Day 2 - de-1 closes, 101 & ai-1 stay open, new swe-2 opens
        current_ab = {
            "jobs": [
                ab_day1["jobs"][0],
                {
                    "id": "swe-2",
                    "title": "Full Stack TypeScript Developer",
                    "location": "Remote",
                    "isRemote": True,
                    "isListed": True,
                    "publishedAt": "2026-12-10T09:00:00Z",
                    "jobUrl": "https://jobs.ashbyhq.com/globalai/swe-2",
                    "descriptionHtml": "<p>Build Next.js apps.</p>",
                    "compensation": {},
                },
            ]
        }

        run_all(
            settings=settings,
            registry_path=registry,
            public_data_dir=public_data_dir,
            run_date="2026-12-10",
            sources=("greenhouse", "ashby"),
            client=client,
            run_ml_stage=False,
        )

        hist_day2 = {(r[0], r[1]): (r[2], r[3], r[4]) for r in _read_history(hist_parquet)}
        desc_day2 = _read_descriptions(desc_parquet)
        pulse_day2 = json.loads(pulse_file.read_text("utf-8"))

        # Existing open jobs keep first_seen_at=2026-12-08 and advance last_seen_at=2026-12-10
        assert hist_day2[("greenhouse", "101")] == ("2026-12-08", "2026-12-10", True)
        assert hist_day2[("ashby", "ai-1")] == ("2026-12-08", "2026-12-10", True)
        # Closed job keeps last_seen_at=2026-12-09 and flips is_open=False
        assert hist_day2[("ashby", "de-1")] == ("2026-12-08", "2026-12-09", False)
        # Newly opened job gets first_seen_at=last_seen_at=2026-12-10
        assert hist_day2[("ashby", "swe-2")] == ("2026-12-10", "2026-12-10", True)
        # Descriptions accumulated without duplicating the 3 existing hashes
        assert len(desc_day2) == 4
        # Daily series retains both dates
        dates_in_series = {item["metric_date"] for item in pulse_day2["daily_series"]}
        assert dates_in_series == {"2026-12-09", "2026-12-10"}
    finally:
        asyncio.run(client.aclose())


def test_dbt_build_succeeds_on_committed_bronze_fixture(tmp_path: Path) -> None:
    """CI verification: dbt build passes cleanly against tests/fixtures/bronze."""
    fixture_bronze = Path(__file__).resolve().parents[1] / "fixtures" / "bronze"
    assert (fixture_bronze / "sample_bronze.parquet").exists()

    settings = Settings(DATA_DIR=tmp_path / "data", _env_file=tmp_path / "none.env")
    pull_state(settings=settings)

    run_dbt_build(
        settings=settings,
        bronze_glob=f"{fixture_bronze.as_posix()}/*.parquet",
        run_date="2026-12-09",
    )
    assert (settings.state_next_dir / "job_history.parquet").exists()
    assert (settings.state_next_dir / "job_descriptions.parquet").exists()
