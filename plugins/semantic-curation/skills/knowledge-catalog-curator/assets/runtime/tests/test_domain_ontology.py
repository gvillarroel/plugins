import hashlib
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy

import pytest

from knowledge_catalog import domain_ontology as ontology
from knowledge_catalog.domains import DomainStore


def document(key, text):
    return dict(
        id=key,
        url=f"https://example.org/docs/{key}",
        title=key.title(),
        language="en",
        text=text,
        passages=[{"locator": "p1", "text": text}],
        sha256=hashlib.sha256(text.encode()).hexdigest(),
        fetched_at="2026-11-27T00:00:00Z",
    )


def revision(store):
    return store.open_domain("tools")["domain"]["revision"]


def create_domain(store):
    store.request_domain("tools", "Tools")
    for name in ("alpha", "beta", "gamma"):
        store.domain_action(
            "tools", "add", revision(store), {"kind": "taxonomy", "id": name, "title": name.title()}
        )
    store.domain_action(
        "tools", "add", revision(store), {"kind": "source", "id": "private-manual", "title": "Private manual"}
    )


def documents():
    return [
        document("alpha-reference", "Alpha runs a worker. The worker executes tasks remotely."),
        document("beta-reference", "Beta explicitly lacks a worker. A router sends requests."),
        document("alpha-mirror", "Alpha runs a worker. The worker executes tasks remotely."),
    ]


@pytest.fixture
def store(tmp_path):
    s = DomainStore(tmp_path / "catalog.db")
    create_domain(s)
    s.semantic._save_web_pages("tools", revision(s), documents())
    s.request_domain("elsewhere", "Another domain")
    return s


def graph(doc):
    alpha = doc["id"] != "beta-reference"
    citation = dict(locator="p1", quote=doc["text"])
    concepts = [dict(id="worker", label="Worker", definition="Executes a task.", **citation)]
    observations = [
        dict(
            subject_id="alpha" if alpha else "beta",
            local_id="worker",
            state="present" if alpha else "absent",
            qualifier="Reference product",
            **citation,
        )
    ]
    rels = []
    if alpha:
        concepts.append(dict(id="task", label="Task", definition="Work submitted to a worker.", **citation))
        rels.append(dict(from_id="worker", to_id="task", predicate="executes", **citation))
    else:
        concepts.append(dict(id="router", label="Router", definition="Routes requests.", **citation))
        observations.append(
            dict(
                subject_id="beta", local_id="router", state="present", qualifier="Request routing", **citation
            )
        )
    return dict(
        source_id=doc["id"],
        sha256=doc["sha256"],
        status="analyzed",
        note="Read the product reference.",
        concepts=concepts,
        observations=observations,
        relations=rels,
    )


def model():
    concepts = [
        dict(id=k, label=k.title(), definition=f"Canonical {k}.")
        for k in ("worker", "task", "router", "gateway")
    ]
    maps = []
    for doc in documents():
        for c in graph(doc)["concepts"]:
            maps.append(
                dict(
                    source_id=doc["id"],
                    local_id=c["id"],
                    canonical_id=c["id"],
                    match="equivalent",
                    rationale="The definition has the same scope.",
                )
            )
    maps.append(
        dict(
            source_id="beta-reference",
            local_id="router",
            canonical_id="gateway",
            match="related",
            rationale="Routing alone does not establish a gateway.",
        )
    )
    rel = dict(from_id="worker", to_id="task", predicate="executes")
    return dict(
        title="Working with tasks",
        scope="Task runtimes in the assigned product guides.",
        questions=["Which guide defines a worker?"],
        subjects=["alpha", "beta", "gamma"],
        schema_review={
            "concepts": [
                {"id": c["id"], "role": "schema", "reason": "Reusable task-runtime concept."}
                for c in concepts
            ],
            "relations": [
                {**rel, "role": "schema", "reason": "Executing a task is the defining role of a worker."}
            ],
        },
        concepts=concepts,
        mappings=maps,
        relations=[{**rel, "evidence": [{"source_id": "alpha-reference", **rel}]}],
    )


