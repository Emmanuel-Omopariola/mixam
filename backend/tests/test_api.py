from __future__ import annotations

import asyncio
import os
import json
import subprocess
import tempfile
import threading
import unittest
import wave
import uuid
from pathlib import Path
from unittest.mock import MagicMock, patch
from urllib.parse import urlsplit

import httpx

test_data = tempfile.TemporaryDirectory(prefix="mixam-api-tests-")
old_data_dir = os.environ.get("MIXAM_DATA_DIR")
os.environ["MIXAM_DATA_DIR"] = test_data.name
old_supabase = {
    key: os.environ.pop(key, None)
    for key in (
        "SUPABASE_URL",
        "SUPABASE_ANON_KEY",
        "SUPABASE_SERVICE_ROLE_KEY",
    )
}

from fastapi.testclient import TestClient

from backend.app.kaggle_provider import (
    KaggleJobError,
    KaggleNetworkError,
    KaggleJobProvider,
)
from backend.app import main
from scripts import kaggle as kaggle_cli

DATA_DIR = main.DATA_DIR
STORE = main.STORE
app = main.app

if old_data_dir is None:
    os.environ.pop("MIXAM_DATA_DIR", None)
else:
    os.environ["MIXAM_DATA_DIR"] = old_data_dir
for key, value in old_supabase.items():
    if value is not None:
        os.environ[key] = value


def make_wav(path: Path, duration: float) -> Path:
    sample_rate = 24000
    frame_count = int(sample_rate * duration)
    with wave.open(str(path), "wb") as audio:
        audio.setnchannels(1)
        audio.setsampwidth(2)
        audio.setframerate(sample_rate)
        audio.writeframes(b"\x00\x00" * frame_count)
    return path


class ApiWorkflowTests(unittest.TestCase):
    def setUp(self) -> None:
        with STORE._connect() as connection:
            connection.execute("DELETE FROM jobs")
            connection.execute("DELETE FROM projects")
            connection.execute("DELETE FROM voice_profiles")
        self.supabase_mode = patch.object(main.SUPABASE, "enabled", False)
        self.supabase_mode.start()
        self.addCleanup(self.supabase_mode.stop)
        app.dependency_overrides[main._authenticated_workspace_id] = (
            lambda: "local-development-user"
        )
        self.addCleanup(
            app.dependency_overrides.pop, main._authenticated_workspace_id, None
        )
        self.client = TestClient(app)
        self.addCleanup(self.client.close)

    def save_voice(self) -> dict:
        response = self.client.post(
            "/api/voices",
            data={"name": "Test voice", "transcript": "A short test recording."},
            files={
                "reference_audio": (
                    "reference.wav",
                    self._wav_bytes(2.5),
                    "audio/wav",
                )
            },
        )
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()

    def test_job_upload_url_refresh_is_scoped_to_active_job(self) -> None:
        fake_supabase = MagicMock()
        fake_supabase.enabled = True
        fake_supabase.verify_job_upload_capability.return_value = "workspace-id"
        fake_supabase.get_job.return_value = {
            "id": "job-id",
            "owner_id": "workspace-id",
            "project_id": "project-id",
            "status": "running",
            "kaggle_submission_state": "manual_ready",
        }
        fake_supabase.create_signed_upload_url.return_value = (
            "https://storage.example/upload?token=fresh"
        )
        with patch.object(main, "SUPABASE", fake_supabase):
            response = self.client.post(
                "/api/jobs/job-id/upload-url",
                headers={"X-Mixam-Upload-Capability": "job-capability"},
                json={},
            )

        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(
            response.json()["signed_upload_url"],
            "https://storage.example/upload?token=fresh",
        )
        fake_supabase.verify_job_upload_capability.assert_called_once_with(
            "job-capability", "job-id"
        )
        fake_supabase.create_signed_upload_url.assert_called_once_with(
            "generated-audio",
            "workspace-id/project-id/job-id/generated.wav",
            upsert=True,
        )

    def test_job_upload_url_refresh_rejects_invalid_capability(self) -> None:
        fake_supabase = MagicMock()
        fake_supabase.enabled = True
        fake_supabase.verify_job_upload_capability.side_effect = ValueError(
            "invalid"
        )
        with patch.object(main, "SUPABASE", fake_supabase):
            response = self.client.post(
                "/api/jobs/job-id/upload-url",
                headers={"X-Mixam-Upload-Capability": "bad"},
                json={},
            )

        self.assertEqual(response.status_code, 401)
        fake_supabase.get_job.assert_not_called()
        fake_supabase.create_signed_upload_url.assert_not_called()

    def test_voice_profile_can_be_saved_reloaded_and_deleted(self) -> None:
        profile = self.save_voice()
        self.assertEqual(profile["name"], "Test voice")
        self.assertEqual(profile["transcript"], "A short test recording.")

        profiles = self.client.get("/api/voices").json()
        self.assertEqual([item["id"] for item in profiles], [profile["id"]])

        audio = self.client.get(profile["audioUrl"])
        self.assertEqual(audio.status_code, 200)
        self.assertEqual(audio.headers["content-type"], "audio/wav")
        self.assertEqual(audio.content, self._wav_bytes(2.5))

        deleted = self.client.delete(f"/api/voices/{profile['id']}")
        self.assertEqual(deleted.status_code, 204)
        self.assertEqual(self.client.get("/api/voices").json(), [])

    def test_voice_profile_lookup_is_workspace_scoped(self) -> None:
        profile = self.save_voice()
        other_audio = Path(test_data.name) / "other-workspace.wav"
        make_wav(other_audio, 2.5)
        other_profile_id = str(uuid.uuid4())
        STORE.save_voice_profile(
            {
                "id": other_profile_id,
                "workspace_id": "another-workspace",
                "name": "Other voice",
                "transcript": "Private transcript.",
                "storage_path": str(other_audio),
                "duration_seconds": 2.5,
                "sample_rate": 24000,
                "channels": 1,
                "file_size_bytes": other_audio.stat().st_size,
                "metadata_json": "{}",
                "created_at": main._now(),
            }
        )
        self.assertEqual(
            self.client.get(f"/api/voices/{other_profile_id}/audio").status_code,
            404,
        )
        self.assertEqual(
            self.client.delete(f"/api/voices/{other_profile_id}").status_code,
            404,
        )
        self.assertIsNotNone(STORE.get_voice_profile(other_profile_id, "another-workspace"))
        self.assertIsNotNone(STORE.get_voice_profile(profile["id"], "local-development-user"))

    def test_job_requires_kaggle_consent(self) -> None:
        project = self.client.get("/api/projects").json()[0]
        profile = self.save_voice()
        with patch("backend.app.main.kaggle_token_configured", return_value=True):
            response = self.client.post(
                "/api/jobs",
                data={
                    "project_id": project["id"],
                    "voice_profile_id": profile["id"],
                    "script": "A short narration.",
                    "consent_to_kaggle": "false",
                },
            )
        self.assertEqual(response.status_code, 400)
        self.assertIn("Consent is required", response.json()["detail"])

    def test_job_creation_uses_manual_run_even_for_legacy_automatic_request(self) -> None:
        project = self.client.get("/api/projects").json()[0]
        profile = self.save_voice()
        long_script = "x" * 12_000
        self.assertEqual(len(long_script), 12_000)

        def prepare_manual(
            job,
            reference_path,
            signed_upload_url,
            *,
            on_dataset_created,
            on_notebook_pushed,
        ):
            self.assertIsNone(signed_upload_url)
            on_dataset_created("owner/mixam-job-test")
            on_notebook_pushed("owner/kernel", 14)
            return "owner/mixam-job-test", "owner/kernel", 14

        with (
            patch("backend.app.main.kaggle_token_configured", return_value=True),
            patch.object(main.PROVIDER, "prepare_manual", side_effect=prepare_manual),
            patch.object(main.PROVIDER, "cleanup_dataset", return_value=None) as cleanup,
        ):
            created = self.client.post(
                "/api/jobs",
                data={
                    "project_id": project["id"],
                    "voice_profile_id": profile["id"],
                    "script": long_script,
                    "consent_to_kaggle": "true",
                    "mode": "automatic",
                },
            )
            self.assertEqual(created.status_code, 202, created.text)
            job_id = created.json()["id"]

            prepared = self.client.get(f"/api/jobs/{job_id}").json()
            self.assertEqual(prepared["status"], "queued")
            self.assertTrue(prepared["manualReady"])
            self.assertIn("Ready for Kaggle", prepared["phase"])
            self.assertEqual(
                STORE.get_job(job_id, "local-development-user")["script"],
                long_script,
            )
            self.assertEqual(
                prepared["kaggleNotebookUrl"],
                "https://www.kaggle.com/code/owner/kernel",
            )
            started = self.client.post(f"/api/jobs/{job_id}/started").json()
            self.assertEqual(started["status"], "running")
            self.assertEqual(
                self.client.get(f"/api/jobs/{job_id}").json()["status"],
                "running",
            )
            cleanup.assert_not_called()
            stopped = self.client.post(f"/api/jobs/{job_id}/stopped")
            self.assertEqual(stopped.status_code, 200, stopped.text)
            self.assertEqual(stopped.json()["status"], "queued")
            cleanup.assert_not_called()
            uploaded = self.client.post(
                f"/api/jobs/{job_id}/upload-audio",
                files={
                    "audio": (
                        "generated.wav",
                        self._wav_bytes(1.25),
                        "audio/wav",
                    )
                },
            )

        self.assertEqual(uploaded.status_code, 200, uploaded.text)
        self.assertEqual(uploaded.json()["status"], "completed")
        self.assertEqual(uploaded.json()["metrics"]["audio_sample_rate"], 24000)
        cleanup.assert_called_once_with("owner/mixam-job-test")
        audio = self.client.get(f"/api/jobs/{job_id}/audio")
        self.assertEqual(audio.status_code, 200)
        self.assertGreater(len(audio.content), 44)

    def test_script_over_12000_characters_is_rejected_before_staging(self) -> None:
        project = self.client.get("/api/projects").json()[0]
        profile = self.save_voice()
        with (
            patch("backend.app.main.kaggle_token_configured", return_value=True),
            patch.object(main.PROVIDER, "prepare_manual") as prepare_manual,
        ):
            response = self.client.post(
                "/api/jobs",
                data={
                    "project_id": project["id"],
                    "voice_profile_id": profile["id"],
                    "script": "x" * 12_001,
                    "consent_to_kaggle": "true",
                },
            )

        self.assertEqual(response.status_code, 422)
        self.assertIn("12,000", response.json()["detail"])
        prepare_manual.assert_not_called()

    def test_max_length_script_with_crlf_line_endings_is_accepted(self) -> None:
        project = self.client.get("/api/projects").json()[0]
        profile = self.save_voice()
        script = "x\r\n" * 5_999 + "xx"
        self.assertEqual(len(script.replace("\r\n", "\n")), 12_000)

        with (
            patch("backend.app.main.kaggle_token_configured", return_value=True),
            patch("backend.app.main._prepare_manual_job"),
        ):
            response = self.client.post(
                "/api/jobs",
                data={
                    "project_id": project["id"],
                    "voice_profile_id": profile["id"],
                    "consent_to_kaggle": "true",
                },
                files={"script": (None, script)},
            )

        self.assertEqual(response.status_code, 202, response.text)
        job = STORE.get_job(response.json()["id"], "local-development-user")
        self.assertEqual(job["script"], "x\n" * 5_999 + "xx")

    def test_second_local_job_is_rejected_while_manual_job_is_active(self) -> None:
        project = self.client.get("/api/projects").json()[0]
        profile = self.save_voice()
        first = {
            "id": uuid.uuid4().hex,
            "owner_id": "local-development-user",
            "project_id": project["id"],
            "status": "queued",
            "phase": "Waiting for manual run.",
            "script": "First narration.",
            "reference_text": "Test transcript.",
            "created_at": main._now(),
            "updated_at": main._now(),
        }
        STORE.create_job(first)
        with (
            patch("backend.app.main.kaggle_token_configured", return_value=True),
            patch.object(main.SUPABASE, "enabled", False),
        ):
            response = self.client.post(
                "/api/jobs",
                data={
                    "project_id": project["id"],
                    "voice_profile_id": profile["id"],
                    "script": "Second narration.",
                    "consent_to_kaggle": "true",
                },
            )
        self.assertEqual(response.status_code, 409, response.text)

    @staticmethod
    def _wav_bytes(duration: float) -> bytes:
        path = Path(test_data.name) / f"reference-{duration}.wav"
        make_wav(path, duration)
        return path.read_bytes()


