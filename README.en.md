<p align="right"><a href="README.md">Русский</a> · <strong>English</strong></p>

<p align="center">
  <img src="frontend/public/favicon.svg" width="72" height="72" alt="Allure Hub">
</p>

<h1 align="center">Allure Hub</h1>

<p align="center">
  <strong>Self-hosted history for your automated test Allure reports</strong>
</p>

<p align="center">FastAPI · React · SQLite · Docker</p>

Allure Hub stores every test run and provides a permanent link to its report. You no longer have to choose between the convenience of Allure and run history in CI: results from different branches and pipelines are gathered in one place and remain available after the job finishes.

## Why use it

GitLab Pages and regular CI artifacts are not designed for long-term history: a new run overwrites the previous one, links are tied to individual jobs, and comparing runs across branches is inconvenient.

Allure Hub solves this without an external SaaS or complex infrastructure:

- **every run is stored separately** — reports never overwrite each other;
- **the entire history on one screen** — project and branch filters, sorting, and statistics;
- **permanent links** — open a report directly or come back to it later;
- **your data stays with you** — run the service in your own infrastructure with Docker;
- **set up in minutes** — a ready-made GitLab CI template and a separate token for each project.

## Features

- Upload ready-made reports in ZIP, TAR, and TAR.GZ archives up to 2 GiB.
- Automatically extract `allure-report` from a larger GitLab artifact ZIP.
- Preserve Allure attachments, including screenshots, videos, Playwright traces, and plugin data.
- Flexible retention periods and report count limits, globally or per project.
- Automatically archive old reports to TAR.GZ and restore them with a button or by opening their links.
- WebSocket notifications when a restored report is ready.
- Russian and English interface with automatic browser language detection and a manual language switch.
- Light and dark themes, with a back link from Allure to the shared history.
- Safe extraction with checks for size, file count, path traversal, links, and special files.
- Separate Docker volumes for the SQLite database and report files.

## Quick start

Docker and Docker Compose are required.

### 1. Prepare the configuration

```bash
cp .env.example .env
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

Use the generated string as `ALLURE_HUB_ADMIN_TOKEN` in `.env`. This token is only for administration; do not add it to the repository or your automated test CI.

### 2. Start the service

```bash
docker compose up -d --build
```

Open [http://localhost:8080](http://localhost:8080). API documentation is available at `/api/docs`.

### 3. Create a project

Click **Administration**, enter the administrator token, and create a project. Save the displayed project token: it can only upload reports and does not grant Hub management permissions.

History and reports are publicly viewable. If they contain sensitive data, restrict access to the entire service through a VPN or reverse proxy.

## GitLab CI integration

Add the project token under **Settings → CI/CD → Variables** as a masked variable named `ALLURE_HUB_TOKEN`, then include the ready-made template:

```yaml
include:
  - remote: "https://raw.githubusercontent.com/TheGreatPepix/Allure-Hub/main/ci/allure-hub.yml"

allure_hub_upload:
  extends: .allure_hub_upload
  stage: deploy
  needs: [allure_report]
  variables:
    ALLURE_HUB_URL: "https://allure.example.com"
    ALLURE_HUB_PROJECT: "my-autotests"
    ALLURE_HUB_ARTIFACT_JOB: "allure_report"
```

Replace `allure_report` with the name of the job that publishes the Allure report to artifacts, and `my-autotests` with your Hub project slug. The `stage` and `needs` names must match your pipeline.

The template uses the built-in `CI_JOB_TOKEN`: it finds the report generation job in the current pipeline, downloads its artifact ZIP, and uploads the archive to Hub. No GitLab PAT or manual repackaging is required. Instead of `include:remote`, you can copy [`ci/allure-hub.yml`](ci/allure-hub.yml) into your automated test repository.

After upload, the API returns report metadata and an absolute `url` to the stored report.

### Uploading without the template

Any CI system or script capable of sending multipart requests will work:

```bash
curl --fail --show-error --retry 3 \
  -H "Authorization: Bearer $ALLURE_HUB_TOKEN" \
  -F "file=@allure-report.zip" \
  -F "branch=$CI_COMMIT_REF_NAME" \
  -F "commit_sha=$CI_COMMIT_SHA" \
  -F "pipeline_id=$CI_PIPELINE_ID" \
  -F "pipeline_url=$CI_PIPELINE_URL" \
  "$ALLURE_HUB_URL/api/v1/projects/$ALLURE_HUB_PROJECT/reports"
