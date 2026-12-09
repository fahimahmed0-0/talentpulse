"""Unit tests for TalentPulse configuration loading."""

from pathlib import Path

from config.settings import Settings


def test_settings_defaults_without_env(monkeypatch, tmp_path: Path) -> None:
    """Settings must load cleanly with zero environment variables or keys."""
    for key in (
        "DATA_DIR",
        "MIN_SEGMENT_N",
        "HF_TOKEN",
        "HF_STATE_REPO",
        "ADZUNA_APP_ID",
        "ADZUNA_APP_KEY",
        "LLM_BASE_URL",
        "LLM_API_KEY",
        "LLM_MODEL",
    ):
        monkeypatch.delenv(key, raising=False)

    settings = Settings(_env_file=tmp_path / "nonexistent.env")

    assert settings.DATA_DIR == Path("data")
    assert settings.MIN_SEGMENT_N == 30
    assert settings.HF_TOKEN is None
    assert settings.HF_STATE_REPO is None
    assert settings.ADZUNA_APP_ID is None
    assert settings.LLM_API_KEY is None
    assert settings.state_prev_dir == Path("data/state/prev")
    assert settings.state_next_dir == Path("data/state/next")


def test_settings_env_override(monkeypatch, tmp_path: Path) -> None:
    """Explicit environment overrides should propagate to derived paths."""
    custom_dir = tmp_path / "custom_data"
    monkeypatch.setenv("DATA_DIR", str(custom_dir))
    monkeypatch.setenv("MIN_SEGMENT_N", "50")
    monkeypatch.setenv("HF_STATE_REPO", "demo/talentpulse-state")

    settings = Settings(_env_file=tmp_path / "nonexistent.env")

    assert settings.DATA_DIR == custom_dir
    assert settings.MIN_SEGMENT_N == 50
    assert settings.HF_STATE_REPO == "demo/talentpulse-state"
    assert settings.duckdb_path == custom_dir / "talentpulse.duckdb"
