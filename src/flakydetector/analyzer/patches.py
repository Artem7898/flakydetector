"""Recognize direct mock replacements without executing a patch or its callbacks."""

from __future__ import annotations

import ast
import builtins

from flakydetector.analyzer.semantics import CLIENTS, CONTROLLED_TRANSPORTS
from flakydetector.analyzer.syntax import argument, dotted, mock_default, resolve

MOCKS = {"unittest.mock.Mock", "unittest.mock.MagicMock", "unittest.mock.AsyncMock"}
PATCH = {"patch", "unittest.mock.patch", "mock.patch", "mocker.patch"}
PATCH_OBJECT = {f"{name}.object" for name in PATCH}


def _none(value: ast.expr | None) -> bool:
    return value is None or isinstance(value, ast.Constant) and value.value is None


def _concrete(value: ast.expr | None, aliases: dict[str, str]) -> bool:
    """Values that cannot be the mock.DEFAULT sentinel."""
    if isinstance(value, (ast.Constant, ast.Tuple, ast.List, ast.Dict, ast.Set, ast.Lambda)):
        return True
    return isinstance(value, ast.Call) and resolve(value.func, aliases) in MOCKS | {"object"}


def _literal_callback(node: ast.Lambda, aliases: dict[str, str]) -> bool:
    # Even a tuple or dict literal can call the original while computing its elements.
    return _concrete(node.body, aliases) and not any(
        isinstance(child, ast.Call) for child in ast.walk(node.body)
    )


def _mock_instance(node: ast.Call, aliases: dict[str, str], *, client: bool) -> bool:
    # Positional Mock arguments may configure a side effect or wrapping behavior.
    return (
        not node.args
        and resolve(node.func, aliases) in MOCKS
        and _dispatch(node, aliases, client=client)
    )


def _controlled_client(result: ast.expr | None, aliases: dict[str, str]) -> bool:
    """A patched constructor can still hand back a real client or a proxy for one."""
    if mock_default(result, aliases):
        return True
    if not isinstance(result, ast.Call):
        return _concrete(result, aliases)
    factory = resolve(result.func, aliases)
    if factory in MOCKS:
        return not result.args and all(
            kw.arg in {"name", "spec", "spec_set"} for kw in result.keywords
        )
    transport = next((kw.value for kw in result.keywords if kw.arg == "transport"), None)
    return (
        factory in CLIENTS
        and isinstance(transport, ast.Call)
        and resolve(transport.func, aliases) in CONTROLLED_TRANSPORTS
    )


def _dispatch(node: ast.Call, aliases: dict[str, str], *, client: bool) -> bool:
    # Mock dispatches side_effect, return_value, then wraps. A DEFAULT result
    # continues down this chain. An opaque callback could call the original itself.
    options = {kw.arg: kw.value for kw in node.keywords}
    if None in options:
        return False
    result = options.get("return_value")
    if client and not _controlled_client(result, aliases):
        return False
    effect = options.get("side_effect")
    if effect is not None and not _none(effect):
        if isinstance(effect, (ast.List, ast.Tuple)):
            if client and not all(_controlled_client(item, aliases) for item in effect.elts):
                return False
            if all(_concrete(item, aliases) for item in effect.elts):
                return True
        elif isinstance(effect, ast.Lambda):
            if _literal_callback(effect, aliases):
                return True
            if not mock_default(effect.body, aliases):
                return False
        elif isinstance(effect, ast.Call) and resolve(effect.func, aliases) in MOCKS:
            return _mock_instance(effect, aliases, client=client)
        else:
            kind = effect.func if isinstance(effect, ast.Call) else effect
            exception = getattr(builtins, resolve(kind, aliases), None)
            return isinstance(exception, type) and issubclass(exception, BaseException)
    return _none(options.get("wraps")) or _concrete(result, aliases)


def _replaces_call(
    node: ast.Call, aliases: dict[str, str], new_index: int, *, client: bool
) -> bool:
    replacement = argument(node, new_index, "new")
    if replacement is not None and not mock_default(replacement, aliases):
        if isinstance(replacement, ast.Call):
            return _mock_instance(replacement, aliases, client=client)
        return isinstance(replacement, ast.Lambda) and _literal_callback(replacement, aliases)
    factory = next((kw.value for kw in node.keywords if kw.arg == "new_callable"), None)
    if factory is not None and not _none(factory) and resolve(factory, aliases) not in MOCKS:
        return False
    return _dispatch(node, aliases, client=client)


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
    if _replaces_call(node, aliases, new_index, client=key in CLIENTS):
        mocks.add(key)
    else:
        mocks.discard(key)
