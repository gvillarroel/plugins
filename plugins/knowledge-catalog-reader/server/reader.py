"""Resolve catalog references and describe how to read their scoped content."""

import hashlib
import json
import re
from contextvars import ContextVar
from dataclasses import dataclass
from unicodedata import normalize, combining

from bigquery_target import bigquery_target
from snapshot_ref import parse_reference, publication_reference

DOMAIN_ID = re.compile(r"[a-z][a-z0-9-]{0,62}")
PROJECT = re.compile(r"(?:[a-z][a-z0-9-]{4,28}[a-z0-9]|[0-9]{6,30})")
URI = "kc-domain://catalog/"
SCOPED_URI = "kc-domain://projects/{project}/locations/{location}/domains/{domain_id}"
NATIVE_URI = SCOPED_URI.replace("/domains/", "/dataDomains/")
SCOPED_REF = re.compile(r"kc-domain://projects/(" + PROJECT.pattern + r")/locations/([a-z][a-z0-9-]{0,62})/(domains|dataDomains)/(" + DOMAIN_ID.pattern + r")")
KINDS = {"all", "definition", "source", "ontology", "taxonomy", "glossary", "context",
         "evaluation", "operator", "analysis", "concept", "category", "relation"}
GOOGLE = "read_google_domain_content"
LOCAL = "review_domain_content"
REFERENCE_LIMIT = 12
REQUEST_CONNECTION = ContextVar("reader_connection", default="configured")
QUOTE_PREVIEW = 400


def _paging(limit, offset):
    if type(limit) is not int or not 1 <= limit <= 100 or type(offset) is not int or offset < 0:
        raise ValueError("Choose a limit from 1 to 100 and a nonnegative offset.")


def _page(total, limit, offset):
    return {"total": total, "limit": limit, "offset": offset,
            "next_offset": offset + limit if offset + limit < total else None}


def _fold(value):
    text = "".join(c for c in normalize("NFKD", value.casefold()) if not combining(c))
    return " ".join(text.split())


@dataclass
class Directory:
    domains: list
    summary: dict
    publications: dict | None
    native: dict
    expected_publication: str | None = None

    def unresolved(self, matches):
        if not matches and self.expected_publication:
            reason = "discovery_incomplete" if self.summary.get("complete") is False else "not_visible"
            return {"state": "publication_unavailable", "reason": reason, **self.summary}
        state = "ambiguous" if matches else "discovery_incomplete" if self.summary.get("complete") is False else "not_found"
        return {"state": state, "choices": matches[:30], "total": len(matches), **self.summary}

    def selection_result(self, domain):
        if domain.get("publication_variants") and not self.expected_publication:
            variants = domain["publication_variants"]
            return {"state": "ambiguous_publication", "domain": {k:v for k,v in domain.items() if k != "publication_variants"},
                    "revision": variants[0]["revision"], "origin":"google_snapshot", "publications":variants}
        if domain.get("state") != "native_domain":
            return None
        if self.expected_publication:
            raise ValueError("A native data domain is not the selected editorial publication.")
        resource = self.native.get((domain["project"], domain["location"], domain["id"]))
        if resource is None:
            return None
        result = {"state": "native_domain", "backend": "gcloud", "domain": domain,
                **{k: resource[k] for k in ("editorial_status", "binding", "uid", "bindings", "bindings_complete",
                                           "bindings_url", "publications", "publications_complete") if k in resource},
                **({k: self.summary[k] for k in ("complete", "diagnostics") if k in self.summary}
                   if self.summary.get("complete") is False else {})}
        if self.publications is not None and result.get("publications"):
            pinned = []
            for row in result["publications"]:
                key = row["project"], row["location"], row["id"]
                options = _snapshot_options(self.publications, key, row["revision"])
                exact = next((s for s in options if s.get("dataset") == row["dataset"]), None)
                fingerprint = _publication_identity(exact) if exact else None
                pinned.append({**row, **({"expected_publication": fingerprint} if fingerprint else {}),
                               **({"completion_receipt": exact["completion_receipt"]} if exact and "completion_receipt" in exact else {})})
            result["publications"] = pinned
        return result

    def reader(self, call, domain, revision):
        if self.publications is None:
            return call
        selected = revision if revision is not None else domain["revision"]
        key = domain["project"], domain["location"], domain["id"]
        options = _snapshot_options(self.publications, key, selected)
        if not options:
            if domain.get("revision_discovery") == "partial":
                failures = ", ".join(sorted({issue["operation"] + " " + str(issue["reason"])
                                             for issue in domain["revision_diagnostics"]}))
                raise ValueError(f"Could not verify revision {selected} in {domain['project']}/{domain['location']}. "
                                 f"Google publication discovery was incomplete ({failures}).")
            raise ValueError(f"This Google identity can see no published snapshot of this domain at revision {selected}.")
        snapshot = _selected_snapshot(options, self.expected_publication)
        if snapshot is None:
            if not self.expected_publication:
                raise ValueError("Select a physical publication of this domain revision.")
            raise ValueError("This Google publication changed since selection. Reopen the domain to choose its current publication.")

        async def read(name, args):
            return await call(name, {**args, "_google_snapshot": snapshot, "expected_revision": selected})

        return read


