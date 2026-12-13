"""Client for scripts/game_daemon.py: send one JSON command, print the reply.

    uv run python scripts/game_cmd.py --socket /tmp/of.sock '{"cmd":"observe"}'
    echo '{"cmd":"advance","decisions":1,"ops":[...]}' | uv run python scripts/game_cmd.py --socket /tmp/of.sock

Exit code is 0 when the daemon replies ``ok: true``, 1 otherwise.
"""

from __future__ import annotations

import argparse
import json
import socket
import sys


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--socket", required=True)
    parser.add_argument("--field", default=None, help="print only this reply key")
    parser.add_argument("--raw", action="store_true", help="no pretty indentation")
    parser.add_argument("command", nargs="?", default=None)
    args = parser.parse_args(argv)
    text = args.command if args.command is not None else sys.stdin.read()
    request = json.loads(text)
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
        client.connect(args.socket)
        client.sendall((json.dumps(request) + "\n").encode("utf-8"))
        data = b""
        while not data.endswith(b"\n"):
            chunk = client.recv(1 << 20)
            if not chunk:
                break
            data += chunk
    reply = json.loads(data.decode("utf-8"))
    out = reply if args.field is None else reply.get(args.field)
    if args.raw:
        print(json.dumps(out))
    else:
        print(json.dumps(out, indent=1, sort_keys=False))
    return 0 if reply.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
