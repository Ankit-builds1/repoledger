"""Async Notion REST API client for reading and upserting project rows."""

from __future__ import annotations

import logging
from typing import Any

import httpx

from repoledger.config import NotionPropertyMap, clean_http_url, normalize_github_url

logger = logging.getLogger(__name__)

NOTION_API_BASE = "https://api.notion.com/v1"
NOTION_MAX_RICH_TEXT = 2000


class NotionAPIError(RuntimeError):
    """Raised when a Notion API request fails."""

    def __init__(self, message: str, *, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


def _extract_title(prop: dict[str, Any] | None) -> str:
    if not isinstance(prop, dict):
        return ""
    items = prop.get("title") or []
    return "".join(str(item.get("plain_text", "")) for item in items if isinstance(item, dict)).strip()


def _extract_rich_text(prop: dict[str, Any] | None) -> str:
    if not isinstance(prop, dict):
        return ""
    items = prop.get("rich_text") or []
    return "".join(str(item.get("plain_text", "")) for item in items if isinstance(item, dict)).strip()


def _extract_url(prop: dict[str, Any] | None) -> str | None:
    if not isinstance(prop, dict):
        return None
    val = prop.get("url")
    if isinstance(val, str) and val.strip():
        return val.strip()
    return None


def _extract_multi_select(prop: dict[str, Any] | None) -> list[str]:
    if not isinstance(prop, dict):
        return []
    items = prop.get("multi_select") or []
    return [
        str(item["name"]).strip()
        for item in items
        if isinstance(item, dict) and item.get("name")
    ]


def _clean_multi_select_names(tech_stack: list[str]) -> list[str]:
    """Deduplicate tech names and remove commas (disallowed by Notion multi_select)."""
    seen: set[str] = set()
    cleaned: list[str] = []
    for item in tech_stack:
        name = str(item).replace(",", " / ").strip()[:100]
        if not name:
            continue
        key = name.lower()
        if key not in seen:
            seen.add(key)
            cleaned.append(name)
    return cleaned


def parse_notion_page(page: dict[str, Any], prop_map: NotionPropertyMap) -> dict[str, Any]:
    """Extract normalized project fields from a raw Notion page object."""
    props = page.get("properties") if isinstance(page.get("properties"), dict) else {}
    github_url = _extract_url(props.get(prop_map.github_url))
    return {
        "page_id": page.get("id"),
        "page_url": page.get("url"),
        "project_name": _extract_title(props.get(prop_map.project_name)),
        "github_url": github_url,
        "normalized_github_url": normalize_github_url(github_url),
        "live_demo_url": _extract_url(props.get(prop_map.live_demo_url)),
        "short_brief": _extract_rich_text(props.get(prop_map.short_brief)),
        "tech_stack": _extract_multi_select(props.get(prop_map.tech_stack)),
        "available_properties": sorted(props.keys()),
    }


def build_properties_payload(
    *,
    project_name: str,
    github_url: str,
    live_demo_url: str | None,
    short_brief: str,
    tech_stack: list[str],
    prop_map: NotionPropertyMap,
) -> dict[str, Any]:
    """Build a Notion API `properties` payload using the configured property map."""
    clean_demo = clean_http_url(live_demo_url)
    clean_brief = (short_brief or "").strip()[:NOTION_MAX_RICH_TEXT]
    clean_tech = _clean_multi_select_names(tech_stack)

    return {
        prop_map.project_name: {
            "title": [{"text": {"content": project_name.strip()}}],
        },
        prop_map.github_url: {
            "url": github_url.strip(),
        },
        prop_map.live_demo_url: {
            "url": clean_demo,
        },
        prop_map.short_brief: {
            "rich_text": ([{"text": {"content": clean_brief}}] if clean_brief else []),
        },
        prop_map.tech_stack: {
            "multi_select": [{"name": item} for item in clean_tech],
        },
    }


def _compute_field_changes(existing: dict[str, Any], desired: dict[str, Any]) -> dict[str, dict[str, Any]]:
    changes: dict[str, dict[str, Any]] = {}
    for field in ("project_name", "github_url", "live_demo_url", "short_brief"):
        old_val = existing.get(field)
        new_val = desired.get(field)
        if (old_val or None) != (new_val or None):
            changes[field] = {"from": old_val, "to": new_val}

    old_stack = sorted({item.lower(): item for item in existing.get("tech_stack") or []}.keys())
    new_stack = sorted({item.lower(): item for item in desired.get("tech_stack") or []}.keys())
    if old_stack != new_stack:
        changes["tech_stack"] = {
            "from": existing.get("tech_stack") or [],
            "to": desired.get("tech_stack") or [],
        }
    return changes


def diff_github_vs_notion_records(
    github_repos: list[dict[str, Any]],
    notion_rows: list[dict[str, Any]],
    *,
    include_forks: bool = False,
) -> dict[str, Any]:
    """Compare GitHub repos against Notion rows by normalized GitHub URL."""
    filtered_gh = [
        repo
        for repo in github_repos
        if not repo.get("private") and (include_forks or not repo.get("fork"))
    ]

    gh_by_norm: dict[str, dict[str, Any]] = {}
    for repo in filtered_gh:
        url = repo.get("html_url") or repo.get("github_url") or ""
        norm = normalize_github_url(url)
        if norm:
            gh_by_norm[norm] = repo

    notion_by_norm: dict[str, dict[str, Any]] = {}
    rows_without_url: list[dict[str, Any]] = []
    for row in notion_rows:
        norm = row.get("normalized_github_url") or normalize_github_url(row.get("github_url"))
        if norm:
            notion_by_norm[norm] = row
        else:
            rows_without_url.append(
                {
                    "page_id": row.get("page_id"),
                    "project_name": row.get("project_name"),
                    "github_url": row.get("github_url"),
                }
            )

    missing_in_notion = [
        {
            "repo_name": repo.get("name") or repo.get("repo_name"),
            "github_url": repo.get("html_url") or repo.get("github_url"),
            "live_demo_url": clean_http_url(repo.get("homepage") or repo.get("live_demo_url")),
            "description": repo.get("description"),
            "archived": bool(repo.get("archived", False)),
            "is_fork": bool(repo.get("fork", False)),
            "last_pushed_at": repo.get("pushed_at") or repo.get("last_pushed_at"),
        }
        for norm, repo in gh_by_norm.items()
        if norm not in notion_by_norm
    ]

    in_notion_not_github = [
        {
            "page_id": row.get("page_id"),
            "project_name": row.get("project_name"),
            "github_url": row.get("github_url"),
            "live_demo_url": row.get("live_demo_url"),
        }
        for norm, row in notion_by_norm.items()
        if norm not in gh_by_norm
    ]

    matched = [
        {
            "repo_name": gh_by_norm[norm].get("name") or gh_by_norm[norm].get("repo_name"),
            "project_name": notion_by_norm[norm].get("project_name"),
            "github_url": gh_by_norm[norm].get("html_url") or gh_by_norm[norm].get("github_url"),
            "page_id": notion_by_norm[norm].get("page_id"),
        }
        for norm in gh_by_norm
        if norm in notion_by_norm
    ]

    return {
        "missing_in_notion": missing_in_notion,
        "in_notion_not_github": in_notion_not_github,
        "matched": matched,
        "notion_rows_without_github_url": rows_without_url,
        "total_github_repos": len(filtered_gh),
        "total_notion_rows": len(notion_rows),
    }


class NotionClient:
    """Async client for reading and upserting pages in a Notion database."""

    def __init__(
        self,
        api_key: str,
        database_id: str,
        property_map: NotionPropertyMap | None = None,
        api_version: str = "2022-06-28",
        client: httpx.AsyncClient | None = None,
        timeout_seconds: float = 15.0,
    ) -> None:
        self._api_key = api_key
        self._database_id = database_id
        self.property_map = property_map or NotionPropertyMap()
        self._api_version = api_version
        self._external_client = client
        self._client = client
        self._timeout_seconds = timeout_seconds

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self._api_key}",
            "Notion-Version": self._api_version,
            "Content-Type": "application/json",
        }

    async def __aenter__(self) -> NotionClient:
        if self._client is None:
            self._client = httpx.AsyncClient(
                base_url=NOTION_API_BASE,
                headers=self._headers(),
                timeout=self._timeout_seconds,
            )
        return self

    async def __aexit__(self, *_: object) -> None:
        if self._client is not None and self._external_client is None:
            await self._client.aclose()
            self._client = None

    def _ensure_client(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(
                base_url=NOTION_API_BASE,
                headers=self._headers(),
                timeout=self._timeout_seconds,
            )
        return self._client

    def _raise_for_status(self, response: httpx.Response, context: str) -> None:
        if response.status_code < 400:
            return
        detail = response.text[:400]
        if response.status_code == 401:
            raise NotionAPIError(
                f"Notion authentication failed during {context} (HTTP 401). "
                "Verify `NOTION_API_KEY` in `.env`.",
                status_code=401,
            )
        if response.status_code == 404:
            raise NotionAPIError(
                f"Notion database `{self._database_id}` was not found during {context} (HTTP 404). "
                "Double-check `NOTION_DATABASE_ID` and make sure the database is shared with your integration.",
                status_code=404,
            )
        raise NotionAPIError(
            f"Notion API error {response.status_code} during {context}: {detail}",
            status_code=response.status_code,
        )

    async def list_projects(self) -> list[dict[str, Any]]:
        """Query all rows in the configured Notion database."""
        client = self._ensure_client()
        rows: list[dict[str, Any]] = []
        cursor: str | None = None

        while True:
            body: dict[str, Any] = {"page_size": 100}
            if cursor:
                body["start_cursor"] = cursor
            try:
                response = await client.post(
                    f"{NOTION_API_BASE}/databases/{self._database_id}/query",
                    headers=self._headers(),
                    json=body,
                )
            except httpx.TimeoutException as exc:
                raise NotionAPIError("Notion API request timed out while querying database.") from exc
            except httpx.RequestError as exc:
                raise NotionAPIError(f"Notion API network error: {exc}") from exc

            self._raise_for_status(response, "database query")
            try:
                payload = response.json()
            except ValueError as exc:
                raise NotionAPIError("Notion API returned invalid JSON.") from exc

            for page in payload.get("results") or []:
                if isinstance(page, dict):
                    rows.append(parse_notion_page(page, self.property_map))

            if payload.get("has_more") and payload.get("next_cursor"):
                cursor = str(payload["next_cursor"])
            else:
                break

        return rows

    async def upsert_project(
        self,
        *,
        project_name: str,
        github_url: str,
        live_demo_url: str | None,
        short_brief: str,
        tech_stack: list[str],
        dry_run: bool = True,
        existing_rows: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """Update an existing Notion row matched by normalized `GitHub URL`, or create one."""
        norm_url = normalize_github_url(github_url)
        if not norm_url:
            raise NotionAPIError(f"Invalid GitHub URL provided for upsert: `{github_url}`.")

        rows = existing_rows if existing_rows is not None else await self.list_projects()
        existing = next((row for row in rows if row.get("normalized_github_url") == norm_url), None)

        clean_demo = clean_http_url(live_demo_url)
        clean_tech = _clean_multi_select_names(tech_stack)
        desired = {
            "project_name": project_name.strip(),
            "github_url": github_url.strip(),
            "live_demo_url": clean_demo,
            "short_brief": (short_brief or "").strip()[:NOTION_MAX_RICH_TEXT],
            "tech_stack": clean_tech,
        }
        payload_props = build_properties_payload(
            project_name=desired["project_name"],
            github_url=desired["github_url"],
            live_demo_url=desired["live_demo_url"],
            short_brief=desired["short_brief"],
            tech_stack=desired["tech_stack"],
            prop_map=self.property_map,
        )

        if existing:
            changes = _compute_field_changes(existing, desired)
            action = "update" if changes else "noop"
        else:
            changes = {k: {"from": None, "to": v} for k, v in desired.items() if v}
            action = "create"

        summary: dict[str, Any] = {
            "action": action,
            "dry_run": dry_run,
            "applied": False,
            "project_name": desired["project_name"],
            "github_url": desired["github_url"],
            "normalized_github_url": norm_url,
            "live_demo_url": desired["live_demo_url"],
            "short_brief": desired["short_brief"],
            "tech_stack": desired["tech_stack"],
            "page_id": existing.get("page_id") if existing else None,
            "changes": changes,
            "property_mapping": self.property_map.model_dump(),
        }

        if dry_run or action == "noop":
            return summary

        client = self._ensure_client()
        try:
            if action == "update" and existing and existing.get("page_id"):
                response = await client.patch(
                    f"{NOTION_API_BASE}/pages/{existing['page_id']}",
                    headers=self._headers(),
                    json={"properties": payload_props},
                )
                self._raise_for_status(response, f"updating page {existing['page_id']}")
            else:
                response = await client.post(
                    f"{NOTION_API_BASE}/pages",
                    headers=self._headers(),
                    json={
                        "parent": {"database_id": self._database_id},
                        "properties": payload_props,
                    },
                )
                self._raise_for_status(response, f"creating page for {project_name}")
        except httpx.TimeoutException as exc:
            raise NotionAPIError(f"Notion API timed out while performing {action}.") from exc
        except httpx.RequestError as exc:
            raise NotionAPIError(f"Notion API network error during {action}: {exc}") from exc

        result_page = response.json()
        summary["applied"] = True
        summary["page_id"] = result_page.get("id")
        summary["page_url"] = result_page.get("url")
        return summary
