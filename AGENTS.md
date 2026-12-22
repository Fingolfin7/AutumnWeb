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
npm run gen:api    # Regenerate src/api/schema.d.ts after changing openapi-v2.yaml
npm run typecheck && npm test
npm run e2e         # Playwright suite (Chromium; first `npx playwright install chromium`): builds the app, serves it from Django on a throwaway SQLite db seeded by seed_demo; needs Python, set PYTHON to the venv interpreter
npm run screenshots # README screenshots into docs/screenshots/ from the same throwaway server plus fictional plans (screenshots/)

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
python manage.py import <username> --input_file=<path>
python manage.py clear --username=<user>  # Delete all project data (omit --username for all users)
python manage.py seed_demo [--username=demo --password=demo-pass-123] [--reset [--force]]  # Fictional demo account (used by e2e); --reset needs DEBUG or --force
python manage.py clear_temp_uploads --older-than-hours=24 [--dry-run]  # Sweep abandoned import uploads from MEDIA_ROOT/temp
python manage.py embed_sessions [--username=<user>] [--dry-run] [--limit=N]  # Embed new/changed sessions and projects for semantic search (backfill/repair; web processes do it after edits)
python scripts/semantic_search_eval.py [--keyword-only]  # Keyword vs hybrid search on fictional records; needs OPENAI_API_KEY
```

## Architecture

### Web UI (frontend/)

The browser UI is a React 19 + TypeScript single-page app in `frontend/` (Vite, react-router, TanStack Query, openapi-fetch). It talks only to `/api/v2/`; its client types are generated from `openapi-v2.yaml` (`npm run gen:api`), so API changes go through the schema first.

- Django still owns every URL: each page route in `core/urls.py` (and `profile/`, `insights/`) points at `core.spa.spa`, which renders `core/templates/core/spa.html` with the Vite bundle from `core/static/app/manifest.json` and a JSON bootstrap blob (`bootstrap_payload`: user, profile defaults, contexts, CSRF token, flash messages). Unknown paths are real 404s, and auth pages (login, register, password reset, OAuth) stay server-rendered.
- Adding a page means an entry in `frontend/src/app/routePatterns.ts` and a Django route to `spa` under the same path, keeping the old URL name.
- Pages live in `frontend/src/features/<area>/`; shared shell, toasts, command palette and offline sync in `frontend/src/app/`. The "Growth rings" look lives in `frontend/src/styles/` (`theme.css` tokens and the eight project hues, `shell.css` the clock column, tabs and dial, `pages.css` page layouts, `parts.css`/`app.css`/`forms.css` shared pieces). `frontend/src/features/rings/` draws the 24-hour dial (noon on top, today outermost). A project's colour comes from `frontend/src/lib/hue.ts` as a `.hue-N` class that sets `--p`, `--flood` and `--on-flood`; the running project's colour fills the clock column (`frontend/src/features/timers/NowPanel.tsx`). Day/Night/Auto is a per-device choice (`frontend/src/app/theme.ts`). Server-rendered pages load the same styles through `{% page_styles %}` (`frontend/src/server.ts`, `gate.css`), so they need a build too.
- Offline: TanStack Query's cache is persisted to localStorage, timer start/stop made offline are queued (`frontend/src/lib/offlineQueue.ts`) and replayed when the server is reachable, a note typed on a running timer is kept on the device from the first keystroke until the server has it (`frontend/src/lib/noteDrafts.ts`: the open editor saves it, anything left behind is sent in the background, and text is joined with, never dropped for, a change made elsewhere), and the service worker (`core/static/core/pwa/service-worker.js`) keeps the app shell and built assets. A refresh that can't reach the server keeps the query's data and its saved copy (`frontend/src/app/savedData.ts`, which also saves Home, the project lists and the latest sessions in the background after each load), and on a hanging connection the service worker shows the saved shell after 4 s for the pages the app is opened on. A page whose code can't be fetched (offline before it was saved, or replaced by a deploy) shows `frontend/src/app/PageError.tsx` inside the shell and reloads once by itself when Autumn is reachable.
- Polling (running timers every 15 s, the Home timeline every 5 min) pauses while the tab is hidden or after 3 minutes without input (`frontend/src/app/attention.ts` drives TanStack Query's `focusManager`), so a tab left open lets the database (Neon) suspend; the next input refetches what went stale.
- Render builds with `bash scripts/render-build.sh` (pip install, `npm ci && npm run build`, collectstatic).

### Django Apps

- **core/** - Main app: Projects, SubProjects, Sessions, timers, charts, data visualization
- **users/** - Authentication, user profiles, encrypted API key storage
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
- A project's optional plan: `due_date`, `estimate_minutes` (time budget) and one metric (`metric_*` fields; "latest" readings like a weight, or "total" readings that add up like pages) with `ProjectReading` rows (`/api/v2/projects/{id}/readings/`; a timer stop, a logged session and a session PATCH also take `reading`, saved against that session at its end and shown on its row); format-2 export/import and account backups carry the plan, readings and `completed_at` (import only fills plan parts a project lacks and skips readings it already has). Subprojects can be finished (`completed_at`). The Projects page shows full cards only for active projects worked on in the last 30 days (`isQuiet` in `frontend/src/features/projects/logic.ts`); quiet, paused and past ones are compact rows, and the weekly review tidies quiet ones up in bulk

### API Structure (core/api_v2/)

The only API is `/api/v2/` (the legacy `/api/` surface is gone); `POST /api/v2/import/` shares its import logic with the streaming web import flow.

All API endpoints require authentication (session or token) except `GET /healthz/`, an unauthenticated root health check used to probe or wake sleeping deployments. Durations are in **minutes** (float). It is documented in `openapi-v2.yaml`.

### LLM Handler Pattern (llm_insights/)

Pluggable handler architecture with a base class:
- `base_handler.py` - Abstract base
- `gemini_handler.py` - Google Gemini (uses the user's profile key)
- `openai_handler.py` - OpenAI (user-provided key only)
- `claude_handler.py` - Anthropic Claude (user-provided key only)

User API keys are encrypted with Fernet (derived from `SECRET_KEY`) and stored in the Profile model as BinaryFields.
Rotating `SECRET_KEY` will invalidate existing encrypted keys unless you migrate/re-encrypt them.

### Key Files

- `core/views/` - the few Django views that remain: `switch_context` (the context form on server-rendered pages) and the `recommendation_usage` page. Every other page is the React app (`core/spa.py`) and every action goes through `core/api_v2/`
- `core/api_v2/` - versioned REST API package (`views`, `serializers`, `reports`, `commitments`, `contexts_tags`, `filters`, `import_export`); `openapi-v2.yaml` is the checked-in schema artifact
- `llm_insights/attachments.py` - files attached to Insights questions (`LLMAttachment`, stored under `insights/attachments/` in the default storage, S3 in production): images re-encoded, PDFs sent natively, .docx/transcript/text files extracted to text once at upload so every provider (and a chat that switches provider) can read them; each turn resends the chat's files newest first within a 12 MB budget; the stored file goes with its row (chat or account deletion), unsent uploads after a day. Upload/serve/delete via `/api/v2/insights/attachments/`, sent with `attachment_ids` on the stream request
- `core/importer.py` - Shared `iter_import` generator and `run_import` wrapper used by web and API imports
- `core/temp_uploads.py` - Staging of import uploads under `MEDIA_ROOT/temp` between `POST /api/v2/import/uploads/` and its stream GET, plus their cleanup
- `core/services/semantic_search.py` - meaning-based search: OpenAI `text-embedding-3-small` (512 dims) vectors in `SessionEmbedding`/`ProjectEmbedding`, written with each user's own OpenAI key while `ai_features_enabled`, by `core/services/embedding_sync.py` (a daemon thread in each web process re-embeds an account ~10 s after edits, requested via `core/signals.py` and `request_sync_on_commit` on `update()` paths that bypass signals; related searches also recheck an account every 10 min) and by `embed_sessions` for backfills; a search embeds just the query and falls back to keyword results on any failure. A vector is stale when its stored text digest no longer matches the record's current text (project/subproject names plus the note or description). Notes longer than one ~240-character passage also get per-passage vectors (`SessionPassageEmbedding`, replaced together under one digest of the session's text), and a session scores the better of its whole vector and its best passage. Sessions search is one ranked list shared by the Sessions page (React, via API v2) and MCP (`core.search.rank_sessions`: direct keyword matches newest first, then every related match above the cutoff best first; the API's default `ordering=relevance` returns that order with a per-row `match`, and the page lists related matches in their own "Related" section). `ordering=best` sorts all matches by similarity using the same single query embedding (unembedded direct matches follow newest first; unavailable semantic search falls back to relevance). The Sessions page remembers Newest/Best match via `order` in the URL and a device default. Optional `Profile.search_ranker` (`off` by default, `top`, `near`) uses gpt-6-luna Decisions to order the first 30 through web-only `GET /api/v2/sessions/best-match-order/`; `near` also scores up to 20 unmatched sessions below the cutoff but at or above 0.25 and adds those scoring at least 2.0/3 as related. It never removes an existing match. Decisions has no reasoning-effort parameter; pool depth is the only quality/cost setting. Attempts, including failures, are logged as `luna-search` with depth and Decisions-specific input/cache pricing (output is free) in RecommendationUsage. Projects lists every related project after the keyword matches (API v2 `related=true`); Charts and Insights count related sessions only with the "Include related sessions" toggle (`related=on`); API v2 sessions/reports/projects take `search` + `related=true` and answer with an `X-Autumn-Related: included|unavailable` header (the React Charts and Insights pages flip their "Including related" pill from it). A failed query embedding starts a 5-minute per-account cooldown (`FAILURE_COOLDOWN_SECONDS`). `core.search.search_sessions(..., user=, related=)` applies it and must run after every other filter, since related matches are drawn from what the filters left. The similarity cutoff is per search (`?similarity=` on pages and API v2, 0.25-0.60, echoed in `X-Autumn-Related-Similarity`), else the account's `Profile.related_similarity`, else `SEMANTIC_SEARCH_MIN_SIMILARITY`; the Related slider (`frontend/src/features/search/SimilaritySlider.tsx`) sets it; `RelatedOutcome(collect_scores=True)` scores down to the 0.25 floor so the slider can show live counts (`GET /api/v2/sessions/related-summary/` and `/projects/related-summary/`, web-only, not MCP tools). Keyword search (`core.search.search_words`) needs every word, in any order and field, drops common words, and keeps "quoted phrases" whole
- `core/services/project_health.py` - plan pace shared by Home's Project health (overdue or due within 14 days, budget used up, number falling behind, in the current context), the weekly review's tracked numbers (`weekly_metric_progress`, local week in the profile timezone) and the weekly email
- `core/error_alerts.py` - emails the owner about errors logged at ERROR (unhandled 500s, dispatcher failures, and page crashes the React app reports to `POST /api/v2/client-errors/`): once per kind of error per 24 h, at most 10 server and 3 browser alerts a day, tracebacks but never request bodies or query strings. On when `EMAIL_HOST` is set and DEBUG is off. Log failures Autumn already recovers from as warnings
- `core/services/destructive.py` - merges: `project_merge_preview` (`GET /api/v2/projects/merge/preview/`) lists what moves and what blocks; incompatible metrics or a commitment block a merge, a context or plan conflict needs `context_id`/`plan_source_id`, tags are unioned
- `frontend/src/lib/unsentStops.ts` - stop content the server didn't take (a 409 `already_stopped` with `details.unsaved`, a gone session or a rejected queued stop), kept per account until added from `frontend/src/app/UnsentStops.tsx` or discarded. A deleted session's readings remember it (`ProjectReading.detached_session_uuid`) and relink on Undo
- `frontend/src/features/search/savedViews.ts` - named filter views on the device per account, shared by Sessions, Charts and Insights. Session split is `POST /api/v2/sessions/{id}/split/` (`SessionMutationService.split_session`)
- `core/urls.py` - URL routing, including `/healthz/`
- `core/mcp.py`, `core/mcp_oauth.py` - the remote MCP server at `/mcp` and its OAuth consent
- `core/utils.py` - Helper functions, date parsing, data formatting
- `users/models.py` - Profile model with encrypted API key get/set methods
- `users/emails.py`, `users/throttle.py` - account email: sign-up stays inactive (`Profile.awaiting_email_confirmation`) until its emailed link is followed, and an unconfirmed sign-up gives up its email to the next sign-up with it (its username after 3 days); security notices (password reset, email change, Google/GitHub linked or removed, MCP authorized) and a new-account notice to superusers. Templates extend `users/templates/users/email/base.html`. Sign-ups are capped per IP (5/h) and site-wide (20/h, counted in the database); reset and resend requests per address
- `core/services/weekly_email.py` - the opt-in weekly review email (`NotificationPreference.weekly_review_email`, under the weekly review switch): what changed against the previous 4 weeks, where you left off (a recap of the week's notes by the account's chosen OpenAI model and effort, `weekly_recap_model`/`weekly_recap_effort`, default gpt-6-luna at medium, through the account's ChatGPT login first, its OpenAI key second, logged as `weekly-email` in RecommendationUsage; otherwise the end of each top project's latest note), commitments and plans coming up, and quiet projects. The weekly review event gets `email_due_at`; `run_dispatch_pass` sends it and retries up to 3 times. Preview with `python manage.py weekly_email <username> [--week YYYY-MM-DD] [--no-ai] [--html PATH] [--send]`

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
that provider are set. See `docs/social-auth.md` for provider setup and callback
URLs. Run `python manage.py migrate` after installing or updating dependencies.

Timer reminder delivery is optional and has two modes, both running the shared
`run_dispatch_pass` in `core/services/reminder_dispatcher.py` under the same
best-effort cache lock:

- the bounded `python manage.py dispatch_timer_reminders --once` cron command
  (or `--loop --max-seconds 30` locally); and
- an opt-in daemon thread enabled by `RUN_REMINDER_DISPATCHER=TRUE`.
  `CoreConfig.ready()` starts it for runserver/uvicorn/daphne; Gunicorn uses
  `post_worker_init` so the thread starts after the worker fork. It scans
  persisted deadlines at startup,
  sleeps until work is due, wakes on relevant local commits, and performs an
  infrequent safety rescan (default 900 seconds, minimum 300) for external or
  bulk writes. `should_start_dispatcher` gates it to web processes only
  (`runserver` autoreload child or
  `--noreload`, plus uvicorn/daphne; Gunicorn is gated by its worker hook); no
  management command,
  `test`/`migrate`/`check` included, ever starts it.

The VAPID private key remains server-only; browser test notifications are
queued for the dispatcher rather than sent from a request.

Each dispatch writes an INFO `notification_dispatch` record through the
`core.services.push` logger. It includes event/user identity, scheduled time,
overall status, targeted/delivered/pending/failed/expired/unavailable device
counts, attempts, and `provider_accepted_at`. Provider/device failures also
write `notification_device_failure` WARNING records. Render captures these
console logs; filter by logger name or search for `notification_dispatch`.
Provider acceptance confirms that the push service accepted the request, not
that the operating system displayed it.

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
