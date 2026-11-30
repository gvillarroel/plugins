"""Domain workspace commands, including a separate synthetic catalog for visual exploration."""

import base64
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from .domains import DomainStore, _log, domain_path


def arguments(commands):
    domains = commands.add_parser(
        "domains", help="Explore a catalog workspace with explicit domain ownership"
    )
    actions = domains.add_subparsers(dest="domain_command", required=True)
    directory = actions.add_parser("list", help="List registered domains across projects")
    directory.add_argument("--project", help="Filter by the domain's hosting Google Cloud project")
    directory.add_argument("--location", help="Filter the selected project's domains by location")
    projects = actions.add_parser("projects", help="List Google Cloud hosting projects and configured locations")
    projects.add_argument("--discover", action="store_true", help="Also discover accessible projects with the local Google identity")
    projects.add_argument("--page-token", default="", help="Continue the previous Google project discovery page")
    request = actions.add_parser("request", aliases=["create"], help="Register an editorial domain in a chosen Google project")
    request.add_argument("domain_id")
    request.add_argument("--title", required=True)
    request.add_argument("--project", required=True)
    request.add_argument("--location", required=True)
    request.add_argument("--description", default="")
    request.add_argument("--parent-id")
    request.add_argument("--binding", default="", help="Existing Google DataDomain resource in the selected project and location")
    assign = actions.add_parser("assign-home", help="Set the hosting project and location for a legacy unassigned domain")
    assign.add_argument("domain_id")
    assign.add_argument("--project", required=True)
    assign.add_argument("--location", required=True)
    assign.add_argument("--expected-revision", type=int, required=True)
    actions.add_parser("demo", help="Populate an empty workspace with two synthetic domains")
    actions.add_parser("linked-demo", help="Add the linked Customers and After-sales service sample domains")
    show = actions.add_parser("show")
    show.add_argument("domain_id")
    allow = actions.add_parser("allow-web-prefix", help="Allow documentation paths for this domain's crawler")
    allow.add_argument("domain_id")
    allow.add_argument("prefix", nargs="+", help="Approved public HTTPS document collection")
    discover = actions.add_parser("discover", help="Search permitted documentation for topic evidence")
    discover.add_argument("domain_id")
    discover.add_argument("--seed", action="append", required=True, help="Starting URL (repeatable)")
    discover.add_argument("--topic", action="append", required=True, help="Term or phrase (repeatable)")
    discover.add_argument("--max-pages", type=int, default=24)
    discover.add_argument("--max-depth", type=int, default=2)
    discover.add_argument("--max-results", type=int, default=10)
    discover.add_argument("--expected-revision", type=int)
    discover.add_argument("--save", action="store_true", help="Save the ranked matches in this domain")
    ontology = actions.add_parser("ontology", help="Read a scoped topic's coverage, source graphs and reviewed alignments")
    ontology.add_argument("domain_id")
    ontology.add_argument("topic_id")
    ontology.add_argument("--view", default="summary",
                          choices=("manifest", "summary", "sources", "source", "staged_source", "patterns",
                                   "pattern", "relations", "relation_evidence", "relation_meaning", "subjects", "subject", "changes", "alignment_part",
                                   "graph", "catalogued_graph", "connectivity", "schema_validation", "specimen_validation"))
    for field in ("source-id", "concept-id", "subject-id", "from-id", "predicate", "to-id", "part", "part-id", "proposal-id",
                  "state", "category", "match"):
        ontology.add_argument("--" + field)
    ontology.add_argument("--local-id", help="Source-local concept ID for an applied source observations page")
    ontology.add_argument("--citation-filter", choices=("all", "cited", "uncited"),
                          help="Filter captured passages by verified source-local citations")
    ontology.add_argument("--passage-query", help="Find literal text within the selected source's captured passages")
    ontology.add_argument("--revision", type=int, help="Revision of the applied topic analysis")
    ontology.add_argument("--source-order", choices=("inventory", "lowest_citation_share"),
                          help="Order all measurable sources by cited share before paging the sources view")
    ontology.add_argument("--offset", type=int, default=0)
    ontology.add_argument("--limit", type=int, default=20)
    ontology_export = actions.add_parser("ontology-export", help="Export a topic's source graphs and canonical ontology as a ZIP")
    ontology_export.add_argument("domain_id")
    ontology_export.add_argument("topic_id")
    ontology_export.add_argument("--expected-revision", type=int, required=True)
    ontology_export.add_argument("--include-documents", action="store_true",
                                 help="Include the complete captured text of the source versions used by this topic")
    ontology_export.add_argument("--output", type=Path, required=True)
    report = actions.add_parser("report", help="Export the selected domain's PDF report or offline glossary")
    report.add_argument("domain_id")
    report.add_argument("--output", type=Path, required=True, help="New report file")
    report.add_argument("--format", choices=("pdf", "pdf_with_specimens", "glossary_zip"), default="pdf")
    report.add_argument("--approval-filter", choices=("approved", "pending_changes", "all"),
                        help="Use approved for the approved report, all for the full draft including pending content, "
                             "or pending_changes for proposed additions, edits and removals.")
    report.add_argument("--expected-revision", type=int, help="Export only if the domain is at this revision")
    for command in (report, ontology_export):
        command.add_argument("--source", choices=("workspace", "google"), default="workspace",
                             help="Read a local revision or a verified snapshot from the domain's Google dataset")
        command.add_argument("--receipt", type=Path, help="Select a specific Google publication receipt")
    export = actions.add_parser(
        "export-google", help="Prepare an offline BigQuery and Knowledge Catalog import ZIP for one revision"
    )
    export.add_argument("domain_id")
    export.add_argument("--project", help="Hosting project; omit to use the domain's registered home")
    export.add_argument("--location", help="Hosting region; omit to use the domain's registered home")
    export.add_argument("--google-domain-id", help="Proposed remote DataDomain ID for an editorial domain")
    export.add_argument("--owner-name", help="Actual owner contact name, for a proposed new DataDomain")
    export.add_argument("--output", type=Path, required=True, help="New ZIP file")
    export.add_argument("--include-published-projection",action="store_true",
                        help="Include the typed BigQuery table of reviewed ontology classes, relations and omissions")
    apply = actions.add_parser(
        "import-google", help="Preview or apply an exact domain revision in Google Cloud"
    )
    apply.add_argument("domain_id")
    apply.add_argument("--project", help="Hosting project; omit to use the domain's registered home")
    apply.add_argument("--location", help="Hosting region; omit to use the domain's registered home")
    apply.add_argument("--google-domain-id")
    apply.add_argument("--include-published-projection",action="store_true",help="Include the published ontology table in the confirmed import")
    apply.add_argument("--owner-name")
    apply.add_argument("--confirm", help="Exact SHA-256 of the reviewed plan; omission previews offline")
    for parser in (apply, export):
        parser.add_argument("--scope-mode", type=lambda mode: mode.replace("-", "_"),
                            choices=("data_domain", "entry_group"), default="data_domain",
                            help="Use a Google DataDomain or an isolated Knowledge Catalog entry group (entry-group)")
        parser.add_argument("--native-entries", action="store_true",
                            help="Index each editorial version as a native entry (always enabled for entry-group)")
    restore = actions.add_parser(
        "restore-google", help="Recover a published domain into a fresh local workspace"
    )
    restore.add_argument("--receipt", type=Path, required=True, help="JSON receipt returned by import-google")
    content = actions.add_parser("read-google-content", help="Query approved or pending content in one Google domain")
    content.add_argument("domain_id")
    content.add_argument("--expected-revision", type=int, help="Pin an uploaded revision; default is the latest registered snapshot")
    content.add_argument("--receipt", type=Path, help="Select a specific Google publication receipt")
    content.add_argument("--status", choices=("all", "approved", "pending"), default="all")
    content.add_argument("--kind", default="all", help="Filter by category, or definition for every definition category")
    content.add_argument("--change", choices=("all", "added", "modified", "deleted"), default="all")
    content.add_argument("--content-key", help="Return only this exact key within the selected domain")
    content.add_argument("--include-values", action="store_true", help="Return the saved value for each version")
    content.add_argument("--offset", type=int, default=0)
    content.add_argument("--limit", type=int, default=25)
    projection = actions.add_parser("read-google-projection",help="Read one verified Google snapshot's published ontology")
    projection.add_argument("domain_id")
    projection.add_argument("--expected-revision",type=int,required=True)
    projection.add_argument("--receipt",type=Path,required=True)
    projection.add_argument("--layer",choices=("topics","classes","relations","omissions","graph"),default="topics")
    projection.add_argument("--topic-id")
    projection.add_argument("--topic-revision",type=int)
    projection.add_argument("--predicate")
    projection.add_argument("--offset",type=int,default=0)
    projection.add_argument("--limit",type=int,default=20)
    build = actions.add_parser("build", help="Export a published domain as a portable read-only plugin")
    build.add_argument("domain_id")
    build.add_argument("--output", type=Path, required=True)
    skills = actions.add_parser("skills", help="Prepare the scoped catalog skill editions for one domain")
    skills.add_argument("domain_id")
    skills.add_argument("--output", type=Path, required=True)
    skills.add_argument("--host", choices=("codex", "claude", "both"), default="both")
    skills.add_argument("--expected-revision", type=int)
    call = actions.add_parser("call", help="Run a workspace tool using a JSON argument object")
    call.add_argument("name")
    call.add_argument("--json", type=Path, help="UTF-8 file with tool arguments")