class FakeWorkspaceSupabase:
    enabled = True

    def __init__(self) -> None:
        self.workspace = {
            "id": "39a1ebc8-73d4-44f9-9c0a-6d1152fd7130",
            "name": "Test workspace",
            "slug": "test-workspace",
        }
        self.access_code = "owner-code-123"
        salt = b"test-owner-salt"
        self.owner_account = {
            "workspace_id": self.workspace["id"],
            "display_name": "Emmaculate",
            "code_salt": salt.hex(),
            "code_hash": main._access_code_digest(self.access_code, salt),
            "hash_algorithm": "pbkdf2_sha256",
            "setup_required": False,
            "is_owner": True,
            "kaggle_username": None,
            "deleted_at": None,
            "disabled_at": None,
            "last_active_at": None,
        }
        self.accounts = {self.workspace["id"]: self.owner_account}
        self.sessions = {}
        self.projects = {}
        self.attempts = {}
        self.credentials = {}
        self.voices = {}
        self.jobs = {}

    def get_owner_account_record(self):
        return self.owner_account

    def get_account_record(self, workspace_id):
        return self.accounts.get(workspace_id)

    def get_owner_setup_account(self):
        if self.owner_account["setup_required"] and not self.owner_account["deleted_at"]:
            return self.owner_account
        return None

    def get_account_by_name(self, display_name):
        return next(
            (
                account
                for account in self.accounts.values()
                if account.get("display_name") == display_name
                and not account.get("deleted_at")
            ),
            None,
        )

    def create_account(self, display_name, code_hash):
        workspace_id = str(uuid.uuid4())
        workspace = {
            "id": workspace_id,
            "name": display_name,
            "slug": f"mixam-{workspace_id}",
        }
        self.accounts[workspace_id] = {
            "workspace_id": workspace_id,
            "display_name": display_name,
            "code_salt": None,
            "code_hash": code_hash,
            "hash_algorithm": "argon2id",
            "setup_required": False,
            "is_owner": False,
            "kaggle_username": None,
            "deleted_at": None,
            "disabled_at": None,
            "last_active_at": None,
        }
        self.workspaces[workspace_id] = workspace
        return workspace

    def check_access_block(self, identifier_hash):
        threshold = 10 if identifier_hash in self.owner_attempts else 5
        return self.attempts.get(identifier_hash, 0) >= threshold

    def record_access_failure(self, identifier_hash):
        self.attempts[identifier_hash] = self.attempts.get(identifier_hash, 0) + 1

    @property
    def owner_attempts(self):
        if not hasattr(self, "_owner_attempts"):
            self._owner_attempts = set()
        return self._owner_attempts

    def record_owner_access_failure(self, identifier_hash):
        self.owner_attempts.add(identifier_hash)
        self.record_access_failure(identifier_hash)

    def clear_access_failures(self, identifier_hash):
        self.attempts.pop(identifier_hash, None)
        self.owner_attempts.discard(identifier_hash)

    def get_workspace(self, workspace_id):
        return self.workspaces.get(workspace_id)

    @property
    def workspaces(self):
        if not hasattr(self, "_workspaces"):
            self._workspaces = {self.workspace["id"]: self.workspace}
        return self._workspaces

    def update_account(self, workspace_id, fields):
        account = self.accounts.get(workspace_id)
        if not account:
            return None
        account.update(fields)
        return account

    def touch_account_activity(self, workspace_id, last_active_at):
        self.accounts[workspace_id]["last_active_at"] = last_active_at

    def revoke_workspace_sessions(self, workspace_id):
        for token_hash, session in list(self.sessions.items()):
            if session.get("workspace_id") == workspace_id:
                self.sessions.pop(token_hash, None)

    def update_workspace_name(self, workspace_id, name):
        self.workspaces[workspace_id]["name"] = name

    def delete_initial_access_code(self, workspace_id):
        return None

    def get_kaggle_credential(self, workspace_id):
        return self.credentials.get(workspace_id)

    def save_kaggle_credential(self, workspace_id, encrypted_token, username):
        self.credentials[workspace_id] = {"encrypted_token": encrypted_token}
        self.accounts[workspace_id]["kaggle_username"] = username

    def delete_kaggle_credential(self, workspace_id):
        self.credentials.pop(workspace_id, None)
        self.accounts[workspace_id]["kaggle_username"] = None

    def save_session(self, token_hash, workspace_id, expires_at):
        self.sessions[token_hash] = {"workspace_id": workspace_id}

    def get_session(self, token_hash):
        return self.sessions.get(token_hash)

    def revoke_session(self, token_hash):
        self.sessions.pop(token_hash, None)

    def list_projects(self, workspace_id):
        return list(self.projects.get(workspace_id, []))

    def create_project(self, project):
        row = {
            **project,
            "id": str(uuid.uuid4()),
            "created_at": main._now(),
            "owner_id": project["workspace_id"],
        }
        self.projects.setdefault(project["workspace_id"], []).append(row)
        return row

    def get_project(self, project_id, workspace_id):
        return next(
            (
                project
                for project in self.projects.get(workspace_id, [])
                if project["id"] == project_id
            ),
            None,
        )

    def list_voice_profiles(self, workspace_id):
        return [
            profile
            for profile in self.voices.values()
            if profile.get("workspace_id") == workspace_id
        ]

    def get_voice_profile(self, profile_id, workspace_id):
        profile = self.voices.get(profile_id)
        return profile if profile and profile.get("workspace_id") == workspace_id else None

    def list_jobs(self, workspace_id):
        return [
            job for job in self.jobs.values()
            if job.get("workspace_id") == workspace_id
        ]

    def list_workspace_jobs(self, workspace_id):
        return self.list_jobs(workspace_id)

    def list_workspace_job_ids(self, workspace_id):
        return [
            job["id"] for job in self.list_jobs(workspace_id)
        ]

    def list_workspace_job_artifacts(self, workspace_id):
        return [
            {
                "id": job["id"],
                "kaggle_kernel_ref": job.get("kaggle_kernel_ref"),
                "kaggle_dataset_id": job.get("kaggle_dataset_id"),
            }
            for job in self.list_jobs(workspace_id)
        ]

    def delete_workspace_data(self, workspace_id, *, preserve_owner):
        account = self.accounts[workspace_id]
        account["deleted_at"] = main._now()
        account["code_hash"] = None
        account["code_salt"] = None
        account["kaggle_username"] = None
        self.deleted_workspace = (workspace_id, preserve_owner)

    def list_active_jobs(self, workspace_id=None):
        return []

    def list_owner_accounts(self):
        return list(self.accounts.values())

    def list_owner_workspace_ids(self, table):
        if table == "voice_profiles":
            return [
                profile["workspace_id"]
                for profile in self.voices.values()
                if profile.get("workspace_id")
            ]
        return [
            job["workspace_id"]
            for job in self.jobs.values()
            if job.get("workspace_id")
        ]

    def list_kaggle_credential_workspace_ids(self):
        return set(self.credentials)

    def list_owner_recent_jobs(self):
        return [
            {
                "id": job["id"],
                "workspace_id": job["workspace_id"],
                "status": job.get("status"),
                "phase": job.get("phase"),
                "error_message": job.get("error_message"),
                "created_at": job.get("created_at"),
            }
            for job in self.jobs.values()
        ]

    def list_kaggle_leases(self):
        return []

    def get_kaggle_lease(self, workspace_id):
        return {"workspace_id": workspace_id, "job_id": None}

    def create_private_voice_for_test(self, workspace_id, profile_id):
        self.voices[profile_id] = {
            "id": profile_id,
            "workspace_id": workspace_id,
            "name": "Private voice",
            "transcript": "Private sample transcript",
            "storage_path": f"{workspace_id}/{profile_id}.wav",
            "duration_seconds": 2.5,
            "sample_rate": 24000,
            "channels": 1,
            "file_size_bytes": 100,
            "metadata_json": "{}",
            "created_at": main._now(),
        }

    def claim_kaggle_lease(self, workspace_id, job_id):
        return True


