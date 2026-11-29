# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Replay reviewed glossary claims against the selected domain's cited passages."""

import argparse
import hashlib
import json
from pathlib import Path


def coordinates(record):
    return tuple(record[field] for field in ("source_id", "sha256", "locator"))


def passage_index(documents, domain_id, sources):
    passages = {}
    for doc in documents:
        if doc["domain_id"] != domain_id or doc["source_id"] not in sources:
            continue
        pinned_hash = sources[doc["source_id"]]
        if pinned_hash and pinned_hash != doc["sha256"]:
            continue
        text = "\n\n".join(row["text"] for row in doc["passages"])
        if hashlib.sha256(text.encode("utf-8")).hexdigest() != doc["sha256"]:
            raise ValueError(
                f"Captured text differs from its digest for {doc['source_id']}."
            )
        for row in doc["passages"]:
            key = (doc["source_id"], doc["sha256"], row["locator"])
            if key in passages:
                raise ValueError(f"Duplicate captured passage at {key}.")
            passages[key] = row["text"]
    return passages


def has_quote(citation, passages):
    return bool(
        citation
        and citation.get("quote")
        and citation["quote"] in passages.get(coordinates(citation), "")
    )


def reviewed_modality(claim, witnesses):
    """Compare independently annotated claims and passages in their reviewed scope."""
    if "modality" not in claim and all("modality" not in w for w in witnesses):
        return {}
    choices = ("possible", "required")
    if claim.get("modality") not in choices or any(
        w.get("modality") not in choices for w in witnesses
    ):
        raise ValueError(
            "A modal review needs possible or required on the claim and each passage."
        )
    return {
        "claim_modality": claim["modality"],
        "modality_conflicts": [
            {k: w[k] for k in ("source_id", "sha256", "locator", "modality")}
            for w in witnesses
            if w["modality"] != claim["modality"]
        ],
    }


def verify(snapshot, documents, review, *, basis="primary", require_all_terms=False):
    if basis not in {"primary", "corpus"}:
        raise ValueError("Choose primary or corpus evidence.")
    domain = snapshot["domain"]
    if (
        review["domain_id"] != domain["id"]
        or type(review["domain_revision"]) is not int
        or review["domain_revision"] != domain["revision"]
    ):
        raise ValueError("The reviewed domain and revision must match the snapshot.")
    items = [row for row in snapshot["items"] if row["domain_id"] == domain["id"]]
    terms = {row["id"]: row for row in items if row["kind"] == "glossary"}
    sources = {
        row["id"]: (row.get("document") or {}).get("sha256")
        for row in items
        if row["kind"] == "source"
    }
    passages = passage_index(documents, domain["id"], sources)
    evaluations = []
    audited = set()
    for entry in review["terms"]:
        key = entry["term_id"]
        if key in audited or key not in terms or not entry["claims"]:
            raise ValueError(
                "Each term must identify one registered local entry and have reviewed claims."
            )
        audited.add(key)
        record = terms[key]
        current = record["description"] == entry["definition"]
        citation = record.get("evidence")
        verbatim = (
            has_quote(citation, passages)
            and citation.get("domain_id", domain["id"]) == domain["id"]
        )
        answers = []
        checked_ids = set()
        for claim in entry["claims"]:
            claim_id = claim["id"]
            if not claim_id or claim_id in checked_ids or not claim["question"].strip():
                raise ValueError(
                    f"Give each claim in {key} a question and a distinct ID."
                )
            checked_ids.add(claim_id)
            witnesses = claim["accepted_witnesses"]
            if not isinstance(witnesses, list):
                raise TypeError(
                    "Accepted witnesses must be a list of passage citations."
                )
            for witness in witnesses:
                if witness.get("domain_id", domain["id"]) != domain[
                    "id"
                ] or not has_quote(witness, passages):
                    raise ValueError(
                        f"The reviewed witness for {key}/{claim_id} differs from the local capture."
                    )
            modal_review = reviewed_modality(claim, witnesses)
            compatible = current and not modal_review.get("modality_conflicts")
            covered = (
                compatible
                and verbatim
                and any(
                    coordinates(citation) == coordinates(witness)
                    and witness["quote"] in citation["quote"]
                    for witness in witnesses
                )
            )
            answers.append(
                {
                    "id": claim_id,
                    "question": claim["question"],
                    **modal_review,
                    "covered_by_primary_citation": covered,
                    "supported_by_reviewed_corpus": compatible and bool(witnesses),
                    "supporting_passages": [
                        {
                            field: w[field]
                            for field in ("source_id", "sha256", "locator")
                        }
                        for w in witnesses
                    ],
                }
            )
        primary_supported = all(a["covered_by_primary_citation"] for a in answers)
        corpus_supported = all(a["supported_by_reviewed_corpus"] for a in answers)
        evaluations.append(
            {
                "term_id": key,
                "definition_matches_review": current,
                "verbatim_primary_quote": verbatim,
                "claims": answers,
                "all_claims_in_primary_citation": primary_supported,
                "all_claims_in_reviewed_corpus": corpus_supported,
                "passed": verbatim
                and (primary_supported if basis == "primary" else corpus_supported),
            }
        )
    if not evaluations:
        raise ValueError("Supply at least one reviewed term.")
    unreviewed = sorted(terms.keys() - audited)
    return {
        "domain_id": domain["id"],
        "domain_revision": domain["revision"],
        "registered_terms": len(terms),
        "reviewed_terms": len(evaluations),
        "unreviewed_term_ids": unreviewed,
        "basis": basis,
        "require_all_terms": require_all_terms,
        "results": evaluations,
        "passed": all(row["passed"] for row in evaluations)
        and (not require_all_terms or not unreviewed),
    }


