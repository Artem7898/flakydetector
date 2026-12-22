"""Trusted, in-process Python extension point for syntactic call rules."""

from __future__ import annotations

import ast
import re
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass

from flakydetector.analyzer.syntax import character_column
from flakydetector.models.domain import (
    ASTPattern,
    CodeLocation,
    FlakyCategory,
    FlakySeverity,
    SourceAnalysis,
)
from flakydetector.reporting.catalog import Rule


@dataclass(frozen=True, slots=True, kw_only=True)
class CallRule(Rule):
    """A pure predicate over call nodes in discovered test bodies. Bump version on change."""

    matches: Callable[[ast.Call], bool]
    severity: FlakySeverity = FlakySeverity.MEDIUM
    category: FlakyCategory = FlakyCategory.UNKNOWN

    def __post_init__(self) -> None:
        if not re.fullmatch(r"CUSTOM-[A-Z0-9][A-Z0-9-]{0,55}", self.id):
            raise ValueError("Custom rules need a unique CUSTOM- ID")
        if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", self.version):
            raise ValueError("Use a numeric major.minor.patch rule version")
        if any(
            not value.strip() or not value.isprintable() for value in (self.title, self.limitation)
        ):
            raise ValueError("Use printable, source-free rule metadata")


def _calls(function: ast.FunctionDef | ast.AsyncFunctionDef) -> Iterator[ast.Call]:
    pending: list[ast.AST] = list(reversed(function.body))
    while pending:
        node = pending.pop()
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
            continue
        if isinstance(node, ast.Call):
            yield node
        pending.extend(reversed(list(ast.iter_child_nodes(node))))


def apply_rules(source: SourceAnalysis, code: str, rules: Sequence[CallRule]) -> SourceAnalysis:
    """Only revisit files accepted by the built-in analyzer and its input limits."""
    if not source.ok or not source.tests:
        return source
    tests = {test.line: test for test in source.tests}
    lines = code.splitlines()
    patterns = list(source.patterns)
    for function in ast.walk(ast.parse(code)):
        if (
            not isinstance(function, (ast.FunctionDef, ast.AsyncFunctionDef))
            or function.lineno not in tests
        ):
            continue
        test = tests[function.lineno]
        for node in _calls(function):
            for rule in rules:
                if not rule.matches(node):
                    continue
                patterns.append(
                    ASTPattern(
                        pattern_type=rule.id,
                        category=rule.category,
                        severity=rule.severity,
                        description=rule.title,
                        code_snippet="",
                        confidence=1.0,
                        location=CodeLocation(
                            file_path=source.file_path,
                            function_name=test.name,
                            class_name=test.class_name,
                            line_start=node.lineno,
                            line_end=node.end_lineno,
                            column_start=character_column(lines, node.lineno, node.col_offset),
                            column_end=character_column(
                                lines, node.end_lineno, node.end_col_offset
                            ),
                        ),
                    )
                )
    return source.model_copy(update={"patterns": tuple(patterns)})