def run(args):
    workspace = DomainStore(domain_path(args.home))
    if args.domain_command == "list":
        return workspace.list_domains(project=args.project, location=args.location)
    if args.domain_command == "projects":
        from .domain_projects import catalog_projects

        return catalog_projects(workspace.path.parent, discover=args.discover, page_token=args.page_token)
    if args.domain_command in {"request", "create"}:
        return workspace.execute("request_domain", dict(
            id=args.domain_id, title=args.title, project=args.project, location=args.location,
            description=args.description, parent_id=args.parent_id, binding=args.binding,
        ))
    if args.domain_command == "assign-home":
        return workspace.execute("assign_domain_home", dict(
            domain_id=args.domain_id, project=args.project, location=args.location,
            expected_revision=args.expected_revision,
        ))
    if args.domain_command == "show":
        return workspace.open_domain(args.domain_id)
    if args.domain_command == "allow-web-prefix":
        return workspace.semantic.allow_web_prefixes(args.domain_id, args.prefix)
    if args.domain_command == "discover":
        rev = args.expected_revision
        if rev is None:
            rev = workspace.open_domain(args.domain_id)["domain"]["revision"]
        return workspace.semantic.discover_domain_documents(
            args.domain_id, rev, args.seed, args.topic, args.max_pages, args.max_depth, args.max_results, args.save
        )
    if args.domain_command == "ontology":
        from .domain_server import domain_tools

        api = domain_tools(workspace)
        common = dict(domain_id=args.domain_id, topic_id=args.topic_id, offset=args.offset, limit=args.limit)
        if args.view == "manifest":
            if args.source_order:
                raise ValueError("Choose a source order only for the sources view.")
            return api["ontology_source_manifest"](**common, part=args.part or "sources")
        filters = {k: getattr(args, k) for k in
                   ("view", "source_id", "concept_id", "local_id", "subject_id", "from_id", "predicate", "to_id", "part",
                    "part_id", "proposal_id", "revision", "state", "category", "match", "source_order",
                    "citation_filter", "passage_query")}
        return api["read_domain_ontology"](**common, **filters)
    if args.domain_command in {"report", "ontology-export"}:
        receipt = json.loads(args.receipt.read_text(encoding="utf-8-sig")) if args.receipt else None
        if args.domain_command == "report":
            from .domain_google_query import domain_report_from_source

            data, metadata = domain_report_from_source(
                workspace, args.domain_id, args.expected_revision, format=args.format,
                approval_filter=args.approval_filter, source=args.source, receipt=receipt,
            )
        else:
            from .domain_google_query import domain_ontology_from_source

            data, metadata = domain_ontology_from_source(workspace, args.domain_id, args.topic_id, args.expected_revision,
                                                        include_documents=args.include_documents, source=args.source, receipt=receipt)
        output = args.output.expanduser().absolute()
        output.parent.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(dir=output.parent, prefix=".kc-report-", delete_on_close=False) as staged:
            staged.write(data)
            staged.close()
            os.link(staged.name, output)
        return {
            "file": str(output),
            "domain_id": args.domain_id,
            **metadata,
            "size_bytes": len(data),
        }
    if args.domain_command == "restore-google":
        from .domain_google_restore import restore_google

        return restore_google(workspace, json.loads(args.receipt.read_text(encoding="utf-8-sig")))
    if args.domain_command == "read-google-content":
        from .domain_google_query import read_google_domain_content

        return read_google_domain_content(
            workspace, args.domain_id, args.expected_revision,
            json.loads(args.receipt.read_text(encoding="utf-8-sig")) if args.receipt else None,
            status=args.status, kind=args.kind, change=args.change, content_key=args.content_key,
            include_values=args.include_values, offset=args.offset, limit=args.limit,
        )
    if args.domain_command == "read-google-projection":
        from .domain_google_projection import read_google_projection

        return read_google_projection(workspace,args.domain_id,args.expected_revision,
            json.loads(args.receipt.read_text(encoding="utf-8-sig")),layer=args.layer,topic_id=args.topic_id,
            topic_revision=args.topic_revision,predicate=args.predicate,offset=args.offset,limit=args.limit)
    if args.domain_command == "import-google":
        from .domain_google_import import import_google

        return import_google(
            workspace,
            args.domain_id,
            args.project,
            args.location,
            google_domain_id=args.google_domain_id,
            owner_name=args.owner_name,
            confirmation=args.confirm,
            include_published_projection=args.include_published_projection,
            scope_mode=args.scope_mode,
            native_entries=args.native_entries,
        )
    if args.domain_command == "export-google":
        from .domain_google_export import export_google

        return export_google(
            workspace,
            args.domain_id,
            args.project,
            args.location,
            args.output,
            google_domain_id=args.google_domain_id,
            owner_name=args.owner_name,
            include_published_projection=args.include_published_projection,
            scope_mode=args.scope_mode,
            native_entries=args.native_entries,
        )
    if args.domain_command == "demo":
        return example_workspace(workspace)
    if args.domain_command == "linked-demo":
        from .domain_samples import linked_workspace

        return linked_workspace(workspace)
    if args.domain_command == "skills":
        from .domain_skills import materialize

        return materialize(workspace.open_domain(args.domain_id), args.output, args.host, expected_revision=args.expected_revision)
    if args.domain_command == "build":
        package = workspace.build_domain_plugin(args.domain_id)
        with args.output.open("xb") as output:
            output.write(base64.b64decode(package["content_base64"]))
        return {
            "file": str(args.output.resolve()),
            "domain_id": args.domain_id,
            "revision": package["revision"],
        }
    payload = json.loads(args.json.read_text(encoding="utf-8-sig")) if args.json else {}
    from .domain_server import domain_tools

    api = domain_tools(workspace)
    if args.name not in api or not isinstance(payload, dict):
        raise ValueError("Unknown operation or arguments.")
    return api[args.name](**payload)


