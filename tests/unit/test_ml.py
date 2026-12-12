"""Unit and contract tests for Phase 3 ML modules, skill extraction, graph, and embeddings."""

from __future__ import annotations

import json
import math
from pathlib import Path

import httpx
import numpy as np
import pandas as pd
import pyarrow.parquet as pq
import pytest

from config.settings import Settings
from pipeline.ml.embedder import EMBEDDING_DIM, sync_embeddings_incremental
from pipeline.ml.ghost_scorer import compute_company_velocity, score_job_staleness
from pipeline.ml.hype_vs_hiring import (
    SkillEcosystemSpec,
    build_hype_vs_hiring_payload,
)
from pipeline.ml.salary_model import predict_salary_whatif, train_and_evaluate_salary_model
from pipeline.ml.skill_extractor import get_skill_extractor
from pipeline.ml.skill_graph import build_skill_graph_payload


class _FakeEmbedder:
    """Deterministic lightweight 384-dim embedder for offline unit tests."""

    def __init__(self) -> None:
        self.calls: list[list[str]] = []

    def embed(self, documents: list[str], batch_size: int = 32):
        self.calls.append(list(documents))
        for doc in documents:
            vec = np.zeros(EMBEDDING_DIM, dtype=np.float32)
            for idx, ch in enumerate(doc[:64]):
                vec[(ord(ch) + idx) % EMBEDDING_DIM] += 1.0
            norm = float(np.linalg.norm(vec)) or 1.0
            yield (vec / norm).astype(np.float32)


def test_skill_extractor_context_rules_and_false_positive_guards() -> None:
    """Verify word/symbol boundaries and context rules for ambiguous tech aliases."""
    extractor = get_skill_extractor()

    positive = extractor.extract(
        "Senior Systems & AI Engineer",
        (
            "Build embedded C / C++ firmware and Golang microservices with .NET Core APIs, "
            "Rust with Cargo, Git workflows on GitHub, PySpark on Apache Spark, R / Python "
            "statistical modeling, SAS analytics, and Retrieval-Augmented Generation for LLMs. "
            "Also requires SQL. Experience with Go. Strong Docker."
        ),
    )
    found = {skill for skill, _ in positive}
    assert {
        "C",
        "C++",
        "Go",
        ".NET",
        "Rust",
        "Git",
        "Apache Spark",
        "R",
        "SAS",
        "RAG",
        "LLMs",
        "SQL",
        "Docker",
    } <= found

    # Negative false-positive traps in non-technical prose
    negative = extractor.extract(
        "Operations Coordinator",
        (
            "Take Vitamin C for go-to-market spark and go beyond synergy! "
            "Clean rust from equipment, wear a rag, use R&D budgets, Ctrl+R shortcuts, "
            "SaaS sales pipeline, digital transformation, and fishing net supply."
        ),
    )
    neg_found = {skill for skill, _ in negative}
    for blocked in ("C", "R", "Go", "Apache Spark", ".NET", "Rust", "Git", "RAG", "SAS", "C++"):
        assert blocked not in neg_found, f"False positive matched for {blocked}: {neg_found}"


def test_ghost_scorer_bounds_and_company_velocity() -> None:
    """Verify 0-100 staleness scoring, evidence tags, and company velocity aggregation."""
    fresh = score_job_staleness(
        days_open=3,
        repost_count=0,
        edit_count=0,
        has_salary=True,
        skill_count=6,
        description_text=" ".join(["microservice"] * 120),
    )
    stale = score_job_staleness(
        days_open=75,
        repost_count=2,
        edit_count=4,
        has_salary=False,
        skill_count=0,
        description_text="Fast-paced environment.",
    )
    assert 0 <= fresh["staleness_score"] < 20
    assert fresh["staleness_band"] == "fresh"
    assert stale["staleness_score"] >= 80
    assert stale["staleness_band"] == "stale"
    assert "no_salary_disclosed" in stale["reasons"]
    assert "reposted_2x" in stale["reasons"]

    df_jobs = pd.DataFrame(
        [
            {
                "source": "greenhouse",
                "source_job_id": "1",
                "company_raw": "AcmeTech",
                "company_domain": "acmetech.io",
                "region": "Global",
                "days_open": 4,
                "repost_count": 0,
                "edit_count": 0,
                "has_salary": True,
                "skill_count": 5,
                "description_text": " ".join(["python"] * 100),
            },
            {
                "source": "greenhouse",
                "source_job_id": "2",
                "company_raw": "AcmeTech",
                "company_domain": "acmetech.io",
                "region": "India",
                "days_open": 65,
                "repost_count": 2,
                "edit_count": 3,
                "has_salary": False,
                "skill_count": 1,
                "description_text": "Short role description.",
            },
        ]
    )
    payload, score_map = compute_company_velocity(
        df_jobs, history_start_date="2026-12-01", history_days=8
    )
    assert payload["summary"]["total_open_roles"] == 2
    assert payload["region_summaries"]["India"]["total_open_roles"] == 1
    assert payload["region_summaries"]["Global"]["total_open_roles"] == 1
    assert payload["history_days"] == 8
    assert score_map[("greenhouse", "1")] < score_map[("greenhouse", "2")]
    company = payload["companies"][0]
    assert company["open_roles"] == 2
    assert company["by_region"]["India"]["open_roles"] == 1
    assert company["by_region"]["Global"]["open_roles"] == 1
    assert company["repost_rate"] == 0.5
    assert company["pct_missing_salary"] == 50.0


