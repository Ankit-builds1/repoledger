"""Async GitHub REST API client plus grounded README and manifest parsers."""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import re
import tomllib
from datetime import datetime, timezone
from typing import Any

import httpx

from repoledger.config import clean_http_url

logger = logging.getLogger(__name__)

GITHUB_API_BASE = "https://api.github.com"
MANIFEST_FILES = ("requirements.txt", "pyproject.toml", "package.json", "Dockerfile")

# Curated display names for well-known packages and tools extracted from manifests.
PACKAGE_DISPLAY_MAP: dict[str, str] = {
    # Python
    "fastapi": "FastAPI",
    "flask": "Flask",
    "django": "Django",
    "starlette": "Starlette",
    "uvicorn": "Uvicorn",
    "gunicorn": "Gunicorn",
    "pydantic": "Pydantic",
    "httpx": "HTTPX",
    "requests": "Requests",
    "aiohttp": "aiohttp",
    "sqlalchemy": "SQLAlchemy",
    "alembic": "Alembic",
    "psycopg": "PostgreSQL",
    "psycopg2": "PostgreSQL",
    "psycopg2-binary": "PostgreSQL",
    "asyncpg": "PostgreSQL",
    "pymongo": "MongoDB",
    "motor": "MongoDB",
    "redis": "Redis",
    "celery": "Celery",
    "pandas": "pandas",
    "numpy": "NumPy",
    "scipy": "SciPy",
    "scikit-learn": "scikit-learn",
    "sklearn": "scikit-learn",
    "torch": "PyTorch",
    "pytorch": "PyTorch",
    "tensorflow": "TensorFlow",
    "keras": "Keras",
    "transformers": "Transformers",
    "langchain": "LangChain",
    "langgraph": "LangGraph",
    "openai": "OpenAI API",
    "anthropic": "Anthropic API",
    "google-genai": "Gemini API",
    "google-generativeai": "Gemini API",
    "mcp": "MCP",
    "streamlit": "Streamlit",
    "gradio": "Gradio",
    "playwright": "Playwright",
    "beautifulsoup4": "BeautifulSoup",
    "pytest": "pytest",
    "typer": "Typer",
    "click": "Click",
    "rich": "Rich",
    "python-dotenv": "python-dotenv",
    "xgboost": "XGBoost",
    "lightgbm": "LightGBM",
    "matplotlib": "Matplotlib",
    "plotly": "Plotly",
    "seaborn": "Seaborn",
    "opencv-python": "OpenCV",
    "pillow": "Pillow",
    "spacy": "spaCy",
    "sentence-transformers": "Sentence Transformers",
    "chromadb": "ChromaDB",
    "faiss-cpu": "FAISS",
    "faiss-gpu": "FAISS",
    "qdrant-client": "Qdrant",
    "supabase": "Supabase",
    "boto3": "AWS SDK",
    # JavaScript / TypeScript
    "next": "Next.js",
    "react": "React",
    "react-dom": "React",
    "vue": "Vue.js",
    "nuxt": "Nuxt",
    "svelte": "Svelte",
    "astro": "Astro",
    "express": "Express",
    "fastify": "Fastify",
    "hono": "Hono",
    "nestjs": "NestJS",
    "@nestjs/core": "NestJS",
    "typescript": "TypeScript",
    "tailwindcss": "Tailwind CSS",
    "vite": "Vite",
    "webpack": "Webpack",
    "prisma": "Prisma",
    "@prisma/client": "Prisma",
    "drizzle-orm": "Drizzle ORM",
    "mongoose": "MongoDB",
    "pg": "PostgreSQL",
    "ioredis": "Redis",
    "zod": "Zod",
    "graphql": "GraphQL",
    "apollo-server": "Apollo GraphQL",
    "socket.io": "Socket.IO",
    "electron": "Electron",
    "jest": "Jest",
    "vitest": "Vitest",
    "cypress": "Cypress",
    "@playwright/test": "Playwright",
    "three": "Three.js",
    "d3": "D3.js",
    "framer-motion": "Framer Motion",
    "@supabase/supabase-js": "Supabase",
    "firebase": "Firebase",
    "stripe": "Stripe",
    "ai": "Vercel AI SDK",
    "@modelcontextprotocol/sdk": "MCP",
}

