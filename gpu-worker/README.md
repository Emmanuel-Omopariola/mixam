# GPU worker

The Kaggle notebook is the first Mixam voice-cloning test. It installs the pinned `qwen-tts` package at runtime and loads the pinned Qwen3-TTS 0.6B Base checkpoint. No Qwen package or model weights are installed or downloaded on the local development machine.

The notebook uses one Tesla T4 (`cuda:0`) in FP16 with PyTorch SDPA. Before package installation or model download, it checks the GPU type and free memory, free space on the Hugging Face cache and Kaggle output volume, plus the configured voice recording and transcript. It fails closed if capacity is insufficient or the inputs are missing.

## Voice input

Create a private Kaggle dataset containing your own `reference.wav` recording. Attach it to the notebook and add its `owner/dataset-slug` to `dataset_sources` in `gpu-worker/kaggle/kernel-metadata.json`. In the notebook configuration cell, set `REFERENCE_AUDIO_PATH` to the mounted file and `REFERENCE_TEXT` to its accurate transcript. The sample script is intentionally short.

The run writes `mixam_voice_clone_test.wav`, `mixam_voice_clone_metrics.json`, and `mixam-voice-clone.log` under `/kaggle/working/`. Retrieve them with the existing Kaggle helper's `output` and `logs` commands. Voice cloning is not considered validated until a run successfully generates and retrieves audio.
