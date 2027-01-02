# Mixam

Mixam is a voice-cloning narration app. Record or upload a short voice sample,
provide its exact transcript, write a narration script, and generate audio with
Qwen3-TTS on Kaggle. Mixam prepares the job; you start GPU inference yourself
with Kaggle's **Run All** button.

Only clone a voice you have permission to use.

## What it does

- Records a voice sample in the browser or accepts an uploaded PCM WAV.
- Accepts uploaded voice recordings up to 40 MiB; samples must be 2–30 seconds.
- Saves the sample with its exact transcript and lets you write narration
  scripts up to 12,000 characters.
- Requires consent before sending a voice sample, transcript, and script for
  Kaggle processing.
- Stages a private, per-job Kaggle dataset and notebook, then opens the
  notebook without starting it.
- Tracks the manual handoff and retrieves the resulting WAV; the browser can
  also export that audio as MP3.
- Uses Supabase for workspace accounts, sessions, job metadata, and private
  voice/audio storage when configured.

## Requirements

- Python 3.11 or newer
- Node.js 18 or newer and npm
- Supabase project for workspace sign-in and the complete Studio workflow
- Kaggle account with access to the configured Mixam notebook for generation
- Kaggle GPU access compatible with the notebook's Tesla T4 (`cuda:0`) checks

No local GPU is needed for development. Inference currently runs in Kaggle.

## Install and run locally

From the repository root, create a virtual environment and install the Python
and frontend dependencies:

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt
npm.cmd --prefix frontend ci
```

Configure local environment variables in the ignored root `.env` file when
needed. See [Environment variables](#environment-variables); never commit that
file or put backend secrets in frontend configuration.

Run the API and frontend in separate terminals:

```powershell
.\.venv\Scripts\python.exe -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8001
```

```powershell
npm.cmd --prefix frontend run dev -- --host 127.0.0.1
```

Open the Vite URL printed in the terminal (normally `http://127.0.0.1:5173`).
Vite proxies `/api` requests to the local API on port 8001.

Without Supabase, the backend uses a local SQLite store for development, but
workspace registration, sign-in, and protected Studio operations are
unavailable. The local store and in-process job handling are for single-user
development only; do not expose this mode to a network.

## Supabase setup

Create a Supabase project, then review and apply **all eight** SQL migrations
in this order before enabling the Supabase-backed app:

1. [`202606120001_mixam_core.sql`](supabase/migrations/202606120001_mixam_core.sql)
2. [`202606120002_mixam_profiles_scripts.sql`](supabase/migrations/202606120002_mixam_profiles_scripts.sql)
3. [`202606120003_mixam_workspaces.sql`](supabase/migrations/202606120003_mixam_workspaces.sql)
4. [`202612280001_mixam_kaggle_recovery.sql`](supabase/migrations/202612280001_mixam_kaggle_recovery.sql)
5. [`202612280002_mixam_long_narration.sql`](supabase/migrations/202612280002_mixam_long_narration.sql)
6. [`202612300001_phase1_accounts_kaggle.sql`](supabase/migrations/202612300001_phase1_accounts_kaggle.sql)
7. [`202612300002_owner_access_admin.sql`](supabase/migrations/202612300002_owner_access_admin.sql)
8. [`202612300003_backend_only_privacy.sql`](supabase/migrations/202612300003_backend_only_privacy.sql)

The backend manages workspace names, access codes, and sessions; this is not a
Supabase email/password sign-in flow. Access codes are stored as Argon2id
hashes. The Supabase secret/service-role credential must stay on the backend.
Voice references and generated audio use private storage buckets.

## Environment variables

Set values locally in the ignored root `.env` file, or in the relevant server
environment. This guide lists **names only**:

| Variable name(s) | Use |
| --- | --- |
| `SUPABASE_URL` | Enables the Supabase backend when used with one key from each pair below. |
| `SUPABASE_PUBLISHABLE_KEY` or `SUPABASE_ANON_KEY` | Supabase client key; use one. |
| `SUPABASE_SECRET_KEY` or `SUPABASE_SERVICE_ROLE_KEY` | Backend-only Supabase key; use one and keep it private. |
| `KAGGLE_API_TOKEN` | Optional server-managed Kaggle account. A workspace can instead connect its own Kaggle token in Studio. |
| `MIXAM_TOKEN_ENCRYPTION_KEY` | Encrypts stored workspace Kaggle tokens. |
| `MIXAM_OWNER_LINK_KEY` | Enables the owner-link sign-in flow when an owner account is configured. |
| `MIXAM_CORS_ORIGINS` | Comma-separated browser origins allowed by the API. |
| `MIXAM_PUBLIC_API_ORIGIN` | Public HTTPS origin serving the API, used by Kaggle to request a fresh job-scoped audio upload URL; defaults to `https://mixam.us.ci`. |
| `MIXAM_DATA_DIR` | Optional local data directory override. |
| `MIXAM_STUCK_JOB_SECONDS` | Stale-job timing threshold. |
| `MIXAM_API_ORIGIN` | Frontend Pages Function proxy target; not needed for local Vite development. |