TOPIC_DISPLAY_MAP: dict[str, str] = {
    "python": "Python",
    "typescript": "TypeScript",
    "javascript": "JavaScript",
    "rust": "Rust",
    "go": "Go",
    "golang": "Go",
    "java": "Java",
    "cpp": "C++",
    "csharp": "C#",
    "nextjs": "Next.js",
    "nextjs14": "Next.js",
    "nextjs15": "Next.js",
    "react": "React",
    "reactjs": "React",
    "vue": "Vue.js",
    "vuejs": "Vue.js",
    "svelte": "Svelte",
    "sveltekit": "SvelteKit",
    "fastapi": "FastAPI",
    "flask": "Flask",
    "django": "Django",
    "nodejs": "Node.js",
    "express": "Express",
    "tailwindcss": "Tailwind CSS",
    "tailwind": "Tailwind CSS",
    "docker": "Docker",
    "kubernetes": "Kubernetes",
    "postgresql": "PostgreSQL",
    "postgres": "PostgreSQL",
    "sqlite": "SQLite",
    "mongodb": "MongoDB",
    "redis": "Redis",
    "graphql": "GraphQL",
    "pytorch": "PyTorch",
    "tensorflow": "TensorFlow",
    "scikit-learn": "scikit-learn",
    "langchain": "LangChain",
    "streamlit": "Streamlit",
    "gradio": "Gradio",
    "supabase": "Supabase",
    "prisma": "Prisma",
    "mcp": "MCP",
    "fastmcp": "FastMCP",
}

_DEP_NAME_RE = re.compile(r"^\s*([A-Za-z0-9][A-Za-z0-9._-]*)")
_FROM_RE = re.compile(r"^\s*FROM\s+(?:--platform=\S+\s+)?([^\s]+)", re.IGNORECASE | re.MULTILINE)
_NEXT_LINK_RE = re.compile(r'<([^>]+)>;\s*rel="next"')
_MD_IMAGE_RE = re.compile(r"!\[[^\]]*\]\([^)]+\)")
_MD_LINK_RE = re.compile(r"\[([^\]]+)\]\([^)]+\)")
_HTML_TAG_RE = re.compile(r"<[^>]+>")


class GitHubAPIError(RuntimeError):
    """Raised when a GitHub API request fails."""

    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        is_rate_limit: bool = False,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.is_rate_limit = is_rate_limit


def _normalize_dep_key(raw: str) -> str:
    match = _DEP_NAME_RE.match(raw.strip())
    if not match:
        return ""
    return re.sub(r"[-_.]+", "-", match.group(1).lower())


def _dedupe_preserve_order(items: list[str]) -> list[str]:
    seen: set[str] = set()
    output: list[str] = []
    for item in items:
        clean = item.strip()
        if not clean:
            continue
        key = clean.lower()
        if key not in seen:
            seen.add(key)
            output.append(clean)
    return output


def _parse_requirements_txt(content: str) -> list[str]:
    found: list[str] = []
    for line in content.splitlines():
        stripped = line.split("#", 1)[0].strip()
        if not stripped or stripped.startswith(("-", "git+", "http://", "https://")):
            continue
        key = _normalize_dep_key(stripped)
        if key in PACKAGE_DISPLAY_MAP:
            found.append(PACKAGE_DISPLAY_MAP[key])
        elif key.replace("-", "_") in PACKAGE_DISPLAY_MAP:
            found.append(PACKAGE_DISPLAY_MAP[key.replace("-", "_")])
    return found


def _parse_pyproject_toml(content: str) -> list[str]:
    found: list[str] = []
    try:
        data = tomllib.loads(content)
    except tomllib.TOMLDecodeError:
        return found

    raw_deps: list[str] = []
    project = data.get("project")
    if isinstance(project, dict):
        deps = project.get("dependencies")
        if isinstance(deps, list):
            raw_deps.extend(str(d) for d in deps)
        opt_deps = project.get("optional-dependencies")
        if isinstance(opt_deps, dict):
            for group in opt_deps.values():
                if isinstance(group, list):
                    raw_deps.extend(str(d) for d in group)

    poetry_deps = data.get("tool", {}).get("poetry", {}).get("dependencies", {})
    if isinstance(poetry_deps, dict):
        raw_deps.extend(str(k) for k in poetry_deps.keys() if k.lower() != "python")

    for dep in raw_deps:
        key = _normalize_dep_key(dep)
        if key in PACKAGE_DISPLAY_MAP:
            found.append(PACKAGE_DISPLAY_MAP[key])
    return found


def _parse_package_json(content: str) -> list[str]:
    found: list[str] = []
    try:
        data = json.loads(content)
    except json.JSONDecodeError:
        return found
    if not isinstance(data, dict):
        return found

    all_deps: dict[str, Any] = {}
    for section in ("dependencies", "devDependencies", "peerDependencies"):
        part = data.get(section)
        if isinstance(part, dict):
            all_deps.update(part)

    for pkg_name in all_deps:
        lower = pkg_name.lower()
        if lower in PACKAGE_DISPLAY_MAP:
            found.append(PACKAGE_DISPLAY_MAP[lower])
    return found


