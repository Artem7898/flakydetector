"""Versioned rule catalog. IDs are never recycled and severity is not probability."""

from __future__ import annotations

from dataclasses import dataclass

RULESET_VERSION = "3.3.0"
FINGERPRINT_VERSION = "2"


@dataclass(frozen=True, slots=True)
class Rule:
    id: str
    title: str
    version: str = "1.0.0"
    limitation: str = (
        "A static pattern does not establish runtime execution, intermittent failure or causation."
    )


RULES: dict[str, Rule] = {
    "network_call": Rule("FD-NET-001", "External network boundary", version="1.1.0"),
    "network_client_call": Rule(
        "FD-NET-002", "Client transport is not controlled by a supported boundary", version="1.3.0"
    ),
    "time_sleep": Rule("FD-TIME-001", "Fixed time delay", version="1.2.0"),
    "datetime_now": Rule("FD-TIME-002", "Wall-clock dependency", version="1.1.0"),
    "wall_clock_polling": Rule(
        "FD-TIME-003", "Polling uses a wall-clock deadline", version="1.1.0"
    ),
    "async_sleep": Rule("FD-ASYNC-001", "Time-based async waiting", version="1.2.0"),
    "concurrent_tasks": Rule("FD-ASYNC-002", "Concurrent scheduling (advisory)"),
    "orphan_task": Rule("FD-ASYNC-003", "Task completion is not guaranteed", version="1.2.0"),
    "global_mutation": Rule("FD-STATE-001", "Module-level state mutation"),
    "shared_fixture_state": Rule("FD-FIXTURE-001", "Shared mutable fixture state", version="1.1.0"),
    "shared_database": Rule(
        "FD-DB-001", "Shared database fixture without resolved reset", version="1.2.0"
    ),
    "fixed_cache_key": Rule("FD-CACHE-001", "Fixed cache key written by a test", version="1.2.0"),
    "file_without_context": Rule(
        "FD-FS-001", "File acquisition without a supported context", version="1.1.0"
    ),
    "fixed_file_path": Rule("FD-FS-002", "Literal shared write path", version="1.2.0"),
    "cwd_mutation": Rule(
        "FD-ENV-001", "Working directory mutation without resolved restore", version="1.2.0"
    ),
    "environment_mutation": Rule(
        "FD-ENV-002", "Environment mutation without resolved restore", version="1.1.0"
    ),
    "process_environment": Rule(
        "FD-ENV-003", "Process locale or timezone mutation", version="1.2.0"
    ),
    "dict_iteration": Rule(
        "FD-ORDER-001", "Known set iteration (legacy feature name)", version="1.1.0"
    ),
    "set_in_assertion": Rule(
        "FD-ORDER-002", "Ordered assertion from an unordered set", version="1.1.0"
    ),
    "random_assertion": Rule(
        "FD-RANDOM-001", "Assertion depends on an uncontrolled random draw", version="1.2.0"
    ),
    "float_equality": Rule(
        "FD-PRECISION-001",
        "Exact floating-point assertion",
        version="1.1.0",
        limitation="A brittle assertion can fail deterministically; this is not evidence of a flake.",
    ),
    "high_complexity": Rule(
        "FD-MAINT-001",
        "High branch complexity",
        limitation="Maintainability signal, not a measurement of runtime reliability.",
    ),
    "background_worker": Rule(
        "FD-CONCURRENCY-001", "Background worker without guaranteed join", version="1.1.0"
    ),
    "fixed_sleep_polling": Rule("FD-POLL-001", "Polling relies on fixed sleep", version="1.2.0"),
}
