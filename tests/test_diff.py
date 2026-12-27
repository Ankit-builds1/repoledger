"""Tests for GitHub vs Notion URL normalization, diffing, and upsert behavior."""

from __future__ import annotations

import json

import httpx
import pytest

from repoledger.config import NotionPropertyMap, normalize_github_url
from repoledger.notion_client import (
    NotionAPIError,
    NotionClient,
    diff_github_vs_notion_records,
    parse_notion_page,
)


def _notion_page(
    page_id: str,
    name: str,
    github_url: str | None,
    demo_url: str | None = None,
    brief: str = "",
    tech_stack: list[str] | None = None,
    prop_map: NotionPropertyMap | None = None,
) -> dict:
    pm = prop_map or NotionPropertyMap()
    return {
        "id": page_id,
        "url": f"https://www.notion.so/{page_id}",
        "properties": {
            pm.project_name: {"title": [{"plain_text": name}]},
            pm.github_url: {"url": github_url},
            pm.live_demo_url: {"url": demo_url},
            pm.short_brief: {"rich_text": ([{"plain_text": brief}] if brief else [])},
            pm.tech_stack: {"multi_select": [{"name": t} for t in (tech_stack or [])]},
        },
    }


def test_normalize_github_url_variants() -> None:
    expected = "https://github.com/example-dev/sample-app"
    assert normalize_github_url("https://github.com/example-dev/sample-app") == expected
    assert normalize_github_url("http://www.GitHub.com/Example-Dev/Sample-App.git/") == expected
    assert normalize_github_url("github.com/example-dev/sample-app?tab=readme#top") == expected
    assert normalize_github_url("git@github.com:example-dev/sample-app.git") == expected
    assert normalize_github_url("") == ""
    assert normalize_github_url(None) == ""


def test_diff_github_vs_notion_filters_forks_and_matches_normalized_urls() -> None:
    pm = NotionPropertyMap()
    gh_repos = [
        {
            "name": "sample-app",
            "html_url": "https://github.com/example-dev/sample-app",
            "homepage": "https://sample-app.example.test",
            "description": "Tracked app",
            "fork": False,
            "private": False,
            "archived": False,
            "pushed_at": "2026-10-01T00:00:00Z",
        },
        {
            "name": "new-cli",
            "html_url": "https://github.com/example-dev/new-cli",
            "homepage": "",
            "description": "Untracked CLI",
            "fork": False,
            "private": False,
            "archived": False,
            "pushed_at": "2026-11-01T00:00:00Z",
        },
        {
            "name": "forked-lib",
            "html_url": "https://github.com/example-dev/forked-lib",
            "homepage": "",
            "description": "A fork",
            "fork": True,
            "private": False,
            "archived": False,
            "pushed_at": "2026-09-01T00:00:00Z",
        },
    ]
    notion_rows = [
        parse_notion_page(
            _notion_page("p1", "Sample App", "http://www.github.com/example-dev/sample-app.git/"),
            pm,
        ),
        parse_notion_page(
            _notion_page("p2", "Old Project", "https://github.com/example-dev/removed-repo"),
            pm,
        ),
    ]

    diff_no_forks = diff_github_vs_notion_records(gh_repos, notion_rows, include_forks=False)
    assert diff_no_forks["total_github_repos"] == 2
    assert diff_no_forks["total_notion_rows"] == 2
    assert [r["repo_name"] for r in diff_no_forks["missing_in_notion"]] == ["new-cli"]
    assert [r["project_name"] for r in diff_no_forks["in_notion_not_github"]] == ["Old Project"]
    assert len(diff_no_forks["matched"]) == 1

    diff_with_forks = diff_github_vs_notion_records(gh_repos, notion_rows, include_forks=True)
    assert diff_with_forks["total_github_repos"] == 3
    assert {r["repo_name"] for r in diff_with_forks["missing_in_notion"]} == {
        "new-cli",
        "forked-lib",
    }


