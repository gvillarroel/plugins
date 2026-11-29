"""Synthetic editorial records for the linked customer and after-sales domains."""

from .domains import _log, _set_editorial_parent

CUSTOMERS = "clientes-demo"
AFTER_SALES = "posventa-demo"
SAMPLE_EVENT = "linked-demo"

# The same local identifiers intentionally have different meanings in each domain.
SAMPLES = {
    CUSTOMERS: (
        "Customers",
        "November portfolio with 120 accounts, including 96 active accounts and 24 in onboarding.",
        [
            (
                "operator",
                "mesa",
                "Sales support desk",
                "ServiceNow",
                "Handles requests for access to the customer portfolio.",
            ),
            (
                "source",
                "registro",
                "Customer portfolio",
                "Sample table",
                "The November snapshot contains 120 accounts. C-014 is an active digital account. C-027 is a retail account in onboarding.",
            ),
            (
                "source",
                "guia",
                "Customer segmentation guide",
                "Sample document",
                "The portfolio includes 78 small and medium business accounts and 42 enterprise accounts.",
            ),
            (
                "glossary",
                "activo",
                "Active",
                "Term",
                "An account with at least one purchase in the past 90 days.",
            ),
            (
                "taxonomy",
                "clasificacion",
                "Acquisition channels",
                "Taxonomy",
                "Digital accounts (72), retail accounts (30) and partner accounts (18).",
            ),
            (
                "ontology",
                "modelo",
                "Account and contact",
                "Relationship",
                "An account can have several contacts. Contact CT-031 belongs to account C-014.",
            ),
            (
                "context",
                "criterio",
                "Portfolio snapshot",
                "Rule",
                "Count each account once at the end of November, even if it has multiple contacts.",
            ),
            (
                "evaluation",
                "control",
                "Portfolio reconciliation",
                "Control",
                "The 96 active accounts and 24 in onboarding must total 120 unique accounts. Expected difference is zero.",
            ),
        ],
    ),
    AFTER_SALES: (
        "After-sales service",
        "The November service log contains 18 cases, including 14 resolved and 4 open.",
        [
            (
                "operator",
                "mesa",
                "After-sales support desk",
                "Jira",
                "Manages access to the case log and its categories.",
            ),
            (
                "operator",
                "calidad",
                "Response time monitoring",
                "GitHub Workflows",
                "A sample workflow checks first response times each day.",
            ),
            (
                "source",
                "registro",
                "Case log",
                "Sample table",
                "The sample contains 18 cases. PV-010 is a resolved return. PV-018 is an open warranty case.",
            ),
            (
                "source",
                "guia",
                "Warranty guide",
                "Sample document",
                "For a warranty case, record the product and purchase date before assigning it to technical support.",
            ),
            (
                "glossary",
                "activo",
                "Active",
                "Term",
                "An unresolved case, including cases opened by accounts that no longer make purchases.",
            ),
            (
                "taxonomy",
                "clasificacion",
                "Contact reasons",
                "Taxonomy",
                "Warranty (9 cases), returns (6) and follow-up (3).",
            ),
            (
                "ontology",
                "modelo",
                "Case and resolution",
                "Relationship",
                "Each case has one contact reason. Case PV-010 closed with resolution R-010, a refund.",
            ),
            (
                "context",
                "criterio",
                "First response",
                "Rule",
                "Count business hours from case creation to the first response from a person.",
            ),
            (
                "evaluation",
                "control",
                "Response time target",
                "Control",
                "Sixteen of 18 cases received a response within eight business hours (88.9%). The target is 90%.",
            ),
        ],
    ),
}


def linked_workspace(workspace):
    """Install the pair in one transaction, preserving later edits and other domains."""
    with workspace._transaction(write=True) as conn:
        existing = conn.execute(
            """SELECT d.id, d.example, EXISTS(
                   SELECT 1 FROM history h WHERE h.domain_id=d.id AND h.action=?
               ) FROM domains d WHERE d.id IN (?, ?)""",
            (SAMPLE_EVENT, CUSTOMERS, AFTER_SALES),
        ).fetchall()
        if existing:
            if len(existing) != len(SAMPLES) or not all(row[1] and row[2] for row in existing):
                raise ValueError("A sample domain ID is already in use.")
        else:
            for domain_id, (title, description, records) in SAMPLES.items():
                conn.execute(
                    """INSERT INTO domains (id,title,description,binding,revision,status,example)
                       VALUES (?,?,?,'',1,'draft',1)""",
                    (domain_id, title, description),
                )
                for kind, item_id, label, subtype, details in records:
                    item = dict(kind=kind, id=item_id, title=label, subtype=subtype, description=details)
                    if kind == "source":
                        item.update(operator_id="mesa", access=f"Request read access from the {title} support desk.")
                    workspace._save_item(conn, domain_id, item)
                _log(conn, domain_id, 1, SAMPLE_EVENT, "November sample with synthetic data.")
            _set_editorial_parent(conn, AFTER_SALES, CUSTOMERS)
    return workspace.list_domains()
