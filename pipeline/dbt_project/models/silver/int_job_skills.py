"""dbt Python model extracting normalized technical skills per deduped job."""

from __future__ import annotations

import os
from pathlib import Path

import pyarrow as pa

from pipeline.ml.skill_extractor import get_skill_extractor


def model(dbt, session):
    """Extract canonical skills per unique content_hash and expand across deduped jobs."""
    dbt.config(materialized="table")

    taxonomy_path = os.environ.get("TP_TAXONOMY_PATH")
    extractor = get_skill_extractor(taxonomy_path)

    desc_rows = dbt.ref("int_job_descriptions").project("content_hash, description_text").fetchall()
    job_rows = (
        dbt.ref("int_deduped_jobs")
        .project("source, source_job_id, title_raw, content_hash")
        .fetchall()
    )

    desc_by_hash = {row[0]: row[1] for row in desc_rows}
    # Cache by (title_raw, content_hash) so repeated titles/hashes parse once.
    cache: dict[tuple[str, str], list[tuple[str, str]]] = {}

    records: list[dict[str, str]] = []
    for source, source_job_id, title_raw, content_hash in job_rows:
        key = (title_raw or "", content_hash or "")
        skills = cache.get(key)
        if skills is None:
            skills = extractor.extract(title_raw, desc_by_hash.get(content_hash))
            cache[key] = skills
        for skill, category in skills:
            records.append(
                {
                    "source": str(source),
                    "source_job_id": str(source_job_id),
                    "canonical_skill": skill,
                    "skill_category": category,
                }
            )

    schema = pa.schema(
        [
            ("source", pa.string()),
            ("source_job_id", pa.string()),
            ("canonical_skill", pa.string()),
            ("skill_category", pa.string()),
        ]
    )
    # Use Path check cleanly if needed during static debugging
    _ = Path(__file__)
    return session.from_arrow(pa.Table.from_pylist(records, schema=schema))
