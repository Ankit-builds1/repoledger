"""FastMCP stdio server exposing all 11 RepoLedger tools."""

from __future__ import annotations

import logging
import sys
from typing import Any

from mcp.server.fastmcp import FastMCP

from repoledger.auditor import (
    audit_repo_data,
    extract_readme_urls,
    find_stale_or_archived_projects_data,
)
from repoledger.config import (
    ConfigError,
    Settings,
    load_settings,
    require_notion_settings,
    resolve_github_username,
)
from repoledger.copy_helpers import build_copy_brief, build_resume_evidence
from repoledger.exporter import export_projects_data
from repoledger.github_client import GitHubAPIError, GitHubClient
from repoledger.health_checker import check_urls
from repoledger.health_store import HealthStore
from repoledger.notion_client import (
    NotionAPIError,
    NotionClient,
    diff_github_vs_notion_records,
)

# Log strictly to stderr so MCP stdio framing on stdout is never corrupted.
logging.basicConfig(
    stream=sys.stderr,
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("repoledger.server")

mcp = FastMCP(
    "RepoLedger",
    instructions=(
        "Local-only MCP server for syncing public GitHub repositories with a Notion project "
        "tracker, monitoring live demo health in local SQLite, auditing launch readiness, "
        "finding stale projects, exporting portfolio JSON/Markdown, and gathering strictly "
        "grounded facts for launch copy and resume bullets. Always preview writes with "
        "`dry_run=True` and confirm with the user before setting `dry_run=False`."
    ),
)


def _get_settings() -> Settings:
    return load_settings()


def _error_response(exc: Exception, hint: str | None = None) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "error": str(exc),
        "error_type": type(exc).__name__,
    }
    if hint:
        payload["hint"] = hint
    return payload


def _make_notion_client(settings: Settings) -> NotionClient:
    api_key, database_id = require_notion_settings(settings)
    return NotionClient(
        api_key=api_key,
        database_id=database_id,
        property_map=settings.notion_properties,
        api_version=settings.notion_api_version,
    )


def _make_github_client(settings: Settings) -> GitHubClient:
    return GitHubClient(token=settings.github_token)


def _make_health_store(settings: Settings) -> HealthStore:
    return HealthStore(settings.health_db_path)


@mcp.tool()
async def diff_github_vs_notion(
    github_username: str | None = None,
    include_forks: bool = False,
) -> dict[str, Any]:
    """Compare public GitHub repositories against Notion tracker rows by normalized GitHub URL."""
    try:
        settings = _get_settings()
        username = resolve_github_username(github_username, settings)
        async with _make_github_client(settings) as gh, _make_notion_client(settings) as notion:
            github_repos = await gh.list_repos(username, include_forks=include_forks)
            notion_rows = await notion.list_projects()
        diff = diff_github_vs_notion_records(
            github_repos,
            notion_rows,
            include_forks=include_forks,
        )
        diff["github_username"] = username
        diff["include_forks"] = include_forks
        return diff
    except (ConfigError, GitHubAPIError, NotionAPIError) as exc:
        logger.warning("diff_github_vs_notion failed: %s", exc)
        return _error_response(exc)


@mcp.tool()
async def extract_repo_metadata(
    repo_name: str,
    github_username: str | None = None,
) -> dict[str, Any]:
    """Extract grounded metadata, README summary, and manifest tech stack hints for a GitHub repo."""
    try:
        settings = _get_settings()
        username = resolve_github_username(github_username, settings)
        async with _make_github_client(settings) as gh:
            return await gh.extract_repo_metadata(username, repo_name)
    except (ConfigError, GitHubAPIError) as exc:
        logger.warning("extract_repo_metadata failed for %s: %s", repo_name, exc)
        return _error_response(exc)


@mcp.tool()
async def check_demo_health(
    urls: list[str],
    save_history: bool = True,
) -> dict[str, Any]:
    """Asynchronously check live demo URLs, detect regressions vs SQLite history, and optionally save results."""
    try:
        settings = _get_settings()
        store = _make_health_store(settings)
        results = await check_urls(
            urls,
            store=store,
            save_history=save_history,
            timeout_seconds=settings.health_timeout_seconds,
            external_status_file=settings.health_status_file,
        )
        regressions = [item for item in results if item.get("regression")]
        unhealthy = [item for item in results if item.get("status") != "HEALTHY"]
        return {
            "total_checked": len(results),
            "healthy_count": len(results) - len(unhealthy),
            "unhealthy_count": len(unhealthy),
            "regression_count": len(regressions),
            "save_history": save_history,
            "db_path": str(store.db_path),
            "external_status_file_used": bool(settings.health_status_file),
            "results": results,
        }
    except Exception as exc:  # noqa: BLE001
        logger.exception("check_demo_health failed")
        return _error_response(exc)


