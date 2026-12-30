from __future__ import annotations

import io
import hashlib
import hmac
import json
import logging
import os
import secrets
import re
import shutil
import sqlite3
import threading
import unicodedata
import uuid
import wave
import httpx
from collections import Counter
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from cryptography.fernet import Fernet, InvalidToken
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from fastapi import (
    BackgroundTasks,
    Cookie,
    Depends,
    FastAPI,
    File,
    Form,
    Header,
    HTTPException,
    Request,
    UploadFile,
)
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, PlainTextResponse, Response, RedirectResponse

from backend.app.kaggle_provider import (
    KaggleJobError,
    KaggleNetworkError,
    KaggleJobProvider,
    kaggle_token_configured,
)
from backend.app.store import LocalStore, LocalWorkerBusyError
from backend.app.supabase import SupabaseGateway

ROOT = Path(__file__).resolve().parents[2]
logger = logging.getLogger("mixam.backend")


def _load_root_env() -> None:
    env_path = ROOT / ".env"
    if not env_path.is_file():
        return
    for line in env_path.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        name, value = line.split("=", 1)
        name = name.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
            value = value[1:-1]
        if name:
            os.environ.setdefault(name, value)


_load_root_env()
DATA_DIR = Path(os.environ.get("MIXAM_DATA_DIR", ROOT / "backend" / "data")).resolve()
STORE = LocalStore(DATA_DIR / "mixam.sqlite3")
SUPABASE = SupabaseGateway()
PROVIDER = KaggleJobProvider()
LEGACY_OWNER_WORKSPACE_ID: str | None = None
KAGGLE_WORKER_LOCK = threading.Lock()
ACTIVE_JOB_STATUSES = {"queued", "preparing", "running", "retrieving"}

app = FastAPI(title="Mixam API", version="0.1.0")
allowed_origins = [
    origin.strip()
    for origin in os.environ.get(
        "MIXAM_CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173"
    ).split(",")
    if origin.strip()
]
app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST"],
    allow_headers=["Authorization", "Content-Type"],
)

MAX_REFERENCE_BYTES = 40 * 1024 * 1024
MAX_REFERENCE_SECONDS = 30
MAX_SCRIPT_CHARACTERS = 12_000
MAX_GENERATED_AUDIO_BYTES = 52_428_800
ACCESS_CODE_ITERATIONS = 350_000
SESSION_LIFETIME = timedelta(days=30)
SESSION_COOKIE = "mixam_session"
VOICE_BUCKET = "voice-references"
ACCOUNT_NAME_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 ._-]{1,31}$")
TOKEN_ENCRYPTION_KEY_ENV = "MIXAM_TOKEN_ENCRYPTION_KEY"
OWNER_LINK_KEY_ENV = "MIXAM_OWNER_LINK_KEY"
PASSWORD_HASHER = PasswordHasher()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _access_code_digest(code: str, salt: bytes) -> str:
    return hashlib.pbkdf2_hmac(
        "sha256", code.encode("utf-8"), salt, ACCESS_CODE_ITERATIONS
    ).hex()


def _hash_session_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _clean_account_name(value: Any) -> str:
    if not isinstance(value, str):
        raise ValueError("Choose a name using 2-32 letters, numbers, spaces, dots, or hyphens.")
    name = unicodedata.normalize("NFKC", value).strip()
    if not ACCOUNT_NAME_PATTERN.fullmatch(name):
        raise ValueError("Choose a name using 2-32 letters, numbers, spaces, dots, or hyphens.")
    return name


def _account_name_hash(name: str) -> str:
    normalized = unicodedata.normalize("NFKC", name).strip().casefold()
    return hashlib.sha256(f"name:{normalized}".encode("utf-8")).hexdigest()


def _ip_rate_limit_hash(scope: str, client_ip: str) -> str:
    value = client_ip if scope == "signin" else f"{scope}:{client_ip}"
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _hash_account_code(code: str) -> str:
    return PASSWORD_HASHER.hash(code)


def _verify_account_code(account: dict[str, Any], submitted: str) -> bool:
    code_hash = account.get("code_hash")
    if not isinstance(code_hash, str) or not code_hash:
        return False
    algorithm = account.get("hash_algorithm")
    if algorithm == "argon2id":
        try:
            return PASSWORD_HASHER.verify(code_hash, submitted)
        except VerifyMismatchError:
            return False
        except (InvalidHashError, VerificationError) as exc:
            raise RuntimeError("The stored account code hash is invalid.") from exc
    if algorithm == "pbkdf2_sha256":
        try:
            salt = bytes.fromhex(account["code_salt"])
        except (KeyError, TypeError, ValueError) as exc:
            raise RuntimeError("The legacy owner account code record is invalid.") from exc
        return hmac.compare_digest(
            _access_code_digest(submitted, salt), code_hash
        )
    raise RuntimeError("The stored account code uses an unsupported hash algorithm.")


def _token_cipher() -> Fernet:
    key = os.environ.get(TOKEN_ENCRYPTION_KEY_ENV, "").strip()
    if not key:
        raise HTTPException(
            status_code=503,
            detail=(
                f"{TOKEN_ENCRYPTION_KEY_ENV} is not set. Add a Fernet key "
                "to the project root .env before connecting a Kaggle token."
            ),
        )
    try:
        return Fernet(key.encode("ascii"))
    except (ValueError, UnicodeEncodeError) as exc:
        raise HTTPException(
            status_code=503,
            detail=(
                f"{TOKEN_ENCRYPTION_KEY_ENV} must contain a valid URL-safe "
                "base64 Fernet key in the project root .env."
            ),
        ) from exc


def _encrypt_kaggle_token(token: str) -> str:
    return _token_cipher().encrypt(token.encode("utf-8")).decode("ascii")


def _decrypt_kaggle_token(encrypted_token: str) -> str:
    try:
        return _token_cipher().decrypt(encrypted_token.encode("ascii")).decode("utf-8")
    except (InvalidToken, UnicodeDecodeError, UnicodeEncodeError) as exc:
        raise RuntimeError("The stored Kaggle credential could not be decrypted.") from exc


def _provider_for_workspace(workspace_id: str) -> KaggleJobProvider | None:
    if not SUPABASE.enabled:
        token = os.environ.get("KAGGLE_API_TOKEN", "").strip()
        if token:
            PROVIDER.token = token
            PROVIDER.username = KaggleJobProvider.verify_token(token)
        if not kaggle_token_configured(PROVIDER.token):
            return None
        return PROVIDER

    account = SUPABASE.get_account_record(workspace_id)
    if not account or account.get("deleted_at"):
        raise RuntimeError("This Mixam account is unavailable.")
    credential = SUPABASE.get_kaggle_credential(workspace_id)
    if credential:
        token = _decrypt_kaggle_token(credential["encrypted_token"])
    elif (
        workspace_id == LEGACY_OWNER_WORKSPACE_ID
        and account.get("is_owner") is True
    ):
        token = os.environ.get("KAGGLE_API_TOKEN", "").strip()
    else:
        return None
    if not kaggle_token_configured(token):
        return None

    username = KaggleJobProvider.verify_token(token)
    stored_username = account.get("kaggle_username")
    if (
        credential
        and isinstance(stored_username, str)
        and stored_username.casefold() != username.casefold()
    ):
        raise RuntimeError("The Kaggle token no longer matches the connected username.")
    if stored_username != username:
        SUPABASE.update_account(workspace_id, {"kaggle_username": username})
    return KaggleJobProvider(token, username)


def _public_voice_profile(profile: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": profile["id"],
        "name": profile["name"],
        "transcript": profile["transcript"],
        "durationSeconds": profile["duration_seconds"],
        "sampleRate": profile["sample_rate"],
        "channels": profile["channels"],
        "fileSizeBytes": profile["file_size_bytes"],
        "metadata": profile.get("metadata") or {},
        "createdAt": profile["created_at"],
        "audioUrl": f"/api/voices/{profile['id']}/audio",
    }


def _inspect_wav(audio_bytes: bytes) -> dict[str, Any]:
    if not audio_bytes or len(audio_bytes) > MAX_REFERENCE_BYTES:
        raise HTTPException(status_code=413, detail="Voice recording must be under 40 MiB.")
    try:
        with wave.open(io.BytesIO(audio_bytes), "rb") as audio:
            if audio.getcomptype() != "NONE":
                raise ValueError("Only uncompressed PCM WAV recordings are supported.")
            sample_rate = audio.getframerate()
            channels = audio.getnchannels()
            sample_width = audio.getsampwidth()
            frame_count = audio.getnframes()
            duration_seconds = frame_count / sample_rate
    except (wave.Error, EOFError, ZeroDivisionError, ValueError) as exc:
        raise HTTPException(
            status_code=415, detail=f"Invalid PCM WAV recording: {exc}"
        ) from exc
    if (
        not 8000 <= sample_rate <= 96000
        or channels not in {1, 2}
        or sample_width not in {1, 2, 3, 4}
    ):
        raise HTTPException(
            status_code=422,
            detail="WAV must be mono or stereo PCM at 8-96 kHz.",
        )
    if not 2 <= duration_seconds <= MAX_REFERENCE_SECONDS:
        raise HTTPException(
            status_code=422,
            detail=f"Voice recording must be 2-{MAX_REFERENCE_SECONDS} seconds long.",
        )
    return {
        "duration_seconds": duration_seconds,
        "sample_rate": sample_rate,
        "channels": channels,
        "sample_width": sample_width,
        "frame_count": frame_count,
    }


@app.on_event("startup")
def initialize_passcode_workspace() -> None:
    global LEGACY_OWNER_WORKSPACE_ID
    if not SUPABASE.enabled:
        return
    try:
        owner_account = SUPABASE.get_owner_account_record()
    except Exception as exc:
        raise RuntimeError(
            "Apply the Phase 1 accounts migration before starting Supabase mode."
        ) from exc
    if not owner_account:
        raise RuntimeError(
            "The Phase 1 migration did not find the existing owner workspace ID."
        )
    LEGACY_OWNER_WORKSPACE_ID = owner_account["workspace_id"]
    recover_persisted_kaggle_job()

def recover_persisted_kaggle_job() -> None:
    if not SUPABASE.enabled:
        return
    try:
        jobs = SUPABASE.list_active_jobs()
        leases = SUPABASE.list_kaggle_leases()
    except Exception:
        logger.exception("Could not inspect persisted Kaggle jobs during startup.")
        return

    jobs_by_workspace: dict[str, list[dict[str, Any]]] = {}
    for job in jobs:
        workspace_id = job.get("workspace_id") or job.get("owner_id")
        if isinstance(workspace_id, str):
            jobs_by_workspace.setdefault(workspace_id, []).append(job)
    leases_by_workspace = {
        lease["workspace_id"]: lease
        for lease in leases
        if isinstance(lease.get("workspace_id"), str)
    }
    workspace_ids = set(jobs_by_workspace) | set(leases_by_workspace)
    for workspace_id in workspace_ids:
        try:
            _recover_workspace_kaggle_job(
                workspace_id,
                jobs_by_workspace.get(workspace_id, []),
                leases_by_workspace.get(
                    workspace_id, {"workspace_id": workspace_id, "job_id": None}
                ),
            )
        except Exception:
            logger.exception(
                "Could not recover the Kaggle job for workspace %s.", workspace_id
            )


