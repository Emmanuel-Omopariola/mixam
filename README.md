# Mixam

Mixam is a mobile-first voice narration studio. It accepts a voice recording and its transcript, generates a short cloned-voice narration with Qwen3-TTS 0.6B Base on a Kaggle Tesla T4, and provides playback plus WAV/MP3 downloads.

## Start locally (Windows PowerShell)

From the project root, install dependencies:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt
npm.cmd --prefix frontend install
```

Start the API and frontend in separate terminals:

```powershell
.\.venv\Scripts\python.exe -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8001
```

```powershell
npm.cmd --prefix frontend run dev -- --host 127.0.0.1 --port 8000
```

Open `http://localhost:8000`. The browser uses the frontend server, which proxies `/api` to the backend on port 8001. The in-app [Kaggle setup guide](http://localhost:8000/guide) explains account setup and the manual Run All flow. Local mode uses SQLite and has no sign-in; configure Supabase for separate user workspaces. Do not expose an unauthenticated local-mode server to a network.

For a production frontend deployment, configure the host to serve the SPA entry point for `/guide`, `/login`, `/studio`, and `/owner/*`, and proxy `/api/*` to the FastAPI service on the same site. Keep the frontend and API on one origin so the HttpOnly session cookie works as intended. Deploy only after applying and verifying the reviewed Supabase migrations.

## Kaggle generation

The ignored root `.env` must contain the raw `KAGGLE_API_TOKEN` environment token. The token stays on the backend and is never sent to the browser. Check access without starting a GPU job:

```powershell
.\.venv\Scripts\python.exe scripts\kaggle.py auth-check
```

The Kaggle kernel `emmaculatex/mixam-gpu-diagnostic` is configured for a Tesla T4 and uses only `cuda:0`. Manual Run All mode is the default: the backend stages a private per-job dataset, pushes the notebook without running it, and provides an external Kaggle link. Start the run yourself with **Run All**; Mixam does not start GPU work automatically. In Supabase mode, the notebook receives a two-hour signed upload capability scoped to that job's WAV; the app confirms the object and job ID before marking it Done and deleting the dataset. If the notebook cannot upload, use the per-job WAV upload in Mixam.

In the studio, record or upload a 2–30 second PCM WAV, enter its exact transcript, write up to 12,000 characters of narration, and explicitly consent to the temporary Kaggle processing. The notebook installs pinned `qwen-tts==0.1.1`, downloads the pinned `Qwen/Qwen3-TTS-12Hz-0.6B-Base` weights once in Kaggle, then splits narration at sentence ends and generates each part with the same voice reference. It saves each finished part, joins them into one WAV, and writes inference metrics and logs. Ten minutes of mono 24 kHz PCM16 WAV is about 28.8 MB; the configured global per-file limit is 52,428,800 bytes (50 MiB), and the `generated-audio` bucket has no lower cap. The project's total storage quota and current usage could not be read from the Management API. Canceling a Kaggle run does not fail the Mixam job or remove its dataset; after Kaggle visibly confirms it stopped, return that same job to queued or use its website WAV upload. Use the Studio dashboard's readiness checks and job filters to manage your own manual handoffs.

## Supabase (optional)

Apply the existing migrations in order, including `supabase/migrations/202612280001_mixam_kaggle_recovery.sql`, before enabling the live Supabase integration. Review migrations in Supabase before applying them. Add `SUPABASE_URL`, `SUPABASE_ANON_KEY`, and `SUPABASE_SERVICE_ROLE_KEY` to the root `.env`; the service-role key is backend-only. When configured, the UI uses workspace access codes, and project/job metadata plus voice and generated audio use private Supabase storage. Without these settings, Mixam operates in local development mode; the signed Kaggle upload path is available only with Supabase.

The long-narration database update is in `supabase/migrations/202612280002_mixam_long_narration.sql`. Review and apply it manually after the existing migrations; it is not applied automatically.

## Checks

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s backend\tests -v
npm.cmd --prefix frontend run build
```

## Project layout

- `frontend/` — responsive recording, script, output playback, WAV and MP3 export.
- `backend/` — API, local development persistence, optional Supabase gateway, and Kaggle job provider.
- `gpu-worker/kaggle/` — Qwen3-TTS notebook and private kernel configuration.
- `scripts/` — official Kaggle CLI helper.
- `supabase/migrations/` — private database/storage schema and row-level security.
- `docs/` — setup and provider architecture.

No voice-cloning generation has been confirmed unless an actual non-empty WAV is retrieved from a Kaggle run. Kaggle notebook generation requires a consented personal voice sample and transcript.
