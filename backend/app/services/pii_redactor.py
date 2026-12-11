"""Privacy-first PII redactor applied before any resume or text touches LLM calls or logs.

Removes candidate names (first-line heuristic and explicit labels), email addresses,
phone numbers (including +91 India formats), personal/profile URLs, and street addresses.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_URL_RE = re.compile(
    r"(?:https?://|www\.)[^\s<>()\"'\]]+"
    r"|\b(?:linkedin\.com/in|github\.com|gitlab\.com)/[A-Za-z0-9_.-]+/?"
    r"|\b(?:linkedin|github|gitlab)\s*:\s*(?:in/|u/)?@?[A-Za-z0-9][A-Za-z0-9_.-]{1,60}",
    re.IGNORECASE,
)
_PHONE_RE = re.compile(
    r"(?:"
    r"\(?\+91\)?[\s.-]?(?:\d[\s.-]?){10}"
    r"|\(?\+\d{1,3}\)?[\s.-]?\(?\d{2,5}\)?[\s.-]?\d{3,5}[\s.-]?\d{4,5}"
    r"|\(\d{3}\)[\s.-]?\d{3}[\s.-]?\d{4}"
    r"|\b\d{3}[\s.-]\d{3}[\s.-]\d{4}\b"
    r"|\b0?[6-9]\d{9}\b"
    r")"
)
_STREET_ADDRESS_RE = re.compile(
    r"(?:"
    r"\b\d{1,5}[A-Za-z]?[ \t]+[A-Za-z0-9. \t,'-]{2,45}?"
    r"\b(?:Street|St\.?|Road|Rd\.?|Avenue|Ave\.?|Boulevard|Blvd\.?|Lane|Ln\.?|"
    r"Drive|Dr\.?|Court|Ct\.?|Way|Layout|Nagar|Colony|Marg)\b(?:[^\n;|]{0,40})"
    r"|\b(?:Flat|Apt\.?|Apartment|House|Plot|Sector|Phase)"
    r"[ \t]*(?:No\.?[ \t]*)?#?[A-Za-z0-9-]+"
    r"(?:[^\n;|]{0,45})"
    r")",
    re.IGNORECASE,
)
_NAMED_ROAD_ADDRESS_RE = re.compile(
    r"\b(?:[A-Z][A-Za-z0-9.'-]{1,20}[ \t]+){1,3}"
    r"(?:Road|Rd\.?|Street|St\.?|Avenue|Ave\.?|Marg|Nagar|Colony|Layout|Vihar|Enclave|Lane|Ln\.?)"
    r"\b(?:[^\n;|]{0,55})"
)
_WARD_ADDRESS_RE = re.compile(
    r"\bWard[ \t]*(?:No\.?[ \t]*)?#?\d+[A-Za-z0-9-]*(?:[^\n;|]{0,45})",
    re.IGNORECASE,
)
_PIN_ZIP_RE = re.compile(
    r"(?<=[,\s-])(?:[1-8]\d{5}|\d{5}(?:-\d{4})?)\b"
    r"(?=(?:\s*(?:,|\n|$|\(|\bIndia\b|\bUSA\b)))",
    re.IGNORECASE,
)
_EXPLICIT_NAME_RE = re.compile(
    r"(?im)^(name|candidate)\s*:\s*([A-Z][A-Za-z.'-]+(?:\s+[A-Z][A-Za-z.'-]+){0,3})\s*$"
)

_NON_NAME_WORDS = {
    "ai",
    "ml",
    "llm",
    "llms",
    "software",
    "engineer",
    "developer",
    "analyst",
    "scientist",
    "architect",
    "manager",
    "director",
    "intern",
    "junior",
    "senior",
    "staff",
    "principal",
    "lead",
    "full",
    "stack",
    "fullstack",
    "backend",
    "frontend",
    "data",
    "cloud",
    "devops",
    "sre",
    "summary",
    "profile",
    "resume",
    "curriculum",
    "vitae",
    "experience",
    "skills",
    "education",
    "projects",
    "objective",
    "remote",
    "india",
    "global",
    "python",
    "react",
    "typescript",
    "sql",
    "aws",
}


@dataclass(frozen=True, slots=True)
class RedactionResult:
    """Sanitized text together with counts of redacted PII categories."""

    redacted_text: str
    counts: dict[str, int]
    detected_names: tuple[str, ...] = ()

    @property
    def total_redactions(self) -> int:
        """Total count of all replaced PII spans."""
        return sum(self.counts.values())


def _looks_like_person_name(line: str) -> str | None:
    """Return candidate full-name substring if the header line resembles a person's name."""
    candidate = re.split(r"[|•,/]", line.strip(), maxsplit=1)[0].strip()
    if not candidate or len(candidate) > 48:
        return None
    words = candidate.split()
    if not (1 <= len(words) <= 4):
        return None
    lower_words = {w.strip(".").lower() for w in words}
    if lower_words & _NON_NAME_WORDS:
        return None
    for word in words:
        if not re.fullmatch(r"[A-Za-z][A-Za-z.'-]*", word):
            return None
        if not (word[0].isupper() or word.isupper()):
            return None
    if len(words) == 1 and len(words[0]) < 3:
        return None
    return candidate