class WorkspaceAccessTests(unittest.TestCase):
    def test_api_fails_closed_when_supabase_is_unavailable(self) -> None:
        with patch.object(main.SUPABASE, "enabled", False), TestClient(app) as client:
            self.assertEqual(client.get("/api/auth/session").status_code, 503)
            self.assertEqual(client.get("/api/projects").status_code, 503)

    def test_cross_site_api_request_is_rejected(self) -> None:
        fake_supabase = FakeWorkspaceSupabase()
        with patch.object(main, "SUPABASE", fake_supabase), TestClient(app) as client:
            signed_up = client.post(
                "/api/auth/signup",
                json={"name": "Origin Test", "code": "origin-test-code"},
            )
            self.assertEqual(signed_up.status_code, 200, signed_up.text)

            rejected = client.post(
                "/api/projects",
                json={"name": "Cross-site project"},
                headers={
                    "Origin": "https://attacker.example",
                    "Sec-Fetch-Site": "cross-site",
                },
            )
            self.assertEqual(rejected.status_code, 403, rejected.text)

            accepted = client.post(
                "/api/projects",
                json={"name": "Same-origin project"},
                headers={
                    "Origin": "http://testserver",
                    "Sec-Fetch-Site": "same-origin",
                },
            )
            self.assertEqual(accepted.status_code, 200, accepted.text)

    def test_session_response_reuses_account_loaded_during_authentication(self) -> None:
        fake_supabase = FakeWorkspaceSupabase()
        key = "f6" * 32
        with (
            patch.object(main, "SUPABASE", fake_supabase),
            patch.dict(os.environ, {main.OWNER_LINK_KEY_ENV: key}),
            TestClient(app) as client,
        ):
            login = client.post(
                "/api/auth/owner-login",
                json={"key": key, "code": fake_supabase.access_code},
            )
            self.assertEqual(login.status_code, 200, login.text)
            with patch.object(
                fake_supabase,
                "get_account_record",
                wraps=fake_supabase.get_account_record,
            ) as get_account:
                session = client.get("/api/auth/session")

        self.assertEqual(session.status_code, 200, session.text)
        get_account.assert_called_once_with(fake_supabase.workspace["id"])

    def test_session_cookie_tracks_https_and_logout_revokes_the_session(self) -> None:
        for base_url, expected_secure in (
            ("http://mixam.invalid", False),
            ("https://mixam.invalid", True),
        ):
            fake_supabase = FakeWorkspaceSupabase()
            with patch.object(main, "SUPABASE", fake_supabase):
                with TestClient(app, base_url=base_url) as client:
                    signed_up = client.post(
                        "/api/auth/signup",
                        json={"name": "Cookie Test", "code": "cookie-code-123"},
                    )
                    self.assertEqual(signed_up.status_code, 200, signed_up.text)
                    cookie = signed_up.headers["set-cookie"].lower()
                    self.assertIn("httponly", cookie)
                    self.assertIn("samesite=strict", cookie)
                    self.assertEqual("; secure" in cookie, expected_secure)
                    self.assertEqual(client.get("/api/auth/session").status_code, 200)

                    signed_out = client.post("/api/auth/logout")
                    self.assertEqual(signed_out.status_code, 200, signed_out.text)
                    self.assertEqual(client.get("/api/auth/session").status_code, 401)

    def test_forwarded_https_is_trusted_only_from_container(self) -> None:
        for base_url, expected_secure in (
            ("http://container", True),
            ("http://mixam.invalid", False),
        ):
            fake_supabase = FakeWorkspaceSupabase()
            with patch.object(main, "SUPABASE", fake_supabase):
                with TestClient(app, base_url=base_url) as client:
                    signed_up = client.post(
                        "/api/auth/signup",
                        json={"name": "Forwarded Cookie Test", "code": "cookie-code-123"},
                        headers={"x-forwarded-proto": "https"},
                    )

            self.assertEqual(signed_up.status_code, 200, signed_up.text)
            self.assertEqual(
                "; secure" in signed_up.headers["set-cookie"].lower(),
                expected_secure,
            )

    def test_private_owner_login_preserves_code_and_blocks_public_access(self) -> None:
        fake_supabase = FakeWorkspaceSupabase()
        original_salt = fake_supabase.owner_account["code_salt"]
        original_hash = fake_supabase.owner_account["code_hash"]
        key = "a1" * 32
        with patch.object(main, "SUPABASE", fake_supabase):
            with patch.dict(os.environ, {main.OWNER_LINK_KEY_ENV: key}):
                with TestClient(app) as client:
                    self.assertEqual(client.get("/owner").status_code, 404)
                    self.assertEqual(client.get("/admin").status_code, 404)
                    public_login = client.post(
                        "/api/auth/login",
                        json={"name": "Emmaculate", "code": fake_supabase.access_code},
                    )
                    self.assertEqual(public_login.status_code, 401)
                    self.assertEqual(
                        client.post(
                            "/api/auth/legacy-setup",
                            json={"name": "New owner", "code": "new-owner-code"},
                        ).status_code,
                        404,
                    )
                    self.assertEqual(
                        client.post(
                            "/api/auth/owner-login",
                            json={"key": "wrong", "code": fake_supabase.access_code},
                        ).status_code,
                        404,
                    )
                    authenticated = client.post(
                        "/api/auth/owner-login",
                        json={"key": key, "code": fake_supabase.access_code},
                    )
                    self.assertEqual(authenticated.status_code, 200, authenticated.text)
                    self.assertEqual(
                        authenticated.json()["workspace"]["id"],
                        fake_supabase.workspace["id"],
                    )
                    self.assertEqual(authenticated.json()["account"]["name"], "Emmaculate")
                    self.assertTrue(authenticated.json()["account"]["isOwner"])
                    self.assertEqual(fake_supabase.owner_account["code_salt"], original_salt)
                    self.assertEqual(fake_supabase.owner_account["code_hash"], original_hash)
                    self.assertFalse(authenticated.json()["account"]["setupRequired"])

                    self.assertEqual(client.get("/api/projects").status_code, 200)
                    self.assertEqual(
                        client.request(
                            "DELETE",
                            "/api/account",
                            json={"confirm": True, "code": fake_supabase.access_code},
                        ).status_code,
                        404,
                    )

    def test_owner_signin_locks_for_15_minutes_after_ten_wrong_codes(self) -> None:
        fake_supabase = FakeWorkspaceSupabase()
        key = "b2" * 32
        with (
            patch.object(main, "SUPABASE", fake_supabase),
            patch.dict(os.environ, {main.OWNER_LINK_KEY_ENV: key}),
        ):
            with TestClient(app, client=("192.0.2.90", 1234)) as client:
                for _ in range(9):
                    denied = client.post(
                        "/api/auth/owner-login",
                        json={"key": key, "code": "incorrect-code"},
                    )
                    self.assertEqual(denied.status_code, 401, denied.text)
                locked = client.post(
                    "/api/auth/owner-login",
                    json={"key": key, "code": "incorrect-code"},
                )
                self.assertEqual(locked.status_code, 429)
                still_locked = client.post(
                    "/api/auth/owner-login",
                    json={"key": key, "code": fake_supabase.access_code},
                )
                self.assertEqual(still_locked.status_code, 429)

    def test_owner_dashboard_is_owner_only_and_hides_private_user_content(self) -> None:
        fake_supabase = FakeWorkspaceSupabase()
        owner_id = fake_supabase.workspace["id"]
        voice_id = str(uuid.uuid4())
        fake_supabase.create_private_voice_for_test(owner_id, voice_id)
        fake_supabase.jobs["private-job"] = {
            "id": "private-job",
            "workspace_id": owner_id,
            "status": "failed",
            "phase": "Generation failed.",
            "error_message": "Private script: user narration and KGAT_secret",
            "created_at": main._now(),
        }
        key = "c3" * 32
        with (
            patch.object(main, "SUPABASE", fake_supabase),
            patch.dict(os.environ, {main.OWNER_LINK_KEY_ENV: key}),
        ):
            with TestClient(app) as owner_client:
                owner_session = owner_client.post(
                    "/api/auth/owner-login",
                    json={"key": key, "code": fake_supabase.access_code},
                )
                self.assertEqual(owner_session.status_code, 200, owner_session.text)
                overview = owner_client.get("/api/owner/overview")
                self.assertEqual(overview.status_code, 200, overview.text)
                self.assertEqual(overview.json()["totals"]["voices"], 1)
                self.assertEqual(overview.json()["totals"]["jobs"], 1)
                rendered = overview.text
                self.assertNotIn("Private script", rendered)
                self.assertNotIn("user narration", rendered)
                self.assertNotIn("KGAT_secret", rendered)
                self.assertIn("Details are private to the user", rendered)

                second_client = TestClient(app)
                second = second_client.post(
                    "/api/auth/signup",
                    json={"name": "Second privacy user", "code": "second-code-123"},
                )
                self.assertEqual(second.status_code, 200, second.text)
                second_project = second_client.get("/api/projects").json()[0]["id"]
                self.assertEqual(second_client.get("/api/voices").json(), [])
                self.assertEqual(
                    second_client.get(f"/api/voices/{voice_id}/audio").status_code,
                    404,
                )
                self.assertEqual(
                    second_client.post(
                        "/api/jobs",
                        data={
                            "project_id": second_project,
                            "voice_profile_id": voice_id,
                            "script": "Try to use another account's voice.",
                            "consent_to_kaggle": "true",
                        },
                    ).status_code,
                    404,
                )
                self.assertEqual(
                    second_client.get("/api/owner/overview").status_code,
                    404,
                )
                self.assertEqual(second_client.get("/api/admin/overview").status_code, 404)
                second_client.close()

    def test_owner_dashboard_loads_independent_data_sources_concurrently(self) -> None:
        fake_supabase = FakeWorkspaceSupabase()
        barrier = threading.Barrier(5)
        read_methods = (
            "list_owner_accounts",
            "list_owner_workspace_ids",
            "list_kaggle_credential_workspace_ids",
            "list_owner_recent_jobs",
        )
        for method_name in read_methods:
            original = getattr(fake_supabase, method_name)

            def wait_for_all_reads(*args, original=original):
                barrier.wait(timeout=5)
                return original(*args)

            setattr(fake_supabase, method_name, wait_for_all_reads)

        key = "d4" * 32
        with (
            patch.object(main, "SUPABASE", fake_supabase),
            patch.dict(os.environ, {main.OWNER_LINK_KEY_ENV: key}),
            TestClient(app) as client,
        ):
            login = client.post(
                "/api/auth/owner-login",
                json={"key": key, "code": fake_supabase.access_code},
            )
            self.assertEqual(login.status_code, 200, login.text)
            overview = client.get("/api/owner/overview")

        self.assertEqual(overview.status_code, 200, overview.text)

    def test_owner_dashboard_has_no_user_mutation_endpoints(self) -> None:
        fake_supabase = FakeWorkspaceSupabase()
        key = "e5" * 32
        with (
            patch.object(main, "SUPABASE", fake_supabase),
            patch.dict(os.environ, {main.OWNER_LINK_KEY_ENV: key}),
            TestClient(app) as owner_client,
        ):
            owner_login = owner_client.post(
                "/api/auth/owner-login",
                json={"key": key, "code": fake_supabase.access_code},
            )
            self.assertEqual(owner_login.status_code, 200, owner_login.text)
            self.assertEqual(
                owner_client.post(
                    "/api/owner/users/fake-workspace/status",
                    json={"disabled": True, "confirm": True},
                ).status_code,
                404,
            )
            self.assertEqual(
                owner_client.request(
                    "DELETE",
                    "/api/owner/users/fake-workspace",
                    json={"confirm": True},
                ).status_code,
                404,
            )

    def test_signup_creates_distinct_workspace_and_name_scoped_login(self) -> None:
        fake_supabase = FakeWorkspaceSupabase()
        with (
            patch.object(main, "SUPABASE", fake_supabase),
            patch.dict(os.environ, {main.OWNER_LINK_KEY_ENV: "d4" * 32}),
            TestClient(app) as owner_client,
            TestClient(app) as first_client,
            TestClient(app) as second_client,
        ):
            owner_signin = owner_client.post(
                "/api/auth/owner-login",
                json={"key": "d4" * 32, "code": fake_supabase.access_code},
            )
            self.assertEqual(owner_signin.status_code, 200, owner_signin.text)
            owner_id = owner_signin.json()["account"]["workspaceId"]
            owner_project = owner_client.get("/api/projects").json()[0]["id"]
            first = first_client.post(
                "/api/auth/signup",
                json={"name": "First User", "code": "first-code-123"},
            )
            second = second_client.post(
                "/api/auth/signup",
                json={"name": "Second User", "code": "second-code-123"},
            )
            self.assertEqual(first.status_code, 200, first.text)
            self.assertEqual(second.status_code, 200, second.text)
            first_id = first.json()["account"]["workspaceId"]
            second_id = second.json()["account"]["workspaceId"]
            self.assertNotEqual(first_id, second_id)

            first_projects = first_client.get("/api/projects").json()
            second_projects = second_client.get("/api/projects").json()
            self.assertNotEqual(first_projects[0]["id"], second_projects[0]["id"])
            self.assertEqual(
                fake_supabase.get_project(owner_project, owner_id)["workspace_id"],
                owner_id,
            )
            self.assertNotEqual(owner_project, first_projects[0]["id"])
            self.assertNotEqual(owner_project, second_projects[0]["id"])

            with TestClient(app) as signin:
                signed_in = signin.post(
                    "/api/auth/login",
                    json={"name": "FIRST USER", "code": "first-code-123"},
                )
                self.assertEqual(signed_in.status_code, 200, signed_in.text)
                self.assertEqual(
                    signed_in.json()["account"]["workspaceId"], first_id
                )

    def test_signup_is_rate_limited_per_ip(self) -> None:
        fake_supabase = FakeWorkspaceSupabase()
        with patch.object(main, "SUPABASE", fake_supabase):
            with TestClient(app, client=("192.0.2.40", 1234)) as client:
                for index in range(5):
                    created = client.post(
                        "/api/auth/signup",
                        json={
                            "name": f"Rate User {index}",
                            "code": "rate-limit-code",
                        },
                    )
                    self.assertEqual(created.status_code, 200, created.text)
                blocked = client.post(
                    "/api/auth/signup",
                    json={"name": "Rate User Last", "code": "rate-limit-code"},
                )
                self.assertEqual(blocked.status_code, 429)

    def test_account_deletion_requires_code_and_removes_only_that_workspace(self) -> None:
        fake_supabase = FakeWorkspaceSupabase()
        with patch.object(main, "SUPABASE", fake_supabase):
            with TestClient(app) as user_client:
                owner_id = fake_supabase.workspace["id"]
                created = user_client.post(
                    "/api/auth/signup",
                    json={"name": "Disposable", "code": "delete-code-123"},
                )
                self.assertEqual(created.status_code, 200, created.text)
                user_id = created.json()["account"]["workspaceId"]

                deleted = user_client.request(
                    "DELETE",
                    "/api/account",
                    json={"confirm": True, "code": "delete-code-123"},
                )
                self.assertEqual(deleted.status_code, 200, deleted.text)
                self.assertEqual(
                    fake_supabase.deleted_workspace, (user_id, False)
                )
                self.assertIsNone(fake_supabase.accounts[user_id]["code_hash"])
                self.assertIsNone(fake_supabase.accounts[user_id]["kaggle_username"])
                self.assertIsNone(fake_supabase.accounts[owner_id]["deleted_at"])

    def test_kaggle_token_is_verified_and_encrypted_without_returning_it(self) -> None:
        fake_supabase = FakeWorkspaceSupabase()
        token = "KGAT_fake_second_account"
        encryption_key = main.Fernet.generate_key().decode("ascii")
        with (
            patch.object(main, "SUPABASE", fake_supabase),
            patch.dict(
                os.environ, {"MIXAM_TOKEN_ENCRYPTION_KEY": encryption_key}
            ),
            patch.object(
                main.KaggleJobProvider,
                "verify_token",
                return_value="second-user",
            ),
        ):
            with TestClient(app) as client:
                created = client.post(
                    "/api/auth/signup",
                    json={"name": "Token User", "code": "token-code-123"},
                )
                self.assertEqual(created.status_code, 200, created.text)
                connected = client.post(
                    "/api/account/kaggle", json={"token": token}
                )
                self.assertEqual(connected.status_code, 200, connected.text)
                self.assertEqual(connected.json()["username"], "second-user")
                self.assertNotIn(token, connected.text)
                workspace_id = created.json()["account"]["workspaceId"]
                encrypted = fake_supabase.credentials[workspace_id]["encrypted_token"]
                self.assertNotEqual(encrypted, token)
                self.assertEqual(main._decrypt_kaggle_token(encrypted), token)

    def test_signin_is_limited_by_account_name_across_ips(self) -> None:
        fake_supabase = FakeWorkspaceSupabase()
        with patch.object(main, "SUPABASE", fake_supabase):
            with TestClient(app, client=("192.0.2.1", 1234)) as register_client:
                created = register_client.post(
                    "/api/auth/signup",
                    json={"name": "Rate Limited", "code": "some-code-123"},
                )
                self.assertEqual(created.status_code, 200, created.text)
            for index in range(5):
                client = TestClient(app, client=(f"192.0.2.{index + 2}", 1234))
                denied = client.post(
                    "/api/auth/login",
                    json={"name": "rate limited", "code": "wrong-code"},
                )
                client.close()
                self.assertEqual(denied.status_code, 401)
            with TestClient(app, client=("192.0.2.20", 1234)) as locked_client:
                blocked = locked_client.post(
                    "/api/auth/login",
                    json={"name": "RATE LIMITED", "code": "some-code-123"},
                )
                self.assertEqual(blocked.status_code, 429)

    def test_fake_second_account_uses_only_its_kaggle_process_environment(self) -> None:
        second_token = "KGAT_fake_second_account"
        captured_environment = {}
        completed = subprocess.CompletedProcess(
            ["fake-kaggle"], 0, stdout="fake run complete", stderr=""
        )

        def fake_process(arguments, *, cwd, env, **kwargs):
            self.assertEqual(env["KAGGLE_API_TOKEN"], second_token)
            self.assertNotIn("KAGGLE_USERNAME", env)
            self.assertNotIn("KAGGLE_KEY", env)
            self.assertEqual(env["HOME"], env["USERPROFILE"])
            self.assertEqual(env["HOME"], env["KAGGLE_CONFIG_DIR"])
            self.assertTrue(Path(env["HOME"]).is_dir())
            self.assertEqual(list(Path(env["HOME"]).iterdir()), [])
            captured_environment.update(env)
            return completed

        with patch.dict(
            os.environ,
            {
                "KAGGLE_API_TOKEN": "KGAT_fake_owner_account",
                "KAGGLE_USERNAME": "owner-user",
                "KAGGLE_KEY": "owner-key",
                "HOME": "C:\\saved-owner-home",
                "USERPROFILE": "C:\\saved-owner-profile",
                "KAGGLE_CONFIG_DIR": "C:\\saved-owner-kaggle",
                "SUPABASE_SECRET_KEY": "server-secret-placeholder",
                "MIXAM_TOKEN_ENCRYPTION_KEY": "server-encryption-placeholder",
            },
            clear=False,
        ), patch.object(
            kaggle_cli, "cli_executable", return_value="fake-kaggle"
        ), patch.object(
            kaggle_cli.subprocess, "run", side_effect=fake_process
        ) as process:
            result = kaggle_cli.run_cli_capture(
                ["auth-check"], token=second_token
            )

        self.assertEqual(result.stdout, "fake run complete")
        process.assert_called_once()
        self.assertNotIn("SUPABASE_SECRET_KEY", captured_environment)
        self.assertNotIn("MIXAM_TOKEN_ENCRYPTION_KEY", captured_environment)


