"""Bounded source analysis. Each AST node is attributed in its lexical context."""

from __future__ import annotations

import ast
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path, PurePath, PurePosixPath

from flakydetector.analyzer.fixture_parser import FixtureParser
from flakydetector.analyzer.syntax import (
    Function,
    argument,
    character_column,
    dotted,
    imports,
    opening_path,
    requested_fixtures,
    resolve,
    scope_nodes,
    string_args,
)
from flakydetector.models.domain import (
    AnalysisDiagnostic,
    ASTPattern,
    CodeLocation,
    SourceAnalysis,
    TestDefinition,
)
from flakydetector.models.domain import FlakyCategory as C
from flakydetector.models.domain import FlakySeverity as S

MUTATORS = {
    "append",
    "extend",
    "insert",
    "remove",
    "pop",
    "clear",
    "update",
    "setdefault",
    "add",
    "discard",
    "sort",
    "reverse",
}
NETWORK = {
    "requests.get",
    "requests.post",
    "requests.put",
    "requests.patch",
    "requests.delete",
    "httpx.get",
    "httpx.post",
    "urllib.request.urlopen",
    "urlopen",
    "socket.connect",
}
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


@dataclass(slots=True, kw_only=True)
class Scope:
    name: str
    aliases: dict[str, str]
    globals: set[str] = field(default_factory=lambda: set[str]())
    locals: set[str] = field(default_factory=lambda: set[str]())
    mocks: set[str] = field(default_factory=lambda: set[str]())
    sets: set[str] = field(default_factory=lambda: set[str]())
    direct_imports: set[str] = field(default_factory=lambda: set[str]())


