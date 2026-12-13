"""Read-only local MCP tools. Specification data is supplied inline."""

from typing import Annotated, Any, Literal

from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations
from pydantic import Field

from engine import analyze, export
from model import Draft, Query, Spec, generate

server = FastMCP("formal-requirements", log_level="WARNING")
READ_ONLY = ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)


@server.tool(annotations=READ_ONLY)
def generate_requirements(draft: Draft) -> dict[str, Any]:
    """Compile structured clauses into a typed specification. Supply variables of sort bool or int.
    Use Python-style and/or/not, True/False, comparisons, + and -. Each when implies its must.
    Set inputs for decisions that must be defined for all admissible input combinations.
    Preserve source text and IDs when provided. Review generated prose and validate separately.
    """
    return {"status": "generated", "spec": generate(draft).model_dump(exclude_none=True)}


@server.tool(annotations=READ_ONLY)
def validate_requirements(spec: Spec) -> dict[str, Any]:
    """Check consistency, input coverage, vacuous triggers, snapshot expectations and transition induction.
    A failed step can start in an unreachable state. Use find_violation_trace to test reachability.
    """
    return analyze(spec, "validate")


@server.tool(annotations=READ_ONLY)
def query_requirements(spec: Spec, query: Query) -> dict[str, Any]:
    """Test an independent snapshot claim under the rules. Choose possible, impossible or entailed.
    An optional when must itself be feasible. Returns a witness, counterexample or rule IDs.
    """
    return analyze(spec, "query", query)


@server.tool(annotations=READ_ONLY)
def find_violation_trace(spec: Spec, max_steps: Annotated[int, Field(ge=0, le=16, strict=True)] = 6) -> dict[str, Any]:
    """Find a shortest invariant violation from initial through actions, up to max_steps.
    Failure to find a violation within the bound does not prove safety.
    """
    return analyze(spec, "trace", max_steps)


@server.tool(annotations=READ_ONLY)
def export_requirements(spec: Spec, target: Literal["smt2", "quint", "dafny"]) -> dict[str, Any]:
    """Emit SMT-LIB snapshot constraints, a Quint state machine, or Dafny predicates and transitions.
    Quint needs initial and actions. This returns source only. Verify the exported code separately.
    """
    return {"target": target, "source": export(spec, target)}


if __name__ == "__main__":
    server.run(transport="stdio")
