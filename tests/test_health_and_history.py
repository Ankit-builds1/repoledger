"""Tests for async health checks, SQLite history, regression detection, and external JSON status."""

from __future__ import annotations

import json
from pathlib import Path

import httpx

from repoledger.health_checker import check_urls, load_external_health_status
from repoledger.health_store import HealthStore


async def test_health_checker_handles_fallback_timeout_invalid_and_regressions(tmp_path: Path) -> None:
    db_path = tmp_path / "health.db"
    status_file = tmp_path / "deployguard.json"
    status_file.write_text(
        json.dumps(
            {
                "results": [
                    {"url": "https://app.example.test", "status": "HEALTHY", "source": "DeployGuard"}
                ]
            }
        ),
        encoding="utf-8",
    )

    state = {"app_up": True}

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "app.example.test" in url:
            if request.method == "HEAD":
                return httpx.Response(405)  # Force GET fallback
            return httpx.Response(200 if state["app_up"] else 503)
        if "slow.example.test" in url:
            raise httpx.ReadTimeout("timed out", request=request)
        return httpx.Response(200)

    store = HealthStore(db_path)
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        # Run 1: app is HEALTHY (via GET fallback), slow times out, malformed URL is INVALID
        first = await check_urls(
            ["https://app.example.test", "https://slow.example.test", "not-a-url"],
            store=store,
            save_history=True,
            external_status_file=str(status_file),
            client=http,
        )
        by_url = {item["url"]: item for item in first}
        assert by_url["https://app.example.test"]["status"] == "HEALTHY"
        assert by_url["https://app.example.test"]["status_code"] == 200
        assert by_url["https://app.example.test"]["regression"] is False
        assert by_url["https://app.example.test"]["external_status"]["source"] == "DeployGuard"
        assert by_url["https://slow.example.test"]["status"] == "TIMEOUT"
        assert by_url["not-a-url"]["status"] == "INVALID"

        # Run 2: app drops to 503 -> regression must be flagged!
        state["app_up"] = False
        second = await check_urls(
            ["https://app.example.test", "https://slow.example.test"],
            store=store,
            save_history=True,
            client=http,
        )
        by_url_2 = {item["url"]: item for item in second}
        assert by_url_2["https://app.example.test"]["status"] == "DOWN"
        assert by_url_2["https://app.example.test"]["previous_status"] == "HEALTHY"
        assert by_url_2["https://app.example.test"]["regression"] is True
        # Already TIMEOUT -> TIMEOUT is NOT a new regression
        assert by_url_2["https://slow.example.test"]["regression"] is False

    history = store.get_history(url="https://app.example.test", limit=10)
    assert history["total_entries_returned"] == 2
    assert len(history["recent_regressions"]) == 1
    norm = next(iter(history["summary_by_url"]))
    assert history["summary_by_url"][norm]["consecutive_failures"] == 1
    assert store.get_consecutive_failures("https://slow.example.test") == 2


def test_load_external_health_status_shapes_and_bad_file(tmp_path: Path) -> None:
    dict_file = tmp_path / "map.json"
    dict_file.write_text(
        json.dumps({"https://one.example.test/": {"status": "HEALTHY"}}),
        encoding="utf-8",
    )
    loaded = load_external_health_status(dict_file)
    assert "https://one.example.test" in loaded

    bad_file = tmp_path / "broken.json"
    bad_file.write_text("{not valid json", encoding="utf-8")
    assert load_external_health_status(bad_file) == {}
    assert load_external_health_status(tmp_path / "missing.json") == {}
