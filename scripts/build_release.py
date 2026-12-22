"""Allowlisted deterministic archive, with a manifest of exactly the shipped bytes."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import tomllib
import zipfile
from pathlib import Path, PurePosixPath
from typing import cast

from check_release import MANIFEST, read_release, validate_entries

TOP = {
    "SECURITY.md",
    "action.yml",
    "README.md",
    "CONTRIBUTING.md",
    "CODE_OF_CONDUCT.md",
    "README.RUS.md",
    "LICENSE",
    "CHANGELOG.md",
    "pyproject.toml",
    "uv.lock",
    "CITATION.cff",
    ".readthedocs.yaml",
    "Dockerfile",
    "compose.yaml",
    ".env.example",
    ".dockerignore",
    ".gitignore",
    ".pre-commit-config.yaml",
    ".pre-commit-hooks.yaml",
    ".gitlab-ci.yml",
}
TREES = {"src", "tests", "scripts", "docs", ".github"}
FRONTEND = {"src", "package.json", "package-lock.json", "index.html", "vite.config.js"}
EXCLUDE = {
    "__pycache__",
    "_build",
    ".pytest_cache",
    ".ruff_cache",
    "node_modules",
    "static",
    ".venv",
}


def source_names(root: Path) -> list[str]:
    if (root / ".git").exists():
        names = subprocess.check_output(
            ["git", "ls-files", "--cached", "--deduplicate", "-z"],
            cwd=root,
            timeout=30,
        )
        return [os.fsdecode(name) for name in names.split(b"\x00") if name]
    manifest_path = root / MANIFEST
    if manifest_path.is_symlink() or not manifest_path.is_file():
        raise ValueError("Build from a Git checkout or an extracted FlakyDetector source release")
    manifest: object = json.loads(manifest_path.read_bytes())
    if not isinstance(manifest, dict):
        raise ValueError("Invalid source release inventory")
    # The standard JSON decoder only constructs string object keys.
    inventory = cast(dict[str, object], manifest)
    files = inventory.get("files")
    if inventory.get("schema_version") != 1 or not isinstance(files, dict):
        raise ValueError("Invalid source release inventory")
    return list(cast(dict[str, object], files))


def source_entries(root: Path) -> list[tuple[str, bytes]]:
    entries: list[tuple[str, bytes]] = []
    for name in sorted(source_names(root)):
        relative = PurePosixPath(name)
        if (
            not relative.parts
            or relative.is_absolute()
            or relative.as_posix() != name
            or ".." in relative.parts
            or "\\" in name
            or ":" in name
        ):
            raise ValueError(f"Unsafe source inventory path: {name!r}")
        if any(part in EXCLUDE for part in relative.parts[:-1]):
            continue
        if len(relative.parts) == 1:
            if name not in TOP:
                continue
        elif (
            name != "assets/dashboard.png"
            and relative.parts[0] not in TREES
            and not (relative.parts[0] == "dashboard_frontend" and relative.parts[1] in FRONTEND)
        ):
            continue
        path = root / relative
        if path.is_symlink() or path.resolve() != path:
            raise ValueError(f"Refusing symlink: {relative}")
        if path.is_file():
            entries.append((name, path.read_bytes()))
    return entries


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    root = Path(__file__).resolve().parent.parent
    try:
        entries = source_entries(root)
        files = validate_entries(entries, require_manifest=False)
        version = tomllib.loads(files["pyproject.toml"].decode())["project"]["version"]
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        raise SystemExit(str(exc)) from exc
    if not re.fullmatch("[A-Za-z0-9_.-]+", version):
        raise SystemExit("Unsafe release version")
    manifest = {
        "schema_version": 1,
        "version": version,
        "files": {name: hashlib.sha256(data).hexdigest() for name, data in entries},
    }
    entries.append((MANIFEST, (json.dumps(manifest, sort_keys=True, indent=2) + "\n").encode()))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    temporary = args.output.with_name(args.output.name + ".tmp")
    try:
        with zipfile.ZipFile(temporary, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for name, data in sorted(entries):
                info = zipfile.ZipInfo(
                    f"flakydetector-{version}/" + name, date_time=(2025, 1, 1, 0, 0, 0)
                )
                info.compress_type = zipfile.ZIP_DEFLATED
                info.external_attr = 33188 << 16
                archive.writestr(info, data)
        read_release(temporary)
        temporary.replace(args.output)
    finally:
        temporary.unlink(missing_ok=True)
    checksum = hashlib.sha256(args.output.read_bytes()).hexdigest()
    args.output.with_name(args.output.name + ".sha256").write_text(
        f"{checksum}  {args.output.name}\n"
    )
    print(f"Created {args.output.name}: {len(entries)} files; SHA-256 {checksum}")


if __name__ == "__main__":
    main()
