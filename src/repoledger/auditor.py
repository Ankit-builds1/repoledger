"""Repository launch-readiness auditing and stale/archived project detection."""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlparse

from repoledger.config import clean_http_url, normalize_github_url
from repoledger.health_store import HealthStore

_MD_URL_RE = re.compile(r"https?://[^\s)\]>\"'`]+")
_SKIP_HOSTS = {"localhost", "127.0.0.1", "0.0.0.0", "example.com", "www.example.com", "example.org"}
_MIN_README_CHARS = 50


def extract_readme_urls(readme_text: str | None, max_urls: int = 20) -> list[str]:
    """Extract unique checkable HTTP(S) URLs from a README, skipping placeholders/localhost."""
    if not readme_text:
        return []
    seen: set[str] = set()
    urls: list[str] = []
    for raw in _MD_URL_RE.findall(readme_text):
        cleaned = raw.rstrip(".,;:!?")
        if any(token in cleaned for token in ("{", "}", "<", ">", "$")):
            continue
        valid = clean_http_url(cleaned)
        if not valid:
            continue
        parsed = urlparse(valid)
        host = parsed.netloc.lower().split(":")[0]
        if host in _SKIP_HOSTS:
            continue
        if valid not in seen:
            seen.add(valid)
            urls.append(valid)
        if len(urls) >= max_urls:
            break
    return urls


