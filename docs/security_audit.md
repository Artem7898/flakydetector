# Security audit and dependency refresh

**Audit date** — 9 December 2026.

This is a historical record. The versions, counts and matrix below refer to that audit.
The current [upgrade guide](MIGRATION_0.3.0.md) covers Vite 8. The current runtime
matrix uses Python 3.12 and 3.13 with pytest 9.0.3, 9.1.0 and 9.2.0 (six combinations).
See [delivery verification](DELIVERY.md) for the optional signed build rehearsal.

The audit covered the HTTP application and its authorization boundaries, source and event handling, offline integrations, Python and Node dependency locks, Git history, the release builder, GitHub Actions and the Docker configuration. Verification combined manual review, package registry advisories, static checks and regression tests.

## Application and supply-chain changes

| Area | Change | Operator impact |
| --- | --- | --- |
| Credentials and exports | Source grants bind to the exact bearer credential and subject. Startup rejects an operator token that duplicates a scoped token. | Use the same credential for source analysis and export. Reanalyze after rotation or restart. |
| Request admission | The application limits body-bearing requests to four in flight per process, applies a 30-second body deadline and enforces the byte limit. CORS validates preflight before API token checks. | Configure explicit browser origins and keep ingress rate, body and timeout limits. |
| Worker privacy | Workers use a bounded anonymous pipe for replies and omit full source snapshots when source views are disabled. Redaction also handles escaped quotes and incomplete private-key blocks. | Run shared instances with restricted mounts and egress. Continue treating exports and source-bearing logs as sensitive. |
| Event and review integrity | New events are limited to 256 KiB each. Pages are limited to 4 MB of stored JSON, with cursor-based continuation. HTTP lifecycle writers cannot self-attest independent reviews. New SQLite files are created with owner-only permissions. | Continue until `next_cursor` is empty. Review legacy oversized rows offline, check permissions on existing database files and use independently verified reviews for precision metrics. |
| Outbound LLM | Remote providers require HTTPS and explicit opt-in. The client rejects embedded credentials and redirects and ignores environment proxies for loopback endpoints. | Update any remote HTTP endpoint to HTTPS. |
| Release ZIP and Code Scanning | The release builder inventories Git-tracked files or the extracted release manifest. The Action keeps incomplete SARIF as a diagnostic artifact and uploads only completed analysis to Code Scanning. | Add intended release files to Git. Use the archived diagnostic report to investigate incomplete analysis. |
| Build inputs | The project workflow and composite Action use fixed commit SHAs. Docker base images use fixed OCI index digests. The runtime applies current Debian updates from signed APT repositories over HTTPS and removes the unused system pip installation. | Refresh pins during maintenance. Use `docker compose build --no-cache` to fetch current OS updates before rebuilding. |

## Dependency results

| Source | Before | After |
| --- | --- | --- |
| npm registry audit of `dashboard_frontend/package-lock.json` | 11 affected packages, including 8 high-severity results | 0 reported vulnerabilities |
| PyPI per-version advisories for `uv.lock`, including optional dependencies and environment markers | 15 affected packages across 148 locked name/version pairs | 1 affected package across 151 locked name/version pairs |

Key resolved versions include Axios **1.22.0**, Vite **7.3.8**, esbuild **0.28.2**, FastAPI **0.166.0**, Starlette **1.10.0**, aiohttp **3.14.5**, certifi **2026.11.20**, protobuf **7.36.2** and urllib3 **2.8.0**. The Read the Docs requirements export carries the updated hashes. On the supported Node 22 line, use **22.12 or later** for Vite 7.

At the time, the separate runtime matrix tested pytest **9.0.3** and **9.1.0**. PyPI listed the two older test pins as affected, with 9.0.3 as the first fixed version. [pytest advisory](https://github.com/advisories/GHSA-6w46-j5rx-g56g)

The remaining Python advisories concern the optional **ChromaDB 1.5.9** dependency. PyPI did not list fixed versions at audit time. The advisories concern Chroma server interfaces. FlakyDetector's offline RAG adapter uses a local persistent client, and the shared RAG HTTP route is disabled. Omit the `rag` extra if unused, and keep Chroma server endpoints out of shared deployments until a patched version is available. [CVE-2026-45829](https://github.com/advisories/GHSA-f4j7-r4q5-qw2c) · [CVE-2026-45830](https://github.com/advisories/GHSA-2wm9-hf6c-p5cr) · [CVE-2026-45831](https://github.com/advisories/GHSA-xph7-9rjv-w5fr) · [CVE-2026-45833](https://github.com/advisories/GHSA-36p7-vc44-83pf)

## Verification and remaining work

- Trivy 0.77.0 compared the Linux/amd64 runtime base before and after the Debian upgrade on the same advisory database. The patch removed all 58 findings with a published fixed package version, including seven high-severity findings. The updated base still reported 187 package/advisory matches, including 47 high and zero critical, with no published fixed versions in that scan.
- The final Linux/amd64 runtime build reproduced those OS results. Trivy reported zero findings across the 19 Python packages it detected in the runtime after unused system pip was removed.
- Review the matching GitHub Actions run for the two Python artifact jobs, installed wheel and Docker checks, and the four pytest runtime combinations.
- Keep private credential handling separate from public incident notes. Treat any historical credential finding as requiring rotation at the provider. Follow the project's private reporting channel. [Security policy](https://github.com/Artem7898/flakydetector/blob/main/SECURITY.md)
- Use operator-controlled retention for SQLite and governance audit records. The event page budget applies to execution events. Size limits and child process isolation still rely on ingress and infrastructure controls for shared workloads.
- Advisory databases only cover published findings at scan time. Repeat advisory checks after lock updates and image scans after refreshing base digests. The audit did not include live external-provider tests or a hosted penetration test.

The following commands reproduce the lock and frontend checks from the repository root.

```bash
uv sync --locked --extra api --extra dev --extra ml --extra github --extra docs
uv run --frozen --with pytest-rerunfailures==16.7 pytest -q --cov=flakydetector
uv run --frozen python -m sphinx -n -W --keep-going -b html docs docs/_build/html
(cd dashboard_frontend && npm ci --ignore-scripts && npm audit && REQUIRE_RENDER_TESTS=1 npm test && npm run build)
```

For Python advisories, use `uv audit` with OSV access, or query the PyPI release JSON for every locked package/version and deduplicate advisory aliases. Audit optional extras even when they are outside a default deployment.
