"""Compare the checkout's locked packages to a local base commit, without registry access."""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import tomllib
from collections.abc import Iterator
from pathlib import Path

type Inventory = dict[str, list[dict[str, str]]]


def packages(path: str, raw: bytes) -> Iterator[tuple[str, str, str]]:
    if path == "uv.lock":
        for item in tomllib.loads(raw.decode("utf-8"))["package"]:
            source = item.get("source", {})
            if source.get("editable") == "." or source.get("virtual") == ".":
                continue
            yield item["name"], item["version"], "unknown"
    else:
        for location, item in json.loads(raw)["packages"].items():
            if not location:
                continue
            # Keep the scope of @owner/name and preserve all nested versions.
            name = item.get("name") or location.rsplit("node_modules/", 1)[-1]
            license_id = item.get("license")
            if not isinstance(license_id, str) or not license_id.strip():
                license_id = "unknown"
            yield name, item["version"], license_id


def inventory(path: str, raw: bytes) -> Inventory:
    result: Inventory = {}
    for name, version, license_id in sorted(set(packages(path, raw))):
        result.setdefault(name, []).append({"version": version, "license": license_id})
    return result


def changes(before: Inventory, after: Inventory) -> dict[str, object]:
    return {
        "added": {name: after[name] for name in after.keys() - before.keys()},
        "removed": {name: before[name] for name in before.keys() - after.keys()},
        "changed": {
            name: {"before": before[name], "after": after[name]}
            for name in before.keys() & after.keys()
            if before[name] != after[name]
        },
    }


def review(base: str) -> dict[str, object]:
    if not re.fullmatch(r"[0-9A-Fa-f]{40}", base):
        raise ValueError("--base must be a 40-character hexadecimal Git commit SHA")
    result: dict[str, object] = {"base": base.lower()}
    for ecosystem, path in (("python", "uv.lock"), ("npm", "dashboard_frontend/package-lock.json")):
        raw = subprocess.check_output(
            ["git", "show", f"{base}:{path}"],
            timeout=30,
            env={**os.environ, "GIT_NO_LAZY_FETCH": "1", "GIT_ALLOW_PROTOCOL": ""},
        )
        result[ecosystem] = changes(inventory(path, raw), inventory(path, Path(path).read_bytes()))
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", required=True, help="Full SHA available in the local checkout")
    args = parser.parse_args()
    try:
        result = review(args.base)
    except (
        OSError,
        ValueError,
        KeyError,
        TypeError,
        AttributeError,
        subprocess.SubprocessError,
    ) as exc:
        parser.error(f"Dependency comparison failed: {exc}")
    print(json.dumps(result, separators=(",", ":"), sort_keys=True))


if __name__ == "__main__":
    main()
