# FlakyDetector documentation

**{{ release }}** · Linux · Python 3.12 and 3.13

[Watch the dashboard guide](GUIDE.md) or [start with the command line](MIGRATION_0.3.0.md).
Choose **Русский** above to read the same page in Russian. Search uses the selected language.

## Where to start

| If you want to… | Open |
| --- | --- |
| Review a Python test without executing it | [Hands-on guide](GUIDE.md) and [rule catalog](RULES.md) |
| Understand a failure that passed on retry | [Monitors](MONITORS.md) and [CI history](CI_HISTORY.md) |
| Prioritize costly retries or manage exceptions | [Operations](OPERATIONS.md) and [quarantine](QUARANTINE.md) |
| Check what is available today | [Current review](REVIEW.md) and [capability matrix](CAPABILITY_MATRIX.md) |

A static finding points to code worth reviewing. The recorder captures observed
outcomes. An explanation for a failure needs separate verification. Check the
[migration guide](MIGRATION_0.3.0.md) before reusing a database or a model.

```{toctree}
:maxdepth: 1
:caption: Using FlakyDetector

GUIDE
MIGRATION_0.3.0
RULES
MONITORS
CI_HISTORY
OPERATIONS
QUARANTINE
SARIF_ACTION
api_reference
```

```{toctree}
:maxdepth: 1
:caption: Design and evidence

REVIEW
CAPABILITY_MATRIX
LIMITATIONS
architecture
architecture_summary
RULE_METRICS
BENCHMARK
EVALUATION
```

```{toctree}
:maxdepth: 1
:caption: Maintainers

readthedocs
DELIVERY
security_audit
```

```{toctree}
:maxdepth: 1
:caption: Previous versions and archived reports

AUDIT
MIGRATION_0.2.3
MIGRATION_0.2.2
MIGRATION_0.2.1
IMPLEMENTATION_STATUS
REMEDIATION
research_paper.EN
history/0.2.0/README
```
