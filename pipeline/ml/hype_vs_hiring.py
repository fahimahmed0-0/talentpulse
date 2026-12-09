"""Hype vs. Hiring analyzer correlating open-source adoption with live ATS demand.

Combines free public telemetry from GitHub repository stars (optionally
authenticated via GITHUB_TOKEN), PyPI recent downloads (pypistats.org),
and npm 30-day downloads (api.npmjs.org) against live job counts from
mart_skill_demand.json.
"""

from __future__ import annotations

import json
import logging
import math
import statistics
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx

from config.settings import Settings, get_settings

logger = logging.getLogger(__name__)

DEFAULT_PUBLIC_DATA_DIR = Path("frontend/public/data")
DEFAULT_USER_AGENT = "TalentPulse/0.1 (+https://github.com/talentpulse)"


@dataclass(frozen=True)
class SkillEcosystemSpec:
    """Explicit mapping from canonical TalentPulse skill to OSS ecosystem targets."""

    canonical_skill: str
    pypi_package: str | None = None
    npm_package: str | None = None
    github_repo: str | None = None


SKILL_ECOSYSTEM_MAPPING: tuple[SkillEcosystemSpec, ...] = (
    SkillEcosystemSpec("TypeScript", npm_package="typescript", github_repo="microsoft/TypeScript"),
    SkillEcosystemSpec("React", npm_package="react", github_repo="facebook/react"),
    SkillEcosystemSpec("Next.js", npm_package="next", github_repo="vercel/next.js"),
    SkillEcosystemSpec(
        "Tailwind CSS", npm_package="tailwindcss", github_repo="tailwindlabs/tailwindcss"
    ),
    SkillEcosystemSpec("Node.js", npm_package="undici", github_repo="nodejs/node"),
    SkillEcosystemSpec("Vue.js", npm_package="vue", github_repo="vuejs/core"),
    SkillEcosystemSpec("GraphQL", npm_package="graphql", github_repo="graphql/graphql-js"),
    SkillEcosystemSpec(
        "Playwright",
        pypi_package="playwright",
        npm_package="playwright",
        github_repo="microsoft/playwright",
    ),
    SkillEcosystemSpec("FastAPI", pypi_package="fastapi", github_repo="fastapi/fastapi"),
    SkillEcosystemSpec("Django", pypi_package="django", github_repo="django/django"),
    SkillEcosystemSpec("PyTorch", pypi_package="torch", github_repo="pytorch/pytorch"),
    SkillEcosystemSpec(
        "TensorFlow", pypi_package="tensorflow", github_repo="tensorflow/tensorflow"
    ),
    SkillEcosystemSpec("JAX", pypi_package="jax", github_repo="jax-ml/jax"),
    SkillEcosystemSpec(
        "scikit-learn", pypi_package="scikit-learn", github_repo="scikit-learn/scikit-learn"
    ),
    SkillEcosystemSpec("Pandas", pypi_package="pandas", github_repo="pandas-dev/pandas"),
    SkillEcosystemSpec(
        "Hugging Face", pypi_package="transformers", github_repo="huggingface/transformers"
    ),
    SkillEcosystemSpec("LangChain", pypi_package="langchain", github_repo="langchain-ai/langchain"),
    SkillEcosystemSpec(
        "LlamaIndex", pypi_package="llama-index", github_repo="run-llama/llama_index"
    ),
    SkillEcosystemSpec("vLLM", pypi_package="vllm", github_repo="vllm-project/vllm"),
    SkillEcosystemSpec("MLflow", pypi_package="mlflow", github_repo="mlflow/mlflow"),
    SkillEcosystemSpec("dbt", pypi_package="dbt-core", github_repo="dbt-labs/dbt-core"),
    SkillEcosystemSpec(
        "Apache Airflow", pypi_package="apache-airflow", github_repo="apache/airflow"
    ),
    SkillEcosystemSpec("Apache Spark", pypi_package="pyspark", github_repo="apache/spark"),
    SkillEcosystemSpec(
        "Apache Kafka",
        pypi_package="confluent-kafka",
        npm_package="kafkajs",
        github_repo="apache/kafka",
    ),
    SkillEcosystemSpec("Dagster", pypi_package="dagster", github_repo="dagster-io/dagster"),
    SkillEcosystemSpec(
        "Kubernetes", pypi_package="kubernetes", github_repo="kubernetes/kubernetes"
    ),
    SkillEcosystemSpec("Docker", pypi_package="docker", github_repo="moby/moby"),
    SkillEcosystemSpec("Terraform", github_repo="hashicorp/terraform"),
    SkillEcosystemSpec(
        "Prometheus", pypi_package="prometheus-client", github_repo="prometheus/prometheus"
    ),
    SkillEcosystemSpec("Grafana", github_repo="grafana/grafana"),
    SkillEcosystemSpec("Rust", github_repo="rust-lang/rust"),
    SkillEcosystemSpec("Go", github_repo="golang/go"),
)


