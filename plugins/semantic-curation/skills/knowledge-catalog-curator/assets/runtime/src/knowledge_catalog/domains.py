"""A catalog workspace. Each saved resource, change and release has an explicit owner."""

from __future__ import annotations

import json
import re
import sqlite3
from contextlib import closing, contextmanager
from datetime import UTC, datetime
from pathlib import Path

from . import domain_create, domain_home, domain_mcp, domain_ontology, domain_semantics
from . import domain_provider as google

KINDS = ("source", "ontology", "taxonomy", "glossary", "context", "evaluation", "operator")
ITEM_FIELDS = {"id", "kind", "title", "subtype", "description", "reference", "access", "operator_id"}
SCHEMA = """
CREATE TABLE IF NOT EXISTS domains (
  id TEXT PRIMARY KEY, title TEXT NOT NULL, description TEXT NOT NULL, binding TEXT NOT NULL,
  revision INTEGER NOT NULL, status TEXT NOT NULL, example INTEGER NOT NULL DEFAULT 0
);
CREATE UNIQUE INDEX IF NOT EXISTS owned_binding ON domains(binding) WHERE binding != '';
-- Native creation reserves the route before Google creates a resource or an editorial row exists.
CREATE TABLE IF NOT EXISTS domain_homes (
  domain_id TEXT PRIMARY KEY, project TEXT NOT NULL, location TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS domain_homes_by_project ON domain_homes(project, domain_id);
CREATE TABLE IF NOT EXISTS google_identities (
  domain_id TEXT PRIMARY KEY REFERENCES domains(id), uid TEXT NOT NULL UNIQUE
);
CREATE TABLE IF NOT EXISTS google_hierarchy (
  domain_id TEXT PRIMARY KEY REFERENCES domains(id), canonical_binding TEXT NOT NULL UNIQUE,
  parent_binding TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS editorial_hierarchy (
  domain_id TEXT PRIMARY KEY REFERENCES domains(id), parent_id TEXT NOT NULL REFERENCES domains(id),
  CHECK(domain_id <> parent_id)
);
CREATE INDEX IF NOT EXISTS editorial_parent_lookup ON editorial_hierarchy(parent_id);
CREATE INDEX IF NOT EXISTS google_parent_lookup ON google_hierarchy(parent_binding);
CREATE TABLE IF NOT EXISTS google_domain_creations (
  project TEXT NOT NULL, location TEXT NOT NULL, binding TEXT NOT NULL, operation TEXT NOT NULL UNIQUE
);
CREATE TABLE IF NOT EXISTS google_import_receipts (
  domain_id TEXT NOT NULL REFERENCES domains(id), binding TEXT NOT NULL, step TEXT NOT NULL,
  value TEXT NOT NULL, PRIMARY KEY(domain_id,binding,step)
);
CREATE TABLE IF NOT EXISTS items (
  domain_id TEXT NOT NULL REFERENCES domains(id), kind TEXT NOT NULL, id TEXT NOT NULL,
  title TEXT NOT NULL, subtype TEXT NOT NULL, description TEXT NOT NULL, reference TEXT NOT NULL,
  access TEXT NOT NULL, operator_id TEXT NOT NULL, origin TEXT NOT NULL,
  PRIMARY KEY(domain_id,kind,id)
);
CREATE TABLE IF NOT EXISTS history (
  domain_id TEXT NOT NULL REFERENCES domains(id), revision INTEGER NOT NULL,
  action TEXT NOT NULL, at TEXT NOT NULL, note TEXT NOT NULL, PRIMARY KEY(domain_id,revision)
);
CREATE TABLE IF NOT EXISTS releases (
  domain_id TEXT PRIMARY KEY REFERENCES domains(id), revision INTEGER NOT NULL, snapshot TEXT NOT NULL
);
"""


def domain_path(home: Path | str) -> Path:
    return Path(home).expanduser() / "domains.sqlite3"


