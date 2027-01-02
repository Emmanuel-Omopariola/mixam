from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import re
import time
import uuid
from typing import Any
from urllib.parse import quote, urljoin, urlsplit
from datetime import datetime, timezone

import httpx


class SupabaseGateway:
    def __init__(self) -> None:
        self.url = os.environ.get("SUPABASE_URL", "").strip().rstrip("/")
        self.anon_key = (
            os.environ.get("SUPABASE_PUBLISHABLE_KEY", "").strip()
            or os.environ.get("SUPABASE_ANON_KEY", "").strip()
        )
        self.service_key = (
            os.environ.get("SUPABASE_SECRET_KEY", "").strip()
            or os.environ.get("SUPABASE_SERVICE_ROLE_KEY", "").strip()
        )
        self.enabled = bool(self.url and self.anon_key and self.service_key)

    def public_config(self) -> dict[str, str | bool | None]:
        return {"enabled": self.enabled}

    def create_job_upload_capability(self, workspace_id: str, job_id: str) -> str:
        if not self.service_key:
            raise RuntimeError("Supabase is not configured for job uploads.")
        payload = f"mixam-job-upload-v1:{workspace_id}:{job_id}".encode("utf-8")
        signature = hmac.new(
            self.service_key.encode("utf-8"), payload, hashlib.sha256
        ).digest()
        return ".".join(
            base64.urlsafe_b64encode(value).decode("ascii").rstrip("=")
            for value in (payload, signature)
        )

    def verify_job_upload_capability(self, capability: str, job_id: str) -> str:
        if not self.service_key or not isinstance(capability, str):
            raise ValueError("Invalid job upload capability.")
        parts = capability.split(".")
        if len(parts) != 2:
            raise ValueError("Invalid job upload capability.")
        try:
            payload, supplied_signature = (
                base64.urlsafe_b64decode(part + "=" * (-len(part) % 4))
                for part in parts
            )
        except (ValueError, TypeError):
            raise ValueError("Invalid job upload capability.") from None
        expected_signature = hmac.new(
            self.service_key.encode("utf-8"), payload, hashlib.sha256
        ).digest()
        if not hmac.compare_digest(supplied_signature, expected_signature):
            raise ValueError("Invalid job upload capability.")
        try:
            version, workspace_id, capability_job_id = payload.decode(
                "utf-8"
            ).split(":", 2)
        except (UnicodeDecodeError, ValueError):
            raise ValueError("Invalid job upload capability.") from None
        if (
            version != "mixam-job-upload-v1"
            or not workspace_id
            or capability_job_id != job_id
        ):
            raise ValueError("Invalid job upload capability.")
        return workspace_id

    def verify_access_token(self, access_token: str) -> str:
        response = httpx.get(
            f"{self.url}/auth/v1/user",
            headers={
                "apikey": self.anon_key,
                "Authorization": f"Bearer {access_token}",
            },
            timeout=10,
        )
        if response.status_code != 200:
            raise PermissionError("Supabase access token is invalid or expired.")
        user_id = response.json().get("id")
        if not isinstance(user_id, str) or not user_id:
            raise PermissionError("Supabase did not return a valid user.")
        return user_id

    def _rest(
        self,
        method: str,
        table: str,
        *,
        params: dict[str, str] | None = None,
        payload: dict[str, Any] | None = None,
        prefer: str = "return=representation",
    ) -> Any:
        read_only = method.upper() == "GET"
        attempts = 3 if read_only else 1
        for attempt in range(attempts):
            try:
                response = httpx.request(
                    method,
                    f"{self.url}/rest/v1/{table}",
                    headers={
                        "apikey": self.service_key,
                        "Authorization": f"Bearer {self.service_key}",
                        "Content-Type": "application/json",
                        "Prefer": prefer,
                    },
                    params=params,
                    json=payload,
                    timeout=20,
                )
            except (httpx.NetworkError, httpx.TimeoutException):
                if not read_only or attempt + 1 == attempts:
                    raise
                time.sleep(0.4 * (attempt + 1))
                continue
            if not response.is_success:
                if read_only and (
                    response.status_code == 429 or response.status_code >= 500
                ) and attempt + 1 < attempts:
                    time.sleep(0.4 * (attempt + 1))
                    continue
                raise RuntimeError(
                    f"Supabase database request failed with HTTP {response.status_code}."
                )
            if not response.content:
                return None
            return response.json()
        raise RuntimeError("Supabase database read failed after retries.")

    def list_projects(self, owner_id: str) -> list[dict[str, Any]]:
        rows = self._rest(
            "GET",
            "projects",
            params={
                "workspace_id": f"eq.{owner_id}",
                "select": "id,workspace_id,name,created_at",
                "order": "created_at.asc",
            },
        )
        return [self._project_row(row) for row in rows]

    @staticmethod
    def _project_row(row: dict[str, Any]) -> dict[str, Any]:
        return {**row, "owner_id": row.get("workspace_id")}

    def create_project(self, project: dict[str, Any]) -> dict[str, Any]:
        rows = self._rest("POST", "projects", payload=project)
        if not isinstance(rows, list) or not rows:
            raise RuntimeError("Supabase did not return the created project.")
        return self._project_row(rows[0])

    def get_project(self, project_id: str, workspace_id: str) -> dict[str, Any] | None:
        rows = self._rest(
            "GET",
            "projects",
            params={
                "id": f"eq.{project_id}",
                "workspace_id": f"eq.{workspace_id}",
                "select": "id,workspace_id,name,created_at",
                "limit": "1",
            },
        )
        return self._project_row(rows[0]) if rows else None

    def ensure_default_workspace(self) -> dict[str, Any]:
        rows = self._rest(
            "GET",
            "workspaces",
            params={
                "slug": "eq.mixam-personal",
                "select": "id,slug,name,created_at",
                "limit": "1",
            },
        )
        if rows:
            return rows[0]
        try:
            created = self._rest(
                "POST",
                "workspaces",
                payload={"slug": "mixam-personal", "name": "My Mixam workspace"},
            )
            if created:
                return created[0]
        except RuntimeError:
            rows = self._rest(
                "GET",
                "workspaces",
                params={
                    "slug": "eq.mixam-personal",
                    "select": "id,slug,name,created_at",
                    "limit": "1",
                },
            )
            if rows:
                return rows[0]
            raise
        rows = self._rest(
            "GET",
            "workspaces",
            params={
                "slug": "eq.mixam-personal",
                "select": "id,slug,name,created_at",
                "limit": "1",
            },
        )
        if not rows:
            raise RuntimeError("Could not create the default Mixam workspace.")
        return rows[0]

    def list_access_codes(self) -> list[dict[str, Any]]:
        return self._rest(
            "GET",
            "workspace_access_codes",
            params={
                "enabled": "eq.true",
                "revoked_at": "is.null",
                "select": "id,workspace_id,salt,code_hash",
                "limit": "100",
            },
        )

    def get_bootstrap_code(self, workspace_id: str) -> dict[str, Any] | None:
        rows = self._rest(
            "GET",
            "workspace_access_codes",
            params={
                "workspace_id": f"eq.{workspace_id}",
                "label": "eq.initial",
                "select": "id,workspace_id,salt,code_hash",
                "limit": "1",
            },
        )
        return rows[0] if rows else None

    def save_bootstrap_code(
        self, workspace_id: str, salt: str, code_hash: str
    ) -> None:
        self._rest(
            "POST",
            "workspace_access_codes",
            params={"on_conflict": "workspace_id,label"},
            payload={
                "workspace_id": workspace_id,
                "label": "initial",
                "salt": salt,
                "code_hash": code_hash,
                "enabled": True,
                "revoked_at": None,
            },
            prefer="resolution=merge-duplicates,return=representation",
        )

    def get_workspace(self, workspace_id: str) -> dict[str, Any] | None:
        rows = self._rest(
            "GET",
            "workspaces",
            params={
                "id": f"eq.{workspace_id}",
                "select": "id,name,slug,created_at",
                "limit": "1",
            },
        )
        return rows[0] if rows else None

    def get_account(self, workspace_id: str) -> dict[str, Any] | None:
        rows = self._rest(
            "GET",
            "workspace_accounts",
            params={
                "workspace_id": f"eq.{workspace_id}",
                "deleted_at": "is.null",
                "select": "workspace_id,display_name,code_salt,code_hash,hash_algorithm,setup_required,is_owner,kaggle_username,deleted_at,disabled_at,last_active_at",
                "limit": "1",
            },
        )
        return rows[0] if rows else None

    def get_account_record(self, workspace_id: str) -> dict[str, Any] | None:
        rows = self._rest(
            "GET",
            "workspace_accounts",
            params={
                "workspace_id": f"eq.{workspace_id}",
                "select": "workspace_id,display_name,code_salt,code_hash,hash_algorithm,setup_required,is_owner,kaggle_username,deleted_at,disabled_at,last_active_at",
                "limit": "1",
            },
        )
        return rows[0] if rows else None

    def get_owner_account_record(self) -> dict[str, Any] | None:
        rows = self._rest(
            "GET",
            "workspace_accounts",
            params={
                "is_owner": "eq.true",
                "select": "workspace_id,display_name,code_salt,code_hash,hash_algorithm,setup_required,is_owner,kaggle_username,deleted_at,disabled_at,last_active_at",
                "limit": "1",
            },
        )
        return rows[0] if rows else None

    def get_account_by_name(self, display_name: str) -> dict[str, Any] | None:
        rows = self._rest(
            "GET",
            "workspace_accounts",
            params={
                "display_name": f"eq.{display_name}",
                "deleted_at": "is.null",
                "select": "workspace_id,display_name,code_salt,code_hash,hash_algorithm,setup_required,is_owner,kaggle_username,deleted_at,disabled_at,last_active_at",
                "limit": "1",
            },
        )
        return rows[0] if rows else None

    def list_owner_accounts(self) -> list[dict[str, Any]]:
        accounts: list[dict[str, Any]] = []
        offset = 0
        page_size = 1000
        while True:
            rows = self._rest(
                "GET",
                "workspace_accounts",
                params={
                    "deleted_at": "is.null",
                    "select": "workspace_id,display_name,is_owner,created_at,last_active_at,kaggle_username,disabled_at",
                    "order": "created_at.asc",
                    "limit": str(page_size),
                    "offset": str(offset),
                },
            )
            accounts.extend(rows)
            if len(rows) < page_size:
                return accounts
            offset += page_size

    def list_owner_workspace_ids(self, table: str) -> list[str]:
        if table not in {"voice_profiles", "generation_jobs"}:
            raise ValueError("Unsupported owner count table.")
        values: list[str] = []
        offset = 0
        page_size = 1000
        while True:
            rows = self._rest(
                "GET",
                table,
                params={
                    "select": "workspace_id",
                    "order": "workspace_id.asc",
                    "limit": str(page_size),
                    "offset": str(offset),
                },
            )
            values.extend(
                row["workspace_id"]
                for row in rows
                if isinstance(row.get("workspace_id"), str)
            )
            if len(rows) < page_size:
                return values
            offset += page_size

    def list_owner_recent_jobs(self, limit: int = 30) -> list[dict[str, Any]]:
        return self._rest(
            "GET",
            "generation_jobs",
            params={
                "select": "id,workspace_id,status,phase,error_message,created_at,updated_at",
                "order": "created_at.desc",
                "limit": str(max(1, min(limit, 100))),
            },
        )

    def list_kaggle_credential_workspace_ids(self) -> set[str]:
        workspace_ids: set[str] = set()
        offset = 0
        page_size = 1000
        while True:
            rows = self._rest(
                "GET",
                "workspace_kaggle_credentials",
                params={
                    "select": "workspace_id",
                    "order": "workspace_id.asc",
                    "limit": str(page_size),
                    "offset": str(offset),
                },
            )
            workspace_ids.update(
                row["workspace_id"]
                for row in rows
                if isinstance(row.get("workspace_id"), str)
            )
            if len(rows) < page_size:
                return workspace_ids
            offset += page_size

    def get_owner_setup_account(self) -> dict[str, Any] | None:
        rows = self._rest(
            "GET",
            "workspace_accounts",
            params={
                "is_owner": "eq.true",
                "setup_required": "eq.true",
                "deleted_at": "is.null",
                "select": "workspace_id,display_name,code_salt,code_hash,hash_algorithm,setup_required,is_owner,kaggle_username,deleted_at,disabled_at,last_active_at",
                "limit": "1",
            },
        )
        return rows[0] if rows else None

    def create_legacy_owner_account(
        self, workspace_id: str, salt: str, code_hash: str
    ) -> None:
        self._rest(
            "POST",
            "workspace_accounts",
            payload={
                "workspace_id": workspace_id,
                "code_salt": salt,
                "code_hash": code_hash,
                "hash_algorithm": "pbkdf2_sha256",
                "setup_required": True,
                "is_owner": True,
            },
        )

    def create_account(
        self, display_name: str, code_hash: str
    ) -> dict[str, Any]:
        workspace_id = str(uuid.uuid4())
        workspace = self._rest(
            "POST",
            "workspaces",
            payload={
                "id": workspace_id,
                "slug": f"mixam-{workspace_id}",
                "name": display_name,
            },
        )
        if not isinstance(workspace, list) or not workspace:
            raise RuntimeError("Supabase did not return the new workspace.")
        try:
            self._rest(
                "POST",
                "workspace_accounts",
                payload={
                    "workspace_id": workspace_id,
                    "display_name": display_name,
                    "code_hash": code_hash,
                    "hash_algorithm": "argon2id",
                    "setup_required": False,
                    "is_owner": False,
                },
            )
        except Exception as exc:
            try:
                self._rest(
                    "DELETE",
                    "workspaces",
                    params={"id": f"eq.{workspace_id}"},
                    prefer="return=minimal",
                )
            except Exception as cleanup_error:
                raise RuntimeError(
                    "Account creation failed and the unused workspace could not be removed."
                ) from cleanup_error
            raise
        return workspace[0]

    def update_account(
        self, workspace_id: str, fields: dict[str, Any]
    ) -> dict[str, Any] | None:
        rows = self._rest(
            "PATCH",
            "workspace_accounts",
            params={
                "workspace_id": f"eq.{workspace_id}",
                "deleted_at": "is.null",
            },
            payload=fields,
        )
        if not isinstance(rows, list) or not rows:
            return None
        return rows[0]

    def touch_account_activity(self, workspace_id: str, last_active_at: str) -> None:
        self._rest(
            "PATCH",
            "workspace_accounts",
            params={
                "workspace_id": f"eq.{workspace_id}",
                "deleted_at": "is.null",
            },
            payload={"last_active_at": last_active_at},
            prefer="return=minimal",
        )

    def update_workspace_name(self, workspace_id: str, name: str) -> None:
        self._rest(
            "PATCH",
            "workspaces",
            params={"id": f"eq.{workspace_id}"},
            payload={"name": name, "updated_at": datetime.now(timezone.utc).isoformat()},
            prefer="return=minimal",
        )

    def delete_initial_access_code(self, workspace_id: str) -> None:
        self._rest(
            "DELETE",
            "workspace_access_codes",
            params={
                "workspace_id": f"eq.{workspace_id}",
                "label": "eq.initial",
            },
            prefer="return=minimal",
        )

    def get_kaggle_credential(self, workspace_id: str) -> dict[str, Any] | None:
        rows = self._rest(
            "GET",
            "workspace_kaggle_credentials",
            params={
                "workspace_id": f"eq.{workspace_id}",
                "select": "workspace_id,encrypted_token,created_at,updated_at",
                "limit": "1",
            },
        )
        return rows[0] if rows else None

    def save_kaggle_credential(
        self, workspace_id: str, encrypted_token: str, username: str
    ) -> None:
        self._rest(
            "POST",
            "workspace_kaggle_credentials",
            params={"on_conflict": "workspace_id"},
            payload={
                "workspace_id": workspace_id,
                "encrypted_token": encrypted_token,
            },
            prefer="resolution=merge-duplicates,return=minimal",
        )
        self.update_account(workspace_id, {"kaggle_username": username})

    def delete_kaggle_credential(self, workspace_id: str) -> None:
        self._rest(
            "DELETE",
            "workspace_kaggle_credentials",
            params={"workspace_id": f"eq.{workspace_id}"},
            prefer="return=minimal",
        )
        self.update_account(workspace_id, {"kaggle_username": None})

    def list_workspace_job_ids(self, workspace_id: str) -> list[str]:
        job_ids: list[str] = []
        offset = 0
        page_size = 1000
        while True:
            rows = self._rest(
                "GET",
                "generation_jobs",
                params={
                    "workspace_id": f"eq.{workspace_id}",
                    "select": "id",
                    "order": "created_at.asc",
                    "limit": str(page_size),
                    "offset": str(offset),
                },
            )
            job_ids.extend(
                row["id"] for row in rows if isinstance(row.get("id"), str)
            )
            if len(rows) < page_size:
                return job_ids
            offset += page_size

    def list_workspace_job_artifacts(
        self, workspace_id: str
    ) -> list[dict[str, Any]]:
        artifacts: list[dict[str, Any]] = []
        offset = 0
        page_size = 1000
        while True:
            rows = self._rest(
                "GET",
                "generation_jobs",
                params={
                    "workspace_id": f"eq.{workspace_id}",
                    "select": "id,kaggle_kernel_ref,kaggle_dataset_id",
                    "order": "created_at.asc",
                    "limit": str(page_size),
                    "offset": str(offset),
                },
            )
            artifacts.extend(rows)
            if len(rows) < page_size:
                return artifacts
            offset += page_size

    def delete_workspace_data(
        self, workspace_id: str, *, preserve_owner: bool
    ) -> None:
        prefix = f"{workspace_id}/"
        for bucket in ("voice-references", "generated-audio"):
            object_paths = self.list_private_object_paths(bucket, prefix)
            for start in range(0, len(object_paths), 100):
                self.delete_private_objects(
                    bucket, object_paths[start : start + 100], required_prefix=prefix
                )

        for table in (
            "generated_audio",
            "generation_jobs",
            "narration_scripts",
            "voice_samples",
            "voice_profiles",
            "projects",
            "workspace_access_codes",
            "workspace_sessions",
            "workspace_kaggle_credentials",
            "mixam_kaggle_execution_leases",
        ):
            self._rest(
                "DELETE",
                table,
                params={"workspace_id": f"eq.{workspace_id}"},
                prefer="return=minimal",
            )

        if preserve_owner:
            self._rest(
                "PATCH",
                "workspace_accounts",
                params={"workspace_id": f"eq.{workspace_id}"},
                payload={
                    "display_name": None,
                    "code_salt": None,
                    "code_hash": None,
                    "kaggle_username": None,
                    "setup_required": False,
                    "deleted_at": datetime.now(timezone.utc).isoformat(),
                    "updated_at": datetime.now(timezone.utc).isoformat(),
                },
                prefer="return=minimal",
            )
            self._rest(
                "PATCH",
                "workspaces",
                params={"id": f"eq.{workspace_id}"},
                payload={
                    "name": "Deleted account",
                    "slug": f"deleted-{workspace_id}",
                    "updated_at": datetime.now(timezone.utc).isoformat(),
                },
                prefer="return=minimal",
            )
        else:
            self._rest(
                "DELETE",
                "workspaces",
                params={"id": f"eq.{workspace_id}"},
                prefer="return=minimal",
            )

    def ensure_workspace_lease(self, workspace_id: str) -> None:
        self._rest(
            "POST",
            "mixam_kaggle_execution_leases",
            params={"on_conflict": "lease_key"},
            payload={"lease_key": workspace_id, "workspace_id": workspace_id},
            prefer="resolution=ignore-duplicates,return=minimal",
        )

    def check_access_block(self, identifier_hash: str) -> bool:
        rows = self._rest(
            "GET",
            "workspace_access_attempts",
            params={
                "identifier_hash": f"eq.{identifier_hash}",
                "select": "blocked_until",
                "limit": "1",
            },
        )
        if not rows or not rows[0].get("blocked_until"):
            return False
        blocked_until = datetime.fromisoformat(
            rows[0]["blocked_until"].replace("Z", "+00:00")
        )
        return blocked_until > datetime.now(timezone.utc)

    def record_access_failure(self, identifier_hash: str) -> None:
        self._rest(
            "POST",
            "rpc/mixam_record_access_failure",
            payload={"p_identifier_hash": identifier_hash},
        )

    def record_owner_access_failure(self, identifier_hash: str) -> None:
        self._rest(
            "POST",
            "rpc/mixam_record_owner_access_failure",
            payload={"p_identifier_hash": identifier_hash},
        )

    def clear_access_failures(self, identifier_hash: str) -> None:
        self._rest(
            "DELETE",
            "workspace_access_attempts",
            params={"identifier_hash": f"eq.{identifier_hash}"},
            prefer="return=minimal",
        )

    def save_session(
        self, token_hash: str, workspace_id: str, expires_at: datetime
    ) -> None:
        self._rest(
            "POST",
            "workspace_sessions",
            payload={
                "token_hash": token_hash,
                "workspace_id": workspace_id,
                "expires_at": expires_at.isoformat(),
            },
        )

    def get_session(self, token_hash: str) -> dict[str, Any] | None:
        rows = self._rest(
            "GET",
            "workspace_sessions",
            params={
                "token_hash": f"eq.{token_hash}",
                "revoked_at": "is.null",
                "expires_at": f"gt.{datetime.now(timezone.utc).isoformat()}",
                "select": "workspace_id",
                "limit": "1",
            },
        )
        return rows[0] if rows else None

    def revoke_session(self, token_hash: str) -> None:
        self._rest(
            "PATCH",
            "workspace_sessions",
            params={"token_hash": f"eq.{token_hash}", "revoked_at": "is.null"},
            payload={"revoked_at": datetime.now(timezone.utc).isoformat()},
        )

    def revoke_workspace_sessions(self, workspace_id: str) -> None:
        self._rest(
            "PATCH",
            "workspace_sessions",
            params={
                "workspace_id": f"eq.{workspace_id}",
                "revoked_at": "is.null",
            },
            payload={"revoked_at": datetime.now(timezone.utc).isoformat()},
            prefer="return=minimal",
        )

    def list_voice_profiles(self, workspace_id: str) -> list[dict[str, Any]]:
        return self._rest(
            "GET",
            "voice_profiles",
            params={
                "workspace_id": f"eq.{workspace_id}",
                "select": "id,workspace_id,name,storage_path,transcript,duration_seconds,sample_rate,channels,file_size_bytes,metadata,created_at",
                "order": "created_at.desc",
            },
        )

    def get_voice_profile(
        self, profile_id: str, workspace_id: str
    ) -> dict[str, Any] | None:
        rows = self._rest(
            "GET",
            "voice_profiles",
            params={
                "id": f"eq.{profile_id}",
                "workspace_id": f"eq.{workspace_id}",
                "select": "id,workspace_id,name,storage_path,transcript,duration_seconds,sample_rate,channels,file_size_bytes,metadata,created_at",
                "limit": "1",
            },
        )
        return rows[0] if rows else None

    def create_voice_profile(self, profile: dict[str, Any]) -> dict[str, Any]:
        rows = self._rest("POST", "voice_profiles", payload=profile)
        if not isinstance(rows, list) or not rows:
            raise RuntimeError("Supabase did not return the saved voice profile.")
        return rows[0]

    def delete_voice_profile(self, profile_id: str, workspace_id: str) -> None:
        self._rest(
            "DELETE",
            "voice_profiles",
            params={
                "id": f"eq.{profile_id}",
                "workspace_id": f"eq.{workspace_id}",
            },
            prefer="return=minimal",
        )

    def list_jobs(self, workspace_id: str, limit: int = 50) -> list[dict[str, Any]]:
        rows = self._rest(
            "GET",
            "generation_jobs",
            params={
                "workspace_id": f"eq.{workspace_id}",
                "select": "*",
                "order": "created_at.desc",
                "limit": str(limit),
            },
        )
        return [self._job_row(row) for row in rows]

    def list_workspace_jobs(self, workspace_id: str) -> list[dict[str, Any]]:
        jobs: list[dict[str, Any]] = []
        offset = 0
        page_size = 1000
        while True:
            rows = self._rest(
                "GET",
                "generation_jobs",
                params={
                    "workspace_id": f"eq.{workspace_id}",
                    "select": "*",
                    "order": "created_at.asc",
                    "limit": str(page_size),
                    "offset": str(offset),
                },
            )
            jobs.extend(self._job_row(row) for row in rows)
            if len(rows) < page_size:
                return jobs
            offset += page_size

    def list_active_jobs(
        self, workspace_id: str | None = None, limit: int = 1000
    ) -> list[dict[str, Any]]:
        params = {
            "status": "in.(queued,preparing,running,retrieving)",
            "select": "*",
            "order": "created_at.asc",
            "limit": str(limit),
        }
        if workspace_id is not None:
            params["workspace_id"] = f"eq.{workspace_id}"
        rows = self._rest(
            "GET",
            "generation_jobs",
            params=params,
        )
        return [self._job_row(row) for row in rows]

    def get_job(self, job_id: str, workspace_id: str) -> dict[str, Any] | None:
        rows = self._rest(
            "GET",
            "generation_jobs",
            params={
                "id": f"eq.{job_id}",
                "workspace_id": f"eq.{workspace_id}",
                "select": "*",
                "limit": "1",
            },
        )
        return self._job_row(rows[0]) if rows else None

    def get_job_for_worker(self, job_id: str) -> dict[str, Any] | None:
        rows = self._rest(
            "GET",
            "generation_jobs",
            params={
                "id": f"eq.{job_id}",
                "select": "*",
                "limit": "1",
            },
        )
        return self._job_row(rows[0]) if rows else None

    def get_kaggle_lease(self, workspace_id: str) -> dict[str, Any]:
        rows = self._rest(
            "GET",
            "mixam_kaggle_execution_leases",
            params={
                "workspace_id": f"eq.{workspace_id}",
                "select": "job_id,acquired_at,updated_at",
                "limit": "1",
            },
        )
        if not rows:
            return {"workspace_id": workspace_id, "job_id": None}
        return rows[0]

    def list_kaggle_leases(self, limit: int = 1000) -> list[dict[str, Any]]:
        return self._rest(
            "GET",
            "mixam_kaggle_execution_leases",
            params={
                "select": "workspace_id,job_id,acquired_at,updated_at",
                "order": "updated_at.asc",
                "limit": str(limit),
            },
        )

    def claim_kaggle_lease(self, workspace_id: str, job_id: str) -> bool:
        result = self._rest(
            "POST",
            "rpc/mixam_claim_kaggle_execution",
            payload={"p_workspace_id": workspace_id, "p_job_id": job_id},
        )
        return result is True

    def release_kaggle_lease(self, workspace_id: str, job_id: str) -> bool:
        result = self._rest(
            "POST",
            "rpc/mixam_release_kaggle_execution",
            payload={"p_workspace_id": workspace_id, "p_job_id": job_id},
        )
        return result is True

    def fail_kaggle_job(self, job_id: str, workspace_id: str, error: str) -> bool:
        result = self._rest(
            "POST",
            "rpc/mixam_fail_kaggle_job",
            payload={
                "p_job_id": job_id,
                "p_workspace_id": workspace_id,
                "p_error": error,
            },
        )
        return result is True

    @staticmethod
    def _job_row(row: dict[str, Any]) -> dict[str, Any]:
        return {
            **row,
            "owner_id": row.get("workspace_id"),
            "error": row.get("error_message"),
            "reference_text": row.get("reference_text", ""),
            "metrics": row.get("metrics"),
            "metrics_json": None,
        }

    def create_voice_sample(self, sample: dict[str, Any]) -> None:
        self._rest("POST", "voice_samples", payload=sample)

    def create_script(self, script: dict[str, Any]) -> dict[str, Any]:
        rows = self._rest("POST", "narration_scripts", payload=script)
        if not isinstance(rows, list) or not rows:
            raise RuntimeError("Supabase did not return the saved narration script.")
        return rows[0]

    def delete_script(self, script_id: str, workspace_id: str) -> None:
        self._rest(
            "DELETE",
            "narration_scripts",
            params={
                "id": f"eq.{script_id}",
                "workspace_id": f"eq.{workspace_id}",
            },
            prefer="return=minimal",
        )

    def create_job(self, job: dict[str, Any]) -> None:
        self._rest(
            "POST",
            "generation_jobs",
            payload={
                "id": job["id"],
                "owner_id": None,
                "workspace_id": job["workspace_id"],
                "project_id": job["project_id"],
                "voice_profile_id": job["voice_profile_id"],
                "voice_sample_id": None,
                "script_id": job["script_id"],
                "kaggle_username": job.get("kaggle_username"),
                "status": job["status"],
                "phase": job["phase"],
                "script": job["script"],
                "language": job["language"],
                "kaggle_submission_state": job.get(
                    "kaggle_submission_state", "not_started"
                ),
                "created_at": job["created_at"],
                "updated_at": job["updated_at"],
            },
        )

    def update_job(self, job_id: str, owner_id: str, fields: dict[str, Any]) -> None:
        payload = dict(fields)
        if "metrics_json" in payload:
            metrics_json = payload.pop("metrics_json")
            payload["metrics"] = json.loads(metrics_json) if metrics_json else None
        for attempt in range(3):
            try:
                self._rest(
                    "PATCH",
                    "generation_jobs",
                    params={
                        "id": f"eq.{job_id}",
                        "workspace_id": f"eq.{owner_id}",
                    },
                    payload=payload,
                )
                return
            except (httpx.NetworkError, httpx.TimeoutException, RuntimeError) as exc:
                retryable_http_error = isinstance(exc, RuntimeError) and bool(
                    re.search(r"HTTP (?:429|5\d\d)\b", str(exc))
                )
                if not (
                    isinstance(exc, (httpx.NetworkError, httpx.TimeoutException))
                    or retryable_http_error
                ) or attempt == 2:
                    raise
                time.sleep(0.4 * (attempt + 1))

    def create_generated_audio(
        self, audio: dict[str, Any], *, upsert: bool = False
    ) -> None:
        if upsert:
            self._rest(
                "POST",
                "generated_audio",
                params={"on_conflict": "job_id"},
                payload=audio,
                prefer="resolution=merge-duplicates,return=representation",
            )
            return
        self._rest("POST", "generated_audio", payload=audio)

    def delete_record(self, table: str, column: str, value: str) -> None:
        self._rest("DELETE", table, params={column: f"eq.{value}"})

    def upload_private_object(
        self,
        bucket: str,
        object_path: str,
        content: bytes,
        content_type: str,
        *,
        upsert: bool = True,
    ) -> None:
        encoded_path = quote(object_path, safe="/")
        response = httpx.post(
            f"{self.url}/storage/v1/object/{bucket}/{encoded_path}",
            headers={
                "apikey": self.service_key,
                "Authorization": f"Bearer {self.service_key}",
                "Content-Type": content_type,
                "x-upsert": "true" if upsert else "false",
            },
            content=content,
            timeout=60,
        )
        if not response.is_success:
            raise RuntimeError(
                f"Supabase storage upload failed with HTTP {response.status_code}."
            )

    def create_signed_upload_url(
        self, bucket: str, object_path: str, *, upsert: bool = False
    ) -> str:
        encoded_path = quote(object_path, safe="/")
        response = httpx.post(
            f"{self.url}/storage/v1/object/upload/sign/{bucket}/{encoded_path}",
            headers={
                "apikey": self.service_key,
                "Authorization": f"Bearer {self.service_key}",
                "Content-Type": "application/json",
            },
            json={"upsert": upsert},
            timeout=15,
        )
        if not response.is_success:
            raise RuntimeError(
                f"Supabase signed upload URL request failed with HTTP {response.status_code}."
            )
        signed_path = response.json().get("url")
        if not isinstance(signed_path, str) or not signed_path:
            raise RuntimeError("Supabase returned no signed upload URL.")
        parsed_path = urlsplit(signed_path)
        if (
            parsed_path.scheme
            or parsed_path.netloc
            or not parsed_path.path.startswith("/object/upload/sign/")
        ):
            raise RuntimeError("Supabase returned an invalid signed upload URL.")
        signed_url = urljoin(f"{self.url}/storage/v1/", signed_path.lstrip("/"))
        if urlsplit(signed_url).netloc != urlsplit(self.url).netloc:
            raise RuntimeError("Supabase returned an invalid signed upload URL.")
        return signed_url

    def download_private_object(self, bucket: str, object_path: str) -> bytes:
        response = self._get_private_object_response(bucket, object_path)
        if not response.is_success:
            raise RuntimeError(
                f"Supabase private audio download failed with HTTP {response.status_code}."
            )
        return response.content

    def download_private_object_if_exists(
        self, bucket: str, object_path: str
    ) -> bytes | None:
        response = self._get_private_object_response(bucket, object_path)
        if response.status_code == 404:
            return None
        if response.status_code == 400:
            try:
                error = response.json()
            except ValueError:
                error = {}
            if (
                isinstance(error, dict)
                and error.get("code") == "NoSuchKey"
                and error.get("error") == "not_found"
                and error.get("message") == "Object not found"
            ):
                return None
        if not response.is_success:
            raise RuntimeError(
                f"Supabase private audio check failed with HTTP {response.status_code}."
            )
        return response.content

    def _get_private_object_response(self, bucket: str, object_path: str) -> httpx.Response:
        encoded_path = quote(object_path, safe="/")
        for attempt in range(3):
            try:
                response = httpx.get(
                    f"{self.url}/storage/v1/object/{bucket}/{encoded_path}",
                    headers={
                        "apikey": self.service_key,
                        "Authorization": f"Bearer {self.service_key}",
                    },
                    timeout=60,
                )
            except (httpx.NetworkError, httpx.TimeoutException):
                if attempt == 2:
                    raise
                time.sleep(0.4 * (attempt + 1))
                continue
            if (
                response.status_code == 429 or response.status_code >= 500
            ) and attempt < 2:
                time.sleep(0.4 * (attempt + 1))
                continue
            return response
        raise RuntimeError("Supabase private audio check failed after retries.")

    def delete_private_object(self, bucket: str, object_path: str) -> None:
        encoded_path = quote(object_path, safe="/")
        response = httpx.delete(
            f"{self.url}/storage/v1/object/{bucket}/{encoded_path}",
            headers={
                "apikey": self.service_key,
                "Authorization": f"Bearer {self.service_key}",
            },
            timeout=20,
        )
        if not response.is_success:
            raise RuntimeError(
                f"Supabase storage cleanup failed with HTTP {response.status_code}."
            )

    def list_private_object_paths(self, bucket: str, prefix: str) -> list[str]:
        if bucket not in {"voice-references", "generated-audio"}:
            raise ValueError("Unsupported private Storage bucket.")
        if not prefix or prefix.startswith("/") or ".." in prefix.split("/"):
            raise ValueError("Invalid private Storage prefix.")
        headers = {
            "apikey": self.service_key,
            "Authorization": f"Bearer {self.service_key}",
        }
        paths: list[str] = []
        visited: set[str] = set()

        def list_prefix(current_prefix: str) -> None:
            offset = 0
            while True:
                response = httpx.post(
                    f"{self.url}/storage/v1/object/list/{quote(bucket, safe='')}",
                    headers=headers,
                    json={
                        "prefix": current_prefix,
                        "limit": 1000,
                        "offset": offset,
                        "sortBy": {"column": "name", "order": "asc"},
                    },
                    timeout=30,
                )
                if not response.is_success:
                    raise RuntimeError(
                        "Supabase Storage listing failed with "
                        f"HTTP {response.status_code}."
                    )
                entries = response.json()
                if not isinstance(entries, list):
                    raise RuntimeError("Supabase returned an invalid Storage listing.")
                for entry in entries:
                    name = entry.get("name")
                    if not isinstance(name, str) or not name:
                        continue
                    object_path = f"{current_prefix}{name}"
                    if entry.get("id") is None and not entry.get("metadata"):
                        child_prefix = object_path.rstrip("/") + "/"
                        if child_prefix not in visited:
                            visited.add(child_prefix)
                            list_prefix(child_prefix)
                    elif object_path.startswith(prefix):
                        paths.append(object_path)
                if len(entries) < 1000:
                    return
                offset += 1000

        list_prefix(prefix)
        return sorted(set(paths))

    def delete_private_objects(
        self, bucket: str, object_paths: list[str], *, required_prefix: str
    ) -> None:
        if bucket not in {"voice-references", "generated-audio"}:
            raise ValueError("Unsupported private Storage bucket.")
        if not required_prefix or any(
            not path.startswith(required_prefix) or ".." in path.split("/")
            for path in object_paths
        ):
            raise ValueError("Storage deletion paths escaped the account prefix.")
        if not object_paths:
            return
        response = httpx.delete(
            f"{self.url}/storage/v1/object/{quote(bucket, safe='')}",
            headers={
                "apikey": self.service_key,
                "Authorization": f"Bearer {self.service_key}",
                "Content-Type": "application/json",
            },
            json={"prefixes": object_paths},
            timeout=60,
        )
        if not response.is_success:
            raise RuntimeError(
                "Supabase account Storage cleanup failed with "
                f"HTTP {response.status_code}."
            )

    def signed_object_url(
        self, bucket: str, object_path: str, expires_in_seconds: int = 60
    ) -> str:
        encoded_path = quote(object_path, safe="/")
        response = httpx.post(
            f"{self.url}/storage/v1/object/sign/{bucket}/{encoded_path}",
            headers={
                "apikey": self.service_key,
                "Authorization": f"Bearer {self.service_key}",
                "Content-Type": "application/json",
            },
            json={"expiresIn": expires_in_seconds},
            timeout=15,
        )
        if not response.is_success:
            raise RuntimeError(
                f"Supabase signed URL request failed with HTTP {response.status_code}."
            )
        signed_path = response.json().get("signedURL")
        if not isinstance(signed_path, str) or not signed_path:
            raise RuntimeError("Supabase returned no signed audio URL.")
        return urljoin(f"{self.url}/storage/v1/", signed_path.lstrip("/"))
