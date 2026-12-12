"""State store for persistent job history, descriptions, and daily ingestion totals.

In CI (when HF_TOKEN and HF_STATE_REPO are set), pull() downloads previous
Parquet state from a private Hugging Face Dataset into data/state/prev/, and
push() uploads updated state from data/state/next/. Locally without HF_TOKEN,
push() copies next/ -> prev/ on disk so consecutive runs accumulate history.
"""

from __future__ import annotations

import logging
import shutil
from pathlib import Path
from typing import Any

import duckdb
from huggingface_hub import HfApi
from huggingface_hub.errors import EntryNotFoundError, RepositoryNotFoundError

from config.settings import Settings, get_settings

logger = logging.getLogger(__name__)


def _copy_writable(src: Path | str, dst: Path) -> None:
    """Copy src to dst without inheriting read-only (0444) permissions from HF Hub cache."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists():
        dst.chmod(0o644)
        dst.unlink()
    shutil.copyfile(src, dst)
    dst.chmod(0o644)

STATE_FILES = (
    "job_history.parquet",
    "job_descriptions.parquet",
    "daily_totals.parquet",
)

ARTIFACT_FILES = (
    "salary_model.joblib",
    "job_embeddings.parquet",
    "rag_snippets.parquet",
)

_JOB_HISTORY_COLUMNS: list[tuple[str, str]] = [
    ("source", "VARCHAR"),
    ("source_job_id", "VARCHAR"),
    ("company_raw", "VARCHAR"),
    ("company_domain", "VARCHAR"),
    ("region", "VARCHAR"),
    ("country", "VARCHAR"),
    ("city", "VARCHAR"),
    ("work_mode", "VARCHAR"),
    ("remote_eligible_india", "VARCHAR"),
    ("role_family", "VARCHAR"),
    ("seniority", "VARCHAR"),
    ("title_raw", "VARCHAR"),
    ("location_raw", "VARCHAR"),
    ("remote_flag", "BOOLEAN"),
    ("apply_url", "VARCHAR"),
    ("salary_raw", "VARCHAR"),
    ("source_posted_at", "TIMESTAMPTZ"),
    ("content_hash", "VARCHAR"),
    ("cross_source_key", "VARCHAR"),
    ("first_seen_at", "DATE"),
    ("last_seen_at", "DATE"),
    ("closed_at", "DATE"),
    ("is_open", "BOOLEAN"),
    ("days_open", "INTEGER"),
    ("edit_count", "INTEGER"),
    ("repost_count", "INTEGER"),
]

_JOB_DESCRIPTIONS_DDL = """
SELECT
    CAST(NULL AS VARCHAR) AS content_hash,
    CAST(NULL AS VARCHAR) AS description_html,
    CAST(NULL AS VARCHAR) AS description_text,
    CAST(NULL AS DATE) AS first_captured_date
WHERE 1 = 0
"""

_DAILY_TOTALS_DDL = """
SELECT
    CAST(NULL AS DATE) AS run_date,
    CAST(NULL AS BIGINT) AS total_bronze_rows,
    CAST(NULL AS BIGINT) AS total_open_jobs
