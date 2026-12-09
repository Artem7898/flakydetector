"""Explicit, resumable advisory generation; source is sent only to the chosen endpoint."""

from __future__ import annotations

import argparse
import os
from pathlib import Path

from flakydetector.dataset.records import DatasetRecord
from flakydetector.llm import ProviderConfigurationError, analyze_dataset, openai_completion


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument(
        "--base-url", default=os.getenv("LLM_BASE_URL", "http://127.0.0.1:11434/v1")
    )
    parser.add_argument("--model", default=os.getenv("LLM_MODEL", "qwen2.5-coder:7b"))
    parser.add_argument(
        "--allow-remote",
        action="store_true",
        help="Allow sending source/tracebacks to a non-loopback endpoint",
    )
    args = parser.parse_args()
    try:
        complete = openai_completion(
            args.base_url,
            os.getenv("OPENAI_API_KEY") or "local-no-auth",
            allow_remote=args.allow_remote,
        )
    except ProviderConfigurationError as exc:
        parser.error(str(exc))
    except Exception as exc:
        raise SystemExit(f"Provider initialization failed ({type(exc).__name__})") from None
    records = [
        DatasetRecord.model_validate_json(line)
        for line in args.input.read_bytes().splitlines()
        if line.strip()
    ]
    ok, errors = analyze_dataset(
        records,
        args.output,
        model=args.model,
        complete=complete,
    )
    print(f"completed={ok} errors={errors}; explanations are unverified hypotheses")
    if errors:
        raise SystemExit(2)


if __name__ == "__main__":
    main()
