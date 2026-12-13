"""Render the validated expression subset without copying source text into code."""

import ast
import re

_OPERATORS = {
    ast.Add: "+", ast.Sub: "-", ast.Eq: "==", ast.NotEq: "!=",
    ast.Lt: "<", ast.LtE: "<=", ast.Gt: ">", ast.GtE: ">=",
}
_DIALECTS = {
    "quint": ("v_", "and", "or", "not"),
    "dafny": ("s.v_", "&&", "||", "!"),
}


def literal(value: bool | int) -> str:
    if type(value) is bool:
        return "true" if value else "false"
    if type(value) is int:
        return str(value)
    raise ValueError("Only boolean and integer literals are supported")


def render_expression(source: str, *, target: str) -> str:
    """Preserve the AST grouping, including negated comparisons and nested subtraction."""
    if target not in _DIALECTS:
        raise ValueError(f"Unsupported target {target!r}")
    prefix, conjunction, disjunction, negation = _DIALECTS[target]

    def render(node: ast.AST) -> str:
        match node:
            case ast.Name(id=name) if re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*", name):
                return prefix + name
            case ast.Constant(value=value):
                return literal(value)
            case ast.UnaryOp(op=ast.Not(), operand=operand):
                return f"{negation}({render(operand)})"
            case ast.UnaryOp(op=ast.USub(), operand=operand):
                return f"(-{render(operand)})"
            case ast.BoolOp(op=op, values=values) if isinstance(op, (ast.And, ast.Or)):
                joiner = f" {conjunction if isinstance(op, ast.And) else disjunction} "
                return "(" + joiner.join(map(render, values)) + ")"
            case ast.BinOp(left=left, op=op, right=right) | ast.Compare(
                left=left, ops=[op], comparators=[right]
            ) if type(op) in _OPERATORS:
                return f"({render(left)} {_OPERATORS[type(op)]} {render(right)})"
            case _:
                raise ValueError(f"Unsupported expression for {target}")

    return render(ast.parse(source.strip(), mode="eval").body)