WHERE 1 = 0
"""


def _job_history_ddl() -> str:
    cols = ",\n    ".join(
        f"CAST(NULL AS {dtype}) AS {name}" for name, dtype in _JOB_HISTORY_COLUMNS
    )
    return f"SELECT\n    {cols}\nWHERE 1 = 0"


def _write_empty_parquet(path: Path, query: str) -> None:
    """Create a 0-row typed Parquet file using an in-memory DuckDB query."""
    path.parent.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(":memory:")
    try:
        con.execute(f"COPY ({query}) TO '{path.as_posix()}' (FORMAT PARQUET)")
    finally:
        con.close()


def _upgrade_history_schema_if_needed(history_path: Path) -> None:
    """Backfill newly added columns with typed NULL/0 defaults on older state files."""
    con = duckdb.connect(":memory:")
    try:
        existing_cols = {
            row[0]
            for row in con.execute(
                f"DESCRIBE SELECT * FROM read_parquet('{history_path.as_posix()}')"
            ).fetchall()
        }
        missing = [c for c, _ in _JOB_HISTORY_COLUMNS if c not in existing_cols]
        if not missing:
            return
        select_exprs: list[str] = []
        for name, dtype in _JOB_HISTORY_COLUMNS:
            if name in existing_cols:
                select_exprs.append(f"CAST({name} AS {dtype}) AS {name}")
            elif name in {"edit_count", "repost_count"}:
                select_exprs.append(f"CAST(0 AS {dtype}) AS {name}")
            elif name == "days_open":
                select_exprs.append(f"CAST(0 AS {dtype}) AS {name}")
            elif name == "cross_source_key":
                select_exprs.append(
                    "md5(lower(regexp_replace(coalesce(company_raw, ''), '[^a-zA-Z0-9]', '', 'g'))"
                    " || '|' || "
                    "lower(regexp_replace(trim(coalesce(title_raw, '')), '\\s+', ' ', 'g'))"
                    " || '|unknown') AS cross_source_key"
                )
            else:
                select_exprs.append(f"CAST(NULL AS {dtype}) AS {name}")
        tmp_path = history_path.with_suffix(".tmp.parquet")
        sql = f"SELECT {', '.join(select_exprs)} FROM read_parquet('{history_path.as_posix()}')"
        con.execute(f"COPY ({sql}) TO '{tmp_path.as_posix()}' (FORMAT PARQUET)")
        tmp_path.replace(history_path)
    finally:
        con.close()


def ensure_prev_schemas(prev_dir: Path) -> None:
    """Ensure typed Parquet files exist in prev_dir on a fresh or upgraded run."""
    prev_dir.mkdir(parents=True, exist_ok=True)
    history_path = prev_dir / "job_history.parquet"
    desc_path = prev_dir / "job_descriptions.parquet"
    totals_path = prev_dir / "daily_totals.parquet"

    if not history_path.exists():
        _write_empty_parquet(history_path, _job_history_ddl())
    else:
        _upgrade_history_schema_if_needed(history_path)

    if not desc_path.exists():
        _write_empty_parquet(desc_path, _JOB_DESCRIPTIONS_DDL)
    if not totals_path.exists():
        _write_empty_parquet(totals_path, _DAILY_TOTALS_DDL)


def _has_hf_credentials(settings: Settings) -> bool:
    return bool(settings.HF_TOKEN and settings.HF_STATE_REPO)


def pull_state(
    settings: Settings | None = None,
    *,
    hf_api: Any | None = None,
) -> Path:
    """Populate data/state/prev/ from HF Dataset (or local disk when unset)."""
    cfg = settings or get_settings()
    prev_dir = cfg.state_prev_dir
    prev_dir.mkdir(parents=True, exist_ok=True)

    if _has_hf_credentials(cfg):
        api = hf_api or HfApi(token=cfg.HF_TOKEN)
        for existing in prev_dir.glob("*.parquet"):
            existing.unlink()

        for filename in STATE_FILES:
            try:
                downloaded = api.hf_hub_download(
                    repo_id=cfg.HF_STATE_REPO,
                    repo_type="dataset",
                    filename=f"state/{filename}",
                    token=cfg.HF_TOKEN,
                )
                _copy_writable(downloaded, prev_dir / filename)
                logger.info("Downloaded %s from HF state repo", filename)
            except (EntryNotFoundError, RepositoryNotFoundError, FileNotFoundError):
                logger.info("No remote state/%s yet (first run)", filename)
    else:
        logger.info("HF_TOKEN/HF_STATE_REPO unset; using local state at %s", prev_dir)

    ensure_prev_schemas(prev_dir)
    return prev_dir


def push_state(
    settings: Settings | None = None,
    *,
    hf_api: Any | None = None,
) -> Path:
    """Upload data/state/next/ to HF Dataset, or copy next/ -> prev/ locally."""
    cfg = settings or get_settings()
    next_dir = cfg.state_next_dir
    prev_dir = cfg.state_prev_dir

    for filename in ("job_history.parquet", "job_descriptions.parquet"):
        if not (next_dir / filename).exists():
            raise FileNotFoundError(f"Expected updated state file missing: {next_dir / filename}")

    files_to_push = [filename for filename in STATE_FILES if (next_dir / filename).exists()]

    if _has_hf_credentials(cfg):
        api = hf_api or HfApi(token=cfg.HF_TOKEN)
        for filename in files_to_push:
            api.upload_file(
                path_or_fileobj=str((next_dir / filename).resolve()),
                path_in_repo=f"state/{filename}",
                repo_id=cfg.HF_STATE_REPO,
                repo_type="dataset",
                token=cfg.HF_TOKEN,
                commit_message=f"chore: update state/{filename}",
            )
            logger.info("Uploaded %s to %s", filename, cfg.HF_STATE_REPO)
        return next_dir

    prev_dir.mkdir(parents=True, exist_ok=True)
    for filename in files_to_push:
        _copy_writable(next_dir / filename, prev_dir / filename)
    logger.info("Copied local state next/ -> prev/ (%s)", prev_dir)
    return prev_dir


def pull_artifacts(
    settings: Settings | None = None,
    *,
    hf_api: Any | None = None,
) -> Path:
    """Download private ML artifacts (model bundle, embeddings, snippets) from HF Dataset."""
    cfg = settings or get_settings()
    artifacts_dir = cfg.artifacts_dir
    artifacts_dir.mkdir(parents=True, exist_ok=True)

    if not _has_hf_credentials(cfg):
        logger.info("HF_TOKEN/HF_STATE_REPO unset; using local artifacts at %s", artifacts_dir)
        return artifacts_dir

    api = hf_api or HfApi(token=cfg.HF_TOKEN)
    for filename in ARTIFACT_FILES:
        try:
            downloaded = api.hf_hub_download(
                repo_id=cfg.HF_STATE_REPO,
                repo_type="dataset",
                filename=f"artifacts/{filename}",
                token=cfg.HF_TOKEN,
            )
            _copy_writable(downloaded, artifacts_dir / filename)
            logger.info("Downloaded artifacts/%s from HF repo", filename)
        except (EntryNotFoundError, RepositoryNotFoundError, FileNotFoundError):
            logger.info("No remote artifacts/%s yet", filename)

    return artifacts_dir


def push_artifacts(
    settings: Settings | None = None,
    *,
    hf_api: Any | None = None,
) -> Path:
    """Upload updated private ML artifacts to HF Dataset when credentials are configured."""
    cfg = settings or get_settings()
    artifacts_dir = cfg.artifacts_dir
    artifacts_dir.mkdir(parents=True, exist_ok=True)

    if not _has_hf_credentials(cfg):
        logger.info("HF_TOKEN/HF_STATE_REPO unset; kept ML artifacts locally at %s", artifacts_dir)
        return artifacts_dir

    api = hf_api or HfApi(token=cfg.HF_TOKEN)
    for filename in ARTIFACT_FILES:
        local_path = artifacts_dir / filename
        if not local_path.exists():
            continue
        api.upload_file(
            path_or_fileobj=str(local_path.resolve()),
            path_in_repo=f"artifacts/{filename}",
            repo_id=cfg.HF_STATE_REPO,
            repo_type="dataset",
            token=cfg.HF_TOKEN,
            commit_message=f"chore: update artifacts/{filename}",
        )
        logger.info("Uploaded artifacts/%s to %s", filename, cfg.HF_STATE_REPO)

    return artifacts_dir


DEFAULT_GIT_ARCHIVE_THRESHOLD_MB = 500.0


def measure_git_history_mb(repo_dir: Path | str = Path(".")) -> float:
    """Measure local .git folder size in megabytes for archive threshold monitoring."""
    git_dir = Path(repo_dir) / ".git"
    if not git_dir.exists():
        return 0.0
    total_bytes = sum(p.stat().st_size for p in git_dir.rglob("*") if p.is_file())
    return round(total_bytes / (1024 * 1024), 2)


def push_public_gold_exports(
    settings: Settings | None = None,
    *,
    public_data_dir: Path = Path("frontend/public/data"),
    threshold_mb: float = DEFAULT_GIT_ARCHIVE_THRESHOLD_MB,
    repo_size_mb: float | None = None,
    hf_api: Any | None = None,
) -> dict[str, Any]:
    """Keep Gold exports in git below ~500 MB; offload above threshold keeping sync_meta.json.

    When repo history crosses ``threshold_mb`` and ``HF_TOKEN`` + ``HF_PUBLIC_GOLD_REPO`` are
    set, heavy Gold files are pushed to the public Hugging Face Dataset while leaving
    ``sync_meta.json`` in git so scheduled commits remain lightweight and alive.
    """
    cfg = settings or get_settings()
    git_mb = float(repo_size_mb) if repo_size_mb is not None else measure_git_history_mb()
    exceeded = git_mb >= threshold_mb
    uploaded: list[str] = []

    if exceeded and cfg.HF_TOKEN and cfg.HF_PUBLIC_GOLD_REPO:
        api = hf_api or HfApi(token=cfg.HF_TOKEN)
        for path in sorted(public_data_dir.iterdir()):
            if not path.is_file() or path.name == "sync_meta.json":
                continue
            api.upload_file(
                path_or_fileobj=str(path.resolve()),
                path_in_repo=f"gold/{path.name}",
                repo_id=cfg.HF_PUBLIC_GOLD_REPO,
                repo_type="dataset",
                token=cfg.HF_TOKEN,
                commit_message=f"chore(gold): offload {path.name} (> {threshold_mb:.0f}MB limit)",
            )
            uploaded.append(path.name)
    elif exceeded:
        logger.warning(
            "Git size %.1f MB exceeded %.0f MB; configure HF_PUBLIC_GOLD_REPO to offload Gold.",
            git_mb,
            threshold_mb,
        )

    return {
        "git_size_mb": git_mb,
        "threshold_mb": threshold_mb,
        "offload_recommended": exceeded,
        "uploaded_files": uploaded,
        "retained_in_git": ["sync_meta.json"] if uploaded else ["all"],
    }