def test_skill_graph_npmi_louvain_and_node_cap() -> None:
    """Verify co-occurrence filtering, NPMI bounds, Louvain clusters, and <=300 cap."""
    rows = []
    # Cluster A: Python + PyTorch + FastAPI across 8 jobs
    for i in range(8):
        for sk, cat in [
            ("Python", "Languages"),
            ("PyTorch", "AI / ML & LLM"),
            ("FastAPI", "Backend & APIs"),
        ]:
            rows.append(
                {
                    "source": "ashby",
                    "source_job_id": f"ai-{i}",
                    "canonical_skill": sk,
                    "skill_category": cat,
                }
            )
    # Cluster B: TypeScript + React + Next.js across 8 jobs
    for i in range(8):
        for sk, cat in [
            ("TypeScript", "Languages"),
            ("React", "Frontend & Mobile"),
            ("Next.js", "Frontend & Mobile"),
        ]:
            rows.append(
                {
                    "source": "lever",
                    "source_job_id": f"fe-{i}",
                    "canonical_skill": sk,
                    "skill_category": cat,
                }
            )
    # Rare co-occurrence (below min_co_occurrence=5)
    rows.append(
        {
            "source": "lever",
            "source_job_id": "rare-1",
            "canonical_skill": "Haskell",
            "skill_category": "Languages",
        }
    )
    rows.append(
        {
            "source": "lever",
            "source_job_id": "rare-1",
            "canonical_skill": "Python",
            "skill_category": "Languages",
        }
    )

    payload = build_skill_graph_payload(
        pd.DataFrame(rows), min_co_occurrence=5, max_nodes=300, seed=42
    )
    assert payload["node_count"] == 6
    assert payload["node_count"] <= 300
    assert payload["community_count"] >= 2
    node_ids = {n["id"] for n in payload["nodes"]}
    assert "Haskell" not in node_ids
    for link in payload["links"]:
        assert link["co_count"] >= 5
        assert 0.0 < link["npmi"] <= 1.0


def test_salary_model_groupkfold_schema_and_whatif() -> None:
    """Verify Ridge vs LightGBM GroupKFold schema, both metrics present, and what-if predictions."""
    rng = np.random.default_rng(42)
    companies = [f"company{i}.dev" for i in range(12)]
    jobs = []
    skills = []
    for idx in range(120):
        comp = companies[idx % len(companies)]
        is_ml = idx % 2 == 0
        seniority = "Senior" if idx % 3 == 0 else "Mid / SDE-2"
        base = 175000.0 if is_ml else 140000.0
        if seniority == "Senior":
            base *= 1.25
        salary = float(base * math.exp(rng.normal(0.0, 0.08)))
        jid = f"job-{idx}"
        jobs.append(
            {
                "source": "greenhouse",
                "source_job_id": jid,
                "company_raw": comp,
                "company_domain": comp,
                "role_family": "AI / ML" if is_ml else "SWE / Full-Stack",
                "seniority": seniority,
                "region": "Global",
                "work_mode": "remote" if idx % 4 == 0 else "onsite",
                "salary_mid_usd": salary,
            }
        )
        skill_list = (
            [("Python", "Languages"), ("PyTorch", "AI / ML & LLM")]
            if is_ml
            else [("TypeScript", "Languages"), ("React", "Frontend & Mobile")]
        )
        for sk, cat in skill_list:
            skills.append(
                {
                    "source": "greenhouse",
                    "source_job_id": jid,
                    "canonical_skill": sk,
                    "skill_category": cat,
                }
            )

    payload, bundle = train_and_evaluate_salary_model(
        pd.DataFrame(jobs),
        pd.DataFrame(skills),
        min_skill_count=5,
        min_segment_n=10,
        n_splits=4,
    )
    assert payload["chosen_model"] in {"ridge", "lightgbm"}
    assert "GroupKFold" in payload["cv_strategy"]
    for model_name in ("ridge", "lightgbm"):
        metrics = payload["models"][model_name]
        for key in ("rmse_log", "mae_log", "r2_log", "rmse_usd", "mae_usd"):
            assert key in metrics
            assert isinstance(metrics[key], float)
    assert payload["skill_associations"]
    assert all("ridge_association_pct" in s for s in payload["skill_associations"])

    pred = predict_salary_whatif(
        bundle,
        role_family="AI / ML",
        seniority="Senior",
        region="Global",
        work_mode="remote",
        skills=["Python", "PyTorch"],
    )
    assert pred["low_estimate_usd"] < pred["point_estimate_usd"] < pred["high_estimate_usd"]
    assert pred["matched_skills"] == ["PyTorch", "Python"]