def _parse_dockerfile(content: str) -> list[str]:
    found = ["Docker"]
    for image in _FROM_RE.findall(content):
        img = image.lower().split("/")[-1].split(":")[0]
        if "python" in img:
            found.append("Python")
        elif "node" in img:
            found.append("Node.js")
        elif img in {"golang", "go"}:
            found.append("Go")
        elif "rust" in img:
            found.append("Rust")
        elif "nginx" in img:
            found.append("Nginx")
    return found


def extract_manifest_tech_stack(manifests: dict[str, str]) -> list[str]:
    """Extract clean, recognized technology names from common project manifests."""
    found: list[str] = []
    if "requirements.txt" in manifests:
        found.extend(_parse_requirements_txt(manifests["requirements.txt"]))
    if "pyproject.toml" in manifests:
        found.extend(_parse_pyproject_toml(manifests["pyproject.toml"]))
    if "package.json" in manifests:
        found.extend(_parse_package_json(manifests["package.json"]))
    if "Dockerfile" in manifests:
        found.extend(_parse_dockerfile(manifests["Dockerfile"]))
    return _dedupe_preserve_order(found)


def _strip_markdown_inline(text: str) -> str:
    cleaned = _MD_IMAGE_RE.sub("", text)
    cleaned = _MD_LINK_RE.sub(r"\1", cleaned)
    cleaned = _HTML_TAG_RE.sub(" ", cleaned)
    cleaned = cleaned.replace("`", "").replace("**", "").replace("__", "").replace("*", "")
    return re.sub(r"\s+", " ", cleaned).strip()


def extract_readme_summary_sentences(readme_text: str | None, max_sentences: int = 2) -> str:
    """Return up to `max_sentences` clean prose sentences from the top of a README."""
    if not readme_text:
        return ""
    paragraphs: list[str] = []
    current: list[str] = []
    in_code_block = False

    for line in readme_text.splitlines():
        stripped = line.strip()
        if stripped.startswith("```"):
            in_code_block = not in_code_block
            continue
        if in_code_block:
            continue
        if not stripped:
            if current:
                paragraphs.append(" ".join(current))
                current = []
            continue
        # Skip headings, horizontal rules, badges, HTML blocks, blockquotes, lists, tables
        if stripped.startswith(("#", "---", "===", ">", "|", "<", "[![", "![")):
            continue
        if re.match(r"^[-*+]\s+", stripped):
            continue
        if re.match(r"^\[[^\]]+\]:\s*http", stripped):
            continue
        cleaned_line = _strip_markdown_inline(stripped)
        if len(cleaned_line) >= 15:
            current.append(cleaned_line)
    if current:
        paragraphs.append(" ".join(current))

    if not paragraphs:
        return ""

    first_prose = " ".join(paragraphs[:2])
    sentences = re.split(r"(?<=[.!?])\s+", first_prose)
    selected = [s.strip() for s in sentences if len(s.strip()) >= 15][:max_sentences]
    result = " ".join(selected)
    if len(result) > 360:
        result = result[:357].rstrip() + "..."
    return result


def build_short_brief(repo: dict[str, Any], readme_text: str | None) -> str:
    """Build a 1–2 sentence brief strictly grounded in repo description and README."""
    description = (repo.get("description") or "").strip()
    readme_lead = extract_readme_summary_sentences(readme_text, max_sentences=2)

    if description and readme_lead:
        desc_norm = description.rstrip(".!?").lower()
        lead_norm = readme_lead.lower()
        if desc_norm in lead_norm:
            return readme_lead
        if lead_norm.rstrip(".!?") in desc_norm:
            return description if description.endswith((".", "!", "?")) else f"{description}."
        first_readme = re.split(r"(?<=[.!?])\s+", readme_lead)[0].strip()
        desc_sentence = description if description.endswith((".", "!", "?")) else f"{description}."
        combined = f"{desc_sentence} {first_readme}"
        return combined if len(combined) <= 420 else desc_sentence

    if description:
        return description if description.endswith((".", "!", "?")) else f"{description}."
    if readme_lead:
        return readme_lead

    name = repo.get("name") or "This repository"
    language = repo.get("language")
    if language:
        return f"{name} is a public {language} repository on GitHub (no description or README summary found)."
    return f"{name} is a public GitHub repository (no description or README summary found)."


