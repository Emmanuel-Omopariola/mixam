"""Use the official Kaggle CLI with a project-local KAGGLE_API_TOKEN."""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
KERNEL_DIR = ROOT / "gpu-worker" / "kaggle"
MIN_CLI_VERSION = (2, 2, 6)
KERNEL_REF_PATTERN = re.compile(r"^[A-Za-z0-9_-]+/[A-Za-z0-9_-]+(?:/\d+)?$")


def load_project_token() -> str:
    token = os.environ.get("KAGGLE_API_TOKEN", "").strip()
    if token:
        return token

    env_file = ROOT / ".env"
    if not env_file.is_file():
        return ""

    for line in env_file.read_text(encoding="utf-8-sig").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        key, value = stripped.split("=", 1)
        if key.strip() != "KAGGLE_API_TOKEN":
            continue
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
            value = value[1:-1]
        return value.strip()
    return ""


def safe_text(text: str, token: str) -> str:
    return text.replace(token, "[REDACTED]") if token else text


def cli_executable() -> str:
    local_executable = ROOT / ".venv" / "Scripts" / "kaggle.exe"
    if local_executable.is_file():
        return str(local_executable)
    executable = shutil.which("kaggle")
    if executable is None:
        raise RuntimeError(
            "Kaggle CLI not found. Install the project dependency with "
            "'.\\.venv\\Scripts\\python.exe -m pip install -r requirements.txt'."
        )
    return executable


def _child_environment(token: str | None, config_dir: str) -> dict[str, str]:
    environment = os.environ.copy()
    for key in list(environment):
        if key.upper().startswith(("KAGGLE_", "SUPABASE_", "MIXAM_")):
            environment.pop(key)
    environment["HOME"] = config_dir
    environment["USERPROFILE"] = config_dir
    environment["KAGGLE_CONFIG_DIR"] = config_dir
    if token:
        environment["KAGGLE_API_TOKEN"] = token
    return environment


def run_cli(
    arguments: list[str], *, token: str | None = None, require_auth: bool = True
) -> int:
    if token is None:
        token = load_project_token()
    result = run_cli_capture(
        arguments, token=token, require_auth=require_auth
    )
    if result.stdout:
        print(result.stdout, end="")
    if result.stderr:
        print(result.stderr, end="", file=sys.stderr)
    return result.returncode


def run_cli_capture(
    arguments: list[str],
    *,
    token: str | None,
    require_auth: bool = True,
    timeout_seconds: int | None = None,
) -> subprocess.CompletedProcess[str]:
    """Run the official CLI without displaying output; redact the token in results."""
    token = token.strip() if isinstance(token, str) else ""
    if require_auth and not token.startswith("KGAT_"):
        raise RuntimeError(
            "A valid Kaggle access token is required for this request."
        )

    executable = cli_executable()
    with tempfile.TemporaryDirectory(prefix="mixam-kaggle-config-") as config_dir:
        environment = _child_environment(token or None, config_dir)
        try:
            result = subprocess.run(
                [executable, *arguments],
                cwd=ROOT,
                env=environment,
                text=True,
                capture_output=True,
                check=False,
                timeout=timeout_seconds,
            )
        except subprocess.TimeoutExpired:
            raise RuntimeError(
                f"Kaggle CLI command timed out after {timeout_seconds} seconds."
            ) from None
        except OSError as exc:
            raise RuntimeError(f"Could not start Kaggle CLI: {exc}") from exc

    return subprocess.CompletedProcess(
        result.args,
        result.returncode,
        safe_text(result.stdout or "", token),
        safe_text(result.stderr or "", token),
    )


def verify_access_token(token: str) -> str:
    token = token.strip()
    if not token.startswith("KGAT_"):
        raise ValueError("Paste a Kaggle API token beginning with KGAT_.")

    verification = (
        "from kaggle.api.kaggle_api_extended import KaggleApi; "
        "api = KaggleApi(); api.authenticate(); "
        "print(api.get_config_value('username') or '')"
    )
    with tempfile.TemporaryDirectory(prefix="mixam-kaggle-verify-") as config_dir:
        try:
            result = subprocess.run(
                [sys.executable, "-c", verification],
                cwd=ROOT,
                env=_child_environment(token, config_dir),
                text=True,
                capture_output=True,
                check=False,
                timeout=60,
            )
        except subprocess.TimeoutExpired:
            raise RuntimeError("Kaggle token verification timed out.") from None
        except OSError as exc:
            raise RuntimeError("Could not start Kaggle token verification.") from exc

    if result.returncode:
        raise ValueError("Kaggle did not accept this token.")
    username = next(
        (line.strip() for line in reversed((result.stdout or "").splitlines()) if line.strip()),
        "",
    )
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,50}", username):
        raise ValueError("Kaggle did not return a valid username for this token.")
    return username


