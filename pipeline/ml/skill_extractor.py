"""Context-aware skill extraction engine grounded in config/skills_taxonomy.json.

Performs word/symbol-boundary matching with explicit disambiguation rules for short
or ambiguous aliases (C, R, Go, Spark, .NET, C++, Rust, Git, RAG) and is called
directly by the dbt Python model `int_job_skills.py`.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

DEFAULT_TAXONOMY_PATH = Path(__file__).resolve().parents[2] / "config" / "skills_taxonomy.json"


@dataclass(frozen=True, slots=True)
class SkillEntry:
    """Single canonical skill definition compiled for fast scanning."""

    canonical_skill: str
    category: str
    aliases: tuple[str, ...]
    context_rule: str | None
    patterns: tuple[tuple[str, re.Pattern[str]], ...]


def _compile_alias_pattern(alias: str, *, case_sensitive: bool = False) -> re.Pattern[str]:
    flags = 0 if case_sensitive else re.IGNORECASE
    escaped = re.escape(alias.strip())
    return re.compile(rf"(?<![A-Za-z0-9_+#.]){escaped}(?![A-Za-z0-9_+#]|\.(?=[A-Za-z0-9_]))", flags)


_C_FALSE_PHRASES = re.compile(
    r"\b(?:vitamin|series|section|plan|grade|part|schedule|usb|option|appendix)\s*[- ]?c\b"
    r"|\bc[- ]?(?:suite|level|corp|section)\b",
    re.IGNORECASE,
)
_C_LIST_PATTERN = re.compile(
    r"(?:\bC\s*/\s*C\+\+|\bC\+\+\s*/\s*C\b|\bC,\s*C\+\+|\bC\+\+,\s*C\b"
    r"|\bembedded\s+C\b|\bANSI\s+C\b|\bC\s+(?:and|or)\s+C\+\+)",
)
_C_TECH_CONTEXT = re.compile(
    r"\b(?:c\+\+|embedded|firmware|kernel|linux|compiler|posix|pointers|assembly|"
    r"rtos|microcontroller|systems programming|memory management|golang|rust)\b",
    re.IGNORECASE,
)

_R_EXCLUDE = re.compile(r"\bR\s*&\s*D\b|Ctrl\+R|\bToys\s+R\b", re.IGNORECASE)
_R_TECH_CONTEXT = re.compile(
    r"(?:\bR\s*/\s*Python\b|\bPython\s*/\s*R\b|\bR,\s*Python\b|\bPython,\s*R\b"
    r"|\bPython\s+(?:or|and)\s+R\b|\bR\s+(?:or|and)\s+Python\b"
    r"|\b(?:rstudio|tidyverse|ggplot|cran|shiny|r programming|r language|"
    r"biostatistics|statistical modeling|econometrics|sas|stata)\b)",
    re.IGNORECASE,
)

_GO_FALSE_PHRASES = re.compile(
    r"\b(?:go[- ]to[- ]market|go[- ]live|go\s+beyond|go\s+ahead|on\s+the\s+go|"
    r"way\s+to\s+go|good\s+to\s+go|ready\s+to\s+go|go\s+for\s+it|go\s+through)\b",
    re.IGNORECASE,
)
_GO_TECH_CONTEXT = re.compile(
    r"(?:\bgolang\b|\bGo\s*/|\b/\s*Go\b|\bGo,\s*(?:Python|Java|Rust|TypeScript|Node|C\+\+)"
    r"|\b(?:Python|Java|Rust|TypeScript|Node|C\+\+),\s*Go\b"
    r"|\b(?:goroutines?|gin|grpc|microservices|backend|kubernetes|docker|concurrency)\b)",
    re.IGNORECASE,
)

_SPARK_CONTEXT = re.compile(
    r"\b(?:apache spark|pyspark|data engineering|etl|elt|hadoop|databricks|kafka|"
    r"scala|flink|snowflake|bigquery|sql|airflow|data pipelines?|distributed computing|"
    r"spark streaming|hive|parquet|emr|big data)\b",
    re.IGNORECASE,
)

_DOTNET_CASE_PATTERN = re.compile(
    r"(?<![A-Za-z0-9_./-])\.NET(?:\s*(?:Core|Framework|\d+(?:\.\d+)?))?(?![A-Za-z0-9_])"
)
_DOTNET_EXPLICIT_PATTERN = re.compile(
    r"(?<![A-Za-z0-9_+#.])(?:dotnet|asp\.net|\.net\s+core|microsoft\s+\.net\s+framework)"
    r"(?![A-Za-z0-9_+#.])",
    re.IGNORECASE,
)

_RUST_CASE_PATTERN = re.compile(r"(?<![A-Za-z0-9_+#.])Rust(?![A-Za-z0-9_+#]|\.(?=[A-Za-z0-9_]))")
_RUST_TECH_CONTEXT = re.compile(
    r"\b(?:cargo|tokio|wasm|webassembly|c\+\+|golang|python|compiler|memory safety|"
    r"systems programming|linux|solana|substrate)\b",
    re.IGNORECASE,
)

_RAG_LONG_PATTERN = re.compile(
    r"\bretrieval[- ]augmented\s+generation\b",
    re.IGNORECASE,
)
_RAG_UPPER_PATTERN = re.compile(r"(?<![A-Za-z0-9_])RAG(?![A-Za-z0-9_])")
_RAG_CONTEXT = re.compile(
    r"\b(?:llm|llms|large language model|vector|embeddings?|langchain|llamaindex|"
    r"qdrant|pinecone|pgvector|weaviate|chroma|generative ai)\b",
    re.IGNORECASE,
)

_SAS_UPPER_PATTERN = re.compile(r"(?<![A-Za-z0-9_])SAS(?![A-Za-z0-9_])")
_C_STANDALONE = re.compile(r"(?<![A-Za-z0-9_+#.&-])C(?![A-Za-z0-9_+#&-]|\.(?=[A-Za-z0-9_]))")
_R_STANDALONE = re.compile(r"(?<![A-Za-z0-9_&+#.])R(?![A-Za-z0-9_&+#]|\.(?=[A-Za-z0-9_]))")
_GOLANG_PATTERN = re.compile(r"(?<![A-Za-z0-9_])golang(?![A-Za-z0-9_])", re.IGNORECASE)
_GO_STANDALONE = re.compile(r"(?<![A-Za-z0-9_+#.])Go(?![A-Za-z0-9_+#]|\.(?=[A-Za-z0-9_]))")
_SPARK_EXPLICIT = re.compile(r"\b(?:apache\s+spark|pyspark)\b", re.IGNORECASE)
_SPARK_STANDALONE = re.compile(r"(?<![A-Za-z0-9_])spark(?![A-Za-z0-9_])", re.IGNORECASE)
_CPP_SYMBOL_PATTERN = re.compile(
    r"(?<![A-Za-z0-9_+#.])C\+\+(?![A-Za-z0-9_+#]|\.(?=[A-Za-z0-9_]))", re.IGNORECASE
)
_CPP_WORD_PATTERN = re.compile(r"(?<![A-Za-z0-9_])cpp(?![A-Za-z0-9_])", re.IGNORECASE)
_GIT_WORD_PATTERN = re.compile(r"(?<![A-Za-z0-9_-])git(?![A-Za-z0-9_-])", re.IGNORECASE)
_GIT_HOST_PATTERN = re.compile(r"\b(?:github|gitlab)\b", re.IGNORECASE)


def _match_c(text: str, lower_text: str) -> bool:
    if "C" not in text and "c++" not in lower_text:
        return False
    cleaned = _C_FALSE_PHRASES.sub(" ", text)
    if _C_LIST_PATTERN.search(cleaned):
        return True
    return bool(_C_STANDALONE.search(cleaned) and _C_TECH_CONTEXT.search(cleaned))


def _match_r(text: str, _lower_text: str) -> bool:
    if "R" not in text:
        return False
    cleaned = _R_EXCLUDE.sub(" ", text)
    return bool(_R_STANDALONE.search(cleaned) and _R_TECH_CONTEXT.search(cleaned))


def _match_go(text: str, lower_text: str) -> bool:
    if "go" not in lower_text:
        return False
    if "golang" in lower_text and _GOLANG_PATTERN.search(text):
        return True
    if "Go" not in text:
        return False
    cleaned = _GO_FALSE_PHRASES.sub(" ", text)
    return bool(_GO_STANDALONE.search(cleaned) and _GO_TECH_CONTEXT.search(cleaned))


def _match_spark(text: str, lower_text: str) -> bool:
    if "spark" not in lower_text:
        return False
    if _SPARK_EXPLICIT.search(text):
        return True
    return bool(_SPARK_STANDALONE.search(text) and _SPARK_CONTEXT.search(text))


def _match_dotnet(text: str, lower_text: str) -> bool:
    if "net" not in lower_text:
        return False
    return bool(_DOTNET_EXPLICIT_PATTERN.search(text) or _DOTNET_CASE_PATTERN.search(text))


def _match_cpp(text: str, lower_text: str) -> bool:
    if "c++" not in lower_text and "cpp" not in lower_text:
        return False
    return bool(_CPP_SYMBOL_PATTERN.search(text) or _CPP_WORD_PATTERN.search(text))


def _match_rust(text: str, _lower_text: str) -> bool:
    if "Rust" not in text:
        return False
    return bool(_RUST_CASE_PATTERN.search(text) and _RUST_TECH_CONTEXT.search(text))


def _match_git(text: str, lower_text: str) -> bool:
    if "git" not in lower_text:
        return False
    return bool(_GIT_WORD_PATTERN.search(text) or _GIT_HOST_PATTERN.search(text))


def _match_rag(text: str, lower_text: str) -> bool:
    if "rag" not in lower_text and "retrieval" not in lower_text:
        return False
    if _RAG_LONG_PATTERN.search(text):
        return True
    return bool(_RAG_UPPER_PATTERN.search(text) and _RAG_CONTEXT.search(text))


def _match_sas(text: str, _lower_text: str) -> bool:
    if "SAS" not in text:
        return False
    return bool(_SAS_UPPER_PATTERN.search(text))


_CONTEXT_MATCHERS: dict[str, Callable[[str, str], bool]] = {
    "c": _match_c,
    "r": _match_r,
    "go": _match_go,
    "spark": _match_spark,
    "dotnet": _match_dotnet,
    "cpp": _match_cpp,
    "rust": _match_rust,
    "git": _match_git,
    "rag": _match_rag,
    "sas": _match_sas,
}


class SkillExtractor:
    """Extracts normalized canonical skills and categories from job titles and JDs."""

    def __init__(self, taxonomy_path: Path | str = DEFAULT_TAXONOMY_PATH) -> None:
        raw = json.loads(Path(taxonomy_path).read_text(encoding="utf-8"))
        entries: list[SkillEntry] = []
        for item in raw:
            aliases = tuple(item.get("aliases") or [item["canonical_skill"].lower()])
            rule = item.get("context_rule")
            if rule is None and item["canonical_skill"] == "SAS":
                rule = "sas"
            patterns = (
                tuple(
                    (alias.strip().lower(), _compile_alias_pattern(alias))
                    for alias in aliases
                    if alias.strip()
                )
                if rule is None
                else ()
            )
            entries.append(
                SkillEntry(
                    canonical_skill=item["canonical_skill"],
                    category=item["category"],
                    aliases=aliases,
                    context_rule=rule,
                    patterns=patterns,
                )
            )
        self.entries = tuple(entries)

    def extract(self, title: str | None, description: str | None = None) -> list[tuple[str, str]]:
        """Return sorted unique (canonical_skill, category) tuples found in text."""
        combined = "\n".join(part for part in (title or "", description or "") if part).strip()
        if not combined:
            return []
        lower_text = combined.lower()

        matches: list[tuple[str, str]] = []
        for entry in self.entries:
            if entry.context_rule is not None:
                matcher = _CONTEXT_MATCHERS.get(entry.context_rule)
                if matcher is not None and matcher(combined, lower_text):
                    matches.append((entry.canonical_skill, entry.category))
                continue
            for needle, pat in entry.patterns:
                if needle in lower_text and pat.search(combined):
                    matches.append((entry.canonical_skill, entry.category))
                    break

        matches.sort(key=lambda pair: pair[0].lower())
        return matches


@lru_cache(maxsize=2)
def get_skill_extractor(taxonomy_path: str | None = None) -> SkillExtractor:
    """Return a cached SkillExtractor instance."""
    path = Path(taxonomy_path) if taxonomy_path else DEFAULT_TAXONOMY_PATH
    return SkillExtractor(path)
