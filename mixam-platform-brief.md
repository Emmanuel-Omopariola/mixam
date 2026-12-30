# Mixam platform brief

Do one phase at a time. For each: read the code, show me a short plan, wait for approval, build, test, report what you could not verify.

## Phase 1: accounts and each user's own Kaggle

First tell me how sign-in works now, how Kaggle credentials are loaded, how jobs run and how results are collected. Back up data before any change.

- **Sign up:** unique name plus a code of at least 8 characters. Hash codes (argon2 or bcrypt), rate-limit sign-in, use httpOnly secure session cookies.
- **Connect Kaggle:** the user pastes an API token (`KGAT_...`, used as `KAGGLE_API_TOKEN`; upgrade the Kaggle package if needed). Test it and show the username.
- **Protect tokens:** encrypt at rest with a server key from the environment. Never log, display or send them back to the browser. Add "Remove token" and "Delete account".
- **Owner:** my existing account, voices and settings stay mine and keep working with the current server credentials. Those credentials must **never** be used for anyone else. No token means no run, with a link to the guide.
- **Isolation:** every voice, script, job, file, dataset and notebook belongs to one user. Check ownership on every endpoint. Keep datasets and notebooks private.
- **Per-job credentials:** pass the user's token only to that job's own client or process. Never set it as a global environment variable.
- **Batch jobs only:** no tunnels, public endpoints or keep-alive sessions. The notebook stops when the job ends.
- **Consent:** a required "I have permission to use this voice" checkbox.
- **Test:** two new accounts cannot see or use each other's data, or mine.

## Phase 2: guide page and README

- Build `/guide` from `mixam-guide.md`: numbered steps, a contents list, copy buttons for links and space for screenshots. Link it from the landing menu, the sign-up screen and the studio.
- Check every step against the real app and Kaggle flow, especially step 8. Tell me where they differ and correct the guide.
- Write `README.md` for running locally: what Mixam is, requirements, environment variable names with an `.env.example`, install and run commands tested from a clean clone, troubleshooting and security notes.
- Check the repository and git history for committed tokens or keys.
- Tell me the voice model used in the notebook and what its licence allows.
- Others need a hosted version with HTTPS. Suggest where to host it. Do not deploy without my approval.

## Phase 3: studio tools (no paid API)

In the browser:
1. **Sample fixer:** accept MP3 or M4A, trim, convert to PCM WAV, warn about length, clipping and noise.
2. **Pronunciation list:** replace chosen words before generating.
3. **History:** past narrations with replay, download and reuse of the script.
4. **Music mixer:** add the user's own background track, lowered under speech.

With changes to the notebook:

5. **Story editor:** line by line, a saved voice per line, pauses between lines.
6. **Captions:** export SRT and VTT from each line's duration (needs 5).
7. **Auto transcript:** Whisper (open model, no key) fills the sample transcript for the user to correct.
