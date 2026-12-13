"""Summarise an OpenCode player run's events: context growth and degradation.

Reads ``live_events.jsonl`` (the ``opencode run --format json`` stream) and
reports per-run: steps, tool calls by tool, errors/retries, repeated
tool+args signatures (loop evidence), decision count, and the prompt-token
trajectory (input + cache read) split into early/late quarters - the
empirical signal for context degradation in long games.

    uv run python analysis/run_events.py runs/cli-plains-1v1-hard/live_events.jsonl
    uv run python analysis/run_events.py runs/*/live_events.jsonl --json runs/events.json
"""

from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path
from typing import Any


def summarise(path: Path) -> dict[str, Any]:
    tools: Counter[str] = Counter()
    signatures: Counter[str] = Counter()
    errors: Counter[str] = Counter()
    retries = 0
    decisions = 0
    prompt_tokens: list[int] = []
    output_tokens: list[int] = []
    texts = 0
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        kind = event.get("type")
        part = event.get("part") or {}
        if kind == "tool_use":
            name = str(part.get("tool"))
            tools[name] += 1
            state = part.get("state") or {}
            signature = name + ":" + json.dumps(state.get("input"), sort_keys=True)
            signatures[signature] += 1
            if name == "game_end_decision":
                decisions += 1
        elif kind == "text":
            texts += 1
        elif kind == "error":
            error = event.get("error") or {}
            errors[str(error.get("type") or "unknown")] += 1
        elif kind == "retry":
            retries += 1
        elif kind == "step_finish":
            tokens = part.get("tokens") or {}
            cache = tokens.get("cache") or {}
            prompt_tokens.append(
                int(tokens.get("input") or 0) + int(cache.get("read") or 0)
            )
            output_tokens.append(int(tokens.get("output") or 0))
    quarter = max(len(prompt_tokens) // 4, 1)
    early = prompt_tokens[:quarter]
    late = prompt_tokens[-quarter:] if prompt_tokens else []
    repeats = sum(count - 1 for count in signatures.values() if count > 1)
    return {
        "run": path.parent.name,
        "steps": len(prompt_tokens),
        "tool_calls": sum(tools.values()),
        "tools": dict(tools.most_common()),
        "decisions": decisions,
        "text_parts": texts,
        "errors": dict(errors),
        "retries": retries,
        "repeated_calls": repeats,
        "prompt_tokens_first": early[0] if early else 0,
        "prompt_tokens_early_mean": round(sum(early) / len(early)) if early else 0,
        "prompt_tokens_late_mean": round(sum(late) / len(late)) if late else 0,
        "prompt_tokens_max": max(prompt_tokens) if prompt_tokens else 0,
        "output_tokens_mean": round(sum(output_tokens) / len(output_tokens))
        if output_tokens
        else 0,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("events", nargs="+")
    parser.add_argument("--json", default=None)
    args = parser.parse_args(argv)
    rows = [summarise(Path(p)) for p in args.events if Path(p).is_file()]
    for row in rows:
        print(json.dumps(row))
    if args.json:
        Path(args.json).write_text(json.dumps(rows, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
