"""Unit tests verifying dbt stg_jobs normalization, cross-source dedupe, and reposts."""

from __future__ import annotations

import json
from pathlib import Path

import duckdb
import pyarrow as pa
import pyarrow.parquet as pq

from config.settings import Settings
from pipeline.ingestion.ats_clients import compute_content_hash
from pipeline.ingestion.state_store import pull_state, push_state
from pipeline.run_all import run_dbt_build


def _bronze_row(
    *,
    source: str,
    job_id: str,
    company: str,
    domain: str,
    region_hint: str,
    title: str,
    location: str,
    remote_flag: bool | None = None,
    desc: str = "<p>Build scalable backend systems.</p>",
    salary_raw: str | None = None,
    posted_at: str = "2026-12-08T10:00:00+00:00",
) -> dict[str, object]:
    return {
        "source": source,
        "source_job_id": job_id,
        "company_raw": company,
        "company_domain": domain,
        "region_hint": region_hint,
        "title_raw": title,
        "location_raw": location,
        "remote_flag": remote_flag,
        "description_html": desc,
        "salary_raw": salary_raw,
        "source_posted_at": posted_at,
        "apply_url": f"https://example.com/{source}/{job_id}",
        "ingested_at": "2026-12-09T07:00:00+00:00",
        "content_hash": compute_content_hash(title, location, desc, salary_raw),
    }


