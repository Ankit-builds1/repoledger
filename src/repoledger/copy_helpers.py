"""Grounded evidence and brief builders for launch copy and resume bullets."""

from __future__ import annotations

import re
from typing import Any

from repoledger.github_client import _strip_markdown_inline

VALID_COPY_FORMATS = ("portfolio_card", "linkedin", "x_post")

_METRIC_RE = re.compile(
    r"\b\d+(?:\.\d+)?\s*(?:%|ms|msec|seconds?|secs?|s|minutes?|mins?|hrs?|hours?|"
    r"rps|req/s|qps|fps|kb|mb|gb|tb|x|×|users?|downloads?|stars?|requests?|rows?|"
    r"documents?|docs?|pages?|endpoints?|tools?|tests?|accuracy|f1|auc|rmse|mae)\b",
    re.IGNORECASE,
)

_FORMAT_BRIEFS: dict[str, dict[str, Any]] = {
    "portfolio_card": {
        "goal": "Short, scannable project card for a developer portfolio website.",
        "target_length": "1–2 sentences summary + up to 5 tech tags + links.",
        "structure": [
            "Title (exact project_name)",
            "Concise 1–2 sentence description grounded in short_brief",
            "Tech stack tags from tech_stack only",
            "Links: github_url and live_demo_url (only if present)",
        ],
    },
    "linkedin": {
        "goal": "Clear project launch post for LinkedIn without hype or invented numbers.",
        "target_length": "120–200 words, 3–4 short paragraphs or bullets.",
        "structure": [
            "Opening hook stating the concrete problem solved",
            "What the project does (2–3 verified highlights)",
            "Tech stack used",
            "Call to check the repo / live demo URL (only verified URLs)",
        ],
    },
    "x_post": {
        "goal": "Tight, concrete announcement post for X (Twitter).",
        "target_length": "Under 280 characters including link.",
        "structure": [
            "One crisp line on what it does",
            "2–3 key tools or features from verified facts",
            "GitHub or live demo link",
        ],
    },
}

_ROLE_FOCUS_GUIDANCE: dict[str, str] = {
    "software": "Emphasize architecture, code reliability, testing, tooling, and end-to-end engineering execution.",
    "ml": "Emphasize data pipelines, model training/evaluation workflow, inference serving, and reproducibility.",
    "backend": "Emphasize API design, data persistence, concurrency, error handling, latency, and integration boundaries.",
    "fullstack": "Emphasize user-facing workflows, frontend-backend integration, schema design, and deployment readiness.",
    "data": "Emphasize ingestion, transformation, storage schemas, analytics outputs, and data quality checks.",
    "devops": "Emphasize containerization, automation, local/CI workflows, observability, and reliability checks.",
}


def extract_readme_highlights(readme_text: str | None, max_items: int = 6) -> list[str]:
    """Extract concise verified feature/capability bullets from a README."""
    if not readme_text:
        return []
    highlights: list[str] = []
    in_code_block = False
    for line in readme_text.splitlines():
        stripped = line.strip()
        if stripped.startswith("```"):
            in_code_block = not in_code_block
            continue
        if in_code_block:
            continue
        bullet_match = re.match(r"^[-*+]\s+(.+)$", stripped)
        if not bullet_match:
            continue
        text = _strip_markdown_inline(bullet_match.group(1))
        # Skip install/trivial lines and TOC links
        if len(text) < 20 or len(text) > 220:
            continue
        if text.lower().startswith(("pip install", "npm install", "git clone", "uv ", "cd ")):
            continue
        if text not in highlights:
            highlights.append(text)
        if len(highlights) >= max_items:
            break
    return highlights


def extract_verbatim_metrics(readme_text: str | None, max_items: int = 6) -> list[dict[str, str]]:
    """Extract sentences/bullets containing explicit numeric metrics verbatim from README."""
    if not readme_text:
        return []
    matches: list[dict[str, str]] = []
    seen: set[str] = set()
    in_code_block = False

    for line in readme_text.splitlines():
        stripped = line.strip()
        if stripped.startswith("```"):
            in_code_block = not in_code_block
            continue
        if in_code_block or not stripped or stripped.startswith(("![", "[![", "http")):
            continue
        clean = _strip_markdown_inline(re.sub(r"^[-*+]\s+", "", stripped))
        if len(clean) < 12 or len(clean) > 240:
            continue
        # Strip inline URLs before checking metrics so IDs/ports inside links don't trigger
        check_text = re.sub(r"https?://\S+", "", clean)
        if _METRIC_RE.search(check_text) and clean not in seen:
            seen.add(clean)
            matches.append({"snippet": clean, "source": "README.md"})
        if len(matches) >= max_items:
            break
    return matches


