"""Local Z3 checks for snapshots, inductive invariants and bounded executions."""

import ast
import operator
import time
from functools import lru_cache

import z3

from model import Query, Spec, parse

COMPARISONS = {
    ast.Eq: operator.eq, ast.NotEq: operator.ne, ast.Lt: operator.lt,
    ast.LtE: operator.le, ast.Gt: operator.gt, ast.GtE: operator.ge,
}


class Inconclusive(Exception):
    """The solver could not decide within the resource limits."""


def _value(term):
    if z3.is_int_value(term):
        value = term.as_long()
        # Preserve unbounded integer witnesses across JavaScript clients.
        return value if abs(value) < 2**53 else str(value)
    return z3.is_true(term)


def _witness(model, state):
    return {k: _value(model.eval(v, model_completion=True)) for k, v in state.items()}


class Analysis:
    """All Z3 objects, expression caches and time budgets belong to a single request."""

    def __init__(self, spec: Spec):
        self.spec = spec
        self.deadline = time.monotonic() + 15
        self.ctx = z3.Context()
        self._parse = lru_cache(maxsize=1024)(parse)
        self.state = self._state(0)
        self.base = self._solver()
        self.labels = {}
        for index, rule in enumerate(spec.rules):
            label = z3.Bool(f"rule!{index}", self.ctx)
            self.labels[str(label)] = rule.id
            self.base.assert_and_track(self._rule(rule, self.state), label)

    def _solver(self):
        return z3.SolverFor("QF_LIA", ctx=self.ctx)

    def _state(self, index):
        return {name: (z3.Bool if sort == "bool" else z3.Int)(f"v{index}_{name}", self.ctx)
                for name, sort in self.spec.variables.items()}

    def _expr(self, source, state):
        # Spec validates every expression before it reaches this closed interpreter.
        def lower(node):
            match node:
                case ast.Name(id=name):
                    return state[name]
                case ast.Constant(value=value):
                    return (z3.BoolVal if type(value) is bool else z3.IntVal)(value, self.ctx)
                case ast.UnaryOp(op=ast.Not(), operand=term):
                    return z3.Not(lower(term))
                case ast.UnaryOp(op=ast.USub(), operand=term):
                    return -lower(term)
                case ast.BoolOp(op=op, values=terms):
                    return (z3.And if isinstance(op, ast.And) else z3.Or)(*[lower(t) for t in terms])
                case ast.BinOp(left=left, op=op, right=right):
                    return (operator.add if isinstance(op, ast.Add) else operator.sub)(lower(left), lower(right))
                case ast.Compare(left=left, ops=[op], comparators=[right]):
                    return COMPARISONS[type(op)](lower(left), lower(right))
            raise ValueError("unsupported expression")

        return lower(self._parse(source))

    def _rule(self, rule, state):
        return z3.Implies(self._expr(rule.when, state), self._expr(rule.must, state))

    def _next(self, action, state):
        return {**state, **{k: self._expr(expr, state) for k, expr in action.set.items()}}

    def _bad(self, state):
        return z3.Not(z3.And(*[self._rule(rule, state) for rule in self.spec.rules]))

    def _violations(self, model, state):
        return [r.id for r in self.spec.rules
                if z3.is_false(model.eval(self._rule(r, state), model_completion=True))]

    def _solve(self, solver, *extra):
        remaining = int((self.deadline - time.monotonic()) * 1000)
        if remaining <= 0:
            raise Inconclusive("request time limit reached")
        solver.set(timeout=min(remaining, 2000))
        solver.push()
        try:
            solver.add(*extra)
            result = solver.check()
            if result == z3.unknown:
                raise Inconclusive(solver.reason_unknown())
            if result == z3.unsat:
                return None, [self.labels[str(k)] for k in solver.unsat_core()]
            return solver.model(), []
        finally:
            solver.pop()

    def _query(self, query: Query):
        condition = self._expr(query.when, self.state)
        claim = self._expr(query.expr, self.state)
        if query.when != "True":
            premise, core = self._solve(self.base, condition)
            if premise is None:
                return {"status": "vacuous", "conflict": core}
        goal = z3.Not(claim) if query.expect == "entailed" else claim
        model, core = self._solve(self.base, condition, goal)
        passed = (model is not None) == (query.expect == "possible")
        result = {"status": "passed" if passed else "failed"}
        if model is not None:
            result["witness" if passed else "counterexample"] = _witness(model, self.state)
        else:
            result["conflict" if not passed else "support"] = core
        return result

    def query(self, query: Query):
        query.typecheck(self.spec.variables)
        model, core = self._solve(self.base)
        if model is None:
            return {"status": "inconsistent", "conflict": core}
        return {"scope": "snapshot", "expect": query.expect, **self._query(query)}

    def _initial_solver(self):
        if self.spec.initial is None:
            raise ValueError("this operation needs initial and actions")
        solver = self._solver()
        solver.add(*[self.state[k] == value for k, value in self.spec.initial.items()])
        return solver

    def _induction(self):
        # Check initial satisfaction independently. Do not assume the conclusion in the post-state.
        initial, _ = self._solve(self._initial_solver(), self._bad(self.state))
        result = {"initial": {"status": "passed"}, "actions": []}
        if initial is not None:
            result["initial"] = {"status": "failed", "violated": self._violations(initial, self.state)}
        for action in self.spec.actions:
            guard = self._expr(action.when, self.state)
            post = self._next(action, self.state)
            enabled, core = self._solve(self.base, guard)
            row = {"id": action.id, "status": "passed"}
            if enabled is None:
                row.update(status="disabled", conflict=core)
            else:
                failure, _ = self._solve(self.base, guard, self._bad(post))
                if failure is not None:
                    row.update(status="failed", before=_witness(failure, self.state),
                               after=_witness(failure, post), violated=self._violations(failure, post))
            result["actions"].append(row)
        return result

    def _coverage(self):
        # Search for inputs i with some admissible completion but no compliant one.
        # A(i, x) AND NOT EXISTS y. (A(i, y) AND R(i, y))
        inputs = {name: self.state[name] for name in self.spec.inputs}
        outputs = [term for name, term in self.state.items() if name not in inputs]
        domain = [self._rule(rule, self.state) for rule in self.spec.assumptions]
        valid = z3.And(*[self._rule(rule, self.state) for rule in self.spec.rules])
        possible = z3.Exists(outputs, valid) if outputs else valid
        model, _ = self._solve(z3.Solver(ctx=self.ctx), *domain, z3.Not(possible))
        if model is None:
            return {"status": "passed"}
        # Replay with only the external inputs fixed to recover a rule-level conflict.
        fixed = [v == model.eval(v, model_completion=True) for v in inputs.values()]
        completion, core = self._solve(self.base, *fixed)
        if completion is not None:
            raise Inconclusive("could not reproduce input coverage failure")
        return {"status": "failed", "inputs": _witness(model, inputs), "conflict": core}

    def validate(self):
        model, core = self._solve(self.base)
        if model is None:
            return {"status": "inconsistent", "conflict": core}
        vacuous = []
        for rule in self.spec.rules:
            if rule.when != "True":
                trigger, core = self._solve(self.base, self._expr(rule.when, self.state))
                if trigger is None:
                    vacuous.append({"id": rule.id, "conflict": core})
        checks = [{"id": q.id, "expect": q.expect, **self._query(q)} for q in self.spec.checks]
        result = {"status": "passed", "witness": _witness(model, self.state),
                  "vacuous": vacuous, "checks": checks}
        obligations = checks.copy()
        if self.spec.inputs:
            result["coverage"] = self._coverage()
            obligations.append(result["coverage"])
        if self.spec.actions:
            steps = result["induction"] = self._induction()
            obligations.extend([steps["initial"], *steps["actions"]])
        if vacuous or any(item["status"] != "passed" for item in obligations):
            result["status"] = "failed"
        return result

    def trace(self, max_steps: int):
        """Find a shortest rule violation from the actual initial state, without assuming invariants."""
        if type(max_steps) is not int or not 0 <= max_steps <= 16:
            raise ValueError("max_steps must be an integer from 0 to 16")
        solver = self._initial_solver()
        states, choices = [self.state], []
        for depth in range(max_steps + 1):
            current = states[-1]
            model, _ = self._solve(solver, self._bad(current))
            if model is not None:
                path = [{"state": _witness(model, self.state)}]
                for choice, state in zip(choices, states[1:]):
                    action = self.spec.actions[model.eval(choice).as_long()]
                    path.append({"action": action.id, "state": _witness(model, state)})
                return {"status": "violation", "steps": depth, "trace": path,
                        "violated": self._violations(model, current)}
            if depth == max_steps:
                break
            choice = z3.Int(f"action!{depth}", self.ctx)
            following = self._state(depth + 1)
            options = []
            for index, action in enumerate(self.spec.actions):
                updated = self._next(action, current)
                options.append(z3.And(choice == index, self._expr(action.when, current),
                                      *[following[k] == v for k, v in updated.items()]))
            solver.add(z3.Or(*options))
            choices.append(choice)
            states.append(following)
        return {"status": "no_violation_within_bound", "max_steps": max_steps}

    def smt2(self):
        """Snapshot only. Emit replayable named assertions without tracking literals."""
        lines = ["; Snapshot consistency only", "(set-logic QF_LIA)"]
        for name, term in self.state.items():
            lines.append(f"(declare-const {term} {term.sort()})")
        for rule in self.spec.rules:
            formula = self._rule(rule, self.state).sexpr()
            lines.append(f"(assert (! {formula} :named rule_{rule.id}))")
        return "\n".join(lines + ["(check-sat)", ""])


def analyze(spec: Spec, operation: str, *args):
    try:
        engine = Analysis(spec)
        if operation == "validate":
            return engine.validate()
        if operation == "query":
            return engine.query(*args)
        if operation == "trace":
            return engine.trace(*args)
        raise ValueError("unknown analysis")
    except Inconclusive as exc:
        return {"status": "inconclusive", "reason": str(exc)}


def export(spec: Spec, target: str):
    if target == "smt2":
        return Analysis(spec).smt2()
    if target == "quint":
        from quint_export import export_quint
        return export_quint(spec.model_dump(exclude_none=True))
    if target == "dafny":
        from dafny_export import export_dafny
        return export_dafny(spec.model_dump(exclude_none=True))
    raise ValueError("unsupported export target")
