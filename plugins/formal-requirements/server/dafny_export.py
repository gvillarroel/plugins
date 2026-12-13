"""Translate a validated requirements model into standalone Dafny 4 source."""

import re

from expressions import literal, render_expression


def _name(prefix: str, number: int, identifier: str) -> str:
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]*", identifier):
        raise ValueError("Invalid rule or action ID")
    # The index keeps REQ-1 and REQ_1 distinct after replacing punctuation.
    return f"{prefix}{number}_{identifier.replace('-', '_')}"


def _expression(source: str) -> str:
    return render_expression(source, target="dafny")


def export_dafny(spec: dict) -> str:
    """Encode predicates and, for state machines, inductive proof obligations."""
    variables = spec["variables"]
    fields = []
    for name, kind in sorted(variables.items()):
        if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*", name) or kind not in ("int", "bool"):
            raise ValueError("Invalid state field")
        fields.append(f"v_{name}: {kind}")

    sections = [
        "// Dafny 4. Static queries are checked separately by the requirements solver.",
        "datatype State = State(\n  " + ",\n  ".join(fields) + "\n)",
    ]
    predicates = []
    for key, prefix in (("assumptions", "Assumption"), ("requirements", "Requirement")):
        for index, rule in enumerate(spec.get(key, []), 1):
            name = _name(prefix, index, rule["id"])
            body = _expression(rule["must"])
            if rule.get("when", "True") != "True":
                body = f"{_expression(rule['when'])} ==> {body}"
            sections.append(
                f"// {rule['id']}\npredicate {name}(s: State)\n{{\n  {body}\n}}"
            )
            predicates.append(f"{name}(s)")

    sections.append("predicate Valid(s: State)\n{\n  " + " &&\n  ".join(predicates) + "\n}")
    if spec.get("initial") is not None:
        initial = ",\n    ".join(
            f"v_{name} := {literal(spec['initial'][name])}" for name in sorted(variables)
        )
        sections.append(
            "function Initial(): (s: State)\n  ensures Valid(s)\n"
            f"{{\n  State(\n    {initial}\n  )\n}}"
        )
        for index, action in enumerate(spec["actions"], 1):
            name = _name("Step", index, action["id"])
            guard = ""
            if action.get("when", "True") != "True":
                guard = f"  requires {_expression(action['when'])}\n"
            if action["set"].keys() - variables.keys():
                raise ValueError("Unknown update field")
            # Datatype updates evaluate every expression against the pre-state.
            assignments = ",\n    ".join(
                f"v_{field} := {_expression(value)}"
                for field, value in sorted(action["set"].items())
            )
            result = f"s.(\n    {assignments}\n  )" if assignments else "s"
            sections.append(
                f"// {action['id']}\nfunction {name}(s: State): (next: State)\n"
                f"  requires Valid(s)\n{guard}  ensures Valid(next)\n{{\n  {result}\n}}"
            )
    return "\n\n".join(sections) + "\n"
