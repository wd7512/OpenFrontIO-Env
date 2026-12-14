"""Live run dashboard: a local landing page over ``runs/``.

Every ``runs/<name>`` written by ``scripts/game_daemon.py`` (meta.json,
status.json, checkpoints.jsonl, grids/) becomes a card with its current
state, a sparkline and a checkpoint timeline; the run page renders the
ownership grid on a canvas and the latest observation.

    uv run python scripts/serve_dashboard.py --port 8787

Stdlib only (http.server); read-only over the run directories.
"""

from __future__ import annotations

import argparse
import html
import json
import logging
import os
import shutil
import socket
import statistics
import subprocess
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

try:  # same directory when run as `python scripts/serve_dashboard.py`
    from check_rules import load_run as _rules_load_run
    from check_rules import report as _rules_report
except ImportError:  # pragma: no cover - imported as a module elsewhere
    _rules_load_run = None
    _rules_report = None

log = logging.getLogger(__name__)

RUNS_DIR = Path("runs")
PROGRESS = Path("progress.json")
CLIENT_PORT = 9000
REPLAY_UPSTREAM = "http://127.0.0.1:3001"
MAX_CHECKPOINTS = 400


def load_progress() -> list[dict[str, Any]]:
    try:
        return json.loads(PROGRESS.read_text(encoding="utf-8")).get("ladder", [])
    except (OSError, ValueError):
        return []


def progress_section(items: list[dict[str, Any]]) -> str:
    if not items:
        return ""
    done = sum(1 for item in items if item.get("status") == "done")
    rows = []
    for item in items:
        status = item.get("status", "pending")
        mark = {"done": "✓", "active": "▶", "failed": "✗"}.get(status, "○")
        evidence = item.get("evidence") or ""
        note = item.get("note") or ""
        evidence_name = str(evidence).removeprefix("runs/").strip("/")
        if evidence_name and (RUNS_DIR / evidence_name).is_dir():
            detail = (
                f'<a class="ev" href="/run/{html.escape(evidence_name)}">'
                f"{html.escape(evidence_name)}</a>"
            )
        else:
            detail = (
                f'<span class="ev">{html.escape(str(evidence))}</span>'
                if evidence
                else ""
            )
        if note:
            detail += f' <span class="note">{html.escape(str(note))}</span>'
        rows.append(
            f'<li class="step {html.escape(status)}"><span class="mark">{mark}</span>'
            f'<span class="lbl">{html.escape(item.get("label", item.get("id", "?")))}</span>'
            f"{detail}</li>"
        )
    return f"""
    <section class="progress">
      <h2>Curriculum <small>{done}/{len(items)} complete</small></h2>
      <ol class="ladder">{"".join(rows)}</ol>
    </section>"""


def _read_json(path: Path) -> dict[str, Any]:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _checkpoints(run: Path) -> list[dict[str, Any]]:
    path = run / "checkpoints.jsonl"
    if not path.is_file():
        return []
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines()[-MAX_CHECKPOINTS:]:
        try:
            rows.append(json.loads(line))
        except ValueError:
            continue
    return rows


def event_artifacts(
    run_dir: Path,
) -> tuple[list[dict[str, Any]], dict[str, Any] | None]:
    """Recover checkpoints and the last ownership grid from a CLI run's events.

    CLI player runs have no daemon writing checkpoints.jsonl or grid files,
    but the event stream contains every end_decision result (tick, tiles,
    troops, max, gold) and every get_grid result. Parsing it here gives those
    runs the same timeline and map as daemon runs.
    """
    events = run_dir / "live_events.jsonl"
    if not events.is_file():
        return [], None
    rows: list[dict[str, Any]] = []
    grid: dict[str, Any] | None = None
    for line in events.read_text(encoding="utf-8").splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        part = event.get("part") or {}
        if event.get("type") != "tool_use":
            continue
        state = part.get("state") or {}
        output = state.get("output")
        if not isinstance(output, str):
            continue
        try:
            payload = json.loads(output)
        except ValueError:
            continue
        if part.get("tool") == "game_end_decision" and isinstance(payload, dict):
            human = payload.get("human") or {}
            try:
                gold = float(human.get("gold") or 0)
            except (TypeError, ValueError):
                gold = 0
            rows.append(
                {
                    "decision": payload.get("decision"),
                    "tick": payload.get("tick"),
                    "tiles": human.get("tiles", 0),
                    "troops": human.get("troops", 0),
                    "max": human.get("max_troops", 0),
                    "gold": gold,
                    "incoming": 0,
                    "outgoing": 0,
                    "nations_alive": None,
                    "tribes_alive": None,
                    "alliances": None,
                    "winner": payload.get("winner"),
                }
            )
        elif (
            part.get("tool") == "game_get_grid"
            and isinstance(payload, dict)
            and "cells" in payload
        ):
            grid = payload
    return rows, grid


def _run_mtime(run: Path, running: bool) -> float:
    """Freshness stamp: the live tape while running, else the newest artifact."""
    candidates = [
        run / ("record.json" if running else "status.json"),
        run / "live_result.json",
        run / "live_events.jsonl",
    ]
    times = [path.stat().st_mtime for path in candidates if path.is_file()]
    return max(times) if times else _started_at(run)


def _started_at(run: Path) -> float:
    """Run start: the directory's birth time, else its oldest artifact."""
    try:
        stat = run.stat()
        return float(getattr(stat, "st_birthtime", stat.st_ctime))
    except OSError:
        return 0.0


def _ended_at(run: Path) -> float:
    """Run end: the newest terminal artifact (result/status/checkpoints)."""
    candidates = [
        run / "live_result.json",
        run / "status.json",
        run / "checkpoints.jsonl",
        run / "record.json",
    ]
    times = [path.stat().st_mtime for path in candidates if path.is_file()]
    return max(times) if times else _started_at(run)


def _stamp(epoch: float | None) -> str:
    if not epoch:
        return "-"
    return time.strftime("%d %b %H:%M", time.gmtime(epoch))


