"""Unit tests for privacy-first resume PII redaction."""

from __future__ import annotations

from app.services.pii_redactor import redact_pii


def test_redact_pii_removes_personal_identifiers_and_preserves_tech_terms() -> None:
    """Verify name, email, +91/US phones, URLs, and street addresses are scrubbed cleanly."""
    raw = (
        "Rohan Verma\n"
        "Bengaluru, India | +91-9876543210 | rohan.verma@gmail.com\n"
        "https://linkedin.com/in/rohan-verma | https://github.com/rohanverma\n"
        "42 MG Road, Indiranagar, Bengaluru, 560038\n\n"
        "SUMMARY\n"
        "Senior Engineer (2022 - 2026) building Node.js, C++, React, and Python ML APIs.\n"
        "Previously targeted $185,000 comp band using FastAPI and PostgreSQL.\n"
        "Alternate contact: (415) 555-0192. Reach Rohan Verma anytime."
    )
    res = redact_pii(raw)
    cleaned = res.redacted_text

    assert "Rohan Verma" not in cleaned
    assert "rohan.verma@gmail.com" not in cleaned
    assert "9876543210" not in cleaned
    assert "555-0192" not in cleaned
    assert "linkedin.com" not in cleaned
    assert "github.com" not in cleaned
    assert "42 MG Road" not in cleaned
    assert "560038" not in cleaned

    assert "[CANDIDATE_NAME]" in cleaned
    assert "[EMAIL]" in cleaned
    assert "[PHONE]" in cleaned
    assert "[URL]" in cleaned
    assert "[ADDRESS]" in cleaned

    # Technical identifiers and metrics remain intact
    for token in ("Node.js", "C++", "React", "Python", "FastAPI", "2022 - 2026", "$185,000"):
        assert token in cleaned

    assert res.counts["email"] >= 1
    assert res.counts["phone"] >= 2
    assert res.counts["url"] >= 2
    assert res.counts["name"] >= 1
    assert res.counts["address"] >= 1


def test_redact_pii_keeps_job_title_first_line_and_handles_explicit_name() -> None:
    """Ensure technical first-line role titles are preserved while explicit labels are scrubbed."""
    raw = (
        "Senior Backend Software Engineer\n"
        "Name: Priya Sharma\n"
        "Email: priya.dev@outlook.com | +91 98111 22334\n"
        "Building Kubernetes microservices in Go and Python."
    )
    res = redact_pii(raw)
    assert "Senior Backend Software Engineer" in res.redacted_text
    assert "Priya Sharma" not in res.redacted_text
    assert "priya.dev@outlook.com" not in res.redacted_text
    assert "98111" not in res.redacted_text
    assert "Kubernetes" in res.redacted_text


def test_redact_pii_catches_indian_parenthesized_phone_road_ward_and_handles() -> None:
    """Verify (+91) 5+5 phones, unnumbered Road/Ward addresses, and LinkedIn/GitHub handles."""
    raw = (
        "FAHIM MEHTAB AHMED\n"
        "Pound Road, Ward No.4, Dhubri, Assam | (+91) 86389 49113 | dev.user@gmail.com\n"
        "LinkedIn: example-profile-handle | Github: exampleuser0-0\n"
        "Full Stack Developer using PHP, Laravel, MongoDB, Express.js, React, Node.js, PostgreSQL."
    )
    res = redact_pii(raw)
    cleaned = res.redacted_text

    assert "FAHIM MEHTAB AHMED" not in cleaned
    assert "Pound Road" not in cleaned
    assert "Ward No.4" not in cleaned
    assert "86389" not in cleaned
    assert "dev.user@gmail.com" not in cleaned
    assert "example-profile-handle" not in cleaned
    assert "exampleuser0-0" not in cleaned

    assert res.counts["name"] >= 1
    assert res.counts["address"] >= 1
    assert res.counts["phone"] >= 1
    assert res.counts["email"] == 1
    assert res.counts["url"] == 2
    for tech in ("PHP", "Laravel", "MongoDB", "Node.js", "PostgreSQL"):
        assert tech in cleaned
