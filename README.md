# Autumn

Autumn is a time and project tracker for the browser. Start a timer, write what you did, and see where your hours go across projects, weeks and goals.

It is the web companion to the [Autumn CLI](https://github.com/Fingolfin7/Autumn) and reads and writes the same JSON exports. The server is Django and the interface is a React app that keeps working offline.

![Home with timers, project health and commitments](docs/screenshots/home.png)

### What it does

**Track time.** Start, stop and restart timers, with notes typed while you work and optional auto-stop deadlines. Log a forgotten session from a gap on Home, or split a finished session at a chosen time and move either half to another project. Timer starts and stops made offline are sent once Autumn is reachable, and a note or reading the server could not take is kept on the device until you add it to its session or discard it.

**Plan projects.** Group projects by hard **contexts** and soft **tags**, with subprojects for the parts of each. Give a project a due date, a time budget and one tracked number such as pages read or a weight, and log readings as you stop a timer. Project health on Home lists what is overdue, due soon, over budget or falling behind its target.

**Keep commitments.** Set weekly or monthly targets in time or sessions, with banking for weeks that run over.

**Look back.** Search sessions by keyword, or by meaning with your own OpenAI key, and filter by context, tag, date, note and project. Save a set of filters as a named view and open it on Sessions, Charts or Insights. Weekly review shows time per project, progress on tracked numbers against earlier weeks and the week's notes as Markdown. Home shows what you wrote on the same day in earlier years. Seventeen chart types cover pies, heatmaps, treemaps, word clouds, rings of days on a 24-hour clock and more.

**Ask questions.** The optional Insights workspace sends the sessions you select to Gemini, OpenAI or Claude with your own key or ChatGPT login and answers questions about them.

**Own your data.** Merge projects after a preview of what moves and what conflicts. Export and import CLI-compatible JSON, and download an account backup ZIP that can rebuild the account on a new installation.

### Try it

A hosted instance runs at [autumn-lg0b.onrender.com](https://autumn-lg0b.onrender.com/). It may take a moment to wake up. To run Autumn with fictional data of your own, follow [Local Setup](#local-setup) and run `python manage.py seed_demo`, then sign in as `demo` with the password `demo-pass-123`.

### Screenshots

Every screenshot shows the fictional demo account from `seed_demo`.

**Weekly review with tracked numbers**
![Weekly review](docs/screenshots/weekly-review.png)

**Sessions with saved views**
![Sessions](docs/screenshots/sessions.png)

<details>
<summary>More pages</summary>

**Timers**
![Timers](docs/screenshots/timers.png)

**Projects**
![Projects](docs/screenshots/projects.png)

**Merge projects with a preview**
![Merge projects](docs/screenshots/merge.png)

**Contexts**
![Contexts](docs/screenshots/contexts.png)

**Tags**
![Tags](docs/screenshots/tags.png)

**Import**
![Import](docs/screenshots/import.png)

**Export**
![Export](docs/screenshots/export.png)

**Account settings**
![Account settings](docs/screenshots/profile.png)

</details>

<details>
<summary>Charts</summary>

Autumn draws pie, bar, scatter, line, calendar, heatmap, rings, stacked area, projects over time, cumulative, treemap, status, context, session histogram, radar, tag bubble and word cloud charts.

![Pie chart](docs/screenshots/charts-pie.png)
![Heatmap](docs/screenshots/charts-heatmap.png)
![Treemap](docs/screenshots/charts-treemap.png)
![Word cloud](docs/screenshots/charts-wordcloud.png)

</details>

#### Refresh the screenshots

The capture script starts the built app on a throwaway SQLite database in the OS temp folder, seeds the demo account, adds fictional plans, readings, sessions and a running timer, and writes the images to `docs/screenshots/`. It uses a fresh Chromium profile from Playwright.

```bash
cd frontend
npx playwright install chromium   # once
PYTHON=../.venv/Scripts/python.exe npm run screenshots
```

Set `PYTHON` to the interpreter that has the project's requirements. The script stops if Django would use any database other than the throwaway one, so check `.env` for `DATABASE_URL`, `DEBUG`, `USE_S3` and `VITE_DEV_SERVER` if it refuses to start.

---

### Back up your account

**Settings → Data → Backup & restore** downloads a versioned ZIP with a readable manifest. It includes all projects and completed sessions, context and tag metadata, commitment history, reminder schedules, portable preferences and profile images. Select **Include Insights chats** to add conversations, and also select **Include files attached to Insights chats** to carry their files.

Choose the ZIP on the same page to see the destination account, the records it would add and any conflicts. Resolve conflicts in the destination before applying the restore. Complete a running timer before backing it up. Sign-in credentials, AI keys, connected apps and browser notification subscriptions are set up separately on the destination.

Both the web app and the recovery command upgrade older backups in memory during preview and restore. The original ZIP stays unchanged. New backups use version 2. Use an up-to-date installation to restore them. See [account backup compatibility](docs/account-backups.md) for supported versions and migration instructions.

Insights backups preserve questions, replies, system instructions and recorded filters. Autumn uses those filters to select current session records when you continue a chat. If a chat predates saved context selection, select sessions once before continuing it. To measure the duplicated data in recognised older prompts, run `python manage.py compact_insights_prompts --username YOUR_USERNAME`. Add `--apply` to remove the identified copies in the database.

#### Recover after database loss

Keep your ZIP outside the database and deployment. Point a replacement AutumnWeb installation at a fresh database and a writable media store. Use the backup ZIP to recreate your account before starting the web server:

```text
python manage.py migrate
python manage.py restore_account_backup YOUR_USERNAME autumn-backup.zip --create-user you@example.com
python manage.py restore_account_backup YOUR_USERNAME autumn-backup.zip --create-user you@example.com --apply
python manage.py changepassword YOUR_USERNAME
```

The first restore command previews the records. The second creates the account and restores them. If the account already exists, Autumn uses it and checks for conflicts. You can configure the replacement installation with a new Django secret key. Each ZIP covers one account.

---

### Local Setup

Python 3.11 or newer and Node.js 22 (with npm) are required. To run the project locally:

```bash
git clone https://github.com/Fingolfin7/AutumnWeb.git
cd AutumnWeb
python -m venv .venv
source .venv/bin/activate  # PowerShell: .\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

Create a `.env` file in the repository root with local development settings:

```text
SECRET_KEY=<your-own-random-secret>
DEBUG=TRUE
```

Build the React UI, then start Django from the repository root:

```bash
cd frontend
npm ci
npm run build
cd ..
python manage.py migrate
python manage.py seed_demo  # optional: fictional demo account (demo / demo-pass-123)
python manage.py runserver
```

Optional:

```bash
python manage.py createsuperuser  # For admin access
```

Access the app at `http://127.0.0.1:8000/`.

The frontend build writes to `core/static/app/`, which is gitignored. Re-run
`npm run build` in `frontend/` after changing frontend code or pulling frontend
updates. Run `npm ci` first when `frontend/package-lock.json` changes.

For frontend development with hot reload, add
`VITE_DEV_SERVER=http://localhost:5173` to `.env`, run `npm run dev` in
`frontend/` in a separate terminal, and start (or restart) Django with
`python manage.py runserver` from the repository root. Continue opening the app
at `http://127.0.0.1:8000/`. Vite supplies the frontend assets on port 5173.
Remove `VITE_DEV_SERVER` and restart Django to use the built UI again.

### Browser timer reminders

Browser reminders use Web Push and are optional. Configure the deployment with
the VAPID public key, private key, and a `mailto:` subject:

```text
PUSH_VAPID_PUBLIC_KEY=<base64url public key>
PUSH_VAPID_PRIVATE_KEY=<private key secret>
PUSH_VAPID_SUBJECT=mailto:admin@example.com
# Optional comma-separated additions/replacements for browser push providers:
PUSH_ALLOWED_ENDPOINT_SUFFIXES=fcm.googleapis.com,push.services.mozilla.com,notify.windows.com,push.apple.com
# Optional delivery tuning:
PUSH_MAX_ATTEMPTS=5
PUSH_RETRY_BASE_SECONDS=30
```

Generate a keypair with `python -m py_vapid --gen`. The public-key command
prints a labelled line. Store only the value after `Application Server Key =`, as below.

```powershell
$keyLine = python -m py_vapid --applicationServerKey --private-key .\private_key.pem |
    Where-Object { $_ -match '^Application Server Key = ' } |
    Select-Object -First 1
$env:PUSH_VAPID_PUBLIC_KEY = ($keyLine -replace '^Application Server Key =\s*', '').Trim()
$env:PUSH_VAPID_PRIVATE_KEY = (Resolve-Path .\private_key.pem).Path
$env:PUSH_VAPID_SUBJECT = 'mailto:admin@example.com'
```

On PaaS deployments that cannot ship a key file, set `PUSH_VAPID_PRIVATE_KEY` to
a base64url-encoded 32-byte P-256 private scalar. Do not paste raw PEM contents
including the `-----BEGIN PRIVATE KEY-----` and `-----END PRIVATE KEY-----`
lines into the environment variable. Use a mounted PEM file path instead.

Keep the private key on the server. The browser receives only the public key.
Subscription endpoints are restricted to the configured browser push-provider
host suffixes so the dispatcher cannot be aimed at arbitrary HTTPS services.
The timer-page test action queues a fixed notification for the dispatcher and
does not accept a provider endpoint or make a network request.

Delivery needs something to run the dispatch pass. Pick one of the two
supported modes.

**Cron (default).** Run `python manage.py dispatch_timer_reminders --once` from
cron. For local testing, use bounded `--loop --max-seconds 30` mode.

**In-process dispatcher thread (opt-in).** Set `RUN_REMINDER_DISPATCHER=TRUE`
and the web worker starts a daemon thread that sleeps until persisted work is
due. Relevant commits in that worker wake it immediately, and an infrequent
safety rescan discovers writes made outside that process. Gunicorn starts the thread
from `post_worker_init`, after forking, because threads created in its master do
not survive into workers.
This suits local `runserver` and single-service Render deployments where no
cron or worker service is available:

```text
RUN_REMINDER_DISPATCHER=FALSE          # TRUE starts the dispatcher inside the web process
PUSH_DISPATCH_SAFETY_RESCAN_SECONDS=900 # Durable fallback; minimum 300 seconds
```

The thread only starts in a web process, meaning `runserver` (in the autoreload
child, or with `--noreload`), Gunicorn's initialized worker, and uvicorn or daphne.
Management commands such as
`test`, `migrate`, `check`, and `dispatch_timer_reminders` itself never start
it. Both modes take the same best-effort cache lock, so a cron job and the
thread do not run a pass at the same time when they share a cache backend.
The current local-memory cache only coordinates threads in one process, so the
database compare-and-set claims and unique event keys remain the correctness
guards across multiple workers or instances. Each web process receives wakeups
for its own committed writes, while the safety rescan covers external/bulk
writes. The dispatcher closes its thread-local database connection before
sleeping so an idle database sees no fixed-frequency traffic.
On a free-tier service that sleeps when idle, nothing dispatches while the
service is asleep. Reminders are delivered after it wakes.

#### Checking delivery on Render

The dispatcher writes searchable `notification_dispatch` INFO entries to the
`core.services.push` logger. Each entry includes the event ID and type, user
ID and username, scheduled time, terminal or pending status, targeted-device
count, delivered/failed/expired/unavailable counts, attempt count, and the
time the push provider accepted a delivery. Individual provider failures also
write `notification_device_failure` WARNING entries with the subscription ID,
provider status, and attempt number. Endpoints and notification bodies are
intentionally excluded from logs.

In Render Logs, filter by logger `core.services.push` or search for
`notification_dispatch`. `devices_delivered` means the push provider accepted
the request. It does not prove that a particular operating system displayed
the notification. `provider_accepted_at` is the delivery timestamp to use
when checking when a device was reached.

---

### Tech Stack

* **Backend**: Django, Django REST Framework, SQLite locally and PostgreSQL in production
* **Frontend**: React and TypeScript (Vite) in `frontend/` with Chart.js, served in a Django page shell that also hosts the `/api/v2/` API
* **LLM**: Gemini, OpenAI/Codex login, OpenAI API key, and Claude integration paths
* **Import/Export**: JSON-based, compatible with Autumn CLI
* **No analytics or tracking**

---

### API Docs

The REST API lives under `/api/v2/` and its checked-in OpenAPI document is
[`openapi-v2.yaml`](openapi-v2.yaml).
`GET /healthz/` is an unauthenticated root health check for waking or probing a
sleeping deployment.

### Autumn MCP

ChatGPT and Claude share one MCP endpoint in Autumn: `https://autumn-lg0b.onrender.com/mcp`.
Users sign into Autumn, choose one or more accounts they have signed into,
select read-only or read/write access, and can revoke connections from Profile.
There are no preset account credentials. All API tools select accounts per call
and preserve account ownership checks. The local CLI remains available.

See [MCP client setup](docs/mcp-clients.md) and the
[shared tool contract](integrations/mcp/README.md).

---

Built with care. Use it if it is useful to you.

## Session attachments

See [private session images and voice notes](docs/session-media.md) for access controls, local storage, transcription and usage. [Account ZIP backups](docs/account-backups.md) include all saved session originals.
