"""The local terms without an identity mapping, and their own source-native assertions."""

from collections import Counter, defaultdict

from .domain_semantics import pin_document_quote


def source_vocabulary(bundle, conn=None):
    mappings = defaultdict(list)
    for mapping in bundle["model"]["mappings"]:
        mappings[mapping["source_id"], mapping["local_id"]].append(mapping)
    groups = []
    for source in bundle["sources"]:
        sid = source["source_id"]
        local = {c["id"]: c for c in source["concepts"]}
        terms = {}
        for key, concept in sorted(local.items(), key=lambda pair: (pair[1]["label"].casefold(), pair[0])):
            aligned = mappings[sid, key]
            if not any(m["match"] in {"exact", "equivalent"} for m in aligned):
                terms[key] = {**concept, "mappings": aligned, "edges": [], "observations": []}
        if not terms:
            continue
        label_counts = Counter(c["label"].casefold() for c in local.values())
        edges = []
        passages = {}
        cache = {}
        scope = {"domain_id": bundle["domain_id"], "topic_id": bundle["topic_id"],
                 "source_id": sid, "sha256": source.get("sha256")}

        def check_scope(row):
            if any(row.get(field, value) != value for field, value in scope.items()):
                raise ValueError("The source vocabulary citation belongs to a different assignment.")

        def pin_quote(loc, quote):
            if conn is None or not loc or not quote:
                return "unverified", None
            return pin_document_quote(conn, scope["domain_id"], {**scope, "locator":loc, "quote":quote},
                                      cache, require_unique=True)

        def cite(row):
            check_scope(row)
            loc, quote = row.get("locator", ""), row.get("quote", "")
            passage = passages.setdefault(loc, {"num": len(passages) + 1, "locator": loc, "quotes": {}})
            if quote not in passage["quotes"]:
                status, pin = pin_quote(loc, quote)
                passage["quotes"][quote] = status
                if pin:
                    passage["text"] = pin["passage"]
            return passage["num"], list(passage["quotes"]).index(quote) + 1

        for term in terms.values():
            term["passage"] = cite(term)
        for edge in source["relations"]:
            members = {edge["from_id"], edge["to_id"]} & terms.keys()
            if members:
                subject = local[edge["from_id"]]["label"]
                obj = local[edge["to_id"]]["label"]
                edges.append({
                    **edge, "subject": subject, "object": obj, "passage": cite(edge),
                    "ambiguous_labels": label_counts[subject.casefold()] > 1 or label_counts[obj.casefold()] > 1,
                })
                for key in members:
                    terms[key]["edges"].append(len(edges))
        for observation in source.get("observations", []):
            term = terms.get(observation["local_id"])
            if term is None:
                continue
            check_scope(observation)
            loc, quote = observation["locator"], observation["quote"]
            passage = passages.get(loc)
            reference = None
            if passage and quote in passage["quotes"]:
                status = passage["quotes"][quote]
                reference = (passage["num"], list(passage["quotes"]).index(quote) + 1)
            else:
                status, _ = pin_quote(loc, quote)
            term["observations"].append({**observation, "citation_status": status, "passage": reference})
        groups.append({"source_id":sid, "title":source["title"], "sha256":scope["sha256"],
                       "terms":list(terms.values()), "edges":edges, "passages":list(passages.values())})
    return {"domain_id":bundle["domain_id"], "topic_id":bundle["topic_id"],
            "analysis_revision":bundle.get("analysis_revision"), "groups":groups}