class FlakyPatternVisitor(ast.NodeVisitor):
    def __init__(
        self, tree: ast.Module, source: str, path: str, complexity_threshold: int = 10
    ) -> None:
        self.path = path
        self.lines = source.splitlines()
        self.matches: list[ASTPattern] = []
        self.tests: list[TestDefinition] = []
        self.scopes = [Scope(name="", aliases=imports(tree))]
        # A from-import binds a callable in this module; patching the source module
        # afterwards does not replace that binding. Do not conflate origin with lookup.
        self.module_from_imports = {
            alias.asname or alias.name
            for node in scope_nodes(tree)
            if isinstance(node, ast.ImportFrom)
            for alias in node.names
        }
        module_path = PurePosixPath(path.replace("\\", "/")).with_suffix("")
        self.module_name = ".".join(part for part in module_path.parts if part not in {"/", "."})
        self.classes: list[str] = []
        self.collectible_classes: list[bool] = []
        self.protected_open: set[int] = set()
        self.module_names = {
            n.id
            for n in scope_nodes(tree)
            if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)
        }
        self.complexity_threshold = complexity_threshold

    @property
    def current(self) -> Scope:
        return self.scopes[-1]

    def add(
        self,
        node: ast.AST,
        kind: str,
        category: C,
        severity: S,
        description: str,
        confidence: float,
        fix: str,
        **metadata: str | bool | int,
    ) -> None:
        if not isinstance(node, (ast.expr, ast.stmt)):
            return
        line = int(node.lineno)
        end = getattr(node, "end_lineno", None)
        self.matches.append(
            ASTPattern(
                pattern_type=kind,
                category=category,
                severity=severity,
                description=description,
                confidence=confidence,
                fix_suggestion=fix,
                location=CodeLocation(
                    file_path=self.path,
                    line_start=line,
                    line_end=end,
                    column_start=character_column(self.lines, line, node.col_offset),
                    column_end=character_column(self.lines, end, node.end_col_offset),
                    function_name=self.current.name or None,
                    class_name=".".join(self.classes) or None,
                ),
                code_snippet="\n".join(
                    self.lines[max(0, line - 2) : min(len(self.lines), (end or line) + 1)]
                ),
                metadata=dict(metadata),
            ),
        )

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        self.classes.append(node.name)
        # This is static discovery under the default pytest naming convention,
        # not a claim that collection/imports/custom hooks have been executed.
        enabled = (
            node.name.startswith("Test")
            and (
                not any(
                    (
                        isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef))
                        and child.name in {"__init__", "__new__"}
                        for child in node.body
                    ),
                )
            )
            and (
                not any(
                    (
                        isinstance(child, ast.Assign)
                        and any(
                            (
                                isinstance(target, ast.Name) and target.id == "__test__"
                                for target in child.targets
                            )
                        )
                        and isinstance(child.value, ast.Constant)
                        and (child.value.value is False)
                        for child in node.body
                    ),
                )
            )
        )
        self.collectible_classes.append(enabled and all(self.collectible_classes))
        for child in node.body:
            self.visit(child)
        self.collectible_classes.pop()
        self.classes.pop()

    def _function(self, node: Function) -> None:
        parent = self.current
        aliases = {**parent.aliases, **imports(node)}
        nodes = tuple(scope_nodes(node))
        global_names = {name for n in nodes if isinstance(n, ast.Global) for name in n.names}
        locals_ = {
            n.id for n in nodes if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)
        } - global_names
        locals_.update(
            (a.arg for a in (*node.args.posonlyargs, *node.args.args, *node.args.kwonlyargs)),
        )
        for name in locals_:
            # Do not treat a shadowed imported module as the module.
            aliases[name] = ""
        aliases.update(imports(node))
        scope = Scope(
            name=f"{parent.name}.{node.name}" if parent.name else node.name,
            aliases=aliases,
            globals=global_names,
            locals=locals_,
            direct_imports={
                alias.asname or alias.name
                for child in nodes
                if isinstance(child, ast.ImportFrom)
                for alias in child.names
            },
        )
        for dec in node.decorator_list:
            scope.mocks.update(self._patch_targets(dec))
        is_fixture = any(
            (
                resolve(dec.func if isinstance(dec, ast.Call) else dec, parent.aliases)
                in {"pytest.fixture", "pytest_asyncio.fixture", "fixture"}
                for dec in node.decorator_list
            ),
        )
        if (
            node.name.startswith("test")
            and (not parent.name)
            and (not is_fixture)
            and all(self.collectible_classes)
        ):
            self.tests.append(
                TestDefinition(
                    name=node.name,
                    class_name=".".join(self.classes) or None,
                    line=node.lineno,
                    fixtures=requested_fixtures(node, aliases),
                ),
            )
        self.scopes.append(scope)
        complexity = 1 + sum(
            (
                isinstance(
                    n,
                    (
                        ast.If,
                        ast.IfExp,
                        ast.For,
                        ast.AsyncFor,
                        ast.While,
                        ast.ExceptHandler,
                        ast.comprehension,
                    ),
                )
                for n in nodes
            ),
        )
        complexity += sum(len(n.values) - 1 for n in nodes if isinstance(n, ast.BoolOp))
        complexity += sum(max(0, len(n.cases) - 1) for n in nodes if isinstance(n, ast.Match))
        if complexity > self.complexity_threshold:
            self.add(
                node,
                "high_complexity",
                C.UNKNOWN,
                S.LOW,
                f"Branch complexity {complexity}; maintainability signal, not observed flakiness",
                0.7,
                "Split independent behaviors into focused tests",
                complexity_score=complexity,
            )
        self._block(node.body)
        self.scopes.pop()

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self._function(node)

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        self._function(node)

    def _patch_targets(self, node: ast.AST) -> set[str]:
        if not isinstance(node, ast.Call):
            return set()
        name = resolve(node.func, self.current.aliases)
        if name in {"patch", "unittest.mock.patch", "mock.patch", "mocker.patch"}:
            return set(string_args(node)[:1])
        if (
            name in {"patch.object", "unittest.mock.patch.object", "mock.patch.object"}
            and len(node.args) >= 2
        ):
            target, attr = node.args[:2]
            if isinstance(attr, ast.Constant) and isinstance(attr.value, str):
                return {f"{resolve(target, self.current.aliases)}.{attr.value}"}
        return set()

    def _opens_file(self, node: ast.Call) -> bool:
        return (
            resolve(node.func, self.current.aliases) in {"open", "builtins.open"}
            or opening_path(node, self.current.aliases) is not None
        )

    def _with(self, node: ast.With | ast.AsyncWith) -> None:
        old_mocks = self.current.mocks.copy()
        old_protected = self.protected_open.copy()
        for item in node.items:
            self.current.mocks.update(self._patch_targets(item.context_expr))
            expr = item.context_expr
            if isinstance(expr, ast.Call):
                name = resolve(expr.func, self.current.aliases)
                if self._opens_file(expr):
                    self.protected_open.add(id(expr))
                elif name in {"contextlib.closing", "closing"}:
                    self.protected_open.update(
                        (
                            id(n)
                            for n in ast.walk(expr)
                            if isinstance(n, ast.Call) and self._opens_file(n)
                        ),
                    )
            self.visit(item.context_expr)
        self._block(node.body)
        self.current.mocks = old_mocks
        self.protected_open = old_protected

    def visit_With(self, node: ast.With) -> None:
        self._with(node)

    def visit_AsyncWith(self, node: ast.AsyncWith) -> None:
        self._with(node)

    def _block(self, body: list[ast.stmt]) -> bool:
        """Analyze reachable statements. Return whether normal control may continue."""
        for statement in body:
            self.visit(statement)
            if isinstance(statement, (ast.Return, ast.Raise, ast.Break, ast.Continue)):
                return False
            if (isinstance(statement, ast.If)) and (isinstance(statement.test, ast.Constant)):
                branch = statement.body if statement.test.value else statement.orelse
                if branch and isinstance(branch[-1], (ast.Return, ast.Raise)):
                    return False
        return True

    def visit_If(self, node: ast.If) -> None:
        self.visit(node.test)
        if isinstance(node.test, ast.Constant):
            self._block(node.body if node.test.value else node.orelse)
            return
        before = self.current.mocks.copy()
        reachable: list[set[str]] = []
        for branch in (node.body, node.orelse):
            self.current.mocks = before.copy()
            if self._block(branch):
                reachable.append(self.current.mocks.copy())
        self.current.mocks = set[str].intersection(*reachable) if reachable else before

    def visit_IfExp(self, node: ast.IfExp) -> None:
        self.visit(node.test)
        before = self.current.mocks.copy()
        if isinstance(node.test, ast.Constant):
            self.visit(node.body if node.test.value else node.orelse)
            return
        self.visit(node.body)
        left = self.current.mocks.copy()
        self.current.mocks = before.copy()
        self.visit(node.orelse)
        self.current.mocks.intersection_update(left)

    def visit_BoolOp(self, node: ast.BoolOp) -> None:
        self.visit(node.values[0])
        before = self.current.mocks.copy()
        for value in node.values[1:]:
            self.visit(value)
        self.current.mocks.intersection_update(before)

    def visit_Try(self, node: ast.Try) -> None:
        before = self.current.mocks.copy()
        self._block(node.body)
        self._block(node.orelse)
        candidates = [self.current.mocks.copy(), before]
        for handler in node.handlers:
            self.current.mocks = before.copy()
            self._block(handler.body)
            candidates.append(self.current.mocks.copy())
        self.current.mocks = set[str].intersection(*candidates)
        self._block(node.finalbody)

    def visit_TryStar(self, node: ast.TryStar) -> None:
        before = self.current.mocks.copy()
        self.generic_visit(node)
        self.current.mocks.intersection_update(before)

    def _loop_body(self, node: ast.While | ast.For | ast.AsyncFor) -> None:
        before = self.current.mocks.copy()
        start = len(self.matches)
        self._block(node.body)
        # Reuse reachable unmocked waits so both rules agree on zero sleeps and dead code.
        if self.current.name and any(
            p.pattern_type in {"time_sleep", "async_sleep"}
            and p.location.function_name == self.current.name
            for p in self.matches[start:]
        ):
            self.add(
                node,
                "fixed_sleep_polling",
                C.TIMING_DEPENDENCY,
                S.MEDIUM,
                "Polling loop contains time-based waiting; completion budget is not established",
                0.8,
                "Wait for a condition with a monotonic deadline and retain timeout diagnostics",
            )
        self.current.mocks.intersection_update(before)
        self._block(node.orelse)

    def _clock_comparison(self, expr: ast.expr) -> bool:
        if isinstance(expr, ast.BoolOp):
            return any(self._clock_comparison(value) for value in expr.values)
        if not isinstance(expr, ast.Compare):
            return False
        for node in scope_nodes(expr):
            if isinstance(node, ast.Call):
                name = resolve(node.func, self.current.aliases)
                if name in {"time.time", "time.time_ns"} and not self._mock_applies(
                    node.func, name
                ):
                    return True
        return False

    def visit_While(self, node: ast.While) -> None:
        self.visit(node.test)
        if isinstance(node.test, ast.Constant) and not node.test.value:
            self._block(node.orelse)
            return
        if self.current.name and self._clock_comparison(node.test):
            self.add(
                node.test,
                "wall_clock_polling",
                C.TIMING_DEPENDENCY,
                S.MEDIUM,
                "The loop condition compares a wall clock that can jump during execution",
                0.8,
                "For elapsed time, compute and check the deadline with the same monotonic clock",
            )
        self._loop_body(node)

    def visit_AsyncFor(self, node: ast.AsyncFor) -> None:
        self.visit(node.iter)
        self._loop_body(node)

    def visit_Match(self, node: ast.Match) -> None:
        self.visit(node.subject)
        before = self.current.mocks.copy()
        candidates = [before]
        for case in node.cases:
            self.current.mocks = before.copy()
            if case.guard:
                self.visit(case.guard)
            self._block(case.body)
            candidates.append(self.current.mocks.copy())
        self.current.mocks = set[str].intersection(*candidates)

    def _mock_applies(self, function: ast.AST, origin: str) -> bool:
        if isinstance(function, ast.Name):
            if function.id in self.current.direct_imports:
                # Local imports may capture a patched value depending on control flow.
                # Until import timing is modeled, do not suppress a risk on this basis.
                return False
            if function.id in self.module_from_imports:
                return f"{self.module_name}.{function.id}" in self.current.mocks
        return origin in self.current.mocks

    def visit_Call(self, node: ast.Call) -> None:
        name = resolve(node.func, self.current.aliases)
        raw_name = dotted(node.func)
        if (
            raw_name in {"monkeypatch.setattr", "mocker.patch"}
            and raw_name.split(".")[0] in self.current.locals
        ):
            name = raw_name
        if self.current.name:
            if name in {"time.sleep", "asyncio.sleep"}:
                delay = argument(node, 0, "delay")
                yields_control = (
                    name == "asyncio.sleep" and isinstance(delay, ast.Constant) and delay.value == 0
                )
                if yields_control or self._mock_applies(node.func, name):
                    self.generic_visit(node)
                    return
                self.add(
                    node,
                    "async_sleep" if name == "asyncio.sleep" else "time_sleep",
                    C.ASYNC_RACE_CONDITION if name == "asyncio.sleep" else C.TIMING_DEPENDENCY,
                    S.MEDIUM,
                    f"{name}: inspect reliance on elapsed time",
                    0.9,
                    "Use explicit completion conditions; a delay alone does not prove flakiness",
                )
            elif name in {"asyncio.gather", "asyncio.create_task", "asyncio.Task"}:
                self.add(
                    node,
                    "concurrent_tasks",
                    C.ASYNC_RACE_CONDITION,
                    S.LOW,
                    "Concurrent scheduling; a race requires additional shared-state evidence",
                    0.55,
                    "Check shared state and await task completion",
                )
            elif name in NETWORK:
                mocked = self._mock_applies(node.func, name)
                self.add(
                    node,
                    "network_call",
                    C.NETWORK_DEPENDENCY,
                    S.LOW if mocked else S.HIGH,
                    f"{name}: " + ("matching mock found" if mocked else "external dependency"),
                    0.2 if mocked else 0.8,
                    "Use controlled responses for unit tests; isolate integration dependencies",
                    network_call=name,
                    is_mocked=mocked,
                )
            elif name in {
                "date.today",
                "datetime.date.today",
                "datetime.now",
                "datetime.utcnow",
                "datetime.datetime.now",
                "datetime.datetime.utcnow",
                "time.time",
            } and (not self._mock_applies(node.func, name)):
                self.add(
                    node,
                    "datetime_now",
                    C.DATE_TIME_DEPENDENCY,
                    S.MEDIUM,
                    f"{name}: wall-clock dependency",
                    0.9,
                    "Inject a clock or freeze time",
                )
            elif self._opens_file(node) and id(node) not in self.protected_open:
                self.add(
                    node,
                    "file_without_context",
                    C.RESOURCE_LEAK,
                    S.MEDIUM,
                    "File acquisition without a matching context manager",
                    0.85,
                    "Use with open(...) or contextlib.closing",
                )
            if isinstance(node.func, ast.Attribute):
                root = node.func.value
                if (
                    isinstance(root, ast.Name)
                    and root.id in self.module_names
                    and (root.id not in self.current.locals)
                    and (node.func.attr in MUTATORS)
                ):
                    self.add(
                        node,
                        "global_mutation",
                        C.GLOBAL_STATE,
                        S.HIGH,
                        f"Mutation of module object {root.id}",
                        0.95,
                        "Use a per-test fixture or restore state",
                        variable=root.id,
                    )
            if raw_name in {"monkeypatch.undo", "mocker.stopall"}:
                self.current.mocks.clear()
            if name in {"monkeypatch.setattr", "mocker.patch"}:
                if name == "mocker.patch":
                    self.current.mocks.update(string_args(node)[:1])
                elif (
                    node.args
                    and isinstance(node.args[0], ast.Constant)
                    and isinstance(node.args[0].value, str)
                ):
                    self.current.mocks.add(node.args[0].value)
                elif (
                    len(node.args) >= 2
                    and isinstance(node.args[1], ast.Constant)
                    and isinstance(node.args[1].value, str)
                ):
                    self.current.mocks.add(
                        f"{resolve(node.args[0], self.current.aliases)}.{node.args[1].value}",
                    )
        self.generic_visit(node)

    def _known_set(self, expr: ast.expr) -> bool:
        if isinstance(expr, ast.Name):
            for scope in reversed(self.scopes):
                if expr.id in scope.sets:
                    return True
                if expr.id in scope.locals:
                    return False
        return isinstance(expr, (ast.Set, ast.SetComp)) or (
            isinstance(expr, ast.Call)
            and resolve(expr.func, self.current.aliases)
            in {"set", "frozenset", "builtins.set", "builtins.frozenset"}
        )

    def _assignment(self, node: ast.Assign | ast.AnnAssign | ast.AugAssign) -> None:
        targets = node.targets if isinstance(node, ast.Assign) else [node.target]
        for target in targets:
            names = [n.id for n in ast.walk(target) if isinstance(n, ast.Name)]
            for name in names:
                if self.current.name and (
                    name in self.current.globals
                    or (
                        not isinstance(target, ast.Name)
                        and name in self.module_names
                        and (name not in self.current.locals)
                    )
                ):
                    self.add(
                        node,
                        "global_mutation",
                        C.GLOBAL_STATE,
                        S.HIGH,
                        f"Mutation of module variable {name}",
                        0.95,
                        "Isolate or restore shared state",
                        variable=name,
                    )
            if (
                isinstance(target, ast.Name)
                and node.value is not None
                and not isinstance(node, ast.AugAssign)
            ):
                if self._known_set(node.value):
                    self.current.sets.add(target.id)
                else:
                    self.current.sets.discard(target.id)
        self.generic_visit(node)

    def visit_Assign(self, node: ast.Assign) -> None:
        self._assignment(node)

    def visit_AnnAssign(self, node: ast.AnnAssign) -> None:
        self._assignment(node)

    def visit_AugAssign(self, node: ast.AugAssign) -> None:
        self._assignment(node)

    def visit_For(self, node: ast.For) -> None:
        if self.current.name and self._known_set(node.iter):
            self.add(
                node,
                "dict_iteration",
                C.NON_DETERMINISTIC_ORDER,
                S.LOW,
                "Iteration over a known set (legacy feature name); order dependency needs verification",
                0.65,
                "Sort only when order is part of the assertion",
            )
        self.visit(node.iter)
        self._loop_body(node)

    def _exact_float_comparison(self, node: ast.Compare) -> bool:
        left = node.left
        for op, right in zip(node.ops, node.comparators, strict=True):
            operands = (left, right)
            if (
                isinstance(op, (ast.Eq, ast.NotEq))
                and any(
                    isinstance(n, ast.Constant) and isinstance(n.value, float) for n in operands
                )
                and not any(
                    isinstance(n, ast.Call)
                    and resolve(n.func, self.current.aliases) == "pytest.approx"
                    for n in operands
                )
            ):
                return True
            left = right
        return False

    def visit_Compare(self, node: ast.Compare) -> None:
        if self.current.name and self._exact_float_comparison(node):
            self.add(
                node,
                "float_equality",
                C.FLOATING_POINT,
                S.LOW,
                "Exact float comparison: precision smell, not proof of intermittent failure",
                0.95,
                "Use pytest.approx or a justified exact comparison",
            )
        self.generic_visit(node)

    def visit_Assert(self, node: ast.Assert) -> None:
        insensitive = {
            fn.args[0]
            for fn in ast.walk(node.test)
            if isinstance(fn, ast.Call)
            and fn.args
            and resolve(fn.func, self.current.aliases) in {"len", "sorted", "set", "frozenset"}
        }
        for child in ast.walk(node.test):
            if (
                isinstance(child, ast.Call)
                and child not in insensitive
                and resolve(child.func, self.current.aliases) in {"list", "tuple"}
                and child.args
                and self._known_set(child.args[0])
            ):
                self.add(
                    child,
                    "set_in_assertion",
                    C.NON_DETERMINISTIC_ORDER,
                    S.MEDIUM,
                    "Unordered set converted to an ordered assertion value",
                    0.8,
                    "Compare sets or explicitly sort",
                )
        self.generic_visit(node)