def stage(store, topic="task-runtimes"):
    for doc in documents():
        ontology.stage_source_ontology(store, "tools", topic, revision(store), graph(doc))
    return ontology.stage_source_ontology(
        store,
        "tools",
        topic,
        revision(store),
        dict(source_id="private-manual", sha256=None, status="unavailable", note="Authentication required."),
    )


def apply(store, topic="task-runtimes"):
    rev = revision(store)
    staged = ontology.preview_domain_ontology(store, "tools", topic, rev, model())
    return ontology.apply_domain_ontology(store, "tools", topic, rev, staged["proposal_id"])


def test_source_pages_count_cited_statements_and_distinct_passages_by_source_version(store):
    from knowledge_catalog.domain_ontology_tools import ontology_tools

    read = {fn.__name__: fn for fn in ontology_tools(store)}["read_domain_ontology"]
    args = dict(domain_id="tools", topic_id="task-runtimes", view="sources")
    zero = {"concepts": 0, "relations": 0, "observations": 0}
    assert all(r["citations_by_kind"] == zero for r in read(**args)["rows"])
    stage(store)
    expected = {"concepts": 2, "relations": 1, "observations": 1}
    draft = {r["source_id"]: r for r in read(**args)["rows"]}
    assert draft["alpha-reference"]["citations_by_kind"] == expected
    assert draft["alpha-reference"]["cited_passage_count"] == 1
    first_revision = apply(store)["analysis_revision"]

    previous = documents()[0]
    second = {"locator": "p2", "text": "The worker executes scheduled tasks."}
    body = previous["text"] + "\n\n" + second["text"]
    updated = {
        **previous,
        "passages": [*previous["passages"], second],
        "text": body,
        "sha256": hashlib.sha256(body.encode()).hexdigest(),
    }
    store.semantic._save_web_pages("tools", revision(store), [updated])
    source = graph(previous)
    source["sha256"] = updated["sha256"]
    source["relations"][0].update(locator="p2", quote=second["text"])
    ontology.stage_source_ontology(store, "tools", "task-runtimes", revision(store), source)
    second_revision = apply(store)["analysis_revision"]
    first = read(**args, revision=second_revision, limit=2)
    tail = read(**args, revision=second_revision, limit=2, offset=first["next_offset"])
    rows = {r["source_id"]: r for r in first["rows"] + tail["rows"]}
    assert tail["next_offset"] is None and len(rows) == first["total"] == 4
    assert rows["alpha-reference"]["citations_by_kind"] == expected
    assert rows["alpha-reference"]["cited_passage_count"] == rows["alpha-reference"]["passage_count"] == 2
    assert rows["alpha-mirror"]["cited_passage_count"] == 1
    assert rows["private-manual"]["citations_by_kind"] == zero
    assert rows["private-manual"]["cited_passage_count"] == 0
    historical = {r["source_id"]: r for r in read(**args, revision=first_revision)["rows"]}
    assert historical["alpha-reference"]["cited_passage_count"] == 1
    other = read(**{**args, "topic_id": "unstaged"})
    assert all(r["cited_passage_count"] == 0 for r in other["rows"])
    with pytest.raises(ValueError):
        read(**{**args, "domain_id": "elsewhere"}, revision=second_revision)


@pytest.mark.parametrize("damage", ["bytes", "locator", "count"])
def test_staging_validates_the_capture_even_when_the_quoted_sentence_survives(store, damage):
    doc = documents()[0]
    with store._transaction(write=True) as conn:
        if damage == "count":
            conn.execute("UPDATE domain_documents SET passage_count=2 WHERE domain_id='tools' AND source_id=?",
                         (doc["id"],))
        else:
            import json
            passages = [dict(p) for p in doc["passages"]]
            if damage == "bytes":
                passages[0]["text"] += " A later edit."
            else:
                passages.append(dict(passages[0]))
            conn.execute("UPDATE domain_documents SET passages=? WHERE domain_id='tools' AND source_id=?",
                         (json.dumps(passages), doc["id"]))
    with pytest.raises(ValueError, match="SHA-256"):
        ontology.stage_source_ontology(store, "tools", "task-runtimes", revision(store), graph(doc))


