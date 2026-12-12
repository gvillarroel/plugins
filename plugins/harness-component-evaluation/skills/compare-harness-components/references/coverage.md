# Check evidence coverage before scoring

Run the offline audit on the frozen schedule and the [observation file](protocol.md). For Harbor, use the normalized JSONL from the [importer](harbor-import.md). Use a new private output path.

~~~sh
python scripts/coverage_audit.py schedule.json results.jsonl --out coverage.json
~~~

| Exit | Evidence |
| --- | --- |
| 0 | Every planned slot has exactly one valid observation. Resource values may be unmeasured. |
| 1 | The JSON records missing, duplicated, malformed, unplanned or mismatched evidence. |
| 2 | An input could not be opened, the frozen schedule changed or was invalid, or the output could not be created. |

## Read the counts

- A **pair** is one task and repeat shared by both configurations. `pairs` counts coverage of both sides, one side or neither. A measured failure counts as evidence.
- A **slot** is one side of a pair. `slots` partitions expected slots into valid, missing, duplicate and invalid. A duplicate excludes the whole slot, even if the records agree. The checker never selects an observation.
- `row_issues` counts nonblank input records by problem. One record can have several issues. Unexpected or malformed rows prevent a complete audit even if every pair is present. Identity drift means a supplied checksum, schedule digest or configuration digest differs from the frozen run.
- `unmeasured` counts explicit `null` usage values by configuration among valid slots. A missing key is a malformed measurement. A null required by a resource limit leaves that limit unverified.

Development adds private `details` with line numbers for row issues and scheduled case, repeat and arm for affected slots. Validation and holdout return counts only. The checker exports no prompts, raw rows, task outcomes or performance estimates.

Preserve the original files. Reconcile gaps with the launch log under the frozen recovery policy. Keep measured failures and document any replacement for an external execution error. Run the audit on the reconciled file with a fresh output path. The regular reporting command independently validates every observation.