def test_incremental_embeddings_reuse_cached_hashes(tmp_path: Path) -> None:
    """Verify unseen hashes embed once and second run with same hashes performs zero embed calls."""
    cfg = Settings(DATA_DIR=tmp_path / "data", _env_file=tmp_path / "none.env")
    fake = _FakeEmbedder()
    df_day1 = pd.DataFrame(
        [
            {
                "source": "greenhouse",
                "source_job_id": "1",
                "content_hash": "hash-a",
                "company_raw": "Acme",
                "company_domain": "acme.io",
                "title_raw": "Python Engineer",
                "role_family": "SWE / Full-Stack",
                "seniority": "Senior",
                "region": "Global",
                "country": "United States",
                "city": "Remote",
                "work_mode": "remote",
                "remote_eligible_india": "false",
                "salary_mid_usd": 180000.0,
                "salary_mid_inr": None,
                "days_open": 2,
                "repost_count": 0,
                "skills": ["Python", "FastAPI"],
                "apply_url": "https://example.com/1",
                "description_text": "Build Python FastAPI services.",
            },
            {
                "source": "ashby",
                "source_job_id": "2",
                "content_hash": "hash-b",
                "company_raw": "Beta",
                "company_domain": "beta.io",
                "title_raw": "Frontend Engineer",
                "role_family": "SWE / Full-Stack",
                "seniority": "Mid / SDE-2",
                "region": "India",
                "country": "India",
                "city": "Bengaluru",
                "work_mode": "onsite",
                "remote_eligible_india": "false",
                "salary_mid_usd": None,
                "salary_mid_inr": None,
                "days_open": 5,
                "repost_count": 0,
                "skills": ["TypeScript", "React"],
                "apply_url": "https://example.com/2",
                "description_text": "Build React UIs.",
            },
        ]
    )
    res1 = sync_embeddings_incremental(
        df_day1,
        artifacts_dir=cfg.artifacts_dir,
        backend=fake,
        score_map={("greenhouse", "1"): 4, ("ashby", "2"): 14},
    )
    assert res1["newly_embedded"] == 2
    assert res1["cached_reused"] == 0
    assert len(fake.calls) == 1

    # Day 2 identical hashes -> zero embedder calls
    res2 = sync_embeddings_incremental(
        df_day1,
        artifacts_dir=cfg.artifacts_dir,
        backend=fake,
        score_map={("greenhouse", "1"): 5, ("ashby", "2"): 15},
    )
    assert res2["newly_embedded"] == 0
    assert res2["cached_reused"] == 2
    assert len(fake.calls) == 1

    emb_table = pq.read_table(cfg.artifacts_dir / "job_embeddings.parquet")
    assert emb_table.num_rows == 2
    vecs = np.asarray(emb_table.column("embedding").to_pylist(), dtype=np.float32)
    assert vecs.shape == (2, EMBEDDING_DIM)
    assert np.allclose(np.linalg.norm(vecs, axis=1), 1.0, atol=1e-4)


def test_public_data_artifacts_have_no_raw_descriptions() -> None:
    """Verify tracked public artifacts obey schema and exclude raw job descriptions."""
    public_dir = Path("frontend/public/data")
    jobs_path = public_dir / "jobs.parquet"
    if not jobs_path.exists():
        pytest.skip("frontend/public/data/jobs.parquet not generated yet")

    schema = pq.read_schema(jobs_path)
    col_names = set(schema.names)
    assert "description_text" not in col_names
    assert "description_html" not in col_names
    assert {"source", "apply_url", "skills", "staleness_score"} <= col_names

    salary_json = json.loads((public_dir / "salary_model.json").read_text(encoding="utf-8"))
    assert salary_json["chosen_model"] in {"ridge", "lightgbm"}
    assert {"rmse_log", "mae_log", "r2_log"} <= set(salary_json["models"]["ridge"])
    assert {"rmse_log", "mae_log", "r2_log"} <= set(salary_json["models"]["lightgbm"])


