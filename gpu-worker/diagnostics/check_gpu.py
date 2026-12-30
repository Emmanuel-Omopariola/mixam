"""Print Python, PyTorch, CUDA, and visible GPU diagnostics."""

from __future__ import annotations

import sys


def main() -> int:
    print(f"Python version: {sys.version.replace(chr(10), ' ')}")

    try:
        import torch
    except ImportError as exc:
        print(f"PyTorch unavailable: {exc}", file=sys.stderr)
        return 1

    print(f"PyTorch version: {torch.__version__}")
    print(f"PyTorch CUDA build: {torch.version.cuda}")
    cuda_available = torch.cuda.is_available()
    print(f"CUDA available: {cuda_available}")
    device_count = torch.cuda.device_count() if cuda_available else 0
    print(f"Visible CUDA GPU count: {device_count}")

    if not cuda_available:
        return 0

    exit_code = 0
    for index in range(device_count):
        device = torch.device(f"cuda:{index}")
        try:
            properties = torch.cuda.get_device_properties(index)
            memory_gib = properties.total_memory / (1024**3)
            print(f"GPU {index}: {properties.name}; total memory: {memory_gib:.2f} GiB")
            sample = torch.tensor([1.0], device=device)
            torch.cuda.synchronize(device)
            print(f"GPU {index} tensor access: OK (value={sample.item()})")
        except Exception as exc:
            print(f"GPU {index} CUDA access failed: {exc}", file=sys.stderr)
            exit_code = 1

    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