def test_source_passages_find_uncited_text_in_the_pinned_document(store):
    from knowledge_catalog.domain_ontology_tools import ontology_tools

    read = next(fn for fn in ontology_tools(store) if fn.__name__ == "read_domain_ontology")
    stage(store)
    original = documents()[0]
    rev1 = apply(store)["analysis_revision"]
    args = dict(domain_id="tools", topic_id="task-runtimes", view="source",
                source_id=original["id"], part="passages")
    first = read(**args, revision=rev1, citation_filter="cited")["rows"][0]
    assert first["citations_by_kind"] == {"concepts": 2, "relations": 1, "observations": 1}
    new_paragraphs = [*original["passages"], {"locator": "p2", "text": "🔍 Retrieval uses a worker."},
                      {"locator": "p3", "text": "Index RETRIEVAL has a [literal] query."},
                      {"locator": "long", "text": "🌐" * 16100 + " search target at the end"}]
    body = "\n\n".join(p["text"] for p in new_paragraphs)
    digest = hashlib.sha256(body.encode()).hexdigest()
    store.semantic._save_web_pages("tools", revision(store), [{**original, "passages": new_paragraphs,
                                                              "text": body, "sha256": digest}])
    ontology.stage_source_ontology(store, "tools", "task-runtimes", revision(store),
                                   {**graph(original), "sha256": digest})
    rev2 = apply(store)["analysis_revision"]
    filters = dict(revision=rev2, citation_filter="uncited", passage_query="retrieval", limit=1)
    front = read(**args, **filters)
    back = read(**args, **filters, offset=front["next_offset"])
    assert front["passage_coverage"] == {"captured": 4, "cited": 1, "uncited": 3, "unresolved_citations": {}}
    assert front["total"] == back["total"] == 2 and back["next_offset"] is None
    for page, locator in [(front, "p2"), (back, "p3")]:
        row, = page["rows"]
        assert row["locator"] == locator and row["citation_state"] == "uncited"
        assert row["read_domain_document"]["sha256"] == digest
        text = store.semantic.read_domain_document(**row["read_domain_document"])["passages"][0]["text"]
        assert text == body[row["offset"]:row["offset"] + row["length"]] == row["excerpt"]
    assert read(**args, revision=rev2, passage_query="[literal]")["total"] == 1
    late, = read(**args, revision=rev2, passage_query="search target")["rows"]
    pin = late["read_domain_document"]
    assert pin["offset"] == late["excerpt_offset"] > late["offset"] + 16000
    assert store.semantic.read_domain_document(**pin)["passages"][0]["text"] == late["excerpt"]
    old = read(**args, revision=rev1, passage_query="retrieval")
    assert old["sha256"] == original["sha256"] and old["version_status"] == "historical_verified"
    assert old["total"] == 0 and old["passage_coverage"]["captured"] == 1
    with pytest.raises(ValueError):
        read(**{**args, "domain_id": "elsewhere"}, revision=rev2)
    with pytest.raises(ValueError, match="no captured document"):
        read(**{**args, "source_id": "private-manual"}, revision=rev2)
    with pytest.raises(ValueError, match="applied topic"):
        read(**{**args, "view": "staged_source"})
    with pytest.raises(ValueError, match="passage filters"):
        read(**args, state="unknown")
    with store._transaction() as conn:
        conn.execute("UPDATE domain_documents SET passages=replace(passages, 'Retrieval', 'Altered') WHERE sha256=?",
                     (digest,))
    with pytest.raises(ValueError, match="differs"):
        read(**args, revision=rev2)