Supabase is enabled only when `SUPABASE_URL`, one of the publishable/anon key
names, and one of the secret/service-role key names are configured. Do not put
the secret/service-role key, Kaggle token, encryption key, or owner-link key in
frontend variables or source control.

For the Cloudflare deployment, set `MIXAM_API_ORIGIN` in the Pages project's
production Variables and Secrets to the HTTPS origin of the `mixam-backend`
Worker. Set `SUPABASE_URL`, `SUPABASE_PUBLISHABLE_KEY`, `SUPABASE_SECRET_KEY`,
`KAGGLE_API_TOKEN`, and `MIXAM_TOKEN_ENCRYPTION_KEY` as backend Worker secrets;
the encryption key must match the value used by the currently deployed backend.
Set `MIXAM_PUBLIC_API_ORIGIN=https://mixam.us.ci` and
`MIXAM_CORS_ORIGINS=https://mixam.us.ci,https://mixam.pages.dev` as backend
Worker variables. The Worker forwards these runtime values into its container.
Session cookies are marked `Secure`, `HttpOnly`, and `SameSite=Strict` when
requests arrive over HTTPS; no separate cookie setting is needed.

## Manual Kaggle generation

1. Sign in to a Supabase-backed Mixam workspace and connect a Kaggle account in
   Studio, or configure the server-managed `KAGGLE_API_TOKEN`.
2. Record or upload a 2–30 second PCM WAV and enter the exact words spoken.
   Write a script of up to 12,000 characters and accept the voice-processing
   consent.
3. Mixam creates a private per-job Kaggle dataset and pushes the notebook with
   `kernels push --no-run`. It does **not** start GPU inference automatically.
4. Open the supplied Kaggle link and press **Run All**. Return to Mixam and
   mark that you started the run.
5. The notebook recursively finds the single job manifest under
   `/kaggle/input`, generates the WAV, then asks Mixam for a fresh
   job-scoped upload URL (with the manifest's signed upload URL as a fallback)
   and retries a failed upload. When it finishes, Mixam
   validates and saves the job's WAV. If automatic upload still fails, use the
   job's WAV upload control.

If Kaggle reports that the job input is missing after a run has stopped, use
**Repair Kaggle input** on that queued job. Mixam verifies the previous
notebook version is terminal, then republishes the same job notebook with its
existing private dataset; it does not create another job or start the GPU.
After repair, restart the Kaggle notebook session so the dataset is mounted,
then press **Run All**.

The notebook installs pinned `qwen-tts` dependencies at run time, loads the
pinned Qwen3-TTS 0.6B Base model, and targets one Tesla T4 at `cuda:0`. Mixam
keeps a single shared Kaggle job lease so concurrent jobs cannot overwrite the
notebook's active job. Kaggle execution is user-started and is not an
always-on worker.

## Running on your own GPU

Local GPU voice generation is **not implemented**. The GPU diagnostic script
only checks hardware; it does not load the model or generate audio. Supporting
local inference would require a local generation provider, model/runtime
dependency and weight management, GPU selection and memory checks, input and
output handling, persistence, and tests for the local provider. Until that is
built, use the manual Kaggle flow.

## Architecture

```mermaid
flowchart LR
    Browser[React and Vite frontend]
    API[FastAPI backend]
    DB[Supabase database and private storage]
    CLI[Official Kaggle CLI]
    Notebook[Qwen3-TTS notebook on Kaggle GPU]

    Browser -->|workspace access and consented job| API
    API <--> DB
    API -->|private dataset and push --no-run| CLI
    CLI --> Notebook
    User[User presses Run All] --> Notebook
    Notebook -->|job-scoped WAV upload| DB
    DB -->|validated output| API
    API -->|audio for preview and download| Browser
```

## Checks

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s backend\tests -v
npm.cmd --prefix frontend run build
```

These checks do not prove a Kaggle voice-generation run succeeded. Confirm a
completed run and a non-empty retrieved WAV before treating inference as
validated.

## Project layout

- `frontend/` — React/Vite landing page and Studio interface.
- `backend/` — FastAPI API, local development store, Supabase integration, and
  Kaggle job orchestration.
- `gpu-worker/kaggle/` — Kaggle notebook and kernel metadata.
- `scripts/` — Kaggle CLI helper.
- `supabase/migrations/` — database, account, job, and storage schema.
- `docs/` — architecture and setup notes.
