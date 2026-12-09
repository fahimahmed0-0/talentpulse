"""Skill co-occurrence graph using NPMI edge weights and Louvain communities.

Constructs a capped (<= 300 nodes) undirected co-occurrence graph across open jobs,
detects skill ecosystems via ``networkx.community.louvain_communities(seed=42)``,
computes distance-weighted betweenness centrality, and writes
``frontend/public/data/mart_skill_graph.json``.
"""

from __future__ import annotations

import itertools
import json
import math
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import duckdb
import networkx as nx
import pandas as pd

from config.settings import Settings, get_settings


def build_skill_graph_payload(
    df_job_skills: pd.DataFrame,
    *,
    skill_stats: dict[str, dict[str, Any]] | None = None,
    min_co_occurrence: int = 5,
    max_nodes: int = 300,
    seed: int = 42,
) -> dict[str, Any]:
    """Build NPMI + Louvain skill co-occurrence graph JSON payload from job-skill pairs."""
    if df_job_skills.empty:
        return {
            "generated_at": datetime.now(tz=UTC).isoformat(),
            "min_co_occurrence": min_co_occurrence,
            "node_count": 0,
            "edge_count": 0,
            "community_count": 0,
            "nodes": [],
            "links": [],
        }

    # Deduplicate (source, source_job_id, canonical_skill) cleanly.
    job_to_skills: dict[tuple[str, str], set[str]] = {}
    fallback_categories: dict[str, str] = {}
    for row in df_job_skills.itertuples(index=False):
        key = (str(row.source), str(row.source_job_id))
        skill = str(row.canonical_skill)
        job_to_skills.setdefault(key, set()).add(skill)
        if hasattr(row, "skill_category") and row.skill_category:
            fallback_categories.setdefault(skill, str(row.skill_category))

    n_jobs = len(job_to_skills)
    if n_jobs == 0:
        return {
            "generated_at": datetime.now(tz=UTC).isoformat(),
            "min_co_occurrence": min_co_occurrence,
            "node_count": 0,
            "edge_count": 0,
            "community_count": 0,
            "nodes": [],
            "links": [],
        }

    skill_counts: Counter[str] = Counter()
    for skills in job_to_skills.values():
        for skill in skills:
            skill_counts[skill] += 1

    allowed_skills = {skill for skill, _ in skill_counts.most_common(max_nodes)}

    pair_counts: Counter[tuple[str, str]] = Counter()
    for skills in job_to_skills.values():
        filtered = sorted(s for s in skills if s in allowed_skills)
        if len(filtered) < 2:
            continue
        for left, right in itertools.combinations(filtered, 2):
            pair_counts[(left, right)] += 1

    graph = nx.Graph()
    for (left, right), co_count in pair_counts.items():
        if co_count < min_co_occurrence:
            continue
        p_xy = co_count / n_jobs
        p_x = skill_counts[left] / n_jobs
        p_y = skill_counts[right] / n_jobs
        if p_xy <= 0 or p_x <= 0 or p_y <= 0:
            continue
        pmi = math.log(p_xy / (p_x * p_y))
        denom = -math.log(p_xy) if p_xy < 1.0 - 1e-12 else 1.0
        npmi = pmi / denom if denom > 0 else 0.0
        if npmi <= 0.0:
            continue
        npmi_clamped = min(1.0, npmi)
        graph.add_edge(
            left,
            right,
            weight=round(npmi_clamped, 4),
            distance=max(0.05, 1.0 - npmi_clamped),
            co_count=int(co_count),
        )

    if graph.number_of_nodes() == 0:
        return {
            "generated_at": datetime.now(tz=UTC).isoformat(),
            "min_co_occurrence": min_co_occurrence,
            "node_count": 0,
            "edge_count": 0,
            "community_count": 0,
            "nodes": [],
            "links": [],
        }

    raw_communities = nx.community.louvain_communities(graph, weight="weight", seed=seed)
    ordered_communities = sorted(
        raw_communities,
        key=lambda comm: (-sum(skill_counts[s] for s in comm), sorted(comm)[0]),
    )
    node_cluster: dict[str, int] = {}
    for cluster_idx, members in enumerate(ordered_communities):
        for skill in members:
            node_cluster[skill] = cluster_idx

    centrality = nx.betweenness_centrality(graph, weight="distance")
    stats_lookup = skill_stats or {}

    nodes: list[dict[str, Any]] = []
    for skill in sorted(graph.nodes(), key=lambda s: (-skill_counts[s], s.lower())):
        meta = stats_lookup.get(skill, {})
        nodes.append(
            {
                "id": skill,
                "label": skill,
                "category": str(
                    meta.get("skill_category") or fallback_categories.get(skill, "Other")
                ),
                "job_count": int(meta.get("job_count") or skill_counts[skill]),
                "median_salary_usd": meta.get("median_salary_usd"),
                "cluster": node_cluster.get(skill, 0),
                "centrality": round(float(centrality.get(skill, 0.0)), 4),
                "degree": int(graph.degree(skill)),
            }
        )

    links: list[dict[str, Any]] = [
        {
            "source": u,
            "target": v,
            "co_count": int(data["co_count"]),
            "npmi": float(data["weight"]),
        }
        for u, v, data in sorted(
            graph.edges(data=True),
            key=lambda item: (-item[2]["weight"], -item[2]["co_count"], item[0], item[1]),
        )
    ]

    return {
        "generated_at": datetime.now(tz=UTC).isoformat(),
        "min_co_occurrence": int(min_co_occurrence),
        "n_jobs_with_skills": n_jobs,
        "node_count": len(nodes),
        "edge_count": len(links),
        "community_count": len(ordered_communities),
        "nodes": nodes,
        "links": links,
    }


def run_skill_graph(
    *,
    settings: Settings | None = None,
    output_json_path: Path = Path("frontend/public/data/mart_skill_graph.json"),
    min_co_occurrence: int = 5,
    max_nodes: int = 300,
) -> dict[str, Any]:
    """Build skill co-occurrence graph from open DuckDB jobs and export JSON."""
    cfg = settings or get_settings()
    con = duckdb.connect(str(cfg.duckdb_path), read_only=True)
    try:
        df_skills = con.execute(
            """
            SELECT k.source, k.source_job_id, k.canonical_skill, k.skill_category
            FROM main.int_job_skills AS k
            INNER JOIN main.int_deduped_jobs AS j
                ON k.source = j.source
                AND k.source_job_id = j.source_job_id
            WHERE j.is_open = true
            """
        ).df()

        demand_rows = con.execute(
            """
            SELECT canonical_skill, skill_category, job_count, median_salary_usd
            FROM main.mart_skill_demand
            """
        ).fetchall()
    finally:
        con.close()

    skill_stats = {
        str(r[0]): {
            "skill_category": str(r[1]),
            "job_count": int(r[2]),
            "median_salary_usd": float(r[3]) if r[3] is not None else None,
        }
        for r in demand_rows
    }

    payload = build_skill_graph_payload(
        df_skills,
        skill_stats=skill_stats,
        min_co_occurrence=min_co_occurrence,
        max_nodes=max_nodes,
    )
    output_json_path.parent.mkdir(parents=True, exist_ok=True)
    output_json_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return payload


if __name__ == "__main__":
    summary = run_skill_graph()
    print(
        f"Skill graph built: {summary['node_count']} nodes, "
        f"{summary['edge_count']} edges, {summary['community_count']} communities"
    )
