<h1 align="center">📒&nbsp; RepoLedger</h1>

<p align="center"><strong>GitHub, Notion and demo health sync for MCP clients</strong><br>
11 tools &nbsp;·&nbsp; 1 portable skill &nbsp;·&nbsp; SQLite history &nbsp;·&nbsp; Python 3.11+</p>

<p align="center">
<a href="#quick-start">Quick start</a> &nbsp; / &nbsp;
<a href="#connect-your-mcp-client">Client setup</a> &nbsp; / &nbsp;
<a href="#install-the-skill">Skill</a> &nbsp; / &nbsp;
<a href="#tool-reference">Tool reference</a> &nbsp; / &nbsp;
<a href="#health-history-and-exports">Health &amp; exports</a> &nbsp; / &nbsp;
<a href="#understand-the-results">Rules</a> &nbsp; / &nbsp;
<a href="LICENSE">MIT license</a>
</p>

---

> **“Sync my repos without guessing or breaking Notion.”** Preview every change before writing, catch failing demos with local SQLite history, and draft launch copy or resume bullets strictly from verified repo facts.

RepoLedger runs locally on your own computer over `stdio`. It connects GitHub repositories to a Notion project database, records live demo health checks and regressions in SQLite, audits launch readiness, flags stale projects, and exports clean JSON or Markdown portfolios. No hosted server, cloud database, or AI API key is required.

## Quick start

