"""Lexical helpers shared by the AST and fixture adapters."""

from __future__ import annotations

import ast
from collections.abc import Iterator

Function = ast.FunctionDef | ast.AsyncFunctionDef


def scope_nodes(node: ast.AST) -> Iterator[ast.AST]:
    """Visit one lexical scope; nested definitions are not part of its body."""
    for child in ast.iter_child_nodes(node):
        yield child
        if not isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
            yield from scope_nodes(child)


def dotted(node: ast.AST) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        base = dotted(node.value)
        return f"{base}.{node.attr}" if base else ""
    return ""


def imports(node: ast.AST) -> dict[str, str]:
    result: dict[str, str] = {}
    for child in scope_nodes(node):
        if isinstance(child, ast.Import):
            for alias in child.names:
                result[alias.asname or alias.name.split(".")[0]] = (
                    alias.name if alias.asname else alias.name.split(".")[0]
                )
        elif isinstance(child, ast.ImportFrom) and child.module:
            for alias in child.names:
                result[alias.asname or alias.name] = f"{child.module}.{alias.name}"
    return result


def resolve(node: ast.AST, bindings: dict[str, str]) -> str:
    name = dotted(node)
    root, _, tail = name.partition(".")
    base = bindings.get(root, root)
    return f"{base}.{tail}" if tail and base else base


def string_args(node: ast.Call) -> tuple[str, ...]:
    return tuple(
        a.value for a in node.args if isinstance(a, ast.Constant) and isinstance(a.value, str)
    )


def parameter_names(node: Function, aliases: dict[str, str]) -> set[str]:
    names: set[str] = set()
    for dec in node.decorator_list:
        if (
            isinstance(dec, ast.Call)
            and resolve(dec.func, aliases).endswith("mark.parametrize")
            and dec.args
        ):
            arg = dec.args[0]
            if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                names.update(x.strip() for x in arg.value.split(","))
            elif isinstance(arg, (ast.Tuple, ast.List)):
                names.update(
                    (
                        x.value
                        for x in arg.elts
                        if isinstance(x, ast.Constant) and isinstance(x.value, str)
                    ),
                )
    return names


def mock_default(value: ast.expr | None, aliases: dict[str, str]) -> bool:
    """An omitted new argument and an explicit DEFAULT both ask patch to make a mock."""
    return value is None or resolve(value, aliases) in {"unittest.mock.DEFAULT", "mock.DEFAULT"}


def requested_fixtures(node: Function, aliases: dict[str, str]) -> tuple[str, ...]:
    params = parameter_names(node, aliases)
    names = [
        a.arg
        for a in (*node.args.posonlyargs, *node.args.args, *node.args.kwonlyargs)
        if a.arg not in {"self", "cls"} | params
    ]
    injected = 0
    for dec in node.decorator_list:
        if isinstance(dec, ast.Call):
            target = resolve(dec.func, aliases)
            arity = 2 if target.endswith(".patch.object") or target == "patch.object" else 1
            if (
                target
                in {"patch", "unittest.mock.patch", "patch.object", "unittest.mock.patch.object"}
                and argument(dec, 0, "target") is not None
                and (arity == 1 or argument(dec, 1, "attribute") is not None)
                and mock_default(argument(dec, arity, "new"), aliases)
            ):
                injected += 1
    names = names[injected:]
    for dec in node.decorator_list:
        if isinstance(dec, ast.Call) and resolve(dec.func, aliases).endswith("mark.usefixtures"):
            names.extend(string_args(dec))
    return tuple(dict.fromkeys(names))


def character_column(lines: list[str], line: int | None, byte_offset: int | None) -> int | None:
    """Translate Python AST UTF-8 offsets to 1-based Unicode code point columns."""
    if line is None or byte_offset is None or (not 1 <= line <= len(lines)):
        return None
    return len(lines[line - 1].encode("utf-8")[:byte_offset].decode("utf-8")) + 1


def argument(call: ast.Call, index: int, keyword: str) -> ast.expr | None:
    """Retrieve a direct argument, leaving **kwargs and *args unresolved."""
    if index < len(call.args):
        return call.args[index]
    return next((kw.value for kw in call.keywords if kw.arg == keyword), None)


def opening_path(call: ast.Call, aliases: dict[str, str]) -> ast.Call | None:
    """A syntactically resolved Path(...).open() receiver."""
    if (
        isinstance(call.func, ast.Attribute)
        and call.func.attr == "open"
        and isinstance(call.func.value, ast.Call)
        and resolve(call.func.value.func, aliases)
        in {"pathlib.Path", "pathlib.PosixPath", "pathlib.WindowsPath"}
    ):
        return call.func.value
    return None
