"""Explicit claim-level advisory triage; loopback provider by default, never an executor."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

from pydantic import TypeAdapter, ValidationError

from flakydetector.intelligence.triage import propose_triage
from flakydetector.llm import ProviderConfigurationError, openai_completion


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--evidence",
        type=Path,
        required=True,
        help="JSON object: evidence ID -> already-authorized text",
    )
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--base-url", default="http://127.0.0.1:11434/v1")
    parser.add_argument("--model", required=True)
    parser.add_argument("--allow-remote", action="store_true")
    args = parser.parse_args()
    if args.evidence.stat().st_size > 250000:
        parser.error("Evidence input exceeds 250 KB")
    try:
        evidence = TypeAdapter(dict[str, str]).validate_json(
            args.evidence.read_bytes(), strict=True
        )
    except ValidationError:
        parser.error("Evidence must map IDs to text")
    try:
        result = propose_triage(
            evidence,
            model=args.model,
            complete=openai_completion(
                args.base_url,
                os.getenv("OPENAI_API_KEY") or "local-no-auth",
                allow_remote=args.allow_remote,
            ),
        )
    except ProviderConfigurationError as exc:
        parser.error(str(exc))
    except Exception as exc:
        # Provider exceptions can contain bodies/keys; never echo the exception text.
        raise SystemExit(f"Advisory rejected ({type(exc).__name__}); no verdict changed") from None
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    main()
