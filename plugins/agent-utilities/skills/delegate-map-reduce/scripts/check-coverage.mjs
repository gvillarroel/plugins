/** Check an exhaustive map ledger against final worker results without calling a model. */
import { readFileSync } from "node:fs";
import { pathToFileURL } from "node:url";

function requireValue(condition, message) {
  if (!condition) throw new Error(message);
}

function index(rows, field, label) {
  requireValue(Array.isArray(rows), `Expected an array of ${label} records`);
  const keyed = new Map();
  for (const row of rows) {
    const id = row?.[field];
    requireValue(typeof id === "string" && id.trim(), `Missing ${label} ${field}`);
    requireValue(!keyed.has(id), `Duplicate ${label} ${id}`);
    keyed.set(id, row);
  }
  return keyed;
}

function checkResult(task, result, units) {
  const assigned = new Set(task.unit_ids);
  const covered = result.covered_unit_ids;
  requireValue(Array.isArray(covered) && covered.length === assigned.size &&
    new Set(covered).size === assigned.size && covered.every(id => assigned.has(id)),
    `${task.id} must cover each assigned unit exactly once`);
  requireValue(Array.isArray(result.gaps), `${task.id} needs a gaps array`);
  for (const gap of result.gaps) {
    requireValue(Array.isArray(gap.scope_unit_ids) && gap.scope_unit_ids.length &&
      gap.scope_unit_ids.every(id => assigned.has(id)), `${task.id} has an invalid gap scope`);
  }
  for (const [id, claim] of index(result.claims, "id", `claim in ${task.id}`)) {
    requireValue(typeof claim.text === "string" && claim.text.trim(), `Missing claim text for ${id}`);
    requireValue(Array.isArray(claim.evidence) && claim.evidence.length, `Missing evidence for ${id}`);
    for (const item of claim.evidence) {
      const unit = units.get(item.unit_id);
      requireValue(assigned.has(item.unit_id) && unit.source_id === item.source_id,
        `${id} cites an unassigned unit or mismatched source`);
      if (item.quote !== undefined) {
        requireValue(typeof item.quote === "string" && item.quote.trim(), `Empty quote in ${id}`);
        if (typeof unit.text === "string") {
          requireValue(unit.text.includes(item.quote), `Quote not found in ${item.unit_id} for ${id}`);
        }
      }
    }
  }
}

export function checkCoverage(plan, results) {
  const questions = index(plan.questions, "id", "question");
  const units = index(plan.units, "id", "unit");
  const tasks = index(plan.tasks, "id", "task");
  const observed = index(results, "task_id", "result");
  requireValue(questions.size && units.size, "An exhaustive plan needs questions and units");
  for (const [id, unit] of units) {
    requireValue(typeof unit.source_id === "string" && unit.source_id.trim(), `Missing source_id for ${id}`);
  }
  for (const id of observed.keys()) requireValue(tasks.has(id), `Unknown result ${id}`);
  const assignments = new Map([...questions.keys()].map(id => [id, new Set()]));
  const unresolved = [];
  let assigned = 0, covered = 0;
  for (const [id, task] of tasks) {
    requireValue(questions.has(task.question_id), `Unknown question for ${id}`);
    requireValue(Array.isArray(task.unit_ids) && task.unit_ids.length, `Empty assignment for ${id}`);
    const assignedUnits = assignments.get(task.question_id);
    for (const unitId of task.unit_ids) {
      requireValue(units.has(unitId), `Unknown unit for ${id}`);
      requireValue(!assignedUnits.has(unitId), `Duplicate assignment for ${task.question_id} and ${unitId}`);
      assignedUnits.add(unitId);
      assigned++;
    }
    const result = observed.get(id);
    if (result?.status !== "complete") {
      requireValue(!result || ["failed", "cancelled", "pending"].includes(result.status), `Invalid status for ${id}`);
      unresolved.push({ task_id: id, status: result?.status ?? "pending" });
      continue;
    }
    checkResult(task, result, units);
    covered += task.unit_ids.length;
  }
  const required = questions.size * units.size;
  const unassignedExamples = [];
  for (const [questionId, assignedUnits] of assignments) {
    if (unassignedExamples.length === 10) break;
    if (assignedUnits.size === units.size) continue;
    for (const unitId of units.keys()) {
      if (!assignedUnits.has(unitId)) unassignedExamples.push({ question_id: questionId, unit_id: unitId });
      if (unassignedExamples.length === 10) break;
    }
  }
  return { complete: covered === required, required, covered, unassigned: required - assigned,
    unassigned_examples: unassignedExamples, unresolved };
}

function read(path) {
  return readFileSync(path, "utf8").replace(/^\uFEFF/, "");
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  try {
    const [plan, results] = process.argv.slice(2);
    requireValue(process.argv.length === 4, "Usage: node check-coverage.mjs plan.json results.jsonl");
    const rows = read(results).split(/\r?\n/).filter(line => line.trim()).map(line => JSON.parse(line));
    const report = checkCoverage(JSON.parse(read(plan)), rows);
    console.log(JSON.stringify(report, null, 2));
    process.exitCode = report.complete ? 0 : 1;
  } catch (error) {
    console.error(error instanceof SyntaxError ? "Invalid JSON in plan or results" : error.message);
    process.exitCode = 2;
  }
}