class ASTAnalyzer:
    def __init__(self, max_file_size: int = 1000000, max_nodes: int = 50000) -> None:
        self.max_file_size = max_file_size
        self.max_nodes = max_nodes

    def analyze_source(self, source: str, file_path: str) -> SourceAnalysis:

        def failure(code: str, message: str, line: int | None = None) -> SourceAnalysis:
            return SourceAnalysis(
                file_path=file_path,
                diagnostics=(
                    AnalysisDiagnostic(code=code, message=message, file_path=file_path, line=line),
                ),
            )

        if len(source.encode("utf-8")) > self.max_file_size:
            return failure("file_too_large", "File exceeds the configured byte limit")
        try:
            tree = ast.parse(source, filename=file_path)
            if sum(1 for _ in ast.walk(tree)) > self.max_nodes:
                return failure("ast_too_large", "AST exceeds the configured node limit")
            visitor = FlakyPatternVisitor(tree, source, file_path)
            visitor.visit(tree)
            from flakydetector.analyzer.semantics import enrich_patterns

            visitor.matches = enrich_patterns(tree, source, file_path, visitor.matches)
            fixtures = FixtureParser().parse_tree(tree, file_path)
        except SyntaxError as exc:
            return failure("syntax_error", exc.msg, exc.lineno)
        except (RecursionError, ValueError) as exc:
            return failure("parse_error", str(exc))
        return SourceAnalysis(
            file_path=file_path,
            patterns=tuple(visitor.matches),
            fixtures=fixtures,
            tests=tuple(visitor.tests),
        )

    def analyze_file(self, file_path: Path) -> SourceAnalysis:
        try:
            with file_path.open("rb") as stream:
                raw = stream.read(self.max_file_size + 1)
            if len(raw) > self.max_file_size:
                raise ValueError("File exceeds the configured byte limit")
            return self.analyze_source(raw.decode("utf-8"), str(file_path))
        except (OSError, UnicodeError, ValueError) as exc:
            return SourceAnalysis(
                file_path=str(file_path),
                diagnostics=(
                    AnalysisDiagnostic(
                        code="read_error", message=str(exc), file_path=str(file_path)
                    ),
                ),
            )

    def analyze_directory(
        self, directory: Path, pattern: str | None = None, exclude: set[str] | None = None
    ) -> dict[str, SourceAnalysis]:
        """Use CLI discovery by default. An explicit glob replaces only the naming convention."""
        if not directory.is_dir():
            raise ValueError(f"Not a directory: {directory}")
        excluded = EXCLUDE if exclude is None else exclude
        return {
            str(p): self.analyze_file(p)
            for p in sorted(directory.glob(pattern if pattern is not None else "**/*.py"))
            if not p.is_symlink()
            and p.is_file()
            and (
                selected(p.relative_to(directory), excluded)
                if pattern is None
                else not any(x in excluded for x in p.relative_to(directory).parts)
            )
        }

    @staticmethod
    def pattern_stats(results: tuple[SourceAnalysis, ...]) -> dict[str, int]:
        return dict(Counter(p.pattern_type for result in results for p in result.patterns))