def audit_repo_data(
    metadata: dict[str, Any],
    readme_text: str | None,
    *,
    link_results: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Run a structured launch-readiness checklist on a repository."""
    checklist: list[dict[str, Any]] = []
    issues: list[dict[str, Any]] = []
    fixes: list[str] = []

    readme_len = len((readme_text or "").strip())
    has_readme = readme_len >= _MIN_README_CHARS
    checklist.append(
        {
            "check": "readme",
            "status": "pass" if has_readme else "fail",
            "details": f"README length: {readme_len} characters."
            if readme_text
            else "No README found.",
        }
    )
    if not has_readme:
        issues.append(
            {
                "check": "readme",
                "severity": "high",
                "message": "README is missing or too brief (< 50 characters).",
                "fix": "Add a README covering what the project does, setup steps, usage examples, and a screenshot or demo link.",
            }
        )
        fixes.append("[High] Write a README with overview, installation, usage, and demo link.")

    has_description = bool((metadata.get("description") or "").strip())
    checklist.append(
        {
            "check": "description",
            "status": "pass" if has_description else "fail",
            "details": metadata.get("description") or "No GitHub repository description set.",
        }
    )
    if not has_description:
        issues.append(
            {
                "check": "description",
                "severity": "high",
                "message": "GitHub repository description is missing.",
                "fix": "Set a concise 1-sentence description in GitHub repository settings (About panel).",
            }
        )
        fixes.append("[High] Add a concise GitHub repository description.")

    license_name = metadata.get("license")
    has_license = bool(license_name)
    checklist.append(
        {
            "check": "license",
            "status": "pass" if has_license else "fail",
            "details": f"License: {license_name}" if license_name else "No license detected.",
        }
    )
    if not has_license:
        issues.append(
            {
                "check": "license",
                "severity": "medium",
                "message": "Repository is missing a LICENSE file.",
                "fix": "Add an open-source LICENSE (e.g., MIT or Apache-2.0) so others know how they can reuse the code.",
            }
        )
        fixes.append("[Medium] Add a LICENSE file (e.g., MIT).")

    topics = list(metadata.get("topics") or [])
    has_topics = len(topics) >= 1
    checklist.append(
        {
            "check": "topics",
            "status": "pass" if has_topics else "fail",
            "details": f"{len(topics)} topic(s): {', '.join(topics)}"
            if topics
            else "No GitHub topics configured.",
        }
    )
    if not has_topics:
        issues.append(
            {
                "check": "topics",
                "severity": "medium",
                "message": "No GitHub topics are assigned.",
                "fix": "Add 3–5 descriptive GitHub topics (language, framework, domain) to improve discoverability.",
            }
        )
        fixes.append("[Medium] Add 3–5 relevant GitHub topics.")
    elif len(topics) < 3:
        issues.append(
            {
                "check": "topics",
                "severity": "low",
                "message": f"Only {len(topics)} GitHub topic(s) configured (3+ recommended).",
                "fix": "Add a couple more specific topics so search and portfolio filters match better.",
            }
        )
        fixes.append("[Low] Expand GitHub topics to at least 3.")

    demo_url = clean_http_url(metadata.get("live_demo_url"))
    checklist.append(
        {
            "check": "homepage_demo_url",
            "status": "pass" if demo_url else "fail",
            "details": demo_url or "No homepage / live demo URL set.",
        }
    )
    if not demo_url:
        issues.append(
            {
                "check": "homepage_demo_url",
                "severity": "medium",
                "message": "Repository has no homepage / live demo URL.",
                "fix": "Add a live demo, docs, or release URL in GitHub repository settings (Website field) if applicable.",
            }
        )
        fixes.append("[Medium] Set the Website/homepage URL if a live demo or docs page exists.")

    if link_results is None:
        checklist.append(
            {
                "check": "readme_links",
                "status": "skipped",
                "details": "Skipped (pass `check_readme_links=True` to verify README URLs).",
            }
        )
    else:
        broken = [
            item
            for item in link_results
            if item.get("status") in {"DOWN", "TIMEOUT", "INVALID"}
        ]
        checklist.append(
            {
                "check": "readme_links",
                "status": "pass" if not broken else "fail",
                "details": f"Checked {len(link_results)} link(s); {len(broken)} broken or unreachable.",
                "broken_links": broken,
            }
        )
        if broken:
            urls_list = ", ".join(item["url"] for item in broken[:5])
            issues.append(
                {
                    "check": "readme_links",
                    "severity": "high",
                    "message": f"{len(broken)} README link(s) failed health checks: {urls_list}",
                    "fix": "Update or remove broken links inside README.md.",
                }
            )
            fixes.append(f"[High] Fix or remove broken README link(s): {urls_list}")

    applicable = [item for item in checklist if item["status"] != "skipped"]
    passed = [item for item in applicable if item["status"] == "pass"]
    severity_rank = {"high": 0, "medium": 1, "low": 2}
    issues.sort(key=lambda item: severity_rank.get(item["severity"], 9))

    return {
        "repo_name": metadata.get("repo_name") or metadata.get("project_name"),
        "github_url": metadata.get("github_url"),
        "archived": bool(metadata.get("archived", False)),
        "score": {
            "passed": len(passed),
            "applicable": len(applicable),
            "percent": round((len(passed) / len(applicable)) * 100, 1) if applicable else 100.0,
        },
        "checklist": checklist,
        "issues": issues,
        "prioritized_fixes": fixes,
    }


def _parse_iso_datetime(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        cleaned = value.replace("Z", "+00:00")
        dt = datetime.fromisoformat(cleaned)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except ValueError:
        return None


def find_stale_or_archived_projects_data(
    github_repos: list[dict[str, Any]],
    *,
    notion_rows: list[dict[str, Any]] | None = None,
    health_store: HealthStore | None = None,
    stale_days: int = 180,
    include_forks: bool = False,
    min_consecutive_failures: int = 2,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Cross-reference GitHub metadata, Notion rows, and health history for stale/risky projects."""
    current_time = now.astimezone(timezone.utc) if now else datetime.now(timezone.utc)
    notion_by_norm = {
        (row.get("normalized_github_url") or normalize_github_url(row.get("github_url"))): row
        for row in (notion_rows or [])
        if (row.get("normalized_github_url") or normalize_github_url(row.get("github_url")))
    }

    archived_projects: list[dict[str, Any]] = []
    stale_projects: list[dict[str, Any]] = []
    unhealthy_demo_projects: list[dict[str, Any]] = []
    flagged_by_url: dict[str, dict[str, Any]] = {}

    for repo in github_repos:
        if repo.get("private"):
            continue
        if repo.get("fork") and not include_forks:
            continue

        github_url = repo.get("html_url") or repo.get("github_url") or ""
        norm_url = normalize_github_url(github_url)
        notion_row = notion_by_norm.get(norm_url)
        name = repo.get("name") or repo.get("repo_name") or (notion_row or {}).get("project_name")
        demo_url = clean_http_url(
            (notion_row or {}).get("live_demo_url") or repo.get("homepage") or repo.get("live_demo_url")
        )
        pushed_at = repo.get("pushed_at") or repo.get("last_pushed_at")
        pushed_dt = _parse_iso_datetime(pushed_at)
        days_since_push = (current_time - pushed_dt).days if pushed_dt else None

        consecutive_failures = 0
        latest_health: dict[str, Any] | None = None
        if health_store is not None and demo_url:
            consecutive_failures = health_store.get_consecutive_failures(demo_url)
            latest_health = health_store.get_latest(demo_url)

        reasons: list[str] = []
        entry: dict[str, Any] = {
            "project_name": name,
            "github_url": github_url,
            "live_demo_url": demo_url,
            "in_notion": notion_row is not None,
            "notion_page_id": notion_row.get("page_id") if notion_row else None,
            "archived": bool(repo.get("archived", False)),
            "last_pushed_at": pushed_at,
            "days_since_last_push": days_since_push,
            "consecutive_demo_failures": consecutive_failures,
            "latest_demo_status": latest_health["status"] if latest_health else None,
            "reasons": reasons,
        }

        if entry["archived"]:
            reasons.append("archived_on_github")
            archived_projects.append(entry)

        if days_since_push is not None and days_since_push >= stale_days:
            reasons.append(f"inactive_{days_since_push}_days")
            stale_projects.append(entry)

        if consecutive_failures >= min_consecutive_failures:
            reasons.append(f"demo_down_{consecutive_failures}_consecutive_checks")
            unhealthy_demo_projects.append(entry)

        if reasons:
            flagged_by_url[norm_url or github_url] = entry

    # Also check Notion-only rows that have unhealthy demo URLs in local health history.
    if health_store is not None and notion_rows:
        gh_norms = {
            normalize_github_url(r.get("html_url") or r.get("github_url"))
            for r in github_repos
            if r.get("html_url") or r.get("github_url")
        }
        for row in notion_rows:
            norm_url = row.get("normalized_github_url") or normalize_github_url(row.get("github_url"))
            if norm_url and norm_url in gh_norms:
                continue
            demo_url = clean_http_url(row.get("live_demo_url"))
            if not demo_url:
                continue
            consecutive_failures = health_store.get_consecutive_failures(demo_url)
            if consecutive_failures >= min_consecutive_failures:
                latest_health = health_store.get_latest(demo_url)
                entry = {
                    "project_name": row.get("project_name"),
                    "github_url": row.get("github_url"),
                    "live_demo_url": demo_url,
                    "in_notion": True,
                    "notion_page_id": row.get("page_id"),
                    "archived": False,
                    "last_pushed_at": None,
                    "days_since_last_push": None,
                    "consecutive_demo_failures": consecutive_failures,
                    "latest_demo_status": latest_health["status"] if latest_health else None,
                    "reasons": [
                        "notion_only_row",
                        f"demo_down_{consecutive_failures}_consecutive_checks",
                    ],
                }
                unhealthy_demo_projects.append(entry)
                flagged_by_url[norm_url or demo_url] = entry

    return {
        "stale_days_threshold": stale_days,
        "min_consecutive_failures": min_consecutive_failures,
        "include_forks": include_forks,
        "notion_cross_referenced": notion_rows is not None,
        "archived_projects": archived_projects,
        "stale_projects": stale_projects,
        "unhealthy_demo_projects": unhealthy_demo_projects,
        "flagged_projects": list(flagged_by_url.values()),
        "summary": {
            "total_flagged": len(flagged_by_url),
            "archived_count": len(archived_projects),
            "stale_count": len(stale_projects),
            "unhealthy_demo_count": len(unhealthy_demo_projects),
        },
    }
