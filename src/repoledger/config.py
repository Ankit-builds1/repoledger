"""Configuration loading, validation, and URL normalization helpers for RepoLedger."""

from __future__ import annotations

import os
from pathlib import Path
from urllib.parse import urlparse, urlunparse

from dotenv import load_dotenv
from pydantic import BaseModel, Field


class ConfigError(RuntimeError):
    """Raised when required environment configuration is missing or invalid."""


class NotionPropertyMap(BaseModel):
    """Configurable Notion database property names."""

    project_name: str = Field(default="Project Name")
    github_url: str = Field(default="GitHub URL")
    live_demo_url: str = Field(default="Live Demo URL")
    short_brief: str = Field(default="Short Brief")
    tech_stack: str = Field(default="Tech Stack")


class Settings(BaseModel):
    """Runtime settings loaded exclusively from environment variables."""

    github_username: str | None = None
    github_token: str | None = None
    notion_api_key: str | None = None
    notion_database_id: str | None = None
    notion_api_version: str = "2022-06-28"
    notion_properties: NotionPropertyMap = Field(default_factory=NotionPropertyMap)
    health_db_path: str = "./data/health_history.db"
    health_timeout_seconds: float = 10.0
    health_status_file: str | None = None


def _clean_env(value: str | None) -> str | None:
    if value is None:
        return None
    stripped = value.strip()
    return stripped or None


def load_settings(env_file: str | Path | None = None) -> Settings:
    """Load settings from `.env` (without overriding existing process env vars)."""
    if env_file is not None:
        load_dotenv(dotenv_path=env_file, override=False)
    else:
        load_dotenv(override=False)

    timeout_raw = _clean_env(os.getenv("HEALTH_TIMEOUT_SECONDS"))
    timeout_seconds = 10.0
    if timeout_raw is not None:
        try:
            parsed = float(timeout_raw)
            if parsed > 0:
                timeout_seconds = parsed
        except ValueError:
            timeout_seconds = 10.0

    prop_map = NotionPropertyMap(
        project_name=_clean_env(os.getenv("NOTION_PROP_PROJECT_NAME")) or "Project Name",
        github_url=_clean_env(os.getenv("NOTION_PROP_GITHUB_URL")) or "GitHub URL",
        live_demo_url=_clean_env(os.getenv("NOTION_PROP_LIVE_DEMO_URL")) or "Live Demo URL",
        short_brief=_clean_env(os.getenv("NOTION_PROP_SHORT_BRIEF")) or "Short Brief",
        tech_stack=_clean_env(os.getenv("NOTION_PROP_TECH_STACK")) or "Tech Stack",
    )

    return Settings(
        github_username=_clean_env(os.getenv("GITHUB_USERNAME")),
        github_token=_clean_env(os.getenv("GITHUB_TOKEN")),
        notion_api_key=_clean_env(os.getenv("NOTION_API_KEY")),
        notion_database_id=_clean_env(os.getenv("NOTION_DATABASE_ID")),
        notion_api_version=_clean_env(os.getenv("NOTION_API_VERSION")) or "2022-06-28",
        notion_properties=prop_map,
        health_db_path=_clean_env(os.getenv("HEALTH_DB_PATH")) or "./data/health_history.db",
        health_timeout_seconds=timeout_seconds,
        health_status_file=_clean_env(os.getenv("HEALTH_STATUS_FILE")),
    )


def resolve_github_username(override: str | None, settings: Settings) -> str:
    """Resolve GitHub username from tool argument or `GITHUB_USERNAME` env var."""
    username = _clean_env(override) or settings.github_username
    if not username:
        raise ConfigError(
            "GitHub username is missing. Pass `github_username` to the tool or set "
            "`GITHUB_USERNAME` in your `.env` file (see `.env.example`)."
        )
    return username


def require_notion_settings(settings: Settings) -> tuple[str, str]:
    """Return `(api_key, database_id)` or raise an actionable `ConfigError`."""
    missing: list[str] = []
    if not settings.notion_api_key:
        missing.append("NOTION_API_KEY")
    if not settings.notion_database_id:
        missing.append("NOTION_DATABASE_ID")
    if missing:
        joined = ", ".join(missing)
        raise ConfigError(
            f"Missing Notion configuration: {joined}. Add these variables to your `.env` file "
            "and share your Notion database with the integration before retrying."
        )
    assert settings.notion_api_key is not None and settings.notion_database_id is not None
    return settings.notion_api_key, settings.notion_database_id


def clean_http_url(url: str | None) -> str | None:
    """Return a trimmed `http://` or `https://` URL string, or `None` if invalid."""
    if not url:
        return None
    candidate = url.strip()
    if not candidate or any(ch.isspace() for ch in candidate):
        return None
    if candidate.startswith(("www.", "WWW.")):
        candidate = f"https://{candidate}"
    try:
        parsed = urlparse(candidate)
    except ValueError:
        return None
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc:
        return None
    return candidate


def normalize_github_url(url: str | None) -> str:
    """Normalize a GitHub repository URL for reliable diffing and deduplication.

    Examples:
        "http://www.GitHub.com/Org/Repo.git/?tab=readme#top" -> "https://github.com/org/repo"
    """
    if not url:
        return ""
    candidate = url.strip()
    if not candidate:
        return ""
    if candidate.startswith("git@github.com:"):
        candidate = "https://github.com/" + candidate.removeprefix("git@github.com:")
    elif candidate.startswith(("github.com/", "www.github.com/")):
        candidate = "https://" + candidate
    try:
        parsed = urlparse(candidate)
    except ValueError:
        return ""
    if not parsed.netloc:
        return ""

    host = parsed.netloc.lower()
    if host == "www.github.com":
        host = "github.com"

    path = parsed.path.rstrip("/")
    if path.lower().endswith(".git"):
        path = path[:-4].rstrip("/")

    # Keep normalized lowercase repo path for GitHub URLs
    scheme = "https" if host == "github.com" else parsed.scheme.lower()
    return urlunparse((scheme, host, path.lower(), "", "", ""))
