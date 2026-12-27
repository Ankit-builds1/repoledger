# RepoLedger

RepoLedger is a local-only Model Context Protocol (MCP) server and portable Agent Skill for managing a developer's GitHub repositories, Notion project tracker, live demo uptime history, portfolio exports, and grounded launch or resume copy from any MCP-compatible AI client.

It runs strictly over `stdio` transport on your own machine. No cloud deployment, hosted backend, or external database is required.

## What It Includes

- **11 `FastMCP` tools** for GitHub-to-Notion diffing, metadata extraction, async live demo checks, SQLite regression tracking, launch-readiness audits, stale-project detection, JSON/Markdown exports, and grounded copy/resume evidence briefs.
- **Portable Agent Skill (`skills/repoledger/SKILL.md`)** instructing any AI agent to preview writes first, confirm before mutating Notion, stay grounded in returned repo data, and troubleshoot missing credentials.
- **Zero hardcoded identity**: every username, token, Notion database ID, and property name is loaded from environment variables or tool arguments.
- **Optional external monitor hook (`HEALTH_STATUS_FILE`)**: ingest a local JSON status file from tools such as DeployGuard AI without making it a dependency.

## Architecture

```mermaid
flowchart LR
    Client["MCP Client\n(Claude Desktop / Codex / Antigravity)"] <-->|"stdio (JSON-RPC)"| Server["RepoLedger Server\nFastMCP (11 tools)"]
    Skill["skills/repoledger/SKILL.md"] -.->|"safety & workflow rules"| Client
    Server --> GH["GitHub REST API"]
    Server --> Notion["Notion API\n(configurable schema)"]
    Server --> Checker["Async Health Checker\n(HEAD -> GET fallback)"]
    Checker --> SQLite["SQLite History\n./data/health_history.db"]
    External["Optional JSON File\nHEALTH_STATUS_FILE"] -.-> Checker
    Server --> Exporter["Portfolio Exporter\nJSON / Markdown"]
```

All diagnostic logging is written to `stderr` so `stdout` stays reserved for MCP `stdio` framing.

## Tool Reference

| Tool | Purpose | Mutates State? |
| --- | --- | --- |
| `diff_github_vs_notion` | Compare public GitHub repos against Notion rows using normalized GitHub URLs. | Read-only |
| `extract_repo_metadata` | Fetch description, topics, language, homepage, license, README snippet, and manifest hints (`requirements.txt`, `pyproject.toml`, `package.json`, `Dockerfile`). | Read-only |
| `check_demo_health` | Check URLs concurrently (`HEAD` with `GET` fallback), detect `HEALTHY` → `DOWN`/`TIMEOUT` regressions, and optionally save to SQLite. | Local SQLite when `save_history=True` |
| `get_health_history` | Read recent SQLite check entries, consecutive failure counts, and regression events for one URL or all tracked URLs. | Read-only |
| `upsert_notion_project` | Create or update a Notion row matched by normalized `GitHub URL`. Defaults to `dry_run=True`. | Notion write only when `dry_run=False` |
| `sync_all_projects` | Diff GitHub vs. Notion, extract metadata for missing repos, optionally run health checks, and preview or apply Notion creates. | Notion write only when `dry_run=False` |
| `audit_repo` | Evaluate launch readiness (README, description, license, topics, homepage/demo URL, optional README link check) and return prioritized fixes. | Read-only |
| `find_stale_or_archived_projects` | Cross-reference GitHub, Notion (when configured), and SQLite health history for archived repos, repos inactive ≥ `stale_days`, and repeated demo failures. | Read-only |
| `draft_project_copy` | Package verified repo facts, README highlights, and a brief for `"portfolio_card"`, `"linkedin"`, or `"x_post"` copy. | Read-only |
| `generate_resume_bullets` | Extract verified architecture/tool facts and verbatim README metrics with `[metric]` placeholder rules for `"software"`, `"ml"`, `"backend"`, `"fullstack"`, etc. | Read-only |
| `export_projects` | Export Notion or GitHub projects as portfolio-ready JSON or a GitHub profile README Markdown table (inline or saved to `output_path`). | Local file write only when `output_path` is set |