def _publication_identity(snapshot):
    mode = snapshot.get("scope_mode")
    if mode not in ("entry_group", "data_domain"):
        return None
    keys = ("entry_group", "entry_group_uid") if mode == "entry_group" else ("binding", "uid", "assignment", "assignment_uid")
    fields = ("project", "location", "id", "revision", "snapshot", "dataset", "scope_mode", *keys)
    values = [snapshot[k] for k in fields]
    if snapshot.get("completion_receipt"):
        values.append(snapshot["completion_receipt"]["sha256"])
    return hashlib.sha256(json.dumps(values, separators=(",", ":")).encode()).hexdigest()


def _snapshot_options(publications, key, revision):
    value = publications.get(key, {}).get(revision)
    return value if isinstance(value, list) else [value] if value else []


def _selected_snapshot(options, expected):
    if expected:
        return next((s for s in options if _publication_identity(s) == expected), None)
    return options[0] if len(options) == 1 else None


def _variant(snapshot, reference):
    fingerprint = _publication_identity(snapshot)
    if not fingerprint:
        raise ValueError("An ambiguous publication has no verified physical identity.")
    fields = ("project", "location", "revision", "dataset", "scope_mode", "entry_group", "entry_group_uid",
              "binding", "uid", "assignment", "assignment_uid", "completion_receipt")
    scope = {"reference":reference, "project":snapshot["project"], "revision":snapshot["revision"],
             "origin":"google", "expected_publication":fingerprint}
    return {**{k:snapshot[k] for k in fields if k in snapshot}, "fingerprint":fingerprint,
            "read":_tool("get_domain_consumption", scope, server="knowledge-catalog-reader")}


def _publication_args(domain, revision):
    receipt = domain.get("selected_publication")
    return {"expected_publication": receipt["fingerprint"]} if receipt and receipt["revision"] == revision else {}


def validate_catalog_scope(project, location):
    if project is not None and (not isinstance(project, str) or not PROJECT.fullmatch(project)):
        raise ValueError("Choose a valid GCP project ID or number.")
    if location is not None and (not isinstance(location, str) or not re.fullmatch(r"[a-z][a-z0-9-]{0,62}", location)):
        raise ValueError("Choose a valid Google Cloud location.")


