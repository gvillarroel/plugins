"""Supply finite typed operation output to a host Television source or preview."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _runtime import module

KnowledgeOperations = module("openwiki_operations").KnowledgeOperations
KnowledgeError = module("errors").KnowledgeError
load_host_profiles = module("openwiki_skill").load_host_profiles


def complete_result(operations, result):
    """Join character ranges and verify the UTF-8 digest before rendering evidence."""
    if not isinstance(result, dict) or "result_id" not in result:
        return result
    identity = result["result_id"]
    result_format = result.get("result_format")
    size = result.get("characters")
    if not isinstance(identity, str) or result_format not in ("text", "json") or type(size) is not int or size < 0:
        raise KnowledgeError("Invalid result metadata")
    fragments = []
    offset = 0
    while True:
        if (not isinstance(result, dict) or type(result.get("offset")) is not int
                or result["offset"] != offset or result.get("characters") != size
                or result.get("id" if offset else "result_id") != identity
                or "next_offset" not in result or not isinstance(result.get("text"), str)):
            raise KnowledgeError("Unexpected result fragment")
        fragment = result["text"]
        fragments.append(fragment)
        offset += len(fragment)
        if result["next_offset"] is None:
            if offset != size:
                raise KnowledgeError("Incomplete result")
            break
        if (not fragment or offset >= size or type(result["next_offset"]) is not int
                or result["next_offset"] != offset):
            raise KnowledgeError("Invalid result continuation")
        result = operations.call_tool("knowledge_read_result", {"id": identity, "offset": offset})
    text = "".join(fragments)
    if hashlib.sha256(text.encode("utf-8")).hexdigest() != identity:
        raise KnowledgeError("Result digest mismatch")
    return json.loads(text) if result_format == "json" else text


def main() -> int:
    """Render only cataloged operations and their typed parameters, without shell dispatch."""
    sys.stdout.reconfigure(encoding="utf-8", errors="strict", newline="\n")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--store", type=Path, required=True)
    parser.add_argument("--io-root", type=Path, required=True)
    parser.add_argument("--operation", required=True)
    parser.add_argument("--parameters-json", default="{}")
    parser.add_argument("--format", choices=["json", "television", "television-preview"], default="json")
    parser.add_argument("--entry")
    parser.add_argument("--allow-writes", action="store_true")
    parser.add_argument("--allow-desktop-actions", action="store_true")
    parser.add_argument("--profiles", type=Path)
    args = parser.parse_args()
    try:
        operations = KnowledgeOperations(args.store, io_root=args.io_root, allow_writes=args.allow_writes,
                                         allow_desktop_actions=args.allow_desktop_actions,
                                         **load_host_profiles(args.profiles, args.io_root))
        parameters = json.loads(args.parameters_json)
        if not isinstance(parameters, dict) or args.operation not in operations.catalog:
            raise KnowledgeError("Invalid typed operation")
        properties = operations.catalog[args.operation]["schema"]["properties"]
        if "format" in properties:
            parameters["format"] = args.format
        if args.entry is not None:
            parameters["entry"] = args.entry
        arguments = {"operation": args.operation, "parameters": parameters}
        mutates = operations.catalog[args.operation]["mutates"]
        if mutates:
            arguments["write_intent"] = args.operation
        result = operations.call_tool("knowledge_change" if mutates else "knowledge_query", arguments)
        result = complete_result(operations, result)
    except (KnowledgeError, OSError, ValueError, TypeError):
        print("Typed operation failed or is unavailable under the host policy.", file=sys.stderr)
        return 1
    print(result if isinstance(result, str) else json.dumps(result, ensure_ascii=False, default=str))
    return 1 if isinstance(result, dict) and (result.get("isError") or result.get("failed")) else 0


if __name__ == "__main__":
    raise SystemExit(main())
