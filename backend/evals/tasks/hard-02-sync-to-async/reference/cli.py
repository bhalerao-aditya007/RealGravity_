"""Async CLI entry point with sync wrapper (reference solution)."""
from __future__ import annotations

import json
import sys
from typing import IO, Optional, Sequence

from service import ItemService
from utils import run_sync


async def amain(
    argv: Optional[Sequence[str]] = None,
    service: Optional[ItemService] = None,
    out: Optional[IO[str]] = None,
) -> int:
    args = list(argv) if argv is not None else sys.argv[1:]
    svc = service if service is not None else ItemService()
    stream = out if out is not None else sys.stdout
    if not args:
        stream.write(json.dumps({"ok": False, "error": "missing command"}) + "\n")
        return 1
    cmd = args[0]
    if cmd == "put" and len(args) == 3:
        rec = await svc.aput_item(args[1], args[2])
        stream.write(json.dumps({"ok": True, "data": rec}) + "\n")
        return 0
    if cmd == "get" and len(args) == 2:
        rec = await svc.aget_item(args[1])
        stream.write(json.dumps({"ok": True, "data": rec}) + "\n")
        return 0
    if cmd == "delete" and len(args) == 2:
        deleted = await svc.adelete_item(args[1])
        stream.write(json.dumps({"ok": True, "data": deleted}) + "\n")
        return 0
    if cmd == "batch" and len(args) == 2:
        keys = [k for k in args[1].split(",") if k]
        res = await svc.abatch_get(keys)
        stream.write(json.dumps({"ok": True, "data": res}) + "\n")
        return 0
    if cmd == "warm" and len(args) == 2:
        from jobs import JobRunner

        keys = [k for k in args[1].split(",") if k]
        res = await JobRunner(svc).awarm_cache(keys)
        stream.write(json.dumps({"ok": True, "data": res}) + "\n")
        return 0
    stream.write(json.dumps({"ok": False, "error": f"invalid command: {cmd}"}) + "\n")
    return 1


def main(
    argv: Optional[Sequence[str]] = None,
    service: Optional[ItemService] = None,
    out: Optional[IO[str]] = None,
) -> int:
    return run_sync(amain(argv=argv, service=service, out=out))