def test_source_term_observations_preserve_local_assessment_and_empty_result(store):
    from knowledge_catalog.domain_ontology_tools import ontology_tools

    stage(store)
    rev = apply(store)["analysis_revision"]
    read = {fn.__name__: fn for fn in ontology_tools(store)}["read_domain_ontology"]
    args = dict(domain_id="tools", topic_id="task-runtimes", revision=rev, view="source", part="observations")
    for source, state in (("alpha-reference", "present"), ("beta-reference", "absent")):
        result = read(**args, source_id=source, local_id="worker")
        assert result["total"] == 1 and result["local_term"] == {"id": "worker", "label": "Worker"}
        claim, = result["rows"]
        assert (claim["source_id"], claim["local_id"], claim["state"]) == (source, "worker", state)
        assert claim["read_domain_document"]["sha256"] == result["source"]["sha256"]
    empty = read(**args, source_id="alpha-reference", local_id="task")
    assert empty["local_term"]["id"] == "task" and not empty["rows"] and empty["total"] == 0
    with pytest.raises(ValueError, match="selected source ontology"):
        read(**args, source_id="beta-reference", local_id="task")
    with pytest.raises(ValueError, match="requires an applied source"):
        read(**{**args, "part": "relations"}, source_id="alpha-reference", local_id="worker")


def test_source_observations_intersect_specimen_state_and_term_before_paging(store):
    from knowledge_catalog.domain_ontology_tools import ontology_tools

    stage(store)
    revision = apply(store)["analysis_revision"]
    read = {fn.__name__: fn for fn in ontology_tools(store)}["read_domain_ontology"]
    args = dict(domain_id="tools", topic_id="task-runtimes", revision=revision,
                view="source", part="observations", source_id="beta-reference", limit=1)
    unfiltered = read(**args)
    assert unfiltered["total"] == 2 and unfiltered["next_offset"] == 1
    assert unfiltered["observation_filter_fields"] == ["local_id", "subject_id", "state"]
    page = read(**args, subject_id="beta", state="present")
    assert page["total"] == 1 and page["next_offset"] is None and page["counts"]["observations"] == 2
    assert [(r["subject_id"], r["local_id"], r["state"]) for r in page["rows"]] == [("beta", "router", "present")]
    assert page["observation_filters"] == {"subject_id": "beta", "state": "present"}
    assert read(**args, local_id="worker", subject_id="beta", state="present")["total"] == 0
    assert read(**args, subject_id="alpha")["rows"] == []
    assert read(**args, state="absent")["rows"][0]["qualifier"] == "Reference product"
    for comparison_state in ("unknown", "conflict"):
        with pytest.raises(ValueError, match="comparison states"):
            read(**args, state=comparison_state)
    with pytest.raises(ValueError, match="belonging"):
        read(**args, subject_id="unregistered")
    with pytest.raises(ValueError, match="part observations"):
        read(**{**args, "part": "relations"}, state="present")

    comparison = dict(domain_id="tools", topic_id="task-runtimes", revision=revision,
                      view="pattern", concept_id="worker")
    with pytest.raises(ValueError, match="belonging"):
        read(**comparison, subject_id="foreign-specimen")
    with pytest.raises(ValueError, match="comparison states"):
        read(**comparison, part="observations", state="unknown")
    with pytest.raises(ValueError, match="apply subject_id"):
        read(**comparison, part="mappings", subject_id="beta")
    with pytest.raises(ValueError, match="apply state"):
        read(**{**comparison, "view": "graph"}, state="absent")


def test_graph_view_pages_every_rdf_concept_and_edge_at_one_revision(store):
    from knowledge_catalog.domain_ontology_tools import ontology_tools

    topic = "task-runtimes"
    stage(store, topic)
    rev = apply(store, topic)["analysis_revision"]
    read = {fn.__name__: fn for fn in ontology_tools(store)}["read_domain_ontology"]
    query = dict(domain_id="tools", topic_id=topic, revision=rev, view="graph")
    first = read(**query, part="concepts", limit=1)
    assert first["counts"] == {"concepts": 2, "relations": 1, "total_concepts": 4, "omitted_concepts": 2}
    assert first["next_offset"] == 1
    store.domain_action("tools", "add", rev, {"kind": "source", "id": "later", "title": "Later"})
    second = read(**query, part="concepts", offset=first["next_offset"], limit=2)
    assert second["analysis_revision"] == rev and second["domain_revision"] > rev
    assert second["next_offset"] is None
    nodes = {row["id"]: row for row in first["rows"] + second["rows"]}
    assert set(nodes) == {"worker", "task"}
    assert all(row["degree"] == 1 for row in nodes.values())
    omitted = read(**query, part="omitted", limit=1)
    tail = read(**query, part="omitted", offset=omitted["next_offset"], limit=1)
    assert {row["id"] for row in omitted["rows"] + tail["rows"]} == {"router", "gateway"}
    assert omitted["total"] == 2 and omitted["counts"] == first["counts"] and tail["next_offset"] is None
    edges = read(**query, part="relations")["rows"]
    assert [(e["from_id"], e["predicate"], e["to_id"]) for e in edges] == [("worker", "executes", "task")]
    assert edges[0]["evidence_count"] == 1 and "evidence" not in edges[0]
    witness = read(
        **{**query, "view": "relation_evidence"}, from_id="worker", predicate="executes", to_id="task"
    )["rows"][0]
    assert witness["source_id"] == "alpha-reference" and "executes tasks" in witness["quote"]
    with pytest.raises(ValueError):
        read(**query, part="mappings")
    with pytest.raises(ValueError):
        read(**{**query, "domain_id": "elsewhere"}, part="relations")