def build_tech_stack(
    repo: dict[str, Any],
    manifests: dict[str, str],
) -> list[str]:
    """Assemble a clean, deduplicated tech stack list from repo metadata and manifests."""
    items: list[str] = []
    language = repo.get("language")
    if isinstance(language, str) and language.strip():
        items.append(language.strip())

    items.extend(extract_manifest_tech_stack(manifests))

    topics = repo.get("topics") or []
    if isinstance(topics, list):
        for topic in topics:
            if not isinstance(topic, str):
                continue
            key = topic.strip().lower()
            if key in TOPIC_DISPLAY_MAP:
                items.append(TOPIC_DISPLAY_MAP[key])

    return _dedupe_preserve_order(items)


def _format_rate_limit_message(response: httpx.Response) -> str:
    reset_raw = response.headers.get("x-ratelimit-reset")
    reset_note = ""
    if reset_raw and reset_raw.isdigit():
        reset_dt = datetime.fromtimestamp(int(reset_raw), tz=timezone.utc)
        reset_note = f" Limit resets at {reset_dt.strftime('%Y-%m-%d %H:%M UTC')}."
    return (
        "GitHub API rate limit exceeded."
        f"{reset_note} Add a `GITHUB_TOKEN` to `.env` to increase the limit from 60 to 5,000 requests/hour."
    )


