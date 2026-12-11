import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { checkCoverage } from "./check-coverage.mjs";

const plan = {
  questions: [{ id: "q1" }, { id: "q2" }],
  units: [{ id: "u1", source_id: "a", text: "Archive rules." }, { id: "u2", source_id: "b" }],
  tasks: [
    { id: "m1", question_id: "q1", unit_ids: ["u1", "u2"] },
    { id: "m2", question_id: "q2", unit_ids: ["u1", "u2"] },
  ],
};
const results = plan.tasks.map(task => ({
  task_id: task.id, status: "complete", covered_unit_ids: ["u2", "u1"], claims: [], gaps: [],
}));

test("zero findings and out-of-order results cover four distinct pairs", () => {
  const report = checkCoverage(plan, [...results].reverse());
  assert.ok(report.complete);
  assert.equal(report.covered, 4);
});

test("the plan cannot hide missing work by omitting tasks", () => {
  const report = checkCoverage({ ...plan, tasks: plan.tasks.slice(0, 1) }, results.slice(0, 1));
  assert.equal(report.complete, false);
  assert.equal(report.unassigned, 2);
  assert.deepEqual(report.unassigned_examples[0], { question_id: "q2", unit_id: "u1" });
});

test("failed and missing maps remain unresolved even with covered unit IDs", () => {
  const report = checkCoverage(plan, [{ ...results[1], status: "failed" }]);
  assert.equal(report.covered, 0);
  assert.deepEqual(report.unresolved, [{ task_id: "m1", status: "pending" }, { task_id: "m2", status: "failed" }]);
});

test("duplicated, unknown and incomplete assignments cannot offset missing pairs", () => {
  assert.throws(() => checkCoverage(plan, [...results, results[0]]), /Duplicate result/);
  assert.throws(() => checkCoverage(plan, [{ task_id: "unknown" }]), /Unknown result/);
  assert.throws(() => checkCoverage({ ...plan, tasks: [...plan.tasks, { ...plan.tasks[0], id: "m3" }] }, []), /Duplicate assignment/);
  for (const ids of [["u1", "u1"], ["u1"], ["u1", "u3"]]) {
    assert.throws(() => checkCoverage(plan, [{ ...results[0], covered_unit_ids: ids }]), /exactly once/);
  }
});

test("source and quote must agree with the assigned evidence", () => {
  const item = { source_id: "a", unit_id: "u1", quote: "Archive rules." };
  const verify = evidence => checkCoverage(plan, [
    { ...results[0], claims: [{ id: "c1", text: "There are rules.", evidence: [evidence] }] }, results[1],
  ]);
  assert.ok(verify(item).complete);
  assert.throws(() => verify({ ...item, source_id: "b" }), /mismatched source/);
  assert.throws(() => verify({ ...item, quote: "Ghost rules" }), /Quote not found/);
  assert.throws(() => checkCoverage(plan, [{ ...results[0], gaps: [{ scope_unit_ids: ["unknown"] }] }]), /gap scope/);
});

test("CLI distinguishes complete, partial and invalid runs from another directory", t => {
  const cwd = mkdtempSync(join(tmpdir(), "check-coverage-"));
  t.after(() => rmSync(cwd, { recursive: true, force: true }));
  const script = fileURLToPath(new URL("./check-coverage.mjs", import.meta.url));
  writeFileSync(join(cwd, "plan.json"), "\ufeff" + JSON.stringify(plan));
  const run = rows => {
    writeFileSync(join(cwd, "results.jsonl"), rows.map(row => JSON.stringify(row)).join("\r\n"));
    return spawnSync(process.execPath, [script, "plan.json", "results.jsonl"], { cwd, encoding: "utf8" });
  };
  assert.equal(run(results).status, 0);
  const partial = run([]);
  assert.equal(partial.status, 1);
  assert.equal(JSON.parse(partial.stdout).required, 4);
  assert.equal(run([...results, results[0]]).status, 2);
});