def check_cli_version() -> None:
    executable = cli_executable()
    with tempfile.TemporaryDirectory(prefix="mixam-kaggle-version-") as config_dir:
        result = subprocess.run(
            [executable, "--version"],
            cwd=ROOT,
            env=_child_environment(None, config_dir),
            text=True,
            capture_output=True,
            check=False,
        )
    version_text = f"{result.stdout} {result.stderr}".strip()
    match = re.search(r"\b(\d+)\.(\d+)\.(\d+)\b", version_text)
    if result.returncode != 0 or match is None:
        raise RuntimeError(f"Could not determine Kaggle CLI version: {version_text}")
    version = tuple(int(part) for part in match.groups())
    print(f"Kaggle CLI version: {'.'.join(map(str, version))}")
    if version < MIN_CLI_VERSION:
        raise RuntimeError(
            "This project requires Kaggle CLI >= 2.2.6, whose documented "
            "authentication supports the raw KAGGLE_API_TOKEN environment variable."
        )


def validate_kernel_metadata(username: str | None = None) -> str:
    metadata_path = KERNEL_DIR / "kernel-metadata.json"
    try:
        metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"Could not read Kaggle kernel metadata: {exc}") from exc

    template_id = metadata.get("id", "")
    kernel_id = template_id
    if username is not None:
        slug = template_id.split("/", 1)[-1] if isinstance(template_id, str) else ""
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,50}", username):
            raise RuntimeError("Kaggle returned an invalid username.")
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,50}", slug):
            raise RuntimeError("The Kaggle notebook slug is invalid.")
        kernel_id = f"{username}/{slug}"
    if (
        not isinstance(kernel_id, str)
        or "YOUR_KAGGLE_USERNAME" in kernel_id
        or "your-kaggle-username" in kernel_id
        or not re.fullmatch(r"[A-Za-z0-9_-]+/[A-Za-z0-9_-]+", kernel_id)
    ):
        raise RuntimeError(
            "Set a valid Kaggle owner/slug in "
            "gpu-worker/kaggle/kernel-metadata.json before uploading."
        )
    code_file = metadata.get("code_file")
    if not isinstance(code_file, str) or not (KERNEL_DIR / code_file).is_file():
        raise RuntimeError("The notebook named by kernel metadata was not found.")
    return kernel_id


def validate_kernel_ref(kernel_ref: str) -> None:
    if not KERNEL_REF_PATTERN.fullmatch(kernel_ref):
        raise ValueError("Kernel must be owner/slug or owner/slug/version.")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Explicit Kaggle CLI operations.")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("auth-check", help="Verify Kaggle account access.")
    commands.add_parser("push", help="Upload the diagnostic notebook without running it.")
    commands.add_parser("run", help="Upload and explicitly start the Kaggle notebook.")
    for name, help_text in (
        ("status", "Check the latest or a version-pinned notebook run status."),
        ("logs", "Download logs from the latest or a version-pinned run."),
        ("output", "Download outputs from the latest or a version-pinned run."),
    ):
        command = commands.add_parser(name, help=help_text)
        command.add_argument("kernel", help="Kaggle kernel owner/slug or owner/slug/version.")
        command.add_argument(
            "--output-dir",
            type=Path,
            default=ROOT / "outputs" / name,
            help="Directory for downloaded outputs (default: outputs/<command>).",
        )
    return parser


def main() -> int:
    args = build_parser().parse_args()
    try:
        token = load_project_token()
        if not token.startswith("KGAT_"):
            raise RuntimeError(
                "Set the owner Kaggle API token in the environment or project .env file."
            )

        if args.command == "auth-check":
            check_cli_version()
            username = verify_access_token(token)
            print(f"Kaggle token verified for {username}.")
            return run_cli(
                ["kernels", "list", "--mine", "--page-size", "1"],
                token=token,
            )

        if args.command in {"push", "run"}:
            check_cli_version()
            username = verify_access_token(token)
            kernel_ref = validate_kernel_metadata(username)
            metadata = json.loads(
                (KERNEL_DIR / "kernel-metadata.json").read_text(encoding="utf-8")
            )
            metadata["id"] = kernel_ref
            with tempfile.TemporaryDirectory(prefix="mixam-kaggle-diagnostic-") as temp_dir:
                staging_root = Path(temp_dir)
                shutil.copyfile(
                    KERNEL_DIR / metadata["code_file"],
                    staging_root / metadata["code_file"],
                )
                (staging_root / "kernel-metadata.json").write_text(
                    json.dumps(metadata, indent=2), encoding="utf-8"
                )
                command = ["kernels", "push", "-p", str(staging_root)]
                if args.command == "push":
                    command.append("--no-run")
                    print("Uploading notebook only; this will not start a GPU run.")
                else:
                    print("Uploading notebook and starting its Kaggle run.")
                return run_cli(command, token=token)

        validate_kernel_ref(args.kernel)
        if args.command == "status":
            return run_cli(["kernels", "status", args.kernel], token=token)

        args.output_dir.mkdir(parents=True, exist_ok=True)
        command = [
            "kernels",
            "output",
            args.kernel,
            "--path",
            str(args.output_dir.resolve()),
        ]
        if args.command == "logs":
            command.extend(["--file-pattern", r".*\.log$"])
        return run_cli(command, token=token)
    except (RuntimeError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