def support_proposal(snapshot, documents, review, *, require_all_terms=False):
    """Prepare reviewed claims whose answers require evidence beyond the displayed citation."""
    result = verify(
        snapshot, documents, review, basis="corpus", require_all_terms=require_all_terms
    )
    if not result["passed"]:
        raise ValueError(
            "Resolve the corpus review findings before preparing supporting passages."
        )
    domain = result["domain_id"]
    changes = []
    for term, evaluation in zip(review["terms"], result["results"], strict=True):
        for claim, answer in zip(term["claims"], evaluation["claims"], strict=True):
            if answer["covered_by_primary_citation"]:
                continue
            witnesses = [
                {
                    "domain_id": domain,
                    **{
                        k: witness[k]
                        for k in ("source_id", "sha256", "locator", "quote")
                    },
                }
                for witness in claim["accepted_witnesses"]
            ]
            changes.append(
                {
                    "operation": "upsert",
                    "term_id": term["term_id"],
                    "definition_sha256": hashlib.sha256(
                        term["definition"].encode("utf-8")
                    ).hexdigest(),
                    "claim_id": claim["id"],
                    "question": claim["question"],
                    "witnesses": witnesses,
                }
            )
    return {
        "domain_id": domain,
        "expected_revision": result["domain_revision"],
        "changes": changes,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("snapshot", "documents", "review"):
        parser.add_argument(arg, type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--basis",
        choices=["primary", "corpus"],
        default="primary",
        help="Check the displayed citation or all passages accepted by the reviewer.",
    )
    mode.add_argument(
        "--emit-support-proposal",
        action="store_true",
        help="Print arguments for preview_glossary_support after verifying corpus evidence.",
    )
    parser.add_argument(
        "--require-all-terms",
        action="store_true",
        help="Fail if a glossary term in this domain has no reviewed entry.",
    )
    args = parser.parse_args()
    try:
        inputs = [
            json.loads(path.read_bytes())
            for path in (args.snapshot, args.documents, args.review)
        ]
        if args.emit_support_proposal:
            result = support_proposal(*inputs, require_all_terms=args.require_all_terms)
        else:
            result = verify(
                *inputs, basis=args.basis, require_all_terms=args.require_all_terms
            )
    except (KeyError, TypeError, ValueError, OSError) as error:
        parser.exit(2, f"{error}\n")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if args.emit_support_proposal or result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
