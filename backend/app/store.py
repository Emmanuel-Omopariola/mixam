from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator


class LocalWorkerBusyError(RuntimeError):
    pass


class LocalStore:
    def __init__(self, database_path: Path) -> None:
        self.database_path = database_path
        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as connection:
            connection.executescript(
                """
                PRAGMA journal_mode=WAL;
                CREATE TABLE IF NOT EXISTS projects (
                    id TEXT PRIMARY KEY,
                    owner_id TEXT NOT NULL,
                    name TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS jobs (
                    id TEXT PRIMARY KEY,
                    owner_id TEXT NOT NULL,
                    project_id TEXT NOT NULL REFERENCES projects(id),
                    status TEXT NOT NULL,
                    phase TEXT NOT NULL,
                    script TEXT NOT NULL,
                    reference_text TEXT NOT NULL,
                    error TEXT,
                    warning TEXT,
                    output_path TEXT,
                    metrics_json TEXT,
                    kaggle_kernel_ref TEXT,
                    kaggle_version INTEGER,
                    kaggle_dataset_id TEXT,
                    kaggle_submission_state TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS jobs_owner_created
                    ON jobs(owner_id, created_at DESC);
                CREATE TABLE IF NOT EXISTS voice_profiles (
                    id TEXT PRIMARY KEY,
                    workspace_id TEXT NOT NULL,
                    name TEXT NOT NULL,
                    transcript TEXT NOT NULL,
                    storage_path TEXT NOT NULL,
                    duration_seconds REAL NOT NULL,
                    sample_rate INTEGER NOT NULL,
                    channels INTEGER NOT NULL,
                    file_size_bytes INTEGER NOT NULL,
                    metadata_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS voice_profiles_workspace_created
                    ON voice_profiles(workspace_id, created_at DESC);
                """
            )
            columns = {
                row["name"]
                for row in connection.execute("PRAGMA table_info(jobs)").fetchall()
            }
            for name, sql_type in (
                ("kaggle_kernel_ref", "TEXT"),
                ("kaggle_version", "INTEGER"),
                ("kaggle_dataset_id", "TEXT"),
                ("kaggle_submission_state", "TEXT"),
            ):
                if name not in columns:
                    connection.execute(
                        f"ALTER TABLE jobs ADD COLUMN {name} {sql_type}"
                    )

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        connection = sqlite3.connect(self.database_path, timeout=20)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys=ON")
        try:
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def list_projects(self, owner_id: str) -> list[dict[str, Any]]:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT id, owner_id, name, created_at FROM projects "
                "WHERE owner_id = ? ORDER BY created_at",
                (owner_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    def save_project(self, project: dict[str, Any]) -> None:
        with self._connect() as connection:
            connection.execute(
                """
                INSERT INTO projects (id, owner_id, name, created_at)
                VALUES (:id, :owner_id, :name, :created_at)
                ON CONFLICT(id) DO UPDATE SET name=excluded.name
                """,
                project,
            )

    def get_project(self, project_id: str, owner_id: str) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT id, owner_id, name, created_at FROM projects "
                "WHERE id = ? AND owner_id = ?",
                (project_id, owner_id),
            ).fetchone()
        return dict(row) if row else None

    def create_job(self, job: dict[str, Any]) -> None:
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            active = connection.execute(
                "SELECT id FROM jobs WHERE status IN "
                "('queued', 'preparing', 'running', 'retrieving') LIMIT 1"
            ).fetchone()
            if active:
                raise LocalWorkerBusyError(
                    "A generation job already holds the local Kaggle worker."
                )
            connection.execute(
                """
                INSERT INTO jobs (
                    id, owner_id, project_id, status, phase, script,
                    reference_text, created_at, updated_at
                ) VALUES (
                    :id, :owner_id, :project_id, :status, :phase, :script,
                    :reference_text, :created_at, :updated_at
                )
                """,
                job,
            )

    def update_job(self, job_id: str, owner_id: str, **fields: Any) -> None:
        allowed = {
            "status",
            "phase",
            "error",
            "warning",
            "output_path",
            "metrics_json",
            "updated_at",
            "kaggle_kernel_ref",
            "kaggle_version",
            "kaggle_dataset_id",
            "kaggle_submission_state",
        }
        update_fields = {key: value for key, value in fields.items() if key in allowed}
        if not update_fields:
            return
        assignments = ", ".join(f"{key} = ?" for key in update_fields)
        values = list(update_fields.values()) + [job_id, owner_id]
        with self._connect() as connection:
            connection.execute(
                f"UPDATE jobs SET {assignments} WHERE id = ? AND owner_id = ?",
                values,
            )

    def get_job(self, job_id: str, owner_id: str) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM jobs WHERE id = ? AND owner_id = ?",
                (job_id, owner_id),
            ).fetchone()
        if row is None:
            return None
        result = dict(row)
        result["metrics"] = (
            json.loads(result.pop("metrics_json"))
            if result.get("metrics_json")
            else None
        )
        return result

    def list_jobs(self, owner_id: str, limit: int = 50) -> list[dict[str, Any]]:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM jobs WHERE owner_id = ? "
                "ORDER BY created_at DESC LIMIT ?",
                (owner_id, limit),
            ).fetchall()
        results = []
        for row in rows:
            result = dict(row)
            result["metrics"] = (
                json.loads(result.pop("metrics_json"))
                if result.get("metrics_json")
                else None
            )
            results.append(result)
        return results

    def save_voice_profile(self, profile: dict[str, Any]) -> None:
        with self._connect() as connection:
            connection.execute(
                """
                INSERT INTO voice_profiles (
                    id, workspace_id, name, transcript, storage_path,
                    duration_seconds, sample_rate, channels, file_size_bytes,
                    metadata_json, created_at
                ) VALUES (
                    :id, :workspace_id, :name, :transcript, :storage_path,
                    :duration_seconds, :sample_rate, :channels, :file_size_bytes,
                    :metadata_json, :created_at
                )
                """,
                profile,
            )

    def list_voice_profiles(self, workspace_id: str) -> list[dict[str, Any]]:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM voice_profiles WHERE workspace_id = ? "
                "ORDER BY created_at DESC",
                (workspace_id,),
            ).fetchall()
        return [self._voice_profile_row(row) for row in rows]

    def get_voice_profile(
        self, profile_id: str, workspace_id: str
    ) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM voice_profiles WHERE id = ? AND workspace_id = ?",
                (profile_id, workspace_id),
            ).fetchone()
        return self._voice_profile_row(row) if row else None

    def delete_voice_profile(self, profile_id: str, workspace_id: str) -> None:
        with self._connect() as connection:
            connection.execute(
                "DELETE FROM voice_profiles WHERE id = ? AND workspace_id = ?",
                (profile_id, workspace_id),
            )

    def workspace_local_paths(self, workspace_id: str) -> list[Path]:
        with self._connect() as connection:
            job_paths = connection.execute(
                "SELECT output_path FROM jobs WHERE owner_id = ? AND output_path IS NOT NULL",
                (workspace_id,),
            ).fetchall()
            voice_paths = connection.execute(
                "SELECT storage_path FROM voice_profiles WHERE workspace_id = ?",
                (workspace_id,),
            ).fetchall()
        return [
            Path(row["output_path"])
            for row in job_paths
            if isinstance(row["output_path"], str)
        ] + [
            Path(row["storage_path"])
            for row in voice_paths
            if isinstance(row["storage_path"], str)
        ]

    def delete_workspace_data(self, workspace_id: str) -> None:
        with self._connect() as connection:
            connection.execute("DELETE FROM jobs WHERE owner_id = ?", (workspace_id,))
            connection.execute(
                "DELETE FROM voice_profiles WHERE workspace_id = ?", (workspace_id,)
            )
            connection.execute(
                "DELETE FROM projects WHERE owner_id = ?", (workspace_id,)
            )

    @staticmethod
    def _voice_profile_row(row: sqlite3.Row) -> dict[str, Any]:
        result = dict(row)
        result["metadata"] = json.loads(result.pop("metadata_json"))
        return result
