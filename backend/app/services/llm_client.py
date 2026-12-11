"""OpenAI-compatible streaming LLM client with grounded no-key template fallback."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from typing import Any

from openai import AsyncOpenAI

from config.settings import Settings

logger = logging.getLogger(__name__)


def _build_template_response(
    *,
    question: str,
    extracted_skills: list[str],
    matched_jobs: list[dict[str, Any]],
    skill_gaps: list[dict[str, Any]],
) -> str:
    """Produce a concise, data-grounded advisory reply without external API keys."""
    lines: list[str] = ["### Career Fit & Market Action Plan (Grounded in Live Postings)\n"]

    if matched_jobs:
        top = matched_jobs[0]
        top_skills = ", ".join(top["matched_skills"][:5]) or "adjacent core stack"
        lines.append(
            f"**Top Role Match:** **{top['title_raw']}** at **{top['company_raw']}** "
            f"({top['region']}, {top['work_mode']}) matches your **{top_skills}** experience "
            f"(staleness score: `{top['staleness_score']}/100`)."
        )
        if len(matched_jobs) > 1:
            others = "; ".join(f"{m['title_raw']} at {m['company_raw']}" for m in matched_jobs[1:4])
            lines.append(f"**Strong Runners-Up:** {others}.")
    else:
        lines.append(
            "**Role Matches:** No exact postings passed the active filters; "
            "broaden Region or Work Mode."
        )

    lines.append("")
    if extracted_skills:
        lines.append(
            f"**Verified Resume Skills ({len(extracted_skills)}):** "
            + ", ".join(extracted_skills[:12])
            + "."
        )

    if skill_gaps:
        lines.append("\n**Highest-Leverage Skill Gaps to Close Next:**")
        for gap in skill_gaps[:5]:
            assoc = (
                f" (salary association: {gap['association_pct']:+.1f}%)"
                if gap.get("association_pct") is not None
                else ""
            )
            lines.append(
                f"- **{gap['canonical_skill']}** ({gap['skill_category']}): requested in "
                f"{gap['open_jobs']} open roles "
                f"({gap['market_share_pct'] * 100:.1f}% share){assoc}."
            )

    lines.append(
        "\n**Next Step for Your Question** (*"
        + question[:140].strip()
        + "*): Tailor your bullet points to highlight measurable latency, scale, or accuracy "
        "outcomes using the matched stack above, and focus on fresh roles (`staleness_score < 25`)."
    )
    lines.append(
        "\n> *Note: Generated locally from live market metrics and retrieved postings "
        "(no LLM key configured; PII was stripped prior to processing).*"
    )
    return "\n".join(lines)


class CopilotLLMClient:
    """Streams redacted RAG-grounded career advice via OpenAI SDK or template fallback."""

    def __init__(self, settings: Settings, *, client: Any | None = None) -> None:
        self.settings = settings
        self._custom_client = client

    @property
    def is_configured(self) -> bool:
        """Return True when an API key, custom base_url (e.g. Ollama), or mock is set."""
        return bool(
            self._custom_client is not None
            or self.settings.LLM_API_KEY
            or self.settings.LLM_BASE_URL
        )

    def _get_client(self) -> Any:
        if self._custom_client is not None:
            return self._custom_client
        return AsyncOpenAI(
            api_key=self.settings.LLM_API_KEY or "local-open-llm",
            base_url=self.settings.LLM_BASE_URL or "https://api.groq.com/openai/v1",
            timeout=25.0,
        )

    async def stream_advice(
        self,
        *,
        redacted_resume: str,
        question: str,
        extracted_skills: list[str],
        matched_jobs: list[dict[str, Any]],
        skill_gaps: list[dict[str, Any]],
    ) -> AsyncIterator[str]:
        """Yield markdown tokens grounded in matched jobs; never receives raw unredacted PII."""
        if not self.is_configured:
            fallback = _build_template_response(
                question=question,
                extracted_skills=extracted_skills,
                matched_jobs=matched_jobs,
                skill_gaps=skill_gaps,
            )
            for chunk in fallback.split(" "):
                yield chunk + " "
            return

        jobs_context = "\n".join(
            f"- {j['company_raw']} | {j['title_raw']} ({j['region']}, {j['work_mode']}, "
            f"staleness={j['staleness_score']}/100, matched={j['matched_skills']}, "
            f"missing={j['missing_skills']}): {j['snippet_preview'][:220]}"
            for j in matched_jobs[:5]
        )
        gaps_context = "\n".join(
            f"- {g['canonical_skill']}: {g['open_jobs']} jobs "
            f"({g['market_share_pct'] * 100:.1f}% share)"
            for g in skill_gaps[:6]
        )
        system_prompt = (
            "You are TalentPulse Career Copilot. Ground every recommendation strictly in the "
            "retrieved open job postings and market skill gap numbers provided below. "
            "Never invent salary figures or companies. Keep advice crisp, honest, and actionable."
        )
        user_prompt = (
            f"Redacted Candidate Profile:\n{redacted_resume[:2500]}\n\n"
            f"Extracted Skills: {', '.join(extracted_skills[:20])}\n\n"
            f"Top Retrieved Open Roles:\n{jobs_context}\n\n"
            f"Market Skill Gaps:\n{gaps_context}\n\n"
            f"Candidate Question: {question}"
        )

        try:
            client = self._get_client()
            model_name = self.settings.LLM_MODEL or "llama-3.3-70b-versatile"
            stream = await client.chat.completions.create(
                model=model_name,
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                max_tokens=self.settings.LLM_MAX_TOKENS,
                temperature=0.2,
                stream=True,
            )
            async for event in stream:
                choices = getattr(event, "choices", None) or []
                if not choices:
                    continue
                delta = getattr(choices[0], "delta", None)
                content = getattr(delta, "content", None) if delta is not None else None
                if content:
                    yield str(content)
        except Exception as exc:
            logger.warning("LLM stream failed (%s); falling back to template response", exc)
            fallback = _build_template_response(
                question=question,
                extracted_skills=extracted_skills,
                matched_jobs=matched_jobs,
                skill_gaps=skill_gaps,
            )
            for chunk in fallback.split(" "):
                yield chunk + " "