class SupabaseStorageTests(unittest.TestCase):
    def test_job_upload_capability_is_job_bound_and_signed(self) -> None:
        with patch.dict(
            os.environ,
            {
                "SUPABASE_URL": "https://project.example",
                "SUPABASE_PUBLISHABLE_KEY": "publishable-placeholder",
                "SUPABASE_SECRET_KEY": "test-secret-key",
            },
        ):
            gateway = main.SupabaseGateway()

        capability = gateway.create_job_upload_capability(
            "workspace-id", "job-id"
        )

        self.assertEqual(
            gateway.verify_job_upload_capability(capability, "job-id"),
            "workspace-id",
        )
        with self.assertRaisesRegex(ValueError, "Invalid job upload capability"):
            gateway.verify_job_upload_capability(capability, "another-job")
        payload, signature = capability.split(".")
        tampered = f"{payload}.{signature[:-1]}{'A' if signature[-1] != 'A' else 'B'}"
        with self.assertRaisesRegex(ValueError, "Invalid job upload capability"):
            gateway.verify_job_upload_capability(tampered, "job-id")

    def test_missing_private_object_400_is_treated_as_not_uploaded(self) -> None:
        gateway = main.SupabaseGateway()
        response = httpx.Response(
            400,
            json={
                "statusCode": "404",
                "error": "not_found",
                "message": "Object not found",
                "code": "NoSuchKey",
            },
        )
        with patch("backend.app.supabase.httpx.get", return_value=response):
            self.assertIsNone(
                gateway.download_private_object_if_exists(
                    "generated-audio", "workspace/project/job/generated.wav"
                )
            )

    def test_unrecognized_private_object_400_still_surfaces(self) -> None:
        gateway = main.SupabaseGateway()
        response = httpx.Response(
            400,
            json={"error": "invalid_request", "message": "Invalid storage request"},
        )
        with patch("backend.app.supabase.httpx.get", return_value=response):
            with self.assertRaisesRegex(RuntimeError, "HTTP 400"):
                gateway.download_private_object_if_exists(
                    "generated-audio", "workspace/project/job/generated.wav"
                )

    def test_signed_url_includes_storage_api_prefix(self) -> None:
        with patch.dict(
            os.environ,
            {
                "SUPABASE_URL": "https://project.example",
                "SUPABASE_PUBLISHABLE_KEY": "publishable-placeholder",
                "SUPABASE_SECRET_KEY": "secret-placeholder",
            },
        ):
            gateway = main.SupabaseGateway()
        response = httpx.Response(
            200,
            json={"signedURL": "/object/sign/voice-references/sample.wav"},
        )
        with patch("backend.app.supabase.httpx.post", return_value=response):
            signed_url = gateway.signed_object_url(
                "voice-references", "workspace/voices/sample.wav"
            )

        self.assertEqual(
            urlsplit(signed_url).path,
            "/storage/v1/object/sign/voice-references/sample.wav",
        )

    def test_signed_upload_url_targets_exact_object_without_upsert(self) -> None:
        with patch.dict(
            os.environ,
            {
                "SUPABASE_URL": "https://project.example",
                "SUPABASE_PUBLISHABLE_KEY": "publishable-placeholder",
                "SUPABASE_SECRET_KEY": "secret-placeholder",
            },
        ):
            gateway = main.SupabaseGateway()
        response = httpx.Response(
            200,
            json={
                "url": "/object/upload/sign/generated-audio/workspace/project/job/generated.wav?token=opaque"
            },
        )
        with patch("backend.app.supabase.httpx.post", return_value=response) as post:
            signed_url = gateway.create_signed_upload_url(
                "generated-audio", "workspace/project/job/generated.wav"
            )

        self.assertEqual(
            urlsplit(signed_url).path,
            "/storage/v1/object/upload/sign/generated-audio/workspace/project/job/generated.wav",
        )
        self.assertTrue(urlsplit(signed_url).query.startswith("token="))
        self.assertIs(post.call_args.kwargs["json"]["upsert"], False)

    def test_signed_upload_url_can_be_refreshed_idempotently_for_job(self) -> None:
        with patch.dict(
            os.environ,
            {
                "SUPABASE_URL": "https://project.example",
                "SUPABASE_PUBLISHABLE_KEY": "publishable-placeholder",
                "SUPABASE_SECRET_KEY": "secret-placeholder",
            },
        ):
            gateway = main.SupabaseGateway()
        response = httpx.Response(
            200,
            json={"url": "/object/upload/sign/generated-audio/job/generated.wav"},
        )
        with patch("backend.app.supabase.httpx.post", return_value=response) as post:
            gateway.create_signed_upload_url(
                "generated-audio", "job/generated.wav", upsert=True
            )

        self.assertIs(post.call_args.kwargs["json"]["upsert"], True)

    def test_signed_upload_url_rejects_an_external_host(self) -> None:
        with patch.dict(
            os.environ,
            {
                "SUPABASE_URL": "https://project.example",
                "SUPABASE_PUBLISHABLE_KEY": "publishable-placeholder",
                "SUPABASE_SECRET_KEY": "secret-placeholder",
            },
        ):
            gateway = main.SupabaseGateway()
        response = httpx.Response(
            200,
            json={"url": "https://other.example/object/upload/sign/bucket/path?token=opaque"},
        )
        with patch("backend.app.supabase.httpx.post", return_value=response):
            with self.assertRaisesRegex(RuntimeError, "invalid signed upload URL"):
                gateway.create_signed_upload_url("generated-audio", "job/generated.wav")


