"""Compare or extract a schema-review example from an identified Knowledge Catalog topic ZIP."""

import argparse
import hashlib
import io
import json
import os
import sys
from pathlib import Path
from tempfile import NamedTemporaryFile
from zipfile import BadZipFile, ZipFile


def sha(data):
    return hashlib.sha256(data).hexdigest()


def extract(archive, domain, topic, revision, expected_hash):
    raw = archive.read_bytes()
    if sha(raw) != expected_hash:
        raise ValueError("The topic archive has a different SHA-256.")
    with ZipFile(io.BytesIO(raw)) as z:
        if len(set(z.namelist())) != len(z.namelist()):
            raise ValueError("The archive contains duplicate member names.")
        analysis = json.loads(z.read("analysis.json"))
        validation = json.loads(z.read("schema-validation.json"))
        for obj in (analysis, validation):
            if (obj["domain_id"], obj["topic_id"], obj["analysis_revision"]) != (
                domain,
                topic,
                revision,
            ):
                raise ValueError(
                    "The domain, topic or analysis revision differs from the requested scope."
                )
        review = analysis["model"]["schema_review"]
        if (
            review != json.loads(z.read("schema-review.json"))
            or review != json.loads(z.read("domain-model.json"))["schema_review"]
        ):
            raise ValueError(
                "The archive contains different copies of the schema review."
            )
        if (
            validation["status"] != "passed"
            or validation["issue_count"]
            or json.loads(z.read("publication-review.json"))["status"] != "passed"
        ):
            raise ValueError(
                "The archive lacks a passing schema and publication review."
            )
    return {
        "domain_id": domain,
        "topic_id": topic,
        "analysis_revision": revision,
        "source_archive_sha256": expected_hash,
        "schema_review": review,
    }


def delta(before, after):
    """Expose individual role and rationale changes as well as added or removed IDs."""

    def index(records, group, keys):
        values = {tuple(row[k] for k in keys): row for row in records}
        if len(values) != len(records):
            raise ValueError(f"Duplicate identity in {group}.")
        return values

    rows = []
    for group, keys in [
        ("concepts", ("id",)),
        ("relations", ("from_id", "predicate", "to_id")),
    ]:
        old, new = index(before[group], group, keys), index(after[group], group, keys)
        for key in sorted(old.keys() | new.keys()):
            if old.get(key) != new.get(key):
                rows.append(
                    {
                        "group": group,
                        "identity": key,
                        "before": old.get(key),
                        "after": new.get(key),
                    }
                )
    return {
        "decisions": rows,
        "aliases_changed": before.get("aliases") != after.get("aliases"),
        "exact_match": before == after,
    }


def run(args):
    wanted = extract(
        args.archive, args.domain, args.topic, args.revision, args.archive_sha256
    )
    raw = args.example.read_bytes()
    old = json.loads(raw)
    if (old["domain_id"], old["topic_id"]) != (args.domain, args.topic) or set(
        old
    ) - wanted.keys():
        raise ValueError(
            "The target belongs to another scope or contains additional envelope fields."
        )
    changes = delta(old["schema_review"], wanted["schema_review"])
    result = {
        "domain_id": args.domain,
        "topic_id": args.topic,
        "analysis_revision": args.revision,
        "archive_sha256": args.archive_sha256,
        "original_example_sha256": sha(raw),
        "original_matches": old == wanted,
        "changes": changes,
        "written": False,
    }
    if args.replace_if_sha256 is not None:
        if sha(raw) != args.replace_if_sha256:
            raise ValueError("The existing example has changed since it was reviewed.")
        if old != wanted:
            with NamedTemporaryFile(dir=args.example.parent, delete=False) as temp:
                target = Path(temp.name)
            try:
                target.write_text(
                    json.dumps(wanted, ensure_ascii=False, indent=2) + "\n",
                    encoding="utf-8",
                    newline="\n",
                )
                if args.example.read_bytes() != raw:
                    raise ValueError("The example changed during comparison.")
                os.replace(target, args.example)
                result["written"] = True
            finally:
                target.unlink(missing_ok=True)
    actual = args.example.read_bytes()
    result.update(matches=json.loads(actual) == wanted, example_sha256=sha(actual))
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("archive", type=Path)
    p.add_argument("example", type=Path)
    p.add_argument("--domain", required=True)
    p.add_argument("--topic", required=True)
    p.add_argument("--revision", required=True, type=int)
    p.add_argument("--archive-sha256", required=True)
    p.add_argument(
        "--replace-if-sha256",
        help="Replace the example after reviewing differences and its original SHA-256.",
    )
    try:
        result = run(p.parse_args())
    except (ValueError, KeyError, OSError, TypeError, BadZipFile) as exc:
        print(f"Could not verify the schema-review example: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["matches"] else 1


if __name__ == "__main__":
    sys.exit(main())
