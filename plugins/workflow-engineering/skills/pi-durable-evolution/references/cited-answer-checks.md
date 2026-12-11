# Test a source-backed answer with new questions

Use this check when a durable agent answers in Markdown from a frozen collection. Run the question through the interface its users see. Archive the visible text together with the corpus edition, implementation identity and actual provider usage. Testing an internal fact lookup alone misses errors in how questions are interpreted or which conditions reach the reader.

## Write the cases before scoring

Cover broad comparisons and focused requests. Include a compound question, an explicit product boundary and a request where only part of the answer is documented, when they occur in the actual workload. For each case write the minimum conditions its wording calls for. Accept documented alternatives. A source might contain an operating-system requirement, plan and rollout date even when the user only asks about permissions.

After using a case to tune the system, count it as regression. To measure transfer, let an independent author use the frozen sources to write questions without seeing the candidate, examples or results. Sample the full range of duties the agent advertises, including requests spanning different capability families. Freeze the questions and acceptable evidence, then evaluate a single fixed implementation against its baseline on the same inputs. Shared sources limit how far that result generalizes. When failures from that cohort guide another change, keep their original scores and use fresh independent questions to measure the new version.

## Run the portable check

Copy [verify_cited_answers.py](../scripts/verify_cited_answers.py) into the project's trusted evaluation area. It uses Python's standard library. Provide two UTF-8 JSONL files, one object per line. Both files identify each question by the same unique `id`. The cases contain `question` and `requirements`. Each requirement has a short `description` and one or more `alternatives`. An alternative gives its exact `source` URL and a list of `all` regexes that must match the claim. An optional `none` list excludes misleading wording. Use `source: null` for a specified absence-of-evidence response.

```json
{"id":"reservation","question":"Who approves a booking at the archive?","requirements":[{"description":"The archive manager approves","alternatives":[{"source":"https://docs.example.org/archive/booking","all":["archive","manager|supervisor","approv|confirm"]}]}],"maxExtraSources":0}
```

```json
{"id":"reservation","answer":"The archive manager confirms a booking. [Guide](https://docs.example.org/archive/booking)","exitCode":0}
```

```text
python verify_cited_answers.py cases.jsonl answers.jsonl
```

The report presents each missing condition, detected contradiction and extra source. Exit status 0 means every case passed. A measured program failure belongs in the answer's `exitCode`. For a trusted contradiction check, pass `--guards guards.json` with an array of objects containing `id`, `subject`, `bad` and an optional `except` regex. The optional `maxExtraSources` is a case-specific relevance threshold. Set it only when a source limit fits the actual task.

The verifier normalizes case, accents and whitespace. It checks a claim and its attached citation in the same paragraph, table row or bullet and carries its heading as context. Calibrate patterns using different valid phrasings and known counterexamples, including swapped citations in one paragraph, a citation detached from its claim and the wrong actor. Inspect apparent failures against the original wording. This is a mechanical evidence check. Semantic equivalence outside the patterns and the truth of a live page need separate review.

Use inline Markdown links, angle-bracket autolinks or literal URLs. Adjacent citations share the preceding claim. Each visible link label supports only its own destination. The check ignores HTML comments and Markdown image targets. Review reference-style links, complex markup and nested URL parentheses manually. Keep each wording check in a JSON array, even when the rubric needs just one regex.

When two requirements are missing yet every expected URL appears in the answer, read each sentence with its attached link. Two true statements can cite each other's sources. If the edition associates both statements correctly, send the repair to the owner who assembles the answer and keep the curators' accepted evidence.

When another agent consumes a structured version of the same answer, run at least one integration case through that handoff. A compound request with one documented condition and one unresolved condition exercises partial results. Verify that the consumer processes the documented claims, keeps the uncertainty visible and can resume the same review.

Report complete responses and covered conditions with their denominators. A broad response can contain every fact and still swamp the requested comparison with unrelated sources. Distinguish that failure from a missing fact, a stale product and a failed execution. Count inference used to write or review cases separately from inference used to answer. Replaying a stored provider receipt adds no new attempts. The original usage still belongs to its originating run.

After scoring, compare the evidence in each incomplete answer with any closing statement about what is unknown. An answer can establish an action under one label and then deny evidence for the same action under another. Record that semantic contradiction even when the fixed guards counted zero. Also check which withheld questions recombine familiar facts and which repeat an earlier intent in different words. Report both observations alongside the sealed scores.
