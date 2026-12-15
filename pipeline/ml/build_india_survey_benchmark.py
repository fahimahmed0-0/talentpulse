"""Build empirical India INR compensation quantiles from Stack Overflow Developer Survey (ODbL 1.0).

Reads the official Stack Overflow Developer Survey CSV (streaming download or local CSV path)
and writes only aggregated, sample-guarded (`MIN_SEGMENT_N = 30`) LPA quantiles into
`frontend/public/data/india_survey_benchmark.json`. Zero individual survey rows are committed.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import tempfile
import urllib.request
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from config.settings import get_settings

DEFAULT_SURVEY_YEAR = 2026
DEFAULT_SURVEY_CSV_URL = (
    "https://github.com/StackExchange/Survey/raw/refs/heads/main/"
    "packages/archive/2026/survey_results_public.csv"
)
DEFAULT_OUTPUT_PATH = Path("frontend/public/data/india_survey_benchmark.json")
DEFAULT_MIN_SEGMENT_N = 30

# Restrict annual INR self-reports to [₹1L, ₹5 Cr] so monthly entries and typos are excluded.
MIN_ANNUAL_INR = 100_000.0
MAX_ANNUAL_INR = 50_000_000.0

EXPERIENCE_BUCKETS: tuple[tuple[str, float, float], ...] = (
    ("0-2 yrs (Entry / Junior)", 0.0, 2.0),
    ("3-5 yrs (Mid-level)", 2.0, 5.0),
    ("6-10 yrs (Senior)", 5.0, 10.0),
    ("11+ yrs (Staff / Lead)", 10.0, math.inf),
)

TRACK_ORDER: tuple[str, ...] = ("SWE / Full-Stack", "Data / Cloud", "AI / ML")


def _quantile(values: list[float], q: float) -> float:
    ordered = sorted(values)
    if not ordered:
        raise ValueError("Cannot compute quantile of empty sequence")
    idx = q * (len(ordered) - 1)
    lo = int(math.floor(idx))
    hi = int(math.ceil(idx))
    if lo == hi:
        return ordered[lo]
    return ordered[lo] * (hi - idx) + ordered[hi] * (idx - lo)


def _classify_track(role_raw: str) -> str | None:
    role = role_raw.lower()
    if "ai/ml" in role or "scientist" in role:
        return "AI / ML"
    if any(
        tok in role
        for tok in (
            "data engineer",
            "devops",
            "cloud",
            "infrastructure",
            "sre",
            "architect",
            "database",
        )
    ):
        return "Data / Cloud"
    if any(
        tok in role
        for tok in (
            "full-stack",
            "back-end",
            "front-end",
            "mobile",
            "embedded",
            "desktop",
            "game",
            "qa",
        )
    ):
        return "SWE / Full-Stack"
    return None


def _classify_experience(exp_raw: str) -> str | None:
    try:
        years = float(exp_raw)
    except (TypeError, ValueError):
        return None
    if years < 0 or not math.isfinite(years):
        return None
    for label, lower, upper in EXPERIENCE_BUCKETS:
        if lower == 0.0 and years <= upper:
            return label
        if lower < years <= upper:
            return label
    return None


def _summarize_bucket(label: str, lpa_values: list[float], min_n: int) -> dict[str, Any]:
    n = len(lpa_values)
    masked = n < min_n
    if masked:
        return {
            "segment": label,
            "n_responses": n,
            "masked": True,
            "p25_lpa": None,
            "p50_lpa": None,
            "p75_lpa": None,
        }
    return {
        "segment": label,
        "n_responses": n,
        "masked": False,
        "p25_lpa": round(_quantile(lpa_values, 0.25), 1),
        "p50_lpa": round(_quantile(lpa_values, 0.50), 1),
        "p75_lpa": round(_quantile(lpa_values, 0.75), 1),
    }


def compute_india_survey_benchmark(
    csv_path: Path,
    *,
    survey_year: int = DEFAULT_SURVEY_YEAR,
    source_url: str = DEFAULT_SURVEY_CSV_URL,
    min_segment_n: int = DEFAULT_MIN_SEGMENT_N,
) -> dict[str, Any]:
    """Compute sample-guarded India INR LPA quantiles from a Stack Overflow Survey CSV."""
    overall_lpa: list[float] = []
    exp_groups: dict[str, list[float]] = {label: [] for label, _, _ in EXPERIENCE_BUCKETS}
    track_groups: dict[str, list[float]] = {track: [] for track in TRACK_ORDER}
    total_india_employed = 0

    with csv_path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        for row in reader:
            if row.get("Country") != "India":
                continue
            employment = (row.get("Employment") or "").lower()
            if "employed" not in employment or "not employed" in employment:
                continue
            total_india_employed += 1

            currency = row.get("Currency") or ""
            if not currency.startswith("INR"):
                continue
            comp_raw = row.get("Compensation") or row.get("CompTotal") or ""
            try:
                comp_inr = float(comp_raw)
            except ValueError:
                continue
            if not (MIN_ANNUAL_INR <= comp_inr <= MAX_ANNUAL_INR):
                continue

            lpa = comp_inr / 100_000.0
            overall_lpa.append(lpa)

            exp_label = _classify_experience(row.get("WorkExp") or row.get("YearsCodePro") or "")
            if exp_label is not None:
                exp_groups[exp_label].append(lpa)

            track_label = _classify_track(row.get("Role") or row.get("DevType") or "")
            if track_label is not None:
                track_groups[track_label].append(lpa)

    return {
        "generated_at": datetime.now(tz=UTC).isoformat(),
        "source_name": f"Stack Overflow Developer Survey {survey_year}",
        "source_url": f"https://survey.stackoverflow.co/{survey_year}/",
        "archive_csv_url": source_url,
        "license": "ODbL 1.0",
        "license_url": "https://opendatacommons.org/licenses/odbl/1-0/",
        "survey_year": survey_year,
        "min_segment_n": min_segment_n,
        "total_india_employed": total_india_employed,
        "overall": _summarize_bucket("All Employed India Developers", overall_lpa, min_segment_n),
        "by_experience": [
            _summarize_bucket(label, exp_groups[label], min_segment_n)
            for label, _, _ in EXPERIENCE_BUCKETS
        ],
        "by_track": [
            _summarize_bucket(track, track_groups[track], min_segment_n) for track in TRACK_ORDER
        ],
        "methodology_note": (
            "Self-reported annual INR compensation from employed India developers reporting INR "
            "between Rs 1 LPA and Rs 500 LPA (5 Cr) to exclude monthly entries and outliers. "
            "Slices below min_segment_n=30 are masked rather than estimated."
        ),
    }


def _download_csv(url: str, destination: Path) -> None:
    req = urllib.request.Request(url, headers={"User-Agent": "TalentPulse/1.0"})
    with urllib.request.urlopen(req, timeout=120) as resp:
        destination.write_bytes(resp.read())


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Build India survey benchmark JSON.")
    parser.add_argument("--input", type=Path, default=None, help="Optional local SO survey CSV")
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT_PATH, help="Output JSON path")
    parser.add_argument("--year", type=int, default=DEFAULT_SURVEY_YEAR)
    parser.add_argument("--url", type=str, default=DEFAULT_SURVEY_CSV_URL)
    args = parser.parse_args(argv)

    args.output.parent.mkdir(parents=True, exist_ok=True)
    min_n = get_settings().MIN_SEGMENT_N
    if args.input is not None:
        payload = compute_india_survey_benchmark(
            args.input,
            survey_year=args.year,
            source_url=args.url,
            min_segment_n=min_n,
        )
    else:
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_csv = Path(tmp_dir) / "survey.csv"
            _download_csv(args.url, tmp_csv)
            payload = compute_india_survey_benchmark(
                tmp_csv,
                survey_year=args.year,
                source_url=args.url,
                min_segment_n=min_n,
            )

    args.output.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(f"Wrote {args.output} (overall n={payload['overall']['n_responses']})")


if __name__ == "__main__":
    main()
