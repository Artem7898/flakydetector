"""Exercise a running local workspace in a real browser; no mocked API or screenshots.

Install Playwright and its Chromium browser in a separate tooling environment.
The application must already be running, with optional ML disabled. A token may be supplied through FLAKY_SMOKE_TOKEN.
This is a functional smoke test, not an accessibility/performance certification.
"""

from __future__ import annotations

import argparse
import json
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import urlparse
from uuid import uuid4

if TYPE_CHECKING:
    from playwright.sync_api import Dialog, FilePayload, Page


def demo_events() -> bytes:
    """Two synthetic attempts, one failed then one passed, in the same invocation."""
    rows: list[str] = []
    for attempt in (1, 2):
        for position, phase in enumerate(("setup", "call", "teardown")):
            failed = attempt == 1 and phase == "call"
            sequence = (attempt - 1) * 3 + position
            start = datetime(2026, 1, 1, tzinfo=UTC) + timedelta(seconds=sequence)
            event = {
                "event_id": f"browser-demo:{sequence}",
                "workspace": "local",
                "repo": "demo/dashboard",
                "run_id": "browser-demo",
                "invocation_id": "demo-invocation",
                "nodeid": "test_demo.py::test_wait",
                "attempt": attempt,
                "phase": phase,
                "sequence": sequence,
                "outcome": "failed" if failed else "passed",
                "failure_kind": "assertion" if failed else "unknown",
                "started_at": start.isoformat(),
                "ended_at": (start + timedelta(milliseconds=100)).isoformat(),
                "duration": 0.1,
                "provenance": {
                    "source_hash": "a" * 64,
                    "environment_hash": "b" * 64,
                    "revision": "c" * 40,
                    "dirty": False,
                    "recorded_context_complete": True,
                    "components": dict.fromkeys(
                        (
                            "python",
                            "dependencies",
                            "config",
                            "collection",
                            "external_state",
                            "seed",
                            "image",
                        ),
                        "demo",
                    ),
                },
            }
            rows.append(json.dumps(event))
    return "\n".join(rows).encode()


def check_runtime_language(page: Page) -> None:
    from playwright.sync_api import expect

    selected = page.locator(".monitor-row.detected").first
    selected.click()
    page.get_by_role("combobox", name="Language").select_option("ru")
    expect(selected).to_contain_text("Успех после повтора")
    expect(selected).to_contain_text("Обнаружено")
    card = page.locator(".observed-panel article.finding")
    expect(card.locator("h3")).to_have_text("Наблюдалась нестабильность · Высокая уверенность")
    expect(page.locator(".timeline .attempt strong").first).to_contain_text("Сбой")
    expect(page.locator(".runtime-metrics dd").first).to_have_text("100,0%")
    card.get_by_text("Исходные коды API", exact=True).click()
    expect(card.locator("code")).to_have_text(
        ["pass_on_retry", "detected", "observed_flaky_behavior", "high"]
    )
    page.get_by_role("combobox", name="Язык").select_option("en")
    expect(selected).to_have_attribute("aria-pressed", "true")
    expect(card.locator("h3")).to_have_text("Observed instability · High confidence")


