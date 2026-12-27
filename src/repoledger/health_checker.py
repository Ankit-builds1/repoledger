"""Async live demo URL health checker with optional external JSON status reader."""

from __future__ import annotations

import asyncio
import json
import logging
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx

from repoledger.config import clean_http_url
from repoledger.health_store import HealthStore, is_regression, normalize_check_url

logger = logging.getLogger(__name__)

_HEAD_FALLBACK_STATUSES = {400, 403, 405, 501}


def load_external_health_status(path: str | Path | None) -> dict[str, dict[str, Any]]:
    """Load an optional local JSON status file (e.g. from DeployGuard AI).

    Supports:
    - `{"https://example.com": {"status": "HEALTHY", ...}}`
    - `{"results": [{"url": "https://example.com", "status": "DOWN", ...}]}`
    - `{"services": [...]}` / `{"urls": [...]}`
    - `[{"url": "https://example.com", ...}]`
    """
    if not path:
        return {}
    file_path = Path(path)
    if not file_path.is_file():
        return {}
    try:
        raw = json.loads(file_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        logger.warning("Could not read HEALTH_STATUS_FILE (%s): %s", file_path, exc)
        return {}

    records: dict[str, dict[str, Any]] = {}
    if isinstance(raw, list):
        for item in raw:
            if isinstance(item, dict) and item.get("url"):
                records[normalize_check_url(str(item["url"]))] = item
    elif isinstance(raw, dict):
        for list_key in ("results", "services", "urls", "checks"):
            if isinstance(raw.get(list_key), list):
                for item in raw[list_key]:
                    if isinstance(item, dict) and item.get("url"):
                        records[normalize_check_url(str(item["url"]))] = item
                return records
        for key, value in raw.items():
            if isinstance(value, dict) and key.startswith(("http://", "https://")):
                records[normalize_check_url(key)] = value
    return records


async def check_single_url(
    url: str,
    client: httpx.AsyncClient,
    timeout_seconds: float = 10.0,
) -> dict[str, Any]:
    """Check one URL using HEAD (with GET fallback) and classify its health."""
    checked_at = datetime.now(timezone.utc).isoformat()
    cleaned = clean_http_url(url)
    if not cleaned:
        return {
            "url": (url or "").strip(),
            "status": "INVALID",
            "status_code": None,
            "latency_ms": None,
            "final_url": None,
            "error": "Malformed or non-HTTP(S) URL.",
            "checked_at": checked_at,
        }

    start = time.perf_counter()
    try:
        response = await client.head(cleaned, follow_redirects=True, timeout=timeout_seconds)
        if response.status_code in _HEAD_FALLBACK_STATUSES:
            response = await client.get(cleaned, follow_redirects=True, timeout=timeout_seconds)
        latency_ms = round((time.perf_counter() - start) * 1000, 2)
        status = "HEALTHY" if 200 <= response.status_code < 400 else "DOWN"
        return {
            "url": cleaned,
            "status": status,
            "status_code": response.status_code,
            "latency_ms": latency_ms,
            "final_url": str(response.url),
            "error": None if status == "HEALTHY" else f"HTTP {response.status_code}",
            "checked_at": checked_at,
        }
    except httpx.TimeoutException:
        latency_ms = round((time.perf_counter() - start) * 1000, 2)
        return {
            "url": cleaned,
            "status": "TIMEOUT",
            "status_code": None,
            "latency_ms": latency_ms,
            "final_url": None,
            "error": f"Request timed out after {timeout_seconds:.1f}s.",
            "checked_at": checked_at,
        }
    except httpx.RequestError as exc:
        latency_ms = round((time.perf_counter() - start) * 1000, 2)
        return {
            "url": cleaned,
            "status": "DOWN",
            "status_code": None,
            "latency_ms": latency_ms,
            "final_url": None,
            "error": str(exc),
            "checked_at": checked_at,
        }


async def check_urls(
    urls: list[str],
    *,
    store: HealthStore | None = None,
    save_history: bool = True,
    timeout_seconds: float = 10.0,
    external_status_file: str | None = None,
    client: httpx.AsyncClient | None = None,
    max_concurrency: int = 8,
) -> list[dict[str, Any]]:
    """Asynchronously check multiple URLs, detect regressions, and optionally persist history."""
    if not urls:
        return []

    external_map = load_external_health_status(external_status_file)
    semaphore = asyncio.Semaphore(max(1, max_concurrency))
    owns_client = client is None
    http_client = client or httpx.AsyncClient(
        headers={"User-Agent": "repoledger-health-check/0.1.0"},
        follow_redirects=True,
    )

    async def _run_one(raw_url: str) -> dict[str, Any]:
        async with semaphore:
            result = await check_single_url(raw_url, http_client, timeout_seconds=timeout_seconds)
        norm = normalize_check_url(result["url"])
        previous = store.get_latest(result["url"]) if store is not None else None
        previous_status = previous["status"] if previous else None
        regression = is_regression(previous_status, result["status"])

        if store is not None and save_history:
            saved = store.record_check(
                url=result["url"],
                status=result["status"],
                status_code=result["status_code"],
                latency_ms=result["latency_ms"],
                final_url=result["final_url"],
                error=result["error"],
                checked_at=result["checked_at"],
            )
            result["previous_status"] = saved["previous_status"]
            result["regression"] = saved["regression"]
            result["history_saved"] = True
        else:
            result["previous_status"] = previous_status
            result["regression"] = regression
            result["history_saved"] = False

        if norm in external_map:
            result["external_status"] = external_map[norm]
        return result

    try:
        return list(await asyncio.gather(*(_run_one(u) for u in urls)))
    finally:
        if owns_client:
            await http_client.aclose()