class GitHubClient:
    """Async client for the GitHub REST API."""

    def __init__(
        self,
        token: str | None = None,
        client: httpx.AsyncClient | None = None,
        timeout_seconds: float = 15.0,
    ) -> None:
        self._token = token
        self._external_client = client
        self._client = client
        self._timeout_seconds = timeout_seconds

    def _headers(self) -> dict[str, str]:
        headers = {
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "repoledger-mcp/0.1.0",
        }
        if self._token:
            headers["Authorization"] = f"Bearer {self._token}"
        return headers

    async def __aenter__(self) -> GitHubClient:
        if self._client is None:
            self._client = httpx.AsyncClient(
                base_url=GITHUB_API_BASE,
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
                base_url=GITHUB_API_BASE,
                headers=self._headers(),
                timeout=self._timeout_seconds,
            )
        return self._client

    async def _get(self, url: str, params: dict[str, Any] | None = None) -> httpx.Response:
        client = self._ensure_client()
        try:
            response = await client.get(url, params=params, headers=self._headers())
        except httpx.TimeoutException as exc:
            raise GitHubAPIError(f"GitHub API request timed out for {url}.") from exc
        except httpx.RequestError as exc:
            raise GitHubAPIError(f"GitHub API network error for {url}: {exc}") from exc

        if response.status_code in {403, 429} and (
            response.status_code == 429 or response.headers.get("x-ratelimit-remaining") == "0"
        ):
            raise GitHubAPIError(
                _format_rate_limit_message(response),
                status_code=response.status_code,
                is_rate_limit=True,
            )
        return response

    async def list_repos(self, username: str, include_forks: bool = False) -> list[dict[str, Any]]:
        """List public repositories for `username`, handling pagination."""
        repos: list[dict[str, Any]] = []
        url: str | None = f"{GITHUB_API_BASE}/users/{username}/repos"
        params: dict[str, Any] | None = {
            "type": "owner",
            "per_page": 100,
            "sort": "pushed",
            "direction": "desc",
        }
        while url:
            response = await self._get(url, params=params)
            if response.status_code == 404:
                raise GitHubAPIError(f"GitHub user `{username}` was not found.", status_code=404)
            if response.status_code >= 400:
                raise GitHubAPIError(
                    f"GitHub API error {response.status_code} listing repos for `{username}`: "
                    f"{response.text[:300]}",
                    status_code=response.status_code,
                )
            try:
                batch = response.json()
            except ValueError as exc:
                raise GitHubAPIError("GitHub API returned invalid JSON when listing repos.") from exc
            if not isinstance(batch, list):
                raise GitHubAPIError("Unexpected GitHub API response format when listing repos.")

            for repo in batch:
                if repo.get("private"):
                    continue
                if repo.get("fork") and not include_forks:
                    continue
                repos.append(repo)

            link_header = response.headers.get("Link", "")
            next_match = _NEXT_LINK_RE.search(link_header)
            url = next_match.group(1) if next_match else None
            params = None
        return repos

    async def get_repo(self, username: str, repo_name: str) -> dict[str, Any]:
        """Fetch metadata for a single repository."""
        response = await self._get(f"{GITHUB_API_BASE}/repos/{username}/{repo_name}")
        if response.status_code == 404:
            raise GitHubAPIError(
                f"GitHub repository `{username}/{repo_name}` was not found (or is private without access).",
                status_code=404,
            )
        if response.status_code >= 400:
            raise GitHubAPIError(
                f"GitHub API error {response.status_code} for `{username}/{repo_name}`: "
                f"{response.text[:300]}",
                status_code=response.status_code,
            )
        return response.json()

    async def get_readme(self, username: str, repo_name: str) -> str | None:
        """Fetch and decode repository README as UTF-8 text, or `None` if missing."""
        response = await self._get(f"{GITHUB_API_BASE}/repos/{username}/{repo_name}/readme")
        if response.status_code == 404:
            return None
        if response.status_code >= 400:
            logger.warning(
                "Could not fetch README for %s/%s (HTTP %s)",
                username,
                repo_name,
                response.status_code,
            )
            return None
        try:
            payload = response.json()
        except ValueError:
            return None
        if not isinstance(payload, dict):
            return None
        content = payload.get("content")
        encoding = payload.get("encoding")
        if isinstance(content, str) and encoding == "base64":
            try:
                return base64.b64decode(content).decode("utf-8", errors="replace")
            except ValueError:
                return None
        return None

    async def get_file_text(self, username: str, repo_name: str, path: str) -> str | None:
        """Fetch and decode a single text file from the repository root, or `None` if absent."""
        response = await self._get(f"{GITHUB_API_BASE}/repos/{username}/{repo_name}/contents/{path}")
        if response.status_code == 404:
            return None
        if response.status_code >= 400:
            return None
        try:
            payload = response.json()
        except ValueError:
            return None
        if not isinstance(payload, dict) or payload.get("type") != "file":
            return None
        content = payload.get("content")
        encoding = payload.get("encoding")
        if isinstance(content, str) and encoding == "base64":
            try:
                return base64.b64decode(content).decode("utf-8", errors="replace")
            except ValueError:
                return None
        return None

    async def fetch_manifests(self, username: str, repo_name: str) -> dict[str, str]:
        """Fetch known manifest files concurrently."""
        results = await asyncio.gather(
            *(self.get_file_text(username, repo_name, filename) for filename in MANIFEST_FILES),
            return_exceptions=True,
        )
        manifests: dict[str, str] = {}
        for filename, result in zip(MANIFEST_FILES, results, strict=True):
            if isinstance(result, str):
                manifests[filename] = result
        return manifests

    async def extract_repo_metadata(
        self,
        username: str,
        repo_name: str,
        *,
        include_raw_readme: bool = False,
    ) -> dict[str, Any]:
        """Fetch repository metadata, README snippet, and manifest hints."""
        repo = await self.get_repo(username, repo_name)
        readme_text, manifests = await asyncio.gather(
            self.get_readme(username, repo_name),
            self.fetch_manifests(username, repo_name),
        )

        license_info = repo.get("license")
        license_name: str | None = None
        if isinstance(license_info, dict):
            license_name = license_info.get("spdx_id") or license_info.get("name")
            if license_name == "NOASSERTION":
                license_name = license_info.get("name") or "Custom"

        homepage = clean_http_url(repo.get("homepage"))
        tech_stack = build_tech_stack(repo, manifests)
        short_brief = build_short_brief(repo, readme_text)
        readme_snippet = (readme_text[:1500].strip() if readme_text else "")

        metadata: dict[str, Any] = {
            "project_name": repo.get("name") or repo_name,
            "repo_name": repo.get("name") or repo_name,
            "owner": username,
            "github_url": repo.get("html_url") or f"https://github.com/{username}/{repo_name}",
            "live_demo_url": homepage,
            "short_brief": short_brief,
            "tech_stack": tech_stack,
            "last_pushed_at": repo.get("pushed_at"),
            "archived": bool(repo.get("archived", False)),
            "is_fork": bool(repo.get("fork", False)),
            "description": (repo.get("description") or "").strip() or None,
            "topics": list(repo.get("topics") or []),
            "primary_language": repo.get("language"),
            "license": license_name,
            "stars": int(repo.get("stargazers_count") or 0),
            "forks": int(repo.get("forks_count") or 0),
            "open_issues": int(repo.get("open_issues_count") or 0),
            "default_branch": repo.get("default_branch"),
            "manifests_found": sorted(manifests.keys()),
            "readme_present": bool(readme_text and readme_text.strip()),
            "readme_length": len(readme_text.strip()) if readme_text else 0,
            "readme_snippet": readme_snippet,
        }
        if include_raw_readme:
            metadata["_readme_text"] = readme_text
        return metadata
