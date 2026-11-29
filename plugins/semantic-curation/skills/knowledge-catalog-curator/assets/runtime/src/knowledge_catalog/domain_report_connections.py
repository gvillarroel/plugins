"""Read directed ontology statements in context, preserving the source passage and both roles."""

import hashlib
import json
import re
from functools import cache
from pathlib import Path

from .domain_schema_review import relation_key


def _signature(*fields):
    return hashlib.sha256(json.dumps(fields, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()


@cache
def _profiles():
    return {(r["domain_id"], r["topic_id"]): r for r in
            json.loads(Path(__file__).with_name("reader_connections.json").read_bytes())}


def _coordinates(ref):
    return tuple(ref.get(k) for k in ("source_id", "sha256", "locator", "quote"))


def _article(label):
    first = label.split()[0]
    initialism = re.match(r"^[A-Z]{2,}", first)
    vowel = first[0] in "AEFHILMNORSX" if initialism else first[0].lower() in "aeiou"
    return "an" if vowel else "a"


def sentence_parts(template, subject, obj):
    labels = {"subject": subject, "object": obj}

    def article(match):
        value = _article(labels[match[2]])
        return (value.capitalize() if match[1][0].isupper() else value) + " {" + match[2] + "}"

    normalized = re.sub(r"\b([Aa]n?) \{(subject|object)\}", article, template)
    return re.split(r"(\{subject\}|\{object\})", normalized)


class Connections:
    def __init__(self, bundle, topic, examples):
        self.nodes = topic["nodes"]
        self.schema = topic["schema_node_ids"]
        self.examples = examples
        self.domain = bundle["domain_id"]
        self.profile = _profiles().get((self.domain, bundle["topic_id"]), {})
        self.rows = {}
        for edges in examples.edges.values():
            for edge in edges:
                key = relation_key(edge)
                if key not in self.rows:
                    self.rows[key] = self._reading(edge)

    def _reading(self, edge):
        a, verb, z = relation_key(edge)
        subject, obj = self.nodes[a], self.nodes[z]
        fallback = "is a subtype of" if verb in {"is-a", "is_a"} else verb.replace("-", " ").replace("_", " ")
        template = "The {subject} " + fallback + " the {object}."
        witness = edge["evidence"][0]
        note = self.profile.get("readings", {}).get(" ".join((a, verb, z)))
        for ref in edge["evidence"] if note else ():
            sig = _signature(subject["label"], subject["definition"], verb, obj["label"], obj["definition"],
                             *_coordinates(ref), *relation_key(ref))
            if note["signature"] == sig:
                template, witness = note["sentence"], ref
                break
        return template, witness

    def adjacent(self, key):
        # Retain both directions for mixed-role concepts and cite each distinct
        # triple once, even when several captures or predicates share endpoints.
        keys = dict.fromkeys(relation_key(edge) for edge in self.examples.edges.get(key, ()))
        return sorted(keys, key=lambda k: (k[0] != key, self.nodes[k[2] if k[0] == key else k[0]]["label"], k))

    def category(self, category):
        members = {n["id"] for n in category["nodes"]}
        available = {key for n in members for key in self.adjacent(n)}
        preferred = self.profile.get("categories", {}).get(category["id"], ())
        chosen = [key for row in preferred if (key := tuple(row.split())) in available]
        if chosen:
            return chosen
        # Prefer a relationship within the branch and one at its boundary.
        internal = sorted(k for k in available if k[0] in members and k[2] in members)
        boundary = sorted(available.difference(internal))
        return internal[:1] + boundary[:1] or []

    def editorial(self, item, citations):
        if item.get("domain_id") != self.domain:
            return None
        refs = [c for c in citations if c.get("domain_id", self.domain) == self.domain
                and c.get("source_is_current", True) and all(_coordinates(c))]
        note = self.profile.get("editorial", {}).get(item["kind"] + "/" + item["id"])
        if note:
            key = note["canonical_id"]
            if key in self.schema:
                n = self.nodes[key]
                if any(note["signature"] == _signature(item["title"], item["description"],
                                                       n["label"], n["definition"], *_coordinates(c)) for c in refs):
                    return key
        pins = {_coordinates(c) for c in refs}
        matches = {key for (key, _, _), p in self.examples.passage_pins.items()
                   if key in self.schema and _coordinates(p) in pins
                   and (item["title"], item.get("description")) ==
                   (self.nodes[key]["label"], self.nodes[key]["definition"])}
        return next(iter(matches)) if len(matches) == 1 else None
