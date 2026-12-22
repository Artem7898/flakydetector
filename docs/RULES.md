# Selective static semantics

Rule IDs are versioned in `reporting/catalog.py`; they are not reused as probabilities.
A result includes facts the implementation observed, limitations and suggested experiments.
The 42-dimensional ML input still exists, but semantic schema 3.0.0 rejects old models.
New rules do not automatically become extra ML dimensions.

The extended analyzer handles supported imported client objects, explicit controlled transports,
assigned task/worker handles, visible joins/awaits, selected environment/cwd restore patterns,
shared database writes, fixed cache keys and file paths, uncontrolled draws inside assertions
and fixed-sleep polling. It does not prove that all resources are isolated or all mocks execute.
Unknown control flow cannot safely suppress risk. `asyncio.sleep(0)` alone is not a timing-risk
classification; a generic concurrency advisory may remain even for an awaited task.

Supported negative controls include unreachable/conditional patches, proper TaskGroup/await,
controlled mock transports and tmp_path usage. Dynamic SDK clients, arbitrary helper chains,
all NumPy/Faker APIs, aliasing through unknown callables and exception-sensitive resource lifetime
are not comprehensively resolved. Exact float comparison remains a brittle-assertion signal;
it may fail deterministically. A naive timestamp or UUID is not automatically an intermittent bug.

Impact analysis returns reasoned affected edges and falls back to a wider/full scan for unknown
helpers/dynamic dependencies/deletions. It is not an authoritative test-selection oracle.
The included synthetic corpus exercises selected rules; it is not independently labeled research.

## Mock delegation

A plain `patch("time.sleep")` replaces the wait. Adding `wraps=time.sleep` turns
the mock into a spy that can still call the original. The same distinction
applies to direct HTTP calls, clocks and async waits. The analyzer checks
`patch` and `patch.object` at decorators and context managers.

A side effect runs before the configured return value. A literal return value,
including `None`, normally stops forwarding. An effect that calls the original
can still execute it. A `DEFAULT` result falls through to the next behavior.
Direct `Mock`, `MagicMock` and `AsyncMock` replacements follow the same checks
for forwarding. A call inside a lambda can still run when the lambda builds a
tuple or dictionary. Unknown callbacks retain the warning. Changes to a mock
after installation and indirect aliases need manual review.

## JavaScript and TypeScript

The [separate Node CLI](OPERATIONS.md) reports four additional IDs for direct
calls in supported test callbacks. They are `FD-JS-NET-001` for `fetch`,
`FD-JS-RANDOM-001` for `Math.random`, `FD-JS-TIME-001` for `Date.now` and
`FD-JS-TIME-002` for `setTimeout`. Their file locations affect identity.
The adapter accepts an inline callback before a timeout or after an options object.
It follows immediately invoked functions and direct calls to local function declarations
and `const` functions. A declaration on its own produces no finding. The adapter
does not predict when code passed to an external scheduler will run.

The following versioned catalog and regression measurements cover Python.

## Catalog

These are review prompts. Use the [corpus measurements](RULE_METRICS.md) to inspect
individual examples and gaps. The rule version tracks matching semantics.

### FD-NET-001

External network boundary (v1.1.0).

### FD-NET-002

Client transport is not controlled by a supported boundary (v1.3.0).

The analyzer checks the condition of `while` and the iterable of `for` and `async for`.
A constant short-circuit operand can rule out a call. A conditional `await`
does not establish completion on every path.

A direct constructor such as `httpx.Client().get(url)` and an assigned client
use the same transport check. This includes `await httpx.AsyncClient().get(url)`.
A recognized transport or an active replacement at the client or method lookup
can suppress the warning. Replacing `httpx.Client` leaves an earlier import or
instance intact. Replacing `httpx.Client.get` affects later method lookups,
including on an existing client. A bound method saved earlier keeps its original
behavior. A proxy or unverified route in `mounts` can bypass the default transport and
keeps the warning. Literal lists and tuples are matched before rebinding
client names, including swaps. The analyzer does not predict which URL
pattern will win or evaluate dynamic factories and starred unpacking.

### FD-TIME-001

Fixed time delay (v1.2.0).

### FD-TIME-002

Wall-clock dependency (v1.1.0).

### FD-TIME-003

Polling uses a wall-clock deadline (v1.1.0).

### FD-ASYNC-001

Time-based async waiting (v1.2.0).

### FD-ASYNC-002

Concurrent scheduling (advisory) (v1.0.0).

### FD-ASYNC-003

Task completion is not guaranteed (v1.2.0).

### FD-STATE-001

Module-level state mutation (v1.0.0).

### FD-FIXTURE-001

Shared mutable fixture state (v1.1.0).

### FD-DB-001

Shared database fixture without resolved reset (v1.2.0).

### FD-CACHE-001

Fixed cache key written by a test (v1.2.0).

### FD-FS-001

File acquisition without a supported context (v1.1.0).

### FD-FS-002

Literal shared write path (v1.2.0).

### FD-ENV-001

Working directory mutation without resolved restore (v1.2.0).

### FD-ENV-002

Environment mutation without resolved restore (v1.1.0).

### FD-ENV-003

Process locale or timezone mutation (v1.2.0).

### FD-ORDER-001

Known set iteration (legacy feature name) (v1.1.0).

### FD-ORDER-002

Ordered assertion from an unordered set (v1.1.0).

### FD-RANDOM-001

Assertion depends on an uncontrolled random draw (v1.2.0).

### FD-PRECISION-001

Exact floating-point assertion (v1.1.0).

### FD-MAINT-001

High branch complexity (v1.0.0).

### FD-CONCURRENCY-001

Background worker without guaranteed join (v1.1.0).

### FD-POLL-001

Polling relies on fixed sleep (v1.2.0).