@mcp.tool()
async def get_health_history(
    url: str | None = None,
    limit: int = 20,
) -> dict[str, Any]:
    """Query local SQLite health check history for one URL or all tracked URLs."""
    try:
        settings = _get_settings()
        store = _make_health_store(settings)
        return store.get_history(url=url, limit=limit)
    except Exception as exc:  # noqa: BLE001
        logger.exception("get_health_history failed")
        return _error_response(exc)


@mcp.tool()
async def upsert_notion_project(
    project_name: str,
    github_url: str,
    live_demo_url: str | None,
    short_brief: str,
    tech_stack: list[str],
    dry_run: bool = True,
) -> dict[str, Any]:
    """Create or update a Notion project row matched by normalized GitHub URL. Defaults to dry_run=True."""
    try:
        settings = _get_settings()
        async with _make_notion_client(settings) as notion:
            return await notion.upsert_project(
                project_name=project_name,
                github_url=github_url,
                live_demo_url=live_demo_url,
                short_brief=short_brief,
                tech_stack=tech_stack,
                dry_run=dry_run,
            )
    except (ConfigError, NotionAPIError) as exc:
        logger.warning("upsert_notion_project failed for %s: %s", project_name, exc)
        return _error_response(
            exc,
            hint="Confirm your Notion property names match config.py / NOTION_PROP_* env vars.",
        )


@mcp.tool()
async def sync_all_projects(
    dry_run: bool = True,
    include_health_check: bool = True,
    github_username: str | None = None,
) -> dict[str, Any]:
    """Diff GitHub vs Notion, extract metadata for missing repos, optionally check live demos, and preview/apply writes."""
    try:
        settings = _get_settings()
        username = resolve_github_username(github_username, settings)
        store = _make_health_store(settings) if include_health_check else None

        async with _make_github_client(settings) as gh, _make_notion_client(settings) as notion:
            github_repos = await gh.list_repos(username, include_forks=False)
            notion_rows = await notion.list_projects()
            diff = diff_github_vs_notion_records(github_repos, notion_rows, include_forks=False)

            missing_items = diff["missing_in_notion"]
            extracted_projects: list[dict[str, Any]] = []
            extraction_errors: list[dict[str, str]] = []

            for item in missing_items:
                repo_name = str(item["repo_name"])
                try:
                    meta = await gh.extract_repo_metadata(username, repo_name)
                    extracted_projects.append(meta)
                except GitHubAPIError as exc:
                    extraction_errors.append({"repo_name": repo_name, "error": str(exc)})

            health_results: list[dict[str, Any]] = []
            if include_health_check and store is not None:
                demo_urls = list(
                    dict.fromkeys(
                        url
                        for url in (
                            [m.get("live_demo_url") for m in extracted_projects]
                            + [r.get("live_demo_url") for r in notion_rows]
                        )
                        if url
                    )
                )
                if demo_urls:
                    health_results = await check_urls(
                        demo_urls,
                        store=store,
                        save_history=True,
                        timeout_seconds=settings.health_timeout_seconds,
                        external_status_file=settings.health_status_file,
                    )

            planned_or_applied: list[dict[str, Any]] = []
            write_errors: list[dict[str, str]] = []
            for meta in extracted_projects:
                try:
                    result = await notion.upsert_project(
                        project_name=meta["project_name"],
                        github_url=meta["github_url"],
                        live_demo_url=meta.get("live_demo_url"),
                        short_brief=meta.get("short_brief") or "",
                        tech_stack=meta.get("tech_stack") or [],
                        dry_run=dry_run,
                        existing_rows=notion_rows,
                    )
                    planned_or_applied.append(result)
                except NotionAPIError as exc:
                    write_errors.append(
                        {"project_name": meta["project_name"], "error": str(exc)}
                    )

        regressions = [r for r in health_results if r.get("regression")]
        unhealthy = [r for r in health_results if r.get("status") != "HEALTHY"]

        return {
            "dry_run": dry_run,
            "github_username": username,
            "summary": {
                "total_github_repos": diff["total_github_repos"],
                "total_notion_rows": diff["total_notion_rows"],
                "missing_in_notion_count": len(missing_items),
                "in_notion_not_github_count": len(diff["in_notion_not_github"]),
                "planned_or_applied_count": len(planned_or_applied),
                "applied_count": sum(1 for item in planned_or_applied if item.get("applied")),
                "health_checked_count": len(health_results),
                "health_unhealthy_count": len(unhealthy),
                "health_regression_count": len(regressions),
                "error_count": len(extraction_errors) + len(write_errors),
            },
            "projects": planned_or_applied,
            "in_notion_not_github": diff["in_notion_not_github"],
            "health_checks": health_results,
            "regressions": regressions,
            "extraction_errors": extraction_errors,
            "write_errors": write_errors,
        }
    except (ConfigError, GitHubAPIError, NotionAPIError) as exc:
        logger.warning("sync_all_projects failed: %s", exc)
        return _error_response(exc)


