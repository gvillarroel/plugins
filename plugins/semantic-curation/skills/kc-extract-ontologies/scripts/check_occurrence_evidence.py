# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Replay event claims against identified records in one pinned, reviewed JSON passage."""

import argparse
import hashlib
import json
from pathlib import Path


def records(text):
    """Accept a JSON array of objects or a stream of adjacent JSON objects."""
    decoder = json.JSONDecoder()
    rest = text.strip()
    events = []
    while rest:
        value, end = decoder.raw_decode(rest)
        rest = rest[end:].lstrip()
        if isinstance(value, list):
            if rest or events:
                raise ValueError("Supply one JSON array or a stream of JSON objects.")
            events.extend(value)
        else:
            events.append(value)
    if not events or any(not isinstance(event, dict) for event in events):
        raise ValueError("The selected passage must contain JSON event objects.")
    return events


def matches(event, fields):
    for path, wanted in fields.items():
        value = event
        for key in path.split("."):
            if not isinstance(value, dict) or key not in value:
                return False
            value = value[key]
        if type(value) is not type(wanted) or value != wanted:
            return False
    return True


def verify(capture, review):
    if any(capture[k] != review[k] for k in ("domain_id", "source_id", "sha256")):
        raise ValueError(
            "The review must identify the same domain and captured source."
        )
    text = "\n\n".join(p["text"] for p in capture["passages"])
    if hashlib.sha256(text.encode()).hexdigest() != review["sha256"]:
        raise ValueError("Captured text differs from the pinned digest.")
    passages = {p["locator"]: p["text"] for p in capture["passages"]}
    if len(passages) != len(capture["passages"]):
        raise ValueError("Capture locators must be unique.")
    scope = review["scope"]
    label = scope["kind"]
    if (
        label not in {"example", "run"}
        or not scope["quote"].strip()
        or scope["quote"] not in passages[scope["locator"]]
    ):
        raise ValueError("Identify the example or run with an exact scope quotation.")
    events = records(passages[review["events_locator"]])
    event_field = review["event_field"]
    item_field = review["item_id_field"]
    identity = [event_field, item_field]
    run_fields = {}
    if label == "run":
        if (
            not isinstance(scope["run_id"], str)
            or not scope["run_id"].strip()
            or scope["run_id"] not in scope["quote"]
        ):
            raise ValueError("An observed run needs a cited run identifier.")
        run_fields[scope["run_id_field"]] = scope["run_id"]
        identity.append(scope["run_id_field"])
    if not all(isinstance(path, str) and path.strip() for path in identity) or len(
        set(identity)
    ) != len(identity):
        raise ValueError("Use distinct nonempty event, item and run field paths.")
    seen = set()
    results = []
    for claim in review["claims"]:
        if claim["id"] in seen or not all(
            isinstance(claim[k], str) and claim[k].strip()
            for k in ("id", "event", "item_id")
        ):
            raise ValueError(
                "Each claim needs a distinct ID, an event name and an item identifier."
            )
        seen.add(claim["id"])
        additional = claim.get("fields", {})
        if set(additional).intersection(identity):
            raise ValueError(
                "Additional conditions cannot override the event or identity fields."
            )
        conditions = {
            event_field: claim["event"],
            item_field: claim["item_id"],
            **run_fields,
            **additional,
        }
        indexes = [i for i, event in enumerate(events) if matches(event, conditions)]
        observed = label + "_event" if indexes else "unknown"
        expected = claim["expected"]
        if expected not in {"example_event", "run_event", "unknown"}:
            raise ValueError(
                "Expected outcomes are example_event, run_event and unknown."
            )
        results.append(
            {
                "id": claim["id"],
                "expected": expected,
                "observed": observed,
                "matching_records": indexes,
                "passed": expected == observed,
            }
        )
    if not results:
        raise ValueError("Supply at least one occurrence claim.")
    return {
        "domain_id": review["domain_id"],
        "source_id": review["source_id"],
        "sha256": review["sha256"],
        "events_locator": review["events_locator"],
        "scope": scope,
        "results": results,
        "passed": all(r["passed"] for r in results),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("capture", type=Path)
    parser.add_argument("review", type=Path)
    args = parser.parse_args()
    try:
        result = verify(
            json.loads(args.capture.read_bytes()), json.loads(args.review.read_bytes())
        )
    except (OSError, KeyError, TypeError, ValueError) as error:
        parser.exit(2, f"{error}\n")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
