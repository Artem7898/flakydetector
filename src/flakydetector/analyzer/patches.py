"""Recognize direct mock replacements without executing a patch or its callbacks."""

from __future__ import annotations

import ast
import builtins

from flakydetector.analyzer.syntax import argument, dotted, resolve

PATCH = {"patch", "unittest.mock.patch", "mock.patch", "mocker.patch"}
PATCH_OBJECT = {f"{name}.object" for name in PATCH}


def _none(value: ast.expr | None) -> bool:
    return value is None or isinstance(value, ast.Constant) and value.value is None


def _concrete(value: ast.expr | None, aliases: dict[str, str]) -> bool:
    """Values that cannot be the mock.DEFAULT sentinel."""
    if isinstance(value, (ast.Constant, ast.Tuple, ast.List, ast.Dict, ast.Set, ast.Lambda)):
        return True
    return isinstance(value, ast.Call) and resolve(value.func, aliases) in {
        "object",
        "unittest.mock.Mock",
        "unittest.mock.MagicMock",
        "unittest.mock.AsyncMock",
    }


def _replaces_call(node: ast.Call, aliases: dict[str, str], new_index: int) -> bool:
    # Mock dispatches side_effect, return_value, then wraps. A DEFAULT result
    # continues down this chain. An opaque callback could call the original itself.
    options = {kw.arg: kw.value for kw in node.keywords}
    if None in options or "new_callable" in options:
        return False
    replacement = argument(node, new_index, "new")
    if replacement is not None:
        return isinstance(replacement, ast.Lambda) and _concrete(replacement.body, aliases)
    effect = options.get("side_effect")
    if effect is not None and not _none(effect):
        if isinstance(effect, (ast.List, ast.Tuple)):
            if all(_concrete(item, aliases) for item in effect.elts):
                return True
        elif isinstance(effect, ast.Lambda):
            if _concrete(effect.body, aliases):
                return True
            if resolve(effect.body, aliases) not in {"unittest.mock.DEFAULT", "mock.DEFAULT"}:
                return False
        else:
            kind = effect.func if isinstance(effect, ast.Call) else effect
            exception = getattr(builtins, resolve(kind, aliases), None)
            return isinstance(exception, type) and issubclass(exception, BaseException)
    return _none(options.get("wraps")) or _concrete(options.get("return_value"), aliases)


def apply_patch(node: ast.AST, aliases: dict[str, str], mocks: set[str]) -> None:
    """Update the active replacement at a known lookup site."""
    if not isinstance(node, ast.Call):
        return
    name = resolve(node.func, aliases)
    if not name and dotted(node.func) in {"mocker.patch", "mocker.patch.object"}:
        name = dotted(node.func)
    if name not in PATCH | PATCH_OBJECT:
        return
    target = argument(node, 0, "target")
    if name in PATCH_OBJECT:
        attr = argument(node, 1, "attribute")
        if target is None or not isinstance(attr, ast.Constant) or not isinstance(attr.value, str):
            return
        key = f"{resolve(target, aliases)}.{attr.value}"
        new_index = 2
    else:
        if not isinstance(target, ast.Constant) or not isinstance(target.value, str):
            return
        key = target.value
        new_index = 1
    if _replaces_call(node, aliases, new_index):
        mocks.add(key)
    else:
        mocks.discard(key)
