"""Reader-facing comparisons and source-backed questions for the selected domain."""

import json
from collections import Counter, defaultdict
from hashlib import sha256
from pathlib import Path

from reportlab.platypus import KeepTogether, Paragraph, Spacer

from .domain_report_vocabulary import _coordinates, _current


def _profiles(domain):
    return json.loads(Path(__file__).with_name("reader_validation_questions.json").read_bytes()).get(domain, {})


def _scope_digest(study):
    scope = {
        "subjects": study.get("subjects", []),
        "sources": [{k: s.get(k) for k in ("source_id", "sha256", "status", "concepts", "relations", "observations")}
                    for s in sorted(study["sources"], key=lambda doc: doc["source_id"])],
        "model": {k: study["model"].get(k) for k in ("scope", "questions", "subjects", "concepts", "mappings", "relations", "specimen_cases")},
    }
    return sha256(json.dumps(scope, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _refs(witnesses, sources):
    from .domain_report import _internal

    links = {}
    for w in witnesses:
        n, _ = sources[w["source_id"]]
        locator = w["locator"]
        suffix = locator.rsplit(" · ", 1)[-1]
        label = f"¶{suffix}" if suffix.isdigit() else locator
        links[n, locator] = _internal(f"src-{n}", f"[{n:02d}]\u00a0{label}")
    return " · ".join(links.values())


def _topic_questions(study, profile, sources, domain, glossary=()):
    changes = study.get("corpus_changes")
    # Added domain sources can be approved before anyone aligns them into the study.
    # Answers retain their original scope until the applied study or its evidence changes.
    assigned = {s["source_id"]: s for s in study["sources"]}
    outside_study = bool(changes) and all(
        c["change"] == "added" and c["source_id"] not in assigned for c in changes
    )
    reviewed = (not study.get("corpus_changed") or outside_study) and profile.get("scope_sha256") == _scope_digest(study)
    answers = profile.get("answers", {}) if reviewed else {}
    for question in study["model"].get("questions", []):
        note = answers.get(question, {})
        citations = note.get("witnesses", [])
        for c in citations:
            doc = assigned.get(c["source_id"])
            if not doc or not _current(c, sources, domain) or doc["sha256"] != c["sha256"]:
                break
            if not any(r["locator"] == c["locator"] and c["quote"] in r["quote"]
                       for group in ("concepts", "relations", "observations") for r in doc[group]):
                break
        else:
            if citations:
                yield question, [note["answer"]], citations
                continue
        matches = [(q, a, w) for q, a, w in glossary if q == question and w and
                   all(_current(c, sources, domain) and c["source_id"] in assigned
                       and assigned[c["source_id"]]["sha256"] == c["sha256"] for c in w)]
        if len(matches) == 1:
            yield matches[0]
        else:
            yield question, ["Pending. No reviewed answer is available for this topic and source set."], []


def _glossary_questions(snapshot, profile, sources, domain):
    for term, row in snapshot.get("glossary_evidence", {}).items():
        if (row["id"], row["domain_id"]) != (term, domain):
            raise ValueError("The validation question belongs to another domain or glossary entry.")
        claims = defaultdict(list)
        for w in row["supporting_passages"]:
            if (w["domain_id"], w["term_id"], w["definition_sha256"]) != (domain, term, row["definition_sha256"]):
                raise ValueError("The validation witness belongs to a different term or definition.")
            claims[w["claim_id"], w["question"]].append(w)
        for (claim, question), witnesses in claims.items():
            current = [w for w in witnesses if w["version_status"] == "current" and _current(w, sources, domain)]
            if not current:
                yield question, ["Pending. The cited passages require review for the current source version."], []
                continue
            note = profile.get(f"{term}/{claim}", {})
            if (note.get("question") == question and note.get("definition_sha256") == row["definition_sha256"]
                    and {_coordinates(c) for c in note["witnesses"]} == {_coordinates(c) for c in current}):
                answers = [note["answer"]]
            else:
                answers = [f"“{c['quote']}”" for c in current]
            yield question, answers, current


def draw_validation_questions(story, snapshot, topics, sources):
    """Place reviewed questions after the index. Unanswered topic questions stay visible."""
    from .domain_report import STYLES, _approval_tag, _internal, _markup, _p, _reader_field, _section

    domain = snapshot["domain"]["id"]
    profiles = _profiles(domain)
    glossary = list(_glossary_questions(snapshot, profiles.get("glossary_claims", {}), sources, domain))
    groups = []
    for topic in topics:
        study = snapshot.get("ontology_models", {}).get(topic["id"])
        if study is None:
            continue
        if (study["domain_id"], study["topic_id"]) != (domain, topic["id"]):
            raise ValueError("The validation study belongs to another topic or domain.")
        rows = list(_topic_questions(study, profiles.get(topic["id"], {}), sources, domain, glossary))
        if rows:
            groups.append((topic["label"], rows, study.get("analysis_approval"), study))
    glossary = [row for row in glossary if all(row not in rows for _, rows, _, _ in groups)]
    if glossary:
        groups.append(("Questions about glossary terms", glossary, None, None))
    if not groups:
        return
    if any(is_topic for _, _, _, is_topic in groups):
        _section(story, "Evidence for the validation questions", "validation-context")
        for g, (group, rows, status, study) in enumerate(groups):
            if study is None:
                continue
            story.append(_p(group, "title"))
            if study.get("analysis_revision") is not None:
                specimens = len(study.get("subjects", []))
                scope = f"Study revision {study['analysis_revision']} · {len(study['sources'])} assigned sources"
                if specimens:
                    scope += f" · {specimens} specimens"
                story.append(_p(scope, "small"))
            for n, (question, _, witnesses) in enumerate(rows):
                anchor = f"validation-context-{g}-{n}"
                block = [Paragraph(f'<a name="{anchor}"/>{_markup(question)}', STYLES["title"])]
                for w in witnesses:
                    source = sources[w["source_id"]][1]
                    link = _refs([w], sources)
                    block.append(Paragraph(f'{_markup(source["title"])} {link} &nbsp; “{_markup(w["quote"])}”', STYLES["cite"]))
                if not witnesses:
                    block.append(_reader_field("Context needed", "A reviewed passage from the topic’s assigned sources that answers this question."))
                block.append(Paragraph(_internal(f"validation-answer-{g}-{n}", "Read the answer"), STYLES["small"]))
                story.extend(block)
    _section(story, "Validation questions", "validation-questions")
    pending_terms = {i["id"] for i in snapshot.get("items", []) if i["kind"] == "glossary" and i.get("approval_status") == "pending"}
    for g, (group, rows, status, is_topic) in enumerate(groups):
        story.append(_p(group, "title"))
        occurrences = Counter(question for question, _, _ in rows)
        for n, (question, answers, witnesses) in enumerate(rows):
            references = _refs(witnesses, sources) or "Pending source review."
            label = _markup(question)
            if occurrences[question] > 1 and witnesses and witnesses[0].get("claim_id"):
                claim = witnesses[0]
                label += " · " + _markup(claim["term_id"]) + " / " + _markup(claim["claim_id"])
            pending = status == "pending" or any(w.get("term_id") in pending_terms
                      or sources[w["source_id"]][1].get("approval_status") == "pending" for w in witnesses)
            block = [_reader_field("Question", f'<a name="validation-answer-{g}-{n}"/>' + label + _approval_tag("pending" if pending else None))]
            for answer_index, answer in enumerate(answers):
                text = _markup(answer)
                if len(answers) > 1:
                    text += "  " + _refs([witnesses[answer_index]], sources)
                block.append(_reader_field("Answer", text) if not answer_index else Paragraph(text, STYLES["body"]))
            block.append(_reader_field("Expected sources", references, "small"))
            if is_topic:
                block.append(Paragraph(_internal(f"validation-context-{g}-{n}", "Read supporting context" if witnesses else "Review missing context"), STYLES["small"]))
            block.append(Spacer(1, 7))
            story.append(KeepTogether(block))


def draw_specimen_comparison(story, study, checks, sources):
    """Show one observed, scoped finding per specimen, drawn from cases run in this topic."""
    from .domain_report import STYLES, _markup, _p

    domain = study["domain_id"]
    by_subject = defaultdict(list)
    compared = defaultdict(set)
    for row in checks["rows"]:
        by_subject[row["subject_id"]].append(row)
        if row["evidence"] and row["actual"] != "conflict":
            compared[row["concept_id"]].add(row["subject_id"])
    profile = _profiles(domain).get(study["topic_id"], {})
    contrast = {}
    if profile.get("scope_sha256") == _scope_digest(study):
        guide = profile.get("comparison", {})
        for case in guide.get("cases", []):
            match = next((r for r in by_subject[case["subject_id"]] if r["id"] == case["id"] and
                          r["concept_id"] == case["concept_id"] and r["evidence"] and r["status"] == "pass" and
                          all(_current(w, sources, domain) for w in r["evidence"])), None)
            if match:
                contrast[case["subject_id"]] = match
        if len(contrast) >= 2:
            story.append(_p(guide["heading"], "title"))
        else:
            contrast.clear()
    subjects = {s["id"]: s for s in study["subjects"]}
    remaining = [k for k in subjects if k not in contrast]
    for key in [*contrast, *remaining]:
        subject = subjects[key]
        if contrast and remaining and key == remaining[0]:
            story.append(_p("Other tested configurations", "title"))
        rows = by_subject[subject["id"]]
        observed = [r for r in rows if r["evidence"] and r["actual"] != "conflict"]
        selected = contrast.get(key) or max(observed, key=lambda r: len(compared[r["concept_id"]]), default=None)
        if selected is None:
            message = ("No test case was defined for this specimen." if not rows
                       else "The checks produced no single documented finding within the tested scopes.")
            story.append(KeepTogether([_p(subject["label"], "title"), _p(message)]))
            continue
        block = [_p(subject["label"], "title")]
        findings = defaultdict(list)
        for observation in selected["evidence"]:
            if observation["subject_id"] != subject["id"]:
                raise ValueError("The comparison observation belongs to another specimen.")
            findings[observation["qualifier"] or observation["quote"]].append(observation)
        for reading, observations in findings.items():
            current = [w for w in observations if _current(w, sources, domain)]
            if current:
                block.append(Paragraph(_markup(reading) + "  " + _refs(current, sources), STYLES["body"]))
            else:
                block.append(_p("The observation uses an earlier capture. Consult the specimen review for its evidence.", "small"))
        story.append(KeepTogether(block))