def _string(value, field, limit=4096, required=False):
    if not isinstance(value, str) or len(value) > limit or "\0" in value:
        raise ValueError(f"Invalid value for {field}. The limit is {limit} characters.")
    value = value.strip()
    if required and not value:
        raise ValueError(f"The {field} field is required.")
    return value


def _id(value):
    if not isinstance(value, str) or not re.fullmatch(r"[a-z][a-z0-9-]{0,62}", value):
        raise ValueError(
            "An ID must begin with a lowercase letter and contain up to 63 lowercase letters, digits or hyphens."
        )
    return value


def _kind(value):
    if value not in KINDS:
        raise ValueError("Unknown item type.")
    return value


def _fields(payload, allowed):
    if not isinstance(payload, dict) or payload.keys() - allowed:
        raise ValueError("The operation contains unknown fields.")


def _revision(domain, expected):
    if type(expected) is not int or expected != domain["revision"]:
        raise ValueError("The revision changed. Reopen the domain and try again.")


def _log(conn, domain_id, revision, action, note=""):
    conn.execute(
        "INSERT INTO history VALUES (?,?,?,?,?)",
        (domain_id, revision, action, datetime.now(UTC).isoformat(), note),
    )


def _history_entry(row):
    """Render legacy system events in English while preserving the original audit note."""
    entry = dict(row)
    action, note = entry["action"], entry["note"]
    translations = {
        ("demo", "Datos de ejemplo."): "Sample data.",
        ("update", "Sin padre editorial."): "No editorial parent.",
        ("google-import", "Vínculo verificado para la revisión publicada."):
            "Verified the Google binding for the published revision.",
    }
    translated = translations.get((action, note))
    if action == "sync" and (match := re.fullmatch(r"(\d+) fuentes en la captura de búsqueda de Google\.", note)):
        translated = f"Google search returned {match[1]} sources."
    elif action == "semantic" and (match := re.fullmatch(r"(\d+) fichas · ([0-9a-f]{12})", note)):
        translated = f"{match[1]} records · {match[2]}"
    elif action == "update" and (match := re.fullmatch(r"Padre editorial: ([a-z][a-z0-9-]{0,62})", note)):
        translated = f"Editorial parent: {match[1]}"
    if translated is not None:
        entry.update(note=translated, original_note=note)
    return entry


def _remote_identity(binding):
    context = google.domain_context(google.validate_binding(binding))
    _string(context.get("uid"), "Google domain UID", 256, True)
    return context


def _attach(conn, domain_id, binding, context):
    if conn.execute(
        "SELECT 1 FROM editorial_hierarchy WHERE domain_id=? OR parent_id=? LIMIT 1", (domain_id, domain_id)
    ).fetchone():
        raise ValueError("Remove the domain’s editorial relationships before linking it to Google.")
    conn.execute("INSERT INTO google_identities VALUES (?,?)", (domain_id, context["uid"]))
    conn.execute(
        "INSERT INTO google_hierarchy VALUES (?,?,?)",
        (domain_id, context.get("canonical_binding", binding), context.get("parent", "")),
    )


def _set_editorial_parent(conn, domain_id, parent_id):
    if conn.execute("SELECT binding FROM domains WHERE id=?", (domain_id,)).fetchone()[0]:
        raise ValueError("Google manages the parent of this domain.")
    if parent_id is None:
        conn.execute("DELETE FROM editorial_hierarchy WHERE domain_id=?", (domain_id,))
        return
    parent = conn.execute("SELECT binding FROM domains WHERE id=?", (_id(parent_id),)).fetchone()
    if parent is None:
        raise ValueError("The parent domain does not exist in this catalog.")
    if parent[0]:
        raise ValueError("Choose an editorial parent that has no Google binding.")
    if conn.execute(
        """WITH RECURSIVE ancestors(id) AS (
             SELECT ? UNION SELECT h.parent_id FROM editorial_hierarchy h JOIN ancestors a ON h.domain_id=a.id
           ) SELECT 1 FROM ancestors WHERE id=?""",
        (parent_id, domain_id),
    ).fetchone():
        raise ValueError("This relationship would create a cycle between domains.")
    conn.execute(
        """INSERT INTO editorial_hierarchy(domain_id,parent_id) VALUES (?,?)
           ON CONFLICT(domain_id) DO UPDATE SET parent_id=excluded.parent_id""",
        (domain_id, parent_id),
    )


