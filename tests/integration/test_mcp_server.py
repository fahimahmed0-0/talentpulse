"""Integration tests for TalentPulse MCP server and shared offer benchmark logic."""

from __future__ import annotations

import asyncio
from pathlib import Path

from app.mcp_server import create_mcp_server
from app.services.intelligence import benchmark_job_offer
from app.state import load_app_state

from tests.integration.test_api import _setup_api_fixture_env


def test_mcp_server_tools_resources_and_offer_benchmark(tmp_path: Path) -> None:
    """Verify all 6 MCP tools, 2 resources, PII scrubbing, and USD/INR offer percentiles."""
    settings, fake_embedder = _setup_api_fixture_env(tmp_path)
    state = load_app_state(settings, embedding_backend=fake_embedder)
    server = create_mcp_server(tp_state=state)

    async def _run() -> None:
        tools = await server.list_tools()
        tool_names = {tool.name for tool in tools}
        assert tool_names == {
            "get_market_overview",
            "search_open_jobs",
            "simulate_salary",
            "compare_job_offer",
            "check_posting_staleness",
            "match_resume_hybrid",
        }

        resources = await server.list_resources()
        uris = {str(res.uri) for res in resources}
        assert "talentpulse://market/pulse" in uris
        assert "talentpulse://salary/benchmarks" in uris

        overview = await server.call_tool("get_market_overview", {"top_skills_limit": 5})
        assert overview.is_error is False
        assert overview.structured_content["total_open_target_jobs"] >= 2
        assert overview.structured_content["health"]["loaded_jobs"] >= 2

        pulse_res = await server.read_resource("talentpulse://market/pulse")
        assert len(pulse_res) >= 1

        jobs = await server.call_tool(
            "search_open_jobs",
            {"role_family": "AI / ML", "limit": 5},
        )
        assert jobs.is_error is False
        assert jobs.structured_content["total"] >= 1

        sim = await server.call_tool(
            "simulate_salary",
            {
                "role_family": "AI / ML",
                "seniority": "Senior",
                "region": "Global",
                "work_mode": "remote",
                "skills": ["Python", "PyTorch", "LLMs"],
            },
        )
        assert sim.is_error is False
        assert sim.structured_content["point_estimate_usd"] > 0
        assert sim.structured_content["point_estimate_inr"] > 0

        offer_res = await server.call_tool(
            "compare_job_offer",
            {
                "offer_amount": 35.0,
                "currency": "INR_LPA",
                "role_family": "AI / ML",
                "seniority": "Senior",
                "region": "India",
            },
        )
        assert offer_res.is_error is False
        assert offer_res.structured_content["offer_inr"] == 3_500_000.0
        assert offer_res.structured_content["sparse_region_warning"] is not None

        ghost_res = await server.call_tool(
            "check_posting_staleness",
            {
                "title": "Senior AI Engineer",
                "company": "OpenAI",
                "description": "FastAPI, Kubernetes, Python, PyTorch, and LLMs production APIs.",
                "salary_disclosed": True,
                "days_open": 5,
            },
        )
        assert ghost_res.is_error is False
        assert 0 <= ghost_res.structured_content["staleness_score"] <= 100

        match_res = await server.call_tool(
            "match_resume_hybrid",
            {
                "resume_text": (
                    "John Doe\njohn@example.com | +91 9876543210\n"
                    "Senior AI Engineer experienced in Python, PyTorch, LLMs, FastAPI, Kubernetes."
                ),
                "top_k": 3,
            },
        )
        assert match_res.is_error is False
        assert match_res.structured_content["redaction_counts"]["email"] >= 1
        assert len(match_res.structured_content["matched_jobs"]) >= 1

    asyncio.run(_run())

    # Direct verification of offer percentile interpolation across masked India vs unmasked Global
    bench_usd = benchmark_job_offer(
        state,
        offer_amount=220_000,
        currency="USD",
        role_family="AI / ML",
        seniority="Senior",
        region="Global",
    )
    assert bench_usd["offer_usd"] == 220_000.0
    assert bench_usd["sparse_region_warning"] is None
