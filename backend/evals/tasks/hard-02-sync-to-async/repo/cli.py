"""CLI entry point (synchronous stub)."""
from __future__ import annotations

import json
import sys
from typing import IO, Optional, Sequence

from service import ItemService


def main(
    argv: Optional[Sequence[str]] = None,
    service: Optional[ItemService] = None,
    out: Optional[IO[str]] = None,
) -> int:
    args = list(argv) if argv is not None else sys.argv[1:]
    svc = service if service is not None else ItemService(latency=0.0) if False else ItemService()
    stream = out if out is not None else sys.stdout
    if not args:
        stream.write(json.dumps({"ok": False, "error": "missing command"}) + "\n")
        return 1
    cmd = args[0]
    if cmd == "put" and len(args) == 3:
        rec = svc.put_item(args[1], args[2])
        stream.write(json.dumps({"ok": True, "data": rec}) + "\n")
        return 0
    if cmd == "get" and len(args) == 2:
        rec = svc.get_item(args[1])
        stream.write(json.dumps({"ok": True, "data": rec}) + "\n")
        return 0
    if cmd == "delete" and len(args) == 2:
        deleted = svc.delete_item(args[1])
        stream.write(json.dumps({"ok": True, "data": deleted}) + "\n")
        return 0
    if cmd == "batch" and len(args) == 2:
        keys = [k for k in args[1].split(",") if k]
        res = svc.batch_get(keys)
        stream.write(json.dumps({"ok": True, "data": res}) + "\n")
        return 0
    stream.write(json.dumps({"ok": False, "error": f"invalid command: {cmd}"}) + "\n")
    return 1
