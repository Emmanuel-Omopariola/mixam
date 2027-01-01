from __future__ import annotations

import ast
import json
import logging
import re
import shutil
import tempfile
import time
from pathlib import Path
from typing import Callable, Any

from scripts import kaggle as kaggle_cli

ROOT = Path(__file__).resolve().parents[2]
KERNEL_DIR = ROOT / "gpu-worker" / "kaggle"
logger = logging.getLogger(__name__)

_TERMINAL_SUCCESS = {"complete", "completed", "success"}
_TERMINAL_FAILURE = {
    "error",
    "failed",
    "cancelled",
    "canceled",
    "cancel_acknowledged",
}


def _is_transient_network_failure(message: str) -> bool:
    normalized = message.casefold()
    return any(
        marker in normalized
        for marker in (
            "timed out",
            "timeout",
            "connection aborted",
            "remote disconnected",
            "remote end closed",
            "connection reset",
            "connection refused",
            "temporary failure",
            "getaddrinfo failed",
            "http 429",
            "http 500",
            "http 502",
            "http 503",
            "http 504",
        )
    )


class KaggleJobError(RuntimeError):
    def __init__(
        self,
        message: str,
        *,
        retained_dataset_id: str | None = None,
    ):
        super().__init__(message)
        self.retained_dataset_id = retained_dataset_id


class KaggleNetworkError(KaggleJobError):
    pass


def kaggle_token_configured(token: str | None = None) -> bool:
    return isinstance(token, str) and token.startswith("KGAT_")