def test_normalization_50_real_titles_and_locations(tmp_path: Path) -> None:
    """Verify role_family, seniority, location aliases, work_mode, and remote_eligible_india."""
    cases = [
        # (title, location, remote_flag, hint, exp_role, exp_sen,
        #  exp_city, exp_country, exp_mode, exp_india_remote)
        (
            "Senior Software Engineer",
            "Bangalore, Karnataka",
            None,
            "India",
            "SWE / Full-Stack",
            "Senior",
            "Bengaluru",
            "India",
            "onsite",
            "false",
        ),
        (
            "Staff Software Engineer",
            "Remote (US)",
            True,
            "Global",
            "SWE / Full-Stack",
            "Staff+",
            None,
            "United States",
            "remote",
            "false",
        ),
        (
            "Machine Learning Engineer",
            "Remote - US only",
            True,
            "Global",
            "AI / ML",
            "unknown",
            None,
            "United States",
            "remote",
            "false",
        ),
        (
            "Data Engineer",
            "Remote (APAC)",
            True,
            "Global",
            "Data / Cloud",
            "unknown",
            None,
            None,
            "remote",
            "true",
        ),
        (
            "Frontend Engineer",
            "Remote, Global",
            True,
            "Global",
            "SWE / Full-Stack",
            "unknown",
            None,
            "Global",
            "remote",
            "true",
        ),
        (
            "SDE-2 Backend",
            "Gurgaon, Haryana",
            None,
            "India",
            "SWE / Full-Stack",
            "Mid / SDE-2",
            "Gurugram",
            "India",
            "onsite",
            "false",
        ),
        (
            "Software Engineering Intern",
            "Hyderabad, Telangana",
            None,
            "India",
            "SWE / Full-Stack",
            "Intern",
            "Hyderabad",
            "India",
            "onsite",
            "false",
        ),
        (
            "Engineering Manager, Core Platform",
            "Bengaluru | Hybrid",
            None,
            "India",
            "Data / Cloud",
            "Lead/Manager",
            "Bengaluru",
            "India",
            "hybrid",
            "false",
        ),
        (
            "Principal Applied Scientist",
            "Seattle, WA",
            None,
            "Global",
            "AI / ML",
            "Staff+",
            "Seattle",
            "United States",
            "onsite",
            "false",
        ),
        (
            "Junior Data Analyst",
            "Remote - India",
            True,
            "India",
            "Data / Cloud",
            "Junior / SDE-1",
            None,
            "India",
            "remote",
            "true",
        ),
        (
            "Senior Site Reliability Engineer",
            "London, UK",
            None,
            "Global",
            "Data / Cloud",
            "Senior",
            "London",
            "United Kingdom",
            "onsite",
            "false",
        ),
        (
            "Full Stack Developer",
            "Remote, AMER",
            True,
            "Global",
            "SWE / Full-Stack",
            "unknown",
            None,
            "United States",
            "remote",
            "false",
        ),
        (
            "LLM Research Scientist",
            "San Francisco, CA",
            None,
            "Global",
            "AI / ML",
            "unknown",
            "San Francisco",
            "United States",
            "onsite",
            "false",
        ),
        (
            "Analytics Engineer",
            "Remote, EMEA",
            True,
            "Global",
            "Data / Cloud",
            "unknown",
            None,
            "Europe",
            "remote",
            "false",
        ),
        (
            "Backend Engineer II",
            "Pune, India",
            None,
            "India",
            "SWE / Full-Stack",
            "Mid / SDE-2",
            "Pune",
            "India",
            "onsite",
            "false",
        ),
        (
            "Cloud Infrastructure Engineer",
            "New York, NY | Hybrid",
            None,
            "Global",
            "Data / Cloud",
            "unknown",
            "New York",
            "United States",
            "hybrid",
            "false",
        ),
        (
            "Graduate Software Engineer",
            "Dublin, Ireland",
            None,
            "Global",
            "SWE / Full-Stack",
            "Junior / SDE-1",
            "Dublin",
            "Ireland",
            "onsite",
            "false",
        ),
        (
            "Tech Lead - Distributed Systems",
            "Mumbai, India",
            None,
            "India",
            "SWE / Full-Stack",
            "Lead/Manager",
            "Mumbai",
            "India",
            "onsite",
            "false",
        ),
        (
            "MLOps Engineer",
            "Remote - Worldwide",
            True,
            "Global",
            "Data / Cloud",
            "unknown",
            None,
            "Global",
            "remote",
            "true",
        ),
        (
            "Senior Android Developer",
            "Noida, Uttar Pradesh",
            None,
            "India",
            "SWE / Full-Stack",
            "Senior",
            "Delhi NCR",
            "India",
            "onsite",
            "false",
        ),
        (
            "Associate Data Scientist",
            "Chennai, Tamil Nadu",
            None,
            "India",
            "AI / ML",
            "Junior / SDE-1",
            "Chennai",
            "India",
            "onsite",
            "false",
        ),
        (
            "Senior DevOps Engineer",
            "Berlin, Germany",
            None,
            "Global",
            "Data / Cloud",
            "Senior",
            "Berlin",
            "Germany",
            "onsite",
            "false",
        ),
        (
            "Head of AI Engineering",
            "Remote, Anywhere",
            True,
            "Global",
            "AI / ML",
            "Lead/Manager",
            None,
            "Global",
            "remote",
            "true",
        ),
        (
            "iOS Software Engineer",
            "Toronto, Ontario",
            None,
            "Global",
            "SWE / Full-Stack",
            "unknown",
            "Toronto",
            "Canada",
            "onsite",
            "false",
        ),
        (
            "Sr. Backend Python Developer",
            "Remote (Canada)",
            True,
            "Global",
            "SWE / Full-Stack",
            "Senior",
            None,
            "Canada",
            "remote",
            "false",
        ),
        (
            "Staff Data Platform Engineer",
            "Amsterdam, Netherlands",
            None,
            "Global",
            "Data / Cloud",
            "Staff+",
            "Amsterdam",
            "Netherlands",
            "onsite",
            "false",
        ),
        (
            "Senior QA Automation Engineer",
            "Kolkata, India",
            None,
            "India",
            "SWE / Full-Stack",
            "Senior",
            "Kolkata",
            "India",
            "onsite",
            "false",
        ),
        (
            "Computer Vision Engineer",
            "Tokyo, Japan",
            None,
            "Global",
            "AI / ML",
            "unknown",
            "Tokyo",
            "Japan",
            "onsite",
            "false",
        ),
        (
            "SDE-1 Frontend",
            "New Delhi, India",
            None,
            "India",
            "SWE / Full-Stack",
            "Junior / SDE-1",
            "Delhi NCR",
            "India",
            "onsite",
            "false",
        ),
        (
            "Forward Deployed Engineer",
            "Austin, TX",
            None,
            "Global",
            "SWE / Full-Stack",
            "unknown",
            "Austin",
            "United States",
            "onsite",
            "false",
        ),
        (
            "Deep Learning Research Engineer",
            "Paris, France",
            None,
            "Global",
            "AI / ML",
            "unknown",
            "Paris",
            "France",
            "onsite",
            "false",
        ),
        (
            "Security Engineer",
            "Singapore",
            None,
            "Global",
            "SWE / Full-Stack",
            "unknown",
            "Singapore",
            "Singapore",
            "onsite",
            "false",
        ),
        (
            "Director of Engineering",
            "Bengaluru, India",
            None,
            "India",
            "SWE / Full-Stack",
            "Lead/Manager",
            "Bengaluru",
            "India",
            "onsite",
            "false",
        ),
        (
            "Senior Kubernetes Engineer",
            "Remote",
            True,
            "Global",
            "Data / Cloud",
            "Senior",
            None,
            None,
            "remote",
            "unknown",
        ),
        (
            "Entry Level Software Developer",
            "Ahmedabad, Gujarat",
            None,
            "India",
            "SWE / Full-Stack",
            "Junior / SDE-1",
            "Ahmedabad",
            "India",
            "onsite",
            "false",
        ),
        (
            "AI Product Engineer",
            "Boston, MA",
            None,
            "Global",
            "AI / ML",
            "unknown",
            "Boston",
            "United States",
            "onsite",
            "false",
        ),
        (
            "BI Engineer",
            "Chicago, IL",
            None,
            "Global",
            "Data / Cloud",
            "unknown",
            "Chicago",
            "United States",
            "onsite",
            "false",
        ),
        (
            "Solutions Engineer",
            "Sydney, Australia",
            None,
            "Global",
            "SWE / Full-Stack",
            "unknown",
            "Sydney",
            "Australia",
            "onsite",
            "false",
        ),
        (
            "Rust Systems Engineer",
            "Zurich, Switzerland",
            None,
            "Global",
            "SWE / Full-Stack",
            "unknown",
            "Zurich",
            "Switzerland",
            "onsite",
            "false",
        ),
        (
            "Senior Golang Engineer",
            "Munich, Germany",
            None,
            "Global",
            "SWE / Full-Stack",
            "Senior",
            "Munich",
            "Germany",
            "onsite",
            "false",
        ),
        (
            "Data Scientist",
            "Melbourne, Australia",
            None,
            "Global",
            "AI / ML",
            "unknown",
            "Melbourne",
            "Australia",
            "onsite",
            "false",
        ),
        (
            "NLP Engineer",
            "Stockholm, Sweden",
            None,
            "Global",
            "AI / ML",
            "unknown",
            "Stockholm",
            "Sweden",
            "onsite",
            "false",
        ),
        (
            "SDET II",
            "Bangalore, India",
            None,
            "India",
            "SWE / Full-Stack",
            "Mid / SDE-2",
            "Bengaluru",
            "India",
            "onsite",
            "false",
        ),
        (
            "Lead ML Engineer",
            "Palo Alto, CA",
            None,
            "Global",
            "AI / ML",
            "Lead/Manager",
            "Palo Alto",
            "United States",
            "onsite",
            "false",
        ),
        (
            "React Native Developer",
            "Dubai, UAE",
            None,
            "Global",
            "SWE / Full-Stack",
            "unknown",
            "Dubai",
            "UAE",
            "onsite",
            "false",
        ),
        (
            "Database Reliability Engineer",
            "Los Angeles, CA",
            None,
            "Global",
            "Data / Cloud",
            "unknown",
            "Los Angeles",
            "United States",
            "onsite",
            "false",
        ),
        (
            "Generative AI Engineer",
            "Remote - India / APAC",
            True,
            "India",
            "AI / ML",
            "unknown",
            None,
            "India",
            "remote",
            "true",
        ),
        (
            "SDE-3 Full Stack",
            "Bengaluru, India",
            None,
            "India",
            "SWE / Full-Stack",
            "Senior",
            "Bengaluru",
            "India",
            "onsite",
            "false",
        ),
        (
            "Apprentice Software Engineer",
            "Mountain View, CA",
            None,
            "Global",
            "SWE / Full-Stack",
            "Intern",
            "Mountain View",
            "United States",
            "onsite",
            "false",
        ),
        (
            "Platform Engineer",
            "Remote - Asia",
            True,
            "Global",
            "Data / Cloud",
            "unknown",
            None,
            None,
            "remote",
            "true",
        ),
    ]
    assert len(cases) == 50

    rows = [
        _bronze_row(
            source="greenhouse",
            job_id=f"case-{idx}",
            company="TestCo",
            domain="testco.example",
            region_hint=hint,
            title=title,
            location=loc,
            remote_flag=rflag,
            desc="<p>Compensation $140k - $160k</p>" if idx == 0 else "<p>Build software.</p>",
        )
        for idx, (title, loc, rflag, hint, *_rest) in enumerate(cases)
    ]

    bronze_dir = tmp_path / "bronze"
    bronze_dir.mkdir()
    pq.write_table(pa.Table.from_pylist(rows), bronze_dir / "cases.parquet")

    registry = tmp_path / "registry.json"
    registry.write_text(json.dumps([]), encoding="utf-8")

    settings = Settings(DATA_DIR=tmp_path / "data", _env_file=tmp_path / "none.env")
    pull_state(settings=settings)
    run_dbt_build(
        settings=settings,
        bronze_glob=f"{bronze_dir.as_posix()}/*.parquet",
        run_date="2026-12-09",
        registry_path=registry,
    )

    con = duckdb.connect(str(settings.duckdb_path), read_only=True)
    try:
        actual_rows = {
            r[0]: r[1:]
            for r in con.execute(
                """
                SELECT source_job_id, role_family, seniority, city, country,
                       work_mode, remote_eligible_india
                FROM stg_jobs
                """
            ).fetchall()
        }
    finally:
        con.close()

    assert len(actual_rows) == 50
    for idx, (
        _title,
        _loc,
        _rflag,
        _hint,
        e_role,
        e_sen,
        e_city,
        e_country,
        e_mode,
        e_india,
    ) in enumerate(cases):
        got = actual_rows[f"case-{idx}"]
        assert got == (e_role, e_sen, e_city, e_country, e_mode, e_india), (
            f"Mismatch case-{idx}: {got}"
        )


