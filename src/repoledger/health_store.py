"""Local SQLite store for live demo health check history and regression detection."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlparse, urlunparse

UNHEALTHY_STATUSES = {"DOWN", "TIMEOUT", "INVALID"}
REGRESSION_STATUSES = {"DOWN", "TIMEOUT"}


def normalize_check_url(url: str) -> str:
    """Normalize a URL string for consistent SQLite lookup across runs."""
    candidate = (url or "").strip()
    if not candidate:
        return ""
    try:
        parsed = urlparse(candidate)
    except ValueError:
        return candidate.lower()
    if not parsed.scheme or not parsed.netloc:
        return candidate.lower()
    path = parsed.path.rstrip("/")
    return urlunparse((parsed.scheme.lower(), parsed.netloc.lower(), path, parsed.params, parsed.query, ""))


def is_regression(previous_status: str | None, current_status: str) -> bool:
    """Return True when a URL transitioned from HEALTHY to DOWN or TIMEOUT."""
    return previous_status == "HEALTHY" and current_status in REGRESSION_STATUSES


class HealthStore:
    """Lightweight SQLite persistence layer for demo health history."""

    def __init__(self, db_path: str | Path = "./data/health_history.db") -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS health_checks (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    url TEXT NOT NULL,
                    normalized_url TEXT NOT NULL,
                    status TEXT NOT NULL,
                    status_code INTEGER,
                    latency_ms REAL,
                    final_url TEXT,
                    error TEXT,
                    regression INTEGER NOT NULL DEFAULT 0,
                    previous_status TEXT,
                    checked_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_health_url_time
                ON health_checks (normalized_url, checked_at DESC, id DESC)
                """
            )
            conn.commit()

    def get_latest(self, url: str) -> dict[str, Any] | None:
        """Return the most recent health check row for `url`, if any."""
        norm = normalize_check_url(url)
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT * FROM health_checks
                WHERE normalized_url = ?
                ORDER BY checked_at DESC, id DESC
                LIMIT 1
                """,
                (norm,),
            ).fetchone()
        return self._row_to_dict(row) if row else None

    def record_check(
        self,
        *,
        url: str,
        status: str,
        status_code: int | None = None,
        latency_ms: float | None = None,
        final_url: str | None = None,
        error: str | None = None,
        checked_at: str | None = None,
    ) -> dict[str, Any]:
        """Persist a health check entry and automatically compute regression state."""
        norm = normalize_check_url(url)
        previous = self.get_latest(url)
        previous_status = previous["status"] if previous else None
        regression = is_regression(previous_status, status)
        timestamp = checked_at or datetime.now(timezone.utc).isoformat()

        with self._connect() as conn:
            cursor = conn.execute(
                """
                INSERT INTO health_checks (
                    url, normalized_url, status, status_code, latency_ms,
                    final_url, error, regression, previous_status, checked_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    url.strip(),
                    norm,
                    status,
                    status_code,
                    round(latency_ms, 2) if latency_ms is not None else None,
                    final_url,
                    error,
                    int(regression),
                    previous_status,
                    timestamp,
                ),
            )
            conn.commit()
            row_id = cursor.lastrowid

        return {
            "id": row_id,
            "url": url.strip(),
            "normalized_url": norm,
            "status": status,
            "status_code": status_code,
            "latency_ms": round(latency_ms, 2) if latency_ms is not None else None,
            "final_url": final_url,
            "error": error,
            "regression": regression,
            "previous_status": previous_status,
            "checked_at": timestamp,
        }

    def get_consecutive_failures(self, url: str) -> int:
        """Count consecutive non-HEALTHY checks from the latest record backwards."""
        norm = normalize_check_url(url)
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT status FROM health_checks
                WHERE normalized_url = ?
                ORDER BY checked_at DESC, id DESC
                LIMIT 50
                """,
                (norm,),
            ).fetchall()
        count = 0
        for row in rows:
            if row["status"] in UNHEALTHY_STATUSES:
                count += 1
            else:
                break
        return count

    def get_history(self, url: str | None = None, limit: int = 20) -> dict[str, Any]:
        """Return recent check entries plus per-URL failure/regression summaries."""
        safe_limit = max(1, min(int(limit), 200))
        with self._connect() as conn:
            if url:
                norm = normalize_check_url(url)
                rows = conn.execute(
                    """
                    SELECT * FROM health_checks
                    WHERE normalized_url = ?
                    ORDER BY checked_at DESC, id DESC
                    LIMIT ?
                    """,
                    (norm, safe_limit),
                ).fetchall()
                urls_to_summarize = [norm]
            else:
                rows = conn.execute(
                    """
                    SELECT * FROM health_checks
                    ORDER BY checked_at DESC, id DESC
                    LIMIT ?
                    """,
                    (safe_limit,),
                ).fetchall()
                distinct_rows = conn.execute(
                    "SELECT DISTINCT normalized_url FROM health_checks ORDER BY normalized_url ASC"
                ).fetchall()
                urls_to_summarize = [str(r["normalized_url"]) for r in distinct_rows]

            summary_by_url: dict[str, dict[str, Any]] = {}
            for norm_url in urls_to_summarize:
                url_rows = conn.execute(
                    """
                    SELECT * FROM health_checks
                    WHERE normalized_url = ?
                    ORDER BY checked_at DESC, id DESC
                    LIMIT 50
                    """,
                    (norm_url,),
                ).fetchall()
                if not url_rows:
                    continue
                consecutive_failures = 0
                for r in url_rows:
                    if r["status"] in UNHEALTHY_STATUSES:
                        consecutive_failures += 1
                    else:
                        break
                regressions = [
                    self._row_to_dict(r) for r in url_rows if bool(r["regression"])
                ]
                latest = self._row_to_dict(url_rows[0])
                summary_by_url[norm_url] = {
                    "url": latest["url"],
                    "latest_status": latest["status"],
                    "latest_status_code": latest["status_code"],
                    "latest_latency_ms": latest["latency_ms"],
                    "last_checked_at": latest["checked_at"],
                    "consecutive_failures": consecutive_failures,
                    "regression_count": len(regressions),
                    "latest_regression": bool(latest["regression"]),
                    "total_checks_sampled": len(url_rows),
                }

        entries = [self._row_to_dict(r) for r in rows]
        recent_regressions = [entry for entry in entries if entry["regression"]]

        return {
            "db_path": str(self.db_path),
            "query_url": url,
            "limit": safe_limit,
            "total_entries_returned": len(entries),
            "entries": entries,
            "summary_by_url": summary_by_url,
            "recent_regressions": recent_regressions,
        }

    @staticmethod
    def _row_to_dict(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": row["id"],
            "url": row["url"],
            "normalized_url": row["normalized_url"],
            "status": row["status"],
            "status_code": row["status_code"],
            "latency_ms": row["latency_ms"],
            "final_url": row["final_url"],
            "error": row["error"],
            "regression": bool(row["regression"]),
            "previous_status": row["previous_status"],
            "checked_at": row["checked_at"],
        }