def test_open_graph_tool_focus_is_scoped_to_domain_topic_and_revision(store):
    from knowledge_catalog.domain_server import domain_tools

    topic = "task-runtimes"
    stage(store, topic)
    rev = apply(store, topic)["analysis_revision"]
    open_domain = domain_tools(store)["open_domain"]
    args = dict(domain_id="tools", view="ontology_graph")
    assert open_domain(**args, concept_id="worker")["graph_focus"] == {
        "topic_id": topic,
        "concept_id": "worker",
        "analysis_revision": rev,
    }
    assert "graph_focus" not in open_domain(domain_id="tools")
    with pytest.raises(ValueError):
        open_domain(**args, topic_id="unrelated", concept_id="worker")
    with pytest.raises(ValueError):
        open_domain(**args, topic_id=topic, concept_id="unknown-concept")

    read = domain_tools(store)["read_domain_ontology"]
    query = dict(domain_id="tools", topic_id=topic, revision=rev, part="components")
    group, = read(**query, view="graph")["rows"]
    assert group == {"domain_id":"tools", "domain_revision":rev, "topic_id":topic, "analysis_revision":rev,
                     "layer":"schema", "anchor_id":"task", "node_ids":["task","worker"], "node_count":2, "edge_count":1,
                     "representative":{"from_id":"worker","predicate":"executes","to_id":"task",
                                       "from_label":"Worker","to_label":"Task"}}
    assert read(**query, view="source", source_id="alpha-reference")["rows"] == [
        {**group, "layer":"source", "source_id":"alpha-reference", "sha256":documents()[0]["sha256"]}]
    assert read(**query, view="source", source_id="beta-reference")["rows"] == []
    focus = dict(**args, topic_id=topic, analysis_revision=rev, component_anchor=group["anchor_id"])
    assert open_domain(**focus, concept_id="worker")["graph_focus"]["component_anchor"] == "task"
    for change in ({"analysis_revision":rev-1}, {"concept_id":"router"}, {"component_anchor":"worker"},
                   {"analysis_revision":None}, {"topic_id":None}, {"view":"workspace"}, {"domain_id":"elsewhere"}):
        with pytest.raises(ValueError):
            open_domain(**{**focus, **change})
    with pytest.raises(ValueError):
        read(**query, view="pattern", concept_id="worker")


def test_report_categories_are_scoped_editorial_groupings(store):
    topic = "task-runtimes"
    stage(store, topic)
    rev = revision(store)
    base = model()
    group = dict(
        id="execution", label="Execution", definition="The site of a task.", concepts=["worker", "task"]
    )
    for invalid in ([group, group], [group, {**group, "id": "other"}], [{**group, "concepts": ["missing"]}]):
        with pytest.raises(ValueError):
            ontology.preview_domain_ontology(store, "tools", topic, rev, {**base, "report_groups": invalid})
    proposal = ontology.preview_domain_ontology(
        store, "tools", topic, rev, {**base, "report_groups": [group]}
    )
    ontology.apply_domain_ontology(store, "tools", topic, rev, proposal["proposal_id"])
    result = ontology.read_domain_ontology(store, "tools", topic, "model")["model"]["model"]
    assert result["report_groups"] == [group]
    assert result["relations"] == base["relations"]


