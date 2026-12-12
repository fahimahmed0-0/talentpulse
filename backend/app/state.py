"""Shared in-memory application state loaded cleanly during FastAPI lifespan."""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import joblib

from app.services.llm_client import CopilotLLMClient
from app.services.vector_store import HybridVectorStore
from config.settings import Settings
from pipeline.ingestion.state_store import pull_artifacts
from pipeline.ml.embedder import EmbeddingBackend

logger = logging.getLogger(__name__)


def _read_json_safe(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


@dataclass
class AppState:
    """Immutable-after-startup runtime state attached to ``app.state.tp``."""

    settings: Settings
    market_pulse: dict[str, Any] = field(default_factory=dict)
    skill_demand: dict[str, Any] = field(default_factory=dict)
    company_velocity: dict[str, Any] = field(default_factory=dict)
    salary_meta: dict[str, Any] = field(default_factory=dict)
    sync_meta: dict[str, Any] = field(default_factory=dict)
    salary_bundle: dict[str, Any] | None = None
    vector_store: HybridVectorStore | None = None
    llm_client: CopilotLLMClient | None = None
    jobs_parquet_path: Path = Path("frontend/public/data/jobs.parquet")
    demo_dir: Path = Path("frontend/public/demo")

    @property
    def artifact_date(self) -> str | None:
        """Return latest run date from sync_meta or salary_meta."""
        if self.sync_meta.get("run_date"):
            return str(self.sync_meta["run_date"])
        if self.salary_meta.get("generated_at"):
            return str(self.salary_meta["generated_at"])[:10]
        return None


def compute_skill_gaps(
    extracted_skills: list[str],
    state: AppState,
    *,
    role_family: str | None = None,
    region: str | None = None,
    limit: int = 8,
) -> list[dict[str, Any]]:
    """Rank high-demand market skills absent from the candidate's resume."""
    owned = {s.lower() for s in extracted_skills}
    segment_totals = state.skill_demand.get("segment_totals") or {}
    total_open = int(state.skill_demand.get("total_open_jobs") or 0) or 1
    assoc_by_skill = {
        str(row["canonical_skill"]).lower(): row.get("association_pct")
        for row in state.salary_meta.get("skill_associations", [])
    }

    norm_role = (
        role_family if role_family in {"SWE / Full-Stack", "AI / ML", "Data / Cloud"} else None
    )
    norm_region = region if region in {"India", "Global"} else None

    role_slug_map = {
        "SWE / Full-Stack": "swe",
        "AI / ML": "ai_ml",
        "Data / Cloud": "data_cloud",
    }
    if norm_region and norm_role:
        count_col: str | None = f"{norm_region.lower()}_{role_slug_map[norm_role]}_jobs"
        fallback_col: str | None = f"{role_slug_map[norm_role]}_jobs"
        slice_denom = int(
            (segment_totals.get("by_role_region") or {}).get(f"{norm_role}|{norm_region}")
            or (segment_totals.get("by_region") or {}).get(norm_region)
            or total_open
        )
    elif norm_region:
        count_col = f"{norm_region.lower()}_jobs"
        fallback_col = "job_count"
        slice_denom = int((segment_totals.get("by_region") or {}).get(norm_region) or total_open)
    elif norm_role:
        count_col = f"{role_slug_map[norm_role]}_jobs"
        fallback_col = "job_count"
        slice_denom = int((segment_totals.get("by_role_family") or {}).get(norm_role) or total_open)
    else:
        count_col = None
        fallback_col = None
        slice_denom = total_open

    slice_denom = slice_denom or total_open

    candidates: list[dict[str, Any]] = []
    for row in state.skill_demand.get("skills", []):
        skill_name = str(row["canonical_skill"])
        if skill_name.lower() in owned:
            continue
        if count_col:
            raw_val = row.get(count_col)
            if raw_val is None and fallback_col:
                raw_val = row.get(fallback_col)
            open_jobs = int(raw_val or 0)
        else:
            open_jobs = int(row.get("job_count", 0))
        if open_jobs <= 0:
            continue
        share = (
            round(open_jobs / slice_denom, 4)
            if count_col
            else float(row.get("share_pct") or 0.0)
        )
        candidates.append(
            {
                "canonical_skill": skill_name,
                "skill_category": str(row.get("skill_category", "Other")),
                "open_jobs": open_jobs,
                "market_share_pct": share,
                "association_pct": assoc_by_skill.get(skill_name.lower()),
            }
        )

    candidates.sort(key=lambda item: (-item["open_jobs"], item["canonical_skill"].lower()))
    return candidates[:limit]


def load_app_state(
    settings: Settings,
    *,
    hf_api: Any | None = None,
    embedding_backend: EmbeddingBackend | None = None,
    llm_client: Any | None = None,
) -> AppState:
    """Download remote artifacts (if configured) and load models/indexes into RAM."""
    if settings.HF_TOKEN and settings.HF_STATE_REPO:
        try:
            pull_artifacts(settings=settings, hf_api=hf_api)
        except Exception as exc:
            logger.warning("Artifact download failed (%s); falling back to local files", exc)

    public_dir = settings.PUBLIC_DATA_DIR
    artifacts_dir = settings.artifacts_dir

    model_path = artifacts_dir / "salary_model.joblib"
    salary_bundle = joblib.load(model_path) if model_path.exists() else None

    vector_store = HybridVectorStore.from_artifacts(
        artifacts_dir,
        embedding_backend=embedding_backend,
    )

    return AppState(
        settings=settings,
        market_pulse=_read_json_safe(public_dir / "mart_market_pulse.json"),
        skill_demand=_read_json_safe(public_dir / "mart_skill_demand.json"),
        company_velocity=_read_json_safe(public_dir / "mart_company_velocity.json"),
        salary_meta=_read_json_safe(public_dir / "salary_model.json"),
        sync_meta=_read_json_safe(public_dir / "sync_meta.json"),
        salary_bundle=salary_bundle,
        vector_store=vector_store,
        llm_client=CopilotLLMClient(settings, client=llm_client),
        jobs_parquet_path=public_dir / "jobs.parquet",
        demo_dir=public_dir.parent / "demo",
    )
