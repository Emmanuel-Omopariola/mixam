# Local setup

## Prerequisites

- Windows PowerShell, Python 3.11+, Node.js, and npm.
- Kaggle account with access to the private notebook `emmaculatex/mixam-gpu-diagnostic`.
- The project's ignored root `.env` containing the raw `KAGGLE_API_TOKEN` value.

The official Kaggle CLI accepts `KAGGLE_API_TOKEN` directly; it is not a legacy username/key JSON pair. Check the configured CLI/account without starting a GPU job:

```powershell
.\.venv\Scripts\python.exe scripts\kaggle.py auth-check
```

## Install and run the app

From the repository root:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt
npm.cmd --prefix frontend install
npm.cmd --prefix frontend run build
.\.venv\Scripts\python.exe -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000
```

Open `http://127.0.0.1:8000`. The local mode stores project/job metadata and generated WAVs in ignored `backend/data/`, has no sign-in, and is intended for one local user only. Do not bind this mode to a public interface.

For frontend iteration, keep the backend running and start `npm.cmd --prefix frontend run dev`; Vite proxies `/api` requests to the local API.

## Optional Supabase

1. Confirm the existing migrations `202606120001_mixam_core.sql`, `202606120002_mixam_profiles_scripts.sql`, and `202606120003_mixam_workspaces.sql` are already applied; do not reapply migrations that have run.
2. The current app uses backend-managed workspace access codes rather than Supabase email/password sign-in.
3. Set all of these in the ignored root `.env`:

   ```dotenv
   SUPABASE_URL=https://your-project.supabase.co
   SUPABASE_ANON_KEY=your-public-anon-key
   SUPABASE_SERVICE_ROLE_KEY=your-server-only-service-role-key
   ```

4. Restart the backend. The service-role key is backend-only; do not put it into frontend environment files.

The Kaggle recovery change adds `supabase/migrations/202612280001_mixam_kaggle_recovery.sql`.
Review this additive migration before applying it in Supabase. It is not applied automatically by this change.

The 12,000-character limit update is in `supabase/migrations/202612280002_mixam_long_narration.sql`.
Review and apply it manually after the existing migrations; it is not applied automatically.

When Supabase is fully configured, the UI requires sign-in and uses private `voice-references` and `generated-audio` buckets. Supabase is not live or verified until a real project, migration, and credentials are provided.

## Generation behavior

- The browser converts microphone recordings to mono 24 kHz PCM WAV; uploaded samples must be PCM WAV between 2 and 30 seconds (up to 40 MiB).
- Enter an accurate reference transcript and a narration script of up to 12,000 characters. The notebook splits it at sentence ends, keeps the model loaded once, and reuses the same voice reference for every part.
- Read and accept the explicit Kaggle consent. The original voice sample is sent to Kaggle in a temporary private dataset.
- Manual Run All is the default: Mixam pushes the notebook with `--no-run`, then gives you an **Open Kaggle** link. On Kaggle, choose **Run All**; return to Mixam and tap **I started Run All** so the job displays as running. Mixam never asks for or receives your Kaggle password.
- With Supabase enabled, the private dataset's job manifest includes a two-hour signed upload capability for this job's WAV. The notebook does not receive the service-role key and does not log the signed URL. If upload fails or the capability expires, use **Upload this job's WAV** on that job card. Ten minutes of mono 24 kHz PCM16 WAV is about 28.8 MB and fits the configured 52,428,800-byte (50 MiB) global per-file limit; the `generated-audio` bucket has no lower cap. The project's total storage quota and current usage could not be read from the Management API.
- Canceling in Kaggle does not fail the Mixam job or remove its dataset. After Kaggle visibly confirms it stopped, use **Kaggle stopped — keep job** to return the same job to queued; this does not free the one-job lease. Mixam removes the dataset only after the WAV and metadata have been saved successfully.
- The notebook preflights disk/GPU memory, installs pinned `qwen-tts==0.1.1`, downloads the pinned 0.6B Base model, and generates only on `cuda:0`. It records environment/model/generation metrics and writes a job-ID-specific WAV.
- The backend records the exact Kaggle version and private dataset per job, then polls and retrieves outputs from that version only. It verifies the job ID before saving audio and resumes an already-submitted run after backend restart without pushing again.
- Only one job may hold the shared Kaggle worker lease. The app can mark a stale run failed only after Kaggle reports that exact version as terminal. The official CLI has no cancel command, so queued/running executions remain reserved until they stop; do not clear the lease manually while Kaggle may still execute.
- Kaggle is not a persistent worker. The initial local backend's in-process jobs are not durable across a server restart; use a durable queue and persistent worker before multi-user production.

## Validation

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s backend\tests -v
npm.cmd --prefix frontend run build
```

No actual cloned-voice output is established by these checks; confirm a real, non-empty WAV from a Kaggle run before calling the voice model working.
