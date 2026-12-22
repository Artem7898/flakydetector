"""Shared file-selection policy for static discovery and recorder provenance."""

from pathlib import PurePath

EXCLUDE = {".git", ".venv", "venv", "__pycache__", "node_modules", "dist", "build"}


def selected(path: PurePath, excluded: set[str] | None = None) -> bool:
    excluded = EXCLUDE if excluded is None else excluded
    return (
        path.suffix == ".py"
        and (
            path.name == "conftest.py"
            or path.name.startswith("test_")
            or path.name.endswith("_test.py")
        )
        and (not any(part in excluded for part in path.parts))
    )