def build_copy_brief(
    metadata: dict[str, Any],
    readme_text: str | None,
    copy_format: str = "portfolio_card",
) -> dict[str, Any]:
    """Package verified repo facts with a format-specific brief and grounding rules."""
    fmt = (copy_format or "portfolio_card").strip().lower()
    if fmt not in VALID_COPY_FORMATS:
        raise ValueError(
            f"Unsupported format `{copy_format}`. Choose one of: {', '.join(VALID_COPY_FORMATS)}."
        )

    highlights = extract_readme_highlights(readme_text, max_items=6)
    metrics = extract_verbatim_metrics(readme_text, max_items=4)

    return {
        "format": fmt,
        "facts": {
            "project_name": metadata.get("project_name"),
            "short_brief": metadata.get("short_brief"),
            "tech_stack": metadata.get("tech_stack") or [],
            "live_demo_url": metadata.get("live_demo_url"),
            "github_url": metadata.get("github_url"),
            "readme_highlights": highlights,
            "verbatim_metrics_found": metrics,
            "topics": metadata.get("topics") or [],
            "primary_language": metadata.get("primary_language"),
            "license": metadata.get("license"),
            "last_pushed_at": metadata.get("last_pushed_at"),
            "archived": bool(metadata.get("archived", False)),
        },
        "format_brief": _FORMAT_BRIEFS[fmt],
        "grounding_rules": [
            "Use only facts present in `facts`.",
            "Do not invent user counts, speedups, percentages, benchmarks, or features.",
            "Do not include a live demo link when `live_demo_url` is null.",
            "Keep phrasing concrete and direct; avoid promotional superlatives.",
        ],
    }


def build_resume_evidence(
    metadata: dict[str, Any],
    readme_text: str | None,
    role_focus: str = "software",
    max_bullets: int = 3,
) -> dict[str, Any]:
    """Extract strictly grounded repo evidence for ATS-friendly resume bullets."""
    focus = (role_focus or "software").strip().lower()
    clamped_bullets = max(1, min(int(max_bullets), 6))
    highlights = extract_readme_highlights(readme_text, max_items=8)
    verbatim_metrics = extract_verbatim_metrics(readme_text, max_items=6)

    guidance = _ROLE_FOCUS_GUIDANCE.get(
        focus,
        f"Prioritize verified capabilities and tools most relevant to a `{focus}` role.",
    )

    return {
        "role_focus": focus,
        "max_bullets": clamped_bullets,
        "evidence": {
            "project_name": metadata.get("project_name"),
            "github_url": metadata.get("github_url"),
            "live_demo_url": metadata.get("live_demo_url"),
            "short_brief": metadata.get("short_brief"),
            "primary_language": metadata.get("primary_language"),
            "tech_stack": metadata.get("tech_stack") or [],
            "manifests_found": metadata.get("manifests_found") or [],
            "readme_highlights": highlights,
            "verbatim_metrics_found": verbatim_metrics,
            "topics": metadata.get("topics") or [],
            "last_pushed_at": metadata.get("last_pushed_at"),
            "archived": bool(metadata.get("archived", False)),
        },
        "role_focus_guidance": guidance,
        "drafting_constraints": [
            f"Write at most {clamped_bullets} concise, ATS-friendly bullet(s) starting with a strong past-tense action verb.",
            "Reference only technologies and components present in `evidence.tech_stack`, `evidence.manifests_found`, or `evidence.readme_highlights`.",
            "Include numeric impact only if supported verbatim in `evidence.verbatim_metrics_found`.",
            "Where an impact metric would strengthen a bullet but is absent from the repo, insert a `[metric]` placeholder instead of fabricating numbers.",
            "Keep each bullet to 1–2 lines (roughly 18–32 words) and avoid buzzwords.",
        ],
    }