def _recover_workspace_kaggle_job(
    workspace_id: str,
    jobs: list[dict[str, Any]],
    lease: dict[str, Any],
) -> None:
    lease_job_id = lease.get("job_id")
    job = next((item for item in jobs if item["id"] == lease_job_id), None)
    if job is None and lease_job_id:
        try:
            job = SUPABASE.get_job_for_worker(lease_job_id)
        except Exception:
            logger.exception("Could not retrieve the job held by the Kaggle lease.")
            return
        if job and (job.get("workspace_id") or job.get("owner_id")) != workspace_id:
            logger.error("A Kaggle lease references another workspace's job.")
            return
        if job and job.get("status") == "completed":
            try:
                SUPABASE.release_kaggle_lease(workspace_id, lease_job_id)
            except Exception:
                logger.exception("Could not release the completed Kaggle job lease.")
            return
        if job and job.get("status") == "failed":
            kernel_ref = job.get("kaggle_kernel_ref")
            version = job.get("kaggle_version")
            if isinstance(kernel_ref, str) and isinstance(version, int):
                try:
                    provider = _provider_for_workspace(workspace_id)
                    if provider is None:
                        return
                    state, _ = provider.get_run_state(kernel_ref, version)
                    if state in {"complete", "failed"}:
                        SUPABASE.release_kaggle_lease(workspace_id, lease_job_id)
                        return
                except KaggleJobError:
                    logger.warning(
                        "Could not verify terminal Kaggle state for failed job %s.",
                        lease_job_id,
                    )
        if not job or job.get("status") not in ACTIVE_JOB_STATUSES:
            logger.error(
                "Kaggle lease references an unresolved job %s; leaving it reserved.",
                lease_job_id,
            )
            return
    if job is None and len(jobs) == 1:
        candidate = jobs[0]
        if candidate.get("kaggle_submission_state") in {
            "not_started",
            "dataset_ready",
            "submitted",
            "manual_ready",
        }:
            try:
                if SUPABASE.claim_kaggle_lease(workspace_id, candidate["id"]):
                    job = candidate
            except Exception:
                logger.exception("Could not claim the interrupted Kaggle job.")
                return
    if job is None:
        if jobs:
            logger.error(
                "Found active Kaggle jobs without one unambiguous recoverable lease."
            )
        return

    submission_state = job.get("kaggle_submission_state")
    if submission_state == "manual_ready":
        return
    if submission_state == "manual_preparing":
        if isinstance(job.get("kaggle_dataset_id"), str):
            message = (
                "Kaggle setup was interrupted. The existing dataset is retained; "
                "tap Retry check to verify it again."
            )
            try:
                _write_job_update(
                    job["id"],
                    job["owner_id"],
                    status="queued",
                    phase="Kaggle check paused. Tap Retry check to continue.",
                    error=message,
                )
            except Exception:
                logger.exception(
                    "Could not persist the retryable manual Kaggle state for job %s.",
                    job["id"],
                )
            return
        message = (
            "Backend restarted before manual Kaggle setup finished. No run was "
            "started; the private dataset was retained."
        )
        try:
            _write_job_update(
                job["id"],
                job["owner_id"],
                status="failed",
                phase="Manual Kaggle setup interrupted.",
                error=message,
            )
            SUPABASE.release_kaggle_lease(workspace_id, job["id"])
        except Exception:
            logger.exception(
                "Could not recover interrupted manual Kaggle setup for job %s.",
                job["id"],
            )
        return
    if submission_state == "submitted":
        if not job.get("kaggle_kernel_ref") or not isinstance(
            job.get("kaggle_version"), int
        ):
            logger.error(
                "Job %s is marked submitted but has no exact Kaggle version; "
                "it will not be resubmitted.",
                job["id"],
            )
            return
    elif submission_state not in {"not_started", "dataset_ready"}:
        logger.error(
            "Job %s has an ambiguous Kaggle submission; it will not be resubmitted.",
            job["id"],
        )
        return

    worker = threading.Thread(
        target=_process_job,
        args=(job, None),
        kwargs={"resume": True},
        name=f"mixam-kaggle-recovery-{job['id']}",
        daemon=True,
    )
    worker.start()


def _normalize_account_name(value: Any) -> str:
    try:
        return _clean_account_name(value).casefold()
    except ValueError as exc:
        raise HTTPException(
            status_code=422,
            detail="Choose a name using 2-32 letters, numbers, spaces, dots, or hyphens.",
        ) from exc


def _validate_account_code(value: Any) -> str:
    if not isinstance(value, str):
        raise HTTPException(status_code=422, detail="Enter an access code.")
    code = value.strip()
    if len(code) < 8 or len(code) > 128:
        raise HTTPException(
            status_code=422, detail="Access codes must be 8-128 characters."
        )
    return code


def _read_login_code(value: Any) -> str:
    if not isinstance(value, str):
        return ""
    code = value.strip()
    return code if code and len(code) <= 128 else ""


def _session_cookie_secure(request: Request) -> bool:
    configured = os.environ.get("MIXAM_COOKIE_SECURE")
    local_hosts = {
        "localhost",
        "127.0.0.1",
        "::1",
        "testserver",
    }
    if request.url.hostname in local_hosts:
        return configured is not None and configured.casefold() in {
            "1",
            "true",
            "yes",
        }
    return True


def _issue_workspace_session(
    request: Request,
    response: Response,
    workspace_id: str,
    workspace_name: str,
) -> dict[str, Any]:
    token = secrets.token_urlsafe(32)
    expires_at = datetime.now(timezone.utc) + SESSION_LIFETIME
    SUPABASE.save_session(_hash_session_token(token), workspace_id, expires_at)
    response.set_cookie(
        SESSION_COOKIE,
        token,
        max_age=int(SESSION_LIFETIME.total_seconds()),
        httponly=True,
        secure=_session_cookie_secure(request),
        samesite="strict",
        path="/",
    )
    return {
        "workspace": {"id": workspace_id, "name": workspace_name},
        "account": {"workspaceId": workspace_id, "name": workspace_name},
    }


async def _authenticated_workspace_id(
    session_cookie: str | None = Cookie(default=None, alias=SESSION_COOKIE),
    authorization: str | None = Header(default=None),
) -> str:
    if not SUPABASE.enabled:
        return "local-development-user"
    token = session_cookie
    if not token and authorization and authorization.startswith("Bearer "):
        token = authorization.removeprefix("Bearer ").strip()
    if not token:
        raise HTTPException(status_code=401, detail="Sign in to continue.")
    try:
        session = SUPABASE.get_session(_hash_session_token(token))
        if not session:
            raise HTTPException(
                status_code=401,
                detail="Your session expired. Sign in again to continue.",
            )
        workspace_id = session["workspace_id"]
        account = SUPABASE.get_account_record(workspace_id)
        if (
            not account
            or account.get("deleted_at")
            or account.get("disabled_at")
        ):
            raise HTTPException(
                status_code=401,
                detail="Your account is unavailable. Contact the workspace owner.",
            )
        SUPABASE.touch_account_activity(workspace_id, _now())
        return workspace_id
    except HTTPException:
        raise
    except Exception as exc:
        logger.warning("Workspace session verification failed: %s", type(exc).__name__)
        raise HTTPException(status_code=503, detail="Workspace authentication is unavailable.") from exc


async def _current_owner(
    workspace_id: str = Depends(_authenticated_workspace_id),
) -> str:
    if not SUPABASE.enabled:
        return workspace_id
    try:
        account = SUPABASE.get_account_record(workspace_id)
        if not account or account.get("deleted_at"):
            raise HTTPException(status_code=401, detail="This account is no longer available.")
        if account.get("setup_required"):
            raise HTTPException(
                status_code=403,
                detail="Set your account name and access code before opening the studio.",
            )
        return workspace_id
    except HTTPException:
        raise
    except Exception as exc:
        logger.warning("Account verification failed: %s", type(exc).__name__)
        raise HTTPException(
            status_code=503, detail="Workspace authentication is unavailable."
        ) from exc


async def _owner_admin_workspace_id(
    session_cookie: str | None = Cookie(default=None, alias=SESSION_COOKIE),
    authorization: str | None = Header(default=None),
) -> str:
    if not SUPABASE.enabled:
        raise HTTPException(status_code=404, detail="Not found.")
    try:
        workspace_id = await _authenticated_workspace_id(
            session_cookie=session_cookie,
            authorization=authorization,
        )
        account = SUPABASE.get_account_record(workspace_id)
    except HTTPException as exc:
        if exc.status_code in {401, 403}:
            raise HTTPException(status_code=404, detail="Not found.") from exc
        raise
    except Exception as exc:
        logger.warning("Admin authorization check failed: %s", type(exc).__name__)
        raise HTTPException(status_code=503, detail="Admin access is unavailable.") from exc
    if (
        workspace_id != LEGACY_OWNER_WORKSPACE_ID
        or not account
        or account.get("is_owner") is not True
        or account.get("deleted_at")
        or account.get("disabled_at")
    ):
        raise HTTPException(status_code=404, detail="Not found.")
    return workspace_id


@app.post("/api/auth/login")
async def access_code_login(
    request: Request, response: Response, payload: dict[str, Any]
) -> dict[str, Any]:
    if not SUPABASE.enabled:
        raise HTTPException(
            status_code=503, detail="Account sign-in requires Supabase configuration."
        )
    client_ip = request.client.host if request.client else "unknown"
    ip_hash = _ip_rate_limit_hash("signin", client_ip)
    raw_name = payload.get("name")
    try:
        name = _normalize_account_name(raw_name) if raw_name is not None else None
    except HTTPException:
        name = None
    name_hash = _account_name_hash(name or "legacy-owner-bootstrap")
    try:
        if SUPABASE.check_access_block(ip_hash) or SUPABASE.check_access_block(
            name_hash
        ):
            raise HTTPException(
                status_code=429, detail="Too many sign-in attempts. Try again in 15 minutes."
            )
        account = SUPABASE.get_account_by_name(name) if name else None
        candidate = _read_login_code(payload.get("code"))
        if (
            not account
            or account.get("is_owner")
            or account.get("disabled_at")
            or not _verify_account_code(account, candidate)
        ):
            SUPABASE.record_access_failure(ip_hash)
            SUPABASE.record_access_failure(name_hash)
            raise HTTPException(
                status_code=401, detail="That name and access code were not recognized."
            )
        workspace = SUPABASE.get_workspace(account["workspace_id"])
        if not workspace:
            raise HTTPException(status_code=503, detail="The account is unavailable.")
        SUPABASE.clear_access_failures(ip_hash)
        SUPABASE.clear_access_failures(name_hash)
        result = _issue_workspace_session(
            request, response, account["workspace_id"], workspace["name"]
        )
        result["account"].update(
            {"name": account.get("display_name"), "setupRequired": account.get("setup_required", False)}
        )
        return result
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("Account sign-in failed.")
        raise HTTPException(status_code=503, detail="Workspace authentication is unavailable.") from exc


