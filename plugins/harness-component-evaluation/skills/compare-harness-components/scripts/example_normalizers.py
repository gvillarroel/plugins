#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["reportlab>=4,<6"]
# ///
"""Measure two local string normalizers on ten fixed English examples."""

import argparse
from hashlib import sha256
import inspect
from pathlib import Path
import platform
import re
from time import perf_counter_ns
from typing import NamedTuple

import compare_components as cmp


def trim_edges(text):
    return text.strip()


def collapse_spaces(text):
    return " ".join(text.strip().split())


class Fixture(NamedTuple):
    family: str
    suite: str
    category: str
    input: str
    expected: str


NORMALIZERS = {"baseline": trim_edges, "candidate": collapse_spaces}
FIXTURES = {
    "t01": Fixture("edge-padding", "regression", "Margins", "   Welcome home   ", "Welcome home"),
    "t02": Fixture("blank", "regression", "Margins", "  \t  ", ""),
    "t03": Fixture("clean", "regression", "Margins", "No changes needed", "No changes needed"),
    "t04": Fixture("repeated-space", "capability", "Word spacing", "Bring   the map", "Bring the map"),
    "t05": Fixture("tab", "capability", "Word spacing", "Room\tseven", "Room seven"),
    "t06": Fixture("thin-space", "capability", "Word spacing", "Table\u2009of contents", "Table of contents"),
    "t07": Fixture("hard-break", "regression", "Line structure", "First floor\nMain entrance", "First floor\nMain entrance"),
    "t08": Fixture("line-ending", "capability", "Line structure", "Dear reader,\r\nThank you.", "Dear reader,\nThank you."),
    "t09": Fixture("punctuation-gap", "capability", "Punctuation", "Hello , world!", "Hello, world!"),
    "t10": Fixture("apostrophe", "regression", "Punctuation", " Don't panic! ", "Don't panic!"),
}


def grade(answer, expected):
    checks = {
        "spacing": not re.search(r"[^\S\r\n ]| {2,}", answer),
        "breaks": re.findall(r"[\r\n]", answer) == re.findall(r"[\r\n]", expected),
        "punctuation": not re.search(r"\s[,!?.]", answer),
    }
    critical = re.findall(r"\w+", answer) != re.findall(r"\w+", expected)
    return {"passed": answer == expected, "checks": checks, "critical": critical}


def source_digest(function):
    return sha256(inspect.getsource(function).encode("utf-8")).hexdigest()


def checksum(key, task):
    return cmp.digest({"id": key, **task._asdict()})


def plan():
    return {
        "study": "local-normalizers", "kind": "normalizer", "split": "development", "synthetic": False,
        "hypothesis": "Collapsing whitespace improves normalization while preserving line breaks and punctuation.",
        "baseline": {"label": "Trim edges", "value": source_digest(NORMALIZERS["baseline"])},
        "candidate": {"label": "Collapse spaces", "value": source_digest(NORMALIZERS["candidate"])},
        "controls": {
            "model": "none", "harness": source_digest(measure), "rubric": source_digest(grade),
            "environment": f"{platform.python_implementation()} {platform.python_version()} {platform.system()}",
            "tools": "Python standard library", "sampling": "deterministic",
            "state": "stateless function on an immutable string", "budget": "one call per task, no retries",
        },
        "repeats": 1, "seed": 39, "gates": {"min_gain_pp": 10, "max_losses": 0, "alpha": 0.05},
        "checks": [{"id": "spacing", "label": "Word spacing", "min_rate": 0.9},
                   {"id": "breaks", "label": "Line breaks", "min_rate": 0.9},
                   {"id": "punctuation", "label": "Punctuation spacing", "min_rate": 0.9}],
        "cases": [{"id": key, "family": task.family, "suite": task.suite,
                   "category": task.category, "checksum": checksum(key, task)}
                  for key, task in FIXTURES.items()],
    }


def measure(run, controls):
    task = FIXTURES[run["case"]]
    normalize = NORMALIZERS[run["arm"]]
    config = {**controls, "normalizer": source_digest(normalize)}
    cmp.require(checksum(run["case"], task) == run["checksum"], "Fixture changed after scheduling")
    cmp.require(cmp.digest(config) == run["config_digest"], "Configuration changed after scheduling")
    start = perf_counter_ns()
    answer = normalize(task.input)
    elapsed = perf_counter_ns() - start
    return {**run, **grade(answer, task.expected), "latency_s": elapsed / 1e9, "tokens": None, "cost_usd": None}


def run_example(output):
    schedule = cmp.make_schedule(plan())
    output.mkdir(parents=True, exist_ok=False)
    cmp.write_new(output / "schedule.json", schedule)
    rows = []
    with (output / "results.jsonl").open("x", encoding="utf-8", newline="\n") as stream:
        for run in schedule["runs"]:
            row = measure(run, schedule["plan"]["controls"])
            stream.write(cmp.canonical(row) + "\n")
            rows.append(row)
    cmp.report(schedule, rows, output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True, help="A new directory for this run")
    try:
        run_example(parser.parse_args().out)
    except (OSError, ImportError, ValueError) as exc:
        parser.error(str(exc))
