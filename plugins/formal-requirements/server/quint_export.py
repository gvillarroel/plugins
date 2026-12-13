"""Export a validated transition model to an executable Quint module."""

import re

from expressions import literal, render_expression


def _id(item: dict) -> str:
    value = item["id"]
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{0,47}", value):
        raise ValueError("Unsafe rule or action ID")
    return value


def _expr(source: str) -> str:
    return render_expression(source, target="quint")


def export_quint(spec: dict) -> str:
    """Check assumptions and requirements as state invariants, never as step guards."""
    if not spec.get("initial") or not spec.get("actions"):
        raise ValueError("Quint export requires initial values and actions")
    if spec["initial"].keys() != spec["variables"].keys():
        raise ValueError("Initial state must assign exactly the declared variables")
    variables = sorted(spec["variables"])
    lines = ["// Static queries are checked separately by the requirements solver.",
             "module Requirements {"]
    for name in variables:
        kind = spec["variables"][name]
        if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*", name) or kind not in ("bool", "int"):
            raise ValueError("Invalid variable declaration")
        lines.append(f"  var v_{name}: {kind}")

    def action(label: str, terms: list[str]) -> None:
        lines.extend(["  action " + label + " = all {", "    " + ",\n    ".join(terms), "  }"])

    lines.append("")
    action("init", [f"v_{n}' = {literal(spec['initial'][n])}" for n in variables])
    branches = []
    for number, move in enumerate(spec["actions"], 1):
        if move["set"].keys() - spec["variables"].keys():
            raise ValueError("Unknown update field")
        label = f"move_{number}"
        lines.extend(["", f"  // Action {_id(move)}"])
        terms = [_expr(move["when"])] if move.get("when", "True") != "True" else []
        # All right-hand sides use the pre-state. Unwritten variables retain their values.
        terms.extend(f"v_{n}' = {_expr(move['set'].get(n, n))}" for n in variables)
        action(label, terms)
        branches.append(label)

    lines.append("")
    action("stutter", [f"v_{n}' = v_{n}" for n in variables])
    lines.append("  action step = any { " + ", ".join([*branches, "stutter"]) + " }")

    predicates = []
    for section in ("assumptions", "requirements"):
        for rule in spec.get(section, []):
            name = f"rule_{len(predicates) + 1}"
            expr = _expr(rule["must"])
            if rule.get("when", "True") != "True":
                expr = f"({_expr(rule['when'])} implies {expr})"
            lines.extend(["", f"  // {section} {_id(rule)}", f"  val {name} = {expr}"])
            predicates.append(name)
    if not predicates:
        raise ValueError("Quint export requires at least one rule")
    lines.extend(["", "  invariant allRules = and { " + ", ".join(predicates) + " }", "}"])
    return "\n".join(lines) + "\n"