@app.post("/api/auth/owner-login")
async def owner_access_code_login(
    request: Request, response: Response, payload: dict[str, Any]
) -> dict[str, Any]:
    if not SUPABASE.enabled:
        raise HTTPException(status_code=404, detail="Not found.")
    expected_key = os.environ.get(OWNER_LINK_KEY_ENV, "").strip()
    supplied_key = payload.get("key")
    try:
        key_bytes = bytes.fromhex(expected_key)
    except ValueError:
        key_bytes = b""
    if (
        len(key_bytes) < 32
        or not isinstance(supplied_key, str)
        or not hmac.compare_digest(
            supplied_key.encode("utf-8"), expected_key.encode("utf-8")
        )
        or not LEGACY_OWNER_WORKSPACE_ID
    ):
        raise HTTPException(status_code=404, detail="Not found.")

    client_ip = request.client.host if request.client else "unknown"
    attempt_hash = _ip_rate_limit_hash("owner-signin", client_ip)
    try:
        if SUPABASE.check_access_block(attempt_hash):
            raise HTTPException(
                status_code=429,
                detail="Too many owner sign-in attempts. Try again in 15 minutes.",
            )
        account = SUPABASE.get_account_record(LEGACY_OWNER_WORKSPACE_ID)
        candidate = _read_login_code(payload.get("code"))
        if (
            not account
            or account.get("is_owner") is not True
            or account.get("deleted_at")
            or account.get("disabled_at")
            or account.get("setup_required")
        ):
            raise HTTPException(status_code=404, detail="Not found.")
        if not _verify_account_code(account, candidate):
            SUPABASE.record_owner_access_failure(attempt_hash)
            if SUPABASE.check_access_block(attempt_hash):
                raise HTTPException(
                    status_code=429,
                    detail="Too many owner sign-in attempts. Try again in 15 minutes.",
                )
            raise HTTPException(status_code=401, detail="The access code was not recognized.")
        workspace = SUPABASE.get_workspace(LEGACY_OWNER_WORKSPACE_ID)
        if not workspace:
            raise HTTPException(status_code=404, detail="Not found.")
        SUPABASE.clear_access_failures(attempt_hash)
        result = _issue_workspace_session(
            request, response, LEGACY_OWNER_WORKSPACE_ID, workspace["name"]
        )
        result["account"].update(
            {
                "name": account.get("display_name"),
                "isOwner": True,
                "setupRequired": False,
            }
        )
        return result
    except HTTPException:
        raise
    except Exception as exc:
        logger.warning("Owner sign-in failed: %s", type(exc).__name__)
        raise HTTPException(status_code=503, detail="Owner sign-in is unavailable.") from exc


@app.post("/api/auth/signup")
async def account_signup(
    request: Request, response: Response, payload: dict[str, Any]
) -> dict[str, Any]:
    if not SUPABASE.enabled:
        raise HTTPException(
            status_code=503, detail="Account registration requires Supabase configuration."
        )
    client_ip = request.client.host if request.client else "unknown"
    signup_ip_hash = _ip_rate_limit_hash("signup", client_ip)
    try:
        if SUPABASE.check_access_block(signup_ip_hash):
            raise HTTPException(
                status_code=429, detail="Too many account requests. Try again in 15 minutes."
            )
        SUPABASE.record_access_failure(signup_ip_hash)
        name = _normalize_account_name(payload.get("name"))
        code = _validate_account_code(payload.get("code"))
        if SUPABASE.get_account_by_name(name):
            raise HTTPException(status_code=409, detail="That account name is already in use.")
        try:
            account = SUPABASE.create_account(name, _hash_account_code(code))
        except Exception:
            if SUPABASE.get_account_by_name(name):
                raise HTTPException(
                    status_code=409, detail="That account name is already in use."
                )
            raise
        return _issue_workspace_session(
            request, response, account["id"], account["name"]
        )
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("Account registration failed.")
        raise HTTPException(
            status_code=503, detail="Account registration is unavailable."
        ) from exc


@app.post("/api/auth/legacy-setup")
async def legacy_owner_setup() -> None:
    raise HTTPException(status_code=404, detail="Not found.")


@app.get("/api/auth/session")
async def current_workspace(
    workspace_id: str = Depends(_authenticated_workspace_id),
) -> dict[str, Any]:
    if not SUPABASE.enabled:
        return {"workspace": {"id": workspace_id, "name": "Local development"}}
    try:
        account = SUPABASE.get_account_record(workspace_id)
        workspace = SUPABASE.get_workspace(workspace_id)
        if not account or account.get("deleted_at") or not workspace:
            raise HTTPException(status_code=401, detail="This account is no longer available.")
        return {
            "workspace": {"id": workspace["id"], "name": workspace["name"]},
            "account": {
                "workspaceId": workspace_id,
                "name": account.get("display_name"),
                "isOwner": account.get("is_owner", False),
                "setupRequired": account.get("setup_required", False),
            },
        }
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("Could not load the signed-in account.")
        raise HTTPException(status_code=503, detail="Account information is unavailable.") from exc


@app.post("/api/auth/logout")
async def access_code_logout(
    response: Response,
    session_cookie: str | None = Cookie(default=None, alias=SESSION_COOKIE),
) -> dict[str, bool]:
    if session_cookie and SUPABASE.enabled:
        try:
            SUPABASE.revoke_session(_hash_session_token(session_cookie))
        except Exception as exc:
            logger.warning("Workspace session revocation failed: %s", type(exc).__name__)
            raise HTTPException(status_code=503, detail="Could not close the workspace session.") from exc
    response.delete_cookie(SESSION_COOKIE, path="/", httponly=True, samesite="strict")
    return {"signedOut": True}


@app.get("/api/account/kaggle")
async def kaggle_account_status(
    workspace_id: str = Depends(_current_owner),
) -> dict[str, Any]:
    try:
        account = SUPABASE.get_account_record(workspace_id)
        credential = SUPABASE.get_kaggle_credential(workspace_id)
        if not account:
            raise HTTPException(status_code=401, detail="This account is unavailable.")
        server_managed = (
            workspace_id == LEGACY_OWNER_WORKSPACE_ID
            and account.get("is_owner") is True
            and kaggle_token_configured(os.environ.get("KAGGLE_API_TOKEN", "").strip())
            and not credential
        )
        return {
            "connected": bool(credential or server_managed),
            "username": account.get("kaggle_username"),
            "managedByServer": server_managed,
        }
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("Could not load Kaggle connection status.")
        raise HTTPException(
            status_code=503, detail="Kaggle connection status is unavailable."
        ) from exc


@app.post("/api/account/kaggle")
async def connect_kaggle_account(
    payload: dict[str, Any],
    workspace_id: str = Depends(_current_owner),
) -> dict[str, Any]:
    token = payload.get("token")
    if not isinstance(token, str) or not token.strip() or len(token.strip()) > 4096:
        raise HTTPException(status_code=422, detail="Paste a valid Kaggle API token.")
    token = token.strip()
    if not kaggle_token_configured(token):
        raise HTTPException(
            status_code=422, detail="Kaggle tokens must begin with KGAT_."
        )
    try:
        _token_cipher()
        username = KaggleJobProvider.verify_token(token)
        SUPABASE.save_kaggle_credential(
            workspace_id, _encrypt_kaggle_token(token), username
        )
        return {"connected": True, "username": username}
    except HTTPException:
        raise
    except ValueError as exc:
        raise HTTPException(
            status_code=422, detail="Kaggle did not accept that token."
        ) from exc
    except Exception as exc:
        logger.warning(
            "Kaggle account connection failed (%s).", type(exc).__name__
        )
        raise HTTPException(
            status_code=503, detail="Could not verify the Kaggle connection."
        ) from exc


@app.delete("/api/account/kaggle")
async def remove_kaggle_account(
    workspace_id: str = Depends(_current_owner),
) -> dict[str, Any]:
    try:
        SUPABASE.delete_kaggle_credential(workspace_id)
        account = SUPABASE.get_account_record(workspace_id)
        fallback_available = bool(
            account
            and workspace_id == LEGACY_OWNER_WORKSPACE_ID
            and account.get("is_owner") is True
            and kaggle_token_configured(
                os.environ.get("KAGGLE_API_TOKEN", "").strip()
            )
        )
        return {"connected": fallback_available, "managedByServer": fallback_available}
    except Exception as exc:
        logger.exception("Could not remove the Kaggle connection.")
        raise HTTPException(
            status_code=503, detail="Could not remove the Kaggle connection."
        ) from exc


@app.delete("/api/account")
async def delete_account(
    request: Request,
    response: Response,
    payload: dict[str, Any],
    workspace_id: str = Depends(_current_owner),
) -> dict[str, bool]:
    if payload.get("confirm") is not True:
        raise HTTPException(
            status_code=400, detail="Confirm account deletion to continue."
        )
    submitted_code = _read_login_code(payload.get("code"))
    try:
        account = SUPABASE.get_account_record(workspace_id)
        if not account or account.get("deleted_at"):
            raise HTTPException(status_code=401, detail="This account is unavailable.")
        if account.get("is_owner") is True:
            raise HTTPException(status_code=404, detail="Not found.")
        client_ip = request.client.host if request.client else "unknown"
        ip_hash = _ip_rate_limit_hash("signin", client_ip)
        name_hash = _account_name_hash(
            account.get("display_name") or "legacy-owner-bootstrap"
        )
        if SUPABASE.check_access_block(ip_hash) or SUPABASE.check_access_block(
            name_hash
        ):
            raise HTTPException(
                status_code=429,
                detail="Too many confirmation attempts. Try again in 15 minutes.",
            )
        if not _verify_account_code(account, submitted_code):
            SUPABASE.record_access_failure(ip_hash)
            SUPABASE.record_access_failure(name_hash)
            raise HTTPException(status_code=401, detail="The access code was not recognized.")
        SUPABASE.clear_access_failures(ip_hash)
        SUPABASE.clear_access_failures(name_hash)
        active_jobs = SUPABASE.list_active_jobs(workspace_id)
        if active_jobs:
            raise HTTPException(
                status_code=409,
                detail="Finish or resolve active Kaggle jobs before deleting this account.",
            )
        jobs = SUPABASE.list_workspace_job_artifacts(workspace_id)
        artifact_jobs = [
            job
            for job in jobs
            if job.get("kaggle_kernel_ref") or job.get("kaggle_dataset_id")
        ]
        if artifact_jobs:
            provider = _provider_for_workspace(workspace_id)
            if provider is None:
                raise HTTPException(
                    status_code=409,
                    detail="Reconnect Kaggle so Mixam can remove this account's private job files.",
                )
            try:
                provider.delete_workspace_artifacts(artifact_jobs)
            except KaggleJobError as exc:
                logger.warning(
                    "Kaggle account cleanup failed (%s).", type(exc).__name__
                )
                raise HTTPException(
                    status_code=503,
                    detail="Kaggle could not remove this account's private job files; account data was kept.",
                ) from exc

        job_ids = SUPABASE.list_workspace_job_ids(workspace_id)
        local_targets = STORE.workspace_local_paths(workspace_id)
        local_targets.extend(DATA_DIR / "jobs" / job_id for job_id in job_ids)
        data_root = DATA_DIR.resolve()
        for target in local_targets:
            resolved = target.resolve()
            try:
                resolved.relative_to(data_root)
            except ValueError as exc:
                raise RuntimeError(
                    "Account cleanup encountered a path outside the Mixam data directory."
                ) from exc
            if resolved.is_dir():
                shutil.rmtree(resolved)
            elif resolved.exists():
                resolved.unlink()
        STORE.delete_workspace_data(workspace_id)
        SUPABASE.delete_workspace_data(
            workspace_id, preserve_owner=account.get("is_owner") is True
        )
        response.delete_cookie(
            SESSION_COOKIE, path="/", httponly=True, samesite="strict"
        )
        return {"deleted": True}
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("Account data deletion failed.")
        raise HTTPException(
            status_code=503, detail="Could not completely delete account data."
        ) from exc