def test_cross_source_dedupe_and_repost_detection(tmp_path: Path) -> None:
    """ATS wins over board duplicate; closing & reopening within 60d increments repost_count."""
    registry = tmp_path / "registry.json"
    registry.write_text(
        json.dumps(
            [
                {
                    "name": "Acme",
                    "ats": "greenhouse",
                    "token": "acme",
                    "company_domain": "acme.com",
                    "region": "Global",
                }
            ]
        ),
        encoding="utf-8",
    )
    settings = Settings(DATA_DIR=tmp_path / "data", _env_file=tmp_path / "none.env")
    bronze_dir = tmp_path / "bronze"
    bronze_dir.mkdir()

    # Day 1: identical job on Greenhouse AND Remotive -> ATS wins in int_deduped_jobs
    day1_rows = [
        _bronze_row(
            source="greenhouse",
            job_id="gh-1",
            company="Acme",
            domain="acme.com",
            region_hint="Global",
            title="Senior Backend Engineer",
            location="Remote - Worldwide",
            remote_flag=True,
        ),
        _bronze_row(
            source="remotive",
            job_id="rem-999",
            company="Acme",
            domain="",
            region_hint="Global",
            title="Senior Backend Engineer",
            location="Remote - Worldwide",
            remote_flag=True,
        ),
    ]
    pq.write_table(pa.Table.from_pylist(day1_rows), bronze_dir / "day.parquet")
    pull_state(settings=settings)
    run_dbt_build(
        settings=settings,
        bronze_glob=f"{bronze_dir.as_posix()}/*.parquet",
        run_date="2026-12-01",
        registry_path=registry,
    )
    push_state(settings=settings)

    con = duckdb.connect(str(settings.duckdb_path), read_only=True)
    deduped_d1 = con.execute("SELECT source, source_job_id FROM int_deduped_jobs").fetchall()
    con.close()
    assert deduped_d1 == [("greenhouse", "gh-1")]

    # Day 2: gh-1 closes (only an unrelated role ingested)
    day2_rows = [
        _bronze_row(
            source="greenhouse",
            job_id="gh-other",
            company="Acme",
            domain="acme.com",
            region_hint="Global",
            title="Data Engineer",
            location="Remote - Worldwide",
            remote_flag=True,
        )
    ]
    pq.write_table(pa.Table.from_pylist(day2_rows), bronze_dir / "day.parquet")
    pull_state(settings=settings)
    run_dbt_build(
        settings=settings,
        bronze_glob=f"{bronze_dir.as_posix()}/*.parquet",
        run_date="2026-12-02",
        registry_path=registry,
    )
    push_state(settings=settings)

    # Day 10: new ID gh-2 opens with same cross_source_key within 60d -> repost_count >= 1
    day10_rows = [
        _bronze_row(
            source="greenhouse",
            job_id="gh-2",
            company="Acme",
            domain="acme.com",
            region_hint="Global",
            title="Senior Backend Engineer",
            location="Remote - Worldwide",
            remote_flag=True,
            posted_at="2026-12-10T08:00:00+00:00",
        )
    ]
    pq.write_table(pa.Table.from_pylist(day10_rows), bronze_dir / "day.parquet")
    pull_state(settings=settings)
    run_dbt_build(
        settings=settings,
        bronze_glob=f"{bronze_dir.as_posix()}/*.parquet",
        run_date="2026-12-10",
        registry_path=registry,
    )

    con = duckdb.connect(str(settings.duckdb_path), read_only=True)
    repost_row = con.execute(
        "SELECT repost_count FROM int_job_history WHERE source_job_id = 'gh-2'"
    ).fetchone()
    con.close()
    assert repost_row is not None
    assert repost_row[0] >= 1


