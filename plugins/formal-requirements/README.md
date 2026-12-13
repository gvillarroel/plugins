# Formal Requirements

Turn a user story into a reviewable JSON specification. A local MCP server checks Boolean logic and linear integer constraints with Z3. It can also check a state machine, reproduce a failing execution and export source for other formal tools.

## Install

Use the marketplace name `gvillarroel-plugins`. Register the repository once, then install the plugin in your client.

| Client | Register | Install |
| --- | --- | --- |
| Codex | `codex plugin marketplace add gvillarroel/plugins --ref main` | `codex plugin add formal-requirements@gvillarroel-plugins` |
| Claude Code | `claude plugin marketplace add gvillarroel/plugins` | `claude plugin install formal-requirements@gvillarroel-plugins` |
| Copilot CLI | `copilot plugin marketplace add gvillarroel/plugins` | `copilot plugin install formal-requirements@gvillarroel-plugins` |
| Pi | Clone the repository locally | `pi install ./plugins/formal-requirements` from the checkout root |

Install [uv](https://docs.astral.sh/uv/) on the local host. The first run may download Python 3.12 and pinned dependencies. The server uses stdio, reads inline arguments and needs no account or API key. It has no tool for executing supplied code, opening arbitrary files or fetching links. Pi loads the skills. Use the CLI if your host does not load local MCP servers.

Try either prompt in a new session.

- **Generate** — “Formaliza esta política. Se permite reintentar antes del tercer intento y se prohíbe desde el tercero. Comprueba los casos de dos y tres intentos.”
- **Review** — “Revisa si se puede publicar una evaluación de una fuente que cambió durante la revisión. Muéstrame la secuencia que falla.”

The [authoring skill](skills/formalize-requirements/SKILL.md) translates intent into formal clauses. The [review skill](skills/review-requirements/SKILL.md) checks the result against the source and investigates failures. The solver reasons over expressions. Human review is still needed to confirm their meaning.

## MCP tools

| Tool | Arguments | Result |
| --- | --- | --- |
| `generate_requirements` | `draft` | Type-checked `spec` with supplied IDs preserved, missing IDs allocated and missing text rendered from formulas |
| `validate_requirements` | `spec` | Consistency, input coverage, feasible triggers, acceptance checks and optional initial and step proofs |
| `query_requirements` | `spec`, `query` | Independent snapshot query with a witness, counterexample or supporting rule IDs |
| `find_violation_trace` | `spec`, `max_steps` (default 6, range 0–16) | Shortest failing execution within the bound |
| `export_requirements` | `spec`, `target` | Source for `smt2`, `quint` or `dafny` |

All five tools return structured data. Invalid input is a tool error. Conflicts, failed checks and inconclusive analyses are normal results. For a standalone client, run `uv run --locked --project /absolute/path/to/server python -E /absolute/path/to/server/main.py`. Both paths refer to this plugin's server directory.

## Specification

Start with [a draft](examples/draft.json), [an inconsistent policy](examples/conflict.json) or [a versioned review](examples/review.json). This minimal draft is the value of the MCP argument `draft`.

```json
{
  "title": "Review freshness",
  "variables": {"verified": "bool", "current": "int", "reviewed": "int"},
  "requirements": [
    {"id": "R1", "text": "Only current reviews may be verified.", "when": "verified", "must": "current == reviewed"}
  ],
  "checks": [
    {"id": "C1", "expect": "possible", "expr": "verified"},
    {"id": "C2", "expect": "impossible", "expr": "verified and reviewed < current"}
  ]
}
```

- `title`, `variables` and at least one requirement are mandatory. Use ASCII names beginning with a letter. Variable names allow digits and underscores. IDs can also contain hyphens and must be unique across the document.
- Rules in `assumptions` and `requirements` mean `when ⇒ must`. The default trigger is `True`. Both lists constrain the state. In a canonical spec, each rule needs `id` and `text`. Keep original provenance in optional `source`. Missing draft IDs are allocated in order. Keep the generated IDs when editing the spec.
- Use `bool` and mathematical `int`. Expressions use Python precedence, parentheses, `True`, `False`, `and`, `or`, `not`, `==`, `!=`, `<`, `<=`, `>`, `>=`, `+` and `-`. Write separate comparisons joined by `and`. No calls, attributes, floats, quantifiers or implicit Boolean conversions. Input integers must fit the exact JSON safe range. Larger witness integers are decimal strings.
- For decisions, list the externally controlled variables in `inputs`. Validation checks that **every** combination admitted by the assumptions has at least one completion satisfying all rules. It makes no uniqueness claim. Omit this field for a simple snapshot. The [overlapping retry policies](examples/overlap.json) have valid snapshots yet leave one class of payments without a legal decision.
- For `checks`, specify `id`, `expect`, `expr` and optional `when`. An ad hoc `query` omits the ID. Under the rules and a feasible trigger, `possible` asks for one satisfying state, `impossible` excludes every matching state and `entailed` searches for a state refuting the expression. Checks never become assumptions.
- For transitions, provide both `initial` and nonempty `actions`. Assign every variable a typed JSON literal in `initial`. Each action has an ID, optional Boolean `when` guard and nonempty `set` mapping to expression strings. All assignments read the same pre-state. Other fields retain their values. Each action is atomic.
- Limits include 32 variables, 32 assumptions, 64 requirements, 32 checks, 16 actions, 512 characters and 100 syntax nodes per expression. Each solver call has a two-second timeout within a 15-second analysis budget. Split larger domains into smaller models.

## Interpret the report

A consistent snapshot may still forbid every state in which a rule applies. Validation fails for uncovered inputs, such triggers, disabled actions, failed checks and failed induction. Conflict IDs are sufficient to explain the reported contradiction under the query conditions. Other causes may exist. Witness values for unconstrained fields are arbitrary.

For state machines, induction checks the initial state and preservation of **all** assumptions and requirements by every enabled action from any valid state. A failed step may begin in an unreachable state. Trace search starts at the actual initial state and checks each depth without assuming the rules. A bounded miss gives no guarantee beyond that depth. These checks cover safety properties of the model. They do not establish liveness, correctness of the prose translation or conformance of deployed software.

## Command line

Run from `plugins/formal-requirements` with a local checkout. The CLI accepts `-` for JSON on stdin. Use UTF-8. Output is JSON except for exported source.

```sh
uv run --locked --project server python server/cli.py generate examples/draft.json > /tmp/retry.json
uv run --locked --project server python server/cli.py validate /tmp/retry.json
uv run --locked --project server python server/cli.py validate examples/review.json
uv run --locked --project server python server/cli.py trace examples/review.json --max-steps 6
uv run --locked --project server python server/cli.py query examples/review.json entailed "verified" --when "hasEvidence"
uv run --locked --project server python server/cli.py validate examples/conflict.json
uv run --locked --project server python server/cli.py schema spec
```

The query intentionally refutes the converse. Evidence alone does not force publication. The retention example reports a conflict between `REQ-7` and `REQ-8`. For a reachable failure, change the last action's `verified` assignment in a copy of the review example to the string `"True"`. Trace search finds `start-review → change-source → finish-review`.

For CI, run `validate` on the canonical specification. Exit codes are 0 for successful execution or a bounded miss, 1 for a failed obligation, inconsistency or reachable violation, 2 for invalid input, and 3 for an inconclusive solver result. A successful generation or export alone makes no correctness claim.

## Export and replay

The MCP export returns source without invoking external executables. Run these commands with the corresponding optional tools on your path.

```sh
uv run --locked --project server python server/cli.py export examples/review.json smt2 > review.smt2
z3 review.smt2
uv run --locked --project server python server/cli.py export examples/review.json quint > Requirements.qnt
quint typecheck Requirements.qnt
quint run Requirements.qnt --backend=typescript --invariant=allRules --max-samples=100 --max-steps=20
uv run --locked --project server python server/cli.py export examples/review.json dafny > Review.dfy
dafny verify Review.dfy
```

- [Z3](https://github.com/Z3Prover/z3) checks named SMT-LIB snapshot constraints only.
- [Quint](https://quint.sh/docs/checking-properties) needs a state machine. The export allows stuttering. The Z3 trace search omits those redundant steps. Simulation samples executions. For a finite state space, use `quint verify Requirements.qnt --backend=tlc --invariant=allRules` with Java. The review example has an unbounded version counter.
- [Dafny](https://dafny.org/) generates executable predicates for a static model. A state machine adds initial and transition proof obligations. An inconsistent model can make preconditions vacuous, so check consistency first.

Static acceptance checks and input coverage run in the plugin. The exports omit those queries. The JSON format is the plugin's own typed subset. It does not parse FRETish or arbitrary Quint or Dafny files.

## Tests

Run `uv run --locked --project server python -m unittest discover -s tests -v`. The suite uses the official MCP client over stdio. External tests run when Quint and Dafny are on PATH. They exercise both valid and deliberately broken transitions.
