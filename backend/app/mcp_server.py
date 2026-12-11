"""Model Context Protocol (MCP) server exposing TalentPulse market intelligence tools.

Wraps the exact same in-memory AppState and pure domain services used by FastAPI
so AI assistants (Claude Desktop, Cursor, Antigravity, Codex) can search open jobs,
run GroupKFold salary simulations, benchmark offers against P10-P90 distributions,
inspect posting staleness, and match resumes with strict in-RAM PII redaction.
"""

from __future__ import annotations

import json
import logging
import sys
from functools import lru_cache
from typing import Any

from mcp.server.mcpserver import MCPServer
from mcp_types import ToolAnnotations

from app.services.intelligence import (
    benchmark_job_offer,
    get_health_payload,
    get_market_summary_payload,
    query_jobs_catalog,
    run_ghost_analysis,
    run_resume_matching,
    run_salary_simulation,
)
from app.state import AppState, load_app_state
from config.settings import get_settings

READ_ONLY_ANNOTATIONS = ToolAnnotations(
    readOnlyHint=True,
    destructiveHint=False,
    idempotentHint=True,
    openWorldHint=False,
)


@lru_cache(maxsize=1)
def _load_default_state() -> AppState:
    return load_app_state(get_settings())


def create_mcp_server(tp_state: AppState | None = None) -> MCPServer:
    """Create configured TalentPulse MCPServer instance reusing shared domain logic."""
    mcp = MCPServer(
        name="talentpulse",
        title="TalentPulse Career Intelligence",
        description=(
            "Honest statistical job market telemetry, company-grouped compensation bands, "
            "offer benchmarking, posting staleness checks, and privacy-first resume matching."
        ),
        version="0.1.0",
    )

    def _state() -> AppState:
        return tp_state if tp_state is not None else _load_default_state()

    @mcp.tool(
        description=(
            "Return live market overview: open job volume, regional pay-disclosure rates "
            "(Global vs masked India n<30), FX rate, source health, and top skills."
        ),
        annotations=READ_ONLY_ANNOTATIONS,
    )
    def get_market_overview(top_skills_limit: int = 15) -> dict[str, Any]:
        tp = _state()
        clamped = max(1, min(50, top_skills_limit))
        summary = get_market_summary_payload(tp, top_skills_limit=clamped)
        summary["health"] = get_health_payload(tp)
        return summary

    @mcp.tool(
        description=(
            "Query normalized active open tech postings (derived metadata only, zero raw JD "
            "text) across title/company, track, region, seniority, work mode, and skill."
        ),
        annotations=READ_ONLY_ANNOTATIONS,
    )
    def search_open_jobs(
        query: str | None = None,
        role_family: str | None = None,
        region: str | None = None,
        seniority: str | None = None,
        work_mode: str | None = None,
        skill: str | None = None,
        limit: int = 15,
    ) -> dict[str, Any]:
        clamped_limit = max(1, min(50, limit))
        total, items = query_jobs_catalog(
            _state(),
            q=query,
            region=region,
            role_family=role_family,
            seniority=seniority,
            work_mode=work_mode,
            skill=skill,
            limit=clamped_limit,
            offset=0,
        )
        return {"total": total, "returned": len(items), "items": items}

    @mcp.tool(
        description=(
            "Simulate compensation range (USD & INR) using the LightGBM GroupKFold model "
            "and return SHAP/ridge skill associations framed as statistical association."
        ),
        annotations=READ_ONLY_ANNOTATIONS,
    )
    def simulate_salary(
        role_family: str = "AI / ML",
        seniority: str = "Senior",
        region: str = "Global",
        work_mode: str = "remote",
        skills: list[str] | None = None,
    ) -> dict[str, Any]:
        return run_salary_simulation(
            _state(),
            role_family=role_family,
            seniority=seniority,
            region=region,
            work_mode=work_mode,
            skills=(skills or [])[:25],
        )

    @mcp.tool(
        description=(
            "Benchmark a job offer in USD, INR, or INR_LPA against disclosed segment P10-P90 "
            "quantiles, computing percentile rank, gap to median/P75, and sparse-region warnings."
        ),
        annotations=READ_ONLY_ANNOTATIONS,
    )
    def compare_job_offer(
        offer_amount: float,
        currency: str = "USD",
        role_family: str = "AI / ML",
        seniority: str = "Senior",
        region: str = "Global",
    ) -> dict[str, Any]:
        return benchmark_job_offer(
            _state(),
            offer_amount=offer_amount,
            currency=currency,
            role_family=role_family,
            seniority=seniority,
            region=region,
        )

    @mcp.tool(
        description=(
            "Score a job description (0-100 staleness/vagueness signals), extract tech skills, "
            "and check whether the role appears in active employer ATS history."
        ),
        annotations=READ_ONLY_ANNOTATIONS,
    )
    def check_posting_staleness(
        title: str,
        description: str,
        company: str | None = None,
        salary_disclosed: bool = False,
        days_open: int = 0,
        repost_count: int = 0,
    ) -> dict[str, Any]:
        return run_ghost_analysis(
            _state(),
            title=title,
            description=description,
            company=company,
            salary_disclosed=salary_disclosed,
            days_open=days_open,
            repost_count=repost_count,
        )

    @mcp.tool(
        description=(
            "Scrub candidate PII in RAM, extract skills, match open jobs via Hybrid RRF "
            "(FastEmbed + BM25 + Skill-Cosine), and rank high-leverage skill gaps."
        ),
        annotations=READ_ONLY_ANNOTATIONS,
    )
    def match_resume_hybrid(
        resume_text: str,
        role_family: str | None = None,
        region: str | None = None,
        work_mode: str | None = None,
        seniority: str | None = None,
        top_k: int = 6,
    ) -> dict[str, Any]:
        clamped_k = max(1, min(15, top_k))
        redaction, skills, inferred_role, matched_jobs, skill_gaps = run_resume_matching(
            tp=_state(),
            raw_text=resume_text[:30_000],
            region=region,
            role_family=role_family,
            work_mode=work_mode,
            seniority=seniority,
            top_k=clamped_k,
        )
        return {
            "redaction_counts": redaction.counts,
            "extracted_skills": skills,
            "target_role_family": inferred_role,
            "matched_jobs": matched_jobs,
            "skill_gaps": skill_gaps,
        }

    @mcp.resource(
        "talentpulse://market/pulse",
        name="market_pulse_snapshot",
        title="TalentPulse Market Pulse JSON",
        description="Latest aggregated market counts, regional disclosure rates, and daily FX.",
        mime_type="application/json",
    )
    def market_pulse_resource() -> str:
        return json.dumps(_state().market_pulse, indent=2)

    @mcp.resource(
        "talentpulse://salary/benchmarks",
        name="salary_model_benchmarks",
        title="TalentPulse GroupKFold Benchmarks & Quantiles",
        description="Evaluated Ridge vs LightGBM CV scores and empirical P10-P90 baselines.",
        mime_type="application/json",
    )
    def salary_benchmarks_resource() -> str:
        return json.dumps(_state().salary_meta, indent=2)

    return mcp


def main() -> None:
    """Run TalentPulse MCP server over stdio with logging pinned strictly to stderr."""
    logging.basicConfig(
        stream=sys.stderr,
        level=logging.WARNING,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    server = create_mcp_server()
    server.run(transport="stdio")


if __name__ == "__main__":
    main()