def test_multicountry_location_precedence_preserves_india_remote_flag(tmp_path: Path) -> None:
    """Multi-country US|India roles classify as Global while keeping remote_eligible_india."""
    registry = tmp_path / "reg.json"
    registry.write_text("[]", encoding="utf-8")
    bronze_dir = tmp_path / "bronze"
    bronze_dir.mkdir()

    rows = [
        _bronze_row(
            source="ashby",
            job_id="ch-1",
            company="ClickHouse",
            domain="clickhouse.com",
            region_hint="Global",
            title="Senior Software Engineer",
            location="United States | Canada | United Kingdom | India",
            remote_flag=True,
        ),
        _bronze_row(
            source="greenhouse",
            job_id="gl-1",
            company="GitLab",
            domain="gitlab.com",
            region_hint="Global",
            title="Engineering Manager",
            location="Bangalore, India; Remote, United States",
            remote_flag=True,
        ),
    ]
    pq.write_table(pa.Table.from_pylist(rows), bronze_dir / "jobs.parquet")
    settings = Settings(DATA_DIR=tmp_path / "data", _env_file=tmp_path / "none.env")
    pull_state(settings=settings)
    run_dbt_build(
        settings=settings,
        bronze_glob=f"{bronze_dir.as_posix()}/*.parquet",
        run_date="2026-12-09",
        registry_path=registry,
    )
    con = duckdb.connect(str(settings.duckdb_path), read_only=True)
    got = dict(
        con.execute(
            "SELECT source_job_id, region || '|' || remote_eligible_india "
            "FROM int_deduped_jobs"
        ).fetchall()
    )
    con.close()
    assert got["ch-1"] == "Global|true"
    assert got["gl-1"] == "India|true"
