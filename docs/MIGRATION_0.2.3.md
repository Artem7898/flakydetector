# Upgrade to FlakyDetector 0.2.3

Version 0.2.3 includes the security hardening, updated dependencies and release checks introduced after 0.2.2. Upgrade the frontend and backend together. Keep a backup of the SQLite files and deployment configuration and test the upgrade on a separate copy.

| Component | Contract in 0.2.3 |
| --- | --- |
| Application, package metadata, health and OpenAPI | 0.2.3 |
| HTTP analysis and feature semantics | 3.0.0 |
| SARIF and finding fingerprints | SARIF 2.1.0 and fingerprint version 1 |
| Legacy SQLite trail and execution events | Legacy schema 3, event schema 1 and provenance version 4 |
| Build and runtime checks | Linux, Python 3.12 and 3.13, Node.js 22.12+ on the Node 22 line, and pytest 9.0.3+ for the recorder extra |

## Operator checklist

1. Install from the supplied lockfiles. Rebuild Docker deployments so the runtime receives the signed Debian updates. The runtime image uses its installed application environment and omits system pip.
2. Use distinct values for the operator token and scoped credentials. Request a new source view after a restart or credential rotation, then export with the same credential used to issue the grant.
3. Check permissions on existing SQLite files and backups. New databases are created with owner-only permissions.
4. Follow `next_cursor` for paged history. Each new event is limited to 256 KiB of stored JSON. Online history is limited to 4 MB and 10,000 events per page or replay.
5. For an offline LLM workflow, use HTTPS and explicit opt-in for remote endpoints. For the consumer GitHub Action, use the diagnostic artifact when a scan is incomplete.
6. Verify the application version on the dashboard and `/health`, then exercise an authorized analysis and evidence read against your deployment.

For deployments upgrading from a version earlier than 0.2.2, first review the previous migration and its model, rule and database notes. [Migration to 0.2.2](MIGRATION_0.2.2.md)

The security audit records the dependency refresh and outstanding upstream advisories. [Security audit](security_audit.md)