async def _directory(call, project, reference=None, location=None, *, revision=None, origin=None, expected_publication=None):
    if expected_publication is not None and (not isinstance(expected_publication, str) or not re.fullmatch(r"[a-f0-9]{64}", expected_publication)):
        raise ValueError("Use the complete publication fingerprint from the selected Reader response.")
    scoped = SCOPED_REF.fullmatch(reference.strip()) if isinstance(reference, str) else None
    publication = parse_reference(reference)
    if publication and origin == "workspace":
        raise ValueError("This reference identifies a Google publication. Read it with origin='google'.")
    if publication and revision is not None and publication.revision != revision:
        raise ValueError(f"This publication reference pins revision {publication.revision}. "
                         f"Use its domain reference to look up revision {revision}.")
    if scoped or publication:
        ref_project, ref_location = (scoped[1], scoped[2]) if scoped else (publication.project, publication.location)
        if project is not None and project != ref_project:
            raise ValueError("The project filter conflicts with the domain reference.")
        if location is not None and location != ref_location:
            raise ValueError("The location filter conflicts with the domain reference.")
        project, location = ref_project, ref_location
    validate_catalog_scope(project, location)
    args = {"project": project} if project is not None else {}
    if location:
        args["_reader_location"] = location
    if publication:
        args["_reader_publication"] = reference.strip()
    elif scoped and scoped[3] == "dataDomains":
        args["_reader_native"] = scoped[4]
    result = await call("list_domains", args)
    publications = result.get("_google_publications")
    if expected_publication and publications is None:
        raise ValueError("The publication fingerprint requires the Reader's direct Google connection.")
    if publication and publications is None:
        raise ValueError("A pinned Google publication requires the Reader's gcloud connection.")
    domains = []
    seen = set()
    for domain in result["domains"]:
        if location is not None and location != domain.get("location"):
            continue
        if project is not None and project not in (domain.get("project"), domain.get("project_number")):
            continue
        domain_id = domain["id"]
        native = domain.get("state") == "native_domain"
        key = (domain["project"], domain["location"], domain_id, native) if publications is not None else domain_id
        if not DOMAIN_ID.fullmatch(domain_id) or key in seen:
            raise ValueError("The directory returned an invalid or duplicated domain ID.")
        seen.add(key)
        template = NATIVE_URI if native else SCOPED_URI
        ref = (template.format(project=key[0], location=key[1], domain_id=domain_id)
               if publications is not None else URI + domain_id)
        if publication:
            if native or (domain_id, domain["revision"]) != (publication.domain_id, publication.revision):
                raise ValueError("The Google directory returned a different pinned publication.")
            ref = reference.strip()
        receipt = {}
        if publications is not None and not native:
            selected = domain["revision"] if revision is None else revision
            options = _snapshot_options(publications, key[:3], selected)
            snapshot = _selected_snapshot(options, expected_publication)
            if len(options) > 1:
                receipt["publication_variants"] = [_variant(option, ref) for option in options]
            fingerprint = _publication_identity(snapshot) if snapshot else None
            if fingerprint:
                receipt["selected_publication"] = {"revision": selected, "fingerprint": fingerprint}
                receipt["completion"] = ({"state":"receipt_verified", **snapshot["completion_receipt"]}
                                         if "completion_receipt" in snapshot else {"state":"legacy_unmarked"})
        domains.append({**{k: domain[k] for k in ("id", "title", "project", "location", "revision")},
                        **{k: domain[k] for k in ("state", "editorial_status", "project_number", "available_revisions",
                                                  "revision_discovery", "revision_diagnostics") if k in domain},
                        **receipt, "reference": ref})
    return Directory(domains, {k: result[k] for k in ("backend", "diagnostics", "complete", "native_coverage") if k in result},
                     publications, result.get("_native_domains", {}), expected_publication)


