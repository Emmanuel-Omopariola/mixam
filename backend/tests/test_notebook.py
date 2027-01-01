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
        "split_script_into_parts",
        "generate_voice_clone_with_limit_check",
        "generate_script_audio",
        "upload_generated_audio",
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
        "re": __import__("re"),
        "time": time,
        "logger": logging.getLogger("mixam-notebook-tests"),
        "device": "cuda:0",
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
        self.assertEqual(request.get_header("X-upsert"), "false")
        self.assertEqual(request.data, b"mock-wav-data")


if __name__ == "__main__":
    unittest.main()
