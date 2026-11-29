"""Choose source examples for reader-facing definitions from one applied topic."""

import json
from collections import defaultdict
from functools import cache
from pathlib import Path

from .domain_schema_review import _matches_pin, _pinned_sources, relation_key, source_relation_witnesses


@cache
def _profiles():
    path = Path(__file__).with_name("reader_definitions.json")
    return {(p["domain_id"], p["topic_id"]): p for p in json.loads(path.read_bytes())}


def taxonomy_views(domain_id, topics, roots):
    """Use editorial perspective labels only for the topic and taxonomy families reviewed together."""
    if len(topics) != 1 or not roots:
        return None
    topic, = topics
    views = _profiles().get((domain_id, topic["id"]), {}).get("taxonomy_views")
    if not views or not topic["schema_reviewed"] or topic["label"] != views["topic_title"]:
        return None
    parents = {node["id"] for node, _ in topic["subtype_branches"]}
    if (parents and parents <= set(views["types"]["roots"])
            and {root["id"] for root in roots} <= set(views["classifications"]["roots"])):
        return views
    return None


def _excerpt(text, limit=330):
    text = " ".join(text.split())
    if len(text) <= limit:
        return text
    first = text[:limit]
    stop = max(first.rfind(". "), first.rfind("? "), first.rfind("! "))
    if stop > 75:
        return first[:stop + 1]
    return first.rsplit(" ", 1)[0].rstrip(",;:") + "…"


class DefinitionExamples:
    def __init__(self, bundle, topic):
        self.nodes = topic["nodes"]
        self.samples = defaultdict(list)
        self.distinctions = defaultdict(list)
        self.related = defaultdict(list)
        self.edges = defaultdict(list)
        self.witnesses = source_relation_witnesses(bundle)
        profile = _profiles().get((bundle["domain_id"], bundle["topic_id"]), {})
        self.reviewed_categories = profile.get("categories", {})
        self.passage_pins = {}
        self.descriptions = {}
        source_rows = list(_pinned_sources(bundle))
        model = bundle["model"]
        self.readings = {}
        for card in (model.get("predicate_registry") or {}).get("definitions", []):
            for example in card.get("examples", []):
                self.readings.setdefault(relation_key(example), []).append(example)
        local = {(s["source_id"], n["id"]): (s, n) for s in source_rows for n in s["concepts"]
                 if _matches_pin(n, s, bundle)}
        for m in model["mappings"] if not bundle.get("partial_approval") else ():
            pair = local.get((m["source_id"], m["local_id"]))
            if pair is None or not _matches_pin(m, pair[0], bundle):
                continue
            source, native = pair
            key = m["canonical_id"]
            quote = native.get("quote", "").strip()
            if not quote or not native.get("locator") or not source.get("sha256"):
                continue
            pin = dict(source_id=source["source_id"], sha256=source["sha256"], locator=native["locator"])
            reviewed = profile.get("concepts", {}).get(key)
            if m["match"] in {"exact", "equivalent"}:
                witness = {**pin, "local_id": m["local_id"], "quote": quote}
                self.passage_pins[key, m["source_id"], m["local_id"]] = witness
                if (reviewed and self.nodes[key]["definition"] == reviewed["expected_definition"]
                        and witness == reviewed["witness"]):
                    self.descriptions[key] = (reviewed["text"], pin)
            if m["match"] == "distinct":
                self.distinctions[key].append(dict(**pin, label=native["label"], text=m["rationale"]))
                continue
            if m["match"] == "related":
                self.related[key].append(dict(**pin, label=native["label"], text=m["rationale"],
                                              related=True, verbatim=False))
                continue
            if m["match"] not in {"exact", "equivalent", "narrower"}:
                continue
            definition = self.nodes[key]["definition"].strip()
            local_text = native["definition"].strip()
            # Some corpora record the general definition followed by the specific
            # situation. Retain the second sentence as the worked example.
            detail = local_text[len(definition):].strip() if local_text.startswith(definition) else ""
            is_detail = bool(detail) and detail[0].isupper()
            text = detail if is_detail else _excerpt(quote)
            rank = (m["match"] == "narrower", not is_detail, len(text) < 30, len(text) > 330)
            self.samples[key].append((rank, dict(**pin, text=text, verbatim=not is_detail)))
        for values in self.samples.values():
            values.sort(key=lambda pair: pair[0])
        for edge in topic["relations"]:
            if relation_key(edge) not in topic["schema_edge_keys"]:
                continue
            evidence = [w for ref in edge["evidence"]
                        if (w := self.witnesses.get((ref["source_id"], *relation_key(ref))))]
            if not evidence:
                continue
            edge = {**edge, "evidence": evidence}
            self.edges[edge["from_id"]].append(edge)
            if edge["from_id"] != edge["to_id"]:
                self.edges[edge["to_id"]].append(edge)

    def example(self, key):
        if self.samples[key]:
            return self.samples[key][0][1]
        for edge in self.edges[key]:
            witness = next(iter(edge["evidence"]))
            if witness.get("quote") and witness.get("locator") and witness.get("sha256"):
                return {**witness, "text": _excerpt(witness["quote"]), "verbatim": True}
        if self.related[key]:
            return self.related[key][0]
        return None

    def category_example(self, category):
        members = {n["id"] for n in category["nodes"]}
        case = self._reviewed_category(category).get("example")
        if case and case["canonical_id"] in members:
            ref = case["witness"]
            if self.passage_pins.get((case["canonical_id"], ref["source_id"], ref["local_id"])) == ref:
                return {**ref, "text": case["text"], "verbatim": False}
        for edge in category["relations"]:
            if edge["from_id"] not in members or edge["to_id"] not in members:
                continue
            for case in self.readings.get(relation_key(edge), []):
                ref = case["witness"]
                w = self.witnesses.get((ref["source_id"], *relation_key(ref)))
                if w and all(ref[field] == w[field] for field in ("sha256", "quote", "locator")):
                    return {**w, "text": _excerpt(w["quote"]), "verbatim": True}
        for n in category["nodes"]:
            example = self.example(n["id"])
            if example:
                return example

    def category_question(self, category):
        return self._reviewed_category(category).get("question")

    def _reviewed_category(self, category):
        row = self.reviewed_categories.get(category["id"], {})
        if row.get("expected_definition") == category["definition"] and row.get("label") == category["label"]:
            return row
        return {}