async def test_notion_upsert_dry_run_and_apply() -> None:
    calls: list[tuple[str, str, dict]] = []
    existing_page = _notion_page(
        "page-existing",
        "Sample App",
        "https://github.com/example-dev/sample-app",
        demo_url=None,
        brief="Old brief",
        tech_stack=["Python"],
    )

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8")) if request.content else {}
        calls.append((request.method, request.url.path, body))
        if request.method == "POST" and request.url.path.endswith("/query"):
            return httpx.Response(200, json={"results": [existing_page], "has_more": False})
        if request.method == "PATCH" and "/pages/page-existing" in request.url.path:
            return httpx.Response(
                200, json={"id": "page-existing", "url": "https://www.notion.so/page-existing"}
            )
        if request.method == "POST" and request.url.path.endswith("/pages"):
            return httpx.Response(
                200, json={"id": "page-new", "url": "https://www.notion.so/page-new"}
            )
        return httpx.Response(404, json={"message": "Not found"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        client = NotionClient("test-key", "db-123", client=http)

        # Dry run update must NOT issue PATCH
        dry = await client.upsert_project(
            project_name="Sample App",
            github_url="https://github.com/example-dev/sample-app.git",
            live_demo_url="https://demo.example.test",
            short_brief="Updated brief",
            tech_stack=["Python", "FastAPI, async"],
            dry_run=True,
        )
        assert dry["action"] == "update"
        assert dry["applied"] is False
        assert "live_demo_url" in dry["changes"]
        assert all(m == "POST" and p.endswith("/query") for m, p, _ in calls)

        # Apply update
        applied = await client.upsert_project(
            project_name="Sample App",
            github_url="https://github.com/example-dev/sample-app",
            live_demo_url="https://demo.example.test",
            short_brief="Updated brief",
            tech_stack=["Python", "FastAPI, async"],
            dry_run=False,
        )
        assert applied["action"] == "update"
        assert applied["applied"] is True
        patch_calls = [c for c in calls if c[0] == "PATCH"]
        assert len(patch_calls) == 1
        # Comma in multi_select must be sanitized
        ms = patch_calls[0][2]["properties"]["Tech Stack"]["multi_select"]
        assert all("," not in item["name"] for item in ms)

        # Create new row
        created = await client.upsert_project(
            project_name="Brand New",
            github_url="https://github.com/example-dev/brand-new",
            live_demo_url=None,
            short_brief="Fresh tool",
            tech_stack=["TypeScript", "React"],
            dry_run=False,
        )
        assert created["action"] == "create"
        assert created["applied"] is True
        assert created["page_id"] == "page-new"


async def test_notion_custom_property_map_and_404_error() -> None:
    custom_map = NotionPropertyMap(
        project_name="Name",
        github_url="Repo",
        live_demo_url="Demo",
        short_brief="Summary",
        tech_stack="Stack",
    )

    def handler(request: httpx.Request) -> httpx.Response:
        if "bad-db" in request.url.path:
            return httpx.Response(404, json={"message": "Could not find database"})
        page = _notion_page(
            "p1",
            "Custom Row",
            "https://github.com/example-dev/custom",
            demo_url="https://custom.example.test",
            brief="Works with custom columns.",
            tech_stack=["Go"],
            prop_map=custom_map,
        )
        return httpx.Response(200, json={"results": [page], "has_more": False})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        client = NotionClient("key", "good-db", property_map=custom_map, client=http)
        rows = await client.list_projects()
        assert rows[0]["project_name"] == "Custom Row"
        assert rows[0]["tech_stack"] == ["Go"]

        bad_client = NotionClient("key", "bad-db", property_map=custom_map, client=http)
        with pytest.raises(NotionAPIError) as exc_info:
            await bad_client.list_projects()
        assert exc_info.value.status_code == 404
        assert "shared" in str(exc_info.value).lower()