def _fetch_pypi_downloads_30d(
    client: httpx.Client,
    package: str,
    *,
    polite_delay: float = 0.65,
) -> int | None:
    """Query pypistats recent endpoint for trailing 30-day PyPI downloads with 429 backoff."""
    url = f"https://pypistats.org/api/packages/{quote(package, safe='')}/recent"
    for attempt in range(3):
        try:
            if attempt > 0:
                time.sleep(1.5 * attempt)
            elif polite_delay > 0:
                time.sleep(polite_delay)
            res = client.get(url, timeout=10.0)
            if res.status_code == 429:
                continue
            if res.status_code != 200:
                return None
            data = res.json().get("data") or {}
            val = data.get("last_month")
            return int(val) if val is not None else None
        except Exception as exc:
            logger.debug("PyPI lookup failed for %s: %s", package, exc)
            return None
    return None


def _fetch_npm_downloads_30d(client: httpx.Client, package: str) -> int | None:
    """Query npm downloads endpoint for trailing 30-day package installs."""
    url = f"https://api.npmjs.org/downloads/point/last-month/{quote(package, safe='@/')}"
    try:
        res = client.get(url, timeout=10.0)
        if res.status_code != 200:
            return None
        val = res.json().get("downloads")
        return int(val) if val is not None else None
    except Exception as exc:
        logger.debug("npm lookup failed for %s: %s", package, exc)
        return None


def _fetch_github_stars(
    client: httpx.Client,
    repo: str,
    github_token: str | None = None,
) -> tuple[int | None, bool]:
    """Query GitHub REST API for repository stargazers; return (stars, rate_limited)."""
    headers = {
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": DEFAULT_USER_AGENT,
    }
    if github_token:
        headers["Authorization"] = f"Bearer {github_token}"

    try:
        res = client.get(f"https://api.github.com/repos/{repo}", headers=headers, timeout=10.0)
        if res.status_code in {403, 429}:
            return None, True
        if res.status_code != 200:
            return None, False
        stars = res.json().get("stargazers_count")
        return (int(stars), False) if stars is not None else (None, False)
    except Exception as exc:
        logger.debug("GitHub lookup failed for %s: %s", repo, exc)
        return None, False


def _min_max_scale(values: list[float]) -> list[float]:
    """Scale numeric metric list cleanly onto [0, 100]."""
    if not values:
        return []
    lo = min(values)
    hi = max(values)
    span = hi - lo
    if span <= 1e-12:
        return [50.0 for _ in values]
    return [round(((v - lo) / span) * 100.0, 2) for v in values]


def classify_quadrant(
    *,
    hype_score: float,
    hiring_score: float,
    hype_median: float,
    hiring_median: float,
) -> str:
    """Assign each skill to one of four interpretable Hype vs. Hiring quadrants."""
    high_hype = hype_score >= hype_median
    high_hiring = hiring_score >= hiring_median
    if high_hype and high_hiring:
        return "Core Standard"
    if not high_hype and high_hiring:
        return "Silent Workhorse"
    if high_hype and not high_hiring:
        return "Early Hype"
    return "Niche Specialist"