class KaggleJobProvider:
    def __init__(
        self, token: str | None = None, username: str | None = None
    ) -> None:
        self.token = token
        self.username = username

    @staticmethod
    def verify_token(token: str) -> str:
        return kaggle_cli.verify_access_token(token)

    def _run_cli(self, arguments: list[str]) -> str:
        operation = " ".join(arguments[:2]) or "CLI command"
        timeout_seconds = (
            60 if arguments[:2] == ["kernels", "status"] else 900
        )
        read_only = tuple(arguments[:2]) in {
            ("kernels", "pull"),
            ("kernels", "status"),
            ("datasets", "files"),
            ("datasets", "download"),
        }
        attempts = 3 if read_only else 1
        for attempt in range(attempts):
            try:
                result = kaggle_cli.run_cli_capture(
                    arguments,
                    token=self.token,
                    timeout_seconds=timeout_seconds,
                )
            except RuntimeError as exc:
                detail = str(exc)
                if read_only and _is_transient_network_failure(detail):
                    if attempt + 1 < attempts:
                        time.sleep(0.4 * (attempt + 1))
                        continue
                    raise KaggleNetworkError(
                        f"Kaggle {operation} failed after {attempts} attempts: {detail}"
                    ) from exc
                raise KaggleJobError(f"Kaggle {operation} failed: {detail}") from exc
            output = "\n".join(
                part for part in (result.stdout, result.stderr) if part
            ).strip()
            if not result.returncode:
                return output
            detail = output[-3000:] if output else "No CLI details were returned."
            if read_only and _is_transient_network_failure(detail):
                if attempt + 1 < attempts:
                    time.sleep(0.4 * (attempt + 1))
                    continue
                raise KaggleNetworkError(
                    f"Kaggle {operation} failed after {attempts} attempts: {detail}"
                )
            raise KaggleJobError(f"Kaggle {operation} failed: {detail}")
        raise KaggleNetworkError(f"Kaggle {operation} failed after retries.")

    def verify_manual_job(self, job: dict[str, Any]) -> str:
        dataset_id = job.get("kaggle_dataset_id")
        if not isinstance(dataset_id, str) or not dataset_id:
            raise KaggleJobError("The manual job has no saved Kaggle dataset.")
        files_output = self._run_cli(
            ["datasets", "files", dataset_id, "--format", "json"]
        )
        try:
            dataset_files = json.loads(files_output)
        except json.JSONDecodeError as exc:
            raise KaggleJobError(
                "Kaggle returned invalid job dataset file metadata."
            ) from exc
        if not isinstance(dataset_files, list):
            raise KaggleJobError("Kaggle returned invalid job dataset file metadata.")
        filenames = {
            entry.get("name")
            for entry in dataset_files
            if isinstance(entry, dict) and isinstance(entry.get("name"), str)
        }
        if not {"mixam-job.json", "reference.wav"}.issubset(filenames):
            raise KaggleJobError(
                "The saved Kaggle dataset is missing this job's manifest or voice sample."
            )

        with tempfile.TemporaryDirectory(prefix="mixam-kaggle-recheck-") as temp_dir:
            download_root = Path(temp_dir) / "dataset"
            download_root.mkdir()
            self._run_cli(
                [
                    "datasets",
                    "download",
                    dataset_id,
                    "--file",
                    "mixam-job.json",
                    "--path",
                    str(download_root),
                    "--unzip",
                ]
            )
            try:
                manifest = json.loads(
                    (download_root / "mixam-job.json").read_text(encoding="utf-8")
                )
            except (OSError, json.JSONDecodeError) as exc:
                raise KaggleJobError(
                    "Could not read the saved Kaggle job manifest."
                ) from exc
            if (
                not isinstance(manifest, dict)
                or manifest.get("job_id") != job.get("id")
                or manifest.get("script") != job.get("script")
                or not isinstance(manifest.get("signed_upload_url"), str)
            ):
                raise KaggleJobError(
                    "The saved Kaggle dataset does not match this job."
                )

        kernel_ref = job.get("kaggle_kernel_ref")
        if not isinstance(kernel_ref, str) or not kernel_ref:
            raise KaggleJobError("The manual job has no saved Kaggle notebook.")
        expected_owner = job.get("kaggle_username") or self.username
        if (
            not isinstance(expected_owner, str)
            or kernel_ref.split("/", 1)[0].casefold() != expected_owner.casefold()
        ):
            raise KaggleJobError(
                "The saved Kaggle notebook does not belong to this account."
            )
        with tempfile.TemporaryDirectory(prefix="mixam-kaggle-code-check-") as temp_dir:
            staging_root = Path(temp_dir) / "staged-kernel"
            staging_root.mkdir()
            metadata_path = KERNEL_DIR / "kernel-metadata.json"
            metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
            code_file = metadata.get("code_file")
            if not isinstance(code_file, str) or not code_file:
                raise KaggleJobError("The staged Kaggle notebook has no code filename.")
            shutil.copyfile(metadata_path, staging_root / "kernel-metadata.json")
            shutil.copyfile(KERNEL_DIR / code_file, staging_root / code_file)
            self._verify_pulled_manual_kernel(kernel_ref, staging_root, dataset_id)
        return kernel_ref

    def _kernel_ref(self, job: dict[str, Any]) -> str:
        username = job.get("kaggle_username") or self.username
        job_id = job.get("id")
        if (
            not isinstance(username, str)
            or not re.fullmatch(r"[A-Za-z0-9_-]{1,50}", username)
            or not isinstance(job_id, str)
            or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", job_id)
        ):
            raise KaggleJobError(
                "The job has no verified Kaggle username or valid ID."
            )
        return f"{username}/mixam-job-{job_id}"

    @staticmethod
    def _status_state(status: str) -> str | None:
        state = status.strip().rsplit(".", 1)[-1].strip(" \"'").casefold()
        if state in _TERMINAL_FAILURE:
            return "failed"
        if state in _TERMINAL_SUCCESS:
            return "complete"
        if state in {"queued", "pending"}:
            return "queued"
        if state in {"running", "inprogress", "in_progress"}:
            return "running"
        return None

    def get_run_state(self, kernel_ref: str, version: int) -> tuple[str | None, str]:
        versioned_ref = f"{kernel_ref}/{version}"
        status = self._run_cli(["kernels", "status", versioned_ref])
        return self._status_state(status), status

    def _make_private_dataset(
        self,
        staging_root: Path,
        job: dict[str, Any],
        reference_path: Path,
        signed_upload_url: str | None = None,
    ) -> str:
        owner = self._kernel_ref(job).split("/", 1)[0]
        dataset_id = f"{owner}/mixam-job-{job['id']}"
        staging_root.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(reference_path, staging_root / "reference.wav")
        manifest = {
            "job_id": job["id"],
            "reference_text": job["reference_text"],
            "script": job["script"],
            "language": job["language"],
        }
        if signed_upload_url:
            manifest["signed_upload_url"] = signed_upload_url
        (staging_root / "mixam-job.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        (staging_root / "dataset-metadata.json").write_text(
            json.dumps(
                {
                    "title": f"Mixam-{job['id']}",
                    "id": dataset_id,
                    "isPrivate": True,
                    "licenses": [{"name": "CC0-1.0"}],
                },
                indent=2,
            ),
            encoding="utf-8",
        )
        self._run_cli(["datasets", "create", "-p", str(staging_root)])
        return dataset_id

    def prepare_manual(
        self,
        job: dict[str, Any],
        reference_path: Path,
        signed_upload_url: str | None,
        *,
        on_dataset_created: Callable[[str], None] | None = None,
        on_notebook_pushed: Callable[[str, int | None], None] | None = None,
    ) -> tuple[str, str, int | None]:
        """Stage one job and upload its notebook without starting a Kaggle run."""
        with tempfile.TemporaryDirectory(prefix="mixam-kaggle-manual-") as temp_dir:
            temporary_root = Path(temp_dir)
            dataset_id = self._make_private_dataset(
                temporary_root / "dataset",
                job,
                reference_path,
                signed_upload_url,
            )
            if on_dataset_created:
                on_dataset_created(dataset_id)
            kernel_ref, version = self._push_job_kernel(
                dataset_id,
                job,
                temporary_root / "kernel",
            )
            if on_notebook_pushed:
                on_notebook_pushed(kernel_ref, version)
        return dataset_id, kernel_ref, version

    def _push_job_kernel(
        self,
        dataset_id: str,
        job: dict[str, Any],
        staging_root: Path,
    ) -> tuple[str, int | None]:
        kernel_ref = self._kernel_ref(job)
        metadata = json.loads((KERNEL_DIR / "kernel-metadata.json").read_text("utf-8"))
        metadata["id"] = kernel_ref
        metadata["title"] = f"Mixam Job {job['id']}"
        metadata["is_private"] = "true"
        metadata["dataset_sources"] = [dataset_id]
        staging_root.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(
            KERNEL_DIR / metadata["code_file"],
            staging_root / metadata["code_file"],
        )
        (staging_root / "kernel-metadata.json").write_text(
            json.dumps(metadata, indent=2), encoding="utf-8"
        )
        output = self._run_cli(
            ["kernels", "push", "--no-run", "-p", str(staging_root)]
        )
        match = re.search(r"\bKernel version (\d+) successfully pushed\b", output)
        if not match:
            self._verify_pulled_manual_kernel(kernel_ref, staging_root, dataset_id)
            return kernel_ref, None
        self._verify_pulled_manual_kernel(kernel_ref, staging_root, dataset_id)
        return kernel_ref, int(match.group(1))

    def _verify_pulled_manual_kernel(
        self, kernel_ref: str, pushed_root: Path, dataset_id: str
    ) -> None:
        pulled_root = pushed_root.parent / "pulled-kernel"
        self._run_cli(
            ["kernels", "pull", kernel_ref, "-p", str(pulled_root), "--metadata"]
        )
        try:
            expected_metadata = json.loads(
                (pushed_root / "kernel-metadata.json").read_text(encoding="utf-8")
            )
            pulled_metadata = json.loads(
                (pulled_root / "kernel-metadata.json").read_text(encoding="utf-8")
            )
        except (OSError, json.JSONDecodeError) as exc:
            raise KaggleJobError(
                "Could not verify the pulled Kaggle notebook metadata."
            ) from exc
        if not isinstance(expected_metadata, dict) or not isinstance(
            pulled_metadata, dict
        ):
            raise KaggleJobError("Pulled Kaggle notebook metadata is invalid.")

        dataset_sources = pulled_metadata.get("dataset_sources")
        if not isinstance(dataset_sources, list) or dataset_id not in dataset_sources:
            raise KaggleJobError(
                "Pulled Kaggle notebook does not reference this job's private dataset."
            )

        code_file = expected_metadata.get("code_file")
        if not isinstance(code_file, str) or not code_file:
            raise KaggleJobError("The staged Kaggle notebook has no code filename.")
        relative_code_path = Path(code_file)
        if (
            relative_code_path.is_absolute()
            or ".." in relative_code_path.parts
            or "\\" in code_file
        ):
            raise KaggleJobError("The Kaggle notebook code filename is invalid.")
        expected_code = pushed_root / relative_code_path
        try:
            pulled_notebooks = list(pulled_root.rglob("*.ipynb"))
            if len(pulled_notebooks) != 1:
                raise KaggleJobError(
                    "Kaggle pull did not contain exactly one notebook."
                )
            expected_signature = self._notebook_code_signature(expected_code)
            pulled_signature = self._notebook_code_signature(pulled_notebooks[0])
        except OSError as exc:
            raise KaggleJobError(
                "Could not verify the pulled Kaggle notebook code."
            ) from exc
        if expected_signature != pulled_signature:
            raise KaggleJobError(
                "Pulled Kaggle notebook code does not match the current long-script worker."
            )

    @staticmethod
    def _notebook_code_signature(notebook_path: Path) -> str:
        try:
            notebook = json.loads(notebook_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise KaggleJobError(
                "Could not read the pulled Kaggle notebook."
            ) from exc
        cells = notebook.get("cells") if isinstance(notebook, dict) else None
        if not isinstance(cells, list):
            raise KaggleJobError("Pulled Kaggle file is not a valid notebook.")

        code_nodes = []
        for cell in cells:
            if not isinstance(cell, dict) or cell.get("cell_type") != "code":
                continue
            source = cell.get("source", "")
            if isinstance(source, list) and all(
                isinstance(line, str) for line in source
            ):
                source = "".join(source)
            if not isinstance(source, str):
                raise KaggleJobError(
                    "A Kaggle notebook code cell has invalid source text."
                )
            if not source.strip():
                continue
            try:
                code_nodes.extend(ast.parse(source).body)
            except SyntaxError as exc:
                raise KaggleJobError(
                    "Could not parse a Kaggle notebook code cell for verification."
                ) from exc
        return ast.dump(
            ast.Module(body=code_nodes, type_ignores=[]),
            include_attributes=False,
        )

    def cleanup_dataset(self, dataset_id: str) -> str | None:
        return self._delete_dataset(dataset_id)

    def delete_workspace_artifacts(self, jobs: list[dict[str, Any]]) -> None:
        if not self.username:
            raise KaggleJobError("A verified Kaggle username is required for cleanup.")
        expected_owner = self.username.casefold()
        for job in jobs:
            kernel_ref = job.get("kaggle_kernel_ref")
            if isinstance(kernel_ref, str) and kernel_ref:
                owner, separator, slug = kernel_ref.partition("/")
                if (
                    not separator
                    or owner.casefold() != expected_owner
                    or not re.fullmatch(r"[A-Za-z0-9_-]{1,50}", slug)
                ):
                    raise KaggleJobError(
                        "A saved Kaggle notebook does not belong to this account."
                    )
                self._run_cli(["kernels", "delete", kernel_ref, "-y"])

            dataset_id = job.get("kaggle_dataset_id")
            if isinstance(dataset_id, str) and dataset_id:
                owner, separator, slug = dataset_id.partition("/")
                if (
                    not separator
                    or owner.casefold() != expected_owner
                    or not re.fullmatch(r"[A-Za-z0-9_-]{1,50}", slug)
                ):
                    raise KaggleJobError(
                        "A saved Kaggle dataset does not belong to this account."
                    )
                self._run_cli(["datasets", "delete", dataset_id, "-y"])

    def _delete_dataset(self, dataset_id: str) -> str | None:
        try:
            self._run_cli(["datasets", "delete", dataset_id, "--yes"])
        except KaggleJobError as cleanup_error:
            warning = (
                "Kaggle could not remove the temporary private input dataset "
                f"({dataset_id}): {cleanup_error}"
            )
            logger.warning("%s", warning)
            return warning
        return None
