import csv
import hashlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from zipfile import ZipFile

from check_catalog_questions import (alignment_inventory, captured_passages, check_alignment_witness,
                                     check_query, verify, verify_observation_inventory, verify_published_schema)
from rdflib import Graph, Literal, Namespace, RDF, URIRef


class CatalogQuestions(unittest.TestCase):
    def test_schema_projection_replays_every_arrow_and_omits_isolated_and_specimen_terms(self):
        from rdflib.namespace import OWL, PROV, RDFS, SKOS

        base = Namespace("urn:knowledge-catalog:library:lending:")
        kc = Namespace("urn:knowledge-catalog:vocabulary:")
        schema, evidence = Graph(), Graph()
        scheme = base["domain-ontology"]
        for prop, value in ((RDF.type, OWL.Ontology), (RDF.type, SKOS.ConceptScheme),
                            (OWL.versionInfo, Literal(3)), (RDFS.label, Literal("Lending"))):
            schema.add((scheme, prop, value))
        names = ["loan", "card", "fee", "specimen-f"]
        concepts = [dict(id=name, label=name.title(), definition="Meaning of " + name) for name in names]
        for concept in concepts[:2]:
            subject = base["canonical:" + concept["id"]]
            for prop, val in ((RDF.type, SKOS.Concept), (RDF.type, kc.CanonicalConcept), (SKOS.inScheme, scheme),
                              (SKOS.prefLabel, Literal(concept["label"])), (SKOS.definition, Literal(concept["definition"]))):
                schema.add((subject, prop, val))
        origin, target = base["canonical:loan"], base["canonical:card"]
        verb, edge = base["relation:requires"], base["canonical-edge:loan:requires:card"]
        schema.add((origin, verb, target))
        for prop, val in ((RDF.type, kc.DomainRelation), (kc.origin, origin), (kc.target, target), (kc.predicate, Literal("requires"))):
            schema.add((edge, prop, val))
        witness = base["edge:manual:borrow:requires:pass"]
        evidence.add((edge, PROV.wasDerivedFrom, witness))
        evidence.add((witness, RDF.type, kc.LocalRelation))
        arc = dict(from_id="loan", predicate="requires", to_id="card")
        reflexive = dict(from_id="fee", predicate="repeats", to_id="fee")
        review = dict(concepts=[dict(id=c, role="schema" if c != "specimen-f" else "specimen") for c in names],
                      relations=[dict(**e, role="schema") for e in (arc, reflexive)])
        model = dict(title="Lending", concepts=concepts, schema_review=review,
                     relations=[dict(**arc, evidence=[dict(source_id="manual", from_id="borrow", predicate="requires", to_id="pass")]), reflexive])
        bundle = dict(domain_id="library", topic_id="lending", analysis_revision=3, model=model)
        publication = dict(policy="connected-schema-v1", status="passed", invalid_relations=[], published_concepts=2,
                           published_relations=1, withheld_concepts=[{"id":"fee"}])
        alignments = {("manual","borrow","loan"):"exact", ("manual","pass","card"):"equivalent"}

        def check(terms, sources=evidence):
            return verify_published_schema(bundle, {"schema":terms, "evidence":sources}, publication, alignments)

        self.assertEqual(check(schema), dict(concepts=2, relations=1, source_witnesses=1, withheld_concepts=["fee"]))
        for extra in ((target, verb, origin), (base["canonical:fee"], RDF.type, kc.CanonicalConcept),
                      (base["subject:specimen-f"], RDF.type, kc.Subject), (origin, SKOS.prefLabel, Literal("Specimen F"))):
            with self.subTest(extra=extra), self.assertRaisesRegex(ValueError, "Published RDF differs"):
                check((schema + Graph()).add(extra))
        missing = schema + Graph()
        missing.remove((origin, verb, target))
        with self.assertRaisesRegex(ValueError, "1 missing"):
            check(missing)
        extra_witness = (evidence + Graph()).add((edge, PROV.wasDerivedFrom, base["edge:other"]))
        with self.assertRaisesRegex(ValueError, "unexpected source witnesses"):
            check(schema, extra_witness)
        alignments["manual", "borrow", "loan"] = "related"
        with self.assertRaisesRegex(ValueError, "does not support"):
            check(schema)

    def test_one_quote_can_document_two_specimens_in_different_roles(self):
        from copy import deepcopy

        kc = Namespace("urn:knowledge-catalog:vocabulary:")
        ident = Namespace("urn:knowledge-catalog:library:lending:")
        text = "The desk issues a pass and the branch accepts it."
        source = dict(source_id="guide", sha256="digest", status="analyzed", concepts=[{"id":"pass"}], observations=[])
        bundle = dict(domain_id="library", topic_id="lending", subjects=[{"id":"desk"}, {"id":"branch"}], sources=[source])
        source_graph, evidence = Graph(), Graph()
        local, owner = ident["local:guide:pass"], ident["source:guide"]
        source_graph.add((local, RDF.type, kc.LocalConcept))
        for subject, condition in [("desk", "while issuing"), ("branch", "when accepting")]:
            actor, node = ident["subject:" + subject], ident["observation:guide:" + subject]
            source_graph.add((actor, RDF.type, kc.Subject))
            for prop, val in [(RDF.type,kc.Observation),(kc.subject,actor),(kc.local,local),(kc.source,owner),
                              (kc.state,Literal("conditional")),(kc.qualifier,Literal(condition)),
                              (kc.locator,Literal("p1")),(kc.quote,Literal(text))]:
                source_graph.add((node,prop,val))
            source["observations"].append(dict(subject_id=subject, local_id="pass", state="conditional",
                                               qualifier=condition, locator="p1", quote=text))
        evidence += source_graph
        passages = {("guide","digest","p1"):{text}}

        def check(model, shared):
            return verify_observation_inventory(model, {"guide": (source_graph, "digest")}, shared, passages)

        self.assertEqual(check(bundle, evidence), {"guide":2})
        for field, bad in [("subject_id","branch"), ("state","absent"), ("qualifier","when accepting"),
                           ("subject_id","outside-topic"), ("local_id","other-pass"), ("state","unknown"),
                           ("quote","Missing passage.")]:
            with self.subTest(field=field, bad=bad):
                model = deepcopy(bundle)
                model["sources"][0]["observations"][0][field] = bad
                with self.assertRaises(ValueError):
                    check(model, evidence)
        evidence.add((ident["observation:guide:desk"], kc.subject, ident["subject:branch"]))
        with self.assertRaisesRegex(ValueError, "mismatched observation field"):
            check(bundle, evidence)
        evidence.remove((ident["observation:guide:desk"], kc.subject, ident["subject:branch"]))
        evidence.add((ident["observation:foreign"], RDF.type, kc.Observation))
        with self.assertRaisesRegex(ValueError, "set of RDF observation"):
            check(bundle, evidence)

    def test_membership_boundaries_and_source_qualified_mapping_records(self):
        # The branch manual distinguishes a library card from a student card.
        base = "urn:knowledge-catalog:library:lending:"
        v = Namespace("urn:knowledge-catalog:vocabulary:")
        archive = {"domain_id":"library","topic_id":"lending","sources":[],
                   "model":{"concepts":[{"id":"card"}],"mappings":[]}}
        rdf = {"schema":Graph(),"evidence":Graph()}
        canonical = URIRef(base+"canonical:card")
        rdf["schema"].add((canonical,RDF.type,v.CanonicalConcept))
        refs = []
        for branch in ("north","south"):
            term = {"id":"student","locator":"p1","quote":"Student cards are issued to students."}
            source = {"source_id":branch,"status":"analyzed","sha256":"a"*64,"concepts":[term]}
            archive["sources"].append(source)
            archive["model"]["mappings"].append({"source_id":branch,"local_id":"student","canonical_id":"card",
                                                 "match":"exact","rationale":"Originally aligned as identical."})
            owner, native = URIRef(base+"source:"+branch), URIRef(base+"local:"+branch+":student")
            node = URIRef(base+"alignment:"+branch+":student:card")
            for s,p,o in [(owner,v.sha256,Literal(source["sha256"])),(native,RDF.type,v.LocalConcept),(native,v.source,owner),
                          (native,v.locator,Literal("p1")),(native,v.quote,Literal(term["quote"])),(node,RDF.type,v.Alignment),
                          (node,v.local,native),(node,v.canonical,canonical),(node,v.match,Literal("exact")),
                          (node,v.rationale,Literal("Originally aligned as identical."))]:
                rdf["evidence"].add((s,p,o))
            refs.append({"source_id":branch,"sha256":source["sha256"],"quote":"issued to students.","locator":"p1"})
        refs.append({**refs[0],"locator":"p2","quote":"Visitors receive a temporary library card."})
        probe = {"source_id":"north","local_id":"student","canonical_id":"card","local_evidence":0,"scenario_evidence":2,
                 "scenario":"The documented visitor card", "local_applies":"no", "canonical_applies":"yes"}
        choices,terms,sources = alignment_inventory(archive,rdf)
        self.assertEqual(len(choices),2)
        def read(relation, local, shared):
            decision = {("north","student","card"):relation}
            return check_alignment_witness({**probe,"local_applies":local,"canonical_applies":shared},
                                           (decision,terms,sources),refs)["reading"]
        for relation in ("exact","equivalent","broader"):
            self.assertEqual(read(relation,"no","yes"),"contradicted")
        for relation in ("exact","equivalent","narrower"):
            self.assertEqual(read(relation,"yes","no"),"contradicted")
        for relation in ("exact","equivalent","broader","narrower","related","distinct"):
            self.assertEqual(read(relation,"yes","yes"),"no_counterexample")
            self.assertEqual(read(relation,"unknown","yes"),"inconclusive")
        self.assertEqual(read("narrower","no","yes"),"no_counterexample")
        self.assertEqual(read("broader","yes","no"),"no_counterexample")
        with self.assertRaisesRegex(ValueError,"local alignment anchor"):
            check_alignment_witness({**probe,"local_evidence":1},(choices,terms,sources),refs)
        with self.assertRaisesRegex(ValueError,"verified case citation"):
            check_alignment_witness({**probe,"scenario_evidence":-1},(choices,terms,sources),refs)
        with self.assertRaisesRegex(ValueError,"analyzed source"):
            check_alignment_witness(probe,(choices,terms,sources),[refs[0],refs[1],{**refs[2],"sha256":"b"*64}])
        with self.assertRaisesRegex(ValueError,"yes, no or unknown"):
            read("exact","no",False)
        node = URIRef(base+"alignment:north:student:card")
        rdf["evidence"].add((node,v.match,Literal("related")))
        with self.assertRaisesRegex(ValueError,"RDF alignment differs"):
            alignment_inventory(archive,rdf)
        rdf["evidence"].remove((node,v.match,Literal("related")))
        rdf["evidence"].add((URIRef(base+"alignment:other"),RDF.type,v.Alignment))
        with self.assertRaisesRegex(ValueError,"set of RDF alignment"):
            alignment_inventory(archive,rdf)

    def test_corpus_independently_pins_source_text_and_locator(self):
        body = "A worker carries out a task."
        sha = hashlib.sha256(body.encode()).hexdigest()
        topic = {"domain_id": "lab", "sources": [{"source_id": "s", "sha256": sha}]}
        doc = {
            "domain_id": "lab",
            "source_id": "s",
            "sha256": sha,
            "passages": [{"locator": "chapter 1", "text": body}],
        }
        found = captured_passages(topic, json.dumps([doc]))
        self.assertEqual(found["s", sha, "chapter 1"], {body})
        for bad in (
            {**doc, "domain_id": "other"},
            {**doc, "passages": [{"locator": "chapter 1", "text": "edited"}]},
        ):
            with self.assertRaisesRegex(ValueError, "topic and revision"):
                captured_passages(topic, json.dumps([bad]))

    def test_direction_layer_and_missing_questions(self):
        ref = {
            "source_id": "manual",
            "sha256": "a" * 64,
            "locator": "section 2",
            "quote": "Workers carry out tasks.",
        }
        csv_data = io.StringIO(newline="")
        w = csv.DictWriter(csv_data, fieldnames=list(ref))
        w.writeheader()
        w.writerow(ref)
        bundle = {
            "domain_id": "lab",
            "topic_id": "roles",
            "analysis_revision": 3,
            "model": {
                "questions": ["Who carries out a task?", "Which example is documented?"]
            },
        }
        schema_query = "ASK { <urn:worker> <urn:executes> <urn:task> }"
        example_query = "ASK { <urn:example> a <urn:worker> }"
        one = {
            "id": "worker",
            "question": bundle["model"]["questions"][0],
            "graph": "schema",
            "query": schema_query,
            "expected": True,
            "evidence": [ref],
        }
        second = {
            "id": "example",
            "question": bundle["model"]["questions"][1],
            "graph": "evidence",
            "query": example_query,
            "expected": True,
            "evidence": [ref],
        }
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "topic.zip"
            spec = Path(folder) / "cases.json"
            with ZipFile(path, "w") as z:
                z.writestr("analysis.json", json.dumps(bundle))
                z.writestr("ontology.ttl", "<urn:worker> <urn:executes> <urn:task> .")
                z.writestr("data.ttl", "<urn:example> a <urn:worker> .")
                z.writestr("evidence.csv", csv_data.getvalue())

            def run(*cases):
                spec.write_text(
                    json.dumps(
                        {"domain_id": "lab", "topic_id": "roles", "cases": cases}
                    )
                )
                return verify(path, spec)

            self.assertEqual(run(one)["status"], "incomplete")
            self.assertEqual(run(one, second)["status"], "passed")
            self.assertEqual(
                run(one, {**second, "graph": "schema"})["status"], "failed"
            )
            reversed_query = "ASK { <urn:task> <urn:executes> <urn:worker> }"
            self.assertEqual(
                run({**one, "query": reversed_query}, second)["status"], "failed"
            )
            with self.assertRaisesRegex(ValueError, "source reference"):
                run({**one, "evidence": [{**ref, "sha256": "b" * 64}]})
            with self.assertRaisesRegex(ValueError, "duplicate"):
                run(one, one)

            # An editorial reading lives on its own graph and never changes the factual union.
            tag = "<urn:knowledge-catalog:lab:roles:predicate-registry:3>"
            editorial = {**second, "graph": "predicate_notes", "query": f"ASK {{ {tag} a <urn:knowledge-catalog:vocabulary:PredicateRegistry> }}"}
            field = "urn:knowledge-catalog:vocabulary:"
            with self.assertRaisesRegex(ValueError, "one predicate-notes.ttl"):
                run(one, editorial)
            bundle["model"]["predicate_registry"] = {"reviewed_at_revision": 2}
            notes = (f"@prefix kc: <{field}> . {tag} a kc:PredicateRegistry; kc:domainId \"lab\"; "
                     'kc:topicId "roles"; kc:analysisRevision 3; kc:reviewedAtRevision 2 .')

            def write_notes(ttl):
                with ZipFile(path, "w") as z:
                    z.writestr("analysis.json", json.dumps(bundle))
                    z.writestr("ontology.ttl", "<urn:worker> <urn:executes> <urn:task> .")
                    z.writestr("data.ttl", "<urn:example> a <urn:worker> .")
                    z.writestr("evidence.csv", csv_data.getvalue())
                    z.writestr("predicate-notes.ttl", ttl)

            write_notes(notes)
            excluded = {**editorial, "id": "factual-union", "graph": "union", "expected": False}
            self.assertEqual(run(one, editorial, excluded)["status"], "passed")
            for wrong in (notes.replace('kc:domainId "lab"', 'kc:domainId "other"'),
                          notes.replace("kc:analysisRevision 3", "kc:analysisRevision 4"),
                          notes.replace("kc:reviewedAtRevision 2", "kc:reviewedAtRevision 3"),
                          notes + " <urn:foreign-card> kc:scope \"other\" ."):
                write_notes(wrong)
                with self.assertRaisesRegex(ValueError, "domain, topic and analysis revision"):
                    run(one, editorial)
                self.assertEqual(run(one, second)["status"], "passed")

    def test_embedded_captures_can_ground_a_claim_outside_the_exported_ledger(self):
        passage = {"locator": "p3", "text": "A receipt may also be issued by mail."}
        digest = hashlib.sha256(passage["text"].encode()).hexdigest()
        ref = {"source_id": "manual", "sha256": digest, "locator": "p3", "quote": "issued by mail"}
        document = {"source_id": "manual", "sha256": digest, "domain_id": "lending", "passages": [passage]}
        source = {"source_id": "manual", "sha256": digest, "status": "analyzed"}
        bundle = {"domain_id": "lending", "topic_id": "receipts", "analysis_revision": 9,
                  "sources": [source], "model": {"questions": ["What can the branch issue?"]}}
        with tempfile.TemporaryDirectory() as folder:
            archive, suite = Path(folder) / "files.zip", Path(folder) / "cases.json"
            suite.write_text(json.dumps({"domain_id": "lending", "topic_id": "receipts", "cases": [{
                "id":"receipt","question":"What can the branch issue?","graph":"schema",
                "query":"ASK {<urn:branch> <urn:issues> <urn:receipt>}","expected":True,"evidence":[ref]}]}))

            def export(docs):
                with ZipFile(archive, "w") as z:
                    z.writestr("analysis.json", json.dumps(bundle))
                    z.writestr("ontology.ttl", "<urn:branch> <urn:issues> <urn:receipt> .")
                    z.writestr("data.ttl", "")
                    z.writestr("evidence.csv", "source_id,sha256,locator,quote\n")
                    if docs is not None:
                        z.writestr("captured-documents.json", json.dumps(docs))

            export(None)
            with self.assertRaisesRegex(ValueError, "supply --corpus"):
                verify(archive, suite)
            export([document])
            result = verify(archive, suite)
            self.assertEqual((result["status"],result["citation_basis"]), ("passed","archived_captured_documents"))
            for docs, reason in (([], "differ from"), ([document,document], "topic and revision"),
                                 ([{**document,"domain_id":"foreign"}], "topic and revision"),
                                 ([{**document,"passages":[{**passage,"text":"Altered"}]}], "topic and revision")):
                export(docs)
                with self.assertRaisesRegex(ValueError, reason):
                    verify(archive, suite)
            export([document])
            other = Path(folder) / "independent.json"
            other.write_text(json.dumps([{**document,"domain_id":"foreign"}]))
            with self.assertRaisesRegex(ValueError, "topic and revision"):
                verify(archive, suite, other)

    def test_select_preserves_datatypes_and_blocks_external_datasets(self):
        graph = Graph().parse(data='<urn:s> <urn:p> "1", 1 .', format="turtle")
        q = "SELECT DISTINCT ?v WHERE {<urn:s> <urn:p> ?v}"
        ok, observed = check_query(graph, q, {"columns": ["v"], "rows": [['"1"']]})
        self.assertFalse(ok)
        self.assertEqual(len(observed["rows"]), 2)
        self.assertEqual(observed["missing_rows"], [])
        self.assertEqual(observed["unexpected_rows"], [(Literal(1).n3(),)])
        ok, observed = check_query(graph, q, {"columns": ["v"], "rows": [[Literal(1).n3()], ['"three"']]})
        self.assertFalse(ok)
        self.assertEqual(observed["missing_rows"], [('"three"',)])
        self.assertEqual(observed["unexpected_rows"], [('"1"',)])
        ok, observed = check_query(graph, q, {"columns": ["ability"], "rows": []})
        self.assertFalse(ok)
        self.assertEqual(observed["expected_columns"], ["ability"])
        self.assertNotIn("missing_rows", observed)
        for text in [
            "ASK FROM <urn:elsewhere> {?s ?p ?o}",
            "ASK {SERVICE <urn:remote> {?s ?p ?o}}",
        ]:
            with self.assertRaisesRegex(ValueError, "local ASK or SELECT"):
                check_query(graph, text, True)

    def test_each_case_reads_its_assigned_source_file_and_citations(self):
        prefix = "urn:knowledge-catalog:library:loans:"
        kc = "urn:knowledge-catalog:vocabulary:"
        refs = {
            sid: {"source_id": sid, "sha256": digest * 64, "locator": "p1",
                  "quote": "Rules for this branch."}
            for sid, digest in (("east", "e"), ("west", "b"))
        }
        bundle = {"domain_id": "library", "topic_id": "loans", "analysis_revision": 2,
                  "model": {"questions": ["Who issues a loan?"]},
                  "sources": [{**refs[sid], "status": "analyzed", "relations": [
                      {"from_id":"clerk","predicate":verb,"to_id":"loan","quote":refs[sid]["quote"],"locator":"p1"}
                  ]} for sid, verb in (("east","issues"),("west","records"))]}

        def turtle(sid, verb):
            return (f"@prefix kc: <{kc}> . @prefix r: <{prefix}relation:> . "
                    f"@prefix l: <{prefix}local:{sid}:> . @prefix s: <{prefix}source:> . "
                    f's:{sid} a kc:SourceOntology; kc:sha256 "{refs[sid]["sha256"]}"; kc:status "analyzed". '
                    f"l:clerk a kc:LocalConcept; kc:source s:{sid}; r:{verb} l:loan. "
                    f"l:loan a kc:LocalConcept; kc:source s:{sid}. "
                    f'<{prefix}edge:{sid}:clerk:{verb}:loan> a kc:LocalRelation; kc:source s:{sid}; kc:origin l:clerk; '
                    f'kc:predicate "{verb}"; kc:target l:loan; kc:locator "p1"; kc:quote "Rules for this branch.".\n')

        def case(sid, expected):
            return {"id": sid, "question": "Who issues a loan?", "graph": "source", "source_id": sid,
                    "query": f"ASK {{?who <{prefix}relation:issues> ?what}}",
                    "expected": expected, "evidence": [refs[sid]]}

        with tempfile.TemporaryDirectory() as folder:
            path, spec = Path(folder) / "domain.zip", Path(folder) / "cases.json"
            docs = {"east": turtle("east", "issues"), "west": turtle("west", "records")}

            def setup(native=None, extra=""):
                with ZipFile(path, "w") as out:
                    out.writestr("analysis.json", json.dumps(bundle))
                    out.writestr("ontology.ttl", "")
                    out.writestr("data.ttl", "".join(docs.values()) + extra)
                    for sid, ttl in docs.items():
                        out.writestr(f"source-rdf/{sid}.ttl", native if sid == "west" and native is not None else ttl)
                    tab = io.StringIO(newline="")
                    writer = csv.DictWriter(tab, fieldnames=list(refs["east"]))
                    writer.writeheader()
                    writer.writerows(refs.values())
                    out.writestr("evidence.csv", tab.getvalue())

            def run(*cases):
                spec.write_text(json.dumps({"domain_id":"library", "topic_id":"loans", "cases":cases}))
                return verify(path, spec)

            setup()
            east, west = case("east", True), case("west", False)
            results = run(east, west)
            self.assertEqual(results["status"], "passed")
            self.assertEqual(results["verified_source_edges"], {"east":1, "west":1})
            self.assertEqual([c["source_id"] for c in results["cases"]], ["east", "west"])
            self.assertEqual(run({**west, "expected": True})["status"], "failed")
            with self.assertRaisesRegex(ValueError, "outside its selected source"):
                run({**west, "evidence": [refs["east"]]})
            with self.assertRaisesRegex(ValueError, "analyzed captured document"):
                run({**west, "source_id": "unassigned"})
            with self.assertRaisesRegex(ValueError, "requires graph=source"):
                run({**west, "graph": "union"})
            setup(native=docs["east"])
            with self.assertRaisesRegex(ValueError, "domain, topic and capture"):
                run(west)
            mixed = f"<{prefix}local:west:clerk> <{prefix}relation:issues> <{prefix}local:east:loan> ."
            setup(native=docs["west"] + mixed)
            with self.assertRaisesRegex(ValueError, "scoped archived evidence"):
                run(west)
            setup(native=docs["west"] + mixed, extra=mixed)
            with self.assertRaisesRegex(ValueError, "leaves the source graph"):
                run(west)
            invented = f"<{prefix}local:west:clerk> <{prefix}relation:hides> <{prefix}local:west:loan> ."
            setup(native=docs["west"] + invented, extra=invented)
            self.assertEqual(run(east)["verified_source_edges"], {"east":1})
            with self.assertRaisesRegex(ValueError, "edges and cited source edge records differ"):
                verify(path, spec, all_source_edges=True)
            with self.assertRaisesRegex(ValueError, "edges and cited source edge records differ"):
                run(west)
            setup()
            original = docs["west"]
            for replacement, reason in (
                (original.replace('kc:target l:loan','kc:target l:loan, l:clerk'), "witness differs"),
                (original.replace('kc:quote "Rules for this branch."', 'kc:quote "Other rules."'), "witness differs"),
                (original.replace('; r:records l:loan', ''), "edges and cited"),
            ):
                docs["west"] = replacement
                setup()
                with self.assertRaisesRegex(ValueError, reason):
                    run(west)
