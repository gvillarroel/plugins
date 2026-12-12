#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.12"
# dependencies = ["harbor==0.18.0"]
# ///
"""Validate completed Harbor jobs and write a native JSON and Markdown report."""

from __future__ import annotations

import argparse
import copy
import json
import math
import statistics
from collections import Counter, defaultdict
from datetime import datetime, timezone
from importlib.metadata import version
from pathlib import Path
from typing import Any, Iterable

from pydantic import ValidationError

from harbor.models.job.config import JobConfig
from harbor.models.job.lock import JobLock
from harbor.models.job.result import JobResult
from harbor.models.trial.result import TimingInfo, TrialResult


REPORT_JSON = "final-report.json"
REPORT_MARKDOWN = "final-report.md"


def read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except FileNotFoundError as error:
        raise ValueError(f"Required Harbor artifact is missing: {path}") from error


def unique_fields(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("Duplicate field in Harbor artifact.")
    return result


def read_json(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(read_text(path), object_pairs_hook=unique_fields)
    except json.JSONDecodeError as error:
        raise ValueError(f"Invalid JSON in Harbor artifact {path}: {error}") from error
    if not isinstance(value, dict):
        raise ValueError(f"Expected a JSON object in Harbor artifact: {path}")
    validate_native_numbers(value, str(path))
    return value


def finite_number(value: Any, location: str) -> float | int:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{location} must be a finite number, not a boolean or string.")
    try:
        finite = math.isfinite(value)
    except OverflowError:
        finite = False
    if not finite:
        raise ValueError(f"{location} must be a finite number.")
    return value


def validate_native_numbers(value: Any, location: str) -> None:
    """Reject non-finite JSON and reward coercion before native model parsing."""
    if isinstance(value, float):
        finite_number(value, location)
    elif isinstance(value, dict):
        context = value.get("agent_result")
        if isinstance(context, dict):
            for field in ("n_input_tokens", "n_output_tokens", "n_cache_tokens", "cost_usd"):
                usage = context.get(field)
                if usage is not None:
                    finite_number(usage, f"{location}.agent_result.{field}")
                    if usage < 0 or (field != "cost_usd" and type(usage) is not int):
                        raise ValueError("Invalid Harbor usage count or cost.")
        verifier = value.get("verifier_result")
        rewards = verifier.get("rewards") if isinstance(verifier, dict) else None
        if isinstance(rewards, dict):
            for key, reward in rewards.items():
                finite_number(reward, f"{location}.verifier_result.rewards.{key}")
        for key, child in value.items():
            validate_native_numbers(child, f"{location}.{key}")
    elif isinstance(value, list):
        for index, child in enumerate(value):
            validate_native_numbers(child, f"{location}[{index}]")


def duration_ms(timing: TimingInfo | None) -> float | None:
    if timing is None or timing.started_at is None or timing.finished_at is None:
        return None
    try:
        elapsed = (timing.finished_at - timing.started_at).total_seconds() * 1000
    except TypeError as error:
        raise ValueError("Agent execution timestamps must use compatible timezones.") from error
    if elapsed < 0:
        raise ValueError("Agent execution finished before it started.")
    return elapsed


def agent_duration_ms(trial: TrialResult) -> float | None:
    if not trial.step_results:
        return duration_ms(trial.agent_execution)
    timings = [step.agent_execution for step in trial.step_results]
    values = [duration_ms(timing) for timing in timings]
    if not values or any(value is None for value in values):
        return None
    return sum(value for value in values if value is not None)


def model_identifier(trial: TrialResult) -> str:
    model = trial.agent_info.model_info
    if model is None:
        return "unknown"
    return f"{model.provider}/{model.name}" if model.provider else model.name


def exception_message(trial: TrialResult) -> str | None:
    if trial.exception_info is None:
        if any(step.exception_info is not None for step in (trial.step_results or ())):
            return "Step execution error"
        return None
    # Exception strings can contain prompts, credentials or verifier output.
    return "Trial execution error"


def complete_usage(trial: TrialResult):
    """Harbor sums known steps. A trial total requires every step for that field."""
    steps = trial.step_results
    if not steps:
        return trial.compute_token_cost_totals()
    contexts = [step.agent_result for step in steps]
    for ctx in contexts:
        if ctx is not None and ctx.n_input_tokens is not None and ctx.n_cache_tokens is not None:
            if ctx.n_cache_tokens > ctx.n_input_tokens:
                raise ValueError("Cached input exceeds total input tokens in a step.")

    def total(field):
        values = [getattr(ctx, field, None) for ctx in contexts]
        return None if None in values else sum(values)

    return tuple(total(key) for key in ("n_input_tokens", "n_cache_tokens", "n_output_tokens", "cost_usd"))


def trial_record(
    trial: TrialResult,
    *,
    result_path: Path,
    reward_key: str,
    pass_threshold: float,
) -> dict[str, Any]:
    finite_number(pass_threshold, "pass threshold")
    rewards = (
        trial.verifier_result.rewards
        if trial.verifier_result and trial.verifier_result.rewards
        else {}
    )
    for key, value in rewards.items():
        finite_number(value, f"{result_path}: reward {key}")
    reward = rewards.get(reward_key)
    error = exception_message(trial)
    passed = (
        error is None and isinstance(reward, (int, float)) and reward >= pass_threshold
    )
    n_input, n_cache, n_output, cost = complete_usage(trial)
    for name, value in (
        ("input tokens", n_input),
        ("cached input tokens", n_cache),
        ("output tokens", n_output),
        ("cost USD", cost),
    ):
        if value is not None:
            finite_number(value, f"{result_path}: {name}")
            if value < 0:
                raise ValueError(f"{result_path}: {name} cannot be negative.")
    if n_input is not None and n_cache is not None and n_cache > n_input:
        raise ValueError(f"{result_path}: cached input exceeds total input tokens.")
    total_tokens = (
        n_input + n_output if n_input is not None and n_output is not None else None
    )
    skills = sorted({Path(str(skill)).name for skill in trial.config.agent.skills})
    return {
        "id": str(trial.id),
        "trialName": trial.trial_name,
        "taskName": trial.task_name,
        "taskChecksum": trial.task_checksum,
        "source": trial.source,
        "agent": trial.agent_info.name,
        "agentVersion": trial.agent_info.version,
        "model": model_identifier(trial),
        "skills": skills,
        "reward": reward,
        "rewards": dict(rewards),
        "passed": passed,
        "error": error,
        "tokens": {
            "input": n_input,
            "cachedInput": n_cache,
            "output": n_output,
            "total": total_tokens,
        },
        "costUsd": cost,
        "agentLatencyMs": agent_duration_ms(trial),
        "resultPath": str(result_path.resolve()),
    }


def metric_summary(
    values: Iterable[float | int | None],
) -> dict[str, float | int] | None:
    observed = [
        float(finite_number(value, "reported metric"))
        for value in values
        if value is not None
    ]
    if not observed:
        return None
    total = sum(observed)
    finite_number(total, "reported metric total")
    return {
        "count": len(observed),
        "total": total,
        "average": statistics.fmean(observed),
        "stddev": statistics.pstdev(observed),
        "minimum": min(observed),
        "maximum": max(observed),
    }


def aggregate_trials(records: list[dict[str, Any]], requested: int) -> dict[str, Any]:
    passed = sum(1 for record in records if record["passed"])
    errors = sum(1 for record in records if record["error"] is not None)
    verifier_failures = sum(
        1 for record in records if record["error"] is None and not record["passed"]
    )
    return {
        "requestedTrials": requested,
        "completedTrials": len(records),
        "passedTrials": passed,
        "verifierFailedTrials": verifier_failures,
        "erroredTrials": errors,
        "passRate": passed / len(records) if records else 0,
        "reward": metric_summary(record["reward"] for record in records),
        "totalTokens": metric_summary(record["tokens"]["total"] for record in records),
        "agentLatencyMs": metric_summary(
            record["agentLatencyMs"] for record in records
        ),
        "costUsd": metric_summary(record["costUsd"] for record in records),
    }


def task_runtime(trial: dict[str, Any]) -> tuple[str, ...]:
    return (
        trial["taskName"], trial["taskChecksum"], trial["agent"],
        trial["agentVersion"], trial["model"],
    )


def summarize_breakdowns(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    grouped: dict[tuple[str, ...], list[dict[str, Any]]] = defaultdict(list)
    for record in records:
        grouped[task_runtime(record)].append(record)
    output = []
    for (task_name, checksum, agent, agent_version, model), group in sorted(grouped.items()):
        output.append(
            {
                "taskName": task_name,
                "taskChecksum": checksum,
                "agent": agent,
                "agentVersion": agent_version,
                "model": model,
                **aggregate_trials(group, len(group)),
            }
        )
    return output


def load_optional_lock(
    job_directory: Path,
) -> tuple[JobLock | None, dict[str, Any] | None]:
    lock_path = job_directory / "lock.json"
    if not lock_path.is_file():
        return None, None
    raw = read_json(lock_path)
    return JobLock.model_validate(raw), raw


def load_trials(
    job_directory: Path, job_result: JobResult, embedded: list[dict[str, Any]]
) -> list[tuple[TrialResult, Path]]:
    paths = sorted(job_directory.glob("*/result.json"))
    if paths:
        if not embedded:
            return [(TrialResult.model_validate(read_json(path)), path) for path in paths]
        children = [read_json(path) for path in paths]
        # Native parsing generates random defaults even for identical inputs.
        # Compare source records before coercion, independently of file order.
        def snapshot(trials):
            return sorted(json.dumps(t, sort_keys=True) for t in trials)

        if snapshot(embedded) != snapshot(children):
            raise ValueError("Embedded Harbor trials disagree with child results.")
        return [(TrialResult.model_validate(raw), path) for raw, path in zip(children, paths)]
    return [
        (trial, job_directory / trial.trial_name / "result.json")
        for trial in job_result.trial_results
    ]


def parse_job_result(raw: dict[str, Any]) -> JobResult:
    """Check progress before native integer coercion, including legacy field aliases."""
    stats = raw.get("stats")
    if not isinstance(stats, dict):
        raise ValueError("Missing Harbor job stats.")
    for key, alias in (("n_completed_trials", "n_trials"), ("n_errored_trials", "n_errors")):
        if key in stats and alias in stats and stats[key] != stats[alias]:
            raise ValueError("Conflicting Harbor progress counts.")
    for field in ("n_total_trials", "n_completed_trials", "n_trials", "n_errored_trials",
                  "n_errors", "n_running_trials", "n_pending_trials", "n_cancelled_trials", "n_retries"):
        source = raw if field == "n_total_trials" else stats
        if field in source and (type(source[field]) is not int or source[field] < 0):
            raise ValueError(f"Expected a nonnegative integer for {field}.")
    result = JobResult.model_validate(raw)
    if result.finished_at is not None:
        try:
            if result.finished_at < result.started_at:
                raise ValueError("Harbor job finished before it started.")
        except TypeError:
            raise ValueError("Harbor job timestamps must use compatible timezones.") from None
    return result


def completeness_problems(job_result: JobResult, trial_count: int) -> list[str]:
    problems: list[str] = []
    stats = job_result.stats
    if trial_count == 0:
        problems.append("job contains no trial results")
    if job_result.finished_at is None:
        problems.append("job has no finished_at timestamp")
    if job_result.n_total_trials != trial_count:
        problems.append(
            f"job declares {job_result.n_total_trials} trials but {trial_count} trial results exist"
        )
    if stats.n_completed_trials != trial_count:
        problems.append(
            f"job stats declare {stats.n_completed_trials} completed trials but {trial_count} results exist"
        )
    if stats.n_running_trials:
        problems.append(f"job still has {stats.n_running_trials} running trials")
    if stats.n_pending_trials:
        problems.append(f"job still has {stats.n_pending_trials} pending trials")
    return problems


def load_job(
    job_directory: Path,
    *,
    reward_key: str,
    pass_threshold: float,
    allow_incomplete: bool,
) -> dict[str, Any]:
    directory = job_directory.resolve()
    config_path = directory / "config.json"
    result_path = directory / "result.json"
    config = JobConfig.model_validate(read_json(config_path))
    raw_result = read_json(result_path)
    job_result = parse_job_result(raw_result)
    loaded_trials = load_trials(directory, job_result, raw_result.get("trial_results", []))

    # TrialResult defaults a missing ID to a new UUID on every parse.
    for trial, _ in loaded_trials:
        if "id" not in trial.model_fields_set:
            raise ValueError("Native trial ID missing from Harbor result.")
        if trial.config.job_id is not None and trial.config.job_id != job_result.id:
            raise ValueError("Harbor trial belongs to a different job.")
    ids = [str(trial.id) for trial, _ in loaded_trials]
    names = [trial.trial_name for trial, _ in loaded_trials]
    duplicate_ids = [value for value, count in Counter(ids).items() if count > 1]
    duplicate_names = [value for value, count in Counter(names).items() if count > 1]
    duplicates = sorted(set(duplicate_ids + duplicate_names))
    if duplicates:
        raise ValueError(
            f"Duplicate Harbor trial ids or names in {directory}: {duplicates}"
        )

    problems = completeness_problems(job_result, len(loaded_trials))
    # Harbor 0.18 counts top-level exceptions here. Step errors are
    # additionally accounted for in the reporter's observed outcomes.
    stats = job_result.stats
    errors = [t.exception_info for t, _ in loaded_trials if t.exception_info is not None]
    for field, observed in (("n_errored_trials", len(errors)),
                            ("n_cancelled_trials", sum(e.exception_type == "CancelledError" for e in errors))):
        if field in stats.model_fields_set and getattr(stats, field) != observed:
            problems.append(f"job stats {field} disagrees with trial results")
    records = [
        trial_record(
            trial,
            result_path=path,
            reward_key=reward_key,
            pass_threshold=pass_threshold,
        )
        for trial, path in loaded_trials
    ]
    missing_rewards = [
        record["trialName"]
        for record in records
        if record["reward"] is None and record["error"] is None
    ]
    if missing_rewards:
        problems.append(
            f"{len(missing_rewards)} trials have no '{reward_key}' reward: {missing_rewards}"
        )
    if problems and not allow_incomplete:
        raise ValueError(f"Incomplete Harbor job {directory}: " + "; ".join(problems))

    lock, raw_lock = load_optional_lock(directory)
    # JobConfig otherwise synthesizes a wall-clock label at parse time.
    label = config.job_name if "job_name" in config.model_fields_set and config.job_name else directory.name
    skill_provenance = summarize_skill_provenance(lock, records)
    return {
        "label": label,
        "jobDirectory": str(directory),
        "jobId": str(job_result.id),
        "startedAt": job_result.started_at.isoformat(),
        "finishedAt": job_result.finished_at.isoformat()
        if job_result.finished_at
        else None,
        "harborVersion": lock.harbor.version if lock else version("harbor"),
        "complete": not problems,
        "completenessProblems": problems,
        "skillProvenance": skill_provenance,
        "summary": aggregate_trials(records, job_result.n_total_trials),
        "breakdowns": summarize_breakdowns(records),
        "trials": records,
        "_lock": raw_lock,
    }


def summarize_skill_provenance(
    lock: JobLock | None,
    records: list[dict[str, Any]],
) -> list[dict[str, str | None]]:
    if lock is not None:
        unique: dict[tuple[str, str], dict[str, str | None]] = {}
        for trial in lock.trials:
            for skill in trial.skills:
                unique[(skill.name, skill.digest)] = {
                    "name": skill.name,
                    "digest": skill.digest,
                    "gitUrl": skill.git_url,
                    "gitCommitId": skill.git_commit_id,
                }
        return [unique[key] for key in sorted(unique)]
    names = sorted({name for record in records for name in record["skills"]})
    return [
        {"name": name, "digest": None, "gitUrl": None, "gitCommitId": None}
        for name in names
    ]


def canonical_lock(raw_lock: dict[str, Any]) -> dict[str, Any]:
    value = copy.deepcopy(raw_lock)
    value.pop("created_at", None)
    retry = value.get("retry")
    if isinstance(retry, dict):
        for field in ("include_exceptions", "exclude_exceptions"):
            if isinstance(retry.get(field), list):
                retry[field] = sorted(retry[field])
    trials = value.get("trials", [])
    for trial in trials:
        if not isinstance(trial, dict):
            continue
        trial.pop("skills", None)
        agent = trial.get("agent")
        if isinstance(agent, dict):
            agent.pop("skills", None)
    value["trials"] = sorted(
        trials,
        key=lambda trial: json.dumps(trial, sort_keys=True, separators=(",", ":")),
    )
    return value


def fairness_signature(job: dict[str, Any]) -> Counter[tuple[str, ...]]:
    """Count each exact task and runtime pairing, independent of trial order."""
    return Counter(task_runtime(trial) for trial in job["trials"])


def comparison_gap(baseline, candidate):
    """Use the same evidence boundary for numeric changes and matched counts."""
    if not all(job.get("complete", True) and job["trials"] for job in (baseline, candidate)):
        return "One or both jobs are empty or incomplete."
    if any(not item.strip() or item.strip().casefold() == "unknown"
           for trial in baseline["trials"] for item in task_runtime(trial)):
        return "A task or runtime identifier is missing."
    if baseline.get("jobId") is not None and baseline["jobId"] == candidate.get("jobId"):
        return "The jobs share a job identity."
    ids = {trial["id"] for trial in baseline["trials"] if "id" in trial}
    if any(trial.get("id") in ids for trial in candidate["trials"]):
        return "The jobs share trial identities."
    return None


def validate_comparison(jobs: list[dict[str, Any]]) -> dict[str, Any]:
    baseline = jobs[0]
    baseline_signature = fairness_signature(baseline)
    for job in jobs[1:]:
        if fairness_signature(job) != baseline_signature:
            raise ValueError(
                f"Harbor jobs '{baseline['label']}' and '{job['label']}' are not comparable: "
                "task checksums, agents, models, versions, or attempt counts differ."
            )

    locks = [job["_lock"] for job in jobs]
    if all(lock is not None for lock in locks):
        baseline_lock = canonical_lock(locks[0])
        for job, lock in zip(jobs[1:], locks[1:]):
            if canonical_lock(lock) != baseline_lock:
                raise ValueError(
                    f"Harbor lock drift between '{baseline['label']}' and '{job['label']}'. "
                    "Only skill provenance may differ in a fair skill comparison."
                )
        basis = "lock-and-trial-results"
        warning = None
    elif any(lock is not None for lock in locks):
        raise ValueError(
            "Comparison requires lock.json for every Harbor job or for none of them."
        )
    else:
        basis = "trial-results"
        warning = (
            "No lock.json files were available; comparability covers observed task checksums, "
            "agents, models, versions, and attempts but not every resolved job setting."
        )

    baseline_summary = baseline["summary"]
    observed = len(baseline["trials"])
    deltas = []
    for job in jobs[1:]:
        summary = job["summary"]
        gap = comparison_gap(baseline, job)
        deltas.append(
            {
                "baseline": baseline["label"],
                "candidate": job["label"],
                "unavailableReason": gap,
                "passRateDelta": None if gap else summary["passRate"] - baseline_summary["passRate"],
                "averageRewardDelta": None if gap else difference(
                    summary["reward"], baseline_summary["reward"], observed
                ),
                "averageTotalTokensDelta": None if gap else difference(
                    summary["totalTokens"], baseline_summary["totalTokens"], observed
                ),
                "averageAgentLatencyMsDelta": None if gap else difference(
                    summary["agentLatencyMs"], baseline_summary["agentLatencyMs"], observed
                ),
            }
        )
    return {
        "enabled": True,
        "baseline": baseline["label"],
        "fairnessBasis": basis,
        "warning": warning,
        "deltas": deltas,
    }


def difference(
    current: dict[str, Any] | None, baseline: dict[str, Any] | None, observed: int
) -> float | None:
    if current is None or baseline is None or current["count"] != observed or baseline["count"] != observed:
        return None
    return current["average"] - baseline["average"]


def percent(value: float) -> str:
    return f"{value * 100:.1f}%"


def number(value: float | int | None, digits: int = 1) -> str:
    if value is None:
        return "n/a"
    return f"{value:,.{digits}f}"


def measured(summary: dict[str, Any], field: str, digits: int, statistic: str = "average") -> str:
    metric = summary[field]
    if metric is None:
        return "n/a"
    value = number(metric[statistic], digits)
    if metric["count"] < summary["completedTrials"]:
        value += f" ({metric['count']}/{summary['completedTrials']})"
    return value


def markdown_cell(value: Any) -> str:
    text = str(value).replace("\r", " ").replace("\n", " ")
    return "".join(f"\\{c}" if c in "\\`*_[]<>|" else c for c in text)


def skill_label(job: dict[str, Any]) -> str:
    skills = job["skillProvenance"]
    if not skills:
        return "none"
    return ", ".join(
        f"{skill['name']}@{skill['digest'][:15]}" if skill["digest"] else skill["name"]
        for skill in skills
    )


def matched_tables(jobs: list[dict[str, Any]]) -> tuple[list[str], list[str]]:
    """Count each task and runtime once. Do not invent pairings between individual attempts."""
    baseline = jobs[0]
    expected = fairness_signature(baseline)

    def totals(job: dict[str, Any]) -> tuple[Counter, Counter]:
        passed = Counter(task_runtime(t) for t in job["trials"] if t["passed"])
        errors = Counter(task_runtime(t) for t in job["trials"] if t["error"] is not None)
        return passed, errors

    def score(passed: int, attempts: int, errors: int) -> str:
        note = f" ({errors} error{'s' if errors != 1 else ''})" if errors else ""
        return f"{passed}/{attempts}{note}"

    names = Counter(task for task, _ in {key[:2] for key in expected})
    base = markdown_cell(baseline["label"])
    overview = [
        "", "## Matched task outcomes", "",
        "| Candidate | Both | Baseline only | Candidate only | Neither | Errors |",
        "| --- | ---: | ---: | ---: | ---: | ---: |",
    ]
    details, notes = [], []
    left, left_errors = totals(baseline)
    for job in jobs[1:]:
        if fairness_signature(job) != expected:
            raise ValueError("Mismatched task, runtime or attempt counts in comparison.")
        candidate = markdown_cell(job["label"])
        gap = comparison_gap(baseline, job)
        if gap:
            overview.append(f"| {candidate} | n/a | n/a | n/a | n/a | n/a |")
            notes.extend(["", f"Comparison of {candidate} with {base}. {gap} Changes and pair counts are unavailable."])
            continue
        right, right_errors = totals(job)
        counts: Counter[str] = Counter()
        rows = []
        for key, attempts in sorted(expected.items()):
            a, b = left[key], right[key]
            if left_errors[key] or right_errors[key]:
                outcome = "Errors"
            elif a == b == attempts:
                outcome = "Both"
            elif a == attempts:
                outcome = "Baseline only"
            elif b == attempts:
                outcome = "Candidate only"
            else:
                outcome = "Neither"
            counts[outcome] += 1
            if outcome == "Both":
                continue
            task, checksum, agent, version, model = key
            if names[task] > 1:
                task += f" ({checksum[:12]})"
            runtime = markdown_cell(f"{agent} {version} / {model}")
            rows.append(
                f"| {markdown_cell(task)} | {runtime} | {score(a, attempts, left_errors[key])} "
                f"| {score(b, attempts, right_errors[key])} | {outcome} |"
            )
        overview.append(
            f"| {candidate} | {counts['Both']} | {counts['Baseline only']} "
            f"| {counts['Candidate only']} | {counts['Neither']} | {counts['Errors']} |"
        )
        if rows:
            details.extend([
                "", f"### {base} vs. {candidate}", "",
                f"| Task | Runtime | {base} | {candidate} | Passed every attempt |",
                "| --- | --- | ---: | ---: | --- |", *rows,
            ])
    overview.extend([
        "", "Each task counts once per runtime. A pass requires every attempt. "
        "Any execution error puts the pair in Errors.",
    ])
    if details:
        details[:0] = [
            "", "## Task differences and failures", "",
            "Counts show passes per attempt. Tasks passed on every attempt by both jobs are omitted.",
        ]
    return overview + notes, details


def render_markdown(report: dict[str, Any]) -> str:
    jobs = report["jobs"]
    comparison = report["comparison"]
    changes = {row["candidate"]: row for row in comparison["deltas"]}
    lines = [f"# {markdown_cell(report['title'])}", ""]
    if any(not job["complete"] for job in jobs):
        lines.extend(["**Preliminary results.** Some jobs are incomplete.", ""])
    lines.extend([
        "| Job | Passed / completed | Pass rate | Errors |" + (" Change vs baseline |" if changes else ""),
        "| --- | ---: | ---: | ---: |" + (" ---: |" if changes else ""),
    ])
    for job in jobs:
        summary = job["summary"]
        label = markdown_cell(job["label"]) + ("" if job["complete"] else " (incomplete)")
        completed = summary["completedTrials"]
        rate = percent(summary["passRate"]) if completed else "n/a"
        row = f"| {label} | {summary['passedTrials']} / {completed} | {rate} | {summary['erroredTrials']} |"
        if changes:
            delta = changes.get(job["label"])
            change = "Baseline" if delta is None else (
                f"{delta['passRateDelta'] * 100:+.1f} pp" if delta["passRateDelta"] is not None else "n/a"
            )
            row += f" {change} |"
        lines.append(row)

    if changes:
        lines.extend(["", "Changes in pass rate are in percentage points (pp)."])
    if comparison["warning"]:
        lines.extend(["", "Only observed trials could be matched. No job locks were available."])
    task_details = []
    if comparison["enabled"]:
        overview, task_details = matched_tables(jobs)
        lines.extend(overview)

    lines.extend([
        "",
        "## Trial results and resource use",
        "",
        "| Job | Completed / planned | Verifier failures | Mean reward | Mean tokens | Mean agent time (ms) | Cost (USD) |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ])
    for job in jobs:
        summary = job["summary"]
        missing = sum(t["reward"] is None and t["error"] is None for t in job["trials"])
        failures = str(summary["verifierFailedTrials"] - missing)
        if missing:
            failures += f" ({missing} unscored)"
        fields = [
            markdown_cell(job["label"]),
            f"{summary['completedTrials']} / {summary['requestedTrials']}",
            failures,
            measured(summary, "reward", 3),
            measured(summary, "totalTokens", 1),
            measured(summary, "agentLatencyMs", 1),
            measured(summary, "costUsd", 4, "total"),
        ]
        lines.append("| " + " | ".join(fields) + " |")

    if any(job["summary"][field] and job["summary"][field]["count"] < job["summary"]["completedTrials"]
           for job in jobs for field in ("reward", "totalTokens", "agentLatencyMs", "costUsd")):
        lines.extend(["", "Fractions show metric coverage. Average changes require full coverage in both jobs."])

    if changes:
        lines.extend([
            "",
            "### Changes in trial averages",
            "",
            "| Candidate | Reward | Tokens | Agent time (ms) |",
            "| --- | ---: | ---: | ---: |",
        ])
        for delta in comparison["deltas"]:
            fields = [
                markdown_cell(delta["candidate"]),
                number(delta["averageRewardDelta"], 3),
                number(delta["averageTotalTokensDelta"], 1),
                number(delta["averageAgentLatencyMsDelta"], 1),
            ]
            lines.append("| " + " | ".join(fields) + " |")

    lines.extend(task_details)
    lines.extend([
        "",
        "## Task results",
        "",
        "| Job | Task | Agent and model | Passed / completed | Errors | Mean reward | Mean tokens | Mean time (ms) |",
        "| --- | --- | --- | ---: | ---: | ---: | ---: | ---: |",
    ])
    for job in jobs:
        for row in job["breakdowns"]:
            fields = [
                markdown_cell(job["label"]),
                markdown_cell(row["taskName"]),
                markdown_cell(f"{row['agent']} {row.get('agentVersion', '')} / {row['model']}"),
                f"{row['passedTrials']} / {row['completedTrials']}",
                str(row["erroredTrials"]),
                measured(row, "reward", 3),
                measured(row, "totalTokens", 1),
                measured(row, "agentLatencyMs", 1),
            ]
            lines.append("| " + " | ".join(fields) + " |")

    failures = []
    for job in jobs:
        for trial in job["trials"]:
            if trial["passed"]:
                continue
            if trial["error"] is not None:
                outcome = "Execution error"
            elif trial["reward"] is None:
                outcome = "Missing reward"
            else:
                outcome = f"Verifier failure (reward {trial['reward']})"
            name = markdown_cell(f"{job['label']}/{trial['trialName']}")
            failures.append(f"- {name} — {outcome}")
    if failures:
        lines.extend(["", "## Failures and errors", "", *failures])

    lines.extend([
        "",
        "## Evaluation details",
        "",
        f"Trials pass when {markdown_cell(report['rewardKey'])} is at least {report['passThreshold']}.",
    ])
    if comparison["enabled"]:
        lines.append(f"The comparison used `{comparison['fairnessBasis']}`.")
        if comparison["warning"]:
            lines.append(comparison["warning"])
    lines.extend(["", "| Job | Skills | Harbor directory |", "| --- | --- | --- |"])
    for job in jobs:
        lines.append(
            f"| {markdown_cell(job['label'])} | {markdown_cell(skill_label(job))} | "
            f"{markdown_cell(job['jobDirectory'])} |"
        )
    lines.extend(["", f"Generated {markdown_cell(report['generatedAt'])}."])
    return "\n".join(lines) + "\n"


def build_report(
    job_directories: list[Path],
    *,
    title: str,
    reward_key: str,
    pass_threshold: float,
    compare: bool,
    allow_incomplete: bool,
    generated_at: str | None,
) -> dict[str, Any]:
    finite_number(pass_threshold, "pass threshold")
    jobs = [
        load_job(
            directory,
            reward_key=reward_key,
            pass_threshold=pass_threshold,
            allow_incomplete=allow_incomplete,
        )
        for directory in job_directories
    ]
    labels = [job["label"] for job in jobs]
    if len(set(labels)) != len(labels):
        raise ValueError(f"Harbor job labels must be unique: {labels}")
    if compare and len(jobs) < 2:
        raise ValueError("--compare requires at least two Harbor job directories.")
    comparison = (
        validate_comparison(jobs)
        if compare
        else {
            "enabled": False,
            "baseline": None,
            "fairnessBasis": None,
            "warning": None,
            "deltas": [],
        }
    )
    for job in jobs:
        job.pop("_lock", None)
    timestamp = generated_at or datetime.now(timezone.utc).isoformat()
    return {
        "schemaVersion": 1,
        "source": "harbor",
        "harborVersion": version("harbor"),
        "title": title,
        "generatedAt": timestamp,
        "rewardKey": reward_key,
        "passThreshold": pass_threshold,
        "comparison": comparison,
        "jobs": jobs,
    }


def write_report(
    report: dict[str, Any], output_directory: Path, overwrite: bool
) -> tuple[Path, Path]:
    serialized = json.dumps(report, indent=2, allow_nan=False) + "\n"
    markdown = render_markdown(report)
    directory = output_directory.resolve()
    directory.mkdir(parents=True, exist_ok=True)
    json_path = directory / REPORT_JSON
    markdown_path = directory / REPORT_MARKDOWN
    existing = [path for path in (json_path, markdown_path) if path.exists()]
    if existing and not overwrite:
        raise ValueError(
            "Refusing to overwrite existing report artifacts: "
            + ", ".join(str(path) for path in existing)
        )
    json_path.write_text(serialized, encoding="utf-8")
    markdown_path.write_text(markdown, encoding="utf-8")
    return json_path, markdown_path


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("job_directories", nargs="+", type=Path)
    parser.add_argument("--output-dir", type=Path, default=Path("harbor-report"))
    parser.add_argument("--title", default="Harbor Final Evaluation Report")
    parser.add_argument("--reward-key", default="reward")
    parser.add_argument("--pass-threshold", type=float, default=1.0)
    parser.add_argument("--compare", action="store_true")
    parser.add_argument("--allow-incomplete", action="store_true")
    parser.add_argument("--overwrite", action="store_true")
    parser.add_argument("--generated-at", help=argparse.SUPPRESS)
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    try:
        report = build_report(
            args.job_directories,
            title=args.title,
            reward_key=args.reward_key,
            pass_threshold=args.pass_threshold,
            compare=args.compare,
            allow_incomplete=args.allow_incomplete,
            generated_at=args.generated_at,
        )
        json_path, markdown_path = write_report(report, args.output_dir, args.overwrite)
    except ValidationError:
        raise SystemExit("Invalid Harbor artifact. Check the native schema and field types.") from None
    except (ValueError, OSError) as error:
        raise SystemExit(str(error)) from error
    print(
        json.dumps(
            {
                "reportJson": str(json_path),
                "reportMarkdown": str(markdown_path),
                "jobs": [
                    {
                        "label": job["label"],
                        "passed": job["summary"]["passedTrials"],
                        "completed": job["summary"]["completedTrials"],
                        "errors": job["summary"]["erroredTrials"],
                    }
                    for job in report["jobs"]
                ],
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