async def find_domains(call, query="", project=None, limit=30, offset=0, location=None):
    """Page domain headers and native references, ranking an exact ID first."""
    _paging(limit, offset)
    publication = parse_reference(query)
    if not isinstance(query, str) or (len(query) > 256 and not publication):
        raise ValueError("Use a search string of at most 256 characters.")
    directory = await _directory(call, project, query, location)
    scoped = SCOPED_REF.fullmatch(query.strip())
    needle = publication.domain_id if publication else _fold(scoped[4] if scoped else query.strip().removeprefix(URI).removeprefix("@"))
    slug = needle.replace(" ", "-")
    # Only discovery accepts unordered words. Never widen an explicit reference or a record read.
    words = set() if query.strip().startswith(("@", "kc-domain://")) else set(needle.split())
    matches = []
    for row in directory.domains:
        if scoped and not _scoped_match(row, scoped):
            continue
        domain_id, title = row["id"], _fold(row["title"])
        phrase = slug in domain_id or needle in title
        if not phrase and (len(words) < 2 or not words.issubset(re.findall(r"\w+", domain_id + " " + title))):
            continue
        matches.append((domain_id != needle, title != needle, domain_id != slug,
                        not (domain_id.startswith(slug) or title.startswith(needle)), not phrase, title, domain_id,
                        row["project"] or "", row["location"] or "", row["reference"], row))
    return {"domains": [m[-1] for m in sorted(matches)[offset:offset + limit]], **_page(len(matches), limit, offset),
            **directory.summary}


def _scoped_match(domain, reference):
    return (domain["location"], domain["id"], domain.get("state") == "native_domain") == (
        reference[2], reference[4], reference[3] == "dataDomains")


def _resolve(reference, directory):
    if parse_reference(reference):
        return [d for d in directory if d["reference"] == reference.strip()]
    if not isinstance(reference, str) or not reference.strip() or len(reference) > 256:
        raise ValueError("Provide a domain ID, @ID, catalog reference URI or exact domain title.")
    value = reference.strip()
    scoped = SCOPED_REF.fullmatch(value)
    if scoped:
        return [d for d in directory if _scoped_match(d, scoped)]
    explicit = value.startswith(("@", URI))
    if explicit:
        value = value[len(URI):] if value.startswith(URI) else value[1:]
        if not DOMAIN_ID.fullmatch(value):
            raise ValueError("Use an exact domain ID after @ or kc-domain://catalog/.")
    elif "://" in value:
        raise ValueError("Use a kc-domain://catalog/ reference for a domain.")
    by_id = [d for d in directory if value == d["id"]]
    if by_id or explicit:
        return by_id
    by_title = [d for d in directory if _fold(d["title"]) == _fold(value)]
    return by_title or [d for d in directory if _fold(value).replace(" ", "-") == d["id"]]


def _tool(name, args, server="catalog-domains"):
    if server == "knowledge-catalog-reader" and REQUEST_CONNECTION.get() == "google":
        args = {**args, "connection": "google"}
    return {"server": server, "tool": name, "arguments": args}


def _google_targets(data, domain, args):
    project, location = data["project"], data["location"]
    if (not PROJECT.fullmatch(project) or (project, location) != (domain["project"], domain["location"])
            or data.get("origin") != "verified_bigquery_table"):
        raise ValueError("Google returned a snapshot outside the registered project or region.")
    prefix = f"projects/{project}/locations/{location}/"
    mode = data["scope_mode"]
    if mode == "entry_group":
        group = data["entry_group"]
        if not re.fullmatch(re.escape(prefix) + r"entryGroups/[A-Za-z0-9_-]+", group) or not data["entry_group_uid"]:
            raise ValueError("The catalog entry group does not match the registered home.")
        catalog = {"entry_group": group, "entry_group_uid": data["entry_group_uid"]}
    elif mode == "data_domain":
        binding = data["binding"]
        if not re.fullmatch(re.escape(prefix) + r"dataDomains/[A-Za-z0-9_-]+", binding) or not data["uid"]:
            raise ValueError("The Google data domain does not match the registered home.")
        catalog = {"binding": binding, "uid": data["uid"], "assignment": data["assignment"]}
    else:
        raise ValueError("Unknown Google snapshot scope.")
    return {"mcp": _tool(GOOGLE, {**args, "include_values": True}), "catalog": {"scope_mode": mode, **catalog},
            "bigquery": bigquery_target(data, domain, args)}


