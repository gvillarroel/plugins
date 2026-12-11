#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Check finite line and label-based Sankey recipes for the connected adapter."""
import argparse
import json
from pathlib import Path


def finite(value):
    # Compare directly so oversized JSON integers never overflow a float conversion.
    return type(value) in (int, float) and -1e16 <= value <= 1e16


def descriptor(item, kinds):
    return (isinstance(item, dict) and item.get("kind") in kinds
            and set(item) <= {"kind", "args", "kwargs"}
            and isinstance(item.get("args", []), list) and isinstance(item.get("kwargs", {}), dict))


def validate(spec):
    errors = []
    if not isinstance(spec, dict):
        return ["The request must be a JSON object."]
    if spec.get("colorset", "colorset1") not in ("colorset1", "colorset2"):
        errors.append("Unknown colorset.")
    for key, limit in (("title", 160), ("description", 400)):
        if not isinstance(spec.get(key, ""), str) or len(spec.get(key, "")) > limit:
            errors.append(f"{key} must be a string of at most {limit} characters.")
    if spec.get("preset") in ("line", "sankey"):
        allowed = {"preset", "title", "description", "colorset", "width", "height", "data"}
        data = spec.get("data")
        columns = {"nodes", "links"} if spec["preset"] == "sankey" else {"x", "y"}
        if not isinstance(data, dict) or set(data) != columns or any(
            not isinstance(column, list) or len(column) > 20_000 for column in data.values()
        ):
            return errors + ["Supply exactly these array columns (at most 20000 entries each): "
                             + ", ".join(sorted(columns)) + "."]
    if spec.get("preset") == "sankey":
        nodes, links = data["nodes"], data["links"]
        if not nodes or not all(isinstance(n, str) and n.strip() for n in nodes) or len(set(nodes)) != len(nodes):
            return errors + ["Sankey nodes must be unique nonempty label strings."]
        labels = set(nodes)
        for link in links:
            if not isinstance(link, list) or len(link) != 3:
                errors.append("Each Sankey link needs source label, target label and value.")
            elif (not all(isinstance(endpoint, str) and endpoint in labels for endpoint in link[:2])
                  or not finite(link[2]) or link[2] < 0):
                errors.append("Sankey endpoints must match exact labels and weights must be between 0 and 1e16.")
        if not links:
            errors.append("This focused flow recipe requires links.")
    elif spec.get("preset") == "line":
        x, y = data["x"], data["y"]
        if not x or len(x) != len(y) or not all(finite(v) for column in (x, y) for v in column):
            errors.append("Line x/y arrays must be paired, nonempty and finite within +/-1e16.")
    elif type(spec.get("version")) is int and spec["version"] == 1 and spec.get("factory") == "chart":
        allowed = {"version", "factory", "title", "colorset", "width", "height", "marks", "components", "description", "args", "options"}
        for key in ("marks", "components", "args"):
            if not isinstance(spec.get(key, []), list) or len(spec.get(key, [])) > 32:
                return errors + [f"{key} must be an array with at most 32 entries."]
        if not isinstance(spec.get("options", {}), dict):
            errors.append("options must be an object.")
        marks = spec.get("marks", [])
        if not marks:
            errors.append("The finite Cartesian recipe requires marks.")
        for mark in marks:
            if not descriptor(mark, ("line", "scatter")):
                errors.append("This focused checker accepts line/scatter marks with kind.")
                continue
            args = mark.get("args", [])
            if (len(args) != 2 or not all(isinstance(a, list) and 1 <= len(a) <= 20_000 for a in args)
                    or len(args[0]) != len(args[1]) or not all(finite(v) for values in args for v in values)):
                errors.append("Each mark requires paired finite x/y arrays of 1-20000 entries within +/-1e16.")
        for component in spec.get("components", []):
            if not descriptor(component, ("x_axis", "y_axis", "legend")):
                errors.append("Use kind for x_axis, y_axis or legend components in this focused profile.")
    else:
        return ["This checker covers preset line/Sankey and version:1 Cartesian line/scatter recipes only."]
    extra = sorted(set(spec) - allowed)
    if extra:
        errors.append("Unexpected fields for the selected recipe: " + ", ".join(extra))
    for key, minimum, maximum in [("width", 320, 2000), ("height", 240, 1400)]:
        if key in spec and (type(spec[key]) is not int or not minimum <= spec[key] <= maximum):
            errors.append(f"{key} must be an integer between {minimum} and {maximum} pixels.")
    return errors


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--spec", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    try:
        errors = validate(json.loads(args.spec.read_text(encoding="utf-8-sig")))
    except (ValueError, TypeError, AttributeError) as error:
        errors = ["Malformed focused recipe: " + str(error)]
    report = {"passed": not errors, "findings": errors, "scope": "Focused connected JSON recipe check; no renderer or host acceptance claim."}
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report))
    return int(bool(errors))


if __name__ == "__main__":
    raise SystemExit(main())