class SupabaseJobRetryTests(unittest.TestCase):
    def test_database_reads_retry_transient_network_errors(self) -> None:
        gateway = main.SupabaseGateway()
        response = httpx.Response(200, json=[{"id": "project-id"}])
        with (
            patch(
                "backend.app.supabase.httpx.request",
                side_effect=[httpx.ConnectError("DNS lookup failed"), response],
            ) as request,
            patch("backend.app.supabase.time.sleep") as sleep,
        ):
            result = gateway._rest("GET", "projects")

        self.assertEqual(result, [{"id": "project-id"}])
        self.assertEqual(request.call_count, 2)
        sleep.assert_called_once()

    def test_job_save_retries_transient_server_errors(self) -> None:
        gateway = main.SupabaseGateway()
        with (
            patch.object(
                gateway,
                "_rest",
                side_effect=[RuntimeError("Supabase database request failed with HTTP 503."), None],
            ) as rest,
            patch("backend.app.supabase.time.sleep") as sleep,
        ):
            gateway.update_job("job-id", "workspace-id", {"status": "queued"})

        self.assertEqual(rest.call_count, 2)
        sleep.assert_called_once()

    def test_job_save_does_not_retry_permanent_client_errors(self) -> None:
        gateway = main.SupabaseGateway()
        with (
            patch.object(
                gateway,
                "_rest",
                side_effect=RuntimeError("Supabase database request failed with HTTP 400."),
            ) as rest,
            patch("backend.app.supabase.time.sleep") as sleep,
        ):
            with self.assertRaisesRegex(RuntimeError, "HTTP 400"):
                gateway.update_job("job-id", "workspace-id", {"status": "queued"})

        rest.assert_called_once()
        sleep.assert_not_called()


class KaggleDatasetTests(unittest.TestCase):
    def test_private_dataset_title_is_short_unique_and_deterministic(self) -> None:
        provider = KaggleJobProvider()
        first_id = uuid.uuid4().hex
        second_id = uuid.uuid4().hex
        with tempfile.TemporaryDirectory(prefix="mixam-dataset-test-") as temp_dir:
            root = Path(temp_dir)
            reference_audio = root / "reference.wav"
            reference_audio.write_bytes(b"test audio")
            titles = []
            for index, job_id in enumerate((first_id, second_id, first_id)):
                staging_root = root / f"dataset-{index}"
                with (
                    patch.object(provider, "_kernel_ref", return_value="owner/kernel"),
                    patch.object(provider, "_run_cli"),
                ):
                    provider._make_private_dataset(
                        staging_root,
                        {
                            "id": job_id,
                            "reference_text": "Reference transcript.",
                            "script": "Test narration.",
                            "language": "English",
                        },
                        reference_audio,
                    )
                metadata = json.loads(
                    (staging_root / "dataset-metadata.json").read_text(
                        encoding="utf-8"
                    )
                )
                title = metadata["title"]
                self.assertLessEqual(len(title), 50)
                self.assertIn(job_id, title)
                titles.append(title)

        self.assertEqual(titles[0], titles[2])
        self.assertNotEqual(titles[0], titles[1])

    def test_dataset_and_notebook_ids_use_the_connected_username(self) -> None:
        username = "second-account"
        provider = KaggleJobProvider(
            token="KGAT_fake-test-token", username=username
        )
        job_id = uuid.uuid4().hex
        job = {
            "id": job_id,
            "kaggle_username": username,
            "reference_text": "Voice transcript.",
            "script": "A test narration.",
            "language": "English",
        }
        self.assertEqual(
            provider._kernel_ref(job), f"{username}/mixam-notebook-{job_id}"
        )
        with tempfile.TemporaryDirectory(prefix="mixam-user-dataset-") as temp_dir:
            root = Path(temp_dir)
            reference = root / "reference.wav"
            reference.write_bytes(b"test audio")
            staging = root / "dataset"
            with patch.object(provider, "_run_cli"):
                dataset_id = provider._make_private_dataset(
                    staging, job, reference
                )
            metadata = json.loads(
                (staging / "dataset-metadata.json").read_text(encoding="utf-8")
            )
            self.assertEqual(dataset_id, f"{username}/mixam-job-{job_id}")
            self.assertEqual(metadata["id"], dataset_id)
            self.assertTrue(metadata["isPrivate"])
            kernel_dir = root / "kernel"
            with patch.object(
                provider,
                "_run_cli",
                return_value="Kernel version 7 successfully saved without running.",
            ) as run_cli:
                kernel_ref, version = provider._push_job_kernel(
                    dataset_id, job, kernel_dir
                )
            pushed_args = run_cli.call_args.args[0]
            self.assertIn("--no-run", pushed_args)
            kernel_metadata = json.loads(
                (kernel_dir / "kernel-metadata.json").read_text(encoding="utf-8")
            )
            self.assertEqual(kernel_ref, f"{username}/mixam-notebook-{job_id}")
            self.assertNotEqual(kernel_ref, dataset_id)
            self.assertEqual(kernel_metadata["id"], kernel_ref)
            self.assertEqual(kernel_metadata["dataset_sources"], [dataset_id])
            self.assertEqual(kernel_metadata["title"], f"Mixam Notebook {job_id}")
            self.assertIs(version, 7)

    def test_kaggle_cli_errors_name_the_failed_operation(self) -> None:
        provider = KaggleJobProvider(token="KGAT_fake-test-token")
        failed_result = type(
            "Result",
            (),
            {
                "returncode": 1,
                "stdout": "",
                "stderr": "403 Client Error: Forbidden for GetKernel",
            },
        )()
        with patch(
            "backend.app.kaggle_provider.kaggle_cli.run_cli_capture",
            return_value=failed_result,
        ):
            with self.assertRaisesRegex(KaggleJobError, "Kaggle kernels pull failed"):
                provider._run_cli(
                    ["kernels", "pull", "owner/kernel", "-p", "unused"]
                )

    def test_manual_job_retry_checks_dataset_without_pulling_private_kernel(self) -> None:
        provider = KaggleJobProvider(username="owner")
        job = {
            "id": uuid.uuid4().hex,
            "script": "A test narration.",
            "kaggle_dataset_id": "owner/mixam-job-test",
            "kaggle_kernel_ref": "owner/mixam-notebook-test",
            "kaggle_username": "owner",
        }
        calls = []

        def run_cli(arguments):
            calls.append(arguments)
            if arguments[:2] == ["datasets", "files"]:
                return json.dumps(
                    [{"name": "mixam-job.json"}, {"name": "reference.wav"}]
                )
            if arguments[:2] == ["datasets", "download"]:
                manifest_path = Path(arguments[arguments.index("--path") + 1])
                (manifest_path / "mixam-job.json").write_text(
                    json.dumps(
                        {
                            "job_id": job["id"],
                            "script": job["script"],
                            "signed_upload_url": "https://example.test/signed-upload",
                        }
                    ),
                    encoding="utf-8",
                )
            return ""

        with patch.object(provider, "_run_cli", side_effect=run_cli):
            kernel_ref = provider.verify_manual_job(job)

        self.assertEqual(kernel_ref, "owner/mixam-notebook-test")
        self.assertFalse(any(call[:2] == ["kernels", "pull"] for call in calls))


class SupabaseJobMappingTests(unittest.TestCase):
    def test_persisted_failure_message_is_exposed_as_frontend_error(self) -> None:
        error_message = "Kaggle dataset title validation failed."
        job = main.SupabaseGateway._job_row(
            {
                "id": "job-id",
                "workspace_id": "workspace-id",
                "project_id": "project-id",
                "status": "failed",
                "phase": "Generation failed.",
                "script": "Narration text.",
                "reference_text": "Reference transcript.",
                "error_message": error_message,
                "warning": None,
                "metrics": None,
                "created_at": "2026-01-01T00:00:00+00:00",
                "updated_at": "2026-01-01T00:00:00+00:00",
            }
        )

        response = main._public_job(job)

        self.assertEqual(response["error"], error_message)
        self.assertEqual(response["status"], "failed")
        self.assertNotIn("error_message", response)


