"""Selected intraprocedural rules. Unknown dynamic semantics are not causal evidence."""

from __future__ import annotations

import ast
from dataclasses import dataclass, field

from pydantic import JsonValue

from flakydetector.analyzer.fixture_parser import SHARED_SCOPES
from flakydetector.analyzer.syntax import (
    Function,
    argument,
    character_column,
    dotted,
    imports,
    opening_path,
    resolve,
    scope_nodes,
)
from flakydetector.models.domain import ASTPattern, CodeLocation
from flakydetector.models.domain import FlakyCategory as C
from flakydetector.models.domain import FlakySeverity as S

CLIENTS = {
    "httpx.Client",
    "httpx.AsyncClient",
    "requests.Session",
    "requests.sessions.Session",
    "aiohttp.ClientSession",
}
CONTROLLED_TRANSPORTS = {"httpx.MockTransport", "httpx.ASGITransport", "httpx.WSGITransport"}
HTTP_METHODS = {"get", "post", "put", "delete", "patch", "head", "options", "request"}
CLIENT_LOOKUPS = CLIENTS | {f"{client}.{method}" for client in CLIENTS for method in HTTP_METHODS}
CLIENT_BINDINGS = CLIENT_LOOKUPS | CONTROLLED_TRANSPORTS
CACHE_CLIENTS = {"redis.Redis", "redis.StrictRedis", "pymemcache.client.base.Client"}
DB_CLIENTS = {"sqlalchemy.orm.Session", "sqlalchemy.orm.sessionmaker", "sqlite3.connect"}
TASK_FACTORIES = {"asyncio.create_task", "asyncio.ensure_future", "asyncio.Task"}
RANDOM_CALLS = {
    "random.random",
    "random.randint",
    "random.choice",
    "random.randrange",
    "numpy.random.rand",
    "numpy.random.randn",
    "numpy.random.randint",
}


def controlled_transport(
    client: ast.Call, aliases: dict[str, str], bindings: dict[str, str]
) -> bool:
    """A controlled default transport can be overridden for individual URL patterns."""

    def controlled(value: ast.expr) -> bool:
        if isinstance(value, ast.Call):
            return resolve(value.func, {**aliases, **bindings}) in CONTROLLED_TRANSPORTS
        return isinstance(value, ast.Name) and bindings.get(value.id) in CONTROLLED_TRANSPORTS

    default = False
    for option in client.keywords:
        value = option.value
        if option.arg == "transport":
            default = controlled(value)
        elif option.arg is None:
            return False
        elif isinstance(value, ast.Constant) and value.value is None:
            continue
        elif option.arg == "proxy":
            return False
        elif option.arg == "mounts":
            if not isinstance(value, ast.Dict) or None in value.keys:
                return False
            for route in value.values:
                # A None route falls back to the default transport.
                if isinstance(route, ast.Constant) and route.value is None:
                    continue
                if not controlled(route):
                    return False
    return default


@dataclass
class State:
    types: dict[str, str] = field(default_factory=lambda: dict[str, str]())
    controlled: set[str] = field(default_factory=lambda: set[str]())
    pending: dict[str, tuple[ast.AST, str]] = field(
        default_factory=lambda: dict[str, tuple[ast.AST, str]]()
    )
    random_values: set[str] = field(default_factory=lambda: set[str]())
    seeded: set[str] = field(default_factory=lambda: set[str]())

    def copy(self) -> State:
        return State(
            self.types.copy(),
            self.controlled.copy(),
            self.pending.copy(),
            self.random_values.copy(),
            self.seeded.copy(),
        )

    def merge(self, other: State) -> State:
        return State(
            {k: v for k, v in self.types.items() if other.types.get(k) == v},
            self.controlled & other.controlled,
            {**self.pending, **other.pending},
            self.random_values | other.random_values,
            self.seeded & other.seeded,
        )


