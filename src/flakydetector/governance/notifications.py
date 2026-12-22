"""Preview, queue or explicitly deliver a scoped incident. Never runs in pytest hooks."""

from __future__ import annotations

import argparse
import json
import sqlite3
from pathlib import Path

from flakydetector.governance.notification_queue import Incident as Incident
from flakydetector.governance.notification_queue import Outbox as Outbox
from flakydetector.governance.notification_queue import Route as Route


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "command", choices=["preview", "enqueue", "deliver", "history", "confirm-absent"]
    )
    parser.add_argument("--route", required=True, type=Path)
    parser.add_argument("--incident", type=Path)
    parser.add_argument("--db", type=Path)
    parser.add_argument("--confirm")
    args = parser.parse_args()
    try:
        route = Route.model_validate_json(args.route.read_bytes())
        if args.command != "preview" and not args.db:
            parser.error("--db required")
        if args.command == "history":
            print(json.dumps(Outbox(args.db).history(route)))
            return 0
        if not args.incident:
            parser.error("--incident required")
        incident = Incident.model_validate_json(args.incident.read_bytes())
        preview = route.preview(incident)
        if args.command == "preview":
            print(json.dumps(preview, indent=2))
            return 0
        if args.confirm != preview["confirm"]:
            parser.error("Review preview and supply its exact --confirm digest")
        queue = Outbox(args.db)
        if args.command == "enqueue":
            status = queue.enqueue(incident, route)
        else:
            from flakydetector.governance.notification_http import Provider

            # Neither preview nor enqueue needs HTTP dependencies.
            status = queue.deliver(
                incident, route, Provider(route), confirm_absent=args.command == "confirm-absent"
            )
        print(json.dumps({"status": status}))
        return 0 if status in {"queued", "sent", "reviewed"} else 1
    except (OSError, ValueError, ImportError, sqlite3.Error):
        parser.error("Check route, event version, database, credentials and notifications extra")


if __name__ == "__main__":
    raise SystemExit(main())
