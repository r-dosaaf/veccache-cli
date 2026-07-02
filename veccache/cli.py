"""Command line front end for the vector response cache."""

from __future__ import annotations

import argparse
import json
import sys

from .store import VectorCache, content_hash


def parse_vector(raw: str) -> tuple[float, ...]:
    """Turn ``0.1,0.2,0.3`` (or space separated) into a float tuple."""
    cleaned = raw.replace(";", ",").replace(" ", ",")
    parts = [part for part in cleaned.split(",") if part]
    if not parts:
        raise ValueError("vector must contain at least one number")
    return tuple(float(part) for part in parts)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="veccache",
        description="Cache text-to-vector responses in SQLite.",
    )
    parser.add_argument("--db", default="cache.db", help="path to the SQLite file")
    sub = parser.add_subparsers(dest="command", required=True)

    get_cmd = sub.add_parser("get", help="look up a cached vector")
    get_cmd.add_argument("text")
    get_cmd.add_argument("--model", default="default")
    get_cmd.add_argument(
        "--miss-ok",
        action="store_true",
        help="exit 0 and print hit=false on a miss",
    )

    put_cmd = sub.add_parser("put", help="insert or replace a vector")
    put_cmd.add_argument("text")
    put_cmd.add_argument("--vector", required=True, help="comma separated floats")
    put_cmd.add_argument("--model", default="default")

    sub.add_parser("stats", help="entry counts and the oldest timestamp")

    prune_cmd = sub.add_parser("prune", help="drop entries by age or by count")
    prune_cmd.add_argument("--older-than", type=float, default=None, help="seconds since creation")
    prune_cmd.add_argument("--max-entries", type=int, default=None, help="keep the N newest entries")
    return parser


def cmd_get(cache: VectorCache, args: argparse.Namespace) -> int:
    entry = cache.get(args.text, model=args.model)
    if entry is None:
        if args.miss_ok:
            payload = {
                "hit": False,
                "key": content_hash(args.text, args.model),
                "model": args.model,
            }
            print(json.dumps(payload, sort_keys=True))
            return 0
        print("cache miss", file=sys.stderr)
        return 1
    payload = entry.as_dict()
    payload["hit"] = True
    print(json.dumps(payload, sort_keys=True))
    return 0


def cmd_put(cache: VectorCache, args: argparse.Namespace) -> int:
    entry = cache.put(args.text, parse_vector(args.vector), model=args.model)
    payload = entry.as_dict()
    payload["hit"] = False
    payload["stored"] = True
    print(json.dumps(payload, sort_keys=True))
    return 0


def cmd_stats(cache: VectorCache, args: argparse.Namespace) -> int:
    print(json.dumps(cache.stats(), sort_keys=True))
    return 0


def cmd_prune(cache: VectorCache, args: argparse.Namespace) -> int:
    if args.older_than is None and args.max_entries is None:
        print("prune needs --older-than or --max-entries", file=sys.stderr)
        return 2
    removed = cache.prune(older_than=args.older_than, max_entries=args.max_entries)
    print(json.dumps({"removed": removed}, sort_keys=True))
    return 0


HANDLERS = {"get": cmd_get, "put": cmd_put, "stats": cmd_stats, "prune": cmd_prune}


def main(argv=None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        with VectorCache(args.db) as cache:
            return HANDLERS[args.command](cache, args)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
