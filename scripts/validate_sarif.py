"""Validate generated reports against the official SARIF 2.1.0 Errata 01 schema.

The default uses an immutable revision of the OASIS Technical Committee repository.
Pass --schema with a reviewed official schema to validate offline.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import urllib.request
from pathlib import Path

from jsonschema import FormatChecker
from jsonschema.validators import validator_for

from flakydetector.application import AnalyzeService
from flakydetector.reporting.sarif import to_sarif

OASIS_SCHEMA_URL = (
    "https://raw.githubusercontent.com/oasis-tcs/sarif-spec/"
    "a560296ca8c921f3bdb8d4a8db57ab83dae968a7/sarif-2.1/schema/sarif-schema-2.1.0.json"
)
OASIS_SCHEMA_SHA256 = "c3b4bb2d6093897483348925aaa73af03b3e3f4bd4ca38cef26dcb4212a2682e"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--schema", type=Path)
    args = parser.parse_args()
    if args.schema:
        raw = args.schema.read_bytes()
    else:
        with urllib.request.urlopen(OASIS_SCHEMA_URL, timeout=30) as response:
            raw = response.read(500000)
    schema_sha256 = hashlib.sha256(raw).hexdigest()
    if args.schema is None and schema_sha256 != OASIS_SCHEMA_SHA256:
        raise SystemExit(f"Unexpected SHA-256 for the pinned OASIS schema: {schema_sha256}")
    schema = json.loads(raw)
    if schema.get("title") != "Static Analysis Results Format (SARIF) Version 2.1.0 JSON Schema":
        raise SystemExit("Unexpected schema identity")
    validator_class = validator_for(schema)
    validator_class.check_schema(schema)
    validator = validator_class(schema, format_checker=FormatChecker())
    cases = {
        "tests/test_unicode_ñ.py": 'import requests\ndef test_payment():\n    requests.get("https://example.invalid")\n',
        "tests/test_clean.py": "def test_ok():\n    assert 1 == 1\n",
    }
    for sources in (
        cases,
        {"tests/test_bad.py": "def bad(:"},
        {"tests/test_ok.py": "def test_ok(): pass"},
    ):
        validator.validate(to_sarif(AnalyzeService().analyze(sources)))
    print(
        json.dumps(
            {
                "official_schema_sha256": schema_sha256,
                "cases": 3,
                "status": "passed",
            },
        ),
    )


if __name__ == "__main__":
    main()
