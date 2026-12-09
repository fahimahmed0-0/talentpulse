"""Optional local-only candidate skill discovery using zero-shot GLiNER NER.

Requires the optional ``discovery`` dependency group (``uv sync --group discovery``).
Designed strictly for offline human review of emerging unmapped skills; never imported
by daily CI ingestion or serving runtime.
"""

from __future__ import annotations

import json
import logging
from collections import Counter
from pathlib import Path
from typing import Any

import duckdb

from config.settings import Settings, get_settings
from pipeline.ml.skill_extractor import DEFAULT_TAXONOMY_PATH

logger = logging.getLogger(__name__)


def discover_unmapped_skills(
    *,
    settings: Settings | None = None,
    taxonomy_path: Path = DEFAULT_TAXONOMY_PATH,
    sample_limit: int = 200,
    min_frequency: int = 5,
    output_path: Path = Path("data/artifacts/discovered_skill_candidates.json"),
) -> list[dict[str, Any]]:
    """Run GLiNER NER over sampled JDs to surface technical terms missing from taxonomy."""
    try:
        from gliner import GLiNER
    except ImportError as exc:
        raise RuntimeError(
            "GLiNER is not installed. Run `uv sync --group discovery` to use local discovery."
        ) from exc

    cfg = settings or get_settings()
    raw_taxonomy = json.loads(taxonomy_path.read_text(encoding="utf-8"))
    known_aliases = {
        alias.strip().lower()
        for entry in raw_taxonomy
        for alias in entry.get("aliases", [entry["canonical_skill"].lower()])
    }
    known_aliases.update(entry["canonical_skill"].strip().lower() for entry in raw_taxonomy)

    con = duckdb.connect(str(cfg.duckdb_path), read_only=True)
    try:
        rows = con.execute(
            f"""
            SELECT DISTINCT d.description_text
            FROM main.int_deduped_jobs AS j
            INNER JOIN main.int_job_descriptions AS d
                ON j.content_hash = d.content_hash
            WHERE j.is_open = true
              AND d.description_text IS NOT NULL
            LIMIT {int(sample_limit)}
            """
        ).fetchall()
    finally:
        con.close()

    model = GLiNER.from_pretrained("urchade/gliner_small-v2.1")
    labels = ["programming language", "software framework", "cloud service", "database", "AI tool"]
    counts: Counter[str] = Counter()

    for (desc,) in rows:
        snippet = " ".join(str(desc).split())[:1500]
        entities = model.predict_entities(snippet, labels, threshold=0.55)
        for ent in entities:
            term = ent["text"].strip()
            if len(term) < 2 or len(term) > 40:
                continue
            if term.lower() not in known_aliases:
                counts[term] += 1

    candidates = [
        {"candidate_term": term, "sample_count": cnt}
        for term, cnt in counts.most_common()
        if cnt >= min_frequency
    ]
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(candidates, indent=2), encoding="utf-8")
    return candidates


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    results = discover_unmapped_skills()
    print(f"Discovered {len(results)} candidate unmapped skills")
