"""Tests for JSON and Markdown portfolio exporters."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from repoledger.exporter import export_projects_data


def test_export_json_inline_and_to_disk(tmp_path: Path) -> None:
    records = [
        {
            "project_name": "Beta Tool",
            "github_url": "https://github.com/example-dev/beta-tool",
            "live_demo_url": "https://beta.example.test",
            "short_brief": "Automates local checks.",
            "tech_stack": ["Python", "SQLite"],
        },
        {
            "project_name": "Alpha App",
            "github_url": "https://github.com/example-dev/alpha-app",
            "live_demo_url": None,
            "short_brief": "Tracks study notes.",
            "tech_stack": ["TypeScript", "React"],
        },
    ]

    inline = export_projects_data(records, output_format="json", source="notion")
    assert inline["written_to_disk"] is False
    parsed = json.loads(inline["content"])
    assert parsed["count"] == 2
    assert [p["project_name"] for p in parsed["projects"]] == ["Alpha App", "Beta Tool"]

    out_path = tmp_path / "exports" / "projects.json"
    written = export_projects_data(
        records,
        output_format="json",
        output_path=str(out_path),
        source="notion",
    )
    assert written["written_to_disk"] is True
    assert written["overwrote_existing"] is False
    assert out_path.is_file()

    overwritten = export_projects_data(
        records,
        output_format="json",
        output_path=str(out_path),
        source="notion",
    )
    assert overwritten["overwrote_existing"] is True


def test_export_markdown_escapes_pipes_and_newlines_from_github() -> None:
    records = [
        {
            "name": "pipe|project",
            "html_url": "https://github.com/example-dev/pipe-project",
            "homepage": "https://pipe.example.test",
            "description": "Line one\nLine two | extra",
            "language": "Python",
            "pushed_at": "2026-12-01T00:00:00Z",
            "archived": False,
        }
    ]
    result = export_projects_data(records, output_format="markdown", source="github")
    md = result["content"]
    assert "| **pipe\\|project** |" in md
    assert "Line one Line two \\| extra" in md
    assert "[GitHub](https://github.com/example-dev/pipe-project)" in md
    assert "[Live Demo](https://pipe.example.test)" in md


def test_export_rejects_invalid_format_or_source() -> None:
    with pytest.raises(ValueError):
        export_projects_data([], output_format="csv", source="notion")
    with pytest.raises(ValueError):
        export_projects_data([], output_format="json", source="gitlab")
