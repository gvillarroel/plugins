"""File/stdin interface for agents and CI. The MCP server accepts only inline data."""

import argparse
import json
import sys
from pathlib import Path

from engine import analyze, export
from model import Draft, Query, Spec, generate


def unique_keys(items):
    result = {}
    for name, value in items:
        if name in result:
            raise ValueError(f"duplicate JSON key: {name}")
        result[name] = value
    return result


def load(path):
    with (sys.stdin.buffer if path == "-" else Path(path).open("rb")) as stream:
        data = stream.read(256 * 1024 + 1)
    if len(data) > 256 * 1024:
        raise ValueError("input exceeds 256 KiB")
    return json.loads(data.decode("utf-8-sig"), object_pairs_hook=unique_keys)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("schema").add_argument("kind", choices=["draft", "spec"])
    for name in ["generate", "validate", "query", "trace", "export"]:
        command = commands.add_parser(name)
        command.add_argument("file", help="UTF-8 JSON file, or - for stdin")
        if name == "query":
            command.add_argument("expect", choices=["possible", "impossible", "entailed"])
            command.add_argument("expr")
            command.add_argument("--when", default="True")
        elif name == "trace":
            command.add_argument("--max-steps", type=int, default=6)
        elif name == "export":
            command.add_argument("target", choices=["smt2", "quint", "dafny"])
    args = parser.parse_args()
    try:
        if args.command == "schema":
            result = (Draft if args.kind == "draft" else Spec).model_json_schema()
        elif args.command == "generate":
            result = generate(Draft.model_validate(load(args.file))).model_dump(exclude_none=True)
        else:
            spec = Spec.model_validate(load(args.file))
            if args.command == "export":
                print(export(spec, args.target), end="")
                return 0
            extra = []
            if args.command == "query":
                extra = [Query(expect=args.expect, expr=args.expr, when=args.when)]
            if args.command == "trace":
                extra = [args.max_steps]
            result = analyze(spec, args.command, *extra)
        print(json.dumps(result, indent=2, ensure_ascii=False))
        status = result.get("status")
        if status == "inconclusive":
            return 3
        return int(status in {"inconsistent", "failed", "vacuous", "violation"})
    except (OSError, ValueError, RecursionError) as exc:
        print(json.dumps({"status": "invalid", "error": str(exc)[:2000]}), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