class KaggleVersionTrackingTests(unittest.TestCase):
    def setUp(self) -> None:
        self.provider = KaggleJobProvider(
            token="KGAT_fake-test-token", username="fake-user"
        )
        self.job_id = uuid.uuid4().hex
        self.job = {
            "id": self.job_id,
            "reference_text": "Reference transcript.",
            "script": "Test narration.",
            "language": "English",
        }

    def test_kaggle_states_are_mapped_to_explicit_job_states(self) -> None:
        self.assertEqual(
            self.provider._status_state("KernelWorkerStatus.QUEUED"), "queued"
        )
        self.assertEqual(
            self.provider._status_state("KernelWorkerStatus.RUNNING"), "running"
        )
        self.assertEqual(
            self.provider._status_state("KernelWorkerStatus.COMPLETE"), "complete"
        )
        self.assertEqual(
            self.provider._status_state("KernelWorkerStatus.ERROR"), "failed"
        )
        self.assertEqual(
            self.provider._status_state("KernelWorkerStatus.CANCEL_ACKNOWLEDGED"),
            "failed",
        )

    def test_read_only_kaggle_calls_retry_transient_failures(self) -> None:
        result_value = type(
            "Result",
            (),
            {"returncode": 0, "stdout": "verified", "stderr": ""},
        )()
        with (
            patch(
                "backend.app.kaggle_provider.kaggle_cli.run_cli_capture",
                side_effect=[
                    RuntimeError("Remote disconnected"),
                    RuntimeError("Remote disconnected"),
                    result_value,
                ],
            ) as run_cli,
            patch("backend.app.kaggle_provider.time.sleep") as sleep,
        ):
            result = self.provider._run_cli(
                ["kernels", "pull", "owner/kernel", "--metadata"]
            )

        self.assertEqual(result, "verified")
        self.assertEqual(run_cli.call_count, 3)
        self.assertEqual(sleep.call_count, 2)

    def test_read_only_kaggle_calls_raise_network_error_after_retry_limit(self) -> None:
        with (
            patch(
                "backend.app.kaggle_provider.kaggle_cli.run_cli_capture",
                side_effect=RuntimeError("Remote disconnected"),
            ) as run_cli,
            patch("backend.app.kaggle_provider.time.sleep"),
        ):
            with self.assertRaises(KaggleNetworkError):
                self.provider._run_cli(
                    ["datasets", "files", "owner/dataset", "--format", "json"]
                )

        self.assertEqual(run_cli.call_count, 3)

    def _mock_kernel_directory(self, root: Path) -> Path:
        kernel_dir = root / "kernel"
        kernel_dir.mkdir()
        (kernel_dir / "kernel-metadata.json").write_text(
            json.dumps(
                {
                    "id": "owner/kernel",
                    "code_file": "worker.ipynb",
                    "dataset_sources": [],
                }
            ),
            encoding="utf-8",
        )
        (kernel_dir / "worker.ipynb").write_text(
            json.dumps(
                {
                    "cells": [
                        {
                            "cell_type": "code",
                            "execution_count": None,
                            "outputs": [],
                            "source": ["value = 1\n"],
                        }
                    ],
                    "metadata": {},
                    "nbformat": 4,
                    "nbformat_minor": 5,
                }
            ),
            encoding="utf-8",
        )
        return kernel_dir

    @staticmethod
    def _dataset_ready_cli_response(arguments, job):
        if arguments[:2] == ["datasets", "files"]:
            return json.dumps(
                [{"name": "mixam-job.json"}, {"name": "reference.wav"}]
            )
        if arguments[:2] == ["datasets", "download"]:
            download_root = Path(arguments[arguments.index("--path") + 1])
            (download_root / "mixam-job.json").write_text(
                json.dumps({"job_id": job["id"], "script": job["script"]}),
                encoding="utf-8",
            )
            return ""
        return None

    def test_manual_preparation_waits_until_dataset_is_ready_before_push(self) -> None:
        with tempfile.TemporaryDirectory(
            prefix="mixam-manual-dataset-readiness-"
        ) as temp_dir:
            root = Path(temp_dir)
            kernel_dir = self._mock_kernel_directory(root)
            reference_path = root / "reference.wav"
            reference_path.write_bytes(b"mock reference")
            calls = []
            file_listing_attempts = 0

            def run_cli(arguments):
                nonlocal file_listing_attempts
                calls.append(arguments)
                if arguments[:2] == ["datasets", "files"]:
                    file_listing_attempts += 1
                    if file_listing_attempts == 1:
                        return json.dumps([])
                ready_response = self._dataset_ready_cli_response(
                    arguments, self.job
                )
                if ready_response is not None:
                    return ready_response
                if arguments[:2] == ["kernels", "push"]:
                    return "Kernel version 14 successfully saved without running."
                return ""

            with (
                patch("backend.app.kaggle_provider.KERNEL_DIR", kernel_dir),
                patch("backend.app.kaggle_provider.time.sleep") as sleep,
                patch.object(self.provider, "_run_cli", side_effect=run_cli),
            ):
                self.provider.prepare_manual(self.job, reference_path, None)

        self.assertEqual(file_listing_attempts, 2)
        sleep.assert_called_once()
        self.assertLessEqual(sleep.call_args.args[0], 2)
        first_push = next(
            index
            for index, call in enumerate(calls)
            if call[:2] == ["kernels", "push"]
        )
        last_download = max(
            index
            for index, call in enumerate(calls)
            if call[:2] == ["datasets", "download"]
        )
        self.assertLess(last_download, first_push)

    def test_manual_preparation_injects_job_upload_capability_into_notebook(self) -> None:
        job = {
            **self.job,
            "kaggle_username": "owner",
            "upload_capability": "job-scoped-capability",
            "upload_url_endpoint":
                "https://mixam.example/api/jobs/job-id/upload-url",
        }
        with tempfile.TemporaryDirectory(
            prefix="mixam-manual-upload-capability-"
        ) as temp_dir:
            root = Path(temp_dir)
            kernel_dir = self._mock_kernel_directory(root)
            template = {
                "cells": [
                    {
                        "id": "setup",
                        "cell_type": "code",
                        "execution_count": None,
                        "metadata": {},
                        "outputs": [],
                        "source": [
                            "JOB_UPLOAD_CAPABILITY = None\n",
                            "JOB_UPLOAD_URL_ENDPOINT = None\n",
                        ],
                    }
                ],
                "metadata": {},
                "nbformat": 4,
                "nbformat_minor": 5,
            }
            (kernel_dir / "worker.ipynb").write_text(
                json.dumps(template), encoding="utf-8"
            )
            reference_path = root / "reference.wav"
            reference_path.write_bytes(b"mock reference")
            staged_notebook = {}
            staged_manifest = {}
            dataset_id = f"owner/mixam-job-{self.job_id}"

            def run_cli(arguments):
                if arguments[:2] == ["datasets", "create"]:
                    dataset_root = Path(arguments[arguments.index("-p") + 1])
                    staged_manifest.update(
                        json.loads(
                            (dataset_root / "mixam-job.json").read_text(
                                encoding="utf-8"
                            )
                        )
                    )
                    return ""
                if arguments[:2] == ["datasets", "files"]:
                    return json.dumps(
                        [{"name": "mixam-job.json"}, {"name": "reference.wav"}]
                    )
                if arguments[:2] == ["datasets", "download"]:
                    download_root = Path(arguments[arguments.index("--path") + 1])
                    (download_root / "mixam-job.json").write_text(
                        json.dumps(
                            {
                                "job_id": job["id"],
                                "script": job["script"],
                                "upload_capability": job["upload_capability"],
                                "upload_url_endpoint": job["upload_url_endpoint"],
                            }
                        ),
                        encoding="utf-8",
                    )
                    return ""
                if arguments[:2] == ["kernels", "push"]:
                    push_root = Path(arguments[arguments.index("-p") + 1])
                    staged_notebook.update(
                        json.loads(
                            (push_root / "worker.ipynb").read_text(
                                encoding="utf-8"
                            )
                        )
                    )
                    return "Kernel version 19 successfully saved without running."
                return ""

            with (
                patch("backend.app.kaggle_provider.KERNEL_DIR", kernel_dir),
                patch.object(self.provider, "_run_cli", side_effect=run_cli),
            ):
                self.provider.prepare_manual(
                    job,
                    reference_path,
                    "https://storage.example/upload?token=fallback",
                )

        source = "".join(staged_notebook["cells"][0]["source"])
        self.assertIn(
            "JOB_UPLOAD_CAPABILITY = \"job-scoped-capability\"", source
        )
        self.assertIn(
            "JOB_UPLOAD_URL_ENDPOINT = "
            "\"https://mixam.example/api/jobs/job-id/upload-url\"",
            source,
        )
        self.assertNotIn("SUPABASE_SECRET_KEY", source)
        self.assertEqual(
            staged_manifest["signed_upload_url"],
            "https://storage.example/upload?token=fallback",
        )
        self.assertEqual(
            staged_manifest["upload_capability"], "job-scoped-capability"
        )

    def test_manual_input_repair_reuses_dataset_and_does_not_run_notebook(self) -> None:
        job = {
            "id": self.job_id,
            "script": self.job["script"],
            "reference_text": self.job["reference_text"],
            "language": "English",
            "kaggle_username": "owner",
            "kaggle_dataset_id": f"owner/mixam-job-{self.job_id}",
            "kaggle_kernel_ref": f"owner/mixam-notebook-{self.job_id}",
        }
        with tempfile.TemporaryDirectory(prefix="mixam-manual-repair-test-") as temp_dir:
            root = Path(temp_dir)
            kernel_dir = self._mock_kernel_directory(root)
            calls = []
            pushed_metadata = {}

            def run_cli(arguments):
                nonlocal pushed_metadata
                calls.append(arguments)
                if arguments[:2] == ["datasets", "files"]:
                    return json.dumps(
                        [{"name": "mixam-job.json"}, {"name": "reference.wav"}]
                    )
                if arguments[:2] == ["datasets", "download"]:
                    manifest_path = Path(arguments[arguments.index("--path") + 1])
                    (manifest_path / "mixam-job.json").write_text(
                        json.dumps(
                            {
                                "job_id": job["id"],
                                "script": job["script"],
                                "signed_upload_url": "https://example.test/upload",
                            }
                        ),
                        encoding="utf-8",
                    )
                if arguments[:2] == ["kernels", "push"]:
                    push_root = Path(arguments[arguments.index("-p") + 1])
                    pushed_metadata = json.loads(
                        (push_root / "kernel-metadata.json").read_text(
                            encoding="utf-8"
                        )
                    )
                    return "Kernel version 15 successfully saved without running."
                return ""

            with (
                patch("backend.app.kaggle_provider.KERNEL_DIR", kernel_dir),
                patch.object(self.provider, "_run_cli", side_effect=run_cli),
            ):
                kernel_ref, version = self.provider.repair_manual_job(job)

        self.assertEqual(kernel_ref, job["kaggle_kernel_ref"])
        self.assertEqual(version, 15)
        self.assertEqual(
            pushed_metadata["dataset_sources"], [job["kaggle_dataset_id"]]
        )
        self.assertFalse(any(call[:2] == ["datasets", "create"] for call in calls))
        self.assertFalse(any(call[:2] == ["kernels", "run"] for call in calls))

    def test_manual_preparation_pushes_notebook_without_starting_a_run(self) -> None:
        with tempfile.TemporaryDirectory(prefix="mixam-manual-test-") as temp_dir:
            root = Path(temp_dir)
            kernel_dir = self._mock_kernel_directory(root)
            expected_code = (kernel_dir / "worker.ipynb").read_bytes()
            reference_path = root / "reference.wav"
            reference_path.write_bytes(b"mock reference")
            calls = []
            manifests = []
            pushed_metadata = {}
            pushed_code = b""

            def run_cli(arguments):
                nonlocal pushed_metadata, pushed_code
                calls.append(arguments)
                if arguments[:2] == ["datasets", "create"]:
                    manifest = Path(arguments[arguments.index("-p") + 1]) / "mixam-job.json"
                    manifests.append(json.loads(manifest.read_text(encoding="utf-8")))
                ready_response = self._dataset_ready_cli_response(
                    arguments, self.job
                )
                if ready_response is not None:
                    return ready_response
                if arguments[:2] == ["kernels", "push"]:
                    push_root = Path(arguments[arguments.index("-p") + 1])
                    pushed_metadata = json.loads(
                        (push_root / "kernel-metadata.json").read_text(encoding="utf-8")
                    )
                    pushed_code = (push_root / "worker.ipynb").read_bytes()
                    return "Kernel version 14 successfully saved without running."
                return ""

            with (
                patch("backend.app.kaggle_provider.KERNEL_DIR", kernel_dir),
                patch.object(
                    self.provider,
                    "_kernel_ref",
                    return_value=f"owner/mixam-notebook-{self.job_id}",
                ),
                patch.object(self.provider, "_run_cli", side_effect=run_cli),
            ):
                dataset_id, kernel_ref, version = self.provider.prepare_manual(
                    self.job,
                    reference_path,
                    "https://project.example/signed-upload?token=opaque",
                )

        push = next(call for call in calls if call[:2] == ["kernels", "push"])
        self.assertIn("--no-run", push)
        self.assertFalse(any(call[:2] == ["kernels", "pull"] for call in calls))
        self.assertFalse(any(call[:2] == ["kernels", "run"] for call in calls))
        self.assertIn("owner/mixam-job-" + self.job_id, pushed_metadata["dataset_sources"])
        self.assertEqual(pushed_code, expected_code)
        self.assertEqual(
            manifests[0]["signed_upload_url"],
            "https://project.example/signed-upload?token=opaque",
        )
        self.assertEqual((dataset_id, kernel_ref, version), (
            "owner/mixam-job-" + self.job_id,
            "owner/mixam-notebook-" + self.job_id,
            14,
        ))

    def test_manual_preparation_accepts_successful_push_without_version(self) -> None:
        with tempfile.TemporaryDirectory(prefix="mixam-manual-no-version-") as temp_dir:
            root = Path(temp_dir)
            kernel_dir = self._mock_kernel_directory(root)
            reference_path = root / "reference.wav"
            reference_path.write_bytes(b"mock reference")
            calls = []

            def run_cli(arguments):
                calls.append(arguments)
                ready_response = self._dataset_ready_cli_response(
                    arguments, self.job
                )
                if ready_response is not None:
                    return ready_response
                if arguments[:2] == ["kernels", "push"]:
                    return "Kernel pushed successfully."
                return ""

            with (
                patch("backend.app.kaggle_provider.KERNEL_DIR", kernel_dir),
                patch.object(
                    self.provider,
                    "_kernel_ref",
                    return_value=f"owner/mixam-notebook-{self.job_id}",
                ),
                patch.object(self.provider, "_run_cli", side_effect=run_cli),
            ):
                dataset_id, kernel_ref, version = self.provider.prepare_manual(
                    self.job,
                    reference_path,
                    None,
                )

        self.assertEqual(dataset_id, "owner/mixam-job-" + self.job_id)
        self.assertEqual(kernel_ref, "owner/mixam-notebook-" + self.job_id)
        self.assertIsNone(version)
        self.assertFalse(any(call[:2] == ["kernels", "pull"] for call in calls))
        self.assertFalse(any(call[:2] == ["kernels", "run"] for call in calls))

    def test_manual_preparation_rejects_kaggle_dropping_job_dataset(self) -> None:
        with tempfile.TemporaryDirectory(prefix="mixam-manual-invalid-source-") as temp_dir:
            root = Path(temp_dir)
            kernel_dir = self._mock_kernel_directory(root)
            reference_path = root / "reference.wav"
            reference_path.write_bytes(b"mock reference")

            def run_cli(arguments):
                ready_response = self._dataset_ready_cli_response(
                    arguments, self.job
                )
                if ready_response is not None:
                    return ready_response
                if arguments[:2] == ["kernels", "push"]:
                    return (
                        "The following are not valid dataset sources and could not "
                        "be added to the kernel: ['owner/mixam-job-test']\n"
                        "Kernel version 14 successfully saved without running."
                    )
                return ""

            with (
                patch("backend.app.kaggle_provider.KERNEL_DIR", kernel_dir),
                patch.object(
                    self.provider,
                    "_kernel_ref",
                    return_value=f"owner/mixam-notebook-{self.job_id}",
                ),
                patch.object(self.provider, "_run_cli", side_effect=run_cli),
            ):
                with self.assertRaisesRegex(
                    KaggleJobError, "without attaching this job's private dataset"
                ):
                    self.provider.prepare_manual(
                        self.job,
                        reference_path,
                        None,
                    )

    def test_manual_preparation_rejects_alternate_dataset_source_warning(self) -> None:
        with tempfile.TemporaryDirectory(prefix="mixam-manual-rejected-source-") as temp_dir:
            root = Path(temp_dir)
            kernel_dir = self._mock_kernel_directory(root)
            reference_path = root / "reference.wav"
            reference_path.write_bytes(b"mock reference")

            def run_cli(arguments):
                ready_response = self._dataset_ready_cli_response(
                    arguments, self.job
                )
                if ready_response is not None:
                    return ready_response
                if arguments[:2] == ["kernels", "push"]:
                    return (
                        "WARNING: Dataset source was rejected; unable to attach "
                        "owner/mixam-job-test."
                    )
                return ""

            with (
                patch("backend.app.kaggle_provider.KERNEL_DIR", kernel_dir),
                patch.object(
                    self.provider,
                    "_kernel_ref",
                    return_value=f"owner/mixam-notebook-{self.job_id}",
                ),
                patch.object(self.provider, "_run_cli", side_effect=run_cli),
            ):
                with self.assertRaisesRegex(
                    KaggleJobError, "without attaching this job's private dataset"
                ):
                    self.provider.prepare_manual(
                        self.job,
                        reference_path,
                        None,
                    )

    def test_manual_setup_failure_marks_job_failed_and_releases_lease(self) -> None:
        job = {
            "id": "manual-job-id",
            "owner_id": "workspace-id",
            "status": "queued",
            "kaggle_submission_state": "manual_preparing",
        }
        with tempfile.TemporaryDirectory(prefix="mixam-manual-failed-") as temp_dir:
            reference_path = Path(temp_dir) / "reference.wav"
            reference_path.write_bytes(b"mock reference")
            fake_supabase = MagicMock()
            fake_supabase.enabled = True
            fake_supabase.release_kaggle_lease.return_value = True
            with (
                patch.object(main, "SUPABASE", fake_supabase),
                patch.object(main.STORE, "update_job"),
                patch.object(main, "_provider_for_workspace", return_value=main.PROVIDER),
                patch.object(
                    main.PROVIDER,
                    "prepare_manual",
                    side_effect=KaggleJobError("Pulled notebook verification failed."),
                ),
            ):
                main._prepare_manual_job(job, reference_path, None, main.PROVIDER)

            updates = fake_supabase.update_job.call_args.args[2]
            self.assertEqual(updates["status"], "failed")
            self.assertEqual(updates["kaggle_submission_state"], "manual_failed")
            self.assertEqual(
                fake_supabase.release_kaggle_lease.call_args.args,
                ("workspace-id", "manual-job-id"),
            )
            self.assertEqual(job["status"], "failed")
            self.assertFalse(reference_path.exists())

    def test_versionless_manual_setup_is_saved_as_ready(self) -> None:
        job = {
            "id": "manual-job-id",
            "owner_id": "workspace-id",
            "status": "queued",
            "kaggle_submission_state": "manual_preparing",
        }
        with tempfile.TemporaryDirectory(prefix="mixam-manual-ready-") as temp_dir:
            reference_path = Path(temp_dir) / "reference.wav"
            reference_path.write_bytes(b"mock reference")
            fake_supabase = MagicMock()
            fake_supabase.enabled = True

            def prepare_manual(
                job,
                reference_path,
                signed_upload_url,
                *,
                on_dataset_created,
                on_notebook_pushed,
            ):
                dataset_id = "owner/mixam-job-" + job["id"]
                on_dataset_created(dataset_id)
                on_notebook_pushed("owner/kernel", None)
                return dataset_id, "owner/kernel", None

            with (
                patch.object(main, "SUPABASE", fake_supabase),
                patch.object(main.STORE, "update_job"),
                patch.object(main, "_provider_for_workspace", return_value=main.PROVIDER),
                patch.object(
                    main.PROVIDER, "prepare_manual", side_effect=prepare_manual
                ),
            ):
                main._prepare_manual_job(job, reference_path, None, main.PROVIDER)

            ready_update = fake_supabase.update_job.call_args.args[2]
            self.assertEqual(ready_update["kaggle_version"], None)
            self.assertEqual(ready_update["kaggle_submission_state"], "manual_ready")
            self.assertEqual(job["kaggle_submission_state"], "manual_ready")
            fake_supabase.release_kaggle_lease.assert_not_called()
            self.assertFalse(reference_path.exists())

    def test_retry_check_marks_existing_manual_job_ready_without_repreparing(self) -> None:
        job = {
            "id": "manual-retry-job",
            "owner_id": "workspace-id",
            "project_id": "project-id",
            "status": "queued",
            "phase": "Kaggle check paused.",
            "script": "Existing narration.",
            "reference_text": "Voice reference transcript.",
            "created_at": main._now(),
            "updated_at": main._now(),
            "kaggle_dataset_id": "owner/mixam-job-manual-retry-job",
            "kaggle_submission_state": "manual_preparing",
        }
        fake_supabase = MagicMock()
        fake_supabase.enabled = True
        fake_supabase.get_job.return_value = job
        fake_supabase.get_kaggle_lease.return_value = {"job_id": job["id"]}

        with (
            patch.object(main, "SUPABASE", fake_supabase),
            patch.object(main.STORE, "update_job"),
            patch.object(main, "_provider_for_workspace", return_value=main.PROVIDER),
            patch.object(
                main.PROVIDER, "verify_manual_job", return_value="owner/kernel"
            ) as verify,
            patch.object(main.PROVIDER, "prepare_manual") as prepare,
        ):
            result = asyncio.run(
                main.retry_manual_job_check(job["id"], "workspace-id")
            )

        self.assertTrue(result["manualReady"])
        self.assertEqual(result["kaggleNotebookUrl"], "https://www.kaggle.com/code/owner/kernel")
        verify.assert_called_once_with(job)
        prepare.assert_not_called()
        updates = fake_supabase.update_job.call_args.args[2]
        self.assertEqual(updates["kaggle_submission_state"], "manual_ready")
        fake_supabase.release_kaggle_lease.assert_not_called()

    def test_retry_check_keeps_job_and_lease_on_transient_kaggle_error(self) -> None:
        job = {
            "id": "manual-retry-network-job",
            "owner_id": "workspace-id",
            "project_id": "project-id",
            "status": "queued",
            "phase": "Kaggle check paused.",
            "script": "Existing narration.",
            "reference_text": "Voice reference transcript.",
            "created_at": main._now(),
            "updated_at": main._now(),
            "kaggle_dataset_id": "owner/mixam-job-network",
            "kaggle_submission_state": "manual_preparing",
        }
        fake_supabase = MagicMock()
        fake_supabase.enabled = True
        fake_supabase.get_job.return_value = job
        fake_supabase.get_kaggle_lease.return_value = {"job_id": job["id"]}

        with (
            patch.object(main, "SUPABASE", fake_supabase),
            patch.object(main.STORE, "update_job"),
            patch.object(main, "_provider_for_workspace", return_value=main.PROVIDER),
            patch.object(
                main.PROVIDER,
                "verify_manual_job",
                side_effect=KaggleNetworkError("read-only check unavailable"),
            ),
        ):
            with self.assertRaises(main.HTTPException) as raised:
                asyncio.run(
                    main.retry_manual_job_check(job["id"], "workspace-id")
                )

        self.assertEqual(raised.exception.status_code, 503)
        updates = fake_supabase.update_job.call_args.args[2]
        self.assertEqual(updates["status"], "queued")
        self.assertEqual(
            updates["kaggle_submission_state"], "manual_preparing"
        )
        self.assertIn("existing dataset is kept", updates["error_message"])
        fake_supabase.release_kaggle_lease.assert_not_called()


