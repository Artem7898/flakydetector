"""Conservative diff selection for local Git worktrees, independent of test collection."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path, PurePosixPath

from flakydetector.models.domain import ScanScope


def changed_tests(root: Path, base: str, sources: dict[str, str]) -> dict[str, str] | None:
    """Return None if a narrowed scan could miss changes to shared inputs."""
    return changed_selection(root, base, sources)[0]


def changed_selection(
    root: Path, base: str, sources: dict[str, str]
) -> tuple[dict[str, str] | None, ScanScope]:
    """Resolve refs once and retain the original denominator on fallback."""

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
    subset = _subset(changed, sources)
    scope = ScanScope(
        requested_mode="changed_only",
        effective_mode="full" if subset is None else "changed_only",
        files_available=sum(PurePosixPath(path).name != "conftest.py" for path in sources),
        base_commit=commit,
        merge_base=ancestor,
    )
    return subset, scope


def _subset(changed: set[str], sources: dict[str, str]) -> dict[str, str] | None:
    if not changed or not changed.issubset(sources):
        return None
    keep = set(changed)
    for name in changed:
        path = PurePosixPath(name)
        if path.name == "conftest.py":
            return None
        keep.update((parent / "conftest.py").as_posix() for parent in path.parents)
    return {name: code for name, code in sources.items() if name in keep}