def example_workspace(workspace):
    examples = {
        "ventas": (
            "Sales",
            "Orders, billing and sales terminology.",
            [
                (
                    "operator",
                    "mesa",
                    "Sales data desk",
                    "ServiceNow",
                    "Handles read access requests from the sales team.",
                ),
                ("source", "clientes", "Customers", "BigQuery", "Customer accounts with invoiced orders."),
                (
                    "source",
                    "guia",
                    "Sales handbook",
                    "Google Docs",
                    "Guidance for interpreting invoices.",
                ),
                (
                    "taxonomy",
                    "canales",
                    "Sales channels",
                    "SKOS",
                    "Direct sales, distributors and e-commerce.",
                ),
                (
                    "glossary",
                    "cliente",
                    "Active customer",
                    "Term",
                    "An account with at least one invoiced order.",
                ),
                ("ontology", "pedido", "Order and account", "RDF", "An order is billed to an account."),
                (
                    "context",
                    "ingresos",
                    "Net revenue",
                    "Rule",
                    "Deduct returns from the invoiced amount.",
                ),
                (
                    "evaluation",
                    "cierre",
                    "Monthly close",
                    "Control",
                    "Reconcile revenue with the accounting close.",
                ),
            ],
        ),
        "soporte": (
            "Support",
            "Support cases, procedures and response times.",
            [
                (
                    "operator",
                    "mesa",
                    "Support desk",
                    "Jira",
                    "Handles access requests for the support project.",
                ),
                (
                    "operator",
                    "automatizacion",
                    "Support workflows",
                    "GitHub Workflows",
                    "Maintains workflows that check support cases.",
                ),
                (
                    "source",
                    "clientes",
                    "Customers",
                    "File",
                    "Contacts who opened support cases.",
                ),
                ("source", "procedimiento", "On-call guide", "Skill", "Steps for handling a support case."),
                ("glossary", "cliente", "Active customer", "Term", "A contact with an open support case."),
                (
                    "context",
                    "horario",
                    "Support hours",
                    "Rule",
                    "Measure response time in business hours.",
                ),
            ],
        ),
    }
    with workspace._transaction(write=True) as conn:
        if conn.execute("SELECT 1 FROM domains LIMIT 1").fetchone():
            raise ValueError("Choose an empty workspace with --home to generate the demo.")
        for domain_id, (title, description, records) in examples.items():
            conn.execute("INSERT INTO domains VALUES (?,?,?,'',1,'draft',1)", (domain_id, title, description))
            for kind, item_id, item_title, subtype, details in records:
                fields = dict(kind=kind, id=item_id, title=item_title, subtype=subtype, description=details)
                if kind == "source":
                    fields.update(
                        access=f"Request access from the {title} operator and describe the intended use.",
                        operator_id="mesa",
                    )
                workspace._save_item(conn, domain_id, fields)
            _log(conn, domain_id, 1, "demo", "Sample data.")
    return workspace.list_domains()
