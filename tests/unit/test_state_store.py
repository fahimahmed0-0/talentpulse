"""Unit tests for state_store pull_state and push_state."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock

import duckdb
import pytest
from huggingface_hub.errors import EntryNotFoundError

from config.settings import Settings
from pipeline.ingestion.state_store import (
    ARTIFACT_FILES,
    STATE_FILES,
    pull_artifacts,
    pull_state,
    push_public_gold_exports,
    push_state,
)


def test_local_pull_bootstraps_empty_schemas(tmp_path: Path) -> None:
    """First local pull creates 0-row typed Parquet files in data/state/prev/."""
    settings = Settings(DATA_DIR=tmp_path / "data", _env_file=tmp_path / "none.env")
    prev_dir = pull_state(settings=settings)

    for fname in STATE_FILES:
        path = prev_dir / fname
        assert path.exists()
        rows = duckdb.sql(f"SELECT count(*) FROM read_parquet('{path.as_posix()}')").fetchall()
        assert rows[0][0] == 0


def test_local_push_copies_next_to_prev(tmp_path: Path) -> None:
    """Without HF_TOKEN, push_state copies Parquet files from next/ to prev/."""
    settings = Settings(DATA_DIR=tmp_path / "data", _env_file=tmp_path / "none.env")
    settings.state_next_dir.mkdir(parents=True, exist_ok=True)
    for fname in STATE_FILES:
        (settings.state_next_dir / fname).write_bytes(b"parquet-placeholder-" + fname.encode())

    push_state(settings=settings)

    for fname in STATE_FILES:
        assert (settings.state_prev_dir / fname).read_bytes() == (
            settings.state_next_dir / fname
        ).read_bytes()


def test_push_raises_if_next_missing(tmp_path: Path) -> None:
    """push_state raises FileNotFoundError if state/next files are absent."""
    settings = Settings(DATA_DIR=tmp_path / "data", _env_file=tmp_path / "none.env")
    with pytest.raises(FileNotFoundError):
        push_state(settings=settings)


def test_hf_pull_handles_missing_remote_and_push_uploads(tmp_path: Path) -> None:
    """When HF credentials are set, pull tolerates missing files and push uploads."""
    settings = Settings(
        DATA_DIR=tmp_path / "data",
        HF_TOKEN="hf_test_token",
        HF_STATE_REPO="user/talentpulse-state",
        _env_file=tmp_path / "none.env",
    )
    mock_api = MagicMock()
    mock_api.hf_hub_download.side_effect = EntryNotFoundError("not yet uploaded")

    prev_dir = pull_state(settings=settings, hf_api=mock_api)
    assert (prev_dir / "job_history.parquet").exists()

    # Populate next/ and verify upload calls
    settings.state_next_dir.mkdir(parents=True, exist_ok=True)
    for fname in STATE_FILES:
        (settings.state_next_dir / fname).write_bytes(b"data")

    push_state(settings=settings, hf_api=mock_api)
    assert mock_api.upload_file.call_count == len(STATE_FILES)


def test_public_gold_archive_offload_threshold(tmp_path: Path) -> None:
    """Offload heavy Gold assets to public HF only once repo passes ~500 MB threshold."""
    pub_dir = tmp_path / "public_data"
    pub_dir.mkdir(parents=True)
    (pub_dir / "sync_meta.json").write_text("{}", encoding="utf-8")
    (pub_dir / "mart_market_pulse.json").write_text("{}", encoding="utf-8")
    (pub_dir / "jobs.parquet").write_bytes(b"parquet")

    settings = Settings(
        DATA_DIR=tmp_path / "data",
        HF_TOKEN="hf_test_token",
        HF_PUBLIC_GOLD_REPO="user/talentpulse-gold",
        _env_file=tmp_path / "none.env",
    )
    mock_api = MagicMock()

    under = push_public_gold_exports(
        settings=settings,
        public_data_dir=pub_dir,
        repo_size_mb=42.0,
        hf_api=mock_api,
    )
    assert under["offload_recommended"] is False
    assert under["uploaded_files"] == []
    assert mock_api.upload_file.call_count == 0

    over = push_public_gold_exports(
        settings=settings,
        public_data_dir=pub_dir,
        repo_size_mb=512.0,
        hf_api=mock_api,
    )
    assert over["offload_recommended"] is True
    assert set(over["uploaded_files"]) == {"mart_market_pulse.json", "jobs.parquet"}
    assert over["retained_in_git"] == ["sync_meta.json"]
    assert mock_api.upload_file.call_count == 2


def test_pull_artifacts_clears_readonly_hub_permissions(tmp_path: Path) -> None:
    """Artifacts copied from read-only HF cache (0444) remain writable for retraining."""
    hub_cache = tmp_path / "hf_cache"
    hub_cache.mkdir()
    src_file = hub_cache / "blob.bin"
    src_file.write_bytes(b"cached-model-v1")
    src_file.chmod(0o444)

    settings = Settings(
        DATA_DIR=tmp_path / "data",
        HF_TOKEN="hf_test_token",
        HF_STATE_REPO="user/talentpulse-state",
        _env_file=tmp_path / "none.env",
    )
    mock_api = MagicMock()
    mock_api.hf_hub_download.return_value = str(src_file)

    artifacts_dir = pull_artifacts(settings=settings, hf_api=mock_api)
    for fname in ARTIFACT_FILES:
        dst = artifacts_dir / fname
        assert dst.exists()
        # Overwriting the copied artifact (e.g. joblib.dump) must never fail with EACCES
        dst.write_bytes(b"retrained-v2")
        assert dst.read_bytes() == b"retrained-v2"