def redact_pii(
    text: str,
    *,
    extra_names: tuple[str, ...] | list[str] | None = None,
) -> RedactionResult:
    """Strip names, emails, phones, URLs, and addresses from resume/chat text."""
    if not text:
        return RedactionResult(
            redacted_text="",
            counts={"name": 0, "email": 0, "phone": 0, "url": 0, "address": 0},
            detected_names=(),
        )

    counts = {"name": 0, "email": 0, "phone": 0, "url": 0, "address": 0}
    working = text

    def _sub_counter(pattern: re.Pattern[str], repl: str, key: str, src: str) -> str:
        updated, n = pattern.subn(repl, src)
        counts[key] += n
        return updated

    detected_names: list[str] = list(extra_names or ())

    # 1. Explicit "Name: Jane Doe" lines
    def _replace_explicit_name(match: re.Match[str]) -> str:
        counts["name"] += 1
        detected_names.append(match.group(2).strip())
        return f"{match.group(1)}: [CANDIDATE_NAME]"

    working = _EXPLICIT_NAME_RE.sub(_replace_explicit_name, working)

    # 2. First-line header name heuristic (only checks first 2 non-empty lines)
    lines = working.splitlines()
    checked_non_empty = 0
    for idx, line in enumerate(lines):
        stripped = line.strip()
        if not stripped:
            continue
        checked_non_empty += 1
        if "[CANDIDATE_NAME]" in stripped:
            break
        if _EMAIL_RE.search(stripped) or _URL_RE.search(stripped):
            name_part = _looks_like_person_name(stripped)
            if name_part:
                detected_names.append(name_part)
                lines[idx] = line.replace(name_part, "[CANDIDATE_NAME]", 1)
                counts["name"] += 1
                break
        elif checked_non_empty == 1:
            name_part = _looks_like_person_name(stripped)
            if name_part:
                detected_names.append(name_part)
                lines[idx] = line.replace(name_part, "[CANDIDATE_NAME]", 1)
                counts["name"] += 1
                break
        if checked_non_empty >= 2:
            break

    working = "\n".join(lines)
    for full_name in dict.fromkeys(detected_names):
        if len(full_name.strip()) >= 3:
            name_pat = re.compile(rf"\b{re.escape(full_name.strip())}\b", re.IGNORECASE)
            working, extra_n = name_pat.subn("[CANDIDATE_NAME]", working)
            counts["name"] += extra_n

    # 3. URLs first (prevents URL path IDs/ports from triggering phone/address patterns)
    working = _sub_counter(_URL_RE, "[URL]", "url", working)
    # 4. Emails
    working = _sub_counter(_EMAIL_RE, "[EMAIL]", "email", working)
    # 5. Phones (+91, international, US, Indian 10-digit)
    working = _sub_counter(_PHONE_RE, "[PHONE]", "phone", working)
    # 6. Street addresses and postal PIN/ZIP codes
    working = _sub_counter(_STREET_ADDRESS_RE, "[ADDRESS]", "address", working)
    working = _sub_counter(_NAMED_ROAD_ADDRESS_RE, "[ADDRESS]", "address", working)
    working = _sub_counter(_WARD_ADDRESS_RE, "[ADDRESS]", "address", working)
    working = _sub_counter(_PIN_ZIP_RE, "[PIN]", "address", working)

    return RedactionResult(
        redacted_text=working,
        counts=counts,
        detected_names=tuple(dict.fromkeys(detected_names)),
    )