def quarantine_demo(page: Page) -> str:
    """Exercise the actual form on two different test identities with isolated event IDs."""
    from playwright.sync_api import expect

    repo = f"demo/quarantine-{uuid4().hex[:12]}"
    events: list[str] = []
    for label in ("A", "B"):
        for raw in demo_events().splitlines():
            row = json.loads(raw)
            row.update(
                repo=repo,
                invocation_id=f"invocation-{label}",
                event_id=f"{repo}:{label}:{row['sequence']}",
                nodeid=f"test_demo.py::test_{label}",
            )
            row["provenance"]["source_hash"] = label.lower() * 64
            events.append(json.dumps(row))
    page.get_by_label("Import execution history (.jsonl)").set_input_files(
        {
            "name": "pair.jsonl",
            "mimeType": "application/jsonl",
            "buffer": "\n".join(events).encode(),
        }
    )
    expect(page.get_by_role("textbox", name="Repository identity")).to_have_value(repo)
    rows = page.locator(".monitor-row.detected").filter(has_text="Pass on retry")
    first = rows.filter(has_text="test_A")
    second = rows.filter(has_text="test_B")
    first.click()
    page.get_by_text("Governed quarantine", exact=True).click()
    fields = [
        page.get_by_role("textbox", name=name, exact=True) for name in ("Owner", "Issue", "Reason")
    ]
    for field, text in zip(fields, ["team-A", "issue-A", "Investigate test_A"], strict=True):
        field.fill(text)
    second.click()
    summary = page.get_by_text("Governed quarantine", exact=True)
    if not fields[0].is_visible():
        summary.click()
    for field in fields:
        expect(field).to_have_value("")
    for field, text in zip(fields, ["team-B", "issue-B", "Investigate test_B"], strict=True):
        field.fill(text)
    confirmations: list[str] = []

    def approve(dialog: Dialog) -> None:
        confirmations.append(dialog.message)
        dialog.accept()

    page.once("dialog", approve)
    page.get_by_role("button", name="Create quarantine…").click()
    if not confirmations or not all(
        value in confirmations[0] for value in (repo, "test_demo.py::test_B", "b" * 64)
    ):
        raise AssertionError("Confirmation omitted the exact quarantine target")
    entry = page.locator(".observed-panel article.notice")
    expect(entry).to_contain_text("test_demo.py::test_B")
    expect(entry).to_contain_text("issue-B")
    second.click()
    summary.click()
    for field in fields:
        expect(field).to_have_value("")
    return repo


