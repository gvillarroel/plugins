"""Score trusted case rubrics against the visible Markdown of source-backed answers."""
import argparse
import json
import re
import unicodedata
from pathlib import Path
from urllib.parse import urlsplit


# Allow balanced parentheses in common page names without consuming the link delimiter.
URL = r"https?://(?:[^\s()<>\[\]]|\([^\s()<>]*\))+"
LINK = re.compile(
    rf'(?P<image>!)?\[(?P<label>[^\[\]]*)\]\((?P<target>{URL})(?:\s+"[^"]*")?\)'
    rf'|<(?P<auto>{URL})>|(?P<bare>{URL})'
)


def fold(text):
    letters = unicodedata.normalize("NFKD", text.casefold())
    return " ".join("".join(c for c in letters if not unicodedata.combining(c)).split())


def records(path):
    return [json.loads(row) for row in Path(path).read_text(encoding="utf-8-sig").splitlines() if row.strip()]


def index(rows):
    keyed = {}
    for row in rows:
        key = row["id"]
        if not isinstance(key, str) or not key.strip() or key in keyed:
            raise ValueError(f"Invalid or duplicate id {key!r}")
        keyed[key] = row
    return keyed


def check_cases(cases):
    index(cases)
    if not cases:
        raise ValueError("The cohort is empty")
    for case in cases:
        if not case["requirements"] or not case["question"].strip():
            raise ValueError("Empty question or rubric for " + case["id"])
        cap = case.get("maxExtraSources")
        if cap is not None and (type(cap) is not int or cap < 0):
            raise ValueError("Invalid source allowance")
        for item in case["requirements"]:
            if not item["description"].strip() or not item["alternatives"]:
                raise ValueError("A requirement needs a description and an acceptable answer")
            for alt in item["alternatives"]:
                source = alt["source"]
                if source is not None and (not isinstance(source, str) or urlsplit(source).scheme != "https"
                                           or not urlsplit(source).hostname):
                    raise ValueError(f"Invalid source {source!r}")
                for key in ("all", "none"):
                    patterns = alt.get(key, [])
                    if not isinstance(patterns, list) or (key == "all" and not patterns):
                        raise ValueError(f"{key} must be a list of wording checks, with at least one for all")
                    for pattern in patterns:
                        if not isinstance(pattern, str) or not pattern.strip():
                            raise ValueError("Wording checks must be nonempty strings")
                        re.compile(pattern)


def blocks(answer):
    """Keep each table row, bullet and paragraph separate, retaining heading context."""
    headings, paragraph = [], []
    answer = re.sub(r"<!--.*?(?:-->|\Z)", "", answer, flags=re.DOTALL)
    for raw in [*answer.splitlines(), ""]:
        line = raw.strip()
        head = re.match(r"^(#{1,6})\s+(.+)$", line)
        item = re.match(r"^(?:\||[-*+] |\d+[.)] )", line)
        if not line or head or item:
            if paragraph:
                yield " ".join(headings), " ".join(paragraph)
                paragraph.clear()
        if head:
            level = len(head[1])
            headings[level - 1:] = [""] * max(0, level - len(headings) - 1) + [head[2]]
        elif line:
            paragraph.append(line)


def cited_segments(block):
    """Adjacent links share the preceding claim, with each label bound to its own target."""
    position, claim = 0, ""
    for match in LINK.finditer(block):
        between = block[position:match.start()]
        if re.search(r"\w", between):
            claim = between
        position = match.end()
        if match["image"]:
            yield claim, set()
            continue
        source = match["target"] or match["auto"] or match["bare"].rstrip(".,;|")
        label = match["label"] or ""
        yield f"{claim} {label}".strip(), {source.rstrip("/")}
    if re.search(r"\w", block[position:]):
        yield block[position:], set()


def score(case, answer, guards=(), exit_code=0):
    evidence, used, violations = [], set(), set()
    for heading, block in blocks(answer):
        for claim, urls in cited_segments(block):
            used.update(urls)
            if not re.search(r"\w", claim):
                continue
            wording = fold(heading + " " + claim)
            evidence.append((wording, urls))
            for guard in guards:
                if (re.search(guard["subject"], wording) and re.search(guard["bad"], wording)
                        and not re.search(guard.get("except", r"(?!)"), wording)):
                    violations.add(guard["id"])

    covered, missing, expected = [], [], set()
    for item in case["requirements"]:
        hits = []
        for alt in item["alternatives"]:
            source = alt["source"].rstrip("/") if alt["source"] else None
            if source:
                expected.add(source)
            if any((source is None or source in urls)
                   and all(re.search(p, claim) for p in alt["all"])
                   and not any(re.search(p, claim) for p in alt.get("none", []))
                   for claim, urls in evidence):
                hits.append(source)
        if hits:
            covered.append({"condition": item["description"], "sources": hits})
        else:
            missing.append(item["description"])
    extra = sorted(used - expected)
    cap = case.get("maxExtraSources")
    return {"complete": bool(answer.strip()) and exit_code == 0 and not missing and not violations and
            (cap is None or len(extra) <= cap), "covered": covered, "missing": missing, "extraSources": extra,
            "violations": sorted(violations), "exitCode": exit_code}


def report(cases, answers, guards=()):
    check_cases(cases)
    observed = index(answers)
    if observed.keys() != index(cases).keys():
        raise ValueError("The answer IDs must exactly match the cohort")
    for key, row in observed.items():
        if not isinstance(row.get("answer"), str) or type(row.get("exitCode", 0)) is not int:
            raise ValueError(f"Expected a text answer and an integer exitCode for {key!r}")
    results = {case["id"]: score(case, observed[case["id"]]["answer"], guards,
                                  observed[case["id"]].get("exitCode", 0)) for case in cases}
    def summary(rows):
        return {"complete": sum(r["complete"] for r in rows), "questions": len(rows),
                "covered": sum(len(r["covered"]) for r in rows),
                "required": sum(len(r["covered"]) + len(r["missing"]) for r in rows),
                "withContradiction": sum(bool(r["violations"]) for r in rows),
                "executionErrors": sum(r["exitCode"] != 0 for r in rows)}
    scopes = sorted({c.get("scope", "all") for c in cases})
    return {"summary": summary(list(results.values())),
            "byScope": {s: summary([results[c["id"]] for c in cases if c.get("scope", "all") == s]) for s in scopes},
            "cases": results}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cases", type=Path, help="Trusted JSONL with id, question and requirements")
    parser.add_argument("answers", type=Path, help="JSONL with matching id and answer, plus optional exitCode")
    parser.add_argument("--guards", type=Path, help="Optional JSON array of contradiction checks")
    args = parser.parse_args()
    guards = json.loads(args.guards.read_text(encoding="utf-8")) if args.guards else []
    outcome = report(records(args.cases), records(args.answers), guards)
    print(json.dumps(outcome, indent=2, ensure_ascii=False))
    return int(outcome["summary"]["complete"] != outcome["summary"]["questions"])


if __name__ == "__main__":
    raise SystemExit(main())
