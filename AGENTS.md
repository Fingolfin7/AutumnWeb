# AGENTS.md

Guidance for AI coding agents (Claude Code, Codex and others) working in this repository. `CLAUDE.md` only imports this file.

## Project Overview

Autumn is a Django-based time and project tracking web application. It's the browser-accessible version of the [Autumn CLI](https://github.com/Fingolfin7/Autumn), with import/export compatibility between the two.

## Commands

Python 3.11 or newer is required (Pillow 13's minimum).

```bash
# Create/activate virtual env (optional but recommended)
python -m venv .venv
# Windows PowerShell:
.\.venv\Scripts\Activate.ps1
# macOS/Linux:
source .venv/bin/activate

# Development server (Django renders the page shell; the UI is the React app in frontend/)
python manage.py runserver

# Web UI (frontend/, Node 22)
cd frontend && npm ci
npm run dev        # Vite on :5173; run Django with VITE_DEV_SERVER=http://localhost:5173 for hot reload
npm run build      # Writes core/static/app/ (gitignored); Django serves it when VITE_DEV_SERVER is unset
npm run gen:api    # Regenerate src/api/schema.d.ts after changing openapi-v2.yaml (CI checks it)
npm run typecheck && npm test
npm run e2e         # Playwright suite (Chromium; first `npx playwright install chromium`): builds the app, serves it from Django on a throwaway SQLite db seeded by seed_demo; needs Python, set PYTHON to the venv interpreter
npm run screenshots # README screenshots into docs/screenshots/ from the same throwaway server plus fictional plans (screenshots/)

# After an API change: refresh the schema, then gen:api above, then the MCP tools
python manage.py spectacular --file openapi-v2.yaml  # CI checks it
(cd integrations/mcp && npm run build)  # Writes src/operations.json, which core/mcp.py serves

# Database migrations
python manage.py makemigrations
python manage.py migrate

# Run all tests
pip install -r requirements-dev.txt
python manage.py test
(cd frontend && npx tsc --noEmit && npx vitest run)  # Frontend checks
PG_BIN=<pgsql/bin> PGDATA=<data dir> PYTHON=<venv python> scripts/test_postgres.sh [labels]  # Same tests on a local PostgreSQL (started and stopped for the run)

# Run specific test file
python manage.py test core.test_timeline

# Custom management commands
python manage.py export <username> --output_file=<path>
python manage.py import <username> <path> [--merge | --force]
python manage.py clear --username=<user>  # Delete all project data (omit --username for all users)
python manage.py seed_demo [--username=demo --password=demo-pass-123] [--reset [--force]]  # Fictional demo account (used by e2e); --reset needs DEBUG or --force
python manage.py clear_temp_uploads --older-than-hours=24 [--dry-run]  # Sweep abandoned import uploads from MEDIA_ROOT/temp
python manage.py embed_sessions [--username=<user>] [--dry-run] [--limit=N]  # Embed new/changed sessions and projects for semantic search (backfill/repair; web processes do it after edits)
python manage.py weekly_email <username> [--week YYYY-MM-DD] [--no-ai] [--html PATH] [--send]  # Preview the weekly review email
python scripts/semantic_search_eval.py [--keyword-only]  # Keyword vs hybrid search on fictional records; needs OPENAI_API_KEY
```

## Architecture

### Web UI (frontend/)

The browser UI is a React 19 + TypeScript single-page app in `frontend/` (Vite, react-router, TanStack Query, openapi-fetch). It talks only to `/api/v2/`; its client types are generated from `openapi-v2.yaml`, so API changes go through the schema first.

- Django still owns every URL: each page route in `core/urls.py` (and `profile/`, `insights/`) points at `core.spa.spa`, which renders `core/templates/core/spa.html` with the built bundle and a JSON bootstrap blob (`bootstrap_payload`). Unknown paths are real 404s, and auth pages (login, register, password reset, OAuth, MCP consent) stay server-rendered.
- Adding a page means an entry in `frontend/src/app/routePatterns.ts` and a Django route to `spa` under the same path.
- Pages live in `frontend/src/features/<area>/`; shared shell, toasts, command palette and offline sync in `frontend/src/app/`. The Night Ledger look comes from `core/static/core/css/focus_desk.css`, shared with the server-rendered pages; `frontend/src/styles/app.css` only adds what the app introduces.
- Offline: TanStack Query's cache is persisted to localStorage. Timer starts and stops made offline are queued and replayed (`frontend/src/lib/offlineQueue.ts`). A note typed on a running timer stays on the device until the server has it, and is joined with, never dropped for, a change made elsewhere (`frontend/src/lib/noteDrafts.ts`). Stop content the server didn't take is kept until the user adds or discards it (`frontend/src/lib/unsentStops.ts`). A refresh that can't reach the server keeps the data it had (`frontend/src/app/savedData.ts`). The service worker (`core/static/core/pwa/service-worker.js`) keeps the app shell and built assets.
- Polling (running timers every 15 s, the Home timeline every 5 min) pauses while the tab is hidden or after 3 minutes without input (`frontend/src/app/attention.ts`), so a tab left open lets the database (Neon) suspend.
- Render builds with `bash scripts/render-build.sh`.

### Django Apps

- **core/** - Main app: projects, sessions, timers, commitments, reminders, search, reports, API, MCP
- **users/** - Authentication, user profiles, encrypted API key storage, account email
- **llm_insights/** - LLM chat integration (Gemini, OpenAI, Claude)

### Data Model Hierarchy

```
User → Context → Projects → SubProjects → Sessions
```

- **Context**: Activity scopes (Work, Personal, Study)
- **Projects**: Parent containers with status (active/paused/complete/archived)
- **SubProjects**: Child tasks within projects
- **Sessions**: Time records with start/end times, notes, and subproject references
- Sessions have many-to-many relationships with both Projects and SubProjects
- A project's optional plan: `due_date`, `estimate_minutes` (time budget) and one metric (`metric_*` fields; "latest" readings like a weight, or "total" readings that add up like pages) with `ProjectReading` rows. Export format 2 and account backups carry it; an import only fills plan parts a project lacks and skips readings it already has. A deleted session's readings remember it (`detached_session_uuid`) and relink on Undo

### API Structure (core/api_v2/)

The only API is `/api/v2/`, documented in `openapi-v2.yaml` and also called by the Autumn CLI and MCP clients. All endpoints require authentication (session or token) except `GET /healthz/`, a root health check used to probe or wake sleeping deployments. Durations are in **minutes** (float).

### LLM Handlers (llm_insights/)

One handler per provider (`gemini_handler.py`, `openai_handler.py`, `claude_handler.py`) on `base_handler.py`, always with the user's own key or ChatGPT login.
User API keys are encrypted with Fernet (derived from `SECRET_KEY`) and stored in the Profile model as BinaryFields.
Rotating `SECRET_KEY` will invalidate existing encrypted keys unless you migrate/re-encrypt them.

### Key Files

- `core/importer.py` (format 1 and the shared entry points) and `core/importer2.py` (format 2) - used by the API, the streaming import page and the `import` command. `core/temp_uploads.py` stages the page's upload between its POST and the stream GET
- `core/services/account_backup.py` - account backup ZIPs. Changing a backed-up model needs a migration step; follow `docs/account-backups.md`
- `core/services/semantic_search.py` - meaning-based search on OpenAI embeddings, written with each user's own key while `ai_features_enabled`
  - `core/services/embedding_sync.py` re-embeds an account shortly after edits, asked by `core/signals.py`; an `update()` that bypasses signals must call `request_sync_on_commit`
  - A search embeds only the query and falls back to keyword results on any failure
  - Related matches are never capped silently: every one above the cutoff is listed or counted. The cutoff is `?similarity=`, else `Profile.related_similarity`, else `SEMANTIC_SEARCH_MIN_SIMILARITY`
  - The Sessions page and MCP share one ranked list (`core.search.rank_sessions`). `core.search.search_sessions(..., related=)` must run after every other filter, since related matches are drawn from what the filters left
  - Charts and Insights count related sessions only with their "Include related sessions" toggle; API responses say what happened in `X-Autumn-Related: included|unavailable`
  - The optional AI ordering (`Profile.search_ranker`, `core/services/rerank.py`) may add near misses but never removes a match
- `llm_insights/attachments.py` - files attached to Insights questions, extracted to text once at upload so every provider can read them; the stored file goes with its row, unsent uploads after a day
- `core/services/project_health.py` - plan pace shared by Home, the weekly review and the weekly email
- `core/services/weekly_email.py` - the opt-in weekly review email, sent by the reminder dispatcher; its recap uses the account's ChatGPT login first, its OpenAI key second, else quotes notes
- `core/services/destructive.py` - merges and deletes; incompatible metrics or a commitment block a merge, a context or plan conflict needs `context_id`/`plan_source_id`
- `core/error_alerts.py` - emails the owner about anything logged at ERROR and page crashes the React app reports, so log failures Autumn already recovers from as warnings. Never put request bodies or query strings in an alert
- `core/mcp.py`, `core/mcp_oauth.py` - the remote MCP server at `/mcp` and its OAuth consent (`docs/mcp-clients.md`)
- `users/emails.py`, `users/throttle.py` - account email and its limits: a sign-up stays inactive until its emailed link is followed, and an unconfirmed one gives up its email to the next sign-up with it. Templates extend `users/templates/users/email/base.html`

## Environment Variables

Required in `.env`:
```
SECRET_KEY=<django-secret>
DEBUG=TRUE/FALSE
```

Optional:
```
DATABASE_URL=postgres://...  # Falls back to SQLite
SERVE_MEDIA=TRUE  # For PaaS deployments
VITE_DEV_SERVER=http://localhost:5173  # Dev only: load the UI from Vite instead of the built bundle
ALLOWED_HOSTS=autumn.example.com,localhost  # Comma-separated; defaults to *
SECURE_COOKIES=FALSE  # Only for a deployment served over plain HTTP; defaults to on when DEBUG is off (HTTPS-only login/CSRF cookies, 30-day HSTS via SECURE_HSTS_SECONDS)
ALLOW_REGISTRATION=FALSE  # Registration is closed unless explicitly enabled
# Email: configured provider is Brevo SMTP; no EMAIL_HOST uses the dev console backend.
EMAIL_HOST=smtp-relay.brevo.com
EMAIL_PORT=587
EMAIL_HOST_USER=<Brevo SMTP login>
EMAIL_HOST_PASSWORD=<Brevo SMTP key>
EMAIL_USE_TLS=TRUE
EMAIL_TIMEOUT=10  # Seconds
ERROR_ALERTS=TRUE  # Error alert emails; defaults to on when EMAIL_HOST is set and DEBUG is off
ERROR_ALERT_EMAILS=you@example.com  # Comma-separated; defaults to the superusers, but only a set address works while the database is down
DEFAULT_FROM_EMAIL=Autumn <noreply@localhost>  # Use your verified sender in production; SERVER_EMAIL follows this
EMAIL_BACKEND=django.core.mail.backends.smtp.EmailBackend  # Optional override; otherwise chosen from EMAIL_HOST
GOOGLE_OAUTH_CLIENT_ID=<google-web-client-id>
GOOGLE_OAUTH_CLIENT_SECRET=<google-web-client-secret>
GITHUB_OAUTH_CLIENT_ID=<github-oauth-client-id>
GITHUB_OAUTH_CLIENT_SECRET=<github-oauth-client-secret>
PUSH_VAPID_PUBLIC_KEY=<base64url public key>
PUSH_VAPID_PRIVATE_KEY=<private key secret; never commit>
PUSH_VAPID_SUBJECT=mailto:admin@example.com
PUSH_ALLOWED_ENDPOINT_SUFFIXES=fcm.googleapis.com,push.services.mozilla.com,notify.windows.com,push.apple.com
RUN_REMINDER_DISPATCHER=FALSE  # TRUE runs the dispatcher thread inside the web process
SEMANTIC_SEARCH_MIN_SIMILARITY=0.45  # Default related-match cutoff; accounts override in Profile, searches with ?similarity=
SEMANTIC_SYNC_ON_WRITE=TRUE  # Background re-embedding after edits in web processes
PUSH_DISPATCH_SAFETY_RESCAN_SECONDS=900  # Durable fallback; minimum 300 seconds
PUSH_MAX_ATTEMPTS=5  # Maximum attempts per device before terminal failure
PUSH_RETRY_BASE_SECONDS=30  # Exponential-backoff base for transient failures
```

Google and GitHub buttons are enabled independently when both credentials for
that provider are set. See `docs/social-auth.md`.

Reminders, the weekly review email and other due work are sent by
`run_dispatch_pass` in `core/services/reminder_dispatcher.py`, run either by the
`python manage.py dispatch_timer_reminders --once` cron command or by a daemon
thread in the web process (`RUN_REMINDER_DISPATCHER=TRUE`). The thread sleeps
until persisted work is due, so an idle database can suspend; Gunicorn starts it
from `post_worker_init`, after the fork, and management commands never start it.
Browser test notifications are queued for the dispatcher, not sent from a
request. The README covers setup and the `notification_dispatch` logs.

## Database Notes

- Development: SQLite (`db.sqlite3`)
- Production: PostgreSQL supported via `DATABASE_URL`
- PostgreSQL returns `memoryview` for BinaryFields - convert to `bytes()` before Fernet decryption

## Testing

Tests are in `core/test_*.py`, `core/tests.py`, `users/`, and `llm_insights/`.
Install `requirements-dev.txt` for test-only dependencies. CI runs on Windows
with SQLite and Python 3.11, and Ubuntu with PostgreSQL and Python 3.13.
Some failures only show on PostgreSQL (production runs it too):
`scripts/test_postgres.sh` runs the suite against a local server from plain
PostgreSQL binaries (e.g. EnterpriseDB's Windows "binaries" zip, unpacked
anywhere; no install or service), starting it on 127.0.0.1 for the run and
stopping it after. It refuses to run if `.env` points Django elsewhere.
Frontend tests are Vitest (`npm test` in `frontend/`); CI also checks that
`src/api/schema.d.ts` matches `openapi-v2.yaml`, type-checks and builds the app.