def _safe_admin_error(value: Any) -> str | None:
    if not isinstance(value, str) or not value.strip():
        return None
    return "Job failed. Details are private to the user."


@app.get("/api/admin/overview")
async def admin_overview(
    admin_workspace_id: str = Depends(_owner_admin_workspace_id),
) -> dict[str, Any]:
    try:
        accounts = SUPABASE.list_admin_accounts()
        voice_workspace_ids = SUPABASE.list_admin_workspace_ids("voice_profiles")
        job_workspace_ids = SUPABASE.list_admin_workspace_ids("generation_jobs")
        credential_workspace_ids = SUPABASE.list_kaggle_credential_workspace_ids()
        recent_jobs = SUPABASE.list_admin_recent_jobs()
    except Exception as exc:
        logger.warning("Admin overview failed: %s", type(exc).__name__)
        raise HTTPException(status_code=503, detail="Admin data is unavailable.") from exc

    account_by_id = {
        account["workspace_id"]: account
        for account in accounts
        if isinstance(account.get("workspace_id"), str)
    }
    voice_counts = Counter(voice_workspace_ids)
    job_counts = Counter(job_workspace_ids)
    users = [
        {
            "workspaceId": account["workspace_id"],
            "name": account.get("display_name") or "Unnamed account",
            "joinedAt": account.get("created_at"),
            "lastActiveAt": account.get("last_active_at"),
            "kaggleConnected": bool(
                account.get("kaggle_username")
                or account["workspace_id"] in credential_workspace_ids
            ),
            "voiceCount": voice_counts[account["workspace_id"]],
            "jobCount": job_counts[account["workspace_id"]],
            "disabled": bool(account.get("disabled_at")),
        }
        for account in accounts
        if account.get("is_owner") is not True
    ]
    safe_jobs = [
        {
            "id": job.get("id"),
            "userName": (
                account_by_id.get(job.get("workspace_id"), {}).get("display_name")
                or "Deleted account"
            ),
            "status": job.get("status"),
            "phase": job.get("phase"),
            "error": _safe_admin_error(job.get("error_message")),
            "createdAt": job.get("created_at"),
        }
        for job in recent_jobs
    ]
    return {
        "totals": {
            "users": len(users),
            "voices": len(voice_workspace_ids),
            "jobs": len(job_workspace_ids),
            "recentErrors": sum(bool(job["error"]) for job in safe_jobs),
        },
        "users": users,
        "recentJobs": safe_jobs,
    }


@app.post("/api/admin/users/{target_workspace_id}/status")
async def set_admin_user_status(
    target_workspace_id: str,
    payload: dict[str, Any],
    admin_workspace_id: str = Depends(_owner_admin_workspace_id),
) -> dict[str, bool]:
    disabled = payload.get("disabled")
    if payload.get("confirm") is not True or not isinstance(disabled, bool):
        raise HTTPException(
            status_code=400,
            detail="Confirm the account status change to continue.",
        )
    if target_workspace_id == admin_workspace_id:
        raise HTTPException(status_code=404, detail="Not found.")
    try:
        account = SUPABASE.get_account_record(target_workspace_id)
        if (
            not account
            or account.get("deleted_at")
            or account.get("is_owner") is True
        ):
            raise HTTPException(status_code=404, detail="Not found.")
        updated = SUPABASE.update_account(
            target_workspace_id,
            {"disabled_at": _now() if disabled else None},
        )
        if not updated:
            raise HTTPException(status_code=404, detail="Not found.")
        if disabled:
            SUPABASE.revoke_workspace_sessions(target_workspace_id)
        return {"disabled": disabled}
    except HTTPException:
        raise
    except Exception as exc:
        logger.warning("Admin account status update failed: %s", type(exc).__name__)
        raise HTTPException(
            status_code=503, detail="Could not update the account status."
        ) from exc


def _delete_workspace_for_admin(workspace_id: str) -> None:
    active_jobs = SUPABASE.list_active_jobs(workspace_id)
    if active_jobs:
        raise HTTPException(
            status_code=409,
            detail="Resolve the user's active jobs before deleting the account.",
        )
    artifact_jobs = SUPABASE.list_workspace_job_artifacts(workspace_id)
    if any(
        job.get("kaggle_kernel_ref") or job.get("kaggle_dataset_id")
        for job in artifact_jobs
    ):
        try:
            provider = _provider_for_workspace(workspace_id)
        except Exception as exc:
            raise HTTPException(
                status_code=503,
                detail="Could not verify the user's Kaggle connection; account data was kept.",
            ) from exc
        if provider is None:
            raise HTTPException(
                status_code=409,
                detail="Reconnect the user's Kaggle account before deleting its private job files.",
            )
        try:
            provider.delete_workspace_artifacts(artifact_jobs)
        except KaggleJobError as exc:
            logger.warning(
                "Admin Kaggle cleanup failed (%s).", type(exc).__name__
            )
            raise HTTPException(
                status_code=503,
                detail="Kaggle could not remove this user's private job files; account data was kept.",
            ) from exc

    job_ids = SUPABASE.list_workspace_job_ids(workspace_id)
    local_targets = STORE.workspace_local_paths(workspace_id)
    local_targets.extend(DATA_DIR / "jobs" / job_id for job_id in job_ids)
    data_root = DATA_DIR.resolve()
    for target in local_targets:
        resolved = target.resolve()
        try:
            resolved.relative_to(data_root)
        except ValueError as exc:
            raise RuntimeError(
                "Account cleanup encountered a path outside the Mixam data directory."
            ) from exc
        if resolved.is_dir():
            shutil.rmtree(resolved)
        elif resolved.exists():
            resolved.unlink()
    STORE.delete_workspace_data(workspace_id)
    SUPABASE.delete_workspace_data(workspace_id, preserve_owner=False)


@app.delete("/api/admin/users/{target_workspace_id}")
async def delete_admin_user(
    target_workspace_id: str,
    payload: dict[str, Any],
    admin_workspace_id: str = Depends(_owner_admin_workspace_id),
) -> dict[str, bool]:
    if payload.get("confirm") is not True:
        raise HTTPException(
            status_code=400, detail="Confirm account deletion to continue."
        )
    if target_workspace_id == admin_workspace_id:
        raise HTTPException(status_code=404, detail="Not found.")
    try:
        account = SUPABASE.get_account_record(target_workspace_id)
        if (
            not account
            or account.get("deleted_at")
            or account.get("is_owner") is True
        ):
            raise HTTPException(status_code=404, detail="Not found.")
        _delete_workspace_for_admin(target_workspace_id)
        return {"deleted": True}
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("Admin account deletion failed.")
        raise HTTPException(
            status_code=503, detail="Could not completely delete the account data."
        ) from exc


def _public_job(job: dict[str, Any]) -> dict[str, Any]:
    stale_after_seconds = max(
        60, int(os.environ.get("MIXAM_STUCK_JOB_SECONDS", "1800"))
    )
    submitted_at = job.get("kaggle_submitted_at")
    can_mark_failed = False
    if (
        job.get("status") in ACTIVE_JOB_STATUSES
        and isinstance(job.get("kaggle_kernel_ref"), str)
        and isinstance(job.get("kaggle_version"), int)
        and isinstance(submitted_at, str)
    ):
        try:
            submitted = datetime.fromisoformat(submitted_at.replace("Z", "+00:00"))
            if submitted.tzinfo is None:
                submitted = submitted.replace(tzinfo=timezone.utc)
            can_mark_failed = (
                datetime.now(timezone.utc) - submitted
            ).total_seconds() >= stale_after_seconds
        except (TypeError, ValueError):
            can_mark_failed = False
    return {
        "id": job["id"],
        "projectId": job["project_id"],
        "status": job["status"],
        "phase": job["phase"],
        "script": job["script"],
        "referenceText": job["reference_text"],
        "error": job.get("error"),
        "warning": job.get("warning"),
        "metrics": job.get("metrics"),
        "createdAt": job["created_at"],
        "updatedAt": job["updated_at"],
        "audioUrl": f"/api/jobs/{job['id']}/audio"
        if job["status"] == "completed"
        else None,
        "logsUrl": f"/api/jobs/{job['id']}/logs",
        "canMarkFailed": can_mark_failed,
        "manualRun": isinstance(job.get("kaggle_submission_state"), str)
        and job["kaggle_submission_state"].startswith("manual_"),
        "manualReady": job.get("kaggle_submission_state") == "manual_ready",
        "manualRetryAvailable": (
            job.get("status") == "queued"
            and job.get("kaggle_submission_state") == "manual_preparing"
            and isinstance(job.get("kaggle_dataset_id"), str)
        ),
        "kaggleNotebookUrl": (
            f"https://www.kaggle.com/code/{job['kaggle_kernel_ref']}"
            if job.get("kaggle_submission_state") == "manual_ready"
            and isinstance(job.get("kaggle_kernel_ref"), str)
            else None
        ),
    }


def _write_job_update(
    job_id: str, owner_id: str, **fields: Any
) -> None:
    fields["updated_at"] = _now()
    STORE.update_job(job_id, owner_id, **fields)
    if not SUPABASE.enabled:
        return
    remote: dict[str, Any] = {
        "updated_at": fields["updated_at"],
    }
    if "status" in fields:
        remote["status"] = fields["status"]
    if "phase" in fields:
        remote["phase"] = fields["phase"]
    if "error" in fields:
        remote["error_message"] = fields["error"]
    if "warning" in fields:
        remote["warning"] = fields["warning"]
    if "metrics_json" in fields:
        remote["metrics"] = (
            json.loads(fields["metrics_json"])
            if fields["metrics_json"]
            else None
        )
    for field in (
        "kaggle_kernel_ref",
        "kaggle_version",
        "kaggle_dataset_id",
        "kaggle_submission_state",
        "kaggle_submitted_at",
    ):
        if field in fields:
            remote[field] = fields[field]
    SUPABASE.update_job(job_id, owner_id, remote)


