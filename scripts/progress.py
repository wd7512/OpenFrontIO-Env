"""Tick the curriculum ladder in progress.json.

    uv run python scripts/progress.py --list
    uv run python scripts/progress.py --id plains-1v1-easy --status done \
        --evidence runs/plains-1v1-easy --note "won at tick 5123"
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

PROGRESS = Path("progress.json")


def load() -> dict:
    return json.loads(PROGRESS.read_text(encoding="utf-8"))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--id", default=None)
    parser.add_argument("--status", choices=("pending", "active", "done", "failed"))
    parser.add_argument("--evidence", default=None)
    parser.add_argument("--note", default=None)
    parser.add_argument("--list", action="store_true")
    args = parser.parse_args(argv)
    data = load()
    if args.list or args.id is None:
        for item in data["ladder"]:
            print(f"{item['status']:<8} {item['id']:<28} {item['label']}")
        return 0
    item = next((i for i in data["ladder"] if i["id"] == args.id), None)
    if item is None:
        raise SystemExit(f"unknown id {args.id!r}")
    if args.status:
        item["status"] = args.status
    if args.evidence is not None:
        item["evidence"] = args.evidence
    if args.note is not None:
        item["note"] = args.note
    PROGRESS.write_text(json.dumps(data, indent=1) + "\n", encoding="utf-8")
    print(f"{item['id']}: {item['status']} {item.get('evidence') or ''}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
