"""Phase 3 ML & export orchestrator.

Generates static Gold JSON artifacts, ``frontend/public/data/jobs.parquet``
(derived columns only, zero raw JD text), trained salary model bundle,
and incremental FastEmbed job vectors in ``data/artifacts/``.
"""

from __future__ import annotations

import json
import logging
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import duckdb
import pyarrow as pa

from config.settings import Settings, get_settings
from pipeline.ml.embedder import EmbeddingBackend, run_embedder
from pipeline.ml.ghost_scorer import run_ghost_scorer
from pipeline.ml.hype_vs_hiring import run_hype_vs_hiring
from pipeline.ml.salary_model import run_salary_model
from pipeline.ml.skill_graph import run_skill_graph

logger = logging.getLogger(__name__)
DEFAULT_PUBLIC_DATA_DIR = Path("frontend/public/data")


def export_mart_skill_demand_json(
    *,
    settings: Settings | None = None,
    output_json_path: Path = DEFAULT_PUBLIC_DATA_DIR / "mart_skill_demand.json",
) -> dict[str, Any]:
    """Export dbt mart_skill_demand to frontend/public/data/mart_skill_demand.json."""
    cfg = settings or get_settings()
    con = duckdb.connect(str(cfg.duckdb_path), read_only=True)
    try:
        open_count_row = con.execute(
            "SELECT COUNT(*) FROM main.int_deduped_jobs WHERE is_open = true"
        ).fetchone()
        region_totals_rows = con.execute(
            "SELECT region, COUNT(*) FROM main.int_deduped_jobs WHERE is_open = true GROUP BY 1"
        ).fetchall()
        role_totals_rows = con.execute(
            "SELECT role_family, COUNT(*) FROM main.int_deduped_jobs "
            "WHERE is_open = true GROUP BY 1"
        ).fetchall()
        role_region_rows = con.execute(
            """
            SELECT role_family, region, COUNT(*)
            FROM main.int_deduped_jobs
            WHERE is_open = true
            GROUP BY 1, 2
            """
        ).fetchall()
        cols = [
            "canonical_skill",
            "skill_category",
            "job_count",
            "share_pct",
            "india_jobs",
            "global_jobs",
            "india_share_pct",
            "global_share_pct",
            "swe_jobs",
            "ai_ml_jobs",
            "data_cloud_jobs",
            "india_swe_jobs",
            "india_ai_ml_jobs",
            "india_data_cloud_jobs",
            "global_swe_jobs",
            "global_ai_ml_jobs",
            "global_data_cloud_jobs",
            "n_salaries",
            "median_salary_usd",
            "median_salary_inr",
            "india_n_salaries",
            "india_median_salary_usd",
            "india_median_salary_inr",
            "global_n_salaries",
            "global_median_salary_usd",
            "global_median_salary_inr",
            "swe_n_salaries",
            "swe_median_salary_usd",
            "swe_median_salary_inr",
            "ai_ml_n_salaries",
            "ai_ml_median_salary_usd",
            "ai_ml_median_salary_inr",
            "data_cloud_n_salaries",
            "data_cloud_median_salary_usd",
            "data_cloud_median_salary_inr",
            "global_swe_n_salaries",
            "global_swe_median_salary_usd",
            "global_swe_median_salary_inr",
            "global_ai_ml_n_salaries",
            "global_ai_ml_median_salary_usd",
            "global_ai_ml_median_salary_inr",
            "global_data_cloud_n_salaries",
            "global_data_cloud_median_salary_usd",
            "global_data_cloud_median_salary_inr",
            "delta_30d_pct",
        ]
        rows = con.execute(
            f"""
            SELECT {", ".join(cols)}
            FROM main.mart_skill_demand
            ORDER BY job_count DESC, canonical_skill ASC
            """
        ).fetchall()
    finally:
        con.close()

    def _opt_float(val: Any) -> float | None:
        return float(val) if val is not None else None

    skills: list[dict[str, Any]] = []
    for r in rows:
        item: dict[str, Any] = {}
        for idx, col in enumerate(cols):
            val = r[idx]
            if col in {"canonical_skill", "skill_category"}:
                item[col] = str(val)
            elif col in {"job_count", "n_salaries"} or col.endswith(("_jobs", "_n_salaries")):
                item[col] = int(val)
            elif col in {"share_pct", "india_share_pct", "global_share_pct"}:
                item[col] = float(val) if val is not None else 0.0
            else:
                item[col] = _opt_float(val)
        skills.append(item)

    total_open = int(open_count_row[0]) if open_count_row else 0
    payload: dict[str, Any] = {
        "generated_at": datetime.now(tz=UTC).isoformat(),
        "min_segment_n": cfg.MIN_SEGMENT_N,
        "total_open_jobs": total_open,
        "segment_totals": {
            "overall": total_open,
            "by_region": {str(r[0]): int(r[1]) for r in region_totals_rows},
            "by_role_family": {str(r[0]): int(r[1]) for r in role_totals_rows},
            "by_role_region": {f"{r[0]}|{r[1]}": int(r[2]) for r in role_region_rows},
        },
        "skill_count": len(skills),
        "skills": skills,
    }
    output_json_path.parent.mkdir(parents=True, exist_ok=True)
    output_json_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return payload