class ManualInputRepairTests(unittest.TestCase):
    @staticmethod
    def _job() -> dict:
        return {
            "id": "repair-job",
            "workspace_id": "workspace-id",
            "owner_id": "workspace-id",
            "project_id": "project-id",
            "status": "queued",
            "phase": "Ready for Kaggle.",
            "script": "Narration.",
            "reference_text": "Reference.",
            "error": None,
            "warning": None,
            "metrics": None,
            "created_at": main._now(),
            "updated_at": main._now(),
            "kaggle_username": "owner",
            "kaggle_kernel_ref": "owner/mixam-notebook-repair-job",
            "kaggle_version": 14,
            "kaggle_dataset_id": "owner/mixam-job-repair-job",
            "kaggle_submission_state": "manual_ready",
        }

    def test_repairs_existing_job_after_exact_run_is_terminal(self) -> None:
        job = self._job()
        supabase = MagicMock()
        supabase.enabled = True
        supabase.get_job.return_value = job
        supabase.get_kaggle_lease.return_value = {"job_id": job["id"]}
        provider = MagicMock()
        provider.get_run_state.return_value = ("failed", "KernelWorkerStatus.ERROR")
        provider.repair_manual_job.return_value = (
            "owner/mixam-notebook-repair-job",
            15,
        )

        with (
            patch.object(main, "SUPABASE", supabase),
            patch.object(main, "_provider_for_workspace", return_value=provider),
            patch.object(main, "_write_job_update") as write_update,
        ):
            result = asyncio.run(
                main.repair_manual_job_input(job["id"], "workspace-id")
            )

        provider.get_run_state.assert_called_once_with(
            "owner/mixam-notebook-repair-job", 14
        )
        provider.repair_manual_job.assert_called_once_with(job)
        write_update.assert_called_once()
        update_fields = write_update.call_args.kwargs
        self.assertEqual(
            update_fields["kaggle_kernel_ref"],
            "owner/mixam-notebook-repair-job",
        )
        self.assertEqual(update_fields["kaggle_version"], 15)
        self.assertEqual(
            job["kaggle_dataset_id"], "owner/mixam-job-repair-job"
        )
        self.assertTrue(result["manualReady"])
        self.assertTrue(result["manualInputRepairAvailable"])
        self.assertEqual(
            result["kaggleNotebookUrl"],
            "https://www.kaggle.com/code/owner/mixam-notebook-repair-job",
        )

    def test_does_not_repair_while_exact_kaggle_run_is_active(self) -> None:
        job = self._job()
        supabase = MagicMock()
        supabase.enabled = True
        supabase.get_job.return_value = job
        supabase.get_kaggle_lease.return_value = {"job_id": job["id"]}
        provider = MagicMock()
        provider.get_run_state.return_value = ("running", "KernelWorkerStatus.RUNNING")

        with (
            patch.object(main, "SUPABASE", supabase),
            patch.object(main, "_provider_for_workspace", return_value=provider),
            patch.object(main, "_write_job_update") as write_update,
        ):
            with self.assertRaises(main.HTTPException) as raised:
                asyncio.run(
                    main.repair_manual_job_input(job["id"], "workspace-id")
                )

        self.assertEqual(raised.exception.status_code, 409)
        provider.repair_manual_job.assert_not_called()
        write_update.assert_not_called()