def test_topic_graph_alignment_absence_and_exact_document_coverage(store):
    rev = revision(store)
    manifest = ontology.ontology_manifest(store, "tools", "task-runtimes")
    assert manifest["coverage"]["pending"] == 4
    with pytest.raises(ValueError, match="Pending"):
        ontology.preview_domain_ontology(store, "tools", "task-runtimes", rev, model())
    stage(store)
    assert (
        ontology.read_domain_ontology(store, "tools", "task-runtimes", "source", "alpha-reference")[
            "review_state"
        ]
        == "draft"
    )
    applied = apply(store)
    assert (
        revision(store) == rev + 1
        and applied["coverage"]["unavailable"] == 1
        and not applied["coverage"]["complete"]
    )

    def read(view="summary", **kw):
        return ontology.read_domain_ontology(store, "tools", "task-runtimes", view, **kw)

    worker = read("pattern", concept_id="worker")
    assert worker["pattern"]["category"] == "shared" and worker["pattern"]["source_count"] == 2
    assert worker["pattern"]["source_assignment_count"] == 3 and worker["pattern"]["subject_count"] == 1
    assert [(cell["subject_id"], cell["state"]) for cell in worker["cells"]] == [
        ("alpha", "present"),
        ("beta", "absent"),
        ("gamma", "unknown"),
    ]
    assert worker["cells"][1]["observations"][0]["quote"].startswith("Beta explicitly lacks")
    task = read("pattern", concept_id="task")["pattern"]
    assert task["category"] == "single-source" and task["source_count"] == 1
    assert all(cell["state"] == "unknown" for cell in read("pattern", concept_id="gateway")["cells"])
    assert read("relations")["relations"][0]["evidence"][0]["source_id"] == "alpha-reference"
    assert read("source", source_id="beta-reference")["source"]["status"] == "analyzed"
    assert read("model")["model"]["review_state"] == "applied"
    assert store.open_domain("tools")["ontology_topics"][0]["analysis_revision"] == rev + 1
    assert not ontology.list_ontology_topics(store, "elsewhere")["topics"]


def test_stale_drafts_and_applied_history_keep_original_evidence(store):
    stage(store)
    old = apply(store)["analysis_revision"]
    other = document("beta-reference", "Beta now includes a worker.")
    store.semantic._save_web_pages("tools", old, [other])
    read = ontology.read_domain_ontology(store, "tools", "task-runtimes", revision=old)
    assert read["stale"] and read["changed_sources"] == [
        {
            "source_id": "beta-reference",
            "change": "changed",
            "previous_sha256": documents()[1]["sha256"],
            "current_sha256": other["sha256"],
        }
    ]
    assert ontology.ontology_manifest(store, "tools", "task-runtimes")["coverage"]["pending"] == 1
    with pytest.raises(ValueError, match="changed"):
        ontology.stage_source_ontology(
            store, "tools", "task-runtimes", revision(store), graph(documents()[1])
        )
    old_graph = ontology.read_domain_ontology(
        store, "tools", "task-runtimes", "source", "beta-reference", revision=old
    )["source"]
    assert old_graph["observations"][0]["state"] == "absent" and old_graph["sha256"] != other["sha256"]