def live_launcher_names() -> set[str]:
    """Run names whose player process is alive right now (one ps call)."""
    try:
        out = subprocess.run(
            ["ps", "-Ao", "command"], capture_output=True, text=True, timeout=10
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return set()
    names = set()
    for line in out.splitlines():
        if "launch_player.py" in line and "--name " in line:
            names.add(line.split("--name ", 1)[1].split()[0])
    return names


def discover(runs_dir: Path) -> list[dict[str, Any]]:
    runs = []
    if not runs_dir.is_dir():
        return runs
    live_names = live_launcher_names()
    for run in sorted(runs_dir.iterdir()):
        if not run.is_dir():
            continue
        meta = _read_json(run / "meta.json")
        status = _read_json(run / "status.json")
        result = _read_json(run / "live_result.json")
        has_events = (run / "live_events.jsonl").is_file()
        record = (
            _read_json(run / "record.json") if (run / "record.json").is_file() else {}
        )
        # A CLI game in flight has no live_result.json yet: the replay tape
        # (flushed every decision) is the live evidence. Events only appear
        # when the process exits.
        running = not result and (bool(record) or run.name in live_names)
        if not meta and not result and not has_events and not record:
            continue
        if not meta and result:
            # CLI-launched player run: no daemon, so derive the card from
            # the launch summary instead.
            scenario = result.get("scenario") or {}
            summary = result.get("summary") or {}
            decisions = summary.get("decisions") or []
            final = summary.get("final_human") or {}
            meta = {
                "map": scenario.get("map"),
                "difficulty": scenario.get("difficulty"),
                "nations": scenario.get("nations"),
                "tribes": scenario.get("tribes"),
                "game_id": scenario.get("game_id"),
                "spawn": scenario.get("spawn"),
                "model": result.get("model"),
                "kind": "cli",
            }
            winner = summary.get("winner")
            status = {
                "tick": summary.get("tick"),
                "winner": winner,
                "human": final,
                "me": {
                    "tiles": final.get("tiles", 0),
                    "troops": final.get("troops", 0),
                },
                "decisions": len(decisions),
                "returncode": result.get("returncode"),
                "timed_out": result.get("timed_out"),
                "duration_s": result.get("duration_s"),
            }
        checks = _checkpoints(run)
        grids = (
            sorted((run / "grids").glob("grid-*.json"))
            if (run / "grids").is_dir()
            else []
        )
        event_grid: dict[str, Any] | None = None
        if not checks or not grids or running:
            event_checks, event_grid = event_artifacts(run)
            if not checks:
                checks = event_checks
        if not status.get("tick"):
            if checks:
                status["tick"] = checks[-1].get("tick")
            elif record.get("ticks"):
                status["tick"] = record["ticks"]
        if running:
            last = checks[-1] if checks else {}
            meta.setdefault("kind", "cli")
            status = {
                "tick": record.get("ticks"),
                "winner": last.get("winner"),
                "me": {
                    "tiles": last.get("tiles", 0),
                    "troops": last.get("troops", 0),
                    "max": last.get("max", 0),
                    "gold": last.get("gold", 0),
                },
                "decisions": len(checks) or None,
                "returncode": None,
                "timed_out": False,
            }
        decisions, actions = 0, []
        plan = run / "plan.jsonl"
        if plan.is_file():
            for line in plan.read_text(encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                decisions += 1
                try:
                    entry = json.loads(line)
                except ValueError:
                    continue
                if entry.get("ops"):
                    actions.append(entry)
        runs.append(
            {
                "name": run.name,
                "has_record": (run / "record.json").is_file(),
                "rule_report": _read_json(run / "rule_report.json") or None,
                "meta": meta,
                "status": status,
                "checkpoints": checks,
                "latest_grid": grids[-1].name if grids else None,
                "event_grid": event_grid,
                "running": running,
                "decisions": status.get("decisions") or len(checks) or 0,
                "started": _started_at(run),
                "ended": None if running else _ended_at(run),
                "mtime": _run_mtime(run, running),
                "plan_decisions": decisions,
                "actions": actions[-30:],
            }
        )
    runs.sort(key=lambda r: r["mtime"], reverse=True)
    return runs


def sparkline(
    values: list[float], width: int = 220, height: int = 44, color: str = "#4ade80"
) -> str:
    if len(values) < 2:
        return f'<svg width="{width}" height="{height}"></svg>'
    lo, hi = min(values), max(values)
    span = hi - lo or 1.0
    step = width / (len(values) - 1)
    points = " ".join(
        f"{i * step:.1f},{height - 3 - (v - lo) / span * (height - 6):.1f}"
        for i, v in enumerate(values)
    )
    return (
        f'<svg width="{width}" height="{height}" viewBox="0 0 {width} {height}">'
        f'<polyline fill="none" stroke="{color}" stroke-width="1.6" points="{points}"/>'
        "</svg>"
    )


def _fmt(value: Any) -> str:
    if value is None:
        return "-"
    if isinstance(value, (int, float)):
        if abs(value) >= 1_000_000:
            return f"{value / 1_000_000:.2f}M"
        if abs(value) >= 10_000:
            return f"{value / 1000:.1f}k"
        return f"{value:,.0f}"
    return html.escape(str(value))


def route_map() -> dict[str, str]:
    try:
        return json.loads((RUNS_DIR / "route_ids.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def port_open(port: int) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.25):
            return True
    except OSError:
        return False


def replay_section(run: dict[str, Any]) -> str:
    """Embed the real client replay when the tape and client are available."""
    if not run.get("has_record"):
        return (
            '<section class="panel"><h2>Replay</h2>'
            '<p class="muted">No replay tape for this run. A tape is written '
            "to record.json when the game process has OPENFRONT_RECORD_DIR "
            "set (launch_player does; the socket daemon does not).</p></section>"
        )
    route = route_map().get(run["name"])
    if not route:
        return (
            '<section class="panel"><h2>Replay</h2>'
            '<p class="muted">Tape exists but is not indexed yet - the replay '
            "server assigns route ids on its next refresh "
            "(runs/route_ids.json).</p></section>"
        )
    if str(run["meta"].get("map")) == "plains":
        # The plains test fixture is not a client map (the tape records it
        # as Asia), so the real client always desyncs on it. Don't send the
        # user into a red error box.
        return (
            '<section class="panel"><h2>Replay</h2>'
            '<p class="muted">This run was played on the plains test fixture, '
            "which is not a map in the real client (the tape records it as "
            "Asia), so a faithful client replay is impossible. World / "
            "Britannia / Europe runs replay in the real client.</p></section>"
        )
    url = f"http://localhost:{CLIENT_PORT}/w0/game/{route}?spectate"
    link = f'<a class="button" href="{url}" target="_blank" rel="noopener">open ↗</a>'
    if not port_open(CLIENT_PORT):
        return (
            f'<section class="panel"><h2>Replay {link}</h2>'
            f'<p class="muted">The real client is not running on port '
            f"{CLIENT_PORT} right now - start it with "
            f"<code>SKIP_BROWSER_OPEN=true npm run start:client</code> in "
            f"vendor/OpenFrontIO.</p></section>"
        )
    return (
        f'<section class="panel"><h2>Replay {link}</h2>'
        f'<iframe class="replay" src="{url}" title="real client replay" '
        f'loading="lazy"></iframe></section>'
    )


def run_state(run: dict[str, Any]) -> tuple[str, str]:
    """Honest state badge: never call a finished or empty run live."""
    status = run["status"]
    meta = run["meta"]
    me = status.get("me") or {}
    winner = status.get("winner")
    human_name = (status.get("human") or {}).get("name") or "Agent"
    if winner:
        if str(winner) in (human_name, "Agent"):
            return "win", f"WIN · {winner}"
        return "lost", f"ENDED · {winner}"
    if meta.get("kind") == "cli":
        if run.get("running"):
            if time.time() - run["mtime"] < 600:
                return "live", "LIVE"
            return "idle", "STOPPED"
        decisions = status.get("decisions") or 0
        if status.get("timed_out"):
            return "failed", "TIMEOUT"
        if status.get("returncode") not in (0, None):
            return "failed", f"FAILED rc={status.get('returncode')}"
        if me.get("tiles", 0) == 0 and decisions > 0:
            return "lost", "ELIMINATED"
        if decisions == 0:
            return "idle", "EMPTY"
        return "idle", "ENDED"
    if me.get("tiles", 0) == 0 and (status.get("tick") or 0) > 0:
        return "lost", "ELIMINATED"
    if time.time() - run["mtime"] < 600:
        return "live", "LIVE"
    return "idle", "IDLE"


def run_card(run: dict[str, Any]) -> str:
    meta = run["meta"]
    status = run["status"]
    me = status.get("me", {})
    checks = run["checkpoints"]
    tiles = [c.get("tiles", 0) for c in checks]
    state, label = run_state(run)
    badge = f'<span class="badge {state}">{html.escape(label)}</span>'
    spark = sparkline(tiles)
    return f"""
    <a class="card" href="/run/{html.escape(run["name"])}"
       data-started="{run.get("started") or 0}"
       data-ended="{run.get("ended") or 0}"
       data-tick="{status.get("tick") or 0}"
       data-empty="{1 if not run.get("decisions") and not status.get("winner") else 0}">
      <div class="card-head">
        <h2>{html.escape(run["name"])}</h2>{badge}
      </div>
      <div class="chips">
        <span>{html.escape(str(meta.get("map", "?")))}</span>
        <span>{html.escape(str(meta.get("difficulty", "?")))}</span>
        <span>{_fmt(meta.get("nations", 0))} nations</span>
        <span>{_fmt(meta.get("tribes", 0))} tribes</span>
        <span>seed {html.escape(str(meta.get("game_id") or "-"))}</span>
        <span>spawn {html.escape(str(meta.get("spawn")))}</span>
        {f"<span>{html.escape(str(meta.get('model')))}</span>" if meta.get("model") else ""}
      </div>
      {f'<div class="card-hyp">{html.escape(str(meta.get("hypothesis"))[:140])}</div>' if meta.get("hypothesis") else ""}
      <div class="stats">
        <div><b>{_fmt(me.get("tiles", 0))}</b><small>tiles</small></div>
        <div><b>{_fmt(me.get("troops", 0))}</b><small>troops</small></div>
      </div>
      {spark}
      <div class="foot">tick {_fmt(status.get("tick", 0))} · {run["plan_decisions"]} decisions</div>
      <div class="dates">started {_stamp(run.get("started"))} ·
        ended {_stamp(run.get("ended")) if run.get("ended") else "running"}</div>
    </a>"""


def socket_path_open(path: Path) -> bool:
    """Whether something is actually accepting connections on the socket."""
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as probe:
            probe.settimeout(0.2)
            probe.connect(str(path))
        return True
    except OSError:
        return False


def resources_strip() -> str:
    usage = shutil.disk_usage(".")
    try:
        load1, load5, _load15 = os.getloadavg()
    except OSError:
        load1 = load5 = 0.0
    sockets = sorted(RUNS_DIR.glob("*/game.sock")) if RUNS_DIR.is_dir() else []
    live = [sock for sock in sockets if socket_path_open(sock)]
    stale = len(sockets) - len(live)
    cards = "".join(
        f'<span class="res"><b>{html.escape(sock.parent.name)}</b> listening</span>'
        for sock in live
    )
    if stale:
        cards += f'<span class="res">{stale} stale socket(s)</span>'
    return f"""
    <div class="resources">
      <span class="res"><b>{usage.free / 1e9:.0f} GB</b> disk free</span>
      <span class="res"><b>{load1:.2f} / {load5:.2f}</b> load 1m/5m</span>
      {cards}
    </div>"""


_REPORT_CACHE: dict[str, tuple[float, dict[str, Any] | None]] = {}


def cached_rule_report(run: dict[str, Any]) -> dict[str, Any] | None:
    """Rule report for one run, cached by its newest artifact mtime."""
    key = run["name"]
    cached = _REPORT_CACHE.get(key)
    if cached and cached[0] == run["mtime"]:
        return cached[1]
    report = run.get("rule_report") or compute_rule_report(key)
    _REPORT_CACHE[key] = (run["mtime"], report)
    return report


_TOKEN_CACHE: dict[str, tuple[float, dict[str, Any]]] = {}


def token_usage(run: dict[str, Any]) -> dict[str, Any]:
    """Token totals and per-call prompt/output lists from the event stream."""
    cached = _TOKEN_CACHE.get(run["name"])
    if cached and cached[0] == run["mtime"]:
        return cached[1]
    totals: dict[str, Any] = {
        "input": 0,
        "output": 0,
        "cache_read": 0,
        "cache_write": 0,
        "prompt_calls": [],
        "output_calls": [],
    }
    path = RUNS_DIR / run["name"] / "live_events.jsonl"
    if path.is_file():
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if event.get("type") != "step_finish":
                continue
            tokens = (event.get("part") or {}).get("tokens") or {}
            cache = tokens.get("cache") or {}
            prompt = int(tokens.get("input") or 0) + int(cache.get("read") or 0)
            output = int(tokens.get("output") or 0)
            totals["input"] += int(tokens.get("input") or 0)
            totals["output"] += output
            totals["cache_read"] += int(cache.get("read") or 0)
            totals["cache_write"] += int(cache.get("write") or 0)
            totals["prompt_calls"].append(prompt)
            totals["output_calls"].append(output)
    _TOKEN_CACHE[run["name"]] = (run["mtime"], totals)
    return totals


def _avg_median(values: list[int]) -> str:
    if not values:
        return "-"
    return f"{statistics.mean(values):,.0f} / {statistics.median(values):,.0f}"


def model_of(run: dict[str, Any]) -> str:
    """Model name with its provider in brackets (same name can be served by
    several providers, e.g. Muse Ember via opencode-go, opencode or Meta)."""
    raw = str(run["meta"].get("model") or "unknown")
    if raw == "unknown":
        return raw
    provider, _, rest = raw.partition("/")
    return f"{rest or raw} [{provider}]"


def summary_row(model: str, data: dict[str, Any]) -> str:
    win_rate = f"{data['wins'] / data['runs']:.0%}" if data["runs"] else "-"
    judged = data["pass"] + data["fail"]
    adherence = (
        f"<b>{data['pass'] / judged:.0%}</b> <small>({data['pass']}/{judged})</small>"
        if judged
        else "-"
    )
    return (
        f"<tr><th>{html.escape(model)}</th><td>{data['runs']}</td>"
        f"<td>{data['wins']}</td><td>{win_rate}</td><td>{adherence}</td>"
        f"<td>{_fmt(data['input'])}</td><td>{_fmt(data['output'])}</td>"
        f"<td>{_fmt(data['cache_read'])}</td>"
        f"<td>{_fmt(data['cache_write'])}</td></tr>"
    )


def adherence_page(runs: list[dict[str, Any]]) -> str:
    """Aggregate rule adherence across runs, per rule and per model."""
    models = sorted({model_of(run) for run in runs})
    rules = [f"R{index}" for index in range(1, 12)]
    cells: dict[str, dict[str, dict[str, int]]] = {
        rule: {model: {"PASS": 0, "FAIL": 0, "N/A": 0} for model in models}
        for rule in rules
    }
    outcomes: dict[str, dict[str, Any]] = {
        model: {
            "runs": 0,
            "wins": 0,
            "pass": 0,
            "fail": 0,
            "input": 0,
            "output": 0,
            "cache_read": 0,
            "cache_write": 0,
            "prompt_calls": [],
            "output_calls": [],
        }
        for model in models
    }
    scored = 0
    for run in runs:
        model = model_of(run)
        tokens = token_usage(run)
        for key in ("input", "output", "cache_read", "cache_write"):
            outcomes[model][key] += tokens.get(key, 0)
        outcomes[model]["prompt_calls"].extend(tokens.get("prompt_calls", []))
        outcomes[model]["output_calls"].extend(tokens.get("output_calls", []))
        report = cached_rule_report(run)
        if not report:
            continue
        scored += 1
        outcomes[model]["runs"] += 1
        if run_state(run)[0] == "win":
            outcomes[model]["wins"] += 1
        for row in report.get("rules", []):
            rule = str(row.get("rule"))
            status = str(row.get("status"))
            if rule in cells and status in cells[rule][model]:
                cells[rule][model][status] += 1
                if status == "PASS":
                    outcomes[model]["pass"] += 1
                elif status == "FAIL":
                    outcomes[model]["fail"] += 1
    header = "".join(f"<th>{html.escape(model)}</th>" for model in models)
    body = ""
    for rule in rules:
        tds = ""
        for model in models:
            cell = cells[rule][model]
            total = cell["PASS"] + cell["FAIL"]
            if total == 0:
                tds += f'<td class="na">- <small>({cell["N/A"]} n/a)</small></td>'
                continue
            rate = cell["PASS"] / total
            css = "good" if rate >= 0.66 else "mid" if rate >= 0.33 else "bad"
            tds += (
                f'<td class="{css}">{cell["PASS"]}/{total} '
                f"<small>{rate:.0%}</small></td>"
            )
        body += f"<tr><th>{rule}</th>{tds}</tr>"
    per_call = "".join(
        f"<tr><th>{html.escape(model)}</th><td>{len(data['prompt_calls'])}</td>"
        f"<td>{_avg_median(data['prompt_calls'])}</td>"
        f"<td>{_avg_median(data['output_calls'])}</td></tr>"
        for model, data in outcomes.items()
        if data["prompt_calls"]
    )
    summary = "".join(
        summary_row(model, data)
        for model, data in outcomes.items()
        if data["runs"] or data["input"]
    )
    return f"""<!doctype html>
<html><head><meta charset="utf-8"><title>Adherence</title>
<meta http-equiv="refresh" content="30">
<style>{CSS}</style></head>
<body>
<header><p><a href="/">← runs</a></p><h1>Rule adherence</h1>
<p class="sub">{scored} scored run(s) · pass/fail per rule and model · n/a counts
are rules a run could not measure (e.g. no overview before an order)</p></header>
<main>
<section class="panel">
<h2>Pass rate by rule × model</h2>
<table class="matrix"><thead><tr><th>rule</th>{header}</tr></thead>
<tbody>{body}</tbody></table>
</section>
<section class="panel">
<h2>Tokens per call (avg / median)</h2>
<table><thead><tr><th>model</th><th>calls</th><th>input</th><th>output</th></tr></thead>
<tbody>{per_call}</tbody></table>
</section>
<section class="panel">
<h2>Outcomes by model</h2>
<table><thead><tr><th>model</th><th>runs</th><th>wins</th><th>win rate</th>
<th>adherence</th><th>input tok</th><th>output tok</th><th>cache read</th>
<th>cache write</th></tr></thead>
<tbody>{summary}</tbody></table>
</section>
</main></body></html>"""


def landing(runs: list[dict[str, Any]]) -> str:
    live = [run for run in runs if run_state(run)[0] == "live"]
    done = [run for run in runs if run_state(run)[0] != "live"]
    wins = sum(1 for run in runs if run_state(run)[0] == "win")

    def section(title: str, subset: list[dict[str, Any]], css: str, detail: str) -> str:
        cards = "\n".join(run_card(run) for run in subset) or (
            '<p class="muted">nothing here yet</p>'
        )
        extra = (
            '<label class="sort"><input type="checkbox" id="hide-empty" '
            "checked> hide empty (tick 0)</label>"
            if css == "done"
            else ""
        )
        return (
            f'<div class="divider {css}"><span class="divider-title">{title}</span>'
            f'<span class="divider-detail">{detail}</span>'
            f'<label class="sort">sort '
            f'<select data-block="{css}">'
            f'<option value="started">date started</option>'
            f'<option value="ended">date ended</option>'
            f"</select> "
            f'<button data-block="{css}" data-dir="desc" class="dir">↓</button>'
            f"</label>"
            f"{extra}"
            f'<span class="divider-count" data-block="{css}">{len(subset)}</span></div>'
            f'<main class="grid" data-block="{css}">{cards}</main>'
        )

    ladder = progress_section(load_progress())
    return f"""<!doctype html>
<html><head><meta charset="utf-8"><title>OpenFront runs</title>
<meta http-equiv="refresh" content="20">
<style>{CSS}</style></head>
<body>
<header><h1>OpenFrontIO research runs</h1>
<p class="sub">{len(runs)} run(s) · auto-refresh 20s · <a href="/adherence">adherence</a> · <a href="/api/runs">api</a></p>
{resources_strip()}</header>
{ladder}
{section("In progress", live, "live", "games still playing")}
{section("Completed", done, "done", f"{wins} win(s)")}
<script>{SORT_JS}</script>
</body></html>"""


def chart(
    checks: list[dict[str, Any]],
    key: str,
    color: str,
    width: int = 760,
    height: int = 180,
) -> str:
    values = [float(c.get(key) or 0) for c in checks]
    if len(values) < 2:
        return "<p class='muted'>not enough checkpoints</p>"
    lo, hi = min(values), max(values)
    span = hi - lo or 1.0
    step = width / (len(values) - 1)
    points = " ".join(
        f"{i * step:.1f},{height - 8 - (v - lo) / span * (height - 24):.1f}"
        for i, v in enumerate(values)
    )
    return (
        f'<svg class="chart" width="{width}" height="{height}" viewBox="0 0 {width} {height}">'
        f'<text x="4" y="12" fill="#94a3b8" font-size="10">{html.escape(key)} max {_fmt(hi)}</text>'
        f'<polyline fill="none" stroke="{color}" stroke-width="1.8" points="{points}"/>'
        "</svg>"
    )


def obs_panels(status: dict[str, Any]) -> str:
    if not status:
        return ""
    incoming = status.get("incoming", [])
    nations = status.get("bordering_nations", [])
    tribes = status.get("tribes_bordering", {})
    requests = status.get("alliance_requests", {})
    units = status.get("units", [])
    boats = status.get("boat_targets", [])
    rows = "".join(
        f"<tr><td>{html.escape(str(n.get('name')))}</td><td>{n.get('id')}</td>"
        f"<td>{_fmt(n.get('tiles'))}</td><td>{_fmt(n.get('troops'))}</td>"
        f"<td>{_fmt(n.get('incoming'))}</td></tr>"
        for n in nations
    )
    weakest = ", ".join(
        f"{t.get('id')} ({_fmt(t.get('troops'))}/{_fmt(t.get('tiles'))})"
        for t in tribes.get("weakest", [])
    )
    return f"""
    <section class="panel">
      <h2>Live observation</h2>
      <div class="stats big">
        <div><b>{_fmt(me_or(status, "max"))}</b><small>max troops</small></div>
        <div><b>{_fmt(sum(i.get("troops", 0) for i in incoming))}</b><small>incoming</small></div>
        <div><b>{len(status.get("alliances", []))}</b><small>allies</small></div>
        <div><b>{len(status.get("outgoing", []))}</b><small>outgoing</small></div>
        <div><b>{_fmt(status.get("tribes_alive", 0))}</b><small>tribes alive</small></div>
      </div>
      <p><b>Incoming:</b> {html.escape(", ".join(f"{i.get('from')} {_fmt(i.get('troops'))}" for i in incoming) or "none")}</p>
      <p><b>Bordering tribes:</b> {tribes.get("count", 0)} · weakest {html.escape(weakest or "none")}</p>
      <p><b>Alliance requests:</b> in {requests.get("incoming", [])} · out {requests.get("outgoing", [])}</p>
      <p><b>Alliances:</b> {html.escape(", ".join(str(a.get("id")) + (f" (expires {a.get('expires_in')})" if a.get("expires_in") is not None else "") for a in status.get("alliances", [])) or "none")}</p>
      <p><b>Units:</b> {html.escape(", ".join(f"{u.get('type')} L{u.get('level')}@{u.get('x')},{u.get('y')}" for u in units) or "none")}</p>
      <p><b>Boat targets:</b> {html.escape(", ".join(f"{b.get('owner')}@{b.get('x')},{b.get('y')}" for b in boats) or "none")}</p>
      <table><thead><tr><th>nation</th><th>id</th><th>tiles</th><th>troops</th><th>incoming</th></tr></thead>
      <tbody>{rows}</tbody></table>
    </section>"""


def me_or(status: dict[str, Any], key: str) -> Any:
    return (status.get("me") or {}).get(key, 0)


def compute_rule_report(run_name: str) -> dict[str, Any] | None:
    if _rules_load_run is None or _rules_report is None:
        return None
    try:
        game = _rules_load_run(RUNS_DIR / run_name)
    except Exception:  # a malformed run must not break the page
        return None
    return _rules_report(game) if game is not None else None


def rules_panel(report: dict[str, Any] | None) -> str:
    if not report:
        return (
            '<section class="panel"><h2>Rule adherence</h2>'
            '<p class="muted">Not scored yet - run '
            "<code>uv run python scripts/check_rules.py --run runs/&lt;name&gt;</code>."
            "</p></section>"
        )
    rows = "".join(
        f"<tr><td>{html.escape(str(r.get('rule')))}</td>"
        f'<td class="st {html.escape(str(r.get("status")).lower().replace("/", ""))}">'
        f"{html.escape(str(r.get('status')))}</td>"
        f"<td>{html.escape(str(r.get('evidence')))}</td></tr>"
        for r in report.get("rules", [])
    )
    summary = report.get("summary") or {}
    chips = " ".join(
        f'<span class="badge {key.lower().replace("/", "")}">{key} {value}</span>'
        for key, value in summary.items()
    )
    return f"""
    <section class="panel"><h2>Rule adherence {chips}</h2>
    <table><thead><tr><th>rule</th><th>status</th><th>evidence</th></tr></thead>
    <tbody>{rows}</tbody></table></section>"""


def actions_panel(actions: list[dict[str, Any]]) -> str:
    if not actions:
        return ""
    rows = "".join(
        f"<tr><td>{a.get('decision')}</td><td>{html.escape(json.dumps(a.get('ops')))}</td></tr>"
        for a in actions[::-1]
    )
    return f"""
    <section class="panel"><h2>Action log (latest 30)</h2>
    <table><thead><tr><th>dec</th><th>ops</th></tr></thead><tbody>{rows}</tbody></table>
    </section>"""


def summary_block(run: dict[str, Any]) -> str:
    path = RUNS_DIR / run["name"] / "SUMMARY.md"
    if not path.is_file():
        return ""
    text = path.read_text(encoding="utf-8")
    return (
        '<details class="summary"><summary>Post-game summary</summary>'
        f"<pre>{html.escape(text)}</pre></details>"
    )


def run_page(run: dict[str, Any]) -> str:
    status = run["status"]
    checks = run["checkpoints"]
    me = status.get("me", {})
    if run["latest_grid"]:
        grid_setup = (
            f"const GRID_URL={json.dumps(f'/run/{run["name"]}/grid/{run["latest_grid"]}')};"
            " const GRID_DATA=null;"
        )
    elif run.get("event_grid"):
        grid_setup = (
            f"const GRID_URL=null; const GRID_DATA={json.dumps(run['event_grid'])};"
        )
    else:
        grid_setup = ""
    rows = "\n".join(
        f"<tr><td>{c.get('decision')}</td><td>{_fmt(c.get('tick'))}</td>"
        f"<td>{_fmt(c.get('tiles'))}</td><td>{_fmt(c.get('troops'))}</td>"
        f"<td>{_fmt(c.get('gold'))}</td><td>{_fmt(c.get('incoming'))}</td>"
        f"<td>{_fmt(c.get('nations_alive'))}</td><td>{_fmt(c.get('tribes_alive'))}</td>"
        f"<td>{html.escape(str(c.get('winner') or ''))}</td></tr>"
        for c in checks[-40:][::-1]
    )
    meta = run["meta"]
    state, state_label = run_state(run)
    watch = '<a class="button" href="#live">spectate</a>' if state == "live" else ""
    return f"""<!doctype html>
<html><head><meta charset="utf-8"><title>{html.escape(run["name"])}</title>
<meta http-equiv="refresh" content="20">
<style>{CSS}</style></head>
<body>
<header><p><a href="/">← all runs</a> · <a href="/adherence">adherence</a></p>
<h1>{html.escape(run["name"])} <span class="badge {state}">{html.escape(state_label)}</span></h1>
<p class="sub">{html.escape(json.dumps(meta))}</p>
{f'<p class="hyp"><b>Hypothesis:</b> {html.escape(str(meta.get("hypothesis")))}</p>' if meta.get("hypothesis") else ""}
{summary_block(run)}</header>
<main>
<section class="panel" id="live">
<h2>Current {watch}</h2>
<div class="stats big">
<div><b>{_fmt(me.get("tiles", 0))}</b><small>tiles</small></div>
<div><b>{_fmt(me.get("troops", 0))}</b><small>troops</small></div>
<div><b>{_fmt(me.get("max", 0))}</b><small>max</small></div>
<div><b>{_fmt(me.get("gold", 0))}</b><small>gold</small></div>
<div><b>{_fmt(status.get("tick", 0))}</b><small>tick</small></div>
<div><b>{_fmt(status.get("nations_alive", 0))}</b><small>nations</small></div>
</div>
{chart(checks, "tiles", "#4ade80")}
{chart(checks, "troops", "#60a5fa")}
{chart(checks, "gold", "#fbbf24")}
</section>
{obs_panels(status)}
<section class="panel">
<h2>Map</h2>
{f'<canvas id="map" width="1000" height="500"></canvas><script>{grid_setup}</script>' if grid_setup else '<p class="muted">No ownership map was captured for this run.</p>'}
</section>
{replay_section(run)}
{rules_panel(run.get("rule_report") or compute_rule_report(run["name"]))}
{actions_panel(run.get("actions", []))}
<section class="panel">
<h2>Checkpoints</h2>
<table><thead><tr><th>dec</th><th>tick</th><th>tiles</th><th>troops</th><th>gold</th><th>incoming</th><th>nations</th><th>tribes</th><th>winner</th></tr></thead>
<tbody>{rows}</tbody></table>
</section>
</main>
<script>{MAP_JS}</script>
</body></html>"""


SORT_JS = """
function sortBlock(block) {
  const grid = document.querySelector(`main.grid[data-block="${block}"]`);
  const select = document.querySelector(`select[data-block="${block}"]`);
  const button = document.querySelector(`button.dir[data-block="${block}"]`);
  if (!grid || !select || !button) return;
  const key = select.value;
  const dir = button.dataset.dir === 'asc' ? 1 : -1;
  const cards = Array.from(grid.querySelectorAll('.card'));
  cards.sort((a, b) => dir * (Number(a.dataset[key]) - Number(b.dataset[key])));
  cards.forEach((card) => grid.appendChild(card));
  localStorage.setItem(`sort-${block}`, JSON.stringify({ key, dir: button.dataset.dir }));
}
const hideEmpty = document.getElementById('hide-empty');
function applyEmptyFilter() {
  const on = hideEmpty ? hideEmpty.checked : false;
  let shown = 0;
  document.querySelectorAll('main.grid[data-block="done"] .card').forEach((card) => {
    const tick = Number(card.dataset.tick || 0);
    const empty = card.dataset.empty === '1';
    const hide = on && (tick === 0 || empty);
    card.style.display = hide ? 'none' : '';
    if (!hide) shown += 1;
  });
  const counter = document.querySelector('.divider-count[data-block="done"]');
  if (counter) counter.textContent = String(shown);
}
if (hideEmpty) {
  hideEmpty.addEventListener('change', applyEmptyFilter);
  applyEmptyFilter();
}
for (const block of ['live', 'done']) {
  const select = document.querySelector(`select[data-block="${block}"]`);
  const button = document.querySelector(`button.dir[data-block="${block}"]`);
  if (!select || !button) continue;
  try {
    const saved = JSON.parse(localStorage.getItem(`sort-${block}`) || 'null');
    if (saved) {
      select.value = saved.key;
      button.dataset.dir = saved.dir;
      button.textContent = saved.dir === 'asc' ? '↑' : '↓';
    }
  } catch (e) {}
  select.addEventListener('change', () => sortBlock(block));
  button.addEventListener('click', () => {
    button.dataset.dir = button.dataset.dir === 'asc' ? 'desc' : 'asc';
    button.textContent = button.dataset.dir === 'asc' ? '↑' : '↓';
    sortBlock(block);
  });
  sortBlock(block);
}
"""


MAP_JS = """
async function draw() {
  let grid = typeof GRID_DATA !== 'undefined' ? GRID_DATA : null;
  if (!grid) {
    if (typeof GRID_URL === 'undefined' || !GRID_URL) return;
    grid = await (await fetch(GRID_URL)).json();
  }
  const canvas = document.getElementById('map');
  if (!canvas) return;
  const ctx = canvas.getContext('2d');
  const cols = grid.cols, rows = grid.rows;
  const cw = canvas.width / cols, ch = canvas.height / rows;
  let cells = [], s = grid.cells, i = 0;
  while (i < s.length) {
    const ch2 = s[i++]; let j = i;
    while (j < s.length && s[j] >= '0' && s[j] <= '9') j++;
    const n = j > i ? parseInt(s.slice(i, j), 10) : 1;
    for (let k = 0; k < n; k++) cells.push(ch2);
    i = j;
  }
  const color = (id) => {
    if (id === 'water') return '#0b1220';
    if (id === 'land') return '#334155';
    if (id === 'human') return '#22c55e';
    if (id === 'tribe') return '#b91c1c';
    let h = 0; for (const c of id) h = (h * 31 + c.charCodeAt(0)) >>> 0;
    const hue = h % 360;
    return `hsl(${hue} 70% 55%)`;
  };
  const legend = grid.legend;
  for (let r = 0; r < rows; r++) {
    for (let c = 0; c < cols; c++) {
      const ch2 = cells[r * cols + c];
      if (ch2 === undefined) continue;
      ctx.fillStyle = color(legend[ch2] || 'land');
      ctx.fillRect(c * cw, r * ch, Math.ceil(cw), Math.ceil(ch));
    }
  }
}
draw();
"""

CSS = """
:root { color-scheme: dark; }
body { margin:0; font: 14px/1.5 -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif;
       background:#0b1220; color:#e2e8f0; }
header { padding: 24px 28px 8px; }
h1 { margin: 0 0 4px; font-size: 22px; } h2 { margin: 0 0 12px; font-size: 16px; }
a { color: #93c5fd; text-decoration: none; }
.sub { color:#94a3b8; margin: 0; }
.muted { color:#64748b; }
.grid { display:grid; grid-template-columns: repeat(auto-fill, minmax(340px, 1fr));
        gap:16px; padding: 16px 28px 40px; }
.card { display:block; background:#111a2e; border:1px solid #1e293b; border-radius:12px;
        padding:16px; color:inherit; transition: border-color .15s; }
.card:hover { border-color:#3b82f6; }
.card-head { display:flex; justify-content:space-between; align-items:center; gap:8px; }
.card-head h2 { margin:0; font-size:15px; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
.chips { display:flex; flex-wrap:wrap; gap:6px; margin:10px 0; }
.chips span { background:#1e293b; color:#cbd5e1; border-radius:999px; padding:2px 9px; font-size:11px; }
.stats { display:grid; grid-template-columns: repeat(6, 1fr); gap:8px; margin:8px 0; }
.stats.big { grid-template-columns: repeat(6, 1fr); max-width: 760px; }
.stats div { display:flex; flex-direction:column; }
.stats b { font-size:15px; } .stats small { color:#64748b; font-size:10px; text-transform:uppercase; letter-spacing:.04em; }
.badge { font-size:10px; text-transform:uppercase; letter-spacing:.06em; border-radius:999px; padding:2px 8px; }
.badge.live { background:#052e16; color:#4ade80; border:1px solid #166534; }
.badge.win { background:#422006; color:#fbbf24; border:1px solid #92400e; }
.badge.lost { background:#450a0a; color:#f87171; border:1px solid #7f1d1d; }
.badge.failed { background:#451a03; color:#fb923c; border:1px solid #7c2d12; }
.badge.idle { background:#1e293b; color:#94a3b8; border:1px solid #334155; }
.badge.pass { background:#052e16; color:#4ade80; border:1px solid #166534; }
.badge.fail { background:#450a0a; color:#f87171; border:1px solid #7f1d1d; }
.badge.na { background:#1e293b; color:#94a3b8; border:1px solid #334155; }
td.st.pass { color:#4ade80; } td.st.fail { color:#f87171; } td.st.na { color:#94a3b8; }
main.panel, section.panel { background:#111a2e; border:1px solid #1e293b; border-radius:12px;
        padding:18px; margin:0 28px 18px; }
table { width:100%; border-collapse:collapse; font-size:12px; }
th, td { text-align:right; padding:4px 8px; border-bottom:1px solid #1e293b; }
th:first-child, td:first-child { text-align:left; }
th { color:#64748b; font-weight:600; }
.chart { display:block; margin:8px 0; background:#0b1220; border-radius:8px; }
canvas { width:100%; height:auto; border-radius:8px; background:#0b1220; }
.replay { width:100%; height:640px; border:0; border-radius:8px; background:#000; }
.button { display:inline-block; background:#1d4ed8; color:#fff; padding:3px 10px;
          border-radius:6px; font-size:12px; }
h2 .button { margin-left:8px; vertical-align:middle; }
code { background:#0b1220; padding:1px 5px; border-radius:4px; }
.foot { color:#64748b; font-size:11px; }
.dates { color:#64748b; font-size:11px; margin-top:4px; }
.card-hyp { color:#94a3b8; font-size:11px; font-style:italic; margin:6px 0 2px; }
.hyp { color:#cbd5e1; font-size:13px; margin:6px 0 0; }
details.summary { margin:10px 0 0; color:#94a3b8; }
details.summary pre { white-space:pre-wrap; background:#111a2e; border:1px solid #1e293b;
        border-radius:8px; padding:12px; font-size:12px; }
.sort { display:flex; align-items:center; gap:6px; font-size:11px;
        text-transform:none; letter-spacing:0; font-weight:400; color:#94a3b8; }
.sort select, .sort .dir { background:#0b1220; color:#cbd5e1; border:1px solid #334155;
        border-radius:6px; padding:2px 6px; font-size:11px; }
.sort .dir { cursor:pointer; }
table.matrix td, table.matrix th { text-align:center; }
td.good { color:#4ade80; } td.mid { color:#fbbf24; } td.bad { color:#f87171; }
td.na { color:#64748b; }
td small { opacity:.7; }
.divider { display:flex; align-items:center; gap:18px; margin:20px 28px 0;
           padding:16px 24px; border-radius:12px; text-transform:uppercase;
           letter-spacing:.06em; font-weight:700; }
.divider.live { background:linear-gradient(90deg,#052e16 0%,#0b1220 70%);
                border:1px solid #166534; color:#4ade80; }
.divider.done { background:linear-gradient(90deg,#1e1b4b 0%,#0b1220 70%);
                border:1px solid #3730a3; color:#a5b4fc; }
.divider-title { font-size:22px; }
.divider-detail { font-size:12px; opacity:.75; font-weight:400; text-transform:none;
                  letter-spacing:0; }
.divider-count { margin-left:auto; font-size:30px; line-height:1; }
.resources { display:flex; flex-wrap:wrap; gap:8px; margin:10px 0 0; }
.res { background:#111a2e; border:1px solid #1e293b; border-radius:8px;
       padding:4px 10px; font-size:12px; color:#94a3b8; }
.res b { color:#e2e8f0; margin-right:4px; }
.progress { background:#111a2e; border:1px solid #1e293b; border-radius:12px;
            padding:18px; margin:0 28px 8px; }
.progress h2 small { color:#64748b; font-weight:400; }
.ladder { list-style:none; margin:0; padding:0; display:grid;
          grid-template-columns: repeat(auto-fill, minmax(340px, 1fr)); gap:6px 18px; }
.step { display:flex; gap:8px; align-items:baseline; padding:4px 6px;
        border-radius:6px; color:#cbd5e1; font-size:12px; }
.step .mark { width:16px; text-align:center; color:#475569; }
.step.done .mark { color:#22c55e; } .step.done .lbl { color:#86efac; }
.step.active .mark { color:#fbbf24; } .step.failed .mark { color:#ef4444; }
.step .ev { color:#64748b; font-size:11px; }
.step .note { color:#94a3b8; font-size:11px; font-style:italic; }
"""


class Handler(BaseHTTPRequestHandler):
    runs_dir = RUNS_DIR
    server_version = "OpenFrontDashboard/1.0"

    def _send(
        self,
        body: str | bytes,
        status: int = 200,
        ctype: str = "text/html; charset=utf-8",
        cors: bool = False,
    ) -> None:
        data = body.encode("utf-8") if isinstance(body, str) else body
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        if cors:
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def _proxy_replay(self, path: str) -> None:
        """Forward the client's archive API (/game/<id>) to the replay server.

        The vendored client in dev asks ``http://localhost:8787`` for archived
        records; serving them from the dashboard port keeps one URL for the
        user and avoids the red "not found" box.
        """
        try:
            with urllib.request.urlopen(REPLAY_UPSTREAM + path, timeout=3) as response:
                self._send(
                    response.read(),
                    status=response.status,
                    ctype=response.headers.get_content_type(),
                    cors=True,
                )
        except urllib.error.HTTPError as error:
            self._send(b"", status=error.code, ctype="text/plain", cors=True)
        except OSError:
            self._send(
                b"replay archive is not running (serve_replays on :3001)",
                status=503,
                ctype="text/plain",
                cors=True,
            )

    def do_OPTIONS(self) -> None:  # noqa: N802 (http.server API)
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Access-Control-Allow-Methods", "GET, OPTIONS")
        self.end_headers()

    def do_GET(self) -> None:  # noqa: N802 (http.server API)
        path = self.path.split("?")[0]
        if path.startswith("/game/"):
            self._proxy_replay(path)
            return
        runs = discover(self.runs_dir)
        if path == "/":
            self._send(landing(runs))
            return
        if path == "/adherence":
            self._send(adherence_page(runs))
            return
        if path == "/api/runs":
            slim = [
                {
                    "name": r["name"],
                    "meta": r["meta"],
                    "status": r["status"],
                    "decisions": r["plan_decisions"],
                }
                for r in runs
            ]
            self._send(json.dumps(slim, indent=1), ctype="application/json")
            return
        if path == "/health":
            self._send("ok", ctype="text/plain")
            return
        parts = path.strip("/").split("/")
        if len(parts) >= 2 and parts[0] == "run":
            run = next((r for r in runs if r["name"] == parts[1]), None)
            if run is None:
                self._send("<h1>unknown run</h1>", status=404)
                return
            if len(parts) == 2:
                self._send(run_page(run))
                return
            if len(parts) == 4 and parts[2] == "grid":
                grid = (self.runs_dir / run["name"] / "grids" / parts[3]).resolve()
                if grid.is_file() and grid.parent.name == "grids":
                    self._send(grid.read_bytes(), ctype="application/json")
                    return
        self._send("<h1>not found</h1>", status=404)

    def log_message(self, format: str, *args: object) -> None:
        log.debug(format, *args)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--runs", default="runs")
    parser.add_argument("--port", type=int, default=8787)
    parser.add_argument("--client-port", type=int, default=9000)
    parser.add_argument("--host", default="127.0.0.1")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    Handler.runs_dir = Path(args.runs)
    global CLIENT_PORT
    CLIENT_PORT = args.client_port
    server = ThreadingHTTPServer((args.host, args.port), Handler)
    log.info("dashboard on http://%s:%s", args.host, args.port)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