```

## Storage and archiving

Fresh reports are stored extracted and open immediately. After a configurable period without views, Hub packs a report into TAR.GZ and removes the extracted directory. The interface shows the actual disk usage.

Restore an archived report with the **Restore** button or simply by opening its link. Repeated requests do not start parallel extraction jobs, and Hub notifies you in the interface when the report is ready. Viewing a report resets its full archiving period.

Data is split between two volumes:

- `allure-db` — the SQLite database at `/data/db/allure-hub.db`;
- `allure-reports` — reports and archives at `/data/reports`.

For a consistent backup, stop the containers and copy both volumes. The original uploaded archive is deleted after extraction, so it does not consume space twice.

### Storage settings

An administrator can change these parameters on the **Settings** page without restarting:

| Setting | Default | Behavior |
|---|---:|---|
| Retention period | 30 days | Applies to new reports; `0` means forever |
| Archive after | 7 days | From creation or the last view; `0` disables archiving |
| Reports per project | 100 | Oldest reports are deleted first; `0` means unlimited |
| Compressed upload archive | 2 GiB | Maximum multipart file size |
| Extracted report | 4 GiB | Limit applied before file selection |
| Files per report | 20000 | Protection against excessively large archives |
| Cleanup interval | 3600 seconds | A new value applies after the current cycle |

Project-specific retention periods and limits override global values. Background cleanup also removes expired reports, old temporary files, and storage objects missing from the database.

## HTTPS

Place the certificate and private key in the `nginx` directory:

```text
nginx/
├── nginx.crt
└── nginx.key
```

If you have intermediate certificates, append their chain to `nginx.crt` after the server certificate. Both files are excluded from Git.

```bash
docker compose up -d --build web
```

By default, HTTPS is available on port `443`, while HTTP remains available on `8080`. You can change the ports with `ALLURE_HUB_PORT` and `ALLURE_HUB_TLS_PORT`. For an external address, set:

```dotenv
ALLURE_HUB_PUBLIC_URL=https://allure.example.com
```

## Configuration

| Variable | Default | Description |
|---|---:|---|
| `ALLURE_HUB_ADMIN_TOKEN` | — | Token for managing projects, settings, and reports |
| `ALLURE_HUB_PUBLIC_URL` | `http://localhost:8080` | External address used in upload response links |
| `ALLURE_HUB_FILE_WORKERS` | `2` | Number of threads for file operations |
| `ALLURE_HUB_FILE_QUEUE_SIZE` | `8` | Maximum operations waiting for a free thread |
| `ALLURE_HUB_TEMP_MAX_AGE_SECONDS` | `86400` | Age of inactive temporary files eligible for cleanup |
| `ALLURE_HUB_PORT` | `8080` | Published HTTP port |
| `ALLURE_HUB_TLS_PORT` | `443` | Published HTTPS port |

## API

Public GET requests do not require authentication. Administrative operations and uploads use this header:

```text
Authorization: Bearer <token>
```

A project-specific token is recommended for uploads; use the administrator token for management. Project tokens are stored in the database only as SHA-256 hashes.

Main routes:

- `POST /api/v1/projects` — create a project and get a token;
- `POST /api/v1/projects/{slug}/token` — regenerate a token;
- `PATCH /api/v1/projects/{slug}` — change storage settings;
- `POST /api/v1/projects/{slug}/reports` — upload a report;
- `GET /api/v1/reports` — get history with filters and sorting;
- `POST /api/v1/reports/{id}/archive` — archive a report;
- `POST /api/v1/reports/{id}/restore` — restore an archived report;
- `DELETE /api/v1/reports/{id}` — delete a report;
- `GET /r/{id}/` — open an Allure report;
- `WS /ws` — receive report status events.

The full interactive schema is available at `/api/docs` after startup.

## Local development

Backend (Python 3.12+):

```bash
python -m venv .venv
. .venv/bin/activate  # Windows: .venv/Scripts/activate
pip install -e "backend[test]"
cd backend
uvicorn app.main:app --reload
```

Frontend (Node.js 22+):

```bash
cd frontend
npm ci
npm run dev
```

Vite runs at `http://localhost:5173` and proxies `/api`, `/r`, and `/ws` to the backend at `localhost:8000`. The local backend uses the `dev-admin-token` token; do not use it when deploying with Compose.

Checks:

```bash
ruff check backend/app backend/tests
(cd backend && python -m pytest)
npm --prefix frontend run build
```

## License

MIT — see [`LICENSE`](LICENSE).