def _is_transient_network_error(error: Exception) -> bool:
    if isinstance(
        error,
        (KaggleNetworkError, httpx.NetworkError, httpx.TimeoutException),
    ):
        return True
    return isinstance(error, RuntimeError) and bool(
        re.search(r"HTTP (?:429|5\d\d)\b", str(error))
    )


def _manual_audio_object_path(job: dict[str, Any]) -> str:
    return f"{job['owner_id']}/{job['project_id']}/{job['id']}/generated.wav"


def _inspect_generated_wav(content: bytes) -> dict[str, Any]:
    if not content or len(content) > MAX_GENERATED_AUDIO_BYTES:
        raise HTTPException(
            status_code=422,
            detail="Choose a non-empty WAV file no larger than 50 MB.",
        )
    try:
        with wave.open(io.BytesIO(content), "rb") as audio:
            channels = audio.getnchannels()
            sample_rate = audio.getframerate()
            frames = audio.getnframes()
            compression = audio.getcomptype()
    except (wave.Error, EOFError) as exc:
        raise HTTPException(
            status_code=422, detail="The uploaded file is not a readable WAV."
        ) from exc
    if (
        compression != "NONE"
        or channels not in {1, 2}
        or not 8000 <= sample_rate <= 96000
        or frames <= 0
    ):
        raise HTTPException(
            status_code=422,
            detail="The WAV must contain uncompressed audio with 1–2 channels and an 8–96 kHz sample rate.",
        )
    return {
        "audio_duration_seconds": frames / sample_rate,
        "audio_sample_rate": sample_rate,
        "audio_channels": channels,
    }


def _finish_manual_job(job: dict[str, Any], content: bytes) -> dict[str, Any]:
    owner_id = job["owner_id"]
    job_id = job["id"]
    metrics = _inspect_generated_wav(content)
    audio_path = DATA_DIR / "jobs" / job_id / "generated.wav"
    audio_path.parent.mkdir(parents=True, exist_ok=True)
    audio_path.write_bytes(content)
    if SUPABASE.enabled:
        object_path = _manual_audio_object_path(job)
        SUPABASE.create_generated_audio(
            {
                "owner_id": None,
                "workspace_id": owner_id,
                "project_id": job["project_id"],
                "job_id": job_id,
                "storage_path": object_path,
                "format": "wav",
                "mime_type": "audio/wav",
                "duration_seconds": metrics["audio_duration_seconds"],
                "sample_rate": metrics["audio_sample_rate"],
                "file_size_bytes": len(content),
            },
            upsert=True,
        )
    _write_job_update(
        job_id,
        owner_id,
        status="completed",
        phase="Narration ready.",
        output_path=str(audio_path),
        metrics_json=json.dumps(metrics),
        error=None,
    )
    dataset_id = job.get("kaggle_dataset_id")
    if isinstance(dataset_id, str) and dataset_id:
        try:
            provider = _provider_for_workspace(owner_id)
        except Exception:
            provider = None
            logger.exception("Could not load Kaggle credentials for job cleanup.")
        warning = (
            provider.cleanup_dataset(dataset_id)
            if provider
            else "The Kaggle input dataset remains because this account's Kaggle connection is unavailable."
        )
        if warning:
            _write_job_update(job_id, owner_id, warning=warning)
            job["warning"] = warning
        else:
            _write_job_update(job_id, owner_id, kaggle_dataset_id=None)
            job["kaggle_dataset_id"] = None
    if SUPABASE.enabled:
        try:
            if not SUPABASE.release_kaggle_lease(owner_id, job_id):
                raise RuntimeError("This job no longer owns its workspace Kaggle lease.")
        except Exception:
            logger.exception("Could not release the completed manual job lease.")
            _write_job_update(
                job_id,
                owner_id,
                warning="Audio is safely saved, but the Kaggle worker lease could not be released.",
            )
            job["warning"] = (
                "Audio is safely saved, but the Kaggle worker lease could not be released."
            )
    job.update(
        {
            "status": "completed",
            "phase": "Narration ready.",
            "output_path": str(audio_path),
            "metrics": metrics,
            "updated_at": _now(),
        }
    )
    return job


def _reconcile_manual_job(job: dict[str, Any], owner_id: str) -> dict[str, Any]:
    if (
        not SUPABASE.enabled
        or job.get("kaggle_submission_state") != "manual_ready"
        or job.get("status") not in ACTIVE_JOB_STATUSES
    ):
        return job
    with KAGGLE_WORKER_LOCK:
        content = SUPABASE.download_private_object_if_exists(
            "generated-audio", _manual_audio_object_path(job)
        )
        if content is None:
            return job
        try:
            _inspect_generated_wav(content)
        except HTTPException as exc:
            message = "Kaggle output is not a valid WAV. Upload a valid WAV to this job."
            _write_job_update(job["id"], owner_id, error=message)
            job["error"] = message
            logger.warning(
                "Manual Kaggle output for job %s is not a valid WAV: %s",
                job["id"],
                exc.detail,
            )
            return job
        return _finish_manual_job(job, content)


def _prepare_manual_job(
    job: dict[str, Any],
    reference_path: Path,
    signed_upload_url: str | None,
    provider: KaggleJobProvider | None = None,
) -> None:
    job_id = job["id"]
    owner_id = job["owner_id"]

    def dataset_created(dataset_id: str) -> None:
        job["kaggle_dataset_id"] = dataset_id
        _write_job_update(
            job_id,
            owner_id,
            kaggle_dataset_id=dataset_id,
            kaggle_submission_state="manual_preparing",
            phase="Private Kaggle input prepared. Uploading notebook without running it.",
        )

    def notebook_pushed(kernel_ref: str, version: int | None) -> None:
        _write_job_update(
            job_id,
            owner_id,
            kaggle_kernel_ref=kernel_ref,
            kaggle_version=version,
            kaggle_submission_state="manual_ready",
            phase="Ready for Kaggle. Open Kaggle and click Run All when you are ready.",
        )

    try:
        provider = provider or _provider_for_workspace(owner_id)
        if provider is None:
            raise KaggleJobError("Connect a Kaggle account before preparing this job.")
        with KAGGLE_WORKER_LOCK:
            dataset_id, kernel_ref, version = provider.prepare_manual(
                job,
                reference_path,
                signed_upload_url,
                on_dataset_created=dataset_created,
                on_notebook_pushed=notebook_pushed,
            )
        job.update(
            {
                "kaggle_dataset_id": dataset_id,
                "kaggle_kernel_ref": kernel_ref,
                "kaggle_version": version,
                "kaggle_submission_state": "manual_ready",
            }
        )
    except Exception as exc:
        if _is_transient_network_error(exc):
            retry_message = (
                "A temporary connection problem interrupted Kaggle verification. "
                "Use Retry check; the existing dataset will be kept."
            )
            logger.warning(
                "Manual Kaggle setup for job %s paused after a network error.",
                job_id,
            )
            try:
                _write_job_update(
                    job_id,
                    owner_id,
                    status="queued",
                    phase="Kaggle check paused. Tap Retry check to continue.",
                    error=retry_message,
                    kaggle_submission_state="manual_preparing",
                )
                job.update(
                    {
                        "status": "queued",
                        "phase": "Kaggle check paused. Tap Retry check to continue.",
                        "error": retry_message,
                        "kaggle_submission_state": "manual_preparing",
                        "updated_at": _now(),
                    }
                )
            except Exception:
                logger.exception(
                    "Could not persist the retryable manual setup state for job %s.",
                    job_id,
                )
            return
        logger.exception("Could not prepare manual Kaggle job %s.", job_id)
        failure_saved = False
        try:
            _write_job_update(
                job_id,
                owner_id,
                status="failed",
                phase="Manual Kaggle setup failed.",
                error=str(exc)[:2000],
                kaggle_submission_state="manual_failed",
            )
            job.update(
                {
                    "status": "failed",
                    "phase": "Manual Kaggle setup failed.",
                    "error": str(exc)[:2000],
                    "kaggle_submission_state": "manual_failed",
                    "updated_at": _now(),
                }
            )
            failure_saved = True
        except Exception:
            logger.exception("Could not persist manual setup failure for job %s.", job_id)
        if failure_saved and SUPABASE.enabled:
            try:
                if not SUPABASE.release_kaggle_lease(owner_id, job_id):
                    logger.error(
                        "Could not release the Kaggle lease after manual setup failed for job %s.",
                        job_id,
                    )
            except Exception:
                logger.exception(
                    "Could not release the Kaggle lease after manual setup failed for job %s.",
                    job_id,
                )
    finally:
        reference_path.unlink(missing_ok=True)


