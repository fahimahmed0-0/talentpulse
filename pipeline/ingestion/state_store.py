"""State store for persistent job history and description deduplication.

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

STATE_FILES = ("job_history.parquet", "job_descriptions.parquet")

_JOB_HISTORY_DDL = """
SELECT
    CAST(NULL AS VARCHAR) AS source,
    CAST(NULL AS VARCHAR) AS source_job_id,
    CAST(NULL AS VARCHAR) AS company_raw,
    CAST(NULL AS VARCHAR) AS company_domain,
    CAST(NULL AS VARCHAR) AS region,
    CAST(NULL AS VARCHAR) AS role_family,
    CAST(NULL AS VARCHAR) AS title_raw,
    CAST(NULL AS VARCHAR) AS location_raw,
    CAST(NULL AS BOOLEAN) AS remote_flag,
    CAST(NULL AS VARCHAR) AS apply_url,
    CAST(NULL AS VARCHAR) AS salary_raw,
    CAST(NULL AS TIMESTAMPTZ) AS source_posted_at,
    CAST(NULL AS VARCHAR) AS content_hash,
    CAST(NULL AS DATE) AS first_seen_at,
    CAST(NULL AS DATE) AS last_seen_at,
    CAST(NULL AS BOOLEAN) AS is_open
WHERE 1 = 0
"""

_JOB_DESCRIPTIONS_DDL = """
SELECT
    CAST(NULL AS VARCHAR) AS content_hash,
    CAST(NULL AS VARCHAR) AS description_html,
    CAST(NULL AS VARCHAR) AS description_text,
    CAST(NULL AS DATE) AS first_captured_date
WHERE 1 = 0
"""


def _write_empty_parquet(path: Path, query: str) -> None:
    """Create a 0-row typed Parquet file using an in-memory DuckDB query."""
    path.parent.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(":memory:")
    try:
        con.execute(f"COPY ({query}) TO '{path.as_posix()}' (FORMAT PARQUET)")
    finally:
        con.close()


def ensure_prev_schemas(prev_dir: Path) -> None:
    """Ensure typed empty Parquet files exist in prev_dir on a fresh first run."""
    prev_dir.mkdir(parents=True, exist_ok=True)
    history_path = prev_dir / "job_history.parquet"
    desc_path = prev_dir / "job_descriptions.parquet"
    if not history_path.exists():
        _write_empty_parquet(history_path, _JOB_HISTORY_DDL)
    if not desc_path.exists():
        _write_empty_parquet(desc_path, _JOB_DESCRIPTIONS_DDL)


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
                shutil.copy2(downloaded, prev_dir / filename)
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

    for filename in STATE_FILES:
        if not (next_dir / filename).exists():
            raise FileNotFoundError(f"Expected updated state file missing: {next_dir / filename}")

    if _has_hf_credentials(cfg):
        api = hf_api or HfApi(token=cfg.HF_TOKEN)
        for filename in STATE_FILES:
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
    for filename in STATE_FILES:
        shutil.copy2(next_dir / filename, prev_dir / filename)
    logger.info("Copied local state next/ -> prev/ (%s)", prev_dir)
    return prev_dir
