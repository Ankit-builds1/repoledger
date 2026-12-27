# RepoLedger

[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![MCP FastMCP v1](https://img.shields.io/badge/MCP-FastMCP%201.x-000000)](https://github.com/modelcontextprotocol/python-sdk)
[![Transport: stdio](https://img.shields.io/badge/transport-stdio%20only-2E7D32)](#architecture)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

**Local-only Model Context Protocol (MCP) server and portable Agent Skill** for syncing GitHub repositories with a Notion project tracker, tracking live demo uptime regressions in SQLite, auditing launch readiness, detecting stale projects, exporting portfolio files, and preparing strictly grounded launch copy and resume bullets.

Runs strictly over `stdio` on your machine. No cloud deployment, hosted server, external database, or telemetry is included or required.

---

## Table of Contents

- [Why RepoLedger](#why-repoledger)
- [Architecture & Data Flow](#architecture--data-flow)
- [Safety & Grounding Guarantees](#safety--grounding-guarantees)
- [Quick Start](#quick-start)
- [Environment & Credentials Setup](#environment--credentials-setup)
- [MCP Client Configuration](#mcp-client-configuration)
- [Portable Agent Skill](#portable-agent-skill)
- [Tool Reference (11 Tools)](#tool-reference-11-tools)
- [Live Demo Health History & External Monitors](#live-demo-health-history--external-monitors)
- [Portfolio Exports](#portfolio-exports)
- [Prompt Cookbook](#prompt-cookbook)
- [Troubleshooting](#troubleshooting)
- [Project Layout & Development](#project-layout--development)
- [Security & Privacy](#security--privacy)
- [License](#license)

---

## Why RepoLedger

Keeping a developer portfolio accurate usually breaks down across four disconnected places:

| Pain Point | How RepoLedger Handles It |
| --- | --- |
| Notion project trackers drift behind GitHub | `diff_github_vs_notion` and `sync_all_projects` normalize GitHub URLs and preview every missing or extra row before writing. |
| Deployed demos silently go down after launch | `check_demo_health` runs concurrent `HEAD` → `GET` checks and persists history in local SQLite to flag `HEALTHY` → `DOWN`/`TIMEOUT` regressions. |
| Repos ship missing READMEs, licenses, topics, or working links | `audit_repo` produces a pass/fail checklist with prioritized fixes and optional README link verification. |
| AI-generated launch posts and resume bullets invent metrics | `draft_project_copy` and `generate_resume_bullets` extract repo facts and verbatim README metrics only, requiring `[metric]` placeholders otherwise. |

---

## Architecture & Data Flow

```mermaid
flowchart LR
    Client["MCP Client (Claude Desktop / Codex / Antigravity / Cursor)"] <-->|"stdio (JSON-RPC)"| Server["RepoLedger Server (FastMCP)"]
    Skill["skills/repoledger/SKILL.md"] -.->|"preview-first & grounding rules"| Client
    Server --> GH["GitHub REST API v2022-11-28"]
    Server --> Notion["Notion API v2022-06-28"]
    Server --> Checker["Async Health Checker (HEAD -> GET fallback)"]
    Checker --> SQLite["Local SQLite (./data/health_history.db)"]
    External["Optional JSON File (HEALTH_STATUS_FILE)"] -.->|"read-only enrichment"| Checker
    Server --> Auditor["Auditor & Stale Detector"]
    Auditor --> SQLite
    Server --> Copy["Copy & Resume Grounding Helpers"]
    Server --> Exporter["Exporter (JSON / Markdown)"]
```

### Safe End-to-End Sync Flow

```mermaid
sequenceDiagram
    participant User
    participant Agent as MCP Client + SKILL.md
    participant Server as RepoLedger (stdio)
    participant GH as GitHub API
    participant DB as SQLite Health DB
    participant Notion as Notion API

    User->>Agent: "Sync my GitHub repos to Notion"
    Agent->>Server: sync_all_projects(dry_run=True, include_health_check=True)
    Server->>GH: List public repos + extract README & manifests
    Server->>Notion: Query existing database rows
    Server->>DB: Check live demo URLs, detect regressions, save history
    Server-->>Agent: Preview diff, health results, regressions, planned creates
    Agent-->>User: Present table and request confirmation
    User->>Agent: "Looks good, go ahead"
    Agent->>Server: sync_all_projects(dry_run=False, include_health_check=False)
    Server->>Notion: Create missing rows (PATCH/POST)
    Server-->>Agent: Applied summary & per-repo status
```

All diagnostic logging is directed to `stderr`, keeping `stdout` strictly clean for MCP JSON-RPC framing.

---

## Safety & Grounding Guarantees

1. **Preview-first writes**: `upsert_notion_project` and `sync_all_projects` default to `dry_run=True` and return the exact action (`create`, `update`, or `noop`) plus field diffs before touching Notion.
2. **Idempotent URL matching**: GitHub URLs are normalized across `http`/`https`, `www.`, trailing slashes, `.git` suffixes, `git@github.com:` SSH URLs, and query/fragment noise (`normalize_github_url`).
3. **No silent deletions**: Rows present in Notion but absent on GitHub are reported in `in_notion_not_github` and are never deleted automatically.
4. **No hallucinated copy or metrics**: `extract_repo_metadata`, `draft_project_copy`, and `generate_resume_bullets` ground every claim in GitHub metadata, manifest files (`requirements.txt`, `pyproject.toml`, `package.json`, `Dockerfile`), and README text.
5. **User-agnostic**: Zero personal usernames, Notion database IDs, or project names are hardcoded in source code or tests.

---

## Quick Start

### Prerequisites

- **Python 3.11+**
- **[`uv`](https://docs.astral.sh/uv/)** (recommended) or `python -m venv` + `pip`
- A GitHub username (optional fine-grained read-only token strongly recommended)
- A Notion internal integration token and shared database (needed for Notion diff, upsert, sync, and Notion export tools)

### Option A: Install with `uv` (recommended)

```bash
git clone https://github.com/Ankit-builds1/repoledger.git
cd repoledger
uv sync --extra dev
uv run pytest -v
```

### Option B: Install with `venv` + `pip`

```bash
git clone https://github.com/Ankit-builds1/repoledger.git
cd repoledger
python -m venv .venv

# macOS / Linux
source .venv/bin/activate

# Windows (PowerShell)
.venv\Scripts\Activate.ps1

pip install -e ".[dev]"
pytest -v
```

> **Note on MCP SDK version:** `pyproject.toml` pins `mcp[cli]>=1.2.0,<2` because `mcp` 2.x renamed `mcp.server.fastmcp.FastMCP` to `MCPServer`. Installing via `uv sync` or `pip install -e ".[dev]"` pulls the compatible 1.x release automatically.

---

## Environment & Credentials Setup

Create your local `.env` from the template (`.env` and `./data/` are gitignored):

```bash
cp .env.example .env
```

### 1. GitHub Token (Recommended)

Unauthenticated GitHub API requests are capped at 60 requests/hour. To raise this to 5,000 requests/hour:

1. Open **GitHub → Settings → Developer settings → Personal access tokens → Fine-grained tokens**.
2. Generate a token scoped to **Public Repositories (read-only)** (no write permissions are required).
3. Add `GITHUB_USERNAME` and `GITHUB_TOKEN` to `.env`.

### 2. Notion Integration & Database

1. Open [notion.so/my-integrations](https://www.notion.so/my-integrations) and create an **Internal integration**.
2. Copy its secret into `NOTION_API_KEY`.
3. Create a Notion database with the default columns below (or override names using `NOTION_PROP_*`):

| Default Column | Notion Type | Environment Override |
| --- | --- | --- |
| `Project Name` | Title | `NOTION_PROP_PROJECT_NAME` |
| `GitHub URL` | URL | `NOTION_PROP_GITHUB_URL` |
| `Live Demo URL` | URL | `NOTION_PROP_LIVE_DEMO_URL` |
| `Short Brief` | Text (`rich_text`) | `NOTION_PROP_SHORT_BRIEF` |
| `Tech Stack` | Multi-select | `NOTION_PROP_TECH_STACK` |

4. Copy the 32-character database ID from the Notion URL (`https://www.notion.so/<workspace>/<DATABASE_ID>?v=...`) into `NOTION_DATABASE_ID`.
5. **Connect the integration to the database**: on the database page, click **⋯ (top right) → Connections → Add connections** and choose your integration. Without this step, Notion returns HTTP `404`.

### Full Environment Variable Reference

| Variable | Required | Default | Description |
| --- | --- | --- | --- |
| `GITHUB_USERNAME` | Yes (unless passed per call) | — | Default GitHub account to query. |
| `GITHUB_TOKEN` | No (recommended) | — | Read-only GitHub PAT to raise rate limits. |
| `NOTION_API_KEY` | For Notion tools | — | Internal Notion integration secret. |
| `NOTION_DATABASE_ID` | For Notion tools | — | Target Notion database ID. |
| `NOTION_API_VERSION` | No | `2022-06-28` | Notion REST API version header. |
| `NOTION_PROP_PROJECT_NAME` | No | `Project Name` | Title property name in Notion. |
| `NOTION_PROP_GITHUB_URL` | No | `GitHub URL` | GitHub repository URL property name. |
| `NOTION_PROP_LIVE_DEMO_URL` | No | `Live Demo URL` | Live demo URL property name. |
| `NOTION_PROP_SHORT_BRIEF` | No | `Short Brief` | Rich-text summary property name. |
| `NOTION_PROP_TECH_STACK` | No | `Tech Stack` | Multi-select tech stack property name. |
| `HEALTH_DB_PATH` | No | `./data/health_history.db` | Local SQLite database path for health history. |
| `HEALTH_TIMEOUT_SECONDS` | No | `10.0` | Per-URL timeout in seconds for health checks. |
| `HEALTH_STATUS_FILE` | No | — | Optional local JSON file from an external monitor. |

---

## MCP Client Configuration

Replace `/absolute/path/to/repoledger` with the full path to your clone (on Windows use `D:\\PROJECTS\\repoledger` or forward slashes `D:/PROJECTS/repoledger`). If your credentials live in `.env` inside the repo folder, the `env` block is optional.

### Claude Desktop

Config path:
- macOS: `~/Library/Application Support/Claude/claude_desktop_config.json`
- Windows: `%APPDATA%\Claude\claude_desktop_config.json`

```json
{
  "mcpServers": {
    "repoledger": {
      "command": "uv",
      "args": ["--directory", "/absolute/path/to/repoledger", "run", "repoledger"],
      "env": {
        "GITHUB_USERNAME": "your-github-username",
        "GITHUB_TOKEN": "github_pat_...",
        "NOTION_API_KEY": "ntn_...",
        "NOTION_DATABASE_ID": "your-32-char-database-id"
      }
    }
  }
}
```

### OpenAI Codex CLI

Add to `~/.codex/config.toml`:

```toml
[mcp_servers.repoledger]
command = "uv"
args = ["--directory", "/absolute/path/to/repoledger", "run", "repoledger"]
```

Or JSON equivalent for MCP-compatible Codex wrappers:

```json
{
  "mcpServers": {
    "repoledger": {
      "command": "uv",
      "args": ["--directory", "/absolute/path/to/repoledger", "run", "repoledger"]
    }
  }
}
```

### Google Antigravity

Add to your Antigravity MCP config:

```json
{
  "mcpServers": {
    "repoledger": {
      "command": "uv",
      "args": ["--directory", "/absolute/path/to/repoledger", "run", "repoledger"]
    }
  }
}
```

### Virtualenv Binary (Without `uv`)

If you installed via `venv` + `pip`:
- macOS / Linux: `"command": "/absolute/path/to/repoledger/.venv/bin/repoledger"`, `"args": []`
- Windows: `"command": "D:\\PROJECTS\\repoledger\\.venv\\Scripts\\repoledger.exe"`, `"args": []`

---

## Portable Agent Skill

RepoLedger includes a standalone skill definition at [`skills/repoledger/SKILL.md`](skills/repoledger/SKILL.md) with valid YAML frontmatter (`name: repoledger`).

Copy or symlink `skills/repoledger` into your client's skills folder:

| Client / Scope | Destination |
| --- | --- |
| Google Antigravity / generic Agent Skills | `~/.agents/skills/repoledger/` |
| Claude Code | `~/.claude/skills/repoledger/` |
| Single project workspace | `<workspace>/.agents/skills/repoledger/` |

What the skill enforces:
- Always calls `dry_run=True` previews before any Notion write.
- Summarizes additions, field diffs, missing repos, and demo regressions before asking for confirmation.
- Restricts descriptions, tech stacks, launch copy, and resume bullets strictly to tool output (inserting `[metric]` placeholders instead of fabricating numbers).
- Guides users through `.env` setup and common Notion/GitHub errors without asking them to paste raw secrets into chat.

---

## Tool Reference (11 Tools)

| Tool | Summary | Writes? |
| --- | --- | --- |
| `diff_github_vs_notion` | Diff public GitHub repos vs. Notion rows by normalized URL. | No |
| `extract_repo_metadata` | Extract grounded description, topics, language, license, homepage, README snippet, and manifest tech stack hints. | No |
| `check_demo_health` | Check URLs concurrently (`HEAD` → `GET` fallback), flag regressions vs. SQLite history, and optionally save records. | Local SQLite (when `save_history=True`) |
| `get_health_history` | Query recent SQLite check entries, consecutive failures, and recent regressions. | No |
| `upsert_notion_project` | Create or update a Notion row matched by normalized `GitHub URL`. | Notion (only when `dry_run=False`) |
| `sync_all_projects` | End-to-end diff, metadata extraction, optional demo health checks, and preview/apply Notion creates. | Notion (only when `dry_run=False`) |
| `audit_repo` | Evaluate launch readiness (README, description, license, topics, homepage/demo URL, optional README link checks). | No |
| `find_stale_or_archived_projects` | Cross-reference GitHub, Notion (when configured), and SQLite history for archived, stale, or failing-demo projects. | No |
| `draft_project_copy` | Package verified repo facts + format brief for `"portfolio_card"`, `"linkedin"`, or `"x_post"`. | No |
| `generate_resume_bullets` | Extract grounded architecture/tool evidence and verbatim README metrics with `[metric]` placeholder rules. | No |
| `export_projects` | Export Notion or GitHub projects to portfolio JSON or a GitHub profile Markdown table. | Local file (only when `output_path` is set) |

<details>
<summary><strong>Expand exact Python signatures and return fields</strong></summary>

1. **`diff_github_vs_notion(github_username: str | None = None, include_forks: bool = False)`**
   Returns `missing_in_notion`, `in_notion_not_github`, `matched`, `notion_rows_without_github_url`, `total_github_repos`, `total_notion_rows`, `github_username`, `include_forks`.

2. **`extract_repo_metadata(repo_name: str, github_username: str | None = None)`**
   Returns `project_name`, `repo_name`, `owner`, `github_url`, `live_demo_url`, `short_brief`, `tech_stack`, `last_pushed_at`, `archived`, `is_fork`, `description`, `topics`, `primary_language`, `license`, `stars`, `forks`, `open_issues`, `default_branch`, `manifests_found`, `readme_present`, `readme_length`, `readme_snippet`.

3. **`check_demo_health(urls: list[str], save_history: bool = True)`**
   Returns `total_checked`, `healthy_count`, `unhealthy_count`, `regression_count`, `save_history`, `db_path`, `external_status_file_used`, and per-URL `results` (`url`, `status`, `status_code`, `latency_ms`, `final_url`, `error`, `checked_at`, `previous_status`, `regression`, `history_saved`, optional `external_status`).

4. **`get_health_history(url: str | None = None, limit: int = 20)`**
   Returns `db_path`, `query_url`, `limit`, `total_entries_returned`, `entries`, `summary_by_url` (including `consecutive_failures` and `regression_count`), and `recent_regressions`.

5. **`upsert_notion_project(project_name: str, github_url: str, live_demo_url: str | None, short_brief: str, tech_stack: list[str], dry_run: bool = True)`**
   Returns `action` (`create` | `update` | `noop`), `dry_run`, `applied`, `page_id`, `changes` (`from`/`to` diff), normalized payload fields, and `property_mapping`.

6. **`sync_all_projects(dry_run: bool = True, include_health_check: bool = True, github_username: str | None = None)`**
   Returns `dry_run`, `github_username`, `summary`, `projects`, `in_notion_not_github`, `health_checks`, `regressions`, `extraction_errors`, `write_errors`.

7. **`audit_repo(repo_name: str, github_username: str | None = None, check_readme_links: bool = False)`**
   Returns `repo_name`, `github_url`, `archived`, `score` (`passed`, `applicable`, `percent`), `checklist`, `issues` (sorted `high` → `medium` → `low`), and `prioritized_fixes`.

8. **`find_stale_or_archived_projects(stale_days: int = 180, include_forks: bool = False, github_username: str | None = None)`**
   Returns `stale_days_threshold`, `min_consecutive_failures`, `notion_cross_referenced`, `archived_projects`, `stale_projects`, `unhealthy_demo_projects`, `flagged_projects`, `summary`, and optional `warnings` (if Notion is unconfigured, GitHub + SQLite checks still run).

9. **`draft_project_copy(repo_name: str, format: str = "portfolio_card", github_username: str | None = None)`**
   Valid formats: `"portfolio_card"`, `"linkedin"`, `"x_post"`. Returns `format`, `facts`, `format_brief`, and `grounding_rules`.

10. **`generate_resume_bullets(repo_name: str, role_focus: str = "software", max_bullets: int = 3, github_username: str | None = None)`**
    Built-in focus profiles for `"software"`, `"ml"`, `"backend"`, `"fullstack"`, `"data"`, `"devops"` (custom strings also accepted). Clamps `max_bullets` to `1..6`. Returns `role_focus`, `max_bullets`, `evidence` (including `verbatim_metrics_found`), `role_focus_guidance`, and `drafting_constraints`.

11. **`export_projects(output_format: str = "json", output_path: str | None = None, source: str = "notion")`**
    Valid formats: `"json"`, `"markdown"`. Valid sources: `"notion"`, `"github"`. When `output_path` is provided, writes UTF-8 and returns `output_path`, `overwrote_existing`, `bytes_written`, and `preview`; otherwise returns full `content`.

</details>

---

## Live Demo Health History & External Monitors

### SQLite Schema

Stored at `HEALTH_DB_PATH` (default `./data/health_history.db`) using Python's built-in `sqlite3` module:

```sql
CREATE TABLE IF NOT EXISTS health_checks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    url TEXT NOT NULL,
    normalized_url TEXT NOT NULL,
    status TEXT NOT NULL,            -- HEALTHY | DOWN | TIMEOUT | INVALID
    status_code INTEGER,
    latency_ms REAL,
    final_url TEXT,
    error TEXT,
    regression INTEGER NOT NULL DEFAULT 0,
    previous_status TEXT,
    checked_at TEXT NOT NULL         -- UTC ISO-8601
);

CREATE INDEX IF NOT EXISTS idx_health_url_time
    ON health_checks (normalized_url, checked_at DESC, id DESC);
```

- **Status classification**: `200–399` → `HEALTHY`, `400+` or request error → `DOWN`, timeout → `TIMEOUT`, malformed/non-HTTP(S) URL → `INVALID`.
- **Fallback behavior**: Sends `HEAD` first; retries with `GET` on HTTP `400`, `403`, `405`, or `501`.
- **Regression rule**: `regression = 1` when `previous_status == "HEALTHY"` and `current_status` is `DOWN` or `TIMEOUT`.

### Optional `HEALTH_STATUS_FILE` Integration

To enrich `check_demo_health` results with output from an external monitor (such as DeployGuard AI), set `HEALTH_STATUS_FILE` in `.env` to a local JSON file. Any of these shapes is accepted:

```json
{
  "results": [
    { "url": "https://app.example.com", "status": "HEALTHY", "source": "DeployGuard" }
  ]
}
```

- Top-level array of objects containing `"url"`
- Object containing `"results"`, `"services"`, `"urls"`, or `"checks"`
- Flat dictionary keyed by URL (`{"https://app.example.com": {"status": "HEALTHY"}}`)

Missing or malformed files log a warning to `stderr` and are skipped safely.

---

## Portfolio Exports

### JSON (`output_format="json"`)

```json
{
  "source": "notion",
  "count": 1,
  "projects": [
    {
      "project_name": "vector-note",
      "github_url": "https://github.com/example-dev/vector-note",
      "live_demo_url": "https://vectornote.example.com",
      "short_brief": "Local semantic search engine for markdown notes.",
      "tech_stack": ["Python", "FastAPI", "FAISS"],
      "last_pushed_at": null,
      "archived": false
    }
  ]
}
```

### Markdown (`output_format="markdown"`)

Pipes (`|`) and newlines inside project names, briefs, and tech stacks are escaped automatically so generated tables render cleanly in GitHub profile READMEs.

```markdown
| Project | Brief | Tech Stack | Links |
| --- | --- | --- | --- |
| **vector-note** | Local semantic search engine for markdown notes. | Python, FastAPI, FAISS | [GitHub](https://github.com/example-dev/vector-note) · [Live Demo](https://vectornote.example.com) |
```

---

## Prompt Cookbook

Try these prompts once RepoLedger is connected:

- **Single project with custom demo URL override:**
  > "Add my `invoice-parser` repo to Notion. Its live demo is `https://invoice-parser.example.com`. Verify the link and preview the upsert before writing."
- **Full inventory sync:**
  > "Run a dry-run sync of my GitHub repos to Notion including live demo health checks. Highlight any regressions or Notion-only rows before applying."
- **Launch-readiness audit:**
  > "Audit `vector-note` for launch readiness and verify the links inside its README."
- **Health history review:**
  > "Show the last 20 entries in my health history DB and list any demos with consecutive failures or recent regressions."
- **Stale & archived cleanup:**
  > "Find projects that are archived, haven't had a push in 180 days, or failed 2+ consecutive health checks."
- **Grounded launch copy:**
  > "Draft a `portfolio_card`, a `linkedin` post, and an `x_post` for `vector-note` strictly from verified repository facts."
- **ATS resume bullets:**
  > "Generate 3 ML-focused resume bullets for `vector-note` using only verified repo evidence and `[metric]` placeholders where numbers are absent."
- **Portfolio & profile README export:**
  > "Export my Notion projects to `./exports/projects.json` and print a Markdown table for my GitHub profile README."

---

## Troubleshooting

| Symptom | Cause & Fix |
| --- | --- |
| Notion returns `404` | Verify `NOTION_DATABASE_ID` and add the integration via **⋯ → Connections → Add connections** on the database page. |
| Notion returns `401` | Re-copy `NOTION_API_KEY` into `.env` without surrounding quotes or trailing spaces. |
| Blank fields or Notion schema error | Confirm column names and types match the table in [Environment & Credentials Setup](#2-notion-integration--database), or override via `NOTION_PROP_*`. |
| GitHub `403` / `429` rate limit | Add a read-only fine-grained `GITHUB_TOKEN` in `.env` (raises limit from 60 to 5,000 req/hr). |
| `ModuleNotFoundError: No module named 'mcp.server.fastmcp'` | You have `mcp` 2.x installed. Run `uv sync --extra dev` or `pip install "mcp[cli]>=1.2.0,<2"`. |
| MCP client fails to parse JSON | Check that no wrapper script prints to `stdout`. RepoLedger logs exclusively to `stderr`. |
| Demo flagged `DOWN` even though it loads in a browser | Some hosts block `HEAD`; RepoLedger retries `400`, `403`, `405`, and `501` with `GET`. Inspect `status_code` and `error` in the result. |

---

## Project Layout & Development

```text
repoledger/
├── src/repoledger/
│   ├── __init__.py
│   ├── server.py          # FastMCP entrypoint and all 11 tool definitions
│   ├── config.py          # Env vars, URL normalization & Notion schema mapping
│   ├── github_client.py   # Async GitHub API client + README/manifest parser
│   ├── notion_client.py   # Async Notion API client (read/upsert/diff)
│   ├── health_checker.py  # Async live demo URL checker + external JSON reader
│   ├── health_store.py    # Local SQLite health history & regression detector
│   ├── auditor.py         # Launch-readiness audit & stale/archived detection
│   ├── copy_helpers.py    # Grounded brief builders for copy & resume bullets
│   └── exporter.py        # JSON and Markdown table exporters
├── skills/repoledger/
│   └── SKILL.md           # Portable Agent Skill instructions
├── tests/
│   ├── test_diff.py
│   ├── test_metadata.py
│   ├── test_health_and_history.py
│   ├── test_audit_and_stale.py
│   └── test_exporter.py
├── .env.example
├── .gitignore
├── LICENSE
├── pyproject.toml
├── uv.lock
└── README.md
```

### Running Tests

All unit tests run offline using `httpx.MockTransport` and temporary SQLite databases:

```bash
uv run pytest -v
```

Current suite covers URL normalization, fork filtering, dry-run vs. applied Notion upserts, custom property maps, manifest parsing (`requirements.txt`, `pyproject.toml`, `package.json`, `Dockerfile`), missing READMEs, rate limits, `HEAD`→`GET` fallback, timeout/invalid handling, SQLite regression detection, external JSON status shapes, launch audits, stale/archived cross-referencing, and JSON/Markdown exports.

### Extending RepoLedger

- **Recognize additional packages or topics**: add entries to `PACKAGE_DISPLAY_MAP` or `TOPIC_DISPLAY_MAP` in `src/repoledger/github_client.py`.
- **Add custom Notion column names**: set `NOTION_PROP_*` in `.env` — no code changes required.
- **Verify zero `stdout` leaks after edits**:
  ```bash
  uv run python -c "import asyncio, io, contextlib, sys; buf = io.StringIO(); cm = contextlib.redirect_stdout(buf); cm.__enter__(); from repoledger.server import mcp; tools = asyncio.run(mcp.list_tools()); cm.__exit__(None, None, None); sys.__stdout__.write(f'STDOUT_LEAK_BYTES={len(buf.getvalue())} TOOL_COUNT={len(tools)}\n')"
  ```

---

## Security & Privacy

- Tokens stay strictly in your local `.env` or MCP client configuration.
- `.env`, `*.db`, and `./data/` are excluded by `.gitignore`.
- RepoLedger makes outbound HTTP requests only to GitHub, Notion, and URLs you explicitly pass to `check_demo_health`, `sync_all_projects`, or `audit_repo(check_readme_links=True)`.
- Notion multi-select values sanitize commas automatically to avoid API errors, and `rich_text` values truncate safely to Notion's 2,000-character limit.

---

## License

Released under the [MIT License](LICENSE).