def _process_job(
    job: dict[str, Any],
    reference_path: Path | None = None,
    provider: KaggleJobProvider | None = None,
    *,
    resume: bool = False,
) -> None:
    job_id = job["id"]
    owner_id = job["owner_id"]
    output_dir = DATA_DIR / "jobs" / job_id / "outputs"
    run_submitted = (
        job.get("kaggle_submission_state") in {"submitting", "submitted"}
        or isinstance(job.get("kaggle_version"), int)
    )
    remote_terminal = False

    def update_phase(message: str) -> None:
        _write_job_update(
            job_id,
            owner_id,
            phase=message[:500],
        )

    def update_status(status: str, message: str) -> None:
        nonlocal run_submitted, remote_terminal
        run_submitted = True
        if status in {"retrieving", "failed"}:
            remote_terminal = True
        _write_job_update(
            job_id,
            owner_id,
            status=status,
            phase=message[:500],
            error=None,
        )

    def dataset_created(dataset_id: str) -> None:
        _write_job_update(
            job_id,
            owner_id,
            kaggle_dataset_id=dataset_id,
            kaggle_submission_state="dataset_ready",
        )

    def submission_started() -> None:
        nonlocal run_submitted
        run_submitted = True
        _write_job_update(
            job_id,
            owner_id,
            status="queued",
            phase="Submitting the versioned Kaggle execution.",
            kaggle_submission_state="submitting",
        )

    def run_submitted_callback(kernel_ref: str, version: int) -> None:
        nonlocal run_submitted
        run_submitted = True
        job["kaggle_kernel_ref"] = kernel_ref
        job["kaggle_version"] = version
        _write_job_update(
            job_id,
            owner_id,
            status="queued",
            phase="Kaggle accepted the versioned execution.",
            kaggle_kernel_ref=kernel_ref,
            kaggle_version=version,
            kaggle_submission_state="submitted",
            kaggle_submitted_at=_now(),
        )

    try:
        provider = provider or _provider_for_workspace(owner_id)
        if provider is None:
            raise KaggleJobError("Connect a Kaggle account before starting generation.")
        if not resume:
            _write_job_update(
                job_id,
                owner_id,
                status="preparing",
                phase="Preparing private Kaggle job input.",
                error=None,
            )
        else:
            update_phase("Resuming the saved Kaggle execution.")

        if resume and job.get("kaggle_submission_state") == "submitted":
            with KAGGLE_WORKER_LOCK:
                result = provider.resume(
                    job,
                    output_dir,
                    update_phase,
                    update_status,
                )
            remote_terminal = True
        else:
            if resume and job.get("kaggle_submission_state") not in {
                "not_started",
                "dataset_ready",
            }:
                run_submitted = True
                raise KaggleJobError(
                    "The Kaggle submission was interrupted before its exact version "
                    "could be saved. It will not be submitted again automatically.",
                    run_may_be_active=True,
                )
            if reference_path is None:
                profile_id = job.get("voice_profile_id")
                profile = (
                    SUPABASE.get_voice_profile(profile_id, owner_id)
                    if SUPABASE.enabled and isinstance(profile_id, str)
                    else None
                )
                if not profile:
                    raise KaggleJobError(
                        "The saved voice profile required to resume this job is unavailable."
                    )
                reference_path = DATA_DIR / "jobs" / job_id / "reference.wav"
                reference_path.parent.mkdir(parents=True, exist_ok=True)
                reference_path.write_bytes(
                    SUPABASE.download_private_object(
                        VOICE_BUCKET, profile["storage_path"]
                    )
                )
            with KAGGLE_WORKER_LOCK:
                result = provider.run(
                    job,
                    reference_path,
                    output_dir,
                    update_phase,
                    existing_dataset_id=(
                        job.get("kaggle_dataset_id")
                        if resume and job.get("kaggle_submission_state") == "dataset_ready"
                        else None
                    ),
                    on_dataset_created=dataset_created,
                    on_submission_started=submission_started,
                    on_submitted=run_submitted_callback,
                    on_status=update_status,
                )
                remote_terminal = True
        audio_path = DATA_DIR / "jobs" / job_id / "generated.wav"
        audio_path.parent.mkdir(parents=True, exist_ok=True)
        audio_path.write_bytes(result.audio_path.read_bytes())
        metrics_json = json.dumps(result.metrics)
        if SUPABASE.enabled:
            audio_object_path = (
                f"{owner_id}/{job['project_id']}/{job_id}/generated.wav"
            )
            SUPABASE.upload_private_object(
                "generated-audio",
                audio_object_path,
                audio_path.read_bytes(),
                "audio/wav",
            )
            SUPABASE.create_generated_audio(
                {
                    "owner_id": None,
                    "workspace_id": owner_id,
                    "project_id": job["project_id"],
                    "job_id": job_id,
                    "storage_path": audio_object_path,
                    "format": "wav",
                    "mime_type": "audio/wav",
                    "duration_seconds": result.metrics.get(
                        "audio_duration_seconds"
                    ),
                    "sample_rate": result.metrics.get("audio_sample_rate"),
                    "file_size_bytes": audio_path.stat().st_size,
                },
                upsert=True,
            )
        _write_job_update(
            job_id,
            owner_id,
            status="completed",
            phase="Narration ready.",
            output_path=str(audio_path),
            metrics_json=metrics_json,
            warning=result.warning,
            error=None,
        )
        dataset_id = job.get("kaggle_dataset_id")
        if isinstance(dataset_id, str) and dataset_id:
            cleanup_warning = provider.cleanup_dataset(dataset_id)
            if cleanup_warning:
                _write_job_update(job_id, owner_id, warning=cleanup_warning)
            else:
                _write_job_update(job_id, owner_id, kaggle_dataset_id=None)
    except Exception as exc:
        warning = None
        if isinstance(exc, KaggleJobError) and exc.retained_dataset_id:
            warning = (
                "The private Kaggle input dataset was retained because its "
                "WAV was not confirmed saved in Mixam. Do not remove it while "
                f"Kaggle may still be running: {exc.retained_dataset_id}"
            )
        elif isinstance(job.get("kaggle_dataset_id"), str):
            warning = (
                "The private Kaggle input dataset was retained because audio "
                "was not confirmed in storage: "
                f"{job['kaggle_dataset_id']}"
            )
        logger.exception("Generation job %s failed.", job_id)
        try:
            if not SUPABASE.enabled or not run_submitted or remote_terminal:
                _write_job_update(
                    job_id,
                    owner_id,
                    status="failed",
                    phase="Generation failed.",
                    error=str(exc)[:2000],
                    warning=warning,
                )
            else:
                _write_job_update(
                    job_id,
                    owner_id,
                    phase="Kaggle is not confirmed terminal; this job remains reserved "
                    "and can resume after a backend restart.",
                    error=str(exc)[:2000],
                    warning=warning,
                )
        except Exception:
            logger.exception("Could not persist failure state for job %s.", job_id)
    finally:
        if SUPABASE.enabled and (not run_submitted or remote_terminal):
            try:
                SUPABASE.release_kaggle_lease(owner_id, job_id)
            except Exception:
                logger.exception("Could not release Kaggle lease for job %s.", job_id)
        if reference_path is not None:
            try:
                reference_path.unlink(missing_ok=True)
            except OSError:
                logger.warning("Could not remove staged reference for job %s.", job_id)


@app.get("/api/health")
def health() -> dict[str, Any]:
    token_configured = kaggle_token_configured(
        os.environ.get("KAGGLE_API_TOKEN", "").strip()
    )
    return {
        "status": "ready",
        "mode": "supabase" if SUPABASE.enabled else "local-development",
        "provider": "Kaggle one-shot notebook",
        "generationAvailable": token_configured,
        "supabaseConfigured": SUPABASE.enabled,
        "note": (
            "Kaggle runs are on-demand jobs, not a persistent inference server."
        ),
    }


@app.get("/guide", response_class=PlainTextResponse)
def setup_guide() -> PlainTextResponse:
    guide_path = ROOT / "mixam-guide.md"
    if not guide_path.is_file():
        raise HTTPException(status_code=404, detail="The setup guide is not available.")
    return PlainTextResponse(
        guide_path.read_text(encoding="utf-8"),
        headers={"Content-Disposition": "inline; filename=mixam-guide.md"},
    )


@app.get("/api/config")
def public_config() -> dict[str, Any]:
    token_configured = kaggle_token_configured(
        os.environ.get("KAGGLE_API_TOKEN", "").strip()
    )
    return {
        "supabase": SUPABASE.public_config(),
        "localMode": not SUPABASE.enabled,
        "generationAvailable": token_configured,
        "provider": "Kaggle",
    }


@app.get("/api/projects")
async def list_projects(owner_id: str = Depends(_current_owner)) -> list[dict[str, Any]]:
    if SUPABASE.enabled:
        projects = SUPABASE.list_projects(owner_id)
        if not projects:
            projects = [
                SUPABASE.create_project(
                    {
                        "owner_id": None,
                        "workspace_id": owner_id,
                        "name": "My first narration",
                    }
                )
            ]
        for project in projects:
            STORE.save_project(project)
        return projects

    projects = STORE.list_projects(owner_id)
    if not projects:
        project = {
            "id": str(uuid.uuid4()),
            "owner_id": owner_id,
            "name": "My first narration",
            "created_at": _now(),
        }
        STORE.save_project(project)
        projects = [project]
    return projects


@app.post("/api/projects")
async def create_project(
    payload: dict[str, Any], owner_id: str = Depends(_current_owner)
) -> dict[str, Any]:
    name = payload.get("name")
    if not isinstance(name, str) or not name.strip() or len(name) > 100:
        raise HTTPException(status_code=422, detail="Project name must be 1-100 characters.")
    project = (
        SUPABASE.create_project(
            {
                "owner_id": None,
                "workspace_id": owner_id,
                "name": name.strip(),
            }
        )
        if SUPABASE.enabled
        else {
            "id": str(uuid.uuid4()),
            "owner_id": owner_id,
            "name": name.strip(),
            "created_at": _now(),
        }
    )
    STORE.save_project(project)
    return project


@app.get("/api/voices")
async def list_voice_profiles(
    workspace_id: str = Depends(_current_owner),
) -> list[dict[str, Any]]:
    profiles = (
        SUPABASE.list_voice_profiles(workspace_id)
        if SUPABASE.enabled
        else STORE.list_voice_profiles(workspace_id)
    )
    return [_public_voice_profile(profile) for profile in profiles]


@app.post("/api/voices", status_code=201)
async def save_voice_profile(
    name: str = Form(...),
    transcript: str = Form(...),
    reference_audio: UploadFile = File(...),
    workspace_id: str = Depends(_current_owner),
) -> dict[str, Any]:
    clean_name = name.strip()
    clean_transcript = transcript.strip()
    if not clean_name or len(clean_name) > 100:
        raise HTTPException(status_code=422, detail="Voice name must be 1-100 characters.")
    if not clean_transcript or len(clean_transcript) > 2000:
        raise HTTPException(
            status_code=422,
            detail="Reference transcript must contain 1-2000 characters.",
        )
    if not reference_audio.filename or Path(reference_audio.filename).suffix.casefold() != ".wav":
        raise HTTPException(status_code=415, detail="Upload or record a PCM WAV file.")
    audio_bytes = await reference_audio.read(MAX_REFERENCE_BYTES + 1)
    audio_metadata = _inspect_wav(audio_bytes)
    profile_id = str(uuid.uuid4())
    storage_path = f"{workspace_id}/voices/{profile_id}.wav"
    created_at = _now()
    metadata = {
        **audio_metadata,
        "mime_type": "audio/wav",
    }
    profile = {
        "id": profile_id,
        "workspace_id": workspace_id,
        "name": clean_name,
        "transcript": clean_transcript,
        "storage_path": storage_path,
        "duration_seconds": audio_metadata["duration_seconds"],
        "sample_rate": audio_metadata["sample_rate"],
        "channels": audio_metadata["channels"],
        "file_size_bytes": len(audio_bytes),
        "metadata": metadata,
        "created_at": created_at,
    }

    if SUPABASE.enabled:
        uploaded = False
        try:
            SUPABASE.upload_private_object(
                VOICE_BUCKET, storage_path, audio_bytes, "audio/wav"
            )
            uploaded = True
            saved = SUPABASE.create_voice_profile(
                {key: value for key, value in profile.items() if key != "created_at"}
            )
            return _public_voice_profile(saved)
        except Exception as exc:
            if uploaded:
                try:
                    SUPABASE.delete_private_object(VOICE_BUCKET, storage_path)
                except Exception:
                    logger.exception("Could not clean up an unregistered voice recording.")
            logger.exception("Could not save voice profile.")
            raise HTTPException(
                status_code=502, detail="Could not save the voice profile securely."
            ) from exc

    local_path = DATA_DIR / "workspaces" / workspace_id / "voices" / f"{profile_id}.wav"
    local_path.parent.mkdir(parents=True, exist_ok=True)
    local_path.write_bytes(audio_bytes)
    profile["storage_path"] = str(local_path)
    profile["metadata_json"] = json.dumps(metadata)
    STORE.save_voice_profile(profile)
    return _public_voice_profile(profile)