class SafeStaleJobFailureTests(unittest.TestCase):
    @staticmethod
    def _job() -> dict:
        old_time = "2000-01-01T00:00:00+00:00"
        return {
            "id": "stale-job",
            "workspace_id": "workspace-id",
            "owner_id": "workspace-id",
            "project_id": "project-id",
            "status": "running",
            "phase": "Waiting for Kaggle.",
            "script": "Narration.",
            "reference_text": "Reference.",
            "error": None,
            "warning": None,
            "metrics": None,
            "created_at": old_time,
            "updated_at": old_time,
            "kaggle_kernel_ref": "owner/kernel",
            "kaggle_version": 8,
            "kaggle_dataset_id": "owner/dataset",
            "kaggle_submission_state": "submitted",
            "kaggle_submitted_at": old_time,
        }

    def test_stale_queued_run_cannot_release_the_shared_worker(self) -> None:
        class FakeSupabase:
            enabled = True
            job = SafeStaleJobFailureTests._job()

            def get_job(self, job_id, workspace_id):
                return self.job

            def fail_kaggle_job(self, job_id, workspace_id, error):
                raise AssertionError("A queued Kaggle run must not be released.")

        with (
            patch.object(main, "SUPABASE", FakeSupabase()),
            patch.object(main, "_provider_for_workspace", return_value=main.PROVIDER),
            patch.object(main.PROVIDER, "get_run_state", return_value=("queued", "queued")),
        ):
            with self.assertRaises(main.HTTPException) as raised:
                asyncio.run(main.fail_stale_job("stale-job", "workspace-id"))

        self.assertEqual(raised.exception.status_code, 409)

    def test_queued_manual_job_can_be_checked_without_start_timestamp(self) -> None:
        class FakeSupabase:
            enabled = True
            job = SafeStaleJobFailureTests._job()
            job.update(
                {
                    "status": "queued",
                    "kaggle_submission_state": "manual_ready",
                }
            )
            job.pop("kaggle_submitted_at")

            def get_job(self, job_id, workspace_id):
                return self.job

            def fail_kaggle_job(self, job_id, workspace_id, error):
                self.job.update(
                    {
                        "status": "failed",
                        "phase": "Generation failed.",
                        "error": error,
                    }
                )
                return True

        supabase = FakeSupabase()
        self.assertTrue(main._public_job(supabase.job)["canMarkFailed"])
        with (
            patch.object(main, "SUPABASE", supabase),
            patch.object(main, "_provider_for_workspace", return_value=main.PROVIDER),
            patch.object(
                main.PROVIDER, "get_run_state", return_value=("failed", "failed")
            ),
        ):
            response = asyncio.run(
                main.fail_stale_job("stale-job", "workspace-id")
            )

        self.assertEqual(response["status"], "failed")
        self.assertIn("terminal state", response["error"])

    def test_queued_manual_job_still_holds_lease_if_kaggle_is_running(self) -> None:
        class FakeSupabase:
            enabled = True
            job = SafeStaleJobFailureTests._job()
            job.update(
                {
                    "status": "queued",
                    "kaggle_submission_state": "manual_ready",
                }
            )
            job.pop("kaggle_submitted_at")

            def get_job(self, job_id, workspace_id):
                return self.job

            def fail_kaggle_job(self, job_id, workspace_id, error):
                raise AssertionError("A running Kaggle notebook must retain the lease.")

        with (
            patch.object(main, "SUPABASE", FakeSupabase()),
            patch.object(main, "_provider_for_workspace", return_value=main.PROVIDER),
            patch.object(
                main.PROVIDER, "get_run_state", return_value=("running", "running")
            ),
        ):
            with self.assertRaises(main.HTTPException) as raised:
                asyncio.run(main.fail_stale_job("stale-job", "workspace-id"))

        self.assertEqual(raised.exception.status_code, 409)

    def test_stopped_exact_version_can_be_marked_failed(self) -> None:
        class FakeSupabase:
            enabled = True
            job = SafeStaleJobFailureTests._job()

            def get_job(self, job_id, workspace_id):
                return self.job

            def fail_kaggle_job(self, job_id, workspace_id, error):
                self.job.update(
                    {
                        "status": "failed",
                        "phase": "Generation failed.",
                        "error": error,
                    }
                )
                return True

        supabase = FakeSupabase()
        with (
            patch.object(main, "SUPABASE", supabase),
            patch.object(main, "_provider_for_workspace", return_value=main.PROVIDER),
            patch.object(main.PROVIDER, "get_run_state", return_value=("failed", "failed")),
        ):
            response = asyncio.run(main.fail_stale_job("stale-job", "workspace-id"))

        self.assertEqual(response["status"], "failed")
        self.assertIn("terminal state", response["error"])

    def test_second_job_is_rejected_while_shared_worker_is_leased(self) -> None:
        class BusySupabase:
            enabled = True

            def get_project(self, project_id, workspace_id):
                return {"id": project_id}

            def get_voice_profile(self, profile_id, workspace_id):
                return {
                    "id": profile_id,
                    "transcript": "Reference transcript.",
                    "storage_path": "workspace/voice.wav",
                }

            def get_kaggle_lease(self, workspace_id):
                return {"workspace_id": workspace_id, "job_id": "already-running"}

            def list_active_jobs(self, workspace_id):
                return [{"id": "already-running", "status": "running"}]

        with (
            patch.object(main, "SUPABASE", BusySupabase()),
            patch.object(main, "_provider_for_workspace", return_value=main.PROVIDER),
        ):
            with self.assertRaises(main.HTTPException) as raised:
                asyncio.run(
                    main.create_job(
                        main.BackgroundTasks(),
                        "project-id",
                        "voice-id",
                        "Narration.",
                        "true",
                        "workspace-id",
                    )
                )

        self.assertEqual(raised.exception.status_code, 409)


class KaggleRecoveryStartupTests(unittest.TestCase):
    def test_retired_automatic_job_is_not_resumed_or_changed(self) -> None:
        job = {
            "id": "job-id",
            "owner_id": "workspace-id",
            "status": "running",
            "kaggle_submission_state": "submitted",
            "kaggle_kernel_ref": "owner/kernel",
            "kaggle_version": 12,
            "kaggle_dataset_id": "owner/dataset",
        }

        class FakeSupabase:
            enabled = True

            def list_active_jobs(self):
                return [job]

            def list_kaggle_leases(self):
                return [{"workspace_id": "workspace-id", "job_id": "job-id"}]

            def get_kaggle_lease(self, workspace_id):
                return {"workspace_id": workspace_id, "job_id": "job-id"}

        original_job = dict(job)
        with (
            patch.object(main, "SUPABASE", FakeSupabase()),
            patch("backend.app.main.threading.Thread") as thread,
        ):
            main.recover_persisted_kaggle_job()

        thread.assert_not_called()
        self.assertEqual(job, original_job)

    def test_ambiguous_submission_is_never_started_again(self) -> None:
        job = {
            "id": "job-id",
            "owner_id": "workspace-id",
            "status": "queued",
            "kaggle_submission_state": "submitting",
            "kaggle_kernel_ref": None,
            "kaggle_version": None,
        }

        class FakeSupabase:
            enabled = True

            def list_active_jobs(self):
                return [job]

            def list_kaggle_leases(self):
                return [{"workspace_id": "workspace-id", "job_id": "job-id"}]

            def get_kaggle_lease(self, workspace_id):
                return {"workspace_id": workspace_id, "job_id": "job-id"}

        with (
            patch.object(main, "SUPABASE", FakeSupabase()),
            patch("backend.app.main.threading.Thread") as thread,
        ):
            main.recover_persisted_kaggle_job()

        thread.assert_not_called()


if __name__ == "__main__":
    unittest.main()