def export_jobs_parquet(
    *,
    settings: Settings | None = None,
    score_map: dict[tuple[str, str], int] | None = None,
    output_path: Path = DEFAULT_PUBLIC_DATA_DIR / "jobs.parquet",
) -> Path:
    """Export derived open-job metadata (zero description text) for DuckDB-Wasm."""
    cfg = settings or get_settings()
    output_path.parent.mkdir(parents=True, exist_ok=True)

    scores_rows = [
        {"source": src, "source_job_id": jid, "staleness_score": int(val)}
        for (src, jid), val in (score_map or {}).items()
    ]
    scores_schema = pa.schema(
        [
            ("source", pa.string()),
            ("source_job_id", pa.string()),
            ("staleness_score", pa.int32()),
        ]
    )
    scores_arrow = pa.Table.from_pylist(scores_rows, schema=scores_schema)

    con = duckdb.connect(str(cfg.duckdb_path), read_only=True)
    try:
        con.register("tmp_staleness_scores", scores_arrow)
        sql = f"""
        COPY (
            WITH skill_lists AS (
                SELECT
                    source,
                    source_job_id,
                    LIST(canonical_skill ORDER BY canonical_skill) AS skills,
                    CAST(COUNT(*) AS INTEGER) AS skill_count
                FROM main.int_job_skills
                GROUP BY source, source_job_id
            )
            SELECT
                j.source,
                j.source_job_id,
                j.company_raw,
                j.company_domain,
                j.title_raw,
                j.role_family,
                j.seniority,
                j.region,
                j.country,
                j.city,
                j.work_mode,
                j.remote_eligible_india,
                s.salary_min_usd,
                s.salary_max_usd,
                s.salary_mid_usd,
                s.salary_mid_inr,
                s.salary_currency_orig,
                COALESCE(k.skills, CAST([] AS VARCHAR[])) AS skills,
                COALESCE(k.skill_count, CAST(0 AS INTEGER)) AS skill_count,
                j.days_open,
                j.repost_count,
                j.edit_count,
                COALESCE(st.staleness_score, CAST(0 AS INTEGER)) AS staleness_score,
                j.apply_url,
                j.first_seen_at,
                j.last_seen_at
            FROM main.int_deduped_jobs AS j
            LEFT JOIN main.int_salaries_fx AS s
                ON j.source = s.source
                AND j.source_job_id = s.source_job_id
            LEFT JOIN skill_lists AS k
                ON j.source = k.source
                AND j.source_job_id = k.source_job_id
            LEFT JOIN tmp_staleness_scores AS st
                ON j.source = st.source
                AND j.source_job_id = st.source_job_id
            WHERE j.is_open = true
            ORDER BY j.days_open ASC, j.company_raw ASC, j.title_raw ASC
        ) TO '{output_path.resolve().as_posix()}' (FORMAT PARQUET, COMPRESSION ZSTD)
        """
        con.execute(sql)
    finally:
        con.close()

    return output_path


def run_ml(
    *,
    settings: Settings | None = None,
    public_data_dir: Path = DEFAULT_PUBLIC_DATA_DIR,
    skip_embeddings: bool = False,
    embedding_backend: EmbeddingBackend | None = None,
) -> dict[str, Any]:
    """Run all Phase 3 ML models, static JSON/Parquet exports, and incremental embeddings."""
    cfg = settings or get_settings()

    skill_demand = export_mart_skill_demand_json(
        settings=cfg,
        output_json_path=public_data_dir / "mart_skill_demand.json",
    )
    salary_summary = run_salary_model(
        settings=cfg,
        output_json_path=public_data_dir / "salary_model.json",
    )
    ghost_summary, score_map = run_ghost_scorer(
        settings=cfg,
        output_json_path=public_data_dir / "mart_company_velocity.json",
    )
    graph_summary = run_skill_graph(
        settings=cfg,
        output_json_path=public_data_dir / "mart_skill_graph.json",
    )
    hype_count = 0
    try:
        hype_summary = run_hype_vs_hiring(
            settings=cfg,
            skill_demand_path=public_data_dir / "mart_skill_demand.json",
            output_json_path=public_data_dir / "mart_hype_vs_hiring.json",
        )
        hype_count = int(hype_summary.get("tracked_skill_count", 0))
    except Exception as exc:
        logger.warning("Hype vs Hiring export skipped due to upstream error: %s", exc)

    jobs_parquet_path = export_jobs_parquet(
        settings=cfg,
        score_map=score_map,
        output_path=public_data_dir / "jobs.parquet",
    )

    embed_summary: dict[str, Any] = {"skipped": True}
    if not skip_embeddings:
        embed_summary = run_embedder(
            settings=cfg,
            score_map=score_map,
            backend=embedding_backend,
        )

    return {
        "skill_count": skill_demand["skill_count"],
        "chosen_salary_model": salary_summary["chosen_model"],
        "companies_scored": ghost_summary["summary"]["total_companies"],
        "graph_nodes": graph_summary["node_count"],
        "graph_edges": graph_summary["edge_count"],
        "hype_skills": hype_count,
        "jobs_parquet_path": str(jobs_parquet_path),
        "embeddings": embed_summary,
    }


def main() -> None:
    """CLI entrypoint for Phase 3 ML & export stage."""
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    result = run_ml()
    logger.info("Phase 3 ML pipeline complete: %s", result)


if __name__ == "__main__":
    main()