@app.get("/api/voices/{profile_id}/audio")
async def get_voice_profile_audio(
    profile_id: str,
    workspace_id: str = Depends(_current_owner),
) -> Response:
    profile = (
        SUPABASE.get_voice_profile(profile_id, workspace_id)
        if SUPABASE.enabled
        else STORE.get_voice_profile(profile_id, workspace_id)
    )
    if not profile:
        raise HTTPException(status_code=404, detail="Voice profile not found.")
    if SUPABASE.enabled:
        return RedirectResponse(
            SUPABASE.signed_object_url(VOICE_BUCKET, profile["storage_path"]),
            status_code=307,
        )
    path = Path(profile["storage_path"])
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Voice recording file is missing.")
    return FileResponse(path, media_type="audio/wav", filename=f"{profile_id}.wav")


@app.delete("/api/voices/{profile_id}", status_code=204)
async def delete_voice_profile(
    profile_id: str,
    workspace_id: str = Depends(_current_owner),
) -> Response:
    profile = (
        SUPABASE.get_voice_profile(profile_id, workspace_id)
        if SUPABASE.enabled
        else STORE.get_voice_profile(profile_id, workspace_id)
    )
    if not profile:
        raise HTTPException(status_code=404, detail="Voice profile not found.")
    if SUPABASE.enabled:
        SUPABASE.delete_voice_profile(profile_id, workspace_id)
        try:
            SUPABASE.delete_private_object(VOICE_BUCKET, profile["storage_path"])
        except Exception as exc:
            logger.exception("Voice profile was removed but its private object cleanup failed.")
            raise HTTPException(
                status_code=502,
                detail="Voice profile was removed, but its private audio needs cleanup.",
            ) from exc
    else:
        STORE.delete_voice_profile(profile_id, workspace_id)
        Path(profile["storage_path"]).unlink(missing_ok=True)
    return Response(status_code=204)


@app.get("/api/jobs")
async def list_jobs(owner_id: str = Depends(_current_owner)) -> list[dict[str, Any]]:
    jobs = (
        SUPABASE.list_jobs(owner_id)
        if SUPABASE.enabled
        else STORE.list_jobs(owner_id)
    )
    jobs = [_reconcile_manual_job(job, owner_id) for job in jobs]
    return [_public_job(job) for job in jobs]


@app.post("/api/jobs", status_code=202)
async def create_job(
    background_tasks: BackgroundTasks,
    project_id: str = Form(...),
    voice_profile_id: str = Form(...),
    script: str = Form(...),
    consent_to_kaggle: str = Form(...),
    owner_id: str = Depends(_current_owner),
    mode: str = Form(default="automatic"),
) -> dict[str, Any]:
    if consent_to_kaggle.casefold() != "true":
        raise HTTPException(
            status_code=400,
            detail="Consent is required to send the voice sample to Kaggle for generation.",
        )
    if mode not in {"automatic", "manual"}:
        raise HTTPException(status_code=422, detail="Choose a supported Kaggle run mode.")
    project = (
        SUPABASE.get_project(project_id, owner_id)
        if SUPABASE.enabled
        else STORE.get_project(project_id, owner_id)
    )
    if not project:
        raise HTTPException(status_code=404, detail="Select a valid Mixam project.")
    voice_profile = (
        SUPABASE.get_voice_profile(voice_profile_id, owner_id)
        if SUPABASE.enabled
        else STORE.get_voice_profile(voice_profile_id, owner_id)
    )
    if not voice_profile:
        raise HTTPException(status_code=404, detail="Select a saved voice profile.")
    clean_script = script.strip()
    if not clean_script or len(clean_script) > MAX_SCRIPT_CHARACTERS:
        raise HTTPException(
            status_code=422,
            detail=(
                "Narration must contain 1-"
                f"{MAX_SCRIPT_CHARACTERS:,} characters."
            ),
        )
    try:
        provider = _provider_for_workspace(owner_id)
    except Exception as exc:
        logger.exception("Could not verify this account's Kaggle connection.")
        raise HTTPException(
            status_code=503, detail="Could not verify the connected Kaggle account."
        ) from exc
    if provider is None:
        raise HTTPException(
            status_code=503,
            detail="Connect a Kaggle account before starting a generation.",
        )
    if SUPABASE.enabled:
        try:
            lease = SUPABASE.get_kaggle_lease(owner_id)
            active_jobs = SUPABASE.list_active_jobs(owner_id)
        except Exception as exc:
            logger.exception("Could not verify Kaggle job availability.")
            raise HTTPException(
                status_code=503,
                detail="Kaggle job tracking is unavailable; apply the Phase 1 database migration.",
            ) from exc
        if lease.get("job_id") or active_jobs:
            raise HTTPException(
                status_code=409,
                detail="A previous job for this account is still active. Resolve it before starting another.",
            )

    job_id = uuid.uuid4().hex
    script_id = str(uuid.uuid4())
    created_at = _now()
    reference_text = voice_profile["transcript"]
    job = {
        "id": job_id,
        "owner_id": owner_id,
        "workspace_id": owner_id,
        "project_id": project_id,
        "voice_profile_id": voice_profile_id,
        "script_id": script_id,
        "kaggle_username": provider.username,
        "status": "queued",
        "phase": "Waiting for the Kaggle worker.",
        "script": clean_script,
        "reference_text": reference_text,
        "language": "English",
        "kaggle_submission_state": (
            "manual_preparing" if mode == "manual" else "not_started"
        ),
        "created_at": created_at,
        "updated_at": created_at,
    }
    signed_upload_url = None
    if mode == "manual" and SUPABASE.enabled:
        try:
            signed_upload_url = SUPABASE.create_signed_upload_url(
                "generated-audio", _manual_audio_object_path(job)
            )
        except Exception as exc:
            logger.exception("Could not create a job-scoped audio upload capability.")
            raise HTTPException(
                status_code=503,
                detail="Could not prepare secure audio upload for this job.",
            ) from exc
    job_dir = DATA_DIR / "jobs" / job_id
    job_dir.mkdir(parents=True, exist_ok=False)
    reference_path = job_dir / "reference.wav"
    try:
        if SUPABASE.enabled:
            audio_bytes = SUPABASE.download_private_object(
                VOICE_BUCKET, voice_profile["storage_path"]
            )
        else:
            audio_bytes = Path(voice_profile["storage_path"]).read_bytes()
        reference_path.write_bytes(audio_bytes)
    except Exception as exc:
        shutil.rmtree(job_dir, ignore_errors=True)
        logger.exception("Could not stage the selected saved voice profile.")
        raise HTTPException(
            status_code=502, detail="Could not read the selected voice profile."
        ) from exc

    script_record = {
        "id": script_id,
        "workspace_id": owner_id,
        "owner_id": None,
        "project_id": project_id,
        "title": "Narration",
        "content": clean_script,
        "language": "English",
    }
    if SUPABASE.enabled:
        try:
            SUPABASE.create_script(script_record)
            SUPABASE.create_job(job)
        except Exception as exc:
            try:
                SUPABASE.delete_script(script_id, owner_id)
            except Exception:
                logger.exception("Could not clean up an unreferenced narration script.")
            reference_path.unlink(missing_ok=True)
            logger.exception("Could not create the Supabase generation job.")
            raise HTTPException(
                status_code=502, detail="Could not create the generation job."
            ) from exc
        try:
            claimed = SUPABASE.claim_kaggle_lease(owner_id, job_id)
        except Exception as exc:
            logger.exception("Could not claim the shared Kaggle execution slot.")
            raise HTTPException(
                status_code=503,
                detail="Could not reserve the Kaggle worker; the saved job can be recovered after restart.",
            ) from exc
        if not claimed:
            _write_job_update(
                job_id,
                owner_id,
                status="failed",
                phase="Another job claimed the Kaggle worker.",
                error="Another generation job is already using the shared Kaggle notebook.",
            )
            raise HTTPException(
                status_code=409,
                detail="Another generation job claimed the Kaggle worker. Try again after it finishes.",
            )

    try:
        if not SUPABASE.enabled:
            STORE.create_job(job)
    except LocalWorkerBusyError as exc:
        reference_path.unlink(missing_ok=True)
        shutil.rmtree(job_dir, ignore_errors=True)
        raise HTTPException(
            status_code=409,
            detail="A previous Kaggle job is still active. Finish it before starting another.",
        ) from exc
    except sqlite3.Error as exc:
        reference_path.unlink(missing_ok=True)
        logger.exception("Could not persist local generation job.")
        raise HTTPException(status_code=500, detail="Could not create the generation job.") from exc

    if mode == "manual":
        background_tasks.add_task(
            _prepare_manual_job, job, reference_path, signed_upload_url, provider
        )
    else:
        background_tasks.add_task(_process_job, job, reference_path, provider)
    return _public_job(job)


@app.get("/api/jobs/{job_id}")
async def get_job(job_id: str, owner_id: str = Depends(_current_owner)) -> dict[str, Any]:
    job = (
        SUPABASE.get_job(job_id, owner_id)
        if SUPABASE.enabled
        else STORE.get_job(job_id, owner_id)
    )
    if not job:
        raise HTTPException(status_code=404, detail="Generation job not found.")
    job = _reconcile_manual_job(job, owner_id)
    cached = STORE.get_job(job_id, owner_id)
    if cached:
        job["output_path"] = cached.get("output_path")
        job["warning"] = job.get("warning") or cached.get("warning")
    return _public_job(job)