def _citation(pin, domain_id, local_revision, quote_limit):
    if pin.get("domain_id", domain_id) != domain_id:
        raise ValueError("A citation points to another editorial domain.")
    fields = {k: pin[k] for k in ("source_id", "sha256", "locator") if pin.get(k)}
    url = pin.get("url") or pin.get("source_url")
    if url:
        fields["url"] = url
    if not fields:
        return None
    title = pin.get("source_title") or pin.get("title")
    if title:
        fields["source_title"] = title
    quote = pin.get("quote")
    if quote:
        fields.update(quote=quote[:quote_limit], quote_length=len(quote),
                      quote_sha256=hashlib.sha256(quote.encode("utf-8")).hexdigest())
        if quote_limit is not None and len(quote) > quote_limit:
            fields["quote_truncated"] = True
    source_id = fields.get("source_id", "")
    if DOMAIN_ID.fullmatch(source_id) and re.fullmatch(r"[a-f0-9]{64}", fields.get("sha256", "")):
        fields["workspace_document"] = _tool("read_domain_document", {
            "domain_id": domain_id, "source_id": source_id, "sha256": fields["sha256"],
            "expected_revision": local_revision})
    return fields


def _source_pins(row, local_revision, item=None, *, quote_limit=QUOTE_PREVIEW, direct=False):
    """Only project citation fields from known editorial value layouts."""
    value = row.get("value")
    key = row.get("content_key", row.get("key"))
    pins = list(row.get("evidence") or [])
    if value and isinstance(value, list):
        if key.startswith("record/"):
            item = value[0]
            if len(value) > 1:
                for claim in value[1]:
                    pins.extend(claim.get("witnesses", ()))
        elif row["category"] == "concept":
            pins.extend(mapping[2] for mapping in value[1])
        elif row["category"] == "relation":
            pins.extend(value[-1])
        elif row["category"] == "analysis":
            pins.extend(value[1])
    references = []
    if item is not None:
        if item.get("domain_id") != row["domain_id"] or key != f"record/{item['kind']}/{item['id']}":
            raise ValueError("A catalog record value does not belong to its selected domain and key.")
        source = item["kind"] == "source"
        pins = [item.get("document") or {}, item.get("evidence") or {}, *pins]
        if item.get("reference"):
            ref = {"reference": item["reference"]}
            if source:
                ref["source_id"] = item["id"]
            if item.get("access"):
                ref["access_instructions"] = item["access"]
            references.append(ref)
    unique = {}
    for pin in pins:
        if not isinstance(pin, dict):
            continue
        citation = _citation(pin, row["domain_id"], local_revision, quote_limit)
        if citation is None:
            continue
        if direct and "workspace_document" in citation:
            citation["google_document"] = citation.pop("workspace_document")["arguments"]
        identity = tuple(citation.get(k) for k in ("source_id", "sha256", "locator", "quote_sha256"))
        if "workspace_document" not in citation and "google_document" not in citation:
            identity += (citation.get("url"),)
        existing = unique.setdefault(identity, citation)
        for field in ("url", "source_title"):
            if field in citation:
                existing.setdefault(field, citation[field])
    references.extend(unique.values())
    return references


