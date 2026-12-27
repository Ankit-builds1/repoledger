"""Tests for GitHub metadata extraction, manifest parsing, and grounded copy/resume helpers."""

from __future__ import annotations

import base64

import httpx
import pytest

from repoledger.copy_helpers import build_copy_brief, build_resume_evidence, extract_verbatim_metrics
from repoledger.github_client import (
    GitHubAPIError,
    GitHubClient,
    extract_manifest_tech_stack,
)


def _b64_payload(text: str) -> dict:
    return {
        "type": "file",
        "encoding": "base64",
        "content": base64.b64encode(text.encode("utf-8")).decode("ascii"),
    }


def test_extract_manifest_tech_stack_all_manifest_types() -> None:
    manifests = {
        "requirements.txt": "# core deps\nfastapi==0.115.0\npydantic>=2.0\nhttpx\n",
        "pyproject.toml": (
            '[project]\nname = "demo"\ndependencies = ["mcp>=1.2.0", "scikit-learn>=1.5"]\n'
        ),
        "package.json": '{"dependencies": {"next": "15.0.0", "react": "19.0.0"}, "devDependencies": {"tailwindcss": "4.0.0", "typescript": "5.6.0"}}',
        "Dockerfile": "FROM python:3.12-slim\nWORKDIR /app\n",
    }
    stack = extract_manifest_tech_stack(manifests)
    assert "FastAPI" in stack
    assert "Pydantic" in stack
    assert "HTTPX" in stack
    assert "MCP" in stack
    assert "scikit-learn" in stack
    assert "Next.js" in stack
    assert "React" in stack
    assert "Tailwind CSS" in stack
    assert "TypeScript" in stack
    assert "Docker" in stack
    assert "Python" in stack


async def test_extract_repo_metadata_and_copy_resume_grounding() -> None:
    readme = """# VectorNote

[![CI](https://img.shields.io/badge/ci-passing-green)](https://ci.example.test)

VectorNote indexes local markdown notes and answers questions via semantic search.

- Indexes Markdown folders into SQLite and FAISS embeddings.
- Serves query responses with FastAPI in under 120 ms on local fixtures.
- Exposes a CLI for rebuilding embeddings incrementally.
"""
    repo_json = {
        "name": "vector-note",
        "html_url": "https://github.com/example-dev/vector-note",
        "homepage": "https://vectornote.example.test",
        "description": "Local semantic search engine for markdown notes",
        "language": "Python",
        "topics": ["python", "fastapi", "rag"],
        "pushed_at": "2026-11-15T10:00:00Z",
        "archived": False,
        "fork": False,
        "stargazers_count": 12,
        "forks_count": 3,
        "open_issues_count": 1,
        "default_branch": "main",
        "license": {"spdx_id": "MIT", "name": "MIT License"},
    }

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/repos/example-dev/vector-note":
            return httpx.Response(200, json=repo_json)
        if path == "/repos/example-dev/vector-note/readme":
            return httpx.Response(200, json=_b64_payload(readme))
        if path == "/repos/example-dev/vector-note/contents/requirements.txt":
            return httpx.Response(200, json=_b64_payload("fastapi>=0.115\nfaiss-cpu\n"))
        return httpx.Response(404, json={"message": "Not Found"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        gh = GitHubClient(client=http)
        meta = await gh.extract_repo_metadata("example-dev", "vector-note", include_raw_readme=True)

    raw_readme = meta.pop("_readme_text")
    assert meta["project_name"] == "vector-note"
    assert meta["live_demo_url"] == "https://vectornote.example.test"
    assert meta["license"] == "MIT"
    assert meta["manifests_found"] == ["requirements.txt"]
    assert "Python" in meta["tech_stack"]
    assert "FastAPI" in meta["tech_stack"]
    assert "FAISS" in meta["tech_stack"]
    assert "Local semantic search engine" in meta["short_brief"]
    assert meta["readme_present"] is True

    copy_brief = build_copy_brief(meta, raw_readme, copy_format="linkedin")
    assert copy_brief["format"] == "linkedin"
    assert copy_brief["facts"]["project_name"] == "vector-note"
    assert len(copy_brief["facts"]["readme_highlights"]) >= 2
    assert any("120 ms" in m["snippet"] for m in copy_brief["facts"]["verbatim_metrics_found"])

    resume = build_resume_evidence(meta, raw_readme, role_focus="ml", max_bullets=2)
    assert resume["role_focus"] == "ml"
    assert resume["max_bullets"] == 2
    assert any("[metric]" in rule for rule in resume["drafting_constraints"])

    with pytest.raises(ValueError):
        build_copy_brief(meta, raw_readme, copy_format="invalid_format")


def test_extract_verbatim_metrics_skips_plain_text_without_metrics() -> None:
    readme = "# Demo\n\nSimple starter template for building local CLI tools.\n"
    assert extract_verbatim_metrics(readme) == []


async def test_github_missing_readme_and_rate_limit() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/repos/example-dev/bare":
            return httpx.Response(
                200,
                json={
                    "name": "bare",
                    "html_url": "https://github.com/example-dev/bare",
                    "description": None,
                    "homepage": None,
                    "language": None,
                    "topics": [],
                    "pushed_at": "2026-01-01T00:00:00Z",
                    "archived": False,
                    "fork": False,
                },
            )
        if "limited" in request.url.path:
            return httpx.Response(
                403,
                headers={"x-ratelimit-remaining": "0", "x-ratelimit-reset": "1893456000"},
                json={"message": "API rate limit exceeded"},
            )
        return httpx.Response(404, json={"message": "Not Found"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        gh = GitHubClient(client=http)
        meta = await gh.extract_repo_metadata("example-dev", "bare")
        assert meta["readme_present"] is False
        assert meta["live_demo_url"] is None
        assert "no description or README summary" in meta["short_brief"]

        with pytest.raises(GitHubAPIError) as exc_info:
            await gh.get_repo("example-dev", "limited")
        assert exc_info.value.is_rate_limit is True
        assert "GITHUB_TOKEN" in str(exc_info.value)