@app.post("/api/jobs/{job_id}/retry-check")
async def retry_manual_job_check(
    job_id: str, owner_id: str = Depends(_current_owner)
) -> dict[str, Any]:
    if not SUPABASE.enabled:
        raise HTTPException(
            status_code=503, detail="Retry check requires the configured Supabase backend."
        )
    job = SUPABASE.get_job(job_id, owner_id)
    if not job:
        raise HTTPException(status_code=404, detail="Generation job not found.")
    if (
        job.get("status") != "queued"
        or job.get("kaggle_submission_state") != "manual_preparing"
        or not isinstance(job.get("kaggle_dataset_id"), str)
    ):
        raise HTTPException(
            status_code=409,
            detail="This job is not waiting for a manual Kaggle check.",
        )

    try:
        lease = SUPABASE.get_kaggle_lease(owner_id)
    except Exception as exc:
        if _is_transient_network_error(exc):
            raise HTTPException(
                status_code=503,
                detail="Connection problem checking the worker reservation. Retry check again.",
            ) from exc
        raise HTTPException(
            status_code=502, detail="Could not check this account's Kaggle job reservation."
        ) from exc
    if lease.get("job_id") != job_id:
        raise HTTPException(
            status_code=409,
            detail="This job no longer holds the Kaggle worker reservation.",
        )

    try:
        provider = _provider_for_workspace(owner_id)
    except Exception as exc:
        raise HTTPException(
            status_code=503, detail="Could not verify the connected Kaggle account."
        ) from exc
    if provider is None:
        raise HTTPException(
            status_code=503, detail="Connect a Kaggle account to retry this check."
        )

    with KAGGLE_WORKER_LOCK:
        try:
            kernel_ref = provider.verify_manual_job(job)
        except Exception as exc:
            if _is_transient_network_error(exc):
                message = (
                    "A temporary connection problem interrupted Kaggle verification. "
                    "The existing dataset is kept; tap Retry check again."
                )
                try:
                    _write_job_update(
                        job_id,
                        owner_id,
                        status="queued",
                        phase="Kaggle check paused. Tap Retry check to continue.",
                        error=message,
                        kaggle_submission_state="manual_preparing",
                    )
                except Exception:
                    logger.exception(
                        "Could not persist retryable Kaggle check state for job %s.",
                        job_id,
                    )
                raise HTTPException(status_code=503, detail=message) from exc
            if not isinstance(exc, KaggleJobError):
                raise
            message = (
                "Kaggle verification did not match this job. The private dataset "
                "was kept; create a new job after checking its inputs."
            )
            try:
                _write_job_update(
                    job_id,
                    owner_id,
                    status="failed",
                    phase="Kaggle verification failed.",
                    error=message,
                    kaggle_submission_state="manual_failed",
                )
                SUPABASE.release_kaggle_lease(owner_id, job_id)
            except Exception as save_error:
                logger.exception(
                    "Could not save manual verification failure for job %s.",
                    job_id,
                )
                raise HTTPException(
                    status_code=503,
                    detail="Could not safely save the verification result. Retry check again.",
                ) from save_error
            raise HTTPException(status_code=422, detail=message) from exc

        try:
            _write_job_update(
                job_id,
                owner_id,
                kaggle_kernel_ref=kernel_ref,
                kaggle_submission_state="manual_ready",
                phase="Ready for Kaggle. Open Kaggle and click Run All when you are ready.",
                error=None,
            )
        except Exception as exc:
            if _is_transient_network_error(exc):
                message = (
                    "Kaggle verification passed, but saving the result failed. "
                    "The job and dataset are kept; tap Retry check again."
                )
                try:
                    _write_job_update(
                        job_id,
                        owner_id,
                        status="queued",
                        phase="Kaggle check paused. Tap Retry check to continue.",
                        error=message,
                        kaggle_submission_state="manual_preparing",
                    )
                except Exception:
                    logger.exception(
                        "Could not persist retryable save state for job %s.", job_id
                    )
                raise HTTPException(status_code=503, detail=message) from exc
            raise HTTPException(
                status_code=502, detail="Could not save the Kaggle verification result."
            ) from exc

    job.update(
        {
            "kaggle_kernel_ref": kernel_ref,
            "kaggle_submission_state": "manual_ready",
            "phase": "Ready for Kaggle. Open Kaggle and click Run All when you are ready.",
            "error": None,
            "updated_at": _now(),
        }
    )
    return _public_job(job)


@app.post("/api/jobs/{job_id}/started")
async def mark_manual_job_started(
    job_id: str, owner_id: str = Depends(_current_owner)
) -> dict[str, Any]:
    job = (
        SUPABASE.get_job(job_id, owner_id)
        if SUPABASE.enabled
        else STORE.get_job(job_id, owner_id)
    )
    if not job:
        raise HTTPException(status_code=404, detail="Generation job not found.")
    if job.get("kaggle_submission_state") != "manual_ready":
        raise HTTPException(
            status_code=409, detail="This job is not ready for manual Kaggle execution."
        )
    if job["status"] != "queued":
        raise HTTPException(
            status_code=409, detail="Only a queued manual job can be marked running."
        )
    _write_job_update(
        job_id,
        owner_id,
        status="running",
        phase="Run All started in Kaggle. Waiting for this job's WAV.",
        error=None,
    )
    job.update(
        {
            "status": "running",
            "phase": "Run All started in Kaggle. Waiting for this job's WAV.",
            "updated_at": _now(),
        }
    )
    return _public_job(job)


@app.post("/api/jobs/{job_id}/stopped")
async def mark_manual_run_stopped(
    job_id: str, owner_id: str = Depends(_current_owner)
) -> dict[str, Any]:
    job = (
        SUPABASE.get_job(job_id, owner_id)
        if SUPABASE.enabled
        else STORE.get_job(job_id, owner_id)
    )
    if not job:
        raise HTTPException(status_code=404, detail="Generation job not found.")
    if (
        job.get("kaggle_submission_state") != "manual_ready"
        or job["status"] != "running"
    ):
        raise HTTPException(
            status_code=409,
            detail="Only a running manual Kaggle job can be returned to the queue.",
        )
    phase = (
        "Kaggle run stopped. Job and dataset retained; retry Run All or upload its WAV."
    )
    _write_job_update(
        job_id,
        owner_id,
        status="queued",
        phase=phase,
        error=None,
    )
    job.update({"status": "queued", "phase": phase, "updated_at": _now()})
    return _public_job(job)


@app.post("/api/jobs/{job_id}/upload-audio")
async def upload_manual_job_audio(
    job_id: str,
    audio: UploadFile = File(...),
    owner_id: str = Depends(_current_owner),
) -> dict[str, Any]:
    job = (
        SUPABASE.get_job(job_id, owner_id)
        if SUPABASE.enabled
        else STORE.get_job(job_id, owner_id)
    )
    if not job:
        raise HTTPException(status_code=404, detail="Generation job not found.")
    if job.get("kaggle_submission_state") != "manual_ready":
        raise HTTPException(
            status_code=409, detail="This job is not set up for manual Kaggle output."
        )
    if job["status"] not in {"queued", "running"}:
        raise HTTPException(
            status_code=409, detail="Audio can only be uploaded to an active manual job."
        )
    if not audio.filename or not audio.filename.lower().endswith(".wav"):
        raise HTTPException(status_code=422, detail="Choose a WAV file.")
    content = await audio.read(MAX_GENERATED_AUDIO_BYTES + 1)
    metrics = _inspect_generated_wav(content)
    with KAGGLE_WORKER_LOCK:
        if SUPABASE.enabled:
            object_path = _manual_audio_object_path(job)
            existing = SUPABASE.download_private_object_if_exists(
                "generated-audio", object_path
            )
            if existing is not None:
                try:
                    _inspect_generated_wav(existing)
                except HTTPException:
                    SUPABASE.upload_private_object(
                        "generated-audio",
                        object_path,
                        content,
                        "audio/wav",
                        upsert=True,
                    )
                else:
                    job = _finish_manual_job(job, existing)
                    return _public_job(job)
            else:
                SUPABASE.upload_private_object(
                    "generated-audio",
                    object_path,
                    content,
                    "audio/wav",
                    upsert=False,
                )
        job = _finish_manual_job(job, content)
    job["metrics"] = metrics
    return _public_job(job)


@app.post("/api/jobs/{job_id}/fail")
async def fail_stale_job(
    job_id: str, owner_id: str = Depends(_current_owner)
) -> dict[str, Any]:
    if not SUPABASE.enabled:
        raise HTTPException(
            status_code=503,
            detail="Safe failure requires persisted Kaggle run tracking.",
        )
    job = SUPABASE.get_job(job_id, owner_id)
    if not job:
        raise HTTPException(status_code=404, detail="Generation job not found.")
    if job["status"] not in ACTIVE_JOB_STATUSES:
        raise HTTPException(
            status_code=409, detail="Only an active generation job can be marked failed."
        )
    if not _public_job(job)["canMarkFailed"]:
        raise HTTPException(
            status_code=409,
            detail="This job is not old enough to mark failed, or it has no exact Kaggle version.",
        )

    kernel_ref = job.get("kaggle_kernel_ref")
    version = job.get("kaggle_version")
    if not isinstance(kernel_ref, str) or not isinstance(version, int):
        raise HTTPException(
            status_code=409,
            detail="This job has no exact Kaggle version; refusing to release the worker.",
        )
    try:
        provider = _provider_for_workspace(owner_id)
        if provider is None:
            raise KaggleJobError("Connect a Kaggle account to check this run.")
        remote_state, _ = provider.get_run_state(kernel_ref, version)
    except Exception as exc:
        logger.warning(
            "Could not verify the stale Kaggle run state (%s).",
            type(exc).__name__,
        )
        raise HTTPException(
            status_code=503,
            detail="Kaggle status could not be verified; the worker remains reserved.",
        ) from exc
    if remote_state not in {"complete", "failed"}:
        raise HTTPException(
            status_code=409,
            detail="Kaggle has not confirmed this exact run is terminal; the worker remains reserved.",
        )

    failure_message = (
        f"Marked failed after the exact Kaggle version reached terminal state "
        f"({remote_state})."
    )
    try:
        marked = SUPABASE.fail_kaggle_job(job_id, owner_id, failure_message)
    except Exception as exc:
        logger.exception("Could not safely fail the stale generation job.")
        raise HTTPException(
            status_code=503, detail="Could not persist the failed job state."
        ) from exc
    if not marked:
        raise HTTPException(
            status_code=409,
            detail="The generation job changed while it was being checked.",
        )
    job.update(
        {
            "status": "failed",
            "phase": "Generation failed.",
            "error": failure_message,
            "updated_at": _now(),
        }
    )
    return _public_job(job)


@app.get("/api/jobs/{job_id}/audio", response_model=None)
async def get_job_audio(
    job_id: str, owner_id: str = Depends(_current_owner)
) -> Response:
    job = (
        SUPABASE.get_job(job_id, owner_id)
        if SUPABASE.enabled
        else STORE.get_job(job_id, owner_id)
    )
    if not job:
        raise HTTPException(status_code=404, detail="Generation job not found.")
    if job["status"] != "completed":
        raise HTTPException(status_code=409, detail="Generated narration is not ready.")
    if SUPABASE.enabled:
        object_path = f"{owner_id}/{job['project_id']}/{job_id}/generated.wav"
        return RedirectResponse(
            SUPABASE.signed_object_url("generated-audio", object_path),
            status_code=307,
        )
    audio_path = Path(job.get("output_path") or "")
    if not audio_path.is_file():
        raise HTTPException(status_code=404, detail="Generated audio file is missing.")
    return FileResponse(
        audio_path,
        media_type="audio/wav",
        filename=f"mixam-{job_id}.wav",
    )


@app.get("/api/jobs/{job_id}/logs", response_class=PlainTextResponse)
async def get_job_logs(
    job_id: str, owner_id: str = Depends(_current_owner)
) -> PlainTextResponse:
    job = (
        SUPABASE.get_job(job_id, owner_id)
        if SUPABASE.enabled
        else STORE.get_job(job_id, owner_id)
    )
    if not job:
        raise HTTPException(status_code=404, detail="Generation job not found.")
    output_dir = DATA_DIR / "jobs" / job_id / "outputs"
    log_files = sorted(output_dir.glob("*.log"))
    if not log_files:
        return PlainTextResponse(
            "No Kaggle execution log has been retrieved for this job yet.",
            status_code=404,
        )
    content = "\n\n".join(path.read_text(encoding="utf-8", errors="replace") for path in log_files)
    return PlainTextResponse(content)


