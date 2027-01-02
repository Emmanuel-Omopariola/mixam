from __future__ import annotations

import ast
import json
import logging
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch


def load_notebook_functions() -> dict[str, object]:
    notebook_path = (
        Path(__file__).resolve().parents[2]
        / "gpu-worker"
        / "kaggle"
        / "gpu-diagnostic.ipynb"
    )
    notebook = json.loads(notebook_path.read_text(encoding="utf-8"))
    function_nodes = []
    wanted = {
        "find_mixam_job_manifest",
        "split_script_into_parts",
        "generate_voice_clone_with_limit_check",
        "generate_script_audio",
        "request_job_upload_url",
        "upload_generated_audio",
        "upload_job_audio",
    }
    for cell in notebook["cells"]:
        if cell["cell_type"] != "code":
            continue
        tree = ast.parse("".join(cell["source"]))
        function_nodes.extend(
            node
            for node in tree.body
            if isinstance(node, ast.FunctionDef) and node.name in wanted
        )
    namespace: dict[str, object] = {
        "json": json,
        "re": __import__("re"),
        "time": time,
        "logger": logging.getLogger("mixam-notebook-tests"),
        "device": "cuda:0",
        "Path": Path,
        "MAX_PART_CHARACTERS": 400,
        "MAX_NEW_TOKENS": 1024,
    }
    module = ast.Module(body=function_nodes, type_ignores=[])
    exec(compile(module, str(notebook_path), "exec"), namespace)
    return namespace


class FakeAudio(list):
    dtype = "int16"

    @property
    def size(self) -> int:
        return len(self)


class NotebookNarrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.functions = load_notebook_functions()

    def test_splitter_keeps_sentence_boundaries_and_part_limit(self) -> None:
        split = self.functions["split_script_into_parts"]
        parts = split("First. Second! Third?", max_chars=12)

        self.assertEqual(parts, ["First.", "Second!", "Third?"])
        self.assertTrue(all(len(part) <= 12 for part in parts))

    def test_splitter_breaks_long_sentences_on_word_boundaries(self) -> None:
        split = self.functions["split_script_into_parts"]
        script = ("word " * 30).strip() + "."
        parts = split(script, max_chars=12)

        self.assertTrue(all(len(part) <= 12 for part in parts))
        self.assertEqual(" ".join(parts), " ".join(script.split()))

    def test_splitter_handles_a_12000_character_narration(self) -> None:
        split = self.functions["split_script_into_parts"]
        script = "x" * 12_000
        parts = split(script)

        self.assertGreater(len(parts), 1)
        self.assertTrue(all(0 < len(part) <= 400 for part in parts))
        self.assertEqual("".join(parts), script)

    def test_cells_after_incomplete_setup_stop_with_actionable_error(self) -> None:
        notebook_path = (
            Path(__file__).resolve().parents[2]
            / "gpu-worker"
            / "kaggle"
            / "gpu-diagnostic.ipynb"
        )
        notebook = json.loads(notebook_path.read_text(encoding="utf-8"))
        code_cells = [
            cell for cell in notebook["cells"] if cell["cell_type"] == "code"
        ]

        for cell_number, cell in enumerate(code_cells[1:], start=2):
            with self.subTest(cell=cell_number):
                with self.assertRaisesRegex(
                    RuntimeError, "Mixam setup did not complete"
                ):
                    exec("".join(cell["source"]), {})

    def test_generation_reuses_one_model_and_voice_reference_and_saves_parts(self) -> None:
        generation = self.functions["generate_script_audio"]
        model = SimpleNamespace(calls=[], model=SimpleNamespace())

        def generate_codes(**kwargs):
            return ([SimpleNamespace(shape=(512, 16))], [None])

        model.model.generate = generate_codes

        def generate_voice_clone(**kwargs):
            model.calls.append(kwargs)
            model.model.generate(**kwargs)
            return [FakeAudio([1, 2])], 24_000

        model.generate_voice_clone = generate_voice_clone
        writes = []

        def write_audio(path, audio, sample_rate, format):
            Path(path).write_bytes(b"mock-wav")
            writes.append((Path(path), sample_rate, format))

        fake_numpy = SimpleNamespace(
            asarray=lambda audio: audio,
            zeros=lambda size, dtype: FakeAudio([0] * size),
            concatenate=lambda arrays: FakeAudio(
                sample for array in arrays for sample in array
            ),
        )
        fake_soundfile = SimpleNamespace(write=write_audio)
        fake_torch = SimpleNamespace(
            cuda=SimpleNamespace(synchronize=lambda device: None)
        )
        generation.__globals__.update(
            {"np": fake_numpy, "sf": fake_soundfile, "torch": fake_torch}
        )

        with tempfile.TemporaryDirectory(prefix="mixam-notebook-test-") as temp_dir:
            output = generation(
                model,
                "A sentence. " * 50,
                "English",
                Path("reference.wav"),
                "Voice reference transcript.",
                "a" * 32,
                Path(temp_dir),
            )
            audio, sample_rate, _, part_count, part_paths, final_path = output
            self.assertEqual(part_count, 2)
            self.assertEqual(len(model.calls), 2)
            self.assertTrue(
                all(call["ref_audio"] == "reference.wav" for call in model.calls)
            )
            self.assertTrue(
                all(
                    call["ref_text"] == "Voice reference transcript."
                    for call in model.calls
                )
            )
            self.assertTrue(
                all(call["max_new_tokens"] == 1024 for call in model.calls)
            )
            self.assertTrue(all(path.is_file() for path in part_paths))
            self.assertTrue(final_path.is_file())
            self.assertEqual(sample_rate, 24_000)
            self.assertEqual(len(audio), 2 * 2 + int(24_000 * 0.12))
            self.assertEqual(len(writes), 3)

    def test_generation_fails_before_saving_a_part_that_reaches_token_limit(self) -> None:
        generation = self.functions["generate_script_audio"]
        model = SimpleNamespace(model=SimpleNamespace())
        model.model.generate = lambda **kwargs: (
            [SimpleNamespace(shape=(1024, 16))],
            [None],
        )
        model.generate_voice_clone = lambda **kwargs: (
            model.model.generate(**kwargs) and [FakeAudio([1, 2])],
            24_000,
        )
        fake_numpy = SimpleNamespace(asarray=lambda audio: audio)
        fake_soundfile = SimpleNamespace(write=MagicMock())
        fake_torch = SimpleNamespace(
            cuda=SimpleNamespace(synchronize=lambda device: None)
        )
        generation.__globals__.update(
            {"np": fake_numpy, "sf": fake_soundfile, "torch": fake_torch}
        )

        with tempfile.TemporaryDirectory(prefix="mixam-limit-test-") as temp_dir:
            with self.assertRaisesRegex(
                RuntimeError,
                r"reached max_new_tokens=1024.*part 1.*may be truncated",
            ):
                generation(
                    model,
                    "A sentence.",
                    "English",
                    Path("reference.wav"),
                    "Voice reference transcript.",
                    "b" * 32,
                    Path(temp_dir),
                )

            self.assertEqual(list(Path(temp_dir).iterdir()), [])
            fake_soundfile.write.assert_not_called()

    def test_signed_audio_upload_uses_put_without_logging_the_url(self) -> None:
        upload = self.functions["upload_generated_audio"]
        response = MagicMock()
        response.status = 200
        response.__enter__.return_value = response

        with tempfile.TemporaryDirectory(prefix="mixam-upload-test-") as temp_dir:
            audio_path = Path(temp_dir) / "generated.wav"
            audio_path.write_bytes(b"mock-wav-data")
            with patch(
                "urllib.request.urlopen", return_value=response
            ) as open_url:
                upload(
                    "https://storage.example/object/upload/sign/bucket/job.wav?token=mock",
                    audio_path,
                )

        request = open_url.call_args.args[0]
        self.assertEqual(request.get_method(), "PUT")
        self.assertEqual(request.get_header("Content-type"), "audio/wav")
        self.assertEqual(request.get_header("X-upsert"), "true")
        self.assertEqual(request.data, b"mock-wav-data")

    def test_flat_and_nested_inputs_generate_and_refresh_upload_before_put(self) -> None:
        functions = self.functions
        find_manifest = functions["find_mixam_job_manifest"]
        generation = functions["generate_script_audio"]
        upload_job_audio = functions["upload_job_audio"]
        model = SimpleNamespace(calls=[], model=SimpleNamespace())
        model.model.generate = lambda **kwargs: (
            [SimpleNamespace(shape=(512, 16))],
            [None],
        )

        def generate_voice_clone(**kwargs):
            model.calls.append(kwargs)
            model.model.generate(**kwargs)
            return [FakeAudio([1, 2, 3])], 24_000

        model.generate_voice_clone = generate_voice_clone

        def write_audio(path, audio, sample_rate, format):
            Path(path).write_bytes(b"mock-wav")

        fake_numpy = SimpleNamespace(
            asarray=lambda audio: audio,
            zeros=lambda size, dtype: FakeAudio([0] * size),
            concatenate=lambda arrays: FakeAudio(
                sample for array in arrays for sample in array
            ),
        )
        fake_soundfile = SimpleNamespace(write=write_audio)
        fake_torch = SimpleNamespace(
            cuda=SimpleNamespace(synchronize=lambda device: None)
        )
        generation.__globals__.update(
            {"np": fake_numpy, "sf": fake_soundfile, "torch": fake_torch}
        )

        layouts = (
            ("dataset-slug",),
            ("datasets", "owner", "dataset-slug"),
        )
        for layout in layouts:
            with self.subTest(layout=layout), tempfile.TemporaryDirectory(
                prefix="mixam-layout-e2e-"
            ) as temp_dir:
                input_root = Path(temp_dir) / "input"
                output_dir = Path(temp_dir) / "output"
                manifest_dir = input_root.joinpath(*layout)
                manifest_dir.mkdir(parents=True)
                output_dir.mkdir()
                job_id = "c" * 32
                endpoint = "https://mixam.example/api/jobs/job-id/upload-url"
                job_request = {
                    "job_id": job_id,
                    "reference_text": "Voice reference transcript.",
                    "script": "A test sentence.",
                    "language": "English",
                    "upload_capability": "job-scoped-capability",
                    "upload_url_endpoint": endpoint,
                }
                manifest_path = manifest_dir / "mixam-job.json"
                manifest_path.write_text(json.dumps(job_request), encoding="utf-8")
                reference_path = manifest_dir / "reference.wav"
                reference_path.write_bytes(b"fake-reference-wav")

                located_manifest = find_manifest(input_root)
                self.assertEqual(located_manifest, manifest_path)
                self.assertEqual(
                    list(input_root.glob("*/mixam-job.json")),
                    [manifest_path] if len(layout) == 1 else [],
                )
                self.assertEqual(
                    list(input_root.rglob("mixam-job.json")), [manifest_path]
                )
                loaded_job = json.loads(
                    located_manifest.read_text(encoding="utf-8")
                )
                located_reference = located_manifest.parent / "reference.wav"
                self.assertTrue(located_reference.is_file())

                _, _, _, _, _, output_audio_path = generation(
                    model,
                    loaded_job["script"],
                    loaded_job["language"],
                    located_reference,
                    loaded_job["reference_text"],
                    loaded_job["job_id"],
                    output_dir,
                )
                self.assertTrue(output_audio_path.is_file())

                refresh_response = MagicMock()
                refresh_response.__enter__.return_value = refresh_response
                refresh_response.read.return_value = json.dumps(
                    {
                        "signed_upload_url":
                            "https://storage.example/upload?token=fresh"
                    }
                ).encode("utf-8")
                put_response = MagicMock()
                put_response.__enter__.return_value = put_response
                put_response.status = 200
                with patch(
                    "urllib.request.urlopen",
                    side_effect=[refresh_response, put_response],
                ) as open_url:
                    upload_job_audio(loaded_job, output_audio_path)

                refresh_request = open_url.call_args_list[0].args[0]
                upload_request = open_url.call_args_list[1].args[0]
                self.assertEqual(refresh_request.get_method(), "POST")
                self.assertEqual(refresh_request.full_url, endpoint)
                self.assertEqual(
                    refresh_request.get_header("X-mixam-upload-capability"),
                    "job-scoped-capability",
                )
                self.assertEqual(upload_request.get_method(), "PUT")
                self.assertEqual(
                    upload_request.full_url,
                    "https://storage.example/upload?token=fresh",
                )
                self.assertEqual(upload_request.data, b"mock-wav")

    def test_upload_retries_with_a_fresh_url_and_surfaces_final_failure(self) -> None:
        upload_job_audio = self.functions["upload_job_audio"]
        job_request = {
            "upload_capability": "job-scoped-capability",
            "upload_url_endpoint": "https://mixam.example/api/jobs/job-id/upload-url",
        }
        output_path = Path("generated.wav")
        request_url = MagicMock(
            side_effect=[
                "https://storage.example/upload?token=first",
                "https://storage.example/upload?token=second",
            ]
        )
        upload = MagicMock(side_effect=[TimeoutError("temporary timeout"), None])
        with (
            patch.dict(
                upload_job_audio.__globals__,
                {
                    "request_job_upload_url": request_url,
                    "upload_generated_audio": upload,
                },
            ),
            patch("time.sleep") as sleep,
        ):
            upload_job_audio(job_request, output_path)

        self.assertEqual(request_url.call_count, 2)
        self.assertEqual(upload.call_count, 2)
        sleep.assert_called_once_with(2)

        request_url = MagicMock(
            return_value="https://storage.example/upload?token=fresh"
        )
        upload = MagicMock(side_effect=TimeoutError("persistent timeout"))
        with (
            patch.dict(
                upload_job_audio.__globals__,
                {
                    "request_job_upload_url": request_url,
                    "upload_generated_audio": upload,
                },
            ),
            patch("time.sleep"),
        ):
            with self.assertRaisesRegex(RuntimeError, "failed after 3 attempts"):
                upload_job_audio(job_request, output_path)

    def test_manifest_discovery_logs_all_files_when_manifest_count_is_wrong(self) -> None:
        find_manifest = self.functions["find_mixam_job_manifest"]
        with tempfile.TemporaryDirectory(prefix="mixam-layout-error-") as temp_dir:
            input_root = Path(temp_dir)
            stray_file = input_root / "datasets" / "owner" / "dataset" / "readme.txt"
            stray_file.parent.mkdir(parents=True)
            stray_file.write_text("not the manifest", encoding="utf-8")

            with self.assertLogs("mixam-notebook-tests", level="ERROR") as logs:
                with self.assertRaisesRegex(RuntimeError, "found 0"):
                    find_manifest(input_root)

        self.assertTrue(any(stray_file.name in line for line in logs.output))

    def test_upload_url_refresh_falls_back_to_manifest_signed_url(self) -> None:
        request_upload_url = self.functions["request_job_upload_url"]
        fallback_url = "https://storage.example/upload?token=fallback"
        with (
            patch(
                "urllib.request.urlopen",
                side_effect=TimeoutError("temporary API timeout"),
            ),
            self.assertLogs("mixam-notebook-tests", level="WARNING"),
        ):
            result = request_upload_url(
                {
                    "upload_capability": "job-scoped-capability",
                    "upload_url_endpoint":
                        "https://mixam.example/api/jobs/job-id/upload-url",
                    "signed_upload_url": fallback_url,
                }
            )

        self.assertEqual(result, fallback_url)


if __name__ == "__main__":
    unittest.main()
