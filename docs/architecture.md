# Mixam architecture

## Current request flow

```text
Browser (Vite-built mobile-first studio)
   | bearer token when Supabase is enabled; explicit voice-use consent
   v
FastAPI backend
   | local mode: SQLite                 | configured mode: Supabase auth,
   | single-user development only       | Postgres metadata + private Storage
   |
   | KaggleJobProvider job contract + database-backed single-job lease
   v
Manual: official Kaggle CLI push --no-run → private job dataset
   → user opens Kaggle and clicks Run All → job-scoped signed WAV upload
   → backend validates object/job path → Done → dataset deleted

Automatic: official Kaggle CLI push/run → exact-version status and output retrieval
```

## Backend and persistence

- `backend/app/main.py` exposes project, job, audio, and log endpoints.
- Local mode is explicitly labeled, uses ignored `backend/data/`, and must stay bound to loopback. Its in-process background task is not a durable production queue.
- With `SUPABASE_URL`, `SUPABASE_ANON_KEY`, and `SUPABASE_SERVICE_ROLE_KEY` all configured, the backend validates bearer tokens with Supabase Auth and persists projects, consented voice samples, generation jobs, and output metadata. The service-role credential remains backend-only.
- `supabase/migrations/` defines user-owned tables, private voice-reference/generated-audio buckets, and row-level security. Apply the migration before enabling the live Supabase integration.
- Authenticated audio is delivered through a short-lived signed Supabase Storage URL. Local-mode audio is served from the per-job output file.
- Manual mode is the default. Its Kaggle dataset contains only a two-hour Supabase signed upload capability for that job's `generated.wav`; the notebook has no service-role key. The browser opens Kaggle in a separate tab and never handles Kaggle credentials.
- The job's status remains queued until the user marks Run All started, then running until a valid WAV appears in the exact job object path. The backend writes the generated-audio row and completed job before deleting that job's Kaggle dataset. A workspace-scoped WAV upload endpoint is the recovery path. The user can return a visibly stopped run to queued without failing the job, deleting its dataset, or releasing the one-job lease.

## GPU provider boundary

- The backend passes a normalized job (job ID, language, transcript, script, and WAV path) into `KaggleJobProvider`; a later provider can implement the same boundary without changing the browser workflow.
- Automatic mode creates a private Kaggle dataset with `reference.wav` and `mixam-job.json`, copies the notebook and Kaggle metadata to a temporary directory, attaches the dataset, and starts an explicit kernel run with the official CLI. The returned Kaggle version and input dataset ID are persisted on the job.
- Manual mode creates the private dataset as `mixam-job-<id>` and the notebook as `mixam-notebook-<id>`, then pushes it with `kernels push --no-run`; it never calls the Kaggle run command. The distinct slugs avoid Kaggle resource conflicts. Readiness is based on the successful push response and the saved job manifest, without pulling the private notebook back through Kaggle's `GetKernel` endpoint. One lease prevents a second job from changing the shared notebook while the manual job is active. Canceling on Kaggle does not change the Mixam job or delete its dataset.
- The backend checks status and downloads output using the exact saved kernel version. It accepts audio only when the WAV filename and metrics `job_id` match the app job. A database lease prevents another job from pushing to the shared kernel while one run is unresolved.
- On backend restart, a job with an exact saved Kaggle version resumes status checks and output retrieval without another push. A submission interrupted before its version is recorded is left reserved rather than resubmitted.
- Jobs show Kaggle's queued/running/retrieving/terminal states. A stale job can be marked failed only after Kaggle confirms its exact version is terminal. The installed official CLI has no cancel command; a run Kaggle still reports queued or running cannot be safely released from the app.
- Kaggle is an on-demand notebook runner, not a durable/always-on inference service. Local FastAPI background tasks are only suitable for the initial single-process test setup; production needs a durable queue and an independently hosted worker.
- The kernel uses the pinned `Qwen/Qwen3-TTS-12Hz-0.6B-Base` model on one Tesla T4 (`cuda:0`). A second visible T4 is not assumed to accelerate the same inference.
- Automatic mode downloads output WAV, metrics, and logs; both modes delete their temporary dataset only after the WAV, generated-audio metadata, and completed job are safely stored. Failed or not-yet-uploaded jobs retain their private dataset and the shared notebook lease.

## Voice and credential boundaries

- Browser consent is required before any reference voice, transcript, or target script is sent to Kaggle.
- In Supabase mode, the reference sample is stored in a private bucket; in local mode, the temporary local copy is removed after the Kaggle job returns.
- Kaggle API tokens and Supabase service-role keys are loaded only by backend/local helper code. `.env` is ignored. No credentials are embedded in the notebook, built frontend, or Kaggle metadata.
- MP3 is encoded in the browser from the generated WAV; the backend stores the original WAV and its metrics.
