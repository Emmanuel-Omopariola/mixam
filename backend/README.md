# Backend

FastAPI application entry point: `backend.app.main:app`.

- Local development uses SQLite under ignored `backend/data/`, without authentication.
- When all three Supabase environment variables are configured, API requests require a valid Supabase bearer token; project/job rows and private audio use Supabase.
- Kaggle generation is an on-demand background job through the official Kaggle CLI. It is serialized to avoid concurrent updates to the shared Kaggle kernel.
- Temporary WAV input is staged privately and removed from local app storage after processing. Kaggle is not a persistent worker service.

Install from the repository root with `.\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt`, then run `.\.venv\Scripts\python.exe -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8001`.

Apply the SQL migration in `supabase/migrations/` before enabling Supabase. Keep the service-role key in the backend environment only.