class DomainStore:
    def __init__(self, path: Path | str):
        self.path = Path(path).expanduser()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.semantic = domain_semantics.DomainSemantics(self)
        with closing(sqlite3.connect(self.path, timeout=15)) as conn:
            from .domain_approval import SCHEMA as approval_schema
            from .domain_glossary_support import SCHEMA as glossary_schema

            conn.executescript(SCHEMA + domain_semantics.SCHEMA + domain_ontology.SCHEMA + glossary_schema + approval_schema)
            with conn:
                conn.execute("BEGIN IMMEDIATE")
                domain_home.migrate(conn)
        from .domain_approval import migrate_values
        migrate_values(self)

    @contextmanager
    def _transaction(self, write=False):
        with closing(sqlite3.connect(self.path, timeout=15)) as conn, conn:
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA foreign_keys=ON")
            conn.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield conn
            if write:
                from .domain_approval import finish_changes

                finish_changes(conn, self)

    @staticmethod
    def _summary(conn, domain_id):
        row = conn.execute(
            """SELECT d.*, home.project, home.location,
                      COALESCE(g.uid, '') AS google_uid, COALESCE(h.parent_binding, '') AS parent_binding,
                      COALESCE(p.domain_id, e.parent_id) AS parent_id,
                      CASE WHEN h.parent_binding <> '' THEN 'google'
                           WHEN e.parent_id IS NOT NULL THEN 'editorial' END AS parent_origin
               FROM domains d LEFT JOIN google_identities g ON g.domain_id=d.id
               LEFT JOIN domain_homes home ON home.domain_id=d.id
               LEFT JOIN google_hierarchy h ON h.domain_id=d.id
               LEFT JOIN google_hierarchy p ON p.canonical_binding=h.parent_binding
               LEFT JOIN editorial_hierarchy e ON e.domain_id=d.id WHERE d.id=?""",
            (_id(domain_id),),
        ).fetchone()
        if row is None:
            raise ValueError("The specified domain does not exist in this catalog.")
        domain = dict(row)
        domain["example"] = bool(domain["example"])
        domain["counts"] = dict.fromkeys(KINDS, 0)
        domain["counts"].update(
            conn.execute("SELECT kind,count(*) FROM items WHERE domain_id=? GROUP BY kind", (domain_id,))
        )
        release = conn.execute("SELECT revision FROM releases WHERE domain_id=?", (domain_id,)).fetchone()
        domain["published_revision"] = release[0] if release else None
        return domain

    def _snapshot(self, conn, domain_id):
        domain = self._summary(conn, domain_id)
        parent = conn.execute("SELECT id,title FROM domains WHERE id=?", (domain["parent_id"],)).fetchone()
        children = conn.execute(
            """SELECT id,title FROM domains WHERE id IN (
                   SELECT domain_id FROM editorial_hierarchy WHERE parent_id=:domain_id
                   UNION ALL
                   SELECT c.domain_id FROM google_hierarchy p
                   JOIN google_hierarchy c ON c.parent_binding=p.canonical_binding
                   WHERE p.domain_id=:domain_id
               ) ORDER BY title,id""",
            {"domain_id": domain_id},
        ).fetchall()
        rows = conn.execute("SELECT * FROM items WHERE domain_id=? ORDER BY kind,title,id", (domain_id,))
        recent = conn.execute(
            "SELECT revision,action,at,note FROM history WHERE domain_id=? ORDER BY revision DESC LIMIT 100",
            (domain_id,),
        )
        items = self.semantic.with_evidence(conn, domain_id, [dict(r) for r in rows])
        snapshot = {
            "domain": domain,
            "hierarchy": {
                "parent": dict(parent) if parent else None,
                "subdomains": [dict(c) for c in children],
            },
            "items": items,
            "history": [_history_entry(r) for r in recent],
        }
        topics = domain_ontology.topic_headers(conn, domain_id)
        if topics:
            snapshot["ontology_topics"] = topics
        if not any(topic["analysis_revision"] for topic in topics):
            class_edges = [
                row for row in items
                if row["kind"] == "ontology" and (row.get("evidence") or {}).get("relation") == "is_a"
            ]
            if class_edges:
                from .domain_quality import _check_record, _cited_documents

                versions = _cited_documents(conn, domain_id)
                snapshot["catalog_class_witnesses"] = {
                    row["id"]: dict(row["evidence"]) for row in class_edges
                    if _check_record(row, versions)["citation_status"] == "verbatim"
                }
        from .domain_approval import approval_snapshot

        snapshot["content_review"] = approval_snapshot(conn, self, domain, items, compact=True)
        return snapshot

    def execute(self, action: str, args: dict) -> dict:
        operations = {
            "list_domains": self.list_domains,
            "open_domain": self.open_domain,
            "request_domain": self.request_domain,
            "assign_domain_home": self.assign_domain_home,
            "domain_action": self.domain_action,
            "catalog_capabilities": self.catalog_capabilities,
            "explore_knowledge": self.explore_knowledge,
            "domain_context": self.domain_context,
            "prepare_catalog_skill": self.prepare_catalog_skill,
            "published_domain": self.published_domain,
            "build_domain_plugin": self.build_domain_plugin,
            "list_google_domains": self.list_google_domains,
            "create_google_domain": self.create_google_domain,
            "google_domain_creation_status": self.google_domain_creation_status,
            "google_mcp_status": self.google_mcp_status,
            "google_mcp_entry": self.google_mcp_entry,
            "crawl_domain_documents": self.semantic.crawl_domain_documents,
            "discover_domain_documents": self.semantic.discover_domain_documents,
            "capture_discovered_documents": self.semantic.capture_discovered_documents,
            "read_domain_document": self.semantic.read_domain_document,
            "preview_semantic_changes": self.semantic.preview_semantic_changes,
            "apply_semantic_changes": self.semantic.apply_semantic_changes,
            "compare_domains": self.semantic.compare_domains,
        }
        from . import domain_approval
        from . import domain_glossary_support as glossary

        ontology_operations = {
            "review_domain_content": domain_approval.review_domain_content,
            "preview_domain_approval": domain_approval.preview_domain_approval,
            "apply_domain_approval": domain_approval.apply_domain_approval,
            "preview_glossary_support":glossary.preview_glossary_support,
            "apply_glossary_support":glossary.apply_glossary_support,
            "list_ontology_topics": domain_ontology.list_ontology_topics,
            "ontology_manifest": domain_ontology.ontology_manifest,
            "stage_source_ontology": domain_ontology.stage_source_ontology,
            "stage_ontology_alignment": domain_ontology.stage_ontology_alignment,
            "preview_domain_ontology": domain_ontology.preview_domain_ontology,
            "apply_domain_ontology": domain_ontology.apply_domain_ontology,
            "read_domain_ontology": domain_ontology.read_domain_ontology,
        }
        if action in ontology_operations and isinstance(args, dict):
            return ontology_operations[action](self, **args)
        if action not in operations or not isinstance(args, dict):
            raise ValueError("Unknown operation or arguments.")
        if action == "request_domain" and not args.get("binding"):
            domain_home.coordinates(args.get("project"), args.get("location"))
        return operations[action](**args)

    def list_domains(self, project=None, location=None):
        if location is not None:
            domain_home.coordinates(project, location)
        with self._transaction() as conn:
            if project is None:
                ids = conn.execute("SELECT id FROM domains ORDER BY title,id")
            else:
                ids = conn.execute(
                    "SELECT d.id FROM domains d JOIN domain_homes h ON h.domain_id=d.id "
                    "WHERE h.project=? AND (? IS NULL OR h.location=?) ORDER BY d.title,d.id",
                    (domain_home.project_id(project), location, location),
                )
            return {
                "domains": [self._visible_domain(conn, r[0]) for r in ids],
                **({"project": project} if project is not None else {}),
                **({"location": location} if location is not None else {}),
            }

    def mention_headers(self, query):
        import unicodedata

        def fold(text):
            return "".join(
                char
                for char in unicodedata.normalize("NFKD", text.casefold())
                if not unicodedata.combining(char)
            )

        needle = fold(_string(query, "query", 256))
        with self._transaction() as conn:
            conn.create_function("fold_title", 1, fold, deterministic=True)
            rows = conn.execute(
                """SELECT id,title FROM domains
                   WHERE instr(id,:q)>0 OR instr(fold_title(title),:q)>0
                   ORDER BY CASE WHEN id=:q THEN 0 WHEN fold_title(title)=:q THEN 1
                                 WHEN instr(id,:q)=1 OR instr(fold_title(title),:q)=1 THEN 2 ELSE 3 END,
                            fold_title(title),id LIMIT 30""",
                {"q": needle},
            )
            return [dict(row) for row in rows]

    def domain_header(self, domain_id):
        with self._transaction() as conn:
            row = conn.execute("SELECT id,title FROM domains WHERE id=?", (_id(domain_id),)).fetchone()
            if row is None:
                raise ValueError("The specified domain does not exist in this catalog.")
            return dict(row)

    def _visible_domain(self, conn, domain_id):
        from .domain_google_query import with_storage

        return with_storage(conn, self._summary(conn, domain_id))

    @staticmethod
    def _visible_snapshot(conn, snapshot):
        from .domain_google_query import with_storage

        return {**snapshot, "domain": with_storage(conn, snapshot["domain"])}

    def open_domain(self, domain_id, *, expected_revision=None, include_google_revision=True):
        with self._transaction() as conn:
            snapshot = self._snapshot(conn, domain_id)
            if expected_revision is not None:
                _revision(snapshot["domain"], expected_revision)
            return self._visible_snapshot(conn, snapshot) if include_google_revision else snapshot

    @staticmethod
    def catalog_capabilities():
        return {"capabilities": google.capabilities()}

    def list_google_domains(self, project, location):
        domains = google.list_google_domains(project, location)
        with self._transaction() as conn:
            operations = conn.execute(
                "SELECT binding,operation FROM google_domain_creations WHERE project=? AND location=? "
                "ORDER BY rowid DESC LIMIT 10",
                (project, location),
            ).fetchall()
        return {
            "domains": domains,
            "can_create": domain_create.can_create(self.path.parent, project, location),
            "operations": [dict(row) for row in operations],
        }

    def create_google_domain(self, project, location, id, title, contact_name, contact_role, description=""):
        return domain_create.start(
            self, project, location, id, title, contact_name, contact_role, description
        )

    def google_domain_creation_status(self, project, location, operation):
        return domain_create.status(self, project, location, operation)

    def request_domain(self, id, title, description="", binding="", parent_id=None, *, project=None, location=None):
        domain_id = _id(id)
        binding = _string(binding, "binding", 1024)
        if binding and parent_id is not None:
            raise ValueError("Google manages the parent of linked domains.")
        home = None
        if binding:
            linked_project, linked_location = domain_home.binding_home(binding)
            home = domain_home.resolve({"project": linked_project, "location": linked_location}, project, location)
        elif project is not None or location is not None:
            home = domain_home.coordinates(project, location)
        if binding:
            with self._transaction() as conn:
                domain_home.check_reservation(conn, domain_id, *home)
        remote = _remote_identity(binding) if binding else None
        with self._transaction(write=True) as conn:
            try:
                conn.execute(
                    "INSERT INTO domains VALUES (?,?,?,?,1,'requested',0)",
                    (
                        domain_id,
                        _string(title, "title", 200, True),
                        _string(description, "description"),
                        binding,
                    ),
                )
                if home:
                    domain_home.claim(conn, domain_id, *home)
                if remote:
                    _attach(conn, domain_id, binding, remote)
                if parent_id is not None:
                    _set_editorial_parent(conn, domain_id, parent_id)
            except sqlite3.IntegrityError as exc:
                raise ValueError("This catalog already contains that ID or Google domain.") from exc
            _log(conn, domain_id, 1, "request")
            return self._visible_snapshot(conn, self._snapshot(conn, domain_id))

    def assign_domain_home(self, domain_id, project, location, expected_revision=None):
        with self._transaction(write=True) as conn:
            domain = self._summary(conn, domain_id)
            if expected_revision is not None:
                _revision(domain, expected_revision)
            domain_home.claim(conn, domain_id, project, location)
            return self._visible_snapshot(conn, self._snapshot(conn, domain_id))

    def explore_knowledge(self, domain_id, query=""):
        needle = _string(query, "query", 512).casefold()
        snapshot = self.open_domain(domain_id)
        return {
            "domain": snapshot["domain"],
            "items": [
                item
                for item in snapshot["items"]
                if any(
                    needle in item[key].casefold()
                    for key in ("title", "id", "kind", "subtype", "description", "reference", "access")
                )
            ],
        }

    def published_domain(self, domain_id):
        with self._transaction() as conn:
            row = conn.execute(
                "SELECT snapshot FROM releases WHERE domain_id=?", (_id(domain_id),)
            ).fetchone()
            if not row:
                raise ValueError("This domain has no published revision yet.")
            return json.loads(row[0])

    def build_domain_plugin(self, domain_id):
        from .domain_export import plugin_package

        return plugin_package(self.published_domain(domain_id))

    def _bound(self, domain_id, source_ids):
        if not isinstance(source_ids, list) or len(source_ids) > 50:
            raise ValueError("Select up to 50 sources from the domain.")
        with self._transaction() as conn:
            domain = self._summary(conn, domain_id)
            if not domain["binding"]:
                raise ValueError("This domain has no Google binding yet.")
            references = []
            for source_id in source_ids:
                row = conn.execute(
                    """SELECT reference FROM items
                    WHERE domain_id=? AND kind='source' AND id=? AND origin='google'""",
                    (domain_id, _id(source_id)),
                ).fetchone()
                if row is None:
                    raise ValueError("Select a synchronized source from the active domain.")
                references.append(row[0])
        context = _remote_identity(domain["binding"])
        if context["uid"] != domain["google_uid"]:
            raise ValueError(
                "The Google domain identity changed. Verify the binding before continuing."
            )
        return domain, references, context

    def domain_context(self, domain_id, source_id=""):
        domain, refs, context = self._bound(domain_id, [source_id] if source_id else [])
        if refs:
            context = google.asset_context(domain["binding"], refs[0])
        return {"domain": domain, "context": context}

    def google_mcp_status(self, transport="rest"):
        return domain_mcp.status(self.path.parent, transport)

    def google_mcp_entry(self, domain_id, source_id, transport="rest"):
        target = domain_mcp.endpoint(transport)
        domain, refs, _ = self._bound(domain_id, [source_id])
        entry = domain_mcp.lookup_member(domain["binding"], refs[0], transport)
        return {"domain": domain, "source_id": source_id, "entry": entry, "endpoint": target,
                "transport": transport, "origin": "google_catalog_rest" if transport == "rest" else "google_managed_mcp"}

    def prepare_catalog_skill(self, domain_id, capability_id, source_ids=None):
        domain, refs, _ = self._bound(domain_id, [] if source_ids is None else source_ids)
        handoff = google.skill_handoff(domain["binding"], capability_id, references=refs)
        handoff["source_reads"] = [
            {"tool": "google_mcp_entry", "arguments": {"domain_id": domain_id, "source_id": item, "transport": "rest"}}
            for item in dict.fromkeys(source_ids or [])
        ]
        if capability_id in {"discover-assets", "curate-context"}:
            handoff["plugin_skill"] = f"kc-{capability_id}"
            handoff["skill_resource"] = f"kc://skills/kc-{capability_id}/SKILL.md"
            handoff["domain_revision"] = domain["revision"]
            handoff["workspace_command"] = [
                "kc",
                "domains",
                "skills",
                domain_id,
                "--expected-revision",
                str(domain["revision"]),
                "--output",
                "<new-directory>",
                "--host",
                "both",
            ]
        return {"domain": domain, "handoff": handoff}

    @staticmethod
    def _save_item(conn, domain_id, payload, *, edit=False, origin="manual"):
        _fields(payload, ITEM_FIELDS)
        kind, item_id = _kind(payload.get("kind")), _id(payload.get("id"))
        key = (domain_id, kind, item_id)
        existing = conn.execute("SELECT * FROM items WHERE domain_id=? AND kind=? AND id=?", key).fetchone()
        web_assignment = (
            origin == "manual"
            and existing
            and existing["origin"] == "web"
            and edit
            and bool(payload.keys() & {"operator_id", "access"})
            and payload.keys() <= {"kind", "id", "operator_id", "access"}
        )
        if (
            existing
            and existing["origin"] in {"web", "semantic"}
            and existing["origin"] != origin
            and not web_assignment
        ):
            raise ValueError("Use a document capture or a semantic change proposal to update this record.")
        if origin in {"web", "semantic"} and existing and existing["origin"] != origin:
            raise ValueError("The ID belongs to another record. Choose an available ID.")
        if origin in {"web", "semantic"} and item_id.startswith("gcp-"):
            raise ValueError("The gcp- prefix is reserved for resources synchronized from Google.")
        if edit != bool(existing):
            raise ValueError(
                "This item already exists." if existing else "This domain does not contain that item."
            )
        if origin == "manual" and (
            item_id.startswith("gcp-") or (existing and existing["origin"] == "google")
        ):
            raise ValueError("Synchronize the domain to update items imported from Google.")
        if origin == "google" and (kind != "source" or not item_id.startswith("gcp-")):
            raise ValueError("Google returned an invalid source ID.")
        values = {**(dict(existing) if existing else {}), **payload}
        fields = [
            _string(values.get(field, ""), field, limit, field == "title")
            for field, limit in (
                ("title", 512),
                ("subtype", 256),
                ("description", 65536),
                ("reference", 8192),
                ("access", 4096),
                ("operator_id", 63),
            )
        ]
        operator_id = fields[-1]
        if operator_id and (
            kind != "source"
            or not conn.execute(
                "SELECT 1 FROM items WHERE domain_id=? AND kind='operator' AND id=?",
                (domain_id, _id(operator_id)),
            ).fetchone()
        ):
            raise ValueError("The operator must belong to the same domain as the source.")
        conn.execute(
            """INSERT INTO items VALUES (?,?,?,?,?,?,?,?,?,?) ON CONFLICT(domain_id,kind,id)
            DO UPDATE SET title=excluded.title,subtype=excluded.subtype,description=excluded.description,
            reference=excluded.reference,access=excluded.access,operator_id=excluded.operator_id""",
            (*key, *fields, origin),
        )
        return f"{kind}/{item_id}"

    @staticmethod
    def _remove(conn, domain_id, payload):
        _fields(payload, {"kind", "id"})
        kind, item_id = _kind(payload.get("kind")), _id(payload.get("id"))
        if (
            kind == "operator"
            and conn.execute(
                "SELECT 1 FROM items WHERE domain_id=? AND operator_id=?", (domain_id, item_id)
            ).fetchone()
        ):
            raise ValueError("Reassign this operator’s sources before removing it.")
        result = conn.execute(
            "DELETE FROM items WHERE domain_id=? AND kind=? AND id=? AND origin='manual'",
            (domain_id, kind, item_id),
        )
        if not result.rowcount:
            raise ValueError("This domain contains no manual item with that ID.")
        return f"{kind}/{item_id}"

    def domain_action(self, domain_id, action, expected_revision, payload=None):
        payload = {} if payload is None else payload
        if not isinstance(payload, dict):
            raise ValueError("Provide an object containing the action fields.")
        records = None
        new_identity = None
        if action == "sync":
            _fields(payload, set())
            domain, _, _ = self._bound(domain_id, [])
            _revision(domain, expected_revision)
            # Avoid holding a SQLite write lock across the Google network call.
            records = google.discover(domain["binding"])
            if not isinstance(records, list):
                raise ValueError("The domain search did not return a valid snapshot.")
        elif action == "update" and payload.get("binding"):
            with self._transaction() as conn:
                before = self._summary(conn, domain_id)
            _revision(before, expected_revision)
            if not before["binding"]:
                domain_home.resolve(before, *domain_home.binding_home(payload["binding"]))
                new_identity = _remote_identity(_string(payload["binding"], "binding", 1024))
        with self._transaction(write=True) as conn:
            domain = self._summary(conn, domain_id)
            _revision(domain, expected_revision)
            status, note = "draft", ""
            if action in {"add", "edit"}:
                note = self._save_item(conn, domain_id, payload, edit=action == "edit")
            elif action == "remove":
                note = self._remove(conn, domain_id, payload)
            elif action == "update":
                _fields(payload, {"title", "description", "binding", "parent_id"})
                title = _string(payload.get("title", domain["title"]), "title", 200, True)
                description = _string(payload.get("description", domain["description"]), "description")
                binding = _string(payload.get("binding", domain["binding"]), "binding", 1024)
                if domain["binding"] and binding != domain["binding"]:
                    raise ValueError("The Google binding belongs to this domain and is permanent.")
                if binding:
                    binding = google.validate_binding(binding)
                    domain_home.claim(conn, domain_id, *domain_home.binding_home(binding))
                if "parent_id" in payload:
                    _set_editorial_parent(conn, domain_id, payload["parent_id"])
                    note = (
                        f"Editorial parent: {payload['parent_id']}"
                        if payload["parent_id"]
                        else "No editorial parent."
                    )
                try:
                    conn.execute(
                        "UPDATE domains SET title=?,description=?,binding=? WHERE id=?",
                        (title, description, binding, domain_id),
                    )
                    if new_identity:
                        _attach(conn, domain_id, binding, new_identity)
                except sqlite3.IntegrityError as exc:
                    raise ValueError("Another domain in this catalog already uses that Google binding.") from exc
            elif action == "sync":
                conn.execute("DELETE FROM items WHERE domain_id=? AND origin='google'", (domain_id,))
                for record in records:
                    self._save_item(conn, domain_id, record, origin="google")
                note = f"Google search returned {len(records)} sources."
            elif action == "review":
                _fields(payload, {"note"})
                note = _string(payload.get("note", ""), "note")
                status = "reviewed"
            elif action == "publish":
                _fields(payload, set())
                if domain["status"] != "reviewed":
                    raise ValueError("Review the current revision before publishing it in this workspace.")
                status = "published"
            else:
                raise ValueError("Unknown domain action.")
            revision = expected_revision + 1
            conn.execute("UPDATE domains SET status=?,revision=? WHERE id=?", (status, revision, domain_id))
            _log(conn, domain_id, revision, action, note)
            snapshot = self._snapshot(conn, domain_id)
            if action == "publish":
                snapshot["domain"]["published_revision"] = revision
                release = {key: snapshot[key] for key in ("domain", "items")}
                release["content_review"] = snapshot["content_review"]
                from .domain_glossary_support import glossary_support_rows

                if support := glossary_support_rows(conn,domain_id):
                    release["glossary_support"] = support
                models = domain_ontology.current_ontology_models(conn, domain_id)
                if models:
                    release["ontology_models"] = models
                conn.execute(
                    """INSERT INTO releases VALUES (?,?,?) ON CONFLICT(domain_id) DO UPDATE
                    SET revision=excluded.revision,snapshot=excluded.snapshot""",
                    (domain_id, revision, json.dumps(release, ensure_ascii=False)),
                )
            return self._visible_snapshot(conn, snapshot)
