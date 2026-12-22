"""Conservative diff selection for local Git worktrees, independent of test collection."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path, PurePosixPath


def changed_tests(root: Path, base: str, sources: dict[str, str]) -> dict[str, str] | None:
    """Return None if a narrowed scan could miss changes to shared inputs."""

    def git(*args: str) -> bytes:
        try:
            return subprocess.run(
                ["git", "-C", str(root), *args],
                check=True,
                timeout=30,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
            ).stdout
        except subprocess.SubprocessError as exc:
            raise ValueError("Cannot resolve Git comparison") from exc

    if git("rev-parse", "--show-prefix").strip():
        raise ValueError("Use the repository root as --project-root")
    commit = git("rev-parse", "--verify", "--end-of-options", f"{base}^{{commit}}").decode().strip()
    ancestor = git("merge-base", commit, "HEAD").decode().strip()
    paths = git("diff", "--no-ext-diff", "--name-only", "-z", "--no-renames", ancestor, "--")
    paths += git("ls-files", "--others", "--exclude-standard", "-z", "--")
    changed = {os.fsdecode(name) for name in paths.split(b"\0") if name}
    if not changed or not changed.issubset(sources):
        return None
    keep = set(changed)
    for name in changed:
        path = PurePosixPath(name)
        if path.name == "conftest.py":
            return None
        keep.update((parent / "conftest.py").as_posix() for parent in path.parents)
    return {name: code for name, code in sources.items() if name in keep}