def build_hype_vs_hiring_payload(
    skill_demand_payload: dict[str, Any],
    *,
    settings: Settings | None = None,
    client: httpx.Client | None = None,
    mapping: tuple[SkillEcosystemSpec, ...] = SKILL_ECOSYSTEM_MAPPING,
    polite_delay: float | None = None,
    fallback_items: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Combine live hiring counts with ecosystem package & GitHub star signals."""
    cfg = settings or get_settings()
    demand_by_skill = {
        str(row["canonical_skill"]): row for row in (skill_demand_payload.get("skills") or [])
    }

    owns_client = client is None
    active_delay = 0.0 if client is not None and polite_delay is None else (polite_delay or 0.65)
    active_client = client or httpx.Client(
        headers={"User-Agent": DEFAULT_USER_AGENT},
        timeout=10.0,
        follow_redirects=True,
    )

    raw_rows: list[dict[str, Any]] = []
    rate_limited = False
    used_cache = False
    try:
        for spec in mapping:
            demand = demand_by_skill.get(spec.canonical_skill)
            if demand is None:
                continue

            cached = (fallback_items or {}).get(spec.canonical_skill) or {}
            pypi_30d = (
                _fetch_pypi_downloads_30d(
                    active_client, spec.pypi_package, polite_delay=active_delay
                )
                if spec.pypi_package
                else None
            )
            if (
                pypi_30d is None
                and spec.pypi_package
                and cached.get("pypi_downloads_30d") is not None
            ):
                pypi_30d = int(cached["pypi_downloads_30d"])
                used_cache = True

            npm_30d = (
                _fetch_npm_downloads_30d(active_client, spec.npm_package)
                if spec.npm_package
                else None
            )
            if npm_30d is None and spec.npm_package and cached.get("npm_downloads_30d") is not None:
                npm_30d = int(cached["npm_downloads_30d"])
                used_cache = True

            gh_stars: int | None = None
            if spec.github_repo and not rate_limited:
                gh_stars, was_limited = _fetch_github_stars(
                    active_client,
                    spec.github_repo,
                    cfg.GITHUB_TOKEN,
                )
                if was_limited:
                    rate_limited = True
                    logger.warning(
                        "GitHub API rate limit encountered for %s; skipping rest.",
                        spec.github_repo,
                    )
            if gh_stars is None and spec.github_repo and cached.get("github_stars") is not None:
                gh_stars = int(cached["github_stars"])
                used_cache = True

            total_downloads = (pypi_30d or 0) + (npm_30d or 0)
            raw_rows.append(
                {
                    "canonical_skill": spec.canonical_skill,
                    "skill_category": str(demand.get("skill_category") or "Other"),
                    "open_jobs": int(demand.get("job_count") or 0),
                    "share_pct": float(demand.get("share_pct") or 0.0),
                    "n_salaries": int(demand.get("n_salaries") or 0),
                    "median_salary_usd": demand.get("median_salary_usd"),
                    "pypi_package": spec.pypi_package,
                    "npm_package": spec.npm_package,
                    "github_repo": spec.github_repo,
                    "pypi_downloads_30d": pypi_30d,
                    "npm_downloads_30d": npm_30d,
                    "ecosystem_downloads_30d": total_downloads,
                    "github_stars": gh_stars,
                }
            )
    finally:
        if owns_client:
            active_client.close()

    if raw_rows:
        log_stars = [math.log1p(r["github_stars"] or 0) for r in raw_rows]
        log_dl = [math.log1p(r["ecosystem_downloads_30d"]) for r in raw_rows]
        log_jobs = [math.log1p(r["open_jobs"]) for r in raw_rows]

        stars_scaled = _min_max_scale(log_stars)
        dl_scaled = _min_max_scale(log_dl)
        hiring_scores = _min_max_scale(log_jobs)

        hype_scores: list[float] = []
        for idx, row in enumerate(raw_rows):
            has_stars = row["github_stars"] is not None
            has_dl = row["ecosystem_downloads_30d"] > 0
            if has_stars and has_dl:
                score = 0.55 * stars_scaled[idx] + 0.45 * dl_scaled[idx]
            elif has_stars:
                score = stars_scaled[idx]
            elif has_dl:
                score = dl_scaled[idx]
            else:
                score = 0.0
            hype_scores.append(round(score, 2))

        hype_median = round(statistics.median(hype_scores), 2)
        hiring_median = round(statistics.median(hiring_scores), 2)

        for idx, row in enumerate(raw_rows):
            row["hype_score"] = hype_scores[idx]
            row["hiring_score"] = hiring_scores[idx]
            row["quadrant"] = classify_quadrant(
                hype_score=hype_scores[idx],
                hiring_score=hiring_scores[idx],
                hype_median=hype_median,
                hiring_median=hiring_median,
            )
    else:
        hype_median = 50.0
        hiring_median = 50.0

    raw_rows.sort(key=lambda r: (r["open_jobs"], r["hype_score"]), reverse=True)

    return {
        "generated_at": datetime.now(tz=UTC).isoformat(),
        "github_authenticated": bool(cfg.GITHUB_TOKEN),
        "github_rate_limited": rate_limited,
        "used_cached_fallback": used_cache,
        "tracked_skill_count": len(raw_rows),
        "hype_median": hype_median,
        "hiring_median": hiring_median,
        "telemetry_sources": ["pypistats.org", "api.npmjs.org", "api.github.com"],
        "methodology_note": (
            "Measures open-source mindshare (GitHub stars + trailing 30-day PyPI/npm downloads) "
            "against live employer ATS openings. Scores use log1p min-max scaling (0-100) and are "
            "partitioned at cohort medians into Core Standard, Silent Workhorse, Early Hype, and "
            "Niche Specialist."
        ),
        "items": raw_rows,
    }


def run_hype_vs_hiring(
    *,
    settings: Settings | None = None,
    skill_demand_path: Path = DEFAULT_PUBLIC_DATA_DIR / "mart_skill_demand.json",
    output_json_path: Path = DEFAULT_PUBLIC_DATA_DIR / "mart_hype_vs_hiring.json",
    client: httpx.Client | None = None,
) -> dict[str, Any]:
    """Generate mart_hype_vs_hiring.json from mart_skill_demand.json and public OSS APIs."""
    cfg = settings or get_settings()
    if not skill_demand_path.exists():
        raise FileNotFoundError(f"Missing skill demand JSON: {skill_demand_path}")

    fallback_items: dict[str, dict[str, Any]] = {}
    if output_json_path.exists():
        try:
            prev = json.loads(output_json_path.read_text(encoding="utf-8"))
            fallback_items = {
                str(row["canonical_skill"]): row
                for row in (prev.get("items") or [])
                if row.get("canonical_skill")
            }
        except Exception:
            fallback_items = {}

    skill_demand_payload = json.loads(skill_demand_path.read_text(encoding="utf-8"))
    payload = build_hype_vs_hiring_payload(
        skill_demand_payload,
        settings=cfg,
        client=client,
        fallback_items=fallback_items,
    )
    output_json_path.parent.mkdir(parents=True, exist_ok=True)
    output_json_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return payload


def main() -> None:
    """CLI entrypoint for standalone Hype vs. Hiring index refresh."""
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    res = run_hype_vs_hiring()
    logger.info(
        "Exported mart_hype_vs_hiring.json (%d tracked skills, rate_limited=%s)",
        res["tracked_skill_count"],
        res["github_rate_limited"],
    )


if __name__ == "__main__":
    main()