@mcp.tool()
async def audit_repo(
    repo_name: str,
    github_username: str | None = None,
    check_readme_links: bool = False,
) -> dict[str, Any]:
    """Audit a GitHub repository's launch readiness and optionally check README URLs."""
    try:
        settings = _get_settings()
        username = resolve_github_username(github_username, settings)
        async with _make_github_client(settings) as gh:
            meta = await gh.extract_repo_metadata(
                username,
                repo_name,
                include_raw_readme=True,
            )
        readme_text = meta.pop("_readme_text", None)

        link_results: list[dict[str, Any]] | None = None
        if check_readme_links:
            urls = extract_readme_urls(readme_text)
            if urls:
                link_results = await check_urls(
                    urls,
                    store=None,
                    save_history=False,
                    timeout_seconds=settings.health_timeout_seconds,
                )
            else:
                link_results = []

        return audit_repo_data(meta, readme_text, link_results=link_results)
    except (ConfigError, GitHubAPIError) as exc:
        logger.warning("audit_repo failed for %s: %s", repo_name, exc)
        return _error_response(exc)


@mcp.tool()
async def find_stale_or_archived_projects(
    stale_days: int = 180,
    include_forks: bool = False,
    github_username: str | None = None,
) -> dict[str, Any]:
    """Cross-reference GitHub, Notion, and local health history to flag archived, stale, or failing-demo projects."""
    try:
        settings = _get_settings()
        username = resolve_github_username(github_username, settings)
        store = _make_health_store(settings)
        warnings: list[str] = []

        async with _make_github_client(settings) as gh:
            github_repos = await gh.list_repos(username, include_forks=include_forks)

        notion_rows: list[dict[str, Any]] | None = None
        try:
            async with _make_notion_client(settings) as notion:
                notion_rows = await notion.list_projects()
        except (ConfigError, NotionAPIError) as exc:
            warnings.append(f"Notion cross-reference skipped: {exc}")

        result = find_stale_or_archived_projects_data(
            github_repos,
            notion_rows=notion_rows,
            health_store=store,
            stale_days=stale_days,
            include_forks=include_forks,
        )
        result["github_username"] = username
        if warnings:
            result["warnings"] = warnings
        return result
    except (ConfigError, GitHubAPIError) as exc:
        logger.warning("find_stale_or_archived_projects failed: %s", exc)
        return _error_response(exc)


@mcp.tool()
async def draft_project_copy(
    repo_name: str,
    format: str = "portfolio_card",
    github_username: str | None = None,
) -> dict[str, Any]:
    """Return verified repo facts and a format brief for 'portfolio_card', 'linkedin', or 'x_post' copy."""
    try:
        settings = _get_settings()
        username = resolve_github_username(github_username, settings)
        async with _make_github_client(settings) as gh:
            meta = await gh.extract_repo_metadata(
                username,
                repo_name,
                include_raw_readme=True,
            )
        readme_text = meta.pop("_readme_text", None)
        return build_copy_brief(meta, readme_text, copy_format=format)
    except (ConfigError, GitHubAPIError, ValueError) as exc:
        logger.warning("draft_project_copy failed for %s: %s", repo_name, exc)
        return _error_response(exc)


@mcp.tool()
async def generate_resume_bullets(
    repo_name: str,
    role_focus: str = "software",
    max_bullets: int = 3,
    github_username: str | None = None,
) -> dict[str, Any]:
    """Extract grounded repo evidence and constraints for ATS-friendly resume bullets."""
    try:
        settings = _get_settings()
        username = resolve_github_username(github_username, settings)
        async with _make_github_client(settings) as gh:
            meta = await gh.extract_repo_metadata(
                username,
                repo_name,
                include_raw_readme=True,
            )
        readme_text = meta.pop("_readme_text", None)
        return build_resume_evidence(
            meta,
            readme_text,
            role_focus=role_focus,
            max_bullets=max_bullets,
        )
    except (ConfigError, GitHubAPIError) as exc:
        logger.warning("generate_resume_bullets failed for %s: %s", repo_name, exc)
        return _error_response(exc)


@mcp.tool()
async def export_projects(
    output_format: str = "json",
    output_path: str | None = None,
    source: str = "notion",
) -> dict[str, Any]:
    """Export projects from 'notion' or 'github' as portfolio JSON or a GitHub profile Markdown table."""
    try:
        settings = _get_settings()
        src = (source or "notion").strip().lower()
        if src == "notion":
            async with _make_notion_client(settings) as notion:
                records = await notion.list_projects()
        elif src == "github":
            username = resolve_github_username(None, settings)
            async with _make_github_client(settings) as gh:
                records = await gh.list_repos(username, include_forks=False)
        else:
            raise ValueError(f"Unsupported source `{source}`. Choose 'notion' or 'github'.")

        return export_projects_data(
            records,
            output_format=output_format,
            output_path=output_path,
            source=src,
        )
    except (ConfigError, GitHubAPIError, NotionAPIError, ValueError, OSError) as exc:
        logger.warning("export_projects failed: %s", exc)
        return _error_response(exc)


def main() -> None:
    """Run the RepoLedger MCP server over stdio transport."""
    logger.info("Starting RepoLedger MCP server over stdio transport")
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