def test_capture_and_alignment_checks_are_atomic(store):
    doc = documents()[0]
    source = graph(doc)
    rev = revision(store)
    for mutation, message in (
        ({"quote": "invented"}, "verbatim"),
        ({"locator": "another-place"}, "verbatim"),
    ):
        invalid = deepcopy(source)
        invalid["concepts"][0].update(mutation)
        with pytest.raises(ValueError, match=message):
            ontology.stage_source_ontology(store, "tools", "task-runtimes", rev, invalid)
    with pytest.raises(ValueError, match="not in this domain"):
        ontology.stage_source_ontology(store, "elsewhere", "task-runtimes", 1, source)
    stage(store)
    for mutation, error in (
        (lambda m: m["mappings"].pop(0), "alignment decision"),
        (lambda m: m["relations"][0].update(predicate="reversed"), "directed"),
        (lambda m: m["subjects"].remove("alpha"), "observed"),
        (lambda m: m["mappings"][0].update(local_id="does-not-exist"), "unknown"),
    ):
        wrong = model()
        mutation(wrong)
        with pytest.raises(ValueError, match=error):
            ontology.preview_domain_ontology(store, "tools", "task-runtimes", rev, wrong)
    assert (
        revision(store) == rev
        and ontology.read_domain_ontology(store, "tools", "task-runtimes")["analysis_revision"] is None
    )
    valid = ontology.preview_domain_ontology(store, "tools", "task-runtimes", rev, model())
    with pytest.raises(ValueError):
        ontology.apply_domain_ontology(store, "elsewhere", "task-runtimes", rev, valid["proposal_id"])
    updated = {**source, "note": "Updated evidence review."}
    with pytest.raises(ValueError, match="expected_stage_id"):
        ontology.stage_source_ontology(store, "tools", "task-runtimes", rev, updated)
    old_digest = ontology.stage_source_ontology(store, "tools", "task-runtimes", rev, source)["stage_id"]
    ontology.stage_source_ontology(store, "tools", "task-runtimes", rev, updated, old_digest)
    with pytest.raises(ValueError, match="after preview"):
        ontology.apply_domain_ontology(store, "tools", "task-runtimes", rev, valid["proposal_id"])
    again = ontology.preview_domain_ontology(store, "tools", "task-runtimes", rev, model())["proposal_id"]
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(
            pool.map(
                lambda _: ontology.apply_domain_ontology(store, "tools", "task-runtimes", rev, again),
                range(2),
            )
        )
    assert {r["already_applied"] for r in results} == {True, False} and revision(store) == rev + 1


def test_multicall_alignment_batches_resumable_removable_and_proposal_review(store):
    stage(store)
    rev = revision(store)
    args = (store, "tools", "task-runtimes", rev)
    data = model()
    header = {k: data[k] for k in ("title", "scope", "subjects", "questions", "schema_review")}
    schema = ontology.stage_ontology_alignment(
        *args, "schema", {"header": header, "concepts": data["concepts"]}
    )
    mappings = ontology.stage_ontology_alignment(*args, "mappings", {"mappings": data["mappings"]})
    ontology.stage_ontology_alignment(*args, "relations", {"relations": data["relations"]})
    manifest = ontology.ontology_manifest(store, "tools", "task-runtimes")
    assert {p["part_id"] for p in manifest["alignment_parts"]} == {"schema", "mappings", "relations"}
    saved = ontology.read_domain_ontology(
        store, "tools", "task-runtimes", "alignment_part", part_id="mappings"
    )
    assert saved["digest"] == mappings["digest"] and set(saved["source_pins"]) == {
        d["id"] for d in documents()
    }
    proposed = ontology.preview_domain_ontology(*args)["proposal_id"]
    view = ontology.read_domain_ontology(
        store, "tools", "task-runtimes", "pattern", concept_id="worker", proposal_id=proposed
    )
    assert (
        view["review_state"] == "proposed" and not view["draft_changed"] and view["analysis_revision"] is None
    )
    assert len(view["cells"]) == 3
    with pytest.raises(ValueError, match="expected_part_digest"):
        ontology.stage_ontology_alignment(*args, "schema", None)
    ontology.stage_ontology_alignment(*args, "schema", None, schema["digest"])
    with pytest.raises(ValueError, match="after preview"):
        ontology.apply_domain_ontology(*args, proposed)
    with pytest.raises(ValueError, match="topic header"):
        ontology.preview_domain_ontology(*args)
    ontology.stage_ontology_alignment(*args, "schema", {"header": header, "concepts": data["concepts"]})
    read = ontology.read_domain_ontology(store, "tools", "task-runtimes", "staged_source", "alpha-reference")
    edited = {**graph(documents()[0]), "note": "Revised extraction."}
    ontology.stage_source_ontology(*args, edited, read["source"]["stage_id"])
    with pytest.raises(ValueError, match="restage alignment batch"):
        ontology.preview_domain_ontology(*args)
    ontology.stage_ontology_alignment(*args, "mappings", {"mappings": data["mappings"]}, mappings["digest"])
    edge = ontology.read_domain_ontology(
        store, "tools", "task-runtimes", "alignment_part", part_id="relations"
    )
    ontology.stage_ontology_alignment(*args, "relations", {"relations": data["relations"]}, edge["digest"])
    final = ontology.preview_domain_ontology(*args)["proposal_id"]
    assert ontology.apply_domain_ontology(*args, final)["analysis_revision"] == rev + 1