async def _workspace_items(call, domain, page):
    # The local review exposes document citations, but omits a manually registered
    # read endpoint. Recover it from a matching item when a record has no citations.
    keys = {r["key"]: r for r in page["rows"] if r["key"].startswith("record/")
            and (r["category"] == "source" or not r.get("evidence")) and r.get("change") != "deleted"}
    if not keys:
        return {}
    snapshot = await call("open_domain", {"domain_id": domain["id"]})
    header = snapshot["domain"]
    if any(header.get(k) != domain[k] for k in ("id", "project", "location", "revision")):
        raise ValueError("The workspace changed while reading its source references. Retry at the current revision.")
    review = snapshot["content_review"]
    if (review["domain_id"], review["revision"]) != (domain["id"], domain["revision"]):
        raise ValueError("The workspace review belongs to a different domain or revision.")
    wanted = {}
    for item in snapshot["items"]:
        key = f"record/{item['kind']}/{item['id']}"
        if key not in keys:
            continue
        record = dict(item)
        if record.get("document"):
            record["document"] = {k: v for k, v in record["document"].items() if k != "fetched_at"}
        # A v1 record without glossary claims is encoded as [record, []].
        # A different value cannot supply a registered endpoint for this review.
        encoded = json.dumps([record, []], sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()
        if (hashlib.sha256(encoded).hexdigest() == keys[key]["content_sha256"]
                and review["entries"].get(key, {}).get("status") == keys[key]["status"]):
            wanted[key] = record
    return wanted


def _checked_page(page, args):
    revision, total = page["revision"], page["total"]
    offset, limit = args["offset"], args["limit"]
    if (page["domain_id"] != args["domain_id"] or type(revision) is not int or revision < 1
            or revision != args.get("expected_revision", revision)):
        raise ValueError("The catalog returned a different domain or revision.")
    if (type(page["offset"]) is not int or type(page["limit"]) is not int
            or page["offset"] != offset or page["limit"] != limit or type(total) is not int
            or total < 0 or not isinstance(page["rows"], list)
            or len(page["rows"]) != min(limit, max(0, total - offset))):
        raise ValueError("The catalog returned an inconsistent record page.")
    return revision


def _checked_identity(row, cloud, args, revision):
    if cloud and (row["domain_id"] != args["domain_id"] or type(row["revision"]) is not int
                  or row["revision"] != revision):
        raise ValueError("A returned Google row belongs to a different domain or revision.")
    state = row["approval_status"] if cloud else row["status"]
    category = row["category"]
    if (state not in ("pending", "approved") or args["status"] not in ("all", state)
            or not (args["kind"] in ("all", category) or args["kind"] == "definition" and row.get("is_definition") is True)):
        raise ValueError("A returned record does not match the requested approval or category filter.")
    return state, category, row["content_key"] if cloud else row["key"]


def _taxonomy_link(row):
    """Project the broader assertion on this stored version of a classification."""
    if row.get("change") == "deleted":
        return {"state": "deleted"}
    value = row.get("value")
    if value is None:
        return {"state": "value_unavailable"}
    raw = json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()
    if hashlib.sha256(raw).hexdigest() != row.get("content_sha256"):
        raise ValueError("The taxonomy record differs from its recorded SHA-256.")
    item = value[0] if isinstance(value, list) and value else None
    if (not isinstance(item, dict) or item.get("domain_id") != row["domain_id"] or item.get("kind") != "taxonomy"
            or not isinstance(item.get("id"), str) or not DOMAIN_ID.fullmatch(item["id"])
            or row["content_key"] != "record/taxonomy/" + item["id"]):
        raise ValueError("The taxonomy record does not belong to the selected domain and content key.")
    evidence = item.get("evidence") or {}
    if not isinstance(evidence, dict):
        return {"state": "value_unavailable"}
    link = {"state": "no_broader_assertion", "id": item["id"]}
    if isinstance(item.get("subtype"), str) and item["subtype"]:
        link["subtype"] = item["subtype"]
    if evidence.get("relation") == "broader":
        parent = evidence.get("target_id")
        if not isinstance(parent, str) or not DOMAIN_ID.fullmatch(parent):
            return {"state": "invalid_broader"}
        link.update(state="asserted", broader_id=parent)
    return link


async def consumption(call, reference, project=None, revision=None, status="approved", kind=None, limit=25, offset=0,
                      origin="auto", expected_publication=None):
    """Locate an exact domain's data, approval-filtered records and source references."""
    _paging(limit, offset)
    kind = "all" if kind is None else kind
    if status not in {"approved", "pending", "all"} or kind not in KINDS:
        raise ValueError("Choose an explicit approval state and a supported content category.")
    if origin not in ("auto", "google", "workspace"):
        raise ValueError("Choose auto, google or workspace as the consumption origin.")
    if revision is not None and (type(revision) is not int or revision < 1):
        raise ValueError("Choose a positive integer snapshot revision.")
    directory = await _directory(call, project, reference, revision=revision, origin=origin, expected_publication=expected_publication)
    matches = _resolve(reference, directory.domains)
    if len(matches) != 1:
        return directory.unresolved(matches)
    domain = matches[0]
    direct = directory.publications is not None
    if direct and origin == "workspace":
        raise ValueError("This connection reads Google publications. Use origin='google' or connect an editorial workspace.")
    if selection := directory.selection_result(domain):
        return selection
    call = directory.reader(call, domain, revision)
    domain_id = domain["id"]
    args = {"domain_id": domain_id, "status": status, "kind": kind, "limit": limit, "offset": offset}
    if revision is not None:
        args["expected_revision"] = revision
    cloud = origin != "workspace"
    if cloud:
        try:
            page = await call(GOOGLE, {**args, "include_values": True})
        except RuntimeError as exc:
            absent = (f"No Google approval snapshot is registered for domain {domain_id}. "
                      "Use domains import-google to synchronize that revision.")
            if direct or origin != "auto" or revision is not None or str(exc) != absent:
                raise
            cloud = False
    if not cloud:
        if revision is not None and revision != domain["revision"]:
            raise ValueError("The workspace revision has changed. Start a new query at the current revision.")
        args["expected_revision"] = domain["revision"]
        page = await call(LOCAL, args)
    page_revision = _checked_page(page, args)
    args["expected_revision"] = page_revision
    local_revision = page_revision if direct or not cloud else page["local_revision"]
    targets = _google_targets(page, domain, args) if cloud else {"mcp": _tool(LOCAL, args)}
    items = {} if cloud else await _workspace_items(call, domain, page)
    records = []
    seen_versions = set()
    for row_offset, row in enumerate(page["rows"], offset):
        state, category, key = _checked_identity(row, cloud, args, page_revision)
        # A retained approval and a proposal may share a key, but the same
        # version twice would silently displace another record on this page.
        if not isinstance(key, str) or not key or (key, state) in seen_versions:
            raise ValueError("The catalog returned an invalid or duplicate record version.")
        seen_versions.add((key, state))
        deleted = row.get("change") == "deleted"
        pins = [] if deleted else _source_pins({**row, "domain_id": domain_id}, local_revision, items.get(key), direct=direct)
        next_ref = REFERENCE_LIMIT if len(pins) > REFERENCE_LIMIT else None
        record = {"content_key": key, "label": row["label"], "category": category, "approval_status": state,
                  "change": row.get("change"), "source_references": pins[:REFERENCE_LIMIT],
                  "source_reference_count": len(pins), "next_reference_offset": next_ref}
        for flag in ("is_definition", "is_context"):
            if type(row.get(flag)) is bool:
                record[flag] = row[flag]
        scope = {"reference": domain["reference"], "revision": page_revision, "status": state,
                 "origin": "google" if cloud else "workspace", "content_key": key, **_publication_args(domain, page_revision)}
        if domain.get("project"):
            scope["project"] = domain["project"]
        if cloud:
            record["read_record"] = _tool("read_catalog_record", scope, server="knowledge-catalog-reader")
            if category == "taxonomy" and kind == "taxonomy":
                record["taxonomy_link"] = _taxonomy_link(row)
            if category == "analysis" and not deleted:
                record["read_graph"] = _tool("read_catalog_graph", scope, server="knowledge-catalog-reader")
        if pins:
            # Preserve the stored order and every explicit index. A registered URL or
            # document header can precede the first quotation we can actually verify.
            document_index = witness_index = None
            for index, pin in enumerate(pins):
                if "workspace_document" not in pin and "google_document" not in pin:
                    continue
                if document_index is None:
                    document_index = index
                if pin.get("quote") and pin.get("locator"):
                    witness_index = document_index = index
                    break
            read = {**scope, "citation_index": witness_index if witness_index is not None else 0}
            record["read_citation"] = _tool("read_catalog_citation", read, server="knowledge-catalog-reader")
            if document_index is not None:
                record["read_document"] = _tool("read_catalog_document", {**scope, "citation_index": document_index},
                                                server="knowledge-catalog-reader")
        if next_ref is not None and direct:
            record["full_reference_source"] = _tool("read_catalog_citation", {**read, "citation_index": next_ref},
                                                   server="knowledge-catalog-reader")
        elif next_ref is not None:
            read = ({**args, "status": state, "content_key": key, "include_values": True, "offset": 0, "limit": 1}
                    if cloud else {**args, "offset": row_offset, "limit": 1})
            record["full_reference_source"] = _tool(GOOGLE if cloud else LOCAL, read)
        if not pins and not deleted:
            record["reference_note"] = "No direct source reference is recorded for this version."
        if not cloud and category == "source" and not deleted and key not in items:
            record["reference_note"] = "The current source could not be matched to this reviewed version."
        if row.get("catalog_entry"):
            groups = {g for g in (page.get("entry_group"), (page.get("catalog_index") or {}).get("entry_group")) if g}
            if not any(re.fullmatch(re.escape(g) + r"/entries/[A-Za-z0-9_%-]+", row["catalog_entry"]) for g in groups):
                raise ValueError("A record points outside the verified native catalog index.")
            record["catalog_entry"] = row["catalog_entry"]
        records.append(record)
    result = {"state": "ready", "domain": {**domain, "revision": local_revision},
            "origin": "google_snapshot" if cloud else "editorial_workspace", "revision": page_revision,
            "newer_local_revision": local_revision > page_revision, "filters": {"status": status, "kind": kind},
            "targets": targets, "records": records, **_page(page["total"], limit, offset)}
    result["next_page"] = None
    if direct:
        result.update(backend="gcloud", domain=domain)
        if parse_reference(domain["reference"]):
            result["snapshot_reference"] = domain["reference"]
        elif records:
            key = domain["project"], domain["location"], domain_id
            snapshot = _selected_snapshot(_snapshot_options(directory.publications, key, page_revision), expected_publication)
            pin = publication_reference(snapshot, records[0].get("catalog_entry"))
            if pin:
                result["snapshot_reference"] = pin
        home = {"reference": domain["reference"], "project": domain["project"], "revision": page_revision,
                **_publication_args(domain, page_revision)}
        result["read_assets"] = _tool("list_catalog_assets", home, server="knowledge-catalog-reader")
        result["read_counts"] = _tool("get_catalog_counts", home, server="knowledge-catalog-reader")
        if directory.summary.get("complete") is False:
            result.update(directory.summary)
        result.pop("newer_local_revision")
        targets["mcp"] = _tool("get_domain_consumption", {**home,
                              "status": status, "kind": kind, "limit": limit, "offset": offset, "origin": "google"},
                              server="knowledge-catalog-reader")
    if result["next_offset"] is not None:
        continuation = {"reference": domain["reference"], "revision": page_revision, "origin": "google" if cloud else "workspace",
                        "kind": kind, "status": status, "limit": limit, "offset": result["next_offset"],
                        **_publication_args(domain, page_revision)}
        if domain["project"]:
            continuation["project"] = domain["project"]
        result["next_page"] = _tool("get_domain_consumption", continuation, server="knowledge-catalog-reader")
    if not cloud:
        result["scope_note"] = ("The workspace review lists current candidates. An edited or deleted source "
                                "appears as pending. The Google snapshot supports reading retained approved versions.")
    return result
