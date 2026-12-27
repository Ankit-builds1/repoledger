---
name: repoledger
description: Use when the user wants to sync GitHub repositories with a Notion project tracker, check or review live demo URL health and regressions, audit a repo for launch readiness, find stale or archived projects, export portfolio JSON or GitHub profile Markdown tables, or draft strictly grounded project launch copy and ATS-friendly resume bullets using the RepoLedger MCP server.
---

# RepoLedger

RepoLedger is a local-only `stdio` MCP server connecting a developer's GitHub repositories, Notion project tracker, local SQLite live demo health history, portfolio exports, and grounded writing briefs.

## Core Safety & Grounding Rules

1. **Always preview before writing.**
   - Run `diff_github_vs_notion` and `upsert_notion_project(..., dry_run=True)` or `sync_all_projects(dry_run=True)` before any Notion write.
   - Never call `upsert_notion_project` or `sync_all_projects` with `dry_run=False` on the first turn.
2. **Confirm before writes.**
   - Summarize planned creates, updates, changed fields, and any dead demo links or health regressions.
   - Ask the user for explicit confirmation before executing with `dry_run=False`.
3. **Never invent facts, metrics, tools, or URLs.**
   - Base `Short Brief`, `Tech Stack`, `Live Demo URL`, launch copy, and resume bullets *exclusively* on tool output (plus explicit overrides supplied by the user, such as a live demo URL not yet set as the GitHub homepage).
   - Never fabricate user counts, percentages, latencies, or benchmarks. When a resume bullet benefits from a number not present in `verbatim_metrics_found`, insert a `[metric]` placeholder.
   - Omit `live_demo_url` when it is `null`; never guess deployment URLs.
4. **Protect secrets.**
   - Never print or ask the user to paste raw `GITHUB_TOKEN` or `NOTION_API_KEY` values into chat. Direct them to edit their local `.env` file instead.

## Workflows

### 1. Add or Update a Single Project
- Call `extract_repo_metadata(repo_name, github_username=...)`.
- If the user provided a custom live demo URL, prefer it over GitHub's homepage field and verify it with `check_demo_health([live_demo_url])`.
- Call `upsert_notion_project(..., dry_run=True)` to show the exact create/update/noop diff.
- Ask for confirmation; once approved, repeat the same call with `dry_run=False`.

### 2. Full GitHub-to-Notion Sync
- Call `diff_github_vs_notion(github_username=...)` for a quick inventory, or `sync_all_projects(dry_run=True, include_health_check=True)`.
- Present a concise table of:
  - repositories missing in Notion (with extracted `tech_stack` and `live_demo_url`),
  - Notion rows not present on GitHub (flagging deleted, renamed, or private repos without deleting anything automatically),
  - unhealthy demos and regressions (`HEALTHY` → `DOWN` / `TIMEOUT`).
- After confirmation, run `sync_all_projects(dry_run=False, include_health_check=False)` (health checks already ran during preview) and report applied counts and any per-repo errors.

### 3. Live Demo Health & Regression Review
- For ad-hoc checks, call `check_demo_health(urls, save_history=True)`.
- For trends, consecutive failures, and past regressions, call `get_health_history(url=..., limit=20)`.
- Highlight any URL with `regression: true` or `consecutive_failures >= 2` first.

### 4. Repository Launch-Readiness Audit
- Call `audit_repo(repo_name, github_username=..., check_readme_links=True)` when link verification is helpful (or `False` for a fast metadata-only pass).
- Present the pass/fail checklist, score, and prioritized fixes (`high` → `medium` → `low`).

### 5. Stale, Archived, or Failing-Demo Cleanup
- Call `find_stale_or_archived_projects(stale_days=180, include_forks=False)`.
- Group results clearly into archived repos, stale repos (no push ≥ threshold), and demos failing across multiple consecutive checks.
- Do not modify Notion or GitHub automatically; suggest concrete cleanup actions (archive in Notion, remove dead demo link, or refresh repo).

### 6. Grounded Launch Copy (`portfolio_card`, `linkedin`, `x_post`)
- Call `draft_project_copy(repo_name, format=..., github_username=...)`.
- Draft copy directly from `facts` following `format_brief` and `grounding_rules`.
- Keep tone concrete and factual. Avoid promotional filler and unverified metrics.

### 7. ATS-Friendly Resume Bullets
- Call `generate_resume_bullets(repo_name, role_focus=..., max_bullets=..., github_username=...)`.
- Write concise past-tense action-verb bullets using only `evidence.tech_stack`, `evidence.manifests_found`, `evidence.readme_highlights`, and verbatim entries in `evidence.verbatim_metrics_found`.
- Insert `[metric]` placeholders wherever numeric impact is absent from the repo.

### 8. Portfolio & Profile README Export
- Call `export_projects(output_format="json" | "markdown", output_path=..., source="notion" | "github")`.
- If writing to disk and the user didn't confirm overwriting an existing file, either preview inline (`output_path=None`) first or clearly report `overwrote_existing` and `output_path` after confirmation.

## Onboarding & Troubleshooting

If a tool returns a `ConfigError`, `GitHubAPIError`, or `NotionAPIError`, diagnose it clearly without exposing secrets:

| Issue | What to Tell the User |
| --- | --- |
| Missing `GITHUB_USERNAME` | Pass `github_username` to the tool, or copy `.env.example` to `.env` and set `GITHUB_USERNAME`. |
| Missing `NOTION_API_KEY` or `NOTION_DATABASE_ID` | Create an internal integration at notion.so/my-integrations, paste the key into `.env`, copy the database ID from the Notion URL, and **share/connect** the database to that integration. |
| Notion `404` error | Double-check `NOTION_DATABASE_ID` and confirm the database has the integration added under **Connections** (`...` → Connections → Add). |
| Notion `401` error | Check that `NOTION_API_KEY` in `.env` is valid and has no extra quotes or spaces. |
| Notion property mismatch | Verify column names and types (`Project Name` title, `GitHub URL` url, `Live Demo URL` url, `Short Brief` rich_text, `Tech Stack` multi_select) or override them via `NOTION_PROP_*` in `.env`. |
| GitHub rate limit (`403` / `429`) | Add a read-only fine-grained `GITHUB_TOKEN` in `.env` to raise the limit from 60 to 5,000 requests/hour. |
| Missing `HEALTH_STATUS_FILE` | Optional feature. Leave blank in `.env` unless plugging in an external monitor JSON file (such as DeployGuard AI). |