Install [uv](https://docs.astral.sh/uv/getting-started/installation/) and Python 3.11+. Clone [`repoledger`](https://github.com/Ankit-builds1/repoledger) and install locally.

**1. Install dependencies and run tests**

```sh
git clone https://github.com/Ankit-builds1/repoledger.git
cd repoledger
uv sync --extra dev
uv run pytest -v
```

All tests run offline with mocked HTTP transports and temporary SQLite databases.

**2. Create your private `.env`**

```sh
cp .env.example .env
```

Add `GITHUB_USERNAME`, an optional read-only `GITHUB_TOKEN` (raises rate limit from 60 to 5,000 requests/hour), and—for Notion tools—`NOTION_API_KEY` and `NOTION_DATABASE_ID`. Remember to connect the Notion integration to the target database via **⋯ → Connections → Add connections**.

**3. Start the MCP server**

```sh
uv run repoledger
```

The server waits for an MCP client over standard input and output and logs only to `stderr`. For everyday use, let your client launch it with the [configuration below](#connect-your-mcp-client). Close a manually started process with Ctrl+C.

<details>
<summary><strong>Prefer standard <code>venv</code> and <code>pip</code>?</strong></summary>

```sh
python -m venv .venv
source .venv/bin/activate        # Windows PowerShell: .\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
pytest -v
```

Use `<repo>/.venv/bin/repoledger` (or `\.venv\Scripts\repoledger.exe` on Windows) as the client command with `[]` as arguments.

</details>

## Connect your MCP client

Replace `/absolute/path/to/repoledger` with your clone path (use forward slashes or escaped backslashes on Windows). If credentials live in `.env` inside the repo folder, the `env` block is optional.

**Codex** · Add this entry to `~/.codex/config.toml`.

```toml
[mcp_servers.repoledger]
command = "uv"
args = ["--directory", "/absolute/path/to/repoledger", "run", "repoledger"]
```

**Claude Desktop, Cursor and Google Antigravity** · Merge this entry into your MCP configuration.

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

**VS Code** · Use a `servers` entry in your MCP configuration.

```json
{
  "servers": {
    "repoledger": {
      "type": "stdio",
      "command": "uv",
      "args": ["--directory", "/absolute/path/to/repoledger", "run", "repoledger"]
    }
  }
}
```

Restart your client and ask it to diff your GitHub repos against Notion. On Windows or macOS desktop apps that cannot find `uv`, pass the full path from `which uv` or `(Get-Command uv).Source`.

## Install the skill

The [companion skill](skills/repoledger/SKILL.md) enforces preview-first Notion writes, flags missing repos and regressions before confirmation, and prevents invented metrics in launch copy or resume bullets.

Copy `skills/repoledger/` into your client's skills directory:

| Client / scope | Destination |
| --- | --- |
| Antigravity / generic Agent Skills | `~/.agents/skills/repoledger/` |
| Claude Code | `~/.claude/skills/repoledger/` |
| Single project workspace | `<workspace>/.agents/skills/repoledger/` |

Restart the client and try: **“Sync my GitHub repos to Notion, check live demos, and show the dry-run preview before writing.”**

## How a sync works

```mermaid
flowchart LR
    A[MCP client and skill] --> B[Local MCP server]
    B --> C[GitHub REST API]
    B --> D[Notion API]
    B --> E[Async health checker]
    E --> F[(Local SQLite)]
    X[Optional HEALTH_STATUS_FILE] -. Read only .-> E
    B --> G[Auditor and copy helpers]
    F --> G
    B --> H[JSON / Markdown exporter]
```

| Task | Start with | Follow up with |
| --- | --- | --- |
| Compare GitHub and Notion | `diff_github_vs_notion` | `extract_repo_metadata`, `sync_all_projects` |
| Add or update one row | `upsert_notion_project` (`dry_run=True`) | `upsert_notion_project` (`dry_run=False`) |
| Check live demos | `check_demo_health` | `get_health_history` |
| Audit launch readiness | `audit_repo` | `find_stale_or_archived_projects` |
| Write grounded copy | `draft_project_copy` | `generate_resume_bullets` |
| Export portfolio files | `export_projects` | — |

## Set up your Notion database

Create a Notion database with these default columns (or override names in `.env`):

| Default column | Notion type | Environment override |
| --- | --- | --- |
| `Project Name` | Title | `NOTION_PROP_PROJECT_NAME` |
| `GitHub URL` | URL | `NOTION_PROP_GITHUB_URL` |
| `Live Demo URL` | URL | `NOTION_PROP_LIVE_DEMO_URL` |
| `Short Brief` | Text (`rich_text`) | `NOTION_PROP_SHORT_BRIEF` |
| `Tech Stack` | Multi-select | `NOTION_PROP_TECH_STACK` |

Connect your internal integration to the database page (**⋯ → Connections → Add connections**). Missing this step causes Notion to return HTTP `404`.

## Try it right away

> Run a dry-run sync of my GitHub repos to Notion including live demo health checks. Highlight regressions and Notion-only rows before applying.

> Add my `invoice-parser` repo to Notion with live demo `https://invoice-parser.example.com`. Verify the URL and preview the upsert first.

> Audit `vector-note` for launch readiness and verify the links inside its README.

> Find projects that are archived, inactive for 180 days, or have 2+ consecutive failed health checks.

> Draft a `portfolio_card`, a `linkedin` post, and 3 ML-focused resume bullets for `vector-note` using verified repo evidence and `[metric]` placeholders only.

> Export my Notion projects to `./exports/projects.json` and print a Markdown table for my GitHub profile README.

## Tool reference

The server exposes 11 `FastMCP` tools in [`src/repoledger/server.py`](src/repoledger/server.py).

| Tool | Summary | Writes? |
| --- | --- | --- |
| `diff_github_vs_notion` | Diff public GitHub repos vs. Notion rows by normalized URL. | No |
| `extract_repo_metadata` | Extract grounded description, topics, language, license, README snippet, and manifest stack hints. | No |
| `check_demo_health` | Run concurrent `HEAD` → `GET` checks and detect regressions vs. SQLite history. | Local SQLite (if `save_history=True`) |
| `get_health_history` | Query recent SQLite entries, consecutive failures, and regressions. | No |
| `upsert_notion_project` | Create or update a Notion row matched by normalized `GitHub URL`. | Notion (if `dry_run=False`) |
| `sync_all_projects` | Diff, extract metadata, check demos, and preview or apply Notion creates. | Notion (if `dry_run=False`) |
| `audit_repo` | Check README, description, license, topics, demo URL, and optional README links. | No |
| `find_stale_or_archived_projects` | Cross-reference GitHub, Notion, and SQLite for archived, stale, or failing repos. | No |
| `draft_project_copy` | Package verified facts for `portfolio_card`, `linkedin`, or `x_post`. | No |
| `generate_resume_bullets` | Extract grounded evidence and verbatim README metrics with `[metric]` rules. | No |
| `export_projects` | Export Notion or GitHub projects to JSON or a Markdown table. | File (if `output_path` is set) |

<details>
<summary><strong>Expand exact signatures and defaults</strong></summary>

- `diff_github_vs_notion(github_username: str | None = None, include_forks: bool = False)`
- `extract_repo_metadata(repo_name: str, github_username: str | None = None)`
- `check_demo_health(urls: list[str], save_history: bool = True)`
- `get_health_history(url: str | None = None, limit: int = 20)`
- `upsert_notion_project(project_name: str, github_url: str, live_demo_url: str | None, short_brief: str, tech_stack: list[str], dry_run: bool = True)`
- `sync_all_projects(dry_run: bool = True, include_health_check: bool = True, github_username: str | None = None)`
- `audit_repo(repo_name: str, github_username: str | None = None, check_readme_links: bool = False)`
- `find_stale_or_archived_projects(stale_days: int = 180, include_forks: bool = False, github_username: str | None = None)`
- `draft_project_copy(repo_name: str, format: str = "portfolio_card", github_username: str | None = None)`
- `generate_resume_bullets(repo_name: str, role_focus: str = "software", max_bullets: int = 3, github_username: str | None = None)` (`max_bullets` clamped to `1..6`; profiles: `software`, `ml`, `backend`, `fullstack`, `data`, `devops`)
- `export_projects(output_format: str = "json", output_path: str | None = None, source: str = "notion")`

</details>

## Health history and exports

### Demo health checks

Checks are stored in SQLite at `HEALTH_DB_PATH` (default `./data/health_history.db`).

- Requests send `HEAD` first and retry with `GET` on HTTP `400`, `403`, `405`, or `501`.
- Status codes `200–399` record `HEALTHY`; `400+` or request errors record `DOWN`; timeouts record `TIMEOUT`; malformed or non-HTTP(S) URLs record `INVALID`.
- A regression (`regression = 1`) is flagged when `previous_status == "HEALTHY"` and the new result is `DOWN` or `TIMEOUT`.
- Set `HEALTH_STATUS_FILE` to enrich results read-only from an external monitor JSON file (array of `{url, ...}`, object with `results`/`services`/`urls`/`checks`, or flat URL-keyed map).

### Export formats

- **`json`:** `{source, count, projects: [{project_name, github_url, live_demo_url, short_brief, tech_stack, last_pushed_at, archived}]}`.
- **`markdown`:** GitHub profile README table with escaped pipes and newlines so columns stay aligned.

### Environment variables

| Variable | Default | Description |
| --- | --- | --- |
| `GITHUB_USERNAME` | — | Default GitHub account when not passed per call. |
| `GITHUB_TOKEN` | — | Optional read-only PAT (raises rate limit to 5,000/hr). |
| `NOTION_API_KEY` | — | Internal Notion integration secret. |
| `NOTION_DATABASE_ID` | — | Target 32-character Notion database ID. |
| `NOTION_API_VERSION` | `2022-06-28` | Notion REST API version header. |
| `NOTION_PROP_*` | Default column names | Overrides for `PROJECT_NAME`, `GITHUB_URL`, `LIVE_DEMO_URL`, `SHORT_BRIEF`, `TECH_STACK`. |
| `HEALTH_DB_PATH` | `./data/health_history.db` | Local SQLite database path. |
| `HEALTH_TIMEOUT_SECONDS` | `10.0` | Per-URL HTTP timeout in seconds. |
| `HEALTH_STATUS_FILE` | — | Optional local JSON file from an external monitor. |

## Understand the results

| Output | Interpretation | Next step |
| --- | --- | --- |
| `action: "create"` / `"update"` with `dry_run: true` | Preview only; Notion was not modified. | Review `changes`, then rerun with `dry_run=False`. |
| `in_notion_not_github` non-empty | Rows exist in Notion with no matching GitHub repo. | Review manually; RepoLedger never deletes rows automatically. |
| `regression: true` | Demo moved from `HEALTHY` to `DOWN` or `TIMEOUT`. | Check `status_code`, `error`, and recent deployments. |
| `[metric]` in drafted bullets | No verified number was found in repo data or README. | Replace with a measured figure or remove the claim. |

### Safety and grounding rules

- Writes default to `dry_run=True` for both `upsert_notion_project` and `sync_all_projects`.
- GitHub URLs normalize across `http`/`https`, `www.`, `.git`, trailing slashes, SSH `git@github.com:`, and query/fragment suffixes.
- Tech stack hints come strictly from GitHub metadata, topics, and parsed manifests (`requirements.txt`, `pyproject.toml`, `package.json`, `Dockerfile`).
- Notion multi-select values strip commas and `rich_text` truncates to 2,000 characters.
- Outbound HTTP requests go only to GitHub, Notion, and URLs you explicitly pass to health or README-link checks.
- `.env`, `*.db`, and `./data/` are gitignored. Never paste tokens into chat or commit them.

## Troubleshooting

| Symptom | Cause | Fix |
| --- | --- | --- |
| Notion returns `404` | Integration not shared with DB | Open the Notion DB page → **⋯ → Connections → Add connections**. |
| Notion returns `401` | Invalid or quoted token | Re-copy `NOTION_API_KEY` into `.env` with no extra quotes or spaces. |
| GitHub `403` / `429` | Unauthenticated rate limit | Add a read-only fine-grained `GITHUB_TOKEN` in `.env`. |
| `No module named 'mcp.server.fastmcp'` | `mcp` 2.x installed instead of 1.x | Run `uv sync --extra dev` (pins `mcp[cli]>=1.2.0,<2`). |
| Client fails to parse JSON | Non-JSON printed to `stdout` | Ensure wrapper scripts don't print; RepoLedger logs only to `stderr`. |

See [`skills/repoledger/SKILL.md`](skills/repoledger/SKILL.md) for the portable skill, [`.env.example`](.env.example) for configuration defaults, and the [MIT license](LICENSE).
