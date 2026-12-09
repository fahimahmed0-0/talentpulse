"""Unit tests for Phase 2 ATS/board sources, FX enrichment, registry health, and guardrail."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import httpx
import pytest

from config.settings import Settings
from pipeline.ingestion.ats_clients import (
    BoardStatus,
    CompanyEntry,
    normalize_recruitee_jobs,
    normalize_smartrecruiters_jobs,
    normalize_workable_jobs,
)
from pipeline.ingestion.board_clients import (
    ATTRIBUTION_REQUIRED,
    fetch_adzuna,
    normalize_adzuna_jobs,
    normalize_arbeitnow_jobs,
    normalize_himalayas_jobs,
    normalize_hn_hiring_items,
    normalize_remotive_jobs,
    parse_hn_hiring_comment,
)
from pipeline.ingestion.check_registry import summarize_board_health
from pipeline.ingestion.enrichment_clients import fetch_fx_rates
from pipeline.run_all import check_trailing_volume_guardrail, write_updated_daily_totals

ATS_FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "ats"
BOARD_FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "boards"


def test_smartrecruiters_workable_recruitee_mapping() -> None:
    """All 3 Phase 2 ATS normalizers map real fixtures into the Bronze schema."""
    ts = "2026-12-09T00:00:00+00:00"

    sr_fx = json.loads((ATS_FIXTURES / "smartrecruiters_sample.json").read_text("utf-8"))
    sr_recs = normalize_smartrecruiters_jobs(
        sr_fx["list"]["content"],
        sr_fx["detail"],
        CompanyEntry("Canva", "smartrecruiters", "Canva", "canva.com", "Global"),
        ts,
    )
    assert len(sr_recs) == len(sr_fx["list"]["content"])
    assert sr_recs[0]["source"] == "smartrecruiters"
    assert sr_recs[0]["description_html"]

    wk_fx = json.loads((ATS_FIXTURES / "workable_sample.json").read_text("utf-8"))
    wk_recs = normalize_workable_jobs(
        wk_fx["list"],
        wk_fx["detail"],
        CompanyEntry("Epignosis", "workable", "epignosis", "epignosishq.com", "Global"),
        ts,
    )
    assert len(wk_recs) == len(wk_fx["list"]["jobs"])
    assert wk_recs[0]["source"] == "workable"
    assert wk_recs[0]["apply_url"]

    rc_fx = json.loads((ATS_FIXTURES / "recruitee_sample.json").read_text("utf-8"))
    rc_recs = normalize_recruitee_jobs(
        rc_fx,
        CompanyEntry("Channable", "recruitee", "channable", "channable.com", "Global"),
        ts,
    )
    assert len(rc_recs) == len(rc_fx["offers"])
    assert rc_recs[0]["source"] == "recruitee"
    assert rc_recs[0]["apply_url"]


def test_himalayas_remotive_and_adzuna_mapping() -> None:
    """Board normalizers preserve attribution links, currency, and prediction flags."""
    ts = "2026-12-09T00:00:00+00:00"

    him_fx = json.loads((BOARD_FIXTURES / "himalayas_sample.json").read_text("utf-8"))
    him_recs = normalize_himalayas_jobs(him_fx, ts)
    assert len(him_recs) == len(him_fx["jobs"])
    assert him_recs[0]["source"] == "himalayas"
    assert him_recs[0]["remote_flag"] is True
    assert him_recs[0]["apply_url"].startswith("https://")

    rem_fx = json.loads((BOARD_FIXTURES / "remotive_sample.json").read_text("utf-8"))
    rem_recs = normalize_remotive_jobs(rem_fx, ts)
    assert len(rem_recs) == len(rem_fx["jobs"])
    assert rem_recs[0]["source"] == "remotive"
    assert "remotive.com" in rem_recs[0]["apply_url"]

    adzuna_payload = {
        "results": [
            {
                "id": "991",
                "title": "Senior Python Engineer",
                "company": {"display_name": "FinTech India"},
                "location": {"display_name": "Bengaluru, Karnataka"},
                "description": "Build APIs.",
                "salary_min": 2000000,
                "salary_max": 3000000,
                "salary_is_predicted": "0",
                "created": "2026-12-08T10:00:00Z",
                "redirect_url": "https://www.adzuna.in/land/ad/991",
            },
            {
                "id": "992",
                "title": "Data Engineer",
                "company": {"display_name": "CloudCo"},
                "location": {"display_name": "Mumbai"},
                "description": "ETL jobs.",
                "salary_min": 1200000,
                "salary_max": 1500000,
                "salary_is_predicted": "1",
                "created": "2026-12-08T10:00:00Z",
                "redirect_url": "https://www.adzuna.in/land/ad/992",
            },
        ]
    }
    adz_recs = normalize_adzuna_jobs(adzuna_payload, "in", ts)
    assert len(adz_recs) == 2
    assert json.loads(adz_recs[0]["salary_raw"])["salary_is_predicted"] is False
    assert json.loads(adz_recs[1]["salary_raw"])["salary_is_predicted"] is True


def test_adzuna_skips_when_keys_missing(tmp_path: Path) -> None:
    """fetch_adzuna skips gracefully without making HTTP calls when keys are unset."""
    settings = Settings(DATA_DIR=tmp_path / "data", _env_file=tmp_path / "none.env")
    records, skipped = asyncio.run(fetch_adzuna(settings))
    assert records == []
    assert skipped is True


def test_check_registry_summarizes_dead_and_zero_tokens() -> None:
    """Registry health flags 404 and 0-job ATS boards separately."""
    statuses = [
        BoardStatus("Stripe", "greenhouse", "stripe", "ok", 500, 200),
        BoardStatus("DeadCo", "lever", "deadco", "not_found", 0, 404, "404"),
        BoardStatus("EmptyCo", "ashby", "emptyco", "zero_jobs", 0, 200),
    ]
    health = summarize_board_health(statuses)
    assert health["total_boards"] == 3
    assert health["ok_boards"] == 1
    assert health["dead_tokens"] == [{"name": "DeadCo", "ats": "lever", "token": "deadco"}]
    assert health["zero_job_tokens"] == [{"name": "EmptyCo", "ats": "ashby", "token": "emptyco"}]


def test_frankfurter_fx_live_and_fallback(tmp_path: Path) -> None:
    """fetch_fx_rates parses Frankfurter JSON and falls back cleanly on network errors."""
    live_client = httpx.Client(
        transport=httpx.MockTransport(
            lambda r: httpx.Response(
                200,
                json={"base": "USD", "date": "2026-12-09", "rates": {"INR": 85.1, "EUR": 0.94}},
            )
        )
    )
    out = tmp_path / "fx.json"
    res = fetch_fx_rates(client=live_client, output_path=out)
    assert res["source"] == "frankfurter"
    assert res["rates"]["INR"] == 85.1
    assert out.exists()

    err_client = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(503)))
    fallback = fetch_fx_rates(client=err_client)
    assert fallback["source"] == "fallback"
    assert fallback["rates"]["INR"] > 50.0


def test_trailing_volume_guardrail(tmp_path: Path) -> None:
    """Pipeline rejects runs below 50% of trailing 7-day median volume."""
    prev_path = tmp_path / "prev_totals.parquet"
    next_path = tmp_path / "next_totals.parquet"

    from pipeline.ingestion.state_store import ensure_prev_schemas

    prev_dir = tmp_path / "prev"
    ensure_prev_schemas(prev_dir)
    prev_path = prev_dir / "daily_totals.parquet"

    for day, count in [("2026-12-06", 1000), ("2026-12-07", 1100), ("2026-12-08", 1200)]:
        write_updated_daily_totals(
            prev_totals_path=prev_path,
            next_totals_path=next_path,
            run_date=day,
            total_bronze_rows=count,
            total_open_jobs=count // 2,
        )
        prev_path.write_bytes(next_path.read_bytes())

    # 600 >= 0.5 * 1100 -> allowed
    check_trailing_volume_guardrail(prev_path, "2026-12-09", 600)

    # 400 < 0.5 * 1100 -> fails
    with pytest.raises(RuntimeError, match="guardrail"):
        check_trailing_volume_guardrail(prev_path, "2026-12-09", 400)


def test_arbeitnow_and_hn_algolia_mapping() -> None:
    """Phase 7.2 Arbeitnow EU and HN Who-is-Hiring Algolia parsers map cleanly into Bronze."""
    ts = "2026-12-09T00:00:00+00:00"
    assert {"arbeitnow", "hn_hiring"} <= set(ATTRIBUTION_REQUIRED)

    arbeitnow_payload = {
        "data": [
            {
                "slug": "senior-backend-go-berlin-123",
                "company_name": "EuroCloud GmbH",
                "title": "Senior Backend Engineer (Go)",
                "location": "Berlin, Germany",
                "remote": False,
                "tags": ["Go", "Kubernetes", "PostgreSQL"],
                "description": "<p>Build distributed European cloud APIs.</p>",
                "created_at": 1733700000,
                "url": "https://www.arbeitnow.com/jobs/companies/eurocloud/senior-backend-go-berlin-123",
            }
        ],
        "links": {"next": None},
    }
    ab_recs = normalize_arbeitnow_jobs(arbeitnow_payload, ts)
    assert len(ab_recs) == 1
    assert ab_recs[0]["source"] == "arbeitnow"
    assert ab_recs[0]["region_hint"] == "Global"
    assert ab_recs[0]["remote_flag"] is False
    assert "Kubernetes" in ab_recs[0]["description_html"]
    assert ab_recs[0]["source_posted_at"].startswith("2024-")

    hn_payload = {
        "children": [
            {
                "id": 42001001,
                "created_at_i": 1765000000,
                "text": (
                    "Vectra Systems | Senior ML Engineer | Remote (EU/US) | $180k - $230k"
                    "<p>Building production PyTorch inference pipelines and FastAPI services.</p>"
                ),
            },
            {
                "id": 42001002,
                "created_at_i": 1765000100,
                "text": "<p>Nice post!</p>",
            },
            {
                "id": 42001003,
                "created_at_i": 1765000200,
                "text": (
                    "HyperScale India is hiring a Staff Data Engineer in Bengaluru"
                    "<p>Own dbt, DuckDB, and Apache Kafka streaming infrastructure cleanly.</p>"
                ),
            },
        ]
    }
    assert parse_hn_hiring_comment("<p>[dead]</p>") is None
    hn_recs = normalize_hn_hiring_items(hn_payload, ts)
    assert len(hn_recs) == 2
    assert hn_recs[0]["source"] == "hn_hiring"
    assert hn_recs[0]["company_raw"] == "Vectra Systems"
    assert hn_recs[0]["title_raw"] == "Senior ML Engineer"
    assert hn_recs[0]["remote_flag"] is True
    assert json.loads(hn_recs[0]["salary_raw"])["text"] == "$180k - $230k"
    assert hn_recs[0]["apply_url"] == "https://news.ycombinator.com/item?id=42001001"
    assert hn_recs[1]["region_hint"] == "India"