## Requirements

- Python 3.11 or newer
- [`uv`](https://docs.astral.sh/uv/) (recommended) or `python -m venv` + `pip`
- A GitHub username (optional read-only token recommended)
- A Notion integration token and shared database (required for Notion sync/diff/upsert/export)

## Local Installation

Clone the repository and install dependencies locally.

### Option A: `uv` (recommended)

```bash
git clone https://github.com/Ankit-builds1/repoledger.git
cd repoledger
uv sync --extra dev
```

Verify the install:

```bash
uv run pytest
```

### Option B: `venv` + `pip`

```bash
git clone https://github.com/Ankit-builds1/repoledger.git
cd repoledger
python -m venv .venv
# macOS / Linux:
source .venv/bin/activate
# Windows (PowerShell):
.venv\Scripts\Activate.ps1

pip install -e ".[dev]"
pytest
```

## Credential Setup

Copy `.env.example` to `.env` and fill in your own values (`.env` and `./data/` are gitignored):

```bash
cp .env.example .env
```

### 1. GitHub Configuration

- `GITHUB_USERNAME`: Your GitHub username (can also be overridden per tool call).
- `GITHUB_TOKEN` (optional): Unauthenticated GitHub REST requests are limited to 60 requests/hour. To raise the limit to 5,000 requests/hour:
  1. Open **GitHub Settings → Developer settings → Personal access tokens → Fine-grained tokens**.
  2. Create a token with **Public Repositories (read-only)** access (no write scopes are needed).
  3. Paste it into `GITHUB_TOKEN` in `.env`.

### 2. Notion Integration & Database

1. Open [notion.so/my-integrations](https://www.notion.so/my-integrations) and create an **Internal integration**.
2. Copy the integration secret into `NOTION_API_KEY` in `.env`.
3. Create (or open) a Notion database with these default columns:

| Default Property Name | Notion Type | Env Override |
| --- | --- | --- |
| `Project Name` | Title | `NOTION_PROP_PROJECT_NAME` |
| `GitHub URL` | URL | `NOTION_PROP_GITHUB_URL` |
| `Live Demo URL` | URL | `NOTION_PROP_LIVE_DEMO_URL` |
| `Short Brief` | Text (`rich_text`) | `NOTION_PROP_SHORT_BRIEF` |
| `Tech Stack` | Multi-select | `NOTION_PROP_TECH_STACK` |

4. Copy the 32-character database ID from the Notion URL (`https://www.notion.so/<workspace>/<DATABASE_ID>?v=...`) into `NOTION_DATABASE_ID` in `.env`.
5. **Important:** On the Notion database page, open **⋯ (top right) → Connections → Add connections** and select your integration. Without this step, Notion returns `404`.

### 3. Optional Health Checker Settings

| Variable | Default | Purpose |
| --- | --- | --- |
| `HEALTH_DB_PATH` | `./data/health_history.db` | Local SQLite database storing URL checks and regressions. |
| `HEALTH_TIMEOUT_SECONDS` | `10.0` | Per-URL request timeout in seconds. |
| `HEALTH_STATUS_FILE` | *(empty)* | Optional path to a local JSON file written by an external monitor (e.g., DeployGuard AI). |

#### Supported `HEALTH_STATUS_FILE` JSON Shapes

RepoLedger accepts any of these read-only local JSON structures and attaches matches as `external_status` in `check_demo_health`:

```json
{
  "results": [
    { "url": "https://app.example.com", "status": "HEALTHY", "source": "DeployGuard" }
  ]
}
```

It also accepts a top-level list of objects with `"url"`, an object containing `"services"`, `"urls"`, or `"checks"`, or a flat map keyed by URL.

## Connecting the MCP Server

Replace `/absolute/path/to/repoledger` with the actual path to your clone.

### Claude Desktop

Add to your `claude_desktop_config.json` (`~/Library/Application Support/Claude/claude_desktop_config.json` on macOS, `%APPDATA%\Claude\claude_desktop_config.json` on Windows):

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

If you keep secrets in `.env` inside the repo directory, you can omit `env` (RepoLedger loads `.env` via `python-dotenv` automatically).

### OpenAI Codex CLI

Add to `~/.codex/config.toml` (or use `codex mcp add`):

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

Add to your MCP config file:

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

### Using a Python Virtualenv Instead of `uv`

If you installed via `venv` + `pip`, point `command` directly to the virtualenv entrypoint:

- macOS / Linux: `"/absolute/path/to/repoledger/.venv/bin/repoledger"` with `"args": []`
- Windows: `"C:\\absolute\\path\\to\\repoledger\\.venv\\Scripts\\repoledger.exe"` with `"args": []`

## Installing the Portable Agent Skill

The repository ships a standalone skill at `skills/repoledger/SKILL.md`. Copy or symlink the `skills/repoledger` folder into your agent's skills directory:

- **Google Antigravity / generic Agent Skills**: `~/.agents/skills/repoledger/`
- **Claude Code**: `~/.claude/skills/repoledger/`
- **Project-local**: `<your-workspace>/.agents/skills/repoledger/`

Once loaded, agents automatically apply RepoLedger's preview-first, confirm-before-write, and zero-fabrication rules whenever you invoke RepoLedger workflows.

## Example Prompts

- **Add a single project with a custom demo URL:**
  > "Add my `invoice-parser` repo to Notion. Its live demo is `https://invoice-parser.example.com`. Preview the upsert first."
- **Run a full sync:**
  > "Run a dry-run sync of all my GitHub repos against Notion including live demo health checks. Show me what would be added and flag any broken links before writing."
- **Audit a repo before launch:**
  > "Audit `vector-note` for launch readiness and verify the links inside its README."
- **Review health history & regressions:**
  > "Show the recent health check history from SQLite and highlight any demos that regressed or failed twice in a row."
- **Find stale or archived projects:**
  > "Check which of my projects are archived, haven't been pushed in 180 days, or have repeatedly failing live demos."
- **Generate grounded resume bullets:**
  > "Extract evidence from `vector-note` and write 3 ATS-friendly ML resume bullets. Use `[metric]` placeholders where numbers aren't in the README."
- **Draft launch copy:**
  > "Draft a LinkedIn post and a portfolio card for `repoledger` strictly from the repository facts."
- **Export portfolio files:**
  > "Export my Notion project list to `./exports/projects.json` and preview a Markdown table I can paste into my GitHub profile README."

## Local SQLite Health Schema

Health checks are persisted locally to `HEALTH_DB_PATH` (default `./data/health_history.db`):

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
    checked_at TEXT NOT NULL         -- UTC ISO-8601 timestamp
);
```

A row sets `regression = 1` whenever the URL's previous recorded status was `HEALTHY` and its new status is `DOWN` or `TIMEOUT`.

## Troubleshooting

| Symptom | Cause & Fix |
| --- | --- |
| Notion returns `404` | Verify `NOTION_DATABASE_ID` and connect your integration under the database's **⋯ → Connections** menu. |
| Notion returns `401` | Re-copy `NOTION_API_KEY` into `.env` without surrounding quotes or extra whitespace. |
| Columns appear blank or writes fail | Confirm column names and types match the defaults above, or override them with `NOTION_PROP_*` env vars. |
| GitHub `403` / `429` rate limit | Add a read-only fine-grained `GITHUB_TOKEN` to `.env`. |
| MCP client fails to parse JSON | Ensure no wrapper script prints to `stdout`. RepoLedger logs exclusively to `stderr`. |
| Live demo falsely marked `DOWN` | Some hosts reject `HEAD`; RepoLedger automatically retries `400`, `403`, `405`, and `501` with `GET`. Check `error` and `status_code` in the tool output. |

## Development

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
└── README.md
```

Run tests locally (all HTTP calls are mocked via `httpx.MockTransport`, and SQLite uses temporary paths):

```bash
uv run pytest -v
```

## Security & Privacy

- All API tokens stay in your local `.env` or MCP client config.
- `.env` and `./data/` are excluded by `.gitignore`.
- RepoLedger never sends your Notion data, GitHub tokens, or health history to any third-party telemetry service.
- Write operations default to `dry_run=True` to prevent accidental mutations.

## License

MIT — see [LICENSE](LICENSE).