def environment_key(expr: ast.expr, aliases: dict[str, str]) -> str | None:
    if (
        isinstance(expr, ast.Subscript)
        and resolve(expr.value, aliases) == "os.environ"
        and isinstance(expr.slice, ast.Constant)
        and isinstance(expr.slice.value, str)
    ):
        return "env:" + expr.slice.value
    return None


def restored_settings(function: Function, aliases: dict[str, str]) -> dict[ast.AST, set[str]]:
    """Match a literal snapshot and direct restore, never the whole environment."""
    restored_by_node: dict[ast.AST, set[str]] = {}
    saved: dict[str, str] = {}
    for statement in function.body:
        # A new binding anywhere in the block invalidates our proof of restoration.
        for child in scope_nodes(statement):
            if isinstance(child, ast.Name) and isinstance(child.ctx, (ast.Store, ast.Del)):
                saved.pop(child.id, None)
        if isinstance(statement, ast.Assign) and len(statement.targets) == 1:
            target = statement.targets[0]
            value = statement.value
            if isinstance(target, ast.Name):
                if isinstance(value, ast.Call) and resolve(value.func, aliases) == "os.getcwd":
                    saved[target.id] = "cwd"
                elif key := environment_key(value, aliases):
                    saved[target.id] = key
        if not isinstance(statement, ast.Try) or not saved:
            continue
        restored: set[str] = set()
        for cleanup in statement.finalbody:
            if isinstance(cleanup, ast.Expr) and isinstance(cleanup.value, ast.Call):
                call = cleanup.value
                if (
                    resolve(call.func, aliases) == "os.chdir"
                    and call.args
                    and isinstance(call.args[0], ast.Name)
                    and saved.get(call.args[0].id) == "cwd"
                ):
                    restored.add("cwd")
                    restored_by_node[call] = {"cwd"}
                    continue
            if (
                isinstance(cleanup, ast.Assign)
                and isinstance(cleanup.value, ast.Name)
                and len(cleanup.targets) == 1
            ):
                key = environment_key(cleanup.targets[0], aliases)
                if key and saved.get(cleanup.value.id) == key:
                    restored.add(key)
                    restored_by_node[cleanup] = {key}
                    continue
            # Later cleanup may be unreachable or conditional.
            break
        if restored:
            for protected in [*statement.body, *statement.handlers, *statement.orelse]:
                for child in ast.walk(protected):
                    restored_by_node.setdefault(child, set()).update(restored)
    return restored_by_node