def test_opposing_scoped_claims_remain_available_for_review(store):
    docs = documents()
    both = document("beta-reference", "Beta's local UI lacks a worker. Its hosted session can run a worker.")
    store.semantic._save_web_pages("tools", revision(store), [both])
    rev = revision(store)
    for doc in [docs[0], both, docs[2]]:
        local = graph(doc)
        if doc["id"] == "beta-reference":
            local["observations"] = [
                dict(
                    subject_id="beta",
                    local_id="worker",
                    state=state,
                    qualifier=scope,
                    locator="p1",
                    quote=quote,
                )
                for state, scope, quote in [
                    ("absent", "Local UI", "local UI lacks a worker"),
                    ("conditional", "Hosted session", "hosted session can run a worker"),
                ]
            ]
        ontology.stage_source_ontology(store, "tools", "task-runtimes", rev, local)
    ontology.stage_source_ontology(
        store,
        "tools",
        "task-runtimes",
        rev,
        dict(
            source_id="private-manual",
            sha256=None,
            status="out_of_scope",
            note="The private manual covers a different domain.",
        ),
    )
    applied = apply(store)
    assert applied["coverage"]["complete"] and applied["coverage"]["out_of_scope"] == 1
    detail = ontology.read_domain_ontology(store, "tools", "task-runtimes", "pattern", concept_id="worker")
    beta = next(c for c in detail["cells"] if c["subject_id"] == "beta")
    assert beta["state"] == "conflict" and beta["scope_review_required"]
    subject = ontology.read_domain_ontology(store, "tools", "task-runtimes", "subject", subject_id="beta")
    states = {p["id"]: p for p in subject["patterns"]}
    assert states["worker"]["state"] == "conflict" and states["worker"]["observation_count"] == 2
    assert states["gateway"]["state"] == "unknown"
    assert {o["qualifier"] for o in beta["observations"]} == {"Local UI", "Hosted session"}


def test_portable_and_local_releases_preserve_pinned_graphs(store, tmp_path):
    stage(store)
    apply(store)
    store.domain_action("tools", "review", revision(store))
    store.domain_action("tools", "publish", revision(store))
    bundle = store.published_domain("tools")["ontology_models"]
    store.domain_action(
        "tools",
        "edit",
        revision(store),
        {"kind": "source", "id": "private-manual", "description": "Different content description."},
    )
    manifest = ontology.ontology_manifest(store, "tools", "task-runtimes")
    assert manifest["coverage"]["pending"] == 1
    change = ontology.read_domain_ontology(store, "tools", "task-runtimes")["changed_sources"][0]
    assert change["source_id"] == "private-manual" and change["change"] == "changed"
    restored = DomainStore(tmp_path / "restored.sqlite")
    create_domain(restored)
    restored.semantic._save_web_pages("tools", revision(restored), documents())
    restored.domain_action("tools", "review", revision(restored))
    corrupted = deepcopy(bundle)
    corrupted["task-runtimes"]["sources"][0]["concepts"][0]["quote"] = "tampered"
    with pytest.raises(ValueError, match="verbatim"), restored._transaction(write=True) as c:
        ontology.restore_ontology_models(c, "tools", corrupted)
    with restored._transaction(write=True) as c:
        assert not ontology.current_ontology_models(c, "tools")
        ontology.restore_ontology_models(c, "tools", bundle)
        assert ontology.current_ontology_models(c, "tools") == bundle
        assert len(ontology.ontology_document_versions(c, "tools")) == 3
    assert (
        ontology.read_domain_ontology(restored, "tools", "task-runtimes")["stats"]["canonical_concepts"] == 4
    )