def rollup_quarantine_demo(page: Page, url: str, repo: str) -> None:
    """Force the real replay limit, then manage the existing entry on the older page."""
    from playwright.sync_api import expect

    template = [json.loads(line) for line in demo_events().splitlines()]
    token = os.environ.get("FLAKY_SMOKE_TOKEN")
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    # Load the ledger without replaying every growing intermediate batch in the UI.
    for start in range(0, 91, 15):
        batch: list[dict[str, object]] = []
        for day in range(start, min(start + 15, 91)):
            for run in range(20):
                for event in template:
                    row = dict(event, repo=repo, run_id=f"{day}.{run}")
                    row["event_id"] = f"{repo}:{day}:{run}:{event['sequence']}"
                    for field in ("started_at", "ended_at"):
                        stamp = datetime.fromisoformat(event[field]) + timedelta(days=day)
                        row[field] = stamp.isoformat()
                    batch.append(row)
        response = page.request.post(
            url.rstrip("/") + "/api/v1/events", headers=headers, data={"events": batch}
        )
        if response.status != 200 or response.json()["added"] != len(batch):
            raise AssertionError("Could not seed the isolated 91-day history")
    page.get_by_role("button", name="Load history", exact=True).click()
    days = page.locator(".daily-trend tbody tr")
    entry = page.locator(".observed-panel article.notice")
    expect(days).to_have_count(90)
    expect(entry).to_contain_text("issue-B")
    expect(entry.get_by_role("button", name="Review and renew…")).to_be_enabled()
    page.get_by_role("button", name="Older days").click()
    expect(days).to_have_count(1)
    expect(entry).to_contain_text("test_demo.py::test_B")
    page.once("dialog", lambda dialog: dialog.accept("Reviewed test_B"))
    entry.get_by_role("button", name="Revoke…").click()
    expect(entry).to_contain_text("REVOKED")
    expect(entry.get_by_role("button", name="Revoke…")).to_have_count(0)
    expect(days).to_have_count(1)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:8001")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument(
        "--source-view",
        action="store_true",
        help="Require a configured redacted source view and source:read credential",
    )
    parser.add_argument(
        "--runtime-repo",
        help="Repository already present in the configured event store",
    )
    parser.add_argument(
        "--runtime-demo",
        action="store_true",
        help="Write synthetic events and quarantine entries to an isolated local test database.",
    )
    args = parser.parse_args()
    if args.runtime_demo and args.runtime_repo:
        parser.error("Choose --runtime-demo or --runtime-repo")
    url: str = args.url
    if urlparse(url).hostname not in {"127.0.0.1", "localhost", "::1"}:
        raise SystemExit("Use a local test instance; this smoke submits sample source code.")
    args.output.mkdir(parents=True, exist_ok=True)
    report: dict[str, object] = {"status": "blocked", "url": args.url, "checks": []}
    checks: list[str] = []
    report["checks"] = checks
    browser_errors: list[str] = []
    report["browser_errors"] = browser_errors
    exit_code = 2
    try:
        from playwright.sync_api import expect, sync_playwright

        with sync_playwright() as manager:
            browser = manager.chromium.launch()
            try:
                page = browser.new_page(
                    viewport={"width": 1440, "height": 1000}, locale="en-US", color_scheme="light"
                )

                def check_reflow() -> None:
                    page.set_viewport_size({"width": 320, "height": 800})
                    if page.evaluate("document.documentElement.scrollWidth > innerWidth"):
                        raise AssertionError("Horizontal page overflow at 320 CSS pixels")
                    page.set_viewport_size({"width": 1440, "height": 1000})

                page.on("pageerror", lambda error: browser_errors.append(str(error)))
                report["status"] = "failed"
                page.goto(args.url, wait_until="networkidle")
                if os.environ.get("FLAKY_SMOKE_TOKEN"):
                    page.locator(".credentials summary").click()
                    page.get_by_label("API access token").fill(os.environ["FLAKY_SMOKE_TOKEN"])
                if args.source_view:
                    page.get_by_role(
                        "checkbox", name="Request a temporary redacted source view"
                    ).check()
                source = page.get_by_role("textbox", name="Python test source")
                source.fill("import time\ndef test_wait():\n    time.sleep(1)\n")
                run = page.get_by_role("button", name="Run analysis", exact=True)
                run.focus()
                page.keyboard.press("Enter")
                expect(page.get_by_role("heading", name="Evidence, not a guess")).to_be_visible()
                expect(page.get_by_text("Risk detected", exact=True)).to_be_visible()
                checks.append("real-api-analysis")
                language = page.get_by_role("combobox", name="Language")
                language.select_option("ru")
                expect(page.locator("html")).to_have_attribute("lang", "ru")
                expect(page.get_by_role("heading", name="Основания для оценки")).to_be_visible()
                page.get_by_role("button", name="Тёмная тема").click()
                expect(page.locator("html")).to_have_attribute("data-theme", "dark")
                check_reflow()
                page.get_by_role("combobox", name="Язык").select_option("en")
                page.get_by_role("button", name="Dark mode").click()
                expect(page.locator("html")).to_have_attribute("data-theme", "light")
                expect(source).to_have_value("import time\ndef test_wait():\n    time.sleep(1)\n")
                checks.append("keyboard-language-theme-reflow")
                page.get_by_text("Open captured source", exact=False).first.click()
                if args.source_view:
                    expect(page.locator(".source-line.highlighted").first).to_be_visible()
                    checks.append("authorized-redacted-source-navigation")
                else:
                    expect(
                        page.get_by_text(
                            "Source access is disabled, denied or expired.", exact=False
                        ).first,
                    ).to_be_visible()
                    expect(page.locator(".source-line.highlighted")).to_have_count(0)
                    checks.append("source-hidden-by-default")
                source.fill("def test_fixed():\n    assert True\n")
                expect(page.get_by_test_id("stale-analysis")).to_be_visible()
                page.get_by_role("button", name="Run analysis", exact=True).click()
                expect(page.get_by_test_id("stale-analysis")).to_have_count(0)
                expect(page.get_by_role("heading", name="test_fixed", exact=True)).to_be_visible()
                checks.append("edit-stale-rerun")
                page.get_by_role("checkbox", name="Request evaluated ML model").check()
                expect(page.get_by_test_id("stale-analysis")).to_be_visible()
                page.get_by_role("checkbox", name="Request evaluated ML model").uncheck()
                checks.append("settings-mark-stale")
                page.get_by_role("button", name="File / ZIP", exact=True).click()
                drop = page.locator(".input-panel .upload-box")
                simulate_drop = """(target, name) => {
                  const transfer = new DataTransfer();
                  transfer.items.add(new File(["def test_drop(): pass"], name));
                  target.dispatchEvent(new DragEvent("drop", {bubbles:true, dataTransfer:transfer}));
                }"""
                drop.evaluate(simulate_drop, "invalid.txt")
                expect(page.locator(".input-panel [role=alert]")).to_contain_text("Choose a Python")
                expect(run).to_be_disabled()
                drop.evaluate(simulate_drop, "test_" + "v" * 80 + ".py")
                run.click()
                expect(page.get_by_role("heading", name="test_drop", exact=True)).to_be_visible()
                check_reflow()
                checks.append("drop-invalid-and-long-filename")
                page.get_by_label("Source file or ZIP").set_input_files(
                    {
                        "name": "test_upload.py",
                        "mimeType": "text/x-python",
                        "buffer": b"def test_uploaded():\n    assert True\n",
                    },
                )
                page.get_by_role("button", name="Run analysis", exact=True).click()
                expect(
                    page.get_by_role("heading", name="test_uploaded", exact=True)
                ).to_be_visible()
                page.get_by_role("button", name="Clear file and return to code").click()
                expect(source).to_have_value("def test_fixed():\n    assert True\n")
                checks.append("upload-clear-preserves-draft")
                source.fill("def broken(:\n")
                page.get_by_role("button", name="Run analysis", exact=True).click()
                expect(page.locator(".status-error")).to_be_visible()
                expect(
                    page.get_by_role("heading", name="Analysis coverage and limitations")
                ).to_be_visible()
                checks.append("syntax-422-is-rendered")
                repo = page.get_by_role("textbox", name="Repository identity")
                if args.runtime_demo:
                    history = page.get_by_label("Import execution history (.jsonl)")
                    demo: FilePayload = {
                        "name": "recording.jsonl",
                        "mimeType": "application/jsonl",
                        "buffer": demo_events(),
                    }
                    history.set_input_files(demo)
                    expect(repo).to_have_value("demo/dashboard")
                    expect(page.locator(".observed-panel .notice [role=status]")).to_contain_text(
                        "Added:"
                    )
                    metrics = page.locator(".runtime-metrics")
                    expect(metrics.locator("dd").nth(0)).to_have_text("100.0%")
                    expect(metrics.locator("dd").nth(1)).to_have_text("0.0%")
                    expect(metrics.locator("dd").nth(2)).to_have_text("1")
                    page.get_by_text("Daily trend (UTC)").click()
                    expect(metrics.locator("tbody .bar-track")).to_be_visible()
                    check_reflow()
                    checks.append("jsonl-auto-repo-retry-chart")
                    page.context.set_offline(True)
                    try:
                        page.get_by_role("button", name="Load history").click()
                        expect(
                            page.locator(".observed-panel [role=alert]").filter(
                                has_text="Execution history is unavailable"
                            )
                        ).to_be_visible()
                        expect(metrics).to_have_count(0)
                    finally:
                        page.context.set_offline(False)
                    repo.fill("other/repository")
                    history.set_input_files(demo)
                    expect(repo).to_have_value("demo/dashboard")
                    expect(page.locator(".observed-panel .notice [role=status]")).to_contain_text(
                        "Duplicates: 6"
                    )
                    expect(metrics.locator("dd").nth(2)).to_have_text("1")
                    checks.append("failed-refresh-and-idempotent-reimport")
                    check_runtime_language(page)
                    checks.append("localized-monitor-and-original-codes")
                    demo_repo = quarantine_demo(page)
                    checks.append("quarantine-target-and-draft-reset")
                    rollup_quarantine_demo(page, args.url, demo_repo)
                    checks.append("rollup-pages-preserve-quarantine-controls")
                if args.runtime_repo:
                    repo.fill(args.runtime_repo)
                    page.get_by_role("button", name="Load history", exact=True).click()
                    expect(
                        page.get_by_role("heading", name="Reliability measurements")
                    ).to_be_visible()
                    checks.append("runtime-ledger-and-metrics")
                if browser_errors:
                    raise AssertionError("Uncaught browser errors")
                page.screenshot(path=str(args.output / "desktop.png"), full_page=True)
                page.set_viewport_size({"width": 390, "height": 844})
                page.screenshot(path=str(args.output / "mobile.png"), full_page=True)
                report["status"] = "passed"
                exit_code = 0
            finally:
                browser.close()
    except Exception as exc:
        report["reason"] = f"{type(exc).__name__}: {exc}"
        exit_code = 2 if report["status"] == "blocked" else 1
    (args.output / "browser.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))
    raise SystemExit(exit_code)


if __name__ == "__main__":
    main()
