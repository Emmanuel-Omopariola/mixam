# Frontend

Vite-powered mobile-first Mixam studio. Run `npm.cmd --prefix frontend install` and `npm.cmd --prefix frontend run build` from the repository root. The FastAPI app serves the resulting `frontend/dist/`; Vite development mode proxies `/api` to `127.0.0.1:8000`.

The UI supports microphone recording (converted to mono 24 kHz PCM WAV), WAV upload/playback, transcript and script entry, explicit Kaggle consent, real API job polling, generated-audio playback, WAV download, and browser-side MP3 encoding. The Supabase anon key may be returned as public config; Kaggle and Supabase service-role credentials must never enter frontend files.
