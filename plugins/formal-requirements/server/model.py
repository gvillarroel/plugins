"""Closed, typed requirement grammar. Never execute expressions or accept raw solver input."""

import ast
import keyword
import re
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

Identifier = Annotated[str, StringConstraints(strip_whitespace=False, pattern=r"^[A-Za-z][A-Za-z0-9_-]{0,47}$")]
Name = Annotated[str, StringConstraints(strip_whitespace=False, pattern=r"^[A-Za-z][A-Za-z0-9_]{0,47}$")]
Expression = Annotated[str, StringConstraints(min_length=1, max_length=512)]
Description = Annotated[str, StringConstraints(min_length=1, max_length=1100)]
Number = Annotated[int, Field(ge=-(2**53 - 1), le=2**53 - 1)]
Sort = Literal["bool", "int"]
Expectation = Literal["possible", "impossible", "entailed"]


def parse(source: str) -> ast.expr:
    if not re.fullmatch(r"[A-Za-z0-9_ ()<>=!+\-]{1,512}", source):
        raise ValueError("expected a single ASCII expression of at most 512 characters")
    try:
        root = ast.parse(source, mode="eval").body
    except (SyntaxError, RecursionError, ValueError) as exc:
        raise ValueError("invalid expression syntax") from exc
    if sum(1 for _ in ast.walk(root)) > 100:
        raise ValueError("expression exceeds 100 syntax nodes")
    return root


def check_type(source: str, variables: dict[str, Sort], where: str, expected: Sort = "bool"):
    def demand(node, sort):
        actual = infer(node)
        if actual != sort:
            raise ValueError(f"expected {sort}, got {actual}")

    def infer(node):
        match node:
            case ast.Name(id=name):
                if name not in variables:
                    raise ValueError(f"unknown variable '{name}'")
                return variables[name]
            case ast.Constant(value=value) if type(value) is bool:
                return "bool"
            case ast.Constant(value=value) if type(value) is int:
                if value >= 2**53 or not re.fullmatch("[0-9]+", ast.get_source_segment(source, node)):
                    raise ValueError("use a decimal integer up to 9007199254740991")
                return "int"
            case ast.UnaryOp(op=ast.Not(), operand=term):
                demand(term, "bool")
                return "bool"
            case ast.UnaryOp(op=ast.USub(), operand=term):
                demand(term, "int")
                return "int"
            case ast.BoolOp(op=ast.And() | ast.Or(), values=terms):
                for term in terms:
                    demand(term, "bool")
                return "bool"
            case ast.BinOp(left=left, op=ast.Add() | ast.Sub(), right=right):
                demand(left, "int")
                demand(right, "int")
                return "int"
            case ast.Compare(left=left, ops=[ast.Eq() | ast.NotEq()], comparators=[right]):
                demand(right, infer(left))
                return "bool"
            case ast.Compare(left=left, ops=[ast.Lt() | ast.LtE() | ast.Gt() | ast.GtE()], comparators=[right]):
                demand(left, "int")
                demand(right, "int")
                return "bool"
            case _:
                raise ValueError("unsupported expression, use simple comparisons, logic and + or -")

    try:
        demand(parse(source), expected)
    except ValueError as exc:
        raise ValueError(f"{where}: {exc}") from exc


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)


class Clause(StrictModel):
    id: Identifier | None = None
    text: Description | None = None
    source: Description | None = None
    when: Expression = "True"
    must: Expression


class Rule(Clause):
    id: Identifier
    text: Description


class Query(StrictModel):
    expect: Expectation
    expr: Expression
    when: Expression = "True"

    def typecheck(self, variables, label="query"):
        check_type(self.when, variables, f"{label}.when")
        check_type(self.expr, variables, f"{label}.expr")


class Check(Query):
    id: Identifier


class Action(StrictModel):
    id: Identifier
    when: Expression = "True"
    set: dict[Name, Expression] = Field(min_length=1, max_length=32)


class Draft(StrictModel):
    title: Annotated[str, StringConstraints(min_length=1, max_length=160)]
    variables: dict[Name, Sort] = Field(min_length=1, max_length=32)
    inputs: list[Name] = Field(default_factory=list, max_length=32, description=(
        "Optional independent variables. Check every input tuple allowed by assumptions "
        "has at least one assignment satisfying all rules."
    ))
    assumptions: list[Clause] = Field(default_factory=list, max_length=32)
    requirements: list[Clause] = Field(min_length=1, max_length=64)
    checks: list[Check] = Field(default_factory=list, max_length=32)
    initial: dict[Name, bool | Number] | None = Field(default=None, max_length=32)
    actions: list[Action] = Field(default_factory=list, max_length=16)


class Spec(Draft):
    assumptions: list[Rule] = Field(default_factory=list, max_length=32)
    requirements: list[Rule] = Field(min_length=1, max_length=64)

    @property
    def rules(self):
        return [*self.assumptions, *self.requirements]

    @model_validator(mode="after")
    def validate_spec(self) -> Self:
        for name in self.variables:
            if keyword.iskeyword(name):
                raise ValueError(f"reserved variable '{name}'")
        if len(set(self.inputs)) != len(self.inputs) or set(self.inputs) - self.variables.keys():
            raise ValueError("inputs must be unique declared variables")
        seen = set()
        for item in [*self.rules, *self.checks, *self.actions]:
            if item.id in seen:
                raise ValueError(f"duplicate id '{item.id}'")
            seen.add(item.id)
        for rule in self.rules:
            check_type(rule.when, self.variables, f"{rule.id}.when")
            check_type(rule.must, self.variables, f"{rule.id}.must")
        for check in self.checks:
            check.typecheck(self.variables, check.id)
        if (self.initial is not None) != bool(self.actions):
            raise ValueError("provide initial and nonempty actions together")
        if self.initial is not None:
            if self.initial.keys() != self.variables.keys():
                raise ValueError("initial must assign exactly the declared variables")
            for name, value in self.initial.items():
                if type(value).__name__ != self.variables[name]:
                    raise ValueError(f"initial.{name} must be {self.variables[name]}")
        for action in self.actions:
            check_type(action.when, self.variables, f"{action.id}.when")
            for name, expr in action.set.items():
                if name not in self.variables:
                    raise ValueError(f"{action.id}.set: unknown variable '{name}'")
                check_type(expr, self.variables, f"{action.id}.set.{name}", self.variables[name])
        return self


def generate(draft: Draft) -> Spec:
    """Preserve supplied IDs and allocate only missing ones. Generated prose is a review aid."""
    data = draft.model_dump(exclude_none=True)
    used = {x.id for x in [*draft.assumptions, *draft.requirements, *draft.checks, *draft.actions]}
    for group, prefix in [("assumptions", "ASM"), ("requirements", "REQ")]:
        n = 1
        for row in data[group]:
            if "id" not in row:
                while f"{prefix}-{n:03}" in used:
                    n += 1
                row["id"] = f"{prefix}-{n:03}"
                used.add(row["id"])
            condition = "" if row["when"] == "True" else f"When {row['when']}, "
            row.setdefault("text", f"{condition}{row['must']} must hold.")
    return Spec.model_validate(data)