def enrich_patterns(
    tree: ast.Module,
    source: str,
    path: str,
    patterns: list[ASTPattern],
    client_patches: dict[ast.Attribute, set[str]] | None = None,
) -> list[ASTPattern]:
    result = list(patterns)
    module_aliases = imports(tree)
    for statement in tree.body:
        if isinstance(statement, ast.Assign):
            client_alias = resolve(statement.value, module_aliases)
            if client_alias in CLIENTS:
                for target in statement.targets:
                    if isinstance(target, ast.Name):
                        module_aliases[target.id] = client_alias

    def patched(lookup: ast.expr, target: str) -> bool:
        # A name imported or captured earlier does not re-read the patched attribute.
        return (
            isinstance(lookup, ast.Attribute)
            and client_patches is not None
            and target in client_patches.get(lookup, ())
        )

    lines = source.splitlines()

    def analyze(function: Function, qualified: str, class_name: str | None) -> None:
        aliases = {**module_aliases, **imports(function)}
        args = {
            a.arg
            for a in (*function.args.posonlyargs, *function.args.args, *function.args.kwonlyargs)
        }
        for a in args:
            if a in aliases:
                aliases[a] = ""
        nodes = tuple(scope_nodes(function))
        restored_by_node = restored_settings(function, aliases)
        shared_scope = False
        for dec in function.decorator_list:
            if isinstance(dec, ast.Call) and resolve(dec.func, aliases) in {
                "pytest.fixture",
                "pytest_asyncio.fixture",
            }:
                shared_scope = any(
                    (
                        k.arg == "scope"
                        and isinstance(k.value, ast.Constant)
                        and (k.value.value in SHARED_SCOPES)
                        for k in dec.keywords
                    ),
                )

        def add(
            node: ast.AST,
            kind: str,
            category: C,
            severity: S,
            description: str,
            fix: str,
            **meta: JsonValue,
        ) -> None:
            if not isinstance(node, (ast.expr, ast.stmt)):
                return
            line, end = (node.lineno, node.end_lineno or node.lineno)
            result.append(
                ASTPattern(
                    pattern_type=kind,
                    category=category,
                    severity=severity,
                    description=description,
                    confidence=0.8,
                    fix_suggestion=fix,
                    code_snippet="\n".join(lines[line - 1 : end]),
                    location=CodeLocation(
                        file_path=path,
                        line_start=line,
                        line_end=end,
                        column_start=character_column(
                            lines, line, getattr(node, "col_offset", None)
                        ),
                        column_end=character_column(
                            lines, end, getattr(node, "end_col_offset", None)
                        ),
                        function_name=qualified,
                        class_name=class_name,
                    ),
                    metadata=meta,
                ),
            )

        def call_type(call: ast.Call, state: State) -> str:
            name = resolve(call.func, {**aliases, **state.types})
            return name

        def binding(value: ast.expr, state: State) -> tuple[str, bool]:
            """Resolve the RHS before replacing any of its targets."""
            if isinstance(value, ast.Name):
                imported = aliases.get(value.id, "")
                kind = state.types.get(value.id, imported if imported in CLIENTS else "")
                return kind, value.id in state.controlled
            if isinstance(value, ast.Attribute):
                target = resolve(value, {**aliases, **state.types})
                if target in CLIENT_LOOKUPS:
                    owner = dotted(value).split(".")[0]
                    return target, owner in state.controlled or patched(value, target)
            if not isinstance(value, ast.Call):
                return "", False
            constructor = call_type(value, state)
            if constructor not in CLIENTS:
                return constructor, False
            if patched(value.func, constructor) or (
                isinstance(value.func, ast.Name) and value.func.id in state.controlled
            ):
                return constructor, True
            return constructor, controlled_transport(value, aliases, state.types)

        def bind(name: str, rhs: tuple[str, bool], state: State) -> None:
            kind, controlled = rhs
            state.types.pop(name, None)
            state.controlled.discard(name)
            state.random_values.discard(name)
            if kind:
                state.types[name] = kind
            if controlled:
                state.controlled.add(name)

        def bind_unpacked_clients(
            target: ast.List | ast.Tuple, value: ast.expr, state: State
        ) -> None:
            if (
                not isinstance(value, (ast.Tuple, ast.List))
                or len(target.elts) != len(value.elts)
                or any(isinstance(item, ast.Starred) for item in (*target.elts, *value.elts))
            ):
                return
            # Capture the entire RHS before rebinding either side of a swap.
            bindings = [binding(item, state) for item in value.elts]
            for name, rhs in zip(target.elts, bindings, strict=True):
                if isinstance(name, ast.Name) and (
                    rhs[0] in CLIENT_BINDINGS or state.types.get(name.id) in CLIENT_BINDINGS
                ):
                    bind(name.id, rhs, state)

        def uncontrolled_draw(expr: ast.expr, state: State) -> bool:
            for node in ast.walk(expr):
                if isinstance(node, ast.Name) and node.id in state.random_values:
                    return True
                if isinstance(node, ast.Call):
                    name = call_type(node, state)
                    if name in RANDOM_CALLS and name.rpartition(".")[0] not in state.seeded:
                        return True
            return False

        def inspect(expr: ast.AST, state: State) -> State:
            if isinstance(expr, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
                return state
            if isinstance(expr, ast.IfExp):
                state = inspect(expr.test, state)
                if isinstance(expr.test, ast.Constant):
                    return inspect(expr.body if expr.test.value else expr.orelse, state)
                return inspect(expr.body, state.copy()).merge(inspect(expr.orelse, state))
            if isinstance(expr, ast.BoolOp):
                # Short-circuiting may skip a later await, join or seed.
                skipped: State | None = None
                for value in expr.values:
                    state = inspect(value, state)
                    if isinstance(value, ast.Constant):
                        if bool(value.value) == isinstance(expr.op, ast.Or):
                            break
                    elif value is not expr.values[-1]:
                        skipped = state.copy() if skipped is None else skipped.merge(state)
                return state if skipped is None else skipped.merge(state)
            if isinstance(expr, ast.Call):
                name = call_type(expr, state)
                raw = dotted(expr.func)
                root_name = raw.split(".")[0]
                owner, _, method = name.rpartition(".")
                client, operation = owner, method
                controlled = root_name in state.controlled
                # A constructor used directly as the receiver has no dotted name.
                # Resolve its transport just as for a client assigned to a name.
                if (
                    isinstance(expr.func, ast.Attribute)
                    and expr.func.attr in HTTP_METHODS
                    and isinstance(expr.func.value, ast.Call)
                ):
                    client, controlled = binding(expr.func.value, state)
                    operation = expr.func.attr
                network_call = f"{client}.{operation}"
                if (
                    client in CLIENTS
                    and operation in HTTP_METHODS
                    and not controlled
                    and not patched(expr.func, network_call)
                ):
                    kw = next((k.value for k in expr.keywords if k.arg == "timeout"), None)
                    metadata: dict[str, JsonValue] = {
                        "network_call": network_call,
                        "is_mocked": False,
                    }
                    if (
                        isinstance(kw, ast.Constant)
                        and isinstance(kw.value, (int, float))
                        and (not isinstance(kw.value, bool))
                    ):
                        metadata["timeout_seconds"] = float(kw.value)
                    add(
                        expr,
                        "network_client_call",
                        C.NETWORK_DEPENDENCY,
                        S.HIGH,
                        f"{network_call}: no supported deterministic transport was resolved",
                        "Use a controlled transport; verify the network boundary in an isolated experiment",
                        **metadata,
                    )
                if name in {"random.seed", "numpy.random.seed"}:
                    seed = argument(expr, 0, "a" if owner == "random" else "seed")
                    if isinstance(seed, ast.Constant) and seed.value is not None:
                        state.seeded.add(owner)
                    else:
                        state.seeded.discard(owner)
                if name == "os.chdir" and "cwd" not in restored_by_node.get(expr, set()):
                    add(
                        expr,
                        "cwd_mutation",
                        C.GLOBAL_STATE,
                        S.MEDIUM,
                        "Process working directory changed without a supported restore",
                        "Use monkeypatch.chdir or save cwd and restore it in finally",
                    )
                locale_value = argument(expr, 1, "locale") if name == "locale.setlocale" else None
                if name == "time.tzset" or (
                    locale_value is not None
                    and not (isinstance(locale_value, ast.Constant) and locale_value.value is None)
                ):
                    add(
                        expr,
                        "process_environment",
                        C.GLOBAL_STATE,
                        S.MEDIUM,
                        "Process locale/timezone mutation; restoration needs review",
                        "Restore process settings in a finally block; prefer process isolation",
                    )
                if (
                    owner in CACHE_CLIENTS
                    and method in {"set", "add", "incr", "hset"}
                    and isinstance(
                        argument(expr, 0, "key" if owner.startswith("pymemcache.") else "name"),
                        ast.Constant,
                    )
                ):
                    add(
                        expr,
                        "fixed_cache_key",
                        C.GLOBAL_STATE,
                        S.MEDIUM,
                        "Cache write uses a fixed key; cross-test isolation is not established",
                        "Use a per-test namespace and cleanup; validate isolated backend configuration",
                    )
                if (
                    owner in DB_CLIENTS
                    and method in {"execute", "commit", "add", "flush"}
                    and shared_scope
                ):
                    query = argument(expr, 0, "sql")
                    read_only = (
                        owner == "sqlite3.connect"
                        and method == "execute"
                        and isinstance(query, ast.Constant)
                        and isinstance(query.value, str)
                        and query.value.lstrip().upper().split(maxsplit=1)[:1] == ["SELECT"]
                    )
                    rollback = any(
                        (
                            isinstance(n, ast.Try)
                            and any(
                                (id(child) == id(expr) for st in n.body for child in ast.walk(st))
                            )
                            and any(
                                (
                                    isinstance(st, ast.Expr)
                                    and isinstance(st.value, ast.Call)
                                    and (dotted(st.value.func) == root_name + ".rollback")
                                    for st in n.finalbody
                                ),
                            )
                            for n in nodes
                        ),
                    )
                    if not rollback and not read_only:
                        add(
                            expr,
                            "shared_database",
                            C.GLOBAL_STATE,
                            S.MEDIUM,
                            "Shared-scope database operation may write without a visible rollback",
                            "Use an isolated transaction/DB and demonstrate reset across tests",
                        )
                path_call = opening_path(expr, aliases)
                if name in {"open", "builtins.open"} or path_call is not None:
                    mode = argument(expr, 0 if path_call else 1, "mode")
                    parts = path_call.args if path_call else [argument(expr, 0, "file")]
                    if (
                        parts
                        and all(
                            isinstance(p, ast.Constant) and isinstance(p.value, str) for p in parts
                        )
                        and isinstance(mode, ast.Constant)
                        and isinstance(mode.value, str)
                        and any(c in mode.value for c in "wax+")
                    ):
                        add(
                            expr,
                            "fixed_file_path",
                            C.FILE_SYSTEM,
                            S.MEDIUM,
                            "Write uses a literal filesystem path; closing is not path isolation",
                            "Use tmp_path or a unique per-test directory",
                        )
                if method == "start" and owner in {"threading.Thread", "multiprocessing.Process"}:
                    state.pending[root_name] = (expr, "background_worker")
                # join(timeout=...) does not establish termination.
                if (method == "join") and (not expr.args and (not expr.keywords)):
                    state.pending.pop(root_name, None)
            if isinstance(expr, ast.Await):
                if isinstance(expr.value, ast.Name):
                    state.pending.pop(expr.value.id, None)
                elif (
                    isinstance(expr.value, ast.Call)
                    and call_type(expr.value, state) == "asyncio.gather"
                ):
                    for arg in expr.value.args:
                        if isinstance(arg, ast.Name):
                            state.pending.pop(arg.id, None)
            for child in ast.iter_child_nodes(expr):
                state = inspect(child, state)
            return state

        def block(body: list[ast.stmt], state: State) -> State:
            for st in body:
                if isinstance(st, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                    continue
                if isinstance(st, ast.If):
                    state = inspect(st.test, state)
                    if isinstance(st.test, ast.Constant):
                        state = block(st.body if st.test.value else st.orelse, state)
                    else:
                        state = block(st.body, state.copy()).merge(block(st.orelse, state.copy()))
                    continue
                if isinstance(st, (ast.For, ast.AsyncFor, ast.While)):
                    state = inspect(st.test if isinstance(st, ast.While) else st.iter, state)
                    if (
                        isinstance(st, ast.While)
                        and isinstance(st.test, ast.Constant)
                        and not st.test.value
                    ):
                        state = block(st.orelse, state)
                        continue
                    state = state.merge(block(st.body, state.copy()))
                    state = block(st.orelse, state)
                    continue
                if isinstance(st, ast.Try):
                    # Success and exceptional paths conservatively join before finally.
                    success = block(st.body, state.copy())
                    success = block(st.orelse, success)
                    joined = success.merge(state)
                    for h in st.handlers:
                        joined = joined.merge(block(h.body, state.copy()))
                    state = block(st.finalbody, joined)
                    continue
                if isinstance(st, (ast.With, ast.AsyncWith)):
                    for item in st.items:
                        state = inspect(item.context_expr, state)
                        if isinstance(item.optional_vars, ast.Name):
                            bind(item.optional_vars.id, binding(item.context_expr, state), state)
                    state = block(st.body, state)
                    continue
                if isinstance(st, (ast.Assign, ast.AnnAssign)):
                    value = st.value
                    targets = st.targets if isinstance(st, ast.Assign) else [st.target]
                    if value is not None:
                        state = inspect(value, state)
                        rhs = binding(value, state)
                        random_value = uncontrolled_draw(value, state)
                        for t in targets:
                            if isinstance(t, ast.Name):
                                bind(t.id, rhs, state)
                                if random_value:
                                    state.random_values.add(t.id)
                                if isinstance(value, ast.Call) and rhs[0] in TASK_FACTORIES:
                                    state.pending[t.id] = (value, "orphan_task")
                            elif isinstance(t, (ast.List, ast.Tuple)):
                                bind_unpacked_clients(t, value, state)
                            elif (
                                isinstance(t, ast.Subscript)
                                and resolve(t.value, aliases) == "os.environ"
                                and (
                                    environment_key(t, aliases)
                                    not in restored_by_node.get(st, set())
                                )
                            ):
                                add(
                                    st,
                                    "environment_mutation",
                                    C.GLOBAL_STATE,
                                    S.MEDIUM,
                                    "Environment mapping is changed without a supported restore",
                                    "Use monkeypatch.setenv/delenv or a scoped restore",
                                )
                    continue
                if (
                    isinstance(st, ast.Expr)
                    and isinstance(st.value, ast.Call)
                    and call_type(st.value, state) in TASK_FACTORIES
                ):
                    add(
                        st.value,
                        "orphan_task",
                        C.CONCURRENT_ACCESS,
                        S.MEDIUM,
                        "The scheduled task handle is discarded",
                        "Keep a handle and await the task, or schedule it inside a TaskGroup",
                    )
                if isinstance(st, ast.Assert) and uncontrolled_draw(st.test, state):
                    add(
                        st,
                        "random_assertion",
                        C.NON_DETERMINISTIC_ORDER,
                        S.MEDIUM,
                        "Assertion depends on an uncontrolled random draw",
                        "Inject a deterministic generator/seed; preserve the seed as provenance",
                    )
                state = inspect(st, state)
                if isinstance(st, (ast.Return, ast.Raise, ast.Break, ast.Continue)):
                    break
            return state

        state = block(function.body, State())
        for _, (node, kind) in sorted(state.pending.items()):
            add(
                node,
                kind,
                C.CONCURRENT_ACCESS,
                S.MEDIUM,
                "No guaranteed completion/cleanup of this background handle was resolved",
                "Await/join completion on every exit path; cancel then await tasks during cleanup",
            )

    def walk(body: list[ast.stmt], parents: str = "", cls: str | None = None) -> None:
        for st in body:
            if isinstance(st, (ast.FunctionDef, ast.AsyncFunctionDef)):
                name = f"{parents}.{st.name}" if parents else st.name
                analyze(st, name, cls)
                walk(st.body, name, cls)
            elif isinstance(st, ast.ClassDef):
                walk(st.body, parents, f"{cls}.{st.name}" if cls else st.name)

    walk(tree.body)
    unique: dict[tuple[str, int, int, str, str | None], ASTPattern] = {}
    for pattern in result:
        unique[
            pattern.pattern_type,
            pattern.location.line_start,
            pattern.location.column_start or 0,
            pattern.location.file_path,
            pattern.location.function_name,
        ] = pattern
    return list(unique.values())
