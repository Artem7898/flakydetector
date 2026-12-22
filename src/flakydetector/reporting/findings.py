"""Canonical findings and line-shift-stable identities, independent of transport."""

from __future__ import annotations

import ast
import copy
import hashlib
import json
from collections import defaultdict
from collections.abc import Mapping
from typing import cast

from flakydetector.analyzer.syntax import character_column, imports, resolve
from flakydetector.models.domain import AnalysisResponse, ASTPattern, StaticFinding
from flakydetector.reporting.catalog import FINGERPRINT_VERSION, RULES, Rule
from flakydetector.security.privacy import safe_path


def digest(parts: object) -> str:
    return hashlib.sha256(
        json.dumps(parts, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode(),
    ).hexdigest()


class Canonical(ast.NodeTransformer):
    def __init__(self, aliases: dict[str, str]) -> None:
        self.aliases = aliases

    def visit_Call(self, node: ast.Call) -> ast.AST:
        target = resolve(node.func, self.aliases)
        visited = self.generic_visit(node)
        if isinstance(visited, ast.Call) and target:
            visited.func = ast.Name(id=target, ctx=ast.Load())
        return visited


def structural_key(value: object) -> str:
    """Stable AST encoding. Python 3.13 changed ast.dump's empty-field defaults."""
    if isinstance(value, ast.AST):
        fields = (
            f"{key}={structural_key(item)}"
            for key, item in ast.iter_fields(value)
            if item is not None
        )
        return f"{type(value).__name__}({','.join(fields)})"
    if isinstance(value, list):
        return "[" + ",".join(structural_key(item) for item in cast(list[object], value)) + "]"
    return repr(value)


class SignatureIndex:
    """Resolve all findings in a file with one walk and a single import map."""

    def __init__(self, source: str, coordinates: set[tuple[int, int | None]]) -> None:
        self.nodes: dict[tuple[int, int | None], list[ast.AST]] = defaultdict(list)
        self.aliases: dict[str, str] = {}
        try:
            tree = ast.parse(source)
        except (SyntaxError, ValueError, RecursionError):
            return
        self.aliases = imports(tree)
        lines = source.splitlines()
        requested_lines = {line for line, _ in coordinates}
        for node in ast.walk(tree):
            if not isinstance(node, (ast.expr, ast.stmt)) or node.lineno not in requested_lines:
                continue
            column = character_column(lines, node.lineno, node.col_offset)
            if column is not None and (node.lineno, column) in coordinates:
                self.nodes[node.lineno, column].append(node)
            if (node.lineno, None) in coordinates:
                self.nodes[node.lineno, None].append(node)

    def signature(self, pattern: ASTPattern) -> str:
        loc = pattern.location
        candidates = self.nodes.get((loc.line_start, loc.column_start))
        if not candidates:
            return pattern.pattern_type
        # Prefer the entire call/operator over a name at the same position.
        preferred = [
            n
            for n in candidates
            if isinstance(n, (ast.Call, ast.Compare, ast.Assign, ast.AugAssign))
        ]
        node = max(preferred or candidates, key=lambda n: len(structural_key(n)))
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            return digest([pattern.pattern_type, node.name, structural_key(node.args)])
        return structural_key(Canonical(self.aliases).visit(copy.deepcopy(node)))


def build_findings(
    response: AnalysisResponse,
    sources: Mapping[str, str],
    custom_rules: Mapping[str, Rule] | None = None,
) -> tuple[StaticFinding, ...]:
    coordinates: dict[str, set[tuple[int, int | None]]] = defaultdict(set)
    grouped: dict[tuple[str, int, int, str, str], list[tuple[ASTPattern, str]]] = defaultdict(list)
    for result in response.results:
        for p in result.patterns:
            if p.confidence < 0.5:
                continue
            coordinates[p.location.file_path].add((p.location.line_start, p.location.column_start))
            key = (
                p.location.file_path,
                p.location.line_start,
                p.location.column_start or 0,
                p.pattern_type,
                p.location.function_name or "",
            )
            nodeid = (
                f"{result.file_path}::{result.test_name}"
                if result.result_kind == "test_candidate"
                else ""
            )
            grouped[key].append((p, nodeid))
    indices = {
        path: SignatureIndex(sources.get(path, ""), positions)
        for path, positions in coordinates.items()
    }
    occurrences: dict[str, int] = defaultdict(int)
    findings: list[StaticFinding] = []
    for _key, associations in sorted(grouped.items()):
        pattern = associations[0][0]
        rule = RULES.get(pattern.pattern_type)
        if rule is None and custom_rules:
            rule = custom_rules.get(pattern.pattern_type)
        if rule is None:
            raise ValueError(f"No versioned rule for {pattern.pattern_type}")
        path = safe_path(pattern.location.file_path)
        base = digest(
            [
                FINGERPRINT_VERSION,
                path,
                pattern.location.class_name,
                pattern.location.function_name,
                rule.id,
                indices[pattern.location.file_path].signature(pattern),
            ],
        )
        occurrence = occurrences[base]
        occurrences[base] += 1
        facts = [rule.title]
        call = pattern.metadata.get("network_call")
        if isinstance(call, str) and all(c.isalnum() or c in "._" for c in call):
            facts.append(f"Resolved call: {call}")
        timeout = pattern.metadata.get("timeout_seconds")
        if isinstance(timeout, (float, int)) and (not isinstance(timeout, bool)):
            facts.append(f"Literal timeout: {timeout:g} seconds")
        findings.append(
            StaticFinding(
                fingerprint_version=FINGERPRINT_VERSION,
                finding_id=digest([base, occurrence]),
                rule_id=rule.id,
                rule_version=rule.version,
                title=rule.title,
                severity=pattern.severity,
                confidence=pattern.confidence,
                location=pattern.location,
                test_nodeids=tuple(sorted({n for _, n in associations if n})),
                facts=tuple(facts),
                limitations=(
                    rule.limitation,
                    "Dynamic bindings or unsupported control flow may require manual review.",
                ),
                suggested_experiments=(
                    "Review the resolved boundary and its cleanup on every exit path.",
                    "Capture repeated executions with the same recorded provenance. Changing treatment creates a separate experiment, not more baseline attempts.",
                ),
            ),
        )
    return tuple(findings)