def test_eval_rag_fixtures_and_demo_personas_consistent() -> None:
    """Verify frozen eval snapshot, 3 demo resumes, and 27 rag_labels match identically."""
    eval_path = Path("tests/fixtures/eval_jobs.parquet")
    labels_path = Path("tests/fixtures/rag_labels.jsonl")
    assert eval_path.exists()
    assert labels_path.exists()

    df_eval = pd.read_parquet(eval_path)
    assert len(df_eval) == 500
    eval_keys = {(str(r.source), str(r.source_job_id)) for r in df_eval.itertuples(index=False)}

    labels = [
        json.loads(line)
        for line in labels_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    assert 20 <= len(labels) <= 30
    personas_seen = {row["persona_id"] for row in labels}
    assert personas_seen == {"mern_fullstack", "junior_data_analyst", "ai_ml_engineer"}

    for row in labels:
        assert Path(row["resume_path"]).exists()
        assert (row["source"], row["source_job_id"]) in eval_keys


def test_hype_vs_hiring_quadrants_and_rate_limit_fallback() -> None:
    """Verify OSS mindshare vs hiring quadrant assignment and graceful GitHub 403 handling."""
    demand = {
        "skills": [
            {
                "canonical_skill": "PostgreSQL",
                "skill_category": "Databases & Storage",
                "job_count": 600,
                "share_pct": 0.12,
                "n_salaries": 300,
                "median_salary_usd": 195000.0,
            },
            {
                "canonical_skill": "Next.js",
                "skill_category": "Frontend & Mobile",
                "job_count": 120,
                "share_pct": 0.02,
                "n_salaries": 80,
                "median_salary_usd": 190000.0,
            },
            {
                "canonical_skill": "TypeScript",
                "skill_category": "Languages",
                "job_count": 900,
                "share_pct": 0.18,
                "n_salaries": 500,
                "median_salary_usd": 205000.0,
            },
            {
                "canonical_skill": "Dagster",
                "skill_category": "Data Engineering",
                "job_count": 30,
                "share_pct": 0.005,
                "n_salaries": 12,
                "median_salary_usd": None,
            },
        ]
    }
    specs = (
        SkillEcosystemSpec(
            "TypeScript", npm_package="typescript", github_repo="microsoft/TypeScript"
        ),
        SkillEcosystemSpec("Next.js", npm_package="next", github_repo="vercel/next.js"),
        SkillEcosystemSpec(
            "PostgreSQL", pypi_package="psycopg2-binary", github_repo="postgres/postgres"
        ),
        SkillEcosystemSpec("Dagster", pypi_package="dagster", github_repo="dagster-io/dagster"),
    )

    def _ok_handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "npm" in url and url.endswith("/typescript"):
            return httpx.Response(200, json={"downloads": 250_000_000})
        if "npm" in url and url.endswith("/next"):
            return httpx.Response(200, json={"downloads": 35_000_000})
        if "pypistats" in url and "/psycopg2-binary/" in url:
            return httpx.Response(200, json={"data": {"last_month": 8_000_000}})
        if "pypistats" in url and "/dagster/" in url:
            return httpx.Response(200, json={"data": {"last_month": 1_000_000}})
        if "github.com" in url and "TypeScript" in url:
            return httpx.Response(200, json={"stargazers_count": 105_000})
        if "github.com" in url and "next.js" in url:
            return httpx.Response(200, json={"stargazers_count": 132_000})
        if "github.com" in url and "postgres" in url:
            return httpx.Response(200, json={"stargazers_count": 17_000})
        return httpx.Response(200, json={"stargazers_count": 12_000})

    with httpx.Client(transport=httpx.MockTransport(_ok_handler)) as mock_client:
        res = build_hype_vs_hiring_payload(
            demand,
            settings=Settings(),
            client=mock_client,
            mapping=specs,
            polite_delay=0.0,
        )

    assert res["tracked_skill_count"] == 4
    assert res["github_rate_limited"] is False
    by_skill = {item["canonical_skill"]: item for item in res["items"]}
    assert by_skill["TypeScript"]["quadrant"] == "Core Standard"
    assert by_skill["PostgreSQL"]["quadrant"] == "Silent Workhorse"
    assert by_skill["Next.js"]["quadrant"] == "Early Hype"
    assert by_skill["Dagster"]["quadrant"] == "Niche Specialist"

    # Verify non-fatal degradation when GitHub returns 403 rate limit
    def _limited_handler(request: httpx.Request) -> httpx.Response:
        if "api.github.com" in str(request.url):
            return httpx.Response(403, json={"message": "API rate limit exceeded"})
        return _ok_handler(request)

    with httpx.Client(transport=httpx.MockTransport(_limited_handler)) as limited_client:
        limited_res = build_hype_vs_hiring_payload(
            demand,
            settings=Settings(),
            client=limited_client,
            mapping=specs,
            polite_delay=0.0,
        )
    assert limited_res["github_rate_limited"] is True
    assert limited_res["tracked_skill_count"] == 4
    assert all(item["ecosystem_downloads_30d"] > 0 for item in limited_res["items"])
