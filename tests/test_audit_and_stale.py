"""Tests for repository launch-readiness auditing and stale/archived project detection."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from repoledger.auditor import (
    audit_repo_data,
    extract_readme_urls,
    find_stale_or_archived_projects_data,
)
from repoledger.health_store import HealthStore


def test_extract_readme_urls_skips_localhost_and_templates() -> None:
    readme = """
    Visit [Docs](https://docs.example.test/guide) and [Local](http://localhost:8000).
    Template: https://api.example.test/{id}
    Duplicate: https://docs.example.test/guide
    """
    urls = extract_readme_urls(readme)
    assert urls == ["https://docs.example.test/guide"]


def test_audit_repo_data_flags_missing_fields_and_broken_links() -> None:
    meta = {
        "repo_name": "incomplete-repo",
        "github_url": "https://github.com/example-dev/incomplete-repo",
        "description": None,
        "license": None,
        "topics": [],
        "live_demo_url": None,
        "archived": False,
    }
    report = audit_repo_data(
        meta,
        "Too short",
        link_results=[
            {"url": "https://dead.example.test", "status": "DOWN", "status_code": 404}
        ],
    )
    assert report["score"]["passed"] == 0
    assert report["score"]["applicable"] == 6
    assert report["prioritized_fixes"][0].startswith("[High]")
    checks = {item["check"]: item["status"] for item in report["checklist"]}
    assert checks["readme"] == "fail"
    assert checks["description"] == "fail"
    assert checks["license"] == "fail"
    assert checks["topics"] == "fail"
    assert checks["homepage_demo_url"] == "fail"
    assert checks["readme_links"] == "fail"


def test_audit_repo_data_passing_without_link_check() -> None:
    meta = {
        "repo_name": "polished-repo",
        "github_url": "https://github.com/example-dev/polished-repo",
        "description": "A clean tool for local workflows.",
        "license": "MIT",
        "topics": ["python", "cli", "automation"],
        "live_demo_url": "https://polished.example.test",
        "archived": False,
    }
    report = audit_repo_data(
        meta,
        "A detailed README explaining architecture, installation steps, usage examples, and tests.",
        link_results=None,
    )
    assert report["score"]["passed"] == 5
    assert report["score"]["applicable"] == 5
    assert report["score"]["percent"] == 100.0
    link_item = next(item for item in report["checklist"] if item["check"] == "readme_links")
    assert link_item["status"] == "skipped"


def test_find_stale_or_archived_projects_cross_references_notion_and_health(tmp_path: Path) -> None:
    store = HealthStore(tmp_path / "history.db")
    # Two consecutive DOWN checks for active-failing demo
    store.record_check(
        url="https://failing.example.test",
        status="DOWN",
        status_code=502,
        checked_at="2026-12-20T00:00:00+00:00",
    )
    store.record_check(
        url="https://failing.example.test",
        status="TIMEOUT",
        status_code=None,
        checked_at="2026-12-21T00:00:00+00:00",
    )
    # Two consecutive DOWN checks for a Notion-only project
    store.record_check(
        url="https://orphan.example.test",
        status="DOWN",
        status_code=404,
        checked_at="2026-12-20T00:00:00+00:00",
    )
    store.record_check(
        url="https://orphan.example.test",
        status="DOWN",
        status_code=404,
        checked_at="2026-12-21T00:00:00+00:00",
    )

    github_repos = [
        {
            "name": "fresh-ok",
            "html_url": "https://github.com/example-dev/fresh-ok",
            "homepage": "https://fresh.example.test",
            "pushed_at": "2026-12-10T00:00:00Z",
            "archived": False,
            "fork": False,
            "private": False,
        },
        {
            "name": "old-archived",
            "html_url": "https://github.com/example-dev/old-archived",
            "homepage": None,
            "pushed_at": "2025-01-01T00:00:00Z",
            "archived": True,
            "fork": False,
            "private": False,
        },
        {
            "name": "active-failing",
            "html_url": "https://github.com/example-dev/active-failing",
            "homepage": "https://failing.example.test",
            "pushed_at": "2026-12-15T00:00:00Z",
            "archived": False,
            "fork": False,
            "private": False,
        },
    ]
    notion_rows = [
        {
            "page_id": "p-orphan",
            "project_name": "Orphan Demo",
            "github_url": "https://github.com/example-dev/orphan-demo",
            "normalized_github_url": "https://github.com/example-dev/orphan-demo",
            "live_demo_url": "https://orphan.example.test",
        }
    ]

    result = find_stale_or_archived_projects_data(
        github_repos,
        notion_rows=notion_rows,
        health_store=store,
        stale_days=180,
        now=datetime(2026, 12, 27, tzinfo=timezone.utc),
    )

    assert result["summary"]["archived_count"] == 1
    assert result["summary"]["stale_count"] == 1
    assert result["summary"]["unhealthy_demo_count"] == 2
    assert result["summary"]["total_flagged"] == 3
    flagged_names = {item["project_name"] for item in result["flagged_projects"]}
    assert flagged_names == {"old-archived", "active-failing", "Orphan Demo"}
