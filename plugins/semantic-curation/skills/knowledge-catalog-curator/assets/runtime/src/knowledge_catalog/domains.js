// This workspace uses the same scoped operations through both host transports.
(() => {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const host = window.catalogHost;
  const icons = {
    catalog: "M3 6l9-4 9 4-9 4-9-4Zm0 6 9 4 9-4M3 17l9 4 9-4",
    map: "M6 6h4v4H6z M15 14h4v4h-4z M4 16h3v3H4z M10 9l5 6M7 10l-1 6",
    list: "M8 6h12M8 12h12M8 18h12M4 6h.1M4 12h.1M4 18h.1",
    add: "M12 5v14M5 12h14",
    refresh: "M20 11a8 8 0 1 0-2 7M20 4v7h-7",
    expand: "M4 10V4h6M14 4h6v6M20 14v6h-6M10 20H4v-6",
    download: "M12 3v12m-5-5 5 5 5-5M4 16v4h16v-4",
    collapse: "M10 4v6H4m10-6v6h6m0 4h-6v6m-4 0v-6H4",
    scope:
      "M9 3H4v5M15 3h5v5M4 16v5h5M20 16v5h-5M9 12a3 3 0 1 0 6 0 3 3 0 0 0-6 0",
    source:
      "M4 7c0-5 16-5 16 0 0 5-16 5-16 0Zm0 0v5c0 5 16 5 16 0V7M4 12v5c0 5 16 5 16 0v-5",
    ontology: "M9 3h6v5H9zM3 16h6v5H3zM15 16h6v5h-6zM12 8v4M6 16v-4h12v4",
    taxonomy: "M4 4v14h5M4 8h5M10 5h10v5H10zM10 15h10v5H10z",
    glossary: "M3 5q5-2 9 1 4-3 9-1v14q-5-2-9 1-4-3-9-1zM12 6v13",
    context: "M3 5h18v12H9l-5 4v-4H3zM7 9h10M7 13h6",
    evaluation: "M4 5h16v15H4zM7 12l3 3 6-7",
    operator: "M6 3v5m0 4v9m12-18v9m0 4v5M3 9h6v3H3zM15 12h6v4h-6z",
    governance: "m12 3 8 4v5c0 5-5 8-8 10-3-2-8-5-8-10V7z M8 12l3 3 5-6",
    capabilities: "m4 6 8-3 8 3-8 4z M4 11l8 4 8-4 M4 16l8 4 8-4",
    local: "M3 4h18v13H3zM8 21h8m-4-4v4",
    cloud: "M6 18a5 5 0 0 1-1-10 7 7 0 0 1 13-1 6 6 0 0 1 0 11z",
    terminal: "m5 6 5 5-5 5m7 1h7",
    enter: "M20 5v9H5m5-5-5 5 5 5",
    edit: "m4 16 12-12 4 4L8 20l-5 1z M14 6l4 4",
    remove: "M4 6h16M9 6V4h6v2M6 6l1 15h10l1-15M10 10v7m4-7v7",
    link: "M12 6h7v7M19 6l-9 9M10 5H4v15h15v-6",
    clock: "M3 12a9 9 0 1 0 18 0 9 9 0 0 0-18 0m9-5v6l4 2",
  };
  function el(tag, className, value) {
    const n = document.createElement(tag);
    if (className) n.className = className;
    if (value !== undefined) n.textContent = value;
    return n;
  }
  function svg(tag, attrs = {}) {
    const n = document.createElementNS("http://www.w3.org/2000/svg", tag);
    Object.entries(attrs).forEach(([key, v]) => n.setAttribute(key, String(v)));
    return n;
  }
  function icon(key) {
    const n = svg("svg", {
      viewBox: "0 0 24 24",
      class: "ico",
      "aria-hidden": "true",
    });
    n.append(svg("path", { d: icons[key] || icons.catalog }));
    return n;
  }
  function button(label, click, options = {}) {
    const b = el("button", options.cls || "button");
    b.type = "button";
    if (options.icon) b.append(icon(options.icon));
    if (options.iconOnly) {
      b.setAttribute("aria-label", label);
      b.title = label;
    } else b.append(document.createTextNode(label));
    b.addEventListener("click", click);
    return b;
  }
  document.querySelectorAll("[data-icon]").forEach((n) => {
    n.append(icon(n.dataset.icon));
    n.style.display = "inline-flex";
  });
  const categories = {
    source: ["Sources", "source"],
    ontology: ["Ontologies", "ontology"],
    taxonomy: ["Taxonomies", "taxonomy"],
    glossary: ["Glossary", "term"],
    context: ["Contexts", "context"],
    evaluation: ["Evaluations", "evaluation"],
    operator: ["Operators", "operator"],
    governance: ["Governance", ""],
    capabilities: ["Capabilities", ""],
  };
  const subtypes = {
    source: [
      "BigQuery",
      "Google Docs",
      "File",
      "Database",
      "Web",
      "Skill",
      "MCP",
      "Plugin",
      "Domain",
      "Knowledge Catalog",
    ],
    operator: ["ServiceNow", "Jira", "GitHub Actions"],
  };
  const statusNames = {
    requested: "Requested",
    draft: "Draft",
    reviewed: "Reviewed",
    published: "Published",
  };
  const actions = {
    demo: "Sample data",
    "linked-demo": "Linked sample domains",
    request: "Domain requested",
    requested: "Domain requested",
    add: "Item added",
    edit: "Item edited",
    update: "Domain updated",
    remove: "Item removed",
    review: "Review",
    publish: "Publication",
    sync: "Sync",
    crawl: "Web documents saved",
    semantic: "Semantic changes applied",
    "google-import": "Google binding verified",
    "restore-google": "Restored from Google Cloud",
  };
  const model = {
    domains: [],
    directoryProject: null,
    directoryLocation: null,
    selected: null,
    detail: null,
    loadError: "",
    tab: "source",
    mode: "map",
    peer: null,
    pairOnly: false,
    proofSource: null,
    proofKind: "",
    proofPage: 0,
    proofView: "documents",
    conceptParent: null,
    page: 0,
    epoch: 0,
    busy: false,
    available: false,
    caps: null,
    capabilityHost: "",
    capabilityStage: "",
    width: 0,
    search: "",
    reportFilter: "approved",
    reportSource: null,
    catalog: "Knowledge Catalog",
  };
  const fmt = new Intl.NumberFormat("en");
  function counted(count, singular) {
    return fmt.format(count) + " " + singular + (count === 1 ? "" : "s");
  }
  let presentation = {};
  let display = "inline",
    contextInFlight = false,
    desiredContext,
    lastContext;
  function queueContext(domain) {
    desiredContext = null;
    if (domain) {
      desiredContext = {id:domain.id, title:domain.title, revision:domain.revision};
      if (domain.project && domain.location) {
        Object.assign(desiredContext,{project:domain.project, location:domain.location});
      }
      if (domain.storage?.workspace_revision === domain.revision && domain.storage.project === domain.project &&
          domain.storage.location === domain.location) {
        desiredContext.storage = {state:domain.storage.state, google_revision:snapshotRevision(domain)};
        const verified = receiptVerification(domain);
        if (verified) Object.assign(desiredContext.storage,{resource:domain.storage.resource,
          expected_confirmation:verified.expected_confirmation});
      }
    }
    if (!contextInFlight) void updateChatContext();
  }
  async function updateChatContext() {
    contextInFlight = true;
    try {
      // Keep host updates ordered when the user switches domains during a slow request.
      while (JSON.stringify(lastContext) !== JSON.stringify(desiredContext)) {
        const selected = desiredContext;
        lastContext = selected;
        let text = "";
        try {
          const result = await host.setDomainContext?.(selected);
          if (selected)
            text = result?.ok
              ? "Domain shared with chat"
              : "In your message, mention the domain “" + selected.id + "”.";
        } catch {
          if (selected)
            text = "In your message, mention the domain “" + selected.id + "”.";
        }
        if (JSON.stringify(selected) === JSON.stringify(desiredContext))
          $("chat-context").textContent = text;
      }
    } finally {
      contextInFlight = false;
    }
  }
  function applyPresentation(update = {}) {
    presentation = { ...presentation, ...update };
    const context = presentation;
    if (context.theme === "light" || context.theme === "dark")
      document.documentElement.style.colorScheme = context.theme;
    for (const side of ["top", "right", "bottom", "left"]) {
      const size = context.safeAreaInsets?.[side];
      if (Number.isFinite(size))
        document.documentElement.style.setProperty(
          "--kc-safe-" + side,
          Math.max(0, size) + "px",
        );
    }
    display = context.displayMode || display;
    document.documentElement.dataset.display = display;
    const hostName =
      typeof context.hostName === "string" && context.hostName.trim()
        ? context.hostName.trim()
        : null;
    const label =
      display === "fullscreen" ? "Fullscreen" : "In chat";
    $("surface").replaceChildren(
      icon("context"),
      document.createTextNode([hostName, label].filter(Boolean).join(" · ")),
    );
    const toggle = $("display-mode");
    const next = display === "fullscreen" ? "inline" : "fullscreen";
    toggle.hidden =
      !host.setDisplayMode || !context.availableDisplayModes?.includes(next);
    $("footer-expand").hidden = display === "fullscreen" || toggle.hidden;
    toggle.replaceChildren(icon(next === "fullscreen" ? "expand" : "collapse"));
    toggle.title =
      next === "fullscreen" ? "Expand in chat" : "Return to chat";
    toggle.setAttribute("aria-label", toggle.title);
  }
  const boundTools = new Set([
    "assign_domain_home",
    "publish_google_snapshot",
    "list_google_publication_recoveries",
    "get_domain_reader_references",
    "recover_google_publication",
    "read_google_domain_content",
    "domain_action",
    "domain_context",
    "google_mcp_entry",
    "published_domain",
    "prepare_catalog_skill",
    "read_domain_document",
    "lookup_domain_glossary",
    "discover_domain_documents",
    "capture_discovered_documents",
    "explore_knowledge",
    "build_domain_plugin",
    "export_domain_report",
    "review_domain_content",
    "preview_domain_approval",
    "apply_domain_approval",
    "list_ontology_topics",
    "ontology_source_manifest",
    "read_domain_ontology",
    "export_domain_ontology",
    "prepare_google_publication",
  ]);
  function message(value = "", bad = false) {
    $("notice").textContent = value;
    $("notice").classList.toggle("error", bad);
  }
  function notifyError(error) {
    message(error?.message || String(error), true);
  }
  function titleOf(id) {
    return model.domains.find((d) => d.id === id)?.title || id;
  }
  function homeLabel(d) {
    return d.project ? d.project + (d.location ? " / " + d.location : "") : "";
  }
  function current() {
    return model.detail?.domain?.id === model.selected ? model.detail : null;
  }
  let away = false, directoryCheckPending = false, directoryCheckRunning = false;
  function markAway() {
    away = true;
  }
  function checkOnReturn() {
    if (away) directoryCheckPending = true;
    away = false;
    void revalidateDirectory();
  }
  // Chat tools and other hosts can write while the card is outside the user's view.
  async function revalidateDirectory() {
    if (!directoryCheckPending || away || directoryCheckRunning || !model.available ||
        model.busy || $("dialog").open || document.hidden) return;
    directoryCheckRunning = true;
    directoryCheckPending = false;
    const ticket = model.epoch, revision = current()?.domain.revision;
    const canApply = () => !away && !document.hidden && !model.busy && !$("dialog").open &&
      ticket === model.epoch && revision === current()?.domain.revision;
    try {
      const listing = await listWorkspaceDomains();
      if (!Array.isArray(listing?.domains)) throw Error("The catalog returned an invalid directory.");
      if (!canApply()) { directoryCheckPending = true; return; }
      const unchanged = listing.domains.length === model.domains.length &&
        listing.domains.every((d, index) => {
          const previous = model.domains[index];
          return previous.id === d.id && previous.revision === d.revision && previous.parent_id === d.parent_id &&
            sameStorage(previous, d);
        });
      if (unchanged) return;
      const active = listing.domains.find((d) => d.id === model.selected);
      if (!active && (model.selected || listing.domains.length)) {
        await refresh(listing);
        return;
      }
      if (active && (active.revision !== revision || !sameStorage(current()?.domain, active))) {
        const detail = validDetail(await call("open_domain", { domain_id: active.id }), active.id);
        if (!canApply()) { directoryCheckPending = true; return; }
        model.domains = listing.domains;
        applyDetail(detail, true);
      } else {
        model.domains = listing.domains;
        if (active && current()) model.detail.domain = {...current().domain, ...active};
        renderMap();
        renderComparison();
        renderInspector();
      }
    } catch (err) {
      if (canApply()) message("Could not check for changes. Select Refresh catalog to try again.", true);
    } finally {
      directoryCheckRunning = false;
      if (directoryCheckPending) queueMicrotask(revalidateDirectory);
    }
  }
  function comparisonPeer() {
    const selected = model.domains.find((d) => d.id === model.selected);
    const candidates = model.domains.filter((d) => d.id !== model.selected);
    return candidates.find((d) => d.id === model.peer) ||
      candidates.find((d) => d.id === selected?.parent_id || d.parent_id === selected?.id) ||
      candidates[0];
  }
  function selectScope(id) {
    if (model.selected === id) return;
    if (comparisonPeer()?.id === id) model.peer = model.selected;
    model.proofSource = null;
    model.conceptParent = null;
    model.proofPage = 0;
    model.selected = id;
    model.reportFilter = "approved";
    model.reportSource = null;
    model.search = "";
    queueContext(null);
  }
  function setBusy(value) {
    model.busy = value;
    $("select-project").disabled = !model.available;
    $("refresh").disabled = value || !model.available;
    $("new-domain").disabled = value || !model.available;
    $("google-cloud").disabled = value || !model.available;
    $("inspector").setAttribute("aria-busy", String(value));
    $("dialog")
      .querySelectorAll("button")
      .forEach((b) => (b.disabled = value));
    document
      .querySelectorAll("[data-write]")
      .forEach((b) => (b.disabled = value || !current()));
    if (!value && directoryCheckPending) queueMicrotask(revalidateDirectory);
  }
  async function call(name, args = {}) {
    if (boundTools.has(name) && !args.domain_id)
      throw Error("Select a domain.");
    return host.call(name, args);
  }
  function validDetail(value, id) {
    if (
      !value?.domain ||
      value.domain.id !== id ||
      !Array.isArray(value.items) ||
      value.items.some((i) => i.domain_id !== id)
    )
      throw Error(
        "The result includes data from an unexpected domain. Refresh the catalog.",
      );
    return value;
  }
  function applyDetail(detail, keepPage = false) {
    const checked = validDetail(detail, model.selected);
    if (!matchesDirectory(checked.domain, model.directoryProject, model.directoryLocation))
      throw Error("This domain is outside the selected project or location. Refresh the catalog.");
    const idx = model.domains.findIndex((d) => d.id === checked.domain.id);
    if (idx >= 0) {
      // Receipts describe this exact response. A cached receipt can refer to an older revision or home.
      const {storage, google_snapshot_revision, ...summary} = model.domains[idx];
      checked.domain = {...summary, ...checked.domain};
    }
    model.detail = checked;
    model.loadError = "";
    queueContext(checked.domain);
    if (idx < 0) model.domains.push(checked.domain);
    else model.domains[idx] = checked.domain;
    if (!keepPage) model.page = Math.floor(
      model.domains.findIndex((d) => d.id === model.selected) / 4,
    );
    render();
  }
  async function selectDomain(id, navigation) {
    if (model.busy && $("dialog").open) return;
    const ticket = ++model.epoch;
    selectScope(id);
    model.detail = null;
    model.loadError = "";
    model.search = "";
    render();
    setBusy(true);
    message("Opening " + titleOf(id) + "…");
    try {
      const value = await call("open_domain", { domain_id: id, ...navigation });
      if (ticket !== model.epoch) return;
      applyDetail(value);
      message();
      if (navigation) await displayDomainView(value);
      return ticket === model.epoch;
    } catch (err) {
      if (ticket === model.epoch) {
        model.loadError = err.message || String(err);
        renderInspector();
        notifyError(err);
        if (navigation) throw err;
      }
    } finally {
      if (ticket === model.epoch) setBusy(false);
    }
  }
  async function presentOntologyArchive(initial,input) {
    const d=current()?.domain;
    if (!d || input?.domain_id!==d.id || !input.topic_id || !Number.isSafeInteger(input.expected_revision) ||
        !["workspace","google"].includes(input.source || "workspace"))
      return message("Reopen the ontology export with its domain, topic and revision.",true);
    const revision=input.expected_revision, google=input.source==="google", docs=input.include_documents===true;
    const topic=current().ontology_topics?.find(t=>t.topic_id===input.topic_id);
    const active=()=>current()?.domain.id===d.id && current().domain.revision===d.revision;
    const matches=file=>file.domain_id===d.id && file.topic_id===input.topic_id && file.revision===revision &&
      Boolean(file.includes_documents)===docs && file.content_type==="application/zip" &&
      file.filename===d.id+"-"+input.topic_id+"-r"+revision+(docs?"-ontologies-with-documents.zip":"-ontologies.zip") &&
      Number.isSafeInteger(file.analysis_revision) && file.analysis_revision>0 &&
      (google ? file.source==="google" && snapshotRevision(d)===revision && matchesReceipt(d,file.google_snapshot) :
        d.revision===revision && topic?.analysis_revision===file.analysis_revision && file.source!=="google" && !file.google_snapshot);
    try {
      if (!matches(initial)) throw Error("The archive differs from the selected domain, topic or revision.");
      const file=initial.content_base64?initial:await call("export_domain_ontology",{domain_id:d.id,topic_id:input.topic_id,
        expected_revision:revision,source:google?"google":"workspace",include_documents:docs});
      if (!active()) return;
      if (!matches(file) || !Number.isSafeInteger(file.size_bytes) || file.size_bytes<1 ||
          file.content_base64?.length!==4*Math.ceil(file.size_bytes/3)) throw Error("The expected ontology archive did not arrive.");
      const origin=google?"Google Knowledge Catalog":"Editorial workspace";
      showDownload(docs?"Ontology archive with source documents":"Ontology archive",scopeOf({...d,revision}),file,"application/zip",
        [el("p","details",origin+" · "+input.topic_id+" · analysis revision "+file.analysis_revision)],active);
    } catch(error){if (active()) notifyError(error);}
  }
  function portableExport(expected, file) {
    const pin=expected?.portable_scope, receipt=expected?.receipt, proof=file?.google_snapshot;
    const digest=value=>typeof value==="string" && /^[a-f0-9]{64}$/.test(value);
    if (!expected || !pin || !receipt || !proof)
      throw Error("The host must provide the original export arguments and receipt to verify this portable file.");
    const id=expected.domain_id, revision=expected.expected_revision, native=receipt.scope_mode!=="entry_group";
    const uid=native?receipt.uid:receipt.entry_group_uid;
    if (expected.source!=="google" || file.source!=="google" || proof.origin!=="verified_bigquery_table" ||
        proof.receipt_source!=="caller_supplied" || !/^[a-z][a-z0-9-]{0,62}$/.test(id) ||
        !Number.isSafeInteger(revision) || revision<1 || proof.domain_id!==id || file.domain_id!==id || receipt.domain_id!==id ||
        file.revision!==revision || receipt.revision!==revision || proof.revision!==revision || proof.project!==pin.project ||
        proof.location!==pin.location || receipt.confirmation!==pin.confirmation || !digest(pin.confirmation) ||
        proof.confirmation!==pin.confirmation || typeof uid!=="string" || !uid || proof.scope_uid!==uid || pin.scope_uid!==uid ||
        proof.scope_mode!==(native?"data_domain":"entry_group") || proof.table!=="editorial_content_v1" ||
        !(native ? ["binding","uid","assignment"] : ["entry_group","entry_group_uid"])
          .every(key=>typeof receipt[key]==="string" && receipt[key] && proof[key]===receipt[key]) ||
        !digest(proof.row_sha256) || proof.row_sha256!==receipt.row_sha256?.editorial_content_v1 ||
        !digest(file.artifact_sha256) || !Number.isSafeInteger(file.size_bytes) || file.size_bytes<1 ||
        proof.dataset!==receipt.resource || typeof proof.dataset!=="string" ||
        !proof.dataset.startsWith("//bigquery.googleapis.com/projects/"+pin.project+"/datasets/kc_"+id.replaceAll("-","_")+"_r"+revision+"_") ||
        proof.confirmation_evidence!==(receipt.completion_protocol ? "google_completion_marker":"legacy_receipt_only"))
      throw Error("This file does not match the requested Google domain, revision and publication receipt.");
    const base={domain_id:id,expected_revision:revision,source:"google",receipt,portable_scope:pin};
    if (expected.topic_id) {
      const docs=expected.include_documents===true, topic=expected.topic_id;
      if (!/^[a-z][a-z0-9-]{0,62}$/.test(topic) || file.topic_id!==topic || file.content_type!=="application/zip" ||
          Boolean(file.includes_documents)!==docs || !Number.isSafeInteger(file.analysis_revision) || file.analysis_revision<1 ||
          file.filename!==id+"-"+topic+"-r"+revision+(docs?"-ontologies-with-documents.zip":"-ontologies.zip"))
        throw Error("The ontology export differs from the requested topic or document selection.");
      return {tool:"export_domain_ontology",args:{...base,topic_id:topic,include_documents:docs},title:"Ontology archive",
        description:"Topic · "+topic+" · analysis revision "+file.analysis_revision+(docs?" · Includes source documents":"")};
    }
    const format=expected.format || "pdf", approval=expected.approval_filter || "approved", glossary=format==="glossary_zip";
    if (!["pdf","pdf_with_specimens","glossary_zip"].includes(format) || !Object.hasOwn(editionInfo,approval) ||
        (!glossary && (file.approval_filter || "approved")!==approval) ||
        file.content_type!==(glossary?"application/zip":"application/pdf") || file.filename!==id+"-r"+revision+reportSuffix(format,approval))
      throw Error("The exported file differs from the requested report edition.");
    return {tool:"export_domain_report",args:{...base,format,approval_filter:approval},
      title:glossary?"Domain glossary":format==="pdf_with_specimens"?"Specimen review":"Domain report",
      description:glossary?"Glossary evidence archive":editionInfo[approval].description};
  }
  async function displayPortable(initial,expected,ticket) {
    const active=()=>ticket===model.epoch;
    try {
      const meta=portableExport(expected,initial), proof=initial.google_snapshot;
      const scope=initial.domain_id+" · revision "+initial.revision+" · "+proof.project+" / "+proof.location;
      const notes=()=>[el("p","details",meta.description),el("p","details","Google BigQuery editorial ledger · "+proof.dataset+"/tables/"+proof.table)];
      async function download(file) {
        portableExport(expected,file);
        if (file.content_base64?.length!==4*Math.ceil(file.size_bytes/3) || !globalThis.crypto?.subtle)
          throw Error("The host could not verify the complete download bytes.");
        const bytes=Uint8Array.from(atob(file.content_base64),letter=>letter.charCodeAt(0));
        const sha=Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256",bytes)),n=>n.toString(16).padStart(2,"0")).join("");
        if (bytes.length!==file.size_bytes || sha!==file.artifact_sha256) throw Error("The file bytes do not match the export digest.");
        if (active()) showDownload(meta.title,scope,file,file.content_type,notes(),active);
      }
      if (initial.content_base64) await download(initial);
      else openDialog(meta.title,scope,[...notes(),el("p","details","The host supplied the receipt without the file bytes.")],
        "Prepare verified download",async()=>{if (active()) await download(await call(meta.tool,meta.args));});
    } catch(error){if (active()) { if(dlg.open) dlg.close(); notifyError(error); }}
  }
  async function refresh(initial,portableInput) {
    const ticket = ++model.epoch;
    if (initial?.google_snapshot?.receipt_source==="caller_supplied" || portableInput?.portable_scope) {
      setBusy(false);
      await displayPortable(initial,portableInput,ticket);
      return;
    }
    const pair = initial?.difference && initial?.domains?.length === 2 ? initial.domains : null;
    const glossaryFile = initial?.content_type === "application/zip" && initial.domain_id &&
      initial.filename === initial.domain_id + "-r" + initial.revision + "-glossary.zip";
    const specimenFile = initial?.content_type === "application/pdf" && initial.domain_id &&
      (initial.filename === initial.domain_id + "-r" + initial.revision +
        reportSuffix("pdf_with_specimens", initial.approval_filter || "approved") || oldCombinedFilename(initial,"pdf_with_specimens"));
    const ontologyFile=initial?.content_type==="application/zip" && initial.topic_id && initial.domain_id;
    const report = (initial?.content_type === "application/pdf" || glossaryFile || ontologyFile) && initial.domain_id ? initial : null;
    const initialDetail =
      initial?.domain && Array.isArray(initial?.items) ? initial : null;
    setBusy(true);
    try {
      if (initial) {
        const scoped = !pair && typeof initial.project === "string" && Array.isArray(initial.domains);
        setDirectoryScope(scoped ? initial.project : null, scoped ? initial.location || null : null);
      }
      const listing = Array.isArray(initial?.domains) && !pair
        ? initial
        : await listWorkspaceDomains();
      if (ticket !== model.epoch) return;
      if (!Array.isArray(listing?.domains))
        throw Error("The catalog returned an invalid domain list.");
      if (listing.domains.some(d => !matchesDirectory(d, model.directoryProject, model.directoryLocation)))
        throw Error("The directory returned domains outside the selected project or location.");
      model.domains = listing.domains;
      model.catalog =
        listing.catalog?.title ||
        listing.catalog_id ||
        "Knowledge Catalog";
      const id =
        report?.domain_id || pair?.[0].id || initialDetail?.domain.id ||
        (model.domains.some((d) => d.id === model.selected) &&
          model.selected) ||
        model.domains[0]?.id;
      if (pair) {
        if (!pair.every(({ id }) => model.domains.some((d) => d.id === id)))
          throw Error("A domain in this comparison is no longer available. Refresh the catalog.");
        selectScope(id);
        model.peer = pair[1].id;
        model.pairOnly = true;
        model.mode = "map";
      }
      if (id && initialDetail &&
          initialDetail.domain.revision === model.domains.find((d) => d.id === id)?.revision) {
        selectScope(id);
        applyDetail(initialDetail);
        message();
        await displayDomainView(initialDetail);
      } else if (id) {
        const opened = await selectDomain(id);
        if (!opened) return false;
        if (initialDetail?.workspace_view) displaySection(initialDetail.workspace_view);
        if (opened && ontologyFile) await presentOntologyArchive(report,portableInput);
        else if (opened && report) await exportDomainReport(report, glossaryFile ? "glossary_zip" : specimenFile ? "pdf_with_specimens" : "pdf");
      }
      else {
        model.selected = null;
        model.detail = null;
        queueContext(null);
        render();
        message();
      }
      if (listing.directory_view === "list") showGraphMode("list");
      if (listing.directory_view === "projects") chooseDirectoryProject();
      return true;
    } catch (err) {
      if (ticket === model.epoch) notifyError(err);
    } finally {
      if (ticket === model.epoch) setBusy(false);
    }
  }
  // Roots belong to the catalog. A second edge style carries explicit parent_id links.
  function hierarchyLayout(page, compact) {
    const byId = new Map(page.map((d) => [d.id, d]));
    const roots = page.filter((d) => !byId.has(d.parent_id));
    if (roots.length === page.length) return null;
    const positions = new Map();
    let leaves = 0, rows = 0, levels = 0;
    function place(domain, level) {
      const pos = { level, row: rows++ };
      positions.set(domain.id, pos);
      levels = Math.max(levels, level);
      const children = page.filter((d) => d.parent_id === domain.id);
      for (const child of children) place(child, level + 1);
      pos.lane = children.length
        ? (positions.get(children[0].id).lane + positions.get(children.at(-1).id).lane) / 2
        : leaves++;
    }
    roots.forEach((d) => place(d, 1));
    if (positions.size !== page.length) return null;
    const width = compact ? 310 : Math.max(680, levels * 205 + 165);
    const height = compact ? 86 + page.length * 84 : Math.max(253, leaves * 84);
    const hub = compact ? [39, 38] : [66, height / 2];
    const places = page.map((d) => {
      const p = positions.get(d.id);
      return compact
        ? [128 + 20 * (p.level - 1), 116 + p.row * 84]
        : [hub[0] + (width - hub[0] - 102) * p.level / levels,
           (p.lane + 0.5) * height / leaves];
    });
    const edges = page.map((d, index) => {
      const parentIndex = page.findIndex((p) => p.id === d.parent_id);
      const parent = page[parentIndex];
      const [px, py] = parent ? places[parentIndex] : hub;
      const [x, y] = places[index];
      let path;
      if (compact) {
        path = `M${parent ? px - 58 : px} ${py + (parent ? 30 : 32)} V${y} H${x - 73}`;
      } else {
        const start = px + (parent ? 86 : 40);
        const end = x - 89;
        const middle = (start + end) / 2;
        path = `M${start} ${py} C${middle} ${py} ${middle} ${y} ${end} ${y}`;
      }
      return { path, parent, child: d };
    });
    return { width, height, hub, places, edges };
  }
  function listWorkspaceDomains() {
    const scope = model.directoryProject ? {project: model.directoryProject} : {};
    if (model.directoryLocation) scope.location = model.directoryLocation;
    return call("list_domains", scope).then(result => {
      if ((scope.project && result?.project !== scope.project) ||
          (scope.location && result?.location !== scope.location) ||
          result?.domains?.some(d => !matchesDirectory(d, scope.project, scope.location)))
        throw Error("The catalog did not return the selected project and location. Refresh the catalog.");
      return result;
    });
  }
  function matchesDirectory(domain, project, location) {
    return (!project || domain?.project === project) && (!location || domain?.location === location);
  }
  function setDirectoryScope(project, location) {
    if (model.directoryProject === project && model.directoryLocation === location) return;
    if (dlg.open) dlg.close();
    model.directoryProject = project;
    model.directoryLocation = location;
    model.domains = [];
    model.detail = null;
    model.peer = null;
    model.pairOnly = false;
    model.page = 0;
    model.mode = "map";
    model.loadError = "";
    selectScope(null);
    render();
  }
  function switchProject(project, location) {
    if ((project && !/^(?:[a-z][a-z0-9-]{4,28}[a-z0-9]|[0-9]{6,30})$/.test(project)) ||
        (location && (!project || !/^[a-z][a-z0-9-]{0,62}$/.test(location)))) {
      message("Enter a valid Google Cloud project and location.", true);
      return;
    }
    if (dlg.open) dlg.close();
    setDirectoryScope(project, location);
    return refresh();
  }
  function projectDiscovery(update) {
    const controls = el("div", "domain-links"), status = el("span", "details");
    status.setAttribute("role", "status");
    const more = button("Refresh projects", () => load());
    controls.append(more, status);
    const projects = new Map();
    let token = "", busy = false;
    async function load() {
      if (busy) return;
      busy = more.disabled = true;
      status.textContent = "Finding available projects…";
      try {
        const result = await call("list_catalog_projects", {discover:true, ...(token && {page_token:token})});
        if (!controls.isConnected || !dlg.open) return;
        if (!Array.isArray(result.projects)) throw Error("Invalid project list.");
        if (!token) projects.clear();
        for (const row of result.projects) {
          if (row.source !== "configured" || !projects.has(row.project_id)) projects.set(row.project_id, row);
        }
        token = result.next_page_token || "";
        update([...projects.values()], result);
        status.textContent = result.discovery_note || counted(projects.size, "project");
        more.textContent = token ? "Load more projects" : "Refresh projects";
      } catch {
        if (controls.isConnected && dlg.open) status.textContent = "Project list unavailable. Retry or enter a project ID.";
      } finally {
        busy = more.disabled = false;
      }
    }
    return {controls, load};
  }
  function projectLabel(row) {
    const name = row.display_name && row.display_name !== row.project_id
      ? row.display_name + " · " + row.project_id : row.project_id;
    return row.source === "configured" ? name + " · Configured" : name;
  }
  function directoryProjectFields() {
    const project = field("project", "Google Cloud project ID", {required:true, value:model.directoryProject});
    const input = project.querySelector("input");
    input.pattern = "([a-z][a-z0-9\\-]{4,28}[a-z0-9]|[0-9]{6,30})";
    const picker = field("_project_choice", "Available projects", {type:"select"});
    const select = picker.querySelector("select");
    const known = [...new Set(model.domains.map(d => d.project).filter(Boolean))];
    function options(rows) {
      const names = new Map(known.map(id => [id, id + " · Workspace"]));
      for (const row of rows) names.set(row.project_id, projectLabel(row));
      select.replaceChildren(new Option("Choose a project", ""), ...[...names].sort(([a],[b]) => a.localeCompare(b))
        .map(([id,name]) => new Option(name,id)));
      select.value = names.has(input.value) ? input.value : "";
    }
    options([]);
    select.addEventListener("change", () => {
      input.value = select.value;
      input.dispatchEvent(new Event("input", {bubbles:true}));
    });
    input.addEventListener("input", () => { select.value = input.value; });
    const {controls, load} = projectDiscovery(options);
    return {project, fields:[picker, project, controls], load};
  }
  function chooseDirectoryProject() {
    const projects = directoryProjectFields();
    const location = field("location", "Location (optional)", {value:model.directoryLocation});
    location.querySelector("input").pattern = "[a-z][a-z0-9\\-]{0,62}";
    openDialog("Select project", null, [...projects.fields, location,
      button("All projects", () => switchProject(null, null))], "Open map",
      fields => switchProject(fields.project, fields.location || null));
    void projects.load();
  }
  function openPublishedDirectory() {
    const projects = directoryProjectFields();
    const region = field("location", "Location", {required: true, hint: "us-central1", value:model.directoryLocation});
    const p = projects.project.querySelector("input"), l = region.querySelector("input");
    l.pattern = "[a-z][a-z0-9\\-]{0,62}";
    const text = field("_prompt", "Request to paste in chat", {type: "textarea", readOnly: true});
    const prompt = text.querySelector("textarea");
    prompt.rows = 5;
    function update() {
      prompt.value = p.validity.valid && l.validity.valid
        ? "Use Knowledge Catalog Reader to show the interactive domain map. Call find_catalog_domains with " +
          JSON.stringify({connection: "google", project: p.value, location: l.value}) + "."
        : "";
    }
    p.addEventListener("input", update);
    l.addEventListener("input", update);
    const status = el("p", "details");
    status.setAttribute("role", "status");
    openDialog("Open published domains", "Knowledge Catalog Reader", [
      el("p", "details", "Enable Knowledge Catalog Reader in this chat with Google Cloud access to the selected project."),
      ...projects.fields, region, text, status,
    ], "Ask in chat", async () => {
      update();
      try {
        await host.askChat(prompt.value);
        if (status.isConnected && dlg.open) {
          dlg.close();
          message("Requested the published domain map in this conversation.");
        }
      } catch {
        if (!status.isConnected) return;
        status.textContent = "This host could not send the request. Copy the text above into your chat.";
        prompt.focus();
        prompt.select();
      }
    });
    update();
    void projects.load();
  }
  function renderMap() {
    const target = $("graph");
    const focused = target.contains(document.activeElement)
      ? document.activeElement.dataset.domainId
      : null;
    function restoreFocus() {
      if (focused)
        target
          .querySelector('[data-domain-id="' + CSS.escape(focused) + '"]')
          ?.focus({ preventScroll: true });
    }
    target.replaceChildren();
    const compact = model.width > 0 && model.width < 470;
    const listing = model.mode === "list";
    const evidence = model.mode === "evidence";
    target.dataset.mode = model.mode;
    $("membership-legend").hidden = listing || evidence || !model.domains.length;
    $("hierarchy-legend").hidden = true;
    $("show-map").setAttribute("aria-pressed", String(!listing && !evidence));
    $("show-evidence").setAttribute("aria-pressed", String(evidence));
    $("show-map").title = "View map";
    $("show-list").setAttribute("aria-pressed", String(listing));
    $("domain-count").textContent = fmt.format(model.domains.length);
    $("domain-count").hidden = evidence;
    document.querySelector(".main-pane h2").textContent = listing
      ? "Domain directory" : evidence ? "Evidence graph" : "Domain map";
    $("graph-hint").textContent = evidence
      ? "Explore documents and their concepts, or select a hierarchy. Open a concept to read its evidence."
      : listing ? "Select a domain to see its inventory."
      : "Select a node to see that domain’s sources and concepts.";
    const scopeLabel = [model.directoryProject, model.directoryLocation].filter(Boolean).join(" / ");
    if (scopeLabel) $("graph-hint").textContent = scopeLabel + " · " + $("graph-hint").textContent;
    const note = $("map-note");
    note.replaceChildren();
    if (!model.domains.length) {
      $("graph-hint").textContent = model.directoryProject
        ? "This editorial workspace has no domains registered in " + scopeLabel + "."
        : "This editorial workspace has no registered domains.";
      const actions = el("div", "domain-links");
      actions.append(button("Open published domains", openPublishedDirectory, {icon: "cloud"}));
      target.append(el("p", "empty", "Inspect domains saved in Google Cloud with Knowledge Catalog Reader, or request a domain to start editing here."), actions);
      return;
    }
    if (evidence) {
      renderEvidence(target, note);
      return;
    }
    if (listing) {
      const list = el("div", "domain-list");
      for (const d of model.domains) {
        const b = button(d.title, () => selectDomain(d.id), {
          cls: "domain-option",
        });
        b.append(el("span", "mono", [d.id, homeLabel(d)].filter(Boolean).join(" · ")));
        b.dataset.domainId = d.id;
        b.setAttribute("aria-pressed", String(d.id === model.selected));
        list.append(b);
      }
      target.append(list);
      restoreFocus();
      return;
    }
    const peer = comparisonPeer();
    const showingPair = model.pairOnly && peer && model.selected;
    const directory = showingPair
      ? model.domains.filter((d) => d.id === model.selected || d.id === peer.id)
      : model.domains;
    if (showingPair && directory.length < model.domains.length)
      $("domain-count").textContent = fmt.format(directory.length) + " of " + fmt.format(model.domains.length);
    const pages = Math.ceil(directory.length / 4);
    model.page = Math.min(Math.max(0, model.page), pages - 1);
    const directoryPage = directory.slice(model.page * 4, model.page * 4 + 4);
    let page = [...directoryPage];
    const active = page.find((d) => d.id === model.selected);
    if (active && !showingPair) {
      const parent = model.domains.find((d) => d.id === active.parent_id);
      if (parent && !page.includes(parent)) page.push(parent);
      if (!page.some((d) => d.parent_id === active.id)) {
        const child = model.domains.find((d) => d.parent_id === active.id);
        if (child) page.push(child);
      }
    }
    const hierarchy = hierarchyLayout(page, compact);
    if (!hierarchy) page = directoryPage;
    const draw = svg("svg", {
      viewBox: hierarchy ? `0 0 ${hierarchy.width} ${hierarchy.height}` : compact ? "0 0 310 252" : "0 0 680 253",
      class: "network" + (hierarchy && compact ? " hierarchy-compact" : ""),
      role: "group",
      "aria-label": "Catalog domain map",
    });
    const widePositions = [
      [[495, 126]],
      [
        [145, 126],
        [535, 126],
      ],
      [
        [137, 66],
        [137, 190],
        [533, 126],
      ],
      [
        [137, 66],
        [535, 66],
        [137, 190],
        [535, 190],
      ],
    ];
    const narrowPositions = [
      [[155, 213]],
      [
        [155, 39],
        [155, 213],
      ],
      [
        [76, 39],
        [234, 39],
        [155, 213],
      ],
      [
        [76, 39],
        [234, 39],
        [76, 213],
        [234, 213],
      ],
    ];
    const places = hierarchy?.places || (compact ? narrowPositions : widePositions)[page.length - 1];
    const [hubX, hubY] = hierarchy?.hub || [
      compact ? 155 : page.length === 1 ? 232 : 340,
      compact && page.length === 1 ? 78 : 126,
    ];
    if (hierarchy) {
      $("hierarchy-legend").hidden = false;
      const defs = svg("defs");
      const arrow = svg("marker", { id: "subdomain-arrow", viewBox: "0 0 10 10",
        refX: 9, refY: 5, markerWidth: 5, markerHeight: 5, orient: "auto" });
      arrow.append(svg("path", { d: "M0 0 L10 5 L0 10 Z", class: "hierarchy-arrow" }));
      defs.append(arrow);
      draw.append(defs);
      for (const { path, parent, child } of hierarchy.edges) {
        const edge = svg("path", { d: path, class: parent ? "hierarchy-edge" : "edge" });
        if (parent) {
          const description = parent.title + " contains the subdomain " + child.title;
          const title = svg("title");
          title.textContent = description;
          edge.append(title);
          edge.setAttribute("role", "img");
          edge.setAttribute("aria-label", description);
          edge.setAttribute("marker-end", "url(#subdomain-arrow)");
          edge.dataset.parentId = parent.id;
          edge.dataset.childId = child.id;
        }
        draw.append(edge);
      }
    } else places.forEach(([x, y], i) => {
      const dx = x < hubX ? -1 : 1,
        start = hubX + dx * 34,
        end = x - dx * 86;
      const path = compact
        ? "M" + hubX + " " + hubY + " L" + x + " " + y
        : "M" +
          start +
          " " +
          hubY +
          " C" +
          (start + 45 * dx) +
          " " +
          hubY +
          " " +
          (end - 40 * dx) +
          " " +
          y +
          " " +
          end +
          " " +
          y;
      draw.append(
        svg("path", {
          d: path,
          class: "edge" + (page[i].id === model.selected ? " selected" : ""),
        }),
      );
    });
    draw.append(
      svg("circle", { cx: hubX, cy: hubY, r: compact ? 32 : 40, class: "hub" }),
    );
    const mark = icon("catalog");
    ["x", "y", "width", "height"].forEach((k, i) =>
      mark.setAttribute(k, [hubX - 14, hubY - (compact ? 22 : 15), 28, 28][i]),
    );
    mark.setAttribute("class", "ico hub-icon");
    draw.append(mark);
    const label = svg("text", {
      x: hubX,
      y: hubY + (compact ? 15 : 62),
      class: "hub-label",
    });
    label.textContent = "Catalog";
    if (compact) label.style.fontSize = "12px";
    draw.append(label);
    page.forEach((d, i) => {
      const [x, y] = places[i],
        selected = d.id === model.selected;
      const g = svg("g", {
        class: "node" + (selected ? " chosen" : d.id === peer?.id ? " peer" : ""),
        transform: "translate(" + x + " " + y + ")",
        role: "button",
        tabindex: "0",
        "aria-label": "Open domain " + (model.domains.some(other => other.id !== d.id && other.title === d.title) ? domainChoiceLabel(d) : d.title),
        "aria-pressed": selected,
        "data-domain-id": d.id,
      });
      const w = compact ? 140 : 172;
      const t = svg("title");
      t.textContent = [d.title, d.id, homeLabel(d)].filter(Boolean).join(" · ");
      if (d.project) g.setAttribute("aria-description", homeLabel(d));
      g.append(
        t,
        svg("rect", { x: -w / 2, y: -30, width: w, height: 60, rx: 12 }),
      );
      const tx = svg("text", { x: 0, "text-anchor": "middle" });
      const limit = compact ? 16 : 18;
      const words = d.title.split(/\s+/);
      let line = words.shift() || "";
      while (words.length && line.length + 1 + words[0].length <= limit)
        line += " " + words.shift();
      const lines = [line, words.join(" ")].filter(Boolean);
      lines.forEach((value, index) => {
        const part = svg("tspan", { x: 0, y: lines.length === 1 ? -3 : -10 + index * 16 });
        part.textContent = value.length > limit ? value.slice(0, limit - 1) + "…" : value;
        tx.append(part);
      });
      if (compact) tx.style.fontSize = "14px";
      g.append(tx);
      const sub = svg("text", {
        x: 0,
        y: lines.length === 1 ? 16 : 22,
        "text-anchor": "middle",
        class: "sub",
      });
      const ambiguous = model.domains.some(other => other.id !== d.id && other.title === d.title);
      sub.textContent = ambiguous ? d.id : statusNames[d.status] || d.status;
      if (ambiguous && d.id.length > limit) {
        // Preserve both ends of the identifier where two long domain IDs share a prefix.
        sub.textContent = d.id.slice(0, Math.floor(limit / 2)) + "…" + d.id.slice(-Math.ceil(limit / 2));
      }
      g.append(sub);
      g.addEventListener("click", () => selectDomain(d.id));
      g.addEventListener("keydown", (e) => {
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          selectDomain(d.id);
        }
      });
      draw.append(g);
    });
    target.append(draw);
    // Keep the two label lines inside the hit target for wider glyphs and host fonts.
    for (const node of draw.querySelectorAll(".node")) {
      const max = Number(node.querySelector("rect").getAttribute("width")) - 12;
      for (const line of node.querySelectorAll("tspan")) {
        if (line.getComputedTextLength() > max) {
          line.setAttribute("textLength", max);
          line.setAttribute("lengthAdjust", "spacingAndGlyphs");
        }
      }
    }
    restoreFocus();
    if (pages > 1) {
      note.className = "inline";
      const back = button("Previous", () => {
        model.page--;
        renderMap();
      });
      back.disabled = model.page === 0;
      const next = button("Next", () => {
        model.page++;
        renderMap();
      });
      next.disabled = model.page === pages - 1;
      note.append(
        back,
        el("span", "mono", model.page + 1 + " / " + pages),
        next,
      );
    }
  }
  function sameStorage(previous, incoming) {
    if (!previous || previous.project !== incoming.project || previous.location !== incoming.location) return false;
    const a = previous.storage, b = incoming.storage;
    // Older directory responses omit storage metadata even when open_domain includes a receipt.
    if (!b) return true;
    return a?.state === b.state && a?.google_revision === b.google_revision && a?.resource === b.resource &&
      a?.verification?.arguments?.expected_confirmation === b.verification?.arguments?.expected_confirmation &&
      JSON.stringify(a?.publication_recovery) === JSON.stringify(b.publication_recovery);
  }
  function snapshotRevision(domain) {
    const storage = domain.storage;
    if (storage && (storage.workspace_revision !== domain.revision ||
        storage.project !== domain.project || storage.location !== domain.location ||
        !["at_google_revision", "local_ahead"].includes(storage.state))) return null;
    const revision = storage ? storage.google_revision : domain.google_snapshot_revision;
    return Number.isSafeInteger(revision) && revision > 0 && revision <= domain.revision ? revision : null;
  }
  function receiptVerification(d) {
    const revision = snapshotRevision(d), verify = d.storage?.verification, args = verify?.arguments;
    if (!revision || verify?.tool !== "read_google_domain_content" || args?.domain_id !== d.id ||
        args.expected_revision !== revision || !/^[a-f0-9]{64}$/.test(args.expected_confirmation) ||
        !/^[a-f0-9]{64}$/.test(d.storage.editorial_row_sha256) || !d.storage.resource) return null;
    return args;
  }
  function matchesReceipt(d, data) {
    return !!receiptVerification(d) && data?.origin === "verified_bigquery_table" && data.domain_id === d.id &&
      data.revision === d.storage.google_revision && data.project === d.project && data.location === d.location &&
      data.dataset === d.storage.resource && data.table === "editorial_content_v1" && data.row_sha256 === d.storage.editorial_row_sha256;
  }
  function readerTargetMatches(d, target) {
    const args = target?.arguments;
    if (!args || args.project !== (d.project || undefined)) return false;
    if (target.kind === "native_domain") {
      return !!d.google_uid && target.match?.uid === d.google_uid && target.match.binding === d.binding &&
        args.origin === "google" && d.binding.startsWith("projects/" + d.project + "/locations/" + d.location + "/dataDomains/") &&
        args.reference === "kc-domain://" + d.binding;
    }
    if (args.status !== "approved" || args.kind !== "source") return false;
    if (target.kind === "workspace") return target.requires === "same_editorial_workspace" && args.origin === "workspace" &&
      args.revision === d.revision && args.reference === "kc-domain://catalog/" + d.id;
    const proof = receiptVerification(d);
    return target.kind === "publication" && !!proof && args.origin === "google" && args.revision === proof.expected_revision &&
      args.reference === "kc-domain://projects/" + d.project + "/locations/" + d.location + "/domains/" + d.id &&
      target.match?.dataset === d.storage.resource && target.match.writer_confirmation === proof.expected_confirmation;
  }
  async function openReaderReferences(d) {
    const body = el("div","reader-reference"), feedback = el("p","details","Loading references…");
    feedback.setAttribute("role","status");
    openDialog("Use in Knowledge Catalog Reader",scopeOf(d),[body,feedback],null,null);
    dialogOwner = d;
    const active = () => dlg.open && body.isConnected && current()?.domain.id === d.id &&
      current().domain.revision === d.revision && current().domain.project === d.project && current().domain.location === d.location;
    try {
      const response = await call("get_domain_reader_references",{domain_id:d.id,expected_revision:d.revision});
      if (!active()) return;
      if (response.domain_id !== d.id || response.workspace_revision !== d.revision || response.project !== d.project ||
          response.location !== d.location || response.server !== "knowledge-catalog-reader" || response.tool !== "get_domain_consumption" ||
          !Array.isArray(response.targets) || !response.targets.length ||
          new Set(response.targets.map(t=>t.kind)).size !== response.targets.length ||
          !response.targets.every(target=>readerTargetMatches(current().domain,target)))
        throw Error("The returned references do not match the selected domain and its recorded identities.");
      const options=response.targets, labels={publication:"Google publication",native_domain:"Native Google data domain",workspace:"Editorial workspace"};
      const source=field("reference-source","Read from",{type:"select",value:options[0].kind,
        choices:options.map(t=>[t.kind, labels[t.kind]+(t.arguments.revision ? " · revision "+t.arguments.revision : "")])});
      const approval=field("reference-approval","Approval",{type:"select",value:"approved",
        choices:[["approved","Approved only"],["pending","Pending only"],["all","Approved and pending"]]});
      source.querySelector("select").setAttribute("aria-label","Read from");
      approval.querySelector("select").setAttribute("aria-label","Approval");
      const reference=field("reference-uri","Domain reference",{type:"textarea",readOnly:true}), uri=reference.querySelector("textarea");
      uri.rows=4;uri.spellcheck=false;
      const info=el("p","details"), cmds=el("details"), name=el("summary","","Reader tool call"), code=el("textarea","mono");
      code.readOnly=true;code.spellcheck=false;code.rows=6;code.setAttribute("aria-label","Reader tool call JSON");
      const hint=el("p","details"), actions=el("div","actions"), copyCall=button("Copy tool call",()=>copy(code,true));
      cmds.append(name,code,copyCall);
      actions.append(button("Copy reference",()=>copy(uri,false)));
      body.append(source,approval,reference,info,actions,cmds,hint);
      function selected(){return options.find(t=>t.kind===source.querySelector("select").value);}
      function envelope(target) {
        const a=target.arguments, args={reference:a.reference,origin:a.origin};
        if (a.project) args.project=a.project;
        if (target.kind!=="native_domain") Object.assign(args,{revision:a.revision,status:approval.querySelector("select").value,kind:"source"});
        return {name:response.tool,arguments:args};
      }
      function stillValid(){
        if (active() && readerTargetMatches(current().domain,selected())) return true;
        feedback.textContent="The selected domain has changed. Reopen its Reader references."; return false;
      }
      async function copy(control,tool) {
        if (!stillValid()) return;
        try {
          await navigator.clipboard.writeText(control.value);
          if (active()) feedback.textContent=tool?"Reader tool call copied.":"Domain reference copied.";
        } catch {
          if (!active()) return;
          control.focus(); control.select();
          feedback.textContent=(tool?"Tool call":"Domain reference")+" selected. Use your device’s Copy command.";
        }
      }
      function renderChoice() {
        const target=selected();
        uri.value=target.arguments.reference;
        approval.hidden=target.kind==="native_domain";
        feedback.textContent="";
        info.textContent=target.kind==="workspace" ? "Requires a Reader connected to this same editorial workspace." :
          target.kind==="native_domain" ? "Reads the Google data domain and its bindings. Registered UID · "+target.match.uid :
          "Reads the saved Google revision. Registered dataset · "+target.match.dataset;
        hint.hidden=target.kind==="native_domain";
        hint.textContent=hint.hidden ? "" : "The URI identifies the domain. Open Reader tool call to copy revision "+target.arguments.revision+" and the selected approval filter.";
        code.value=JSON.stringify(envelope(target),null,2);
      }
      if (host.canAskChat?.()) actions.append(button("Ask in chat",async () => {
        if (!stillValid()) return;
        const target=selected(), request=envelope(target);
        let prompt="Use the Knowledge Catalog Reader tool "+JSON.stringify(request)+". ";
        if (target.kind==="publication") prompt+="Use the publication whose dataset is "+JSON.stringify(target.match.dataset)+
          ". If the Reader returns multiple candidates, match this exact dataset, project, location and revision. "+
          "If a candidate exposes its writer confirmation, verify it against "+JSON.stringify(target.match.writer_confirmation)+
          ". Continue only with a unique matching candidate, using the fingerprint supplied by the Reader for subsequent pages. ";
        if (target.kind==="native_domain") prompt+="Check that the returned binding and UID match "+JSON.stringify(target.match)+" before using the bindings. ";
        if (target.kind==="workspace") prompt+="Use the same editorial workspace. If the Reader has no workspace connection, report that. ";
        prompt+=target.kind==="native_domain" ? "Show where its registered data can be consumed." :
          "Show the source locations returned for this approval filter.";
        try { await host.askChat(prompt); if (active()) feedback.textContent="Requested in this conversation."; }
        catch(error){ if (active()) feedback.textContent=error.message || String(error); }
      }));
      source.addEventListener("change",()=>{approval.querySelector("select").value="approved";renderChoice();});
      approval.addEventListener("change",renderChoice); renderChoice();
    } catch(error){ if (active()) feedback.textContent=error.message || String(error); }
  }
  function recoveryArgs(d, candidate) {
    const args = candidate?.action?.arguments;
    const prefix = "//bigquery.googleapis.com/projects/" + d.project + "/datasets/";
    if (candidate?.action?.tool !== "recover_google_publication" || !args ||
        candidate.domain_id !== d.id || candidate.project !== d.project || candidate.location !== d.location ||
        args.domain_id !== d.id || args.project !== d.project || args.location !== d.location ||
        !Number.isSafeInteger(candidate.revision) || candidate.revision < 1 || args.expected_revision !== candidate.revision ||
        !["entry_group","data_domain"].includes(candidate.scope_mode) || typeof candidate.resource !== "string" ||
        !candidate.resource.startsWith(prefix) || !/^[A-Za-z0-9_]+$/.test(candidate.resource.slice(prefix.length)) ||
        typeof candidate.scope_uid !== "string" || !candidate.scope_uid.trim() || candidate.scope_uid.length > 256 ||
        args.expected_scope_uid !== candidate.scope_uid ||
        !/^[a-f0-9]{64}$/.test(candidate.confirmation) || args.expected_confirmation !== candidate.confirmation) return null;
    return {domain_id:d.id, project:d.project, location:d.location, expected_revision:candidate.revision,
      expected_scope_uid:candidate.scope_uid, expected_confirmation:candidate.confirmation};
  }
  function openPublicationRecovery(d, first) {
    const rows = el("div","fields"), feedback = el("p","details"), nav = el("div","actions");
    feedback.setAttribute("role","status");
    openDialog("Interrupted publications", scopeOf(d) + " · " + homeLabel(d), [
      el("p","details","Check the final marker in Google to recover a missing workspace receipt."), rows, feedback, nav,
    ], null, null);
    dialogOwner = d;
    const active = () => rows.isConnected && dlg.open && current()?.domain.id === d.id &&
      current().domain.project === d.project && current().domain.location === d.location;
    function show(page) {
      if (!active()) return;
      rows.replaceChildren(); nav.replaceChildren(); feedback.textContent = "";
      for (const candidate of page.candidates || []) {
        const args = recoveryArgs(d, candidate);
        if (!args) { feedback.textContent = "An attempt could not be matched to this domain and hosting project."; continue; }
        const row = el("article","review-entry");
        const title = "Revision " + candidate.revision + " · " + (candidate.scope_mode === "entry_group" ? "Google entry group" : "Google data domain");
        row.append(el("h3","",title), el("p","details",candidate.resource));
        const check = button("Check final marker", async () => {
          const responseOrigins = {recovered:"verified_google_completion_marker", already_recorded:"registered_publication_receipt",
            incomplete:"google_marker_not_found"};
          check.disabled = true;
          feedback.textContent = "Checking the final marker for revision " + candidate.revision + "…";
          try {
            const result = await call("recover_google_publication",args);
            if (!active() || !row.isConnected) return;
            if (!Object.hasOwn(responseOrigins,result?.state) || responseOrigins[result.state] !== result.origin ||
                result.domain_id !== d.id || result.project !== d.project || result.location !== d.location ||
                result.revision !== candidate.revision || result.resource !== candidate.resource ||
                result.scope_uid !== candidate.scope_uid || result.scope_mode !== candidate.scope_mode || result.confirmation !== candidate.confirmation)
              throw Error("The response does not match this publication attempt.");
            const revision = "Revision " + candidate.revision;
            if (result.state === "incomplete") {
              feedback.textContent = revision + " has no final marker in Google. The receipt is still pending.";
              return;
            }
            const updated = validDetail(await call("open_domain",{domain_id:d.id}),d.id);
            if (!active() || !row.isConnected) return;
            if (updated.domain.project !== d.project || updated.domain.location !== d.location ||
                !(snapshotRevision(updated.domain) >= candidate.revision))
              throw Error("The reopened workspace does not confirm the Google receipt for this hosting project.");
            dlg.close(); applyDetail(updated,true);
            message(revision + (result.state === "recovered" ? " · Recovered the workspace receipt from Google." :
              " · The workspace receipt was already recorded."));
          } catch (error) {
            if (active() && row.isConnected) feedback.textContent = "Could not check the publication. " + (error.message || String(error));
          } finally { check.disabled = false; }
        },{icon:"cloud"});
        check.setAttribute("aria-label","Check final marker for " + title + " · " + candidate.resource);
        row.append(check); rows.append(row);
      }
      const cursor = page.next_page?.arguments;
      if (page.next_page?.tool !== "list_google_publication_recoveries" || cursor?.domain_id !== d.id ||
          cursor.project !== d.project || cursor.location !== d.location || !Number.isSafeInteger(cursor.limit) ||
          cursor.limit < 1 || cursor.limit > 100 || !Number.isSafeInteger(cursor.after_revision) || cursor.after_revision < 1 ||
          !page.candidates?.some(c=>c.revision === cursor.after_revision && c.confirmation === cursor.after_confirmation && recoveryArgs(d,c))) return;
      const next = button("More attempts", async () => {
        next.disabled = true;
        try {
          const more = await call("list_google_publication_recoveries", {domain_id:d.id,project:d.project,location:d.location,
            limit:cursor.limit,after_revision:cursor.after_revision,after_confirmation:cursor.after_confirmation});
          if (!active() || !next.isConnected) return;
          if (more.domain_id !== d.id || more.project !== d.project || more.location !== d.location || !Array.isArray(more.candidates))
            throw Error("The next page does not match this domain and hosting project.");
          show(more);
          rows.querySelector("button")?.focus();
        } catch (error) { if (active()) feedback.textContent = error.message || String(error); }
        finally { next.disabled = false; }
      });
      nav.append(next);
    }
    show(first);
  }
  function storagePanel(d) {
    const section = el("section", "storage-summary");
    section.setAttribute("aria-label", "Domain storage");
    section.append(el("h3", "", "Storage"));
    const revision = snapshotRevision(d);
    const changed = revision && revision < d.revision;
    let state = d.storage?.state === "workspace_only" ? "Workspace draft" : "Storage details unavailable";
    if (!d.project) state = "Hosting project unassigned";
    if (revision) state = changed ? "Local changes since the Google save" : "Workspace matches the Google save";
    if (d.storage?.state === "unresolved") state = "Google publication receipt needs review";
    const status = el("p", "storage-state", state);
    if (changed) status.classList.add("storage-ahead");
    section.append(status);
    const facts = el("dl", "storage-versions");
    facts.append(el("dt", "", "Workspace"), el("dd", "", "Revision " + d.revision),
      el("dt", "", "Last recorded Google save"), el("dd", "", revision ? "Revision " + revision :
        (d.storage?.state === "unresolved" ? "Unresolved" : d.storage?.state === "workspace_only" ? "No publication recorded" : "Unavailable")));
    section.append(facts);
    if (d.project) section.append(el("p", "details", "Hosting project · " + homeLabel(d)));
    const actions = el("div", "actions");
    section.append(actions);
    if (d.project) actions.append(button("Save to Google", () => saveDomainToGoogle(d), {icon:"cloud"}));
    else actions.append(button("Assign hosting project", () => assignHome(d), {icon:"cloud"}));
    const pending = d.storage?.publication_recovery;
    if (Number.isSafeInteger(pending?.unverified_count) && pending.unverified_count > 0) {
      section.append(el("p","details",counted(pending.unverified_count,"publication attempt") + " with incomplete identifying information."));
    }
    if (pending?.candidates?.some(candidate=>recoveryArgs(d,candidate))) {
      actions.append(button("Check interrupted publication",()=>openPublicationRecovery(d,pending)));
    }
    actions.append(button("Use in Reader",()=>openReaderReferences(d)));
    const args = receiptVerification(d);
    if (args) {
      const result = el("p", "details");
      result.setAttribute("role", "status");
      section.append(result);
      const check = button("Verify in Google", async () => {
        check.disabled = true;
        result.textContent = "Checking the saved revision in Google…";
        try {
          const data = await call("read_google_domain_content", {domain_id:d.id, expected_revision:revision,
            expected_confirmation:args.expected_confirmation, limit:1});
          if (!section.isConnected) return;
          if (!matchesReceipt(d, data) || !Number.isSafeInteger(data.total) || data.total < 0)
            throw Error("The Google response identifies a different snapshot from this publication receipt.");
          result.textContent = "Verified in Google · revision " + revision + " · " + counted(data.total, "editorial record") + ".";
        } catch (err) {
          if (section.isConnected) result.textContent = "Could not verify this Google save. " + (err.message || String(err));
        } finally {
          check.disabled = false;
        }
      }, {icon:"cloud"});
      actions.append(check);
    }
    return section;
  }
  function renderInspector() {
    const box = $("inspector"),
      detail = current();
    const caption = el("div", "small-title");
    caption.append(
      icon("scope"),
      document.createTextNode("Selected domain"),
    );
    box.replaceChildren(caption);
    if (!detail) {
      if (model.selected && model.loadError) {
        box.append(
          el("p", "details", model.loadError),
          button("Retry", () => selectDomain(model.selected)),
        );
        return;
      }
      box.append(
        el(
          "p",
          "details",
          model.selected
            ? "Loading domain…"
            : "Select or request a domain to see its status.",
        ),
      );
      return;
    }
    const d = detail.domain, group = el("div", "domain-heading");
    group.append(el("h2", "", d.title), el("span", "chip", statusNames[d.status] || d.status), el("span", "id", d.id));
    box.append(group);
    box.append(storagePanel(d));
    if (d.description) box.append(el("p", "details", d.description));
    const review = detail.content_review;
    if (review && review.domain_id === d.id && review.revision === d.revision) {
      const summary = el("section", "approval-summary");
      summary.setAttribute("aria-label", "Content approval");
      const heading = el("div", "approval-heading");
      heading.append(el("h3", "", "Content approval"),
        button("Review content", () => openContentReview(), {icon: "evaluation"}));
      summary.append(heading);
      for (const [kind, label, counts] of [
        ["definition", "Definitions", review.definitions], ["context", "Context", review.context],
      ]) {
        if (!counts) continue;
        const row = el("div", "approval-counts");
        const mixed = kind === "context" && counts.approved > 0 && counts.pending > 0;
        row.append(el("span", "", mixed ? "Context · Partially approved" : label));
        for (const status of ["approved", "pending"]) {
          const value = fmt.format(counts[status]) + " " + status;
          const choice = button(value, () => openContentReview(kind, status), {cls: "approval-count " + status});
          choice.setAttribute("aria-label", label + " · " + value);
          row.append(choice);
        }
        summary.append(row);
      }
      if (review.change_counts) {
        const row = el("div", "approval-counts");
        row.append(el("span", "", "Pending changes"));
        for (const change of Object.keys(changeLabels)) {
          const text = fmt.format(review.change_counts[change] || 0) + " " + change;
          const choice = button(text, () => openContentReview("all", "pending", 0, change), {cls:"approval-count"});
          choice.setAttribute("aria-label", "Pending changes · " + text);
          row.append(choice);
        }
        summary.append(row);
      }
      box.append(summary);
    }
    const links = el("div", "domain-links");
    if (d.parent_binding || d.parent_id) {
      const relation = el("div", "domain-parent");
      relation.append(el("span", "small-title", "Parent domain"));
      const parent =
        d.parent_id &&
        model.domains.find((summary) => summary.id === d.parent_id);
      if (parent)
        relation.append(
          button(parent.title, () => selectDomain(parent.id), {
            icon: "ontology",
          }),
        );
      else relation.append(el("p", "mono", d.parent_binding || d.parent_id));
      links.append(relation);
    }
    const children = model.domains.filter((summary) => summary.parent_id === d.id);
    if (children.length) {
      const relation = el("div", "domain-parent");
      relation.append(el("span", "small-title", "Subdomains"));
      for (const child of children)
        relation.append(button(child.title, () => selectDomain(child.id), { icon: "ontology" }));
      links.append(relation);
    }
    box.append(links);
    const appliedTopics = (detail.ontology_topics || []).filter(topic => topic.analysis_revision);
    if (!appliedTopics.length)
      box.append(button("Ontology graph", () => openOntologyGraph(), {icon:"ontology"}));
    for (const topic of appliedTopics) {
      const graphName = appliedTopics.length > 1 ? "Ontology graph · " + topic.title : "Ontology graph";
      box.append(button(graphName, () => openOntologyGraph(topic), {icon:"ontology"}));
      if (topic.schema_reviewed)
        box.append(button("Specimen evidence graph" + (appliedTopics.length > 1 ? " · " + topic.title : ""),
          () => openOntologyGraph(topic,null,null,"catalogued"), {icon:"ontology"}));
      box.append(button("Topic ontology · " + topic.title + " · r" + topic.analysis_revision,
        () => openOntologyAnalysis(topic.topic_id), {icon: "ontology"}));
    }
    const nav = el("div", "actions");
    nav.append(
      button("Explore", explore, { icon: "map" }),
      button("Source ontologies", () => openOntologyAnalysis(), { icon: "ontology" }),
      button("Governance", () => changeTab("governance"), {
        icon: "governance",
      }),
    );
    const taxonomy = detail.items.filter(item => item.kind === "taxonomy");
    if (taxonomy.some(item => item.assessment) ||
        (taxonomy.some(item => item.subtype === "Product profile") &&
         taxonomy.some(item => item.subtype === "Comparison dimension")))
      nav.prepend(button("Compare features", () => compareFeatures(), { icon: "taxonomy" }));
    box.append(nav);
    const exports = el("div", "actions report-actions");
    const googleRevision = snapshotRevision(d);
    const source = field("report-source", "Report source", {type:"select", value:reportSourceFor(d),
      choices:[["workspace", "Workspace · r" + detail.domain.revision],
               ["google", googleRevision ? "Google Knowledge Catalog · r" + googleRevision : "Google · no registered snapshot"]]});
    const select = source.querySelector("select");
    select.setAttribute("aria-label", "Report source");
    select.options[1].disabled = !googleRevision;
    select.addEventListener("change", () => { model.reportSource = select.value; });
    exports.append(source);
    if (review) exports.append(pdfContentsField("report-filter"));
    exports.append(button("Export PDF report", () => exportDomainReport(), { icon: "download" }));
    box.append(exports);
  }
  function pdfContentsField(key) {
    const wrap = field(key, "PDF contents", {type:"select", value:model.reportFilter,
      choices:[["approved", "Approved only"], ["pending_changes", "Pending changes only"], ["all", "Full domain including pending"]]});
    const select = wrap.querySelector("select");
    select.setAttribute("aria-label", "PDF contents");
    select.dataset.pdfContents = "";
    select.addEventListener("change", () => {
      model.reportFilter = select.value;
      for (const control of document.querySelectorAll("select[data-pdf-contents]")) control.value = model.reportFilter;
    });
    return wrap;
  }
  function compareFeatures(selectedFeature) {
    const detail = current();
    if (!detail) return;
    const taxonomy = new Map(detail.items.filter(i => i.kind === "taxonomy").map(i => [i.id, i]));
    const sources = new Map(detail.items.filter(i => i.kind === "source").map(i => [i.id, i]));
    const subjects = new Set(), features = new Set(), cells = new Map();
    for (const item of taxonomy.values()) {
      if (item.subtype === "Product profile") subjects.add(item.id);
      if (item.subtype === "Comparison dimension") features.add(item.id);
      if (!item.assessment) continue;
      subjects.add(item.assessment.subject_id);
      features.add(item.evidence.target_id);
      cells.set(item.assessment.subject_id + "/" + item.evidence.target_id, item);
    }
    const groupName = item => taxonomy.get(item.evidence?.target_id)?.title || "Features";
    const ordered = ids => Array.from(ids, id => taxonomy.get(id)).filter(Boolean)
      .sort((a, b) => a.title.localeCompare(b.title, "en"));
    const picker = el("select"), cards = el("div", "feature-cards"), label = el("label", "field", "Feature");
    const description = el("p", "details");
    picker.setAttribute("aria-label", "Feature");
    label.append(picker);
    const groups = new Map();
    for (const item of ordered(features).sort((a, b) => groupName(a).localeCompare(groupName(b), "en"))) {
      const name = groupName(item);
      if (!groups.has(name)) {
        const group = el("optgroup"); group.label = name; groups.set(name, group); picker.append(group);
      }
      const opt = el("option", "", item.title); opt.value = item.id; groups.get(name).append(opt);
    }
    if (selectedFeature && features.has(selectedFeature)) picker.value = selectedFeature;
    const labels = { documented: "Documented", conditional: "Conditional", unsupported: "Unsupported" };
    function renderRows() {
      cards.replaceChildren();
      const feature = taxonomy.get(picker.value);
      if (!feature) return;
      description.textContent = feature.description || "";
      for (const subject of ordered(subjects)) {
        const item = cells.get(subject.id + "/" + feature.id), card = el("section", "feature-card");
        const head = el("div", "feature-heading");
        head.append(el("strong", "", subject.title), el("span", "feature-state", item ? labels[item.assessment.state] : "Unverified"));
        card.append(head);
        if (item) {
          if (item.title && item.title.length <= 48 && item.title !== feature.title && item.title !== subject.title)
            card.append(el("strong", "feature-label", item.title));
          card.append(el("p", "details", item.description));
          const source = sources.get(item.evidence.source_id);
          if (source) card.append(button("View evidence", () => evidenceDialog(item, source, feature.id)));
        } else card.append(el("p", "details", "No cited finding for this feature."));
        cards.append(card);
      }
    }
    picker.addEventListener("change", renderRows);
    renderRows();
    openDialog("Compare features", scopeOf(detail.domain), [label, description, cards], null, null);
  }
  let activeGraph;
  function disposeGraph() {
    activeGraph?.dispose?.();
    activeGraph = null;
  }
  async function openOntologyGraph(topic, source, focusId, layer = "schema", previousSelection = null, returnTo = null, returnLink = null, observationPage = null) {
    const detail = current();
    if (!detail) return;
    const domain = detail.domain, revision = topic?.analysis_revision;
    const sourceItems = new Map(detail.items.filter(i => i.kind === "source" && i.domain_id===domain.id).map(i => [i.id,i]));
    const body = el("div","rdf-explorer");
    const subheading = source ? "Source · " + source.title : topic?.title || "Catalog ontology classes";
    const scope = "Domain " + domain.id + " · Revision " + domain.revision +
      (topic ? " · Topic " + topic.topic_id + (revision !== domain.revision ? " · Analysis r" + revision : "") : "");
    const reviewed = topic?.schema_reviewed && !source;
    const catalogued = layer === "catalogued" && !source;
    const viewTitle = source ? "Source ontology graph" : catalogued ? "Specimen evidence graph" :
      reviewed ? "Ontology schema" : "Ontology graph";
    openDialog(viewTitle, scope, [...(returnLink ? [button(returnLink.label,returnLink.run)] : []), body], null, null);
    const session = activeGraph = {domainId:domain.id, domainRevision:domain.revision, topicId:topic?.topic_id, layer};
    const live = () => activeGraph === session && body.isConnected && dlg.open &&
      current()?.domain.id === domain.id && current()?.domain.revision === domain.revision;
    const status = el("p","details","Loading ontology concepts and relationships…"); body.append(status);
    const askAbout = host.canAskChat?.() ? async selection => {
      if (!live()) return;
      const subject = selection.predicate
        ? JSON.stringify([selection.from_id, selection.predicate, selection.to_id])
        : JSON.stringify(selection.id);
      const subjectScope = " in domain " + domain.id + " at revision " + domain.revision +
        (topic ? ", topic " + topic.topic_id + " at analysis revision " + revision : ", in its catalog ontology classes") +
        (source ? ", source " + source.source_id + " with document hash " + source.sha256 : "") +
        (reviewed ? ", in the " + (catalogued ? "catalogued evidence graph" : "reusable ontology schema") : "");
      await host.askChat("Explain the ontology " + (selection.predicate ? "relationship " : "concept ") + subject +
        subjectScope + ". Cite the stored evidence, identify any gaps and suggest an improvement for review.");
    } : null;
    const canReadProof = row => !!(sourceItems.get(row.source_id)?.document && row.sha256);
    const readProof = (row, state) => {
      const doc = sourceItems.get(row.source_id);
      if (!live() || !doc || !row.sha256) return;
      const back = () => openOntologyGraph(topic,source,session.selected,layer,null,state,returnLink);
      if(row.read_domain_document) {
        void openCitedPassage(domain,doc,row,back,{assertion:state.assertion,scope,concept:!!source && !row.predicate});
      } else {
        readDocument(doc,row.sha256,0,back,"Back to graph",!!row.passage_status);
      }
    };
    async function read(args) {
      if (!live()) throw Error("The graph scope has changed.");
      const data = await call("read_domain_ontology", {domain_id:domain.id,topic_id:topic.topic_id,revision,limit:40,...args});
      if (data.domain_id !== domain.id || data.domain_revision !== domain.revision ||
          data.topic_id !== topic.topic_id || data.analysis_revision !== revision ||
          (source && (data.source?.source_id !== source.source_id || data.source.sha256 !== source.sha256)))
        throw Error("The graph revision changed. Reopen the selected domain to refresh its ontology.");
      return data;
    }
    async function pages(part) {
      let offset=0, total; const rows=[];
      let counts, hasDirectory;
      do {
        const data=await read({view:source ? "source" : catalogued ? "catalogued_graph" : "graph",part,offset,...(source && {source_id:source.source_id})});
        if (!live()) throw Error("The graph scope has changed.");
        const countKey = part === "omitted" ? "omitted_concepts" : part;
        if (part === "components" && data.part !== part) throw Error("The server returned a different graph directory.");
        if (!Array.isArray(data.rows) || !Number.isInteger(data.total) || data.offset!==offset ||
            (total!=null && total!==data.total) || (data.counts && data.counts[countKey]!==data.total))
          throw Error("The ontology page does not match this graph.");
        if (counts && data.counts && ["concepts","relations","omitted_concepts","total_concepts"].some(key=>counts[key]!==data.counts[key]))
          throw Error("The ontology inventory changed while loading its graph.");
        if (hasDirectory !== undefined && hasDirectory !== data.component_directory)
          throw Error("The ontology directory changed while loading its graph.");
        counts = data.counts; hasDirectory = data.component_directory;
        rows.push(...data.rows);total=data.total;offset=data.next_offset;
        if (offset!==null && (!Number.isInteger(offset) || offset!==rows.length || !data.rows.length || offset>=total))
          throw Error("The ontology page is incomplete.");
      } while(offset!==null);
      if(rows.length!==total) throw Error("The graph is missing ontology records.");
      return {rows, counts, hasDirectory};
    }
    try {
      let nodes,edges,loadEvidence,totalConcepts,components;
      let omittedNodes = [];
      if (topic) {
        const [concepts, relations] = await Promise.all([pages("concepts"),pages("relations")]);
        nodes = concepts.rows; edges = relations.rows;
        totalConcepts = concepts.counts?.total_concepts;
        if (concepts.hasDirectory && (nodes.length >= 4 || returnTo?.component)) {
          const directory = await pages("components");
          if (directory.counts?.concepts !== concepts.counts.concepts || directory.counts?.relations !== relations.counts.relations)
            throw Error("The connected groups do not match this graph revision.");
          if (directory.rows.some(group=>group.domain_id!==domain.id || group.domain_revision!==domain.revision ||
                group.topic_id!==topic.topic_id || group.analysis_revision!==revision ||
                group.layer!==(source ? "source" : catalogued ? "catalogued" : "schema") ||
                group.source_id!==source?.source_id || group.sha256!==source?.sha256))
            throw Error("The connected group belongs to a different graph or source version.");
          components = directory.rows;
        }
        if (!source && concepts.counts?.omitted_concepts) {
          omittedNodes = (await pages("omitted")).rows;
          if (omittedNodes.length !== concepts.counts.omitted_concepts)
            throw Error("The omitted concepts do not match this graph revision.");
        }
        const validWitness = w =>
          (w?.domain_id==null || w.domain_id===domain.id) && (w?.topic_id==null || w.topic_id===topic.topic_id) &&
          (w?.analysis_revision==null || w.analysis_revision===revision) &&
          !["foreign_domain","foreign_topic"].includes(w?.passage_status) &&
          (!w?.read_domain_document || (["current","historical_verified"].includes(w.passage_status) &&
            matchesPassage(domain,w) && w.read_domain_document.expected_revision===domain.revision && sourceItems.has(w.source_id)));
        if(source) {
          const cited = row => {
            const witness={source_id:source.source_id,sha256:source.sha256,...row,source_title:source.title};
            if(witness.source_id!==source.source_id || witness.sha256!==source.sha256 || !validWitness(witness))
              throw Error("The citation does not match this source graph or domain revision.");
            return witness;
          };
          nodes=nodes.map(cited);edges=edges.map(cited);
          loadEvidence = edge => ({total:edge.quote?1:0,rows:edge.quote?[edge]:[],next_offset:null});
        } else {
          loadEvidence = async (e,offset,part) => {
            const data=await read({view:e.has_predicate_definition ? "relation_meaning" : "relation_evidence",
              from_id:e.from_id,predicate:e.predicate,to_id:e.to_id,offset,limit:5,...(part && {part})});
            const witnesses=data.rows.map(row=>part ? row.witness : row);
            if(data.relation || witnesses.some(w=>w?.read_domain_document || w?.passage_status)) {
              if(!["from_id","predicate","to_id"].every(key=>e[key]===data.relation?.[key]) ||
                 witnesses.some(w=>!validWitness(w)))
                throw Error("The evidence does not match this relationship or domain revision.");
            }
            return data;
          };
        }
      } else {
        const classes=detail.items.filter(i=>i.kind==="ontology" && i.domain_id===domain.id);
        const ids=new Set(classes.map(i=>i.id));
        const proof=i=>({...i.evidence,source_title:sourceItems.get(i.evidence?.source_id)?.title});
        nodes=classes.map(i=>({id:i.id,label:i.title,definition:i.description,...proof(i)}));
        edges=classes.flatMap(i=>{
          const witness=detail.catalog_class_witnesses?.[i.id];
          if (witness?.relation!=="is_a" || !ids.has(witness.target_id) || !sourceItems.has(witness.source_id)) return [];
          return [{from_id:i.id,predicate:"is_a",to_id:witness.target_id,...witness,source_title:sourceItems.get(witness.source_id).title}];
        });
        loadEvidence=edge=>({total:edge.quote?1:0,rows:edge.quote?[edge]:[],next_offset:null});
      }
      await document.fonts.ready;
      if (!live()) return;
      if (focusId && !nodes.some(node=>node.id===focusId) && !omittedNodes.some(node=>node.id===focusId))
        throw Error("This concept is outside the selected graph. Reopen the domain and choose its evidence graph.");
      session.selected = focusId || previousSelection;
      const switchView = reviewed ? {
        label:catalogued ? "Return to ontology schema" : "View specimen evidence graph",
        run:()=>openOntologyGraph(topic,null,null,catalogued ? "schema" : "catalogued",session.selected),
      } : null;
      const openAlignments = topic && !source ? (id, state, omitted) => {
        if (!live()) return;
        const back = omitted ? {
          label:"Back to omitted concept",
          omission:{id,label:omitted.label,sourceIds:omitted.source_ids,topic:topic.topic_id,revision},
          run:()=>openOntologyGraph(topic,null,session.selected,layer,null,{...state,omission:id},returnLink),
        } : {label:"Back to ontology graph",run:()=>openOntologyGraph(topic,null,id,layer,null,state,returnLink)};
        openOntologyAnalysis(topic.topic_id,{view:"pattern",part:"mappings",concept_id:id,revision},back);
      } : null;
      const openObservations = source && topic ? (id, state) => {
        if (!live()) return;
        const pageScope=[domain.id,domain.revision,topic.topic_id,revision,source.source_id,source.sha256,id];
        let page = observationPage && pageScope.every((value,i)=>observationPage.scope[i]===value)
          ? observationPage.args : {};
        openOntologyAnalysis(topic.topic_id,{...page,view:"source",source_id:source.source_id,source_sha256:source.sha256,part:"observations",local_id:id,revision},
          {label:"Back to source graph",remember:args=>{page=args;},
           run:()=>openOntologyGraph(topic,source,id,layer,null,state,returnLink,{scope:pageScope,args:page})});
      } : null;
      session.dispose = window.KCOntologyGraph.mount(body,{title:subheading,nodes,edges,totalConcepts,omittedNodes,components,loadEvidence,readProof,canReadProof,askAbout,openAlignments,openObservations,live,
        sourceOrigin:source && returnLink?.originNote,focusId:session.selected,onSelection:id=>{session.selected=id;},switchView,returnTo,
        scopeNote:source ? [source.source_id+(source.sha256 ? " · Document "+source.sha256.slice(0,12) : ""),
          ...(returnLink?.originNote ? [returnLink.originNote] : [])].join(" · ") :
          reviewed ? (catalogued ? "Schema concepts, specimens and scoped observations." : "Reusable concepts and their supported relationships.") : null});
    } catch(err) { if(live()) { session.error = err.message || String(err); body.replaceChildren(el("p","error",session.error)); } }
  }
  function openOntologyAnalysis(preferredTopic, resumePage = null, returnLink = null) {
    const domain = current()?.domain;
    if (!domain) return message("Select a domain to review its source ontologies.", true);
    const body = el("div", "ontology-analysis"), topicBar = el("div", "actions");
    const overview = el("div", "ontology-overview"), nav = el("div", "actions");
    const context = el("div","ontology-context"), details = el("details","ontology-topic-details");
    const summary = el("summary","","Topic details");
    context.append(topicBar,overview,nav); details.append(summary);
    const content = el("div", "ontology-results"), pager = el("div", "actions");
    body.append(details,context,content,pager);
    function arrangeTopicDetails(compact) {
      details.hidden = !compact;
      if (compact && context.parentElement!==details) { details.open=false; details.append(context); }
      if (!compact && context.parentElement===details) details.after(context);
    }
    arrangeTopicDetails(Boolean(resumePage?.local_id));
    openDialog("Source ontologies", scopeOf(domain), [...(returnLink ? [button(returnLink.label,returnLink.run)] : []), body], null, null);
    dialogOwner = domain;
    let topic, analysisRevision, observationSubjects, request = 0;
    const sourceItems = new Map(current().items.filter(i => i.kind === "source" && i.domain_id===domain.id).map(i => [i.id, i]));
    const subjectItems = new Map(current().items.filter(i => i.kind === "taxonomy" && i.domain_id===domain.id).map(i => [i.id, i.title]));
    const live = () => body.isConnected && dlg.open && current()?.domain.id === domain.id && current()?.domain.revision === domain.revision;
    const term = s => String(s ?? "").replace(/[-_]/g, " ");
    const name = s => term(s).replace(/^./, first => first.toUpperCase());
    const subject = id => subjectItems.get(id) || name(id);
    const error = err => content.replaceChildren(el("p", "error", err.message || String(err)));
    const busy = () => { content.replaceChildren(el("p", "details", "Reading the ontology…")); pager.replaceChildren(); };
    function verify(value, selected) {
      if (!value || value.domain_id !== domain.id || (selected && value.topic_id !== selected))
        throw Error("The ontology response belongs to a different domain or topic.");
      if (value.domain_revision !== domain.revision) throw Error("The domain revision changed. Close this view and refresh the catalog.");
    }
    function action(text, fn) { return button(text, fn); }
    function chatRequest() {
      const prompt = "Use curate_topic_ontology for topic " + topic + " in domain " + domain.id +
        ". Read the plugin's kc-extract-ontologies and kc-curate-semantic-model guides with read_catalog_skill. " +
        "Read every assigned source, build its cited ontology and define specimen cases from the passages. " +
        "Use source coverage to find documents whose current citations concentrate on a few passages. Check other sections for conditions, exceptions and distinct relationships. " +
        "Preview the shared model, run the specimen checks and show the evidence for mismatches or unresolved cases.";
      if (host.canAskChat?.())
        void host.askChat(prompt).then(() => { if (live()) content.replaceChildren(el("p", "details", "Analysis requested in this conversation.")); })
          .catch(err => { if (live()) error(err); });
      else {
        const input = el("textarea"); input.value = prompt; input.readOnly = true;
        input.setAttribute("aria-label", "Analysis request for chat"); input.rows = 4;
        content.replaceChildren(el("strong", "", "Send this request in the conversation"), input);
        input.select();
      }
    }
    const googleRevision = receiptVerification(domain)?.expected_revision;
    let archiveSource = googleRevision && reportSourceFor(domain) === "google" ? "google" : "workspace";
    function archiveSourceField() {
      const chooser = field("ontology-source", "Ontology archive source", {type:"select", value:archiveSource, choices:[
        ["workspace", "Workspace · r" + domain.revision],
        ["google", googleRevision ? "Google Knowledge Catalog · r" + googleRevision : "Google · no verified publication receipt"],
      ]});
      const select = chooser.querySelector("select");
      select.setAttribute("aria-label", "Ontology archive source");
      select.options[1].disabled = !googleRevision;
      select.addEventListener("change", () => { archiveSource = select.value; ++request; });
      return chooser;
    }
    async function exportModel(includeDocuments) {
      const selected = topic, ticket = ++request, google = archiveSource === "google";
      const revision = google ? googleRevision : domain.revision;
      if (!revision) return error(Error("Choose a domain revision with a registered Google publication."));
      try {
        const zip = await call("export_domain_ontology", {domain_id:domain.id, topic_id:selected,
          expected_revision:revision, ...(google && {source:"google"}), ...(includeDocuments && {include_documents:true})});
        if (!live() || request !== ticket) return;
        const suffix = includeDocuments ? "-ontologies-with-documents.zip" : "-ontologies.zip";
        if (zip.topic_id !== selected || zip.domain_id !== domain.id || zip.revision !== revision ||
            zip.filename !== domain.id + "-" + selected + "-r" + revision + suffix)
          throw Error("The archive belongs to a different analysis.");
        if (google ? zip.source !== "google" || !matchesReceipt(domain, zip.google_snapshot) :
            !!zip.google_snapshot || (zip.source && zip.source !== "workspace"))
          throw Error("The archive origin differs from the selected publication.");
        if ((includeDocuments && zip.includes_documents !== true) || (!includeDocuments && zip.includes_documents === true) ||
            !Number.isSafeInteger(zip.analysis_revision) || zip.analysis_revision < 1 ||
            (revision === domain.revision && zip.analysis_revision !== analysisRevision))
          throw Error("The server did not confirm the requested archive and its source document selection.");
        if (!Number.isSafeInteger(zip.size_bytes) || zip.size_bytes <= 0 ||
            zip.content_base64?.length !== 4 * Math.ceil(zip.size_bytes / 3))
          throw Error("The complete source archive did not reach the widget. Export it with the local ontology-export command.");
        const origin = (google ? "Google Knowledge Catalog" : "Editorial workspace") + " · domain revision " + revision +
          " · topic analysis revision " + zip.analysis_revision + ".";
        const notes = [el("p","details",origin)];
        if (google) notes.push(el("p","details",domain.storage.resource + "/tables/editorial_content_v1"));
        const coverage=zip.source_coverage;
        if (coverage?.file==="source-coverage.json" && Number.isSafeInteger(coverage.assigned_sources) &&
            Number.isSafeInteger(coverage.verified_documents) && coverage.verified_documents>=0 &&
            coverage.assigned_sources>=coverage.verified_documents)
          notes.push(el("p","details",coverage.file+" · "+counted(coverage.assigned_sources,"assigned source")+
            " · "+counted(coverage.verified_documents,"verified document version")+"."));
        if (includeDocuments) notes.push(el("p","details","This ZIP contains the full captured text of the sources in this topic analysis."));
        showDownload(includeDocuments ? "Ontology archive with source documents" : "Ontology archive",
          scopeOf({...domain,revision}), zip, "application/zip", notes,
          () => current()?.domain.id === domain.id && current()?.domain.revision === domain.revision);
      } catch (err) { if (live() && request === ticket) error(err); }
    }
    function displayScope(data) {
      const c = data.coverage;
      summary.textContent = "Topic details · " + data.topic_id + (data.analysis_revision!=null ? " · revision " + data.analysis_revision : "");
      overview.replaceChildren(el("h3", "", data.title || topic));
      if (data.scope) overview.append(el("p", "details", data.scope));
      const reviewed = data.schema_validation?.status === "passed";
      const publication = data.schema_publication;
      if (publication?.status==="passed" && ["published_concepts","published_relations","omitted_concepts"].every(
        key=>Number.isSafeInteger(publication[key]) && publication[key]>=0)) {
        overview.append(el("p","mono",counted(publication.published_concepts,"published concept") + " · " +
          counted(publication.published_relations,"published relationship") + " · " + counted(publication.omitted_concepts,"omitted concept") + " · revision " + data.analysis_revision));
      } else if (data.stats) {
        overview.append(el("p","mono",counted(reviewed ? data.stats.schema_concepts : data.stats.canonical_concepts, reviewed ? "reviewed candidate concept" : "catalogued concept") + " · " +
          counted(reviewed ? data.stats.schema_relations : data.stats.canonical_relations, reviewed ? "reviewed candidate relationship" : "catalogued relationship") + " · revision " + data.analysis_revision));
      }
      overview.append(el("p", "ontology-coverage", counted(c.total, "assigned source") +
        " · " + c.analyzed + " analyzed · " + c.pending + " pending · " + c.unavailable + " unavailable" +
        (c.out_of_scope ? " · " + c.out_of_scope + " out of scope" : "") + (c.no_evidence ? " · " + c.no_evidence + " without evidence" : "")));
      if (data.stale) overview.append(action(counted(data.changed_source_count, "source change") + " since review", () => load({view:"changes"})));
      nav.replaceChildren(action("Source coverage", () => load({view:"sources"})), action("Current drafts", () => load({view:"manifest"})));
      if (analysisRevision) {
        const graphTopic={topic_id:topic, title:data.title, analysis_revision:analysisRevision, schema_reviewed:reviewed};
        nav.append(action("Ontology graph", () => openOntologyGraph(graphTopic)));
        if (reviewed) nav.append(action("Specimen evidence graph",()=>openOntologyGraph(graphTopic,null,null,"catalogued")));
        nav.append(action("Catalogued concepts", () => load({view:"patterns"})),
        action("Subjects", () => load({view:"subjects"})), action("Specimen checks", () => load({view:"specimen_validation"})),
        action("Catalogued relationships", () => load({view:"relations"})), archiveSourceField(),
        action("Export ontologies", () => exportModel(false)),
        action("Export with full source documents", () => exportModel(true)));
      }
      nav.append(action("Analyze topic in chat", chatRequest));
    }
    function proof(row, block, sourceId, sha, args = {}) {
      if (!row.quote) return;
      const box = el("details", "ontology-proof");
      box.append(el("summary", "", "Cited passage"), el("strong", "mono", row.locator),
        el("blockquote", "proof-quote", row.quote));
      const src = sourceItems.get(row.source_id || sourceId);
      if (src) {
        box.append(el("span", "details", row.source_title || src.title));
        if (args.local_id && src.document && row.read_domain_document) {
          const back = () => openOntologyAnalysis(topic, {...args, revision:analysisRevision}, returnLink);
          box.append(action("Open observation passage", () => openCitedPassage(domain, src, row, back, {
            title:"Cited observation passage", backLabel:"Back to observations", assertion:row.qualifier,
          })));
        } else if (src.document && (sha || row.sha256))
          box.append(action("Read saved document", () => readDocument(src, row.sha256 || sha)));
      }
      block.append(box);
    }
    function edge(row) {
      const graph = el("div", "ontology-edge");
      graph.append(el("strong", "ontology-node", row.from_label || name(row.from_id)),
        el("span", "ontology-predicate", "→ " + term(row.predicate) + " →"),
        el("strong", "ontology-node", row.to_label || name(row.to_id)));
      return graph;
    }
    function neighborhood(edges) {
      const panel = el("section", "ontology-neighborhood"), connections = new Map(), labels = new Map();
      edges.forEach((edge, index) => {
        for (const [id, label] of [[edge.from_id,edge.from_label],[edge.to_id,edge.to_label]]) {
          if (!connections.has(id)) connections.set(id, []);
          connections.get(id).push({edge,index}); labels.set(id,label || name(id));
        }
      });
      const options = [...connections].sort((a,b) => b[1].length-a[1].length || labels.get(a[0]).localeCompare(labels.get(b[0])))
        .map(([id]) => ({id,title:labels.get(id)}));
      const paint = id => {
        const graph = el("div", "ontology-branch-graph");
        graph.append(el("strong", "ontology-focus-node", labels.get(id)));
        const branches = el("ul", "ontology-branches");
        for (const {edge,index} of connections.get(id)) {
          const outgoing = edge.from_id === id, other = outgoing ? edge.to_id : edge.from_id;
          const branch = el("li"), link = action(labels.get(other), () => paint(other));
          const predicate = action((outgoing ? "→ " : "← ") + term(edge.predicate), () => {
            const row = content.querySelector('[data-edge-index="' + index + '"]');
            const citation = row?.querySelector("details");
            if (citation) citation.open = true;
            row?.scrollIntoView({block:"nearest"});
            row?.focus({preventScroll:true});
          });
          predicate.title = "Inspect relationship evidence";
          branch.append(predicate, link); branches.append(branch);
        }
        graph.append(branches);
        panel.replaceChildren(scopedPicker("Graph focus", options, id, paint), graph);
      };
      paint(options[0].id);
      return panel;
    }
    function sectionRow(title, status) {
      const row = el("section", "ontology-row"), head = el("div", "feature-heading");
      head.append(el("strong", "", title));
      if (status) head.append(el("span", "feature-state", status));
      row.append(head);
      return row;
    }
    function omittedOrigin(args) {
      const omitted = returnLink?.omission;
      return omitted && omitted.topic===topic && omitted.revision===analysisRevision &&
        args.view==="pattern" && args.part==="mappings" && args.concept_id===omitted.id ? omitted : null;
    }
    function showPassages(args) {
      return load({view:"source", part:"passages", source_id:args.source_id, source_sha256:args.source_sha256});
    }
    function validPassagePage(data, args) {
      const c=data.passage_coverage, status=args.citation_filter || "all", rows=data.rows;
      const number = v => Number.isSafeInteger(v) && v >= 0;
      return data.part === "passages" && data.source_id === args.source_id && data.sha256 === args.source_sha256 &&
        typeof data.sha256 === "string" && /^[a-f0-9]{64}$/.test(data.sha256) && sourceItems.has(data.source_id) &&
        ["current","historical_verified"].includes(data.version_status) && !!c && [c.captured,c.cited,c.uncited].every(number) &&
        c.captured === c.cited+c.uncited && Array.isArray(rows) && rows.length <= 8 && data.offset === (args.offset||0) &&
        number(data.total) && data.total<=c.captured && data.total>=data.offset+rows.length && (!data.total || rows.length>0) &&
        data.next_offset === (data.offset+rows.length<data.total ? data.offset+rows.length : null) &&
        data.citation_filter === status && (data.passage_query || "") === (args.passage_query || "") &&
        rows.every((row,i) => {
          const pin=row.read_domain_document, counts=row.citations_by_kind;
          const excerptLength=typeof row.excerpt==="string" ? Array.from(row.excerpt).length : 0;
          const after=row.excerpt_offset-row.offset;
          const lateMatch=!!args.passage_query && after>0 && after+50+Array.from(args.passage_query).length>16000;
          const windowStart=lateMatch ? row.excerpt_offset : row.offset;
          return number(row.index) && row.index<c.captured && (!i || rows[i-1].index<row.index) && typeof row.locator==="string" &&
            !!row.locator && typeof row.excerpt==="string" && number(row.offset) && number(row.length) &&
            number(row.excerpt_offset) && row.excerpt_offset>=row.offset && row.excerpt_offset+excerptLength<=row.offset+row.length &&
            ["cited","uncited"].includes(row.citation_state) && (status==="all" || status===row.citation_state) &&
            !!counts && typeof counts==="object" && !Array.isArray(counts) &&
            Object.entries(counts).every(([kind,n])=>["concepts","relations","observations"].includes(kind) && number(n) && n>0) &&
            (Object.keys(counts).length>0)===(row.citation_state==="cited") &&
            pin?.domain_id===domain.id && pin.source_id===data.source_id && pin.sha256===data.sha256 &&
            pin.expected_revision===domain.revision && pin.offset===windowStart &&
            pin.limit===Math.min(16000,Math.max(1,row.offset+row.length-windowStart));
        });
    }
    function drawPassages(data,args) {
      if (!validPassagePage(data,args)) throw Error("The passages do not match the selected source, version or citation filter.");
      const c=data.passage_coverage, source=sourceItems.get(data.source_id);
      content.append(el("h3","",source.title),
        el("p","details",counted(c.captured,"captured passage")+" · "+c.cited+" cited · "+c.uncited+" uncited"));
      const unresolved = Object.values(c.unresolved_citations || {}).reduce((n,x)=>n+(Number.isSafeInteger(x) ? x : 0),0);
      if (unresolved) content.append(el("p","details",counted(unresolved,"unresolved citation")));
      const tools = el("div","filters passage-filters");
      const filter=scopedPicker("Passage citations",["all","cited","uncited"].map(id=>({id,title:name(id)})),
        data.citation_filter,id=>load({...args,citation_filter:id,offset:0},"Passage citations"));
      const search = el("input"); search.type="search"; search.maxLength=160;
      search.setAttribute("aria-label","Search captured passages"); search.placeholder="Find text in this source";
      search.value=data.passage_query || "";
      const lookup = () => {
        const next={...args,offset:0}, text=search.value.trim();
        if (text) next.passage_query=text; else delete next.passage_query;
        void load(next,"Search captured passages");
      };
      search.addEventListener("keydown",event=>{if(event.key==="Enter"){event.preventDefault();lookup();}});
      tools.append(filter,search,action("Search passages",lookup));
      content.append(tools,action("Back to source ontology",()=>load({view:"source",source_id:data.source_id,source_sha256:data.sha256,part:"relations"})));
      for (const row of data.rows) {
        const card=sectionRow(row.locator,name(row.citation_state));
        card.append(el("p","proof-context",row.excerpt));
        const kinds=Object.entries(row.citations_by_kind);
        if (kinds.length) card.append(el("p","details",kinds.map(([kind,n])=>counted(n,kind.slice(0,-1))).join(" · ")));
        card.append(action("Open passage",()=>{
          if (!live()) return;
          const back=()=>openOntologyAnalysis(topic,{...args,revision:analysisRevision});
          readDocument(source,data.sha256,row.read_domain_document.offset,back,"Back to passages",true,row);
        }));
        content.append(card);
      }
      if (!data.total) content.append(el("p","empty","No captured passages match this selection."));
      if (data.offset) pager.append(action("Previous results",()=>load({...args,offset:Math.max(0,data.offset-8)})));
      if (data.total) pager.append(el("span","mono",(data.offset+1)+"–"+(data.offset+data.rows.length)+" of "+data.total));
      if (data.next_offset!==null) pager.append(action("Next results",()=>load({...args,offset:data.next_offset})));
    }
    function draw(data, args) {
      content.replaceChildren(); pager.replaceChildren();
      if (args.part==="passages") {
        drawPassages(data,args);
        arrangeTopicDetails(true);
        $("fields").scrollTop=0;
        return;
      }
      const view = args.view, src = data.source, pattern = data.pattern;
      const omitted = omittedOrigin(args);
      arrangeTopicDetails(Boolean(data.local_term) || Boolean(omitted));
      if (omitted) content.append(el("p","details","Omitted from the domain graph. Choose a source term to inspect its own documented relationships."));
      if (src) {
        content.append(el("h3", "", src.title), el("p", "details", name(src.status) + (src.note ? " · " + src.note : "")));
        const tabs = el("div", "actions");
        if (view === "source" && analysisRevision && data.counts.concepts)
          tabs.append(action("Source graph", () =>
            openOntologyGraph({topic_id:topic, title:overview.querySelector("h3").textContent, analysis_revision:analysisRevision}, src)));
        for (const part of ["concepts","relations","mappings","observations"]) {
          const b = action(name(part) + " (" + data.counts[part] + ")", () => {
            const {local_id, subject_id, state, ...sourceArgs} = args;
            load({...sourceArgs,part,offset:0});
          });
          b.setAttribute("aria-pressed", String(!args.local_id && (args.part || "concepts") === part)); tabs.append(b);
        }
        if (view==="source" && analysisRevision && src.sha256 && sourceItems.has(src.source_id))
          tabs.append(action("Review passages",()=>showPassages({source_id:src.source_id,source_sha256:src.sha256})));
        content.append(tabs);
        if (data.local_term) content.append(el("h4", "", "Observations for " + data.local_term.label));
      } else if (pattern) {
        content.append(el("h3", "", pattern.label), el("p", "details", pattern.definition));
        const tabs = el("div", "actions");
        tabs.append(action("By subject", () => load({view:"pattern",concept_id:pattern.id,part:"subjects"})),
          action("Source alignments", () => load({view:"pattern",concept_id:pattern.id,part:"mappings"})));
        content.append(tabs);
        if (args.subject_id) content.append(action("Subject · " + subject(args.subject_id),
          () => load({view:"subject",subject_id:args.subject_id})));
      } else if (data.subject) {
        content.append(el("h3", "", data.subject.label));
      } else {
        const titles = {manifest:"Current source drafts",sources:"Source coverage",patterns:"Catalogued concepts",subjects:"Subjects",specimen_validation:"Specimen checks",
          relations:"Catalogued relationships",changes:"Changes in the current source inventory",relation_evidence:"Source edges supporting this relation"};
        content.append(el("h3", "", titles[view]));
      }
      if (view === "specimen_validation") {
        const suite = data.specimen_validation;
        content.append(el("p", "details", suite.total
          ? suite.counts.pass + " passed · " + suite.counts.fail + " failed · " + suite.counts.unresolved + " unresolved"
          : "Untested. This revision has no authored specimen cases."));
        if (current()?.content_review) content.append(pdfContentsField("specimen-report-filter"));
        content.append(action("Export specimen review PDF", () => exportDomainReport(null, "pdf_with_specimens")));
      }
      const filters = el("div", args.local_id ? "actions observation-filters" : "actions");
      if (view === "sources" && data.source_coverage) {
        const summary=data.source_coverage;
        if(summary.order !== (args.source_order || "inventory") || !Number.isSafeInteger(summary.measured) ||
          !Number.isSafeInteger(summary.unranked) || summary.measured < 0 || summary.unranked < 0 ||
          summary.assigned !== summary.measured+summary.unranked ||
          data.total !== (summary.order === "inventory" ? summary.assigned : summary.measured))
          throw Error("The source coverage totals do not match the selected order.");
        content.append(el("p","details",counted(summary.assigned,"assigned source")+" · "+summary.measured+
          " with measurable citation coverage · "+summary.unranked+" outside the ranking"));
        filters.append(scopedPicker("Source order", [{id:"inventory",title:"Catalog order"},
          {id:"lowest_citation_share",title:"Lowest cited share first"}],summary.order,
          value=>load({view:"sources",...(value!=="inventory" && {source_order:value})})));
        if(summary.order === "lowest_citation_share") content.append(el("p","details",
          "Ranked across this topic by distinct cited passages divided by captured passages. Ties show larger documents first, then source ID."));
      } else if (view === "sources" && args.source_order) {
        throw Error("This connector did not return the requested topic-wide source ranking.");
      }
      const filter = (key, label, values, allLabel = "All") => {
        const options = [{id:"",title:allLabel}, ...values.map(v => typeof v === "string" ? {id:v,title:name(v)} : v)];
        filters.append(scopedPicker(label, options, args[key] || "", value => {
          const next = {...args,offset:0};
          if (value) next[key] = value; else delete next[key];
          void load(next,label);
        }));
      };
      if (args.local_id && supportsObservationFilters(data)) {
        filter("subject_id","Product",observationSubjects,"All products");
        filter("state","Documented state",["present","conditional","absent"],"All documented states");
      }
      if (view === "patterns" || data.subject) filter("category","Pattern category",["shared","single-source","unresolved"]);
      if (data.subject || (pattern && (!args.part || args.part === "subjects")))
        filter("state","Evidence state",["present","conditional","absent","unknown","conflict"]);
      if (args.part === "mappings") filter("match","Alignment type",["exact","equivalent","broader","narrower","related","distinct"]);
      if (filters.childElementCount) content.append(filters);
      const graphPage = view === "relations" || args.part === "relations";
      if (graphPage && data.rows.length) content.append(neighborhood(data.rows));
      for (const [index,row] of data.rows.entries()) {
        let card;
        if (view === "specimen_validation") {
          card = sectionRow((row.subject_label || subject(row.subject_id)) + " · " + (row.concept_label || name(row.concept_id)), name(row.status));
          if (row.rationale) card.append(el("p", "details", row.rationale));
          card.append(el("p", "mono", "Expected " + row.expected + " · Observed " + (row.actual ?? "unresolved")));
          if (row.scope?.qualifier) card.append(el("p", "details", row.scope.qualifier));
          if (row.reason) card.append(el("p", "details", row.reason));
          for (const observation of row.evidence || []) proof(observation, card);
        } else if (view === "subjects") {
          card = sectionRow(row.label);
          card.append(action("Compare subject", () => load({view:"subject",subject_id:row.id})));
        } else if (data.subject) {
          card = sectionRow(row.label, row.state === "conflict" ? "Review scope · conflicting evidence" : name(row.state));
          card.append(el("p", "details", row.definition));
          if (row.observation_count) card.append(action("View subject evidence (" + row.observation_count + ")", () =>
            load({view:"pattern",concept_id:row.id,part:"observations",subject_id:args.subject_id})));
          else card.append(el("p", "details", "No qualifying observation in the reviewed sources."));
        } else if (view === "sources" || view === "manifest") {
          card = sectionRow(row.title, name(row.status));
          if(view==="sources") card.append(el("span","mono",row.source_id));
          if (row.note) card.append(el("p", "details", row.note));
          if (row.passage_count > 0 && Number.isInteger(row.cited_passage_count)) {
            card.append(el("p", "mono", counted(row.cited_passage_count, "cited passage") +
              " · " + counted(row.passage_count, "captured passage")));
          }
          card.append(action("Open source ontology", () => load({view:view === "manifest" ? "staged_source" : "source",
            source_id:row.source_id,part:"relations",source_sha256:row.sha256})));
          if(view==="sources" && row.sha256 && sourceItems.has(row.source_id)) {
            const pinnedTopic=topic, revision=analysisRevision;
            const back=()=>openOntologyAnalysis(pinnedTopic,{...args,revision});
            const source=sourceItems.get(row.source_id);
            if(revision) card.append(action("Review passages",()=>showPassages({source_id:row.source_id,source_sha256:row.sha256})));
            if(source.document) card.append(action("Read saved document",()=>{
              if(live()) readDocument(source,row.sha256,0,back,"Back to source coverage",!!data.source_coverage);
            }));
            if(revision && row.citations_by_kind?.relations>0) {
              const graphTopic={topic_id:pinnedTopic,title:overview.querySelector("h3").textContent,analysis_revision:revision};
              card.append(action("Source graph",()=>{if(live()) openOntologyGraph(graphTopic,row,null,"schema",null,null,{label:"Back to source coverage",run:back});}));
            }
          }
        } else if (view === "patterns") {
          card = sectionRow(row.label, name(row.category));
          card.append(el("p", "details", row.definition), el("p", "mono", counted(row.source_count,"matching document") +
            " · " + counted(row.subject_count,"observed subject")),
            action("Inspect pattern", () => load({view:"pattern",concept_id:row.id})));
        } else if (view === "relations" || view === "relation_evidence" || args.part === "relations") {
          card = el("section", "ontology-row"); card.append(edge(row));
          if (graphPage) {card.dataset.edgeIndex = String(index); card.tabIndex = -1;}
          if (view === "relations") card.append(action("Supporting source edges (" + row.evidence_count + ")", () =>
            load({view:"relation_evidence",from_id:row.from_id,predicate:row.predicate,to_id:row.to_id})));
          if (view === "relation_evidence") card.append(action(sourceItems.get(row.source_id)?.title || row.source_id,
            () => load({view:"source",source_id:row.source_id,part:"relations"})));
        } else if (args.part === "mappings") {
          card = sectionRow(row.local_label || name(row.local_id), name(row.match));
          card.append(el("p", "details", row.rationale));
          if (src) card.append(action("Canonical pattern · " + (row.canonical_label || name(row.canonical_id)), () =>
            load({view:"pattern",concept_id:row.canonical_id})));
          else if (omitted) card.append(el("strong","",row.source_title || sourceItems.get(row.source_id).title),
            el("p","mono",row.source_id+" · Document "+row.sha256.slice(0,12)));
          else card.append(action(row.source_title || sourceItems.get(row.source_id)?.title || row.source_id, () =>
            load({view:"source",source_id:row.source_id})));
          const record = sourceItems.get(row.source_id), pin = src?.sha256 || row.sha256;
          if (view !== "staged_source" && record && pin && row.local_id) {
            const source = {source_id:row.source_id, title:src?.title || row.source_title || record.title, sha256:pin};
            const selected = topic, revision = analysisRevision;
            const graphTopic = {topic_id:selected,title:overview.querySelector("h3").textContent,analysis_revision:revision};
            const back = {label:"Back to source alignments",run:()=>openOntologyAnalysis(selected,{...args,revision},returnLink)};
            if (omitted) {
              const historical = record.document?.sha256 && record.document.sha256 !== pin;
              back.originNote = name(row.match)+" alignment with omitted concept “"+omitted.label+"”. Source-local relationships."+
                (historical ? " Historical source version." : "");
            }
            card.append(action("Show term in source graph",()=>{
              if(live()) openOntologyGraph(graphTopic,source,row.local_id,"schema",null,null,back);
            }));
          }
        } else if (args.part === "observations") {
          const label = data.local_term && observationSubjects?.find(product=>product.id===row.subject_id)?.title;
          card = sectionRow(label || subject(row.subject_id), name(row.state));
          if (row.qualifier) card.append(el("p", "details", row.qualifier));
        } else if (pattern) {
          card = sectionRow(row.subject_label || subject(row.subject_id), row.state === "conflict" ? "Review scope · conflicting evidence" : name(row.state));
          if (row.observation_count) card.append(action("Inspect evidence (" + row.observation_count + ")", () =>
            load({view:"pattern",concept_id:pattern.id,part:"observations",subject_id:row.subject_id})));
          else card.append(el("p", "details", "No qualifying observation in the reviewed sources."));
        } else if (view === "changes") {
          card = sectionRow(sourceItems.get(row.source_id)?.title || row.source_id, name(row.change || row.status));
        } else {
          card = sectionRow(row.label); card.append(el("p", "details", row.definition));
        }
        proof(row, card, src?.source_id, src?.sha256, args); content.append(card);
      }
      if (!data.total && view !== "specimen_validation") {
        const empty = omitted
          ? (args.match ? "No source alignment matches this filter." : "No source alignment was recorded for this concept.")
          : data.local_term
          ? (args.subject_id || args.state ? "No recorded observation matches these filters." : "No observation was recorded for this concept in this source.")
          : "No records in this view.";
        const notice=el("p","empty",empty); notice.setAttribute("role","status"); content.append(notice);
      }
      if (data.offset) pager.append(action("Previous results", () => load({...args,offset:Math.max(0,data.offset-8)})));
      if (data.total) pager.append(el("span","mono", (data.offset+1) + "–" + (data.offset+data.rows.length) + " of " + data.total));
      if (data.next_offset !== null) pager.append(action("Next results", () => load({...args,offset:data.next_offset})));
    }
    function supportsObservationFilters(data) {
      return Array.isArray(data.observation_filter_fields) &&
        ["local_id","subject_id","state"].every(key=>data.observation_filter_fields.includes(key));
    }
    async function listObservationSubjects(selected, revision, ticket) {
      const records=[], ids=new Set();
      let offset=0, total;
      do {
        const page=await call("read_domain_ontology",{domain_id:domain.id,topic_id:selected,revision,view:"subjects",offset,limit:40});
        if (!live() || request!==ticket) return null;
        verify(page,selected);
        if (page.analysis_revision!==revision || !Array.isArray(page.rows) || page.offset!==offset ||
          (total!==undefined && page.total!==total) ||
          !Number.isSafeInteger(page.total) || page.total<offset+page.rows.length || (!page.rows.length && page.total>offset) ||
          page.next_offset!==(offset+page.rows.length<page.total ? offset+page.rows.length : null))
          throw Error("The product list does not match this topic revision.");
        total=page.total;
        for (const row of page.rows) {
          if (typeof row.id!=="string" || !row.id || typeof row.label!=="string" || !row.label || ids.has(row.id) || (row.domain_id!=null && row.domain_id!==domain.id) ||
            (row.topic_id!=null && row.topic_id!==selected) || (row.analysis_revision!=null && row.analysis_revision!==revision))
            throw Error("The topic returned an invalid product.");
          ids.add(row.id); records.push({id:row.id,title:row.label});
        }
        offset=page.next_offset;
      } while (offset!==null);
      return records;
    }
    async function load(args, focusFilter = null) {
      const selected = topic, ticket = ++request;
      busy();
      try {
        const input = {domain_id:domain.id, topic_id:selected, limit:8, ...args};
        delete input.source_sha256;
        let data;
        if (args.view === "manifest") {
          delete input.view; data = await call("ontology_source_manifest", input);
        } else {
          if (analysisRevision && args.view !== "staged_source") input.revision = analysisRevision;
          data = await call("read_domain_ontology", input);
        }
        if (!live() || request !== ticket) return;
        verify(data, selected);
        if(args.view!=="manifest" && args.view!=="staged_source" && analysisRevision && data.analysis_revision!==analysisRevision)
          throw Error("The topic analysis revision changed. Reopen source coverage.");
        if(args.part!=="passages" && (args.view==="source" || args.view==="staged_source") &&
          (data.source?.source_id!==args.source_id || (args.source_sha256 && data.source.sha256!==args.source_sha256)))
          throw Error("The source response belongs to a different source or version.");
        if(args.view==="pattern" && (data.pattern?.id!==args.concept_id ||
          (args.part==="mappings" && data.rows.some(row=>row.canonical_id!==args.concept_id))))
          throw Error("The returned source alignments belong to a different concept.");
        const omitted = omittedOrigin(args);
        if (omitted && (data.offset!==(args.offset || 0) || !Number.isSafeInteger(data.total) ||
            data.total<data.offset+data.rows.length || (!data.rows.length && data.total>data.offset) ||
            data.next_offset!==(data.offset+data.rows.length<data.total ? data.offset+data.rows.length : null) ||
            data.rows.some(row=>!sourceItems.has(row.source_id) || (omitted.sourceIds && !omitted.sourceIds.includes(row.source_id)) ||
              !/^[0-9a-f]{64}$/.test(row.sha256 || "") || !row.local_id ||
              !["exact","equivalent","broader","narrower","related","distinct"].includes(row.match) ||
              (row.domain_id!=null && row.domain_id!==domain.id) || (row.topic_id!=null && row.topic_id!==selected) ||
              (row.analysis_revision!=null && row.analysis_revision!==analysisRevision) || (args.match && row.match!==args.match))))
          throw Error("The source alignments do not match this omitted concept and revision.");
        if(args.view==="source" && args.part==="mappings" && data.rows.some(row=>row.source_id!==args.source_id))
          throw Error("The returned alignments belong to a different source.");
        if(args.local_id && (data.local_term?.id!==args.local_id || !Array.isArray(data.rows) ||
            data.offset!==(args.offset || 0) || !Number.isSafeInteger(data.total) ||
            data.total<data.offset+data.rows.length || (!data.rows.length && data.total>data.offset) ||
            data.next_offset!==(data.offset+data.rows.length<data.total ? data.offset+data.rows.length : null) ||
            data.rows.some(row=>row.local_id!==args.local_id || row.source_id!==args.source_id ||
              row.sha256!==data.source.sha256 || row.domain_id!==domain.id || row.topic_id!==selected ||
              row.analysis_revision!==analysisRevision)))
          throw Error("The observations belong to a different source concept or document version.");
        if (args.local_id) {
          const expected = Object.fromEntries(["local_id","subject_id","state"].filter(k=>args[k]).map(k=>[k,args[k]]));
          if ((args.subject_id || args.state || data.observation_filters) && (!supportsObservationFilters(data) ||
              Object.keys(data.observation_filters || {}).length!==Object.keys(expected).length ||
              Object.entries(expected).some(([k,v])=>data.observation_filters?.[k]!==v || data.rows.some(row=>row[k]!==v))))
            throw Error("The connector did not return observations for the selected product and state.");
          if (supportsObservationFilters(data) && !observationSubjects) {
            const products=await listObservationSubjects(selected,analysisRevision,ticket);
            if (!products || !live() || request!==ticket) return;
            observationSubjects=products;
          }
          if (args.subject_id && !observationSubjects?.some(p=>p.id===args.subject_id))
            throw Error("The selected product belongs to a different topic revision.");
        }
        if(args.view==="sources" && (!Array.isArray(data.rows) || data.offset!==(args.offset||0) ||
          !Number.isSafeInteger(data.total) || data.total<data.offset+data.rows.length ||
          new Set(data.rows.map(row=>row.source_id)).size!==data.rows.length ||
          data.rows.some(row=>!row.source_id || (row.domain_id!=null && row.domain_id!==domain.id) ||
            (row.topic_id!=null && row.topic_id!==selected)) ||
          data.next_offset!==(data.offset+data.rows.length<data.total ? data.offset+data.rows.length : null)))
          throw Error("The source coverage page does not match this request.");
        draw(data, args);
        if (args.local_id && supportsObservationFilters(data)) returnLink?.remember?.({
          ...(args.subject_id && {subject_id:args.subject_id}), ...(args.state && {state:args.state}), offset:args.offset || 0,
        });
        if (focusFilter) [...content.querySelectorAll("select,input")].find(input=>input.getAttribute("aria-label")===focusFilter)?.focus({preventScroll:true});
      } catch (err) { if (live() && request === ticket) error(err); }
    }
    async function selectTopic(id) {
      if (!/^[a-z][a-z0-9-]{0,62}$/.test(id)) return error(Error("Enter a lowercase topic ID with up to 63 letters, digits or hyphens."));
      const ticket = ++request;
      topic = id; analysisRevision = null; observationSubjects = null; overview.replaceChildren(); nav.replaceChildren(); busy();
      try {
        const data = await call("read_domain_ontology", {domain_id:domain.id, topic_id:id});
        if (!live() || request !== ticket) return;
        verify(data,id); analysisRevision = data.analysis_revision; displayScope(data);
        const resume = id===preferredTopic && resumePage;
        resumePage=null;
        if(resume && resume.revision!==analysisRevision) throw Error("The topic analysis revision changed. Reopen source coverage.");
        if(resume) delete resume.revision;
        await load(resume || {view:"sources"});
      } catch (err) { if (live() && request === ticket) error(err); }
    }
    async function start() {
      busy();
      try {
        const topics = []; let offset = 0;
        do {
          const list = await call("list_ontology_topics", {domain_id:domain.id, offset,limit:40});
          if (!live()) return;
          verify(list); topics.push(...list.rows); offset = list.next_offset;
        } while (offset !== null);
        const initial = topics.find(t => t.topic_id === preferredTopic)?.topic_id ||
          topics.find(t => t.topic_id === domain.id)?.topic_id || topics[0]?.topic_id || domain.id;
        const entry = field("ontology-topic", "Topic ID", {value:initial, suggest:topics.map(t=>t.topic_id),idRule:true});
        const pick = () => selectTopic(entry.querySelector("input").value.trim());
        entry.addEventListener("keydown", e => { if (e.key === "Enter") { e.preventDefault(); void pick(); } });
        topicBar.append(entry, action("Open topic", pick)); await selectTopic(initial);
      } catch (err) { if (live()) error(err); }
    }
    void start();
  }
  const inventoryLabels = {
    source: "Sources", ontology: "Ontology classes / models", glossary: "Glossary terms",
    taxonomy: "Categories / taxonomies", context: "Contexts", evaluation: "Evaluations", operator: "Operators",
  };
  const proofKinds = { glossary: "Glossary", ontology: "Ontology", taxonomy: "Taxonomy" };
  let dialogOwner = null;
  const approvalReasons = {
    not_reviewed: "Awaiting first approval", content_changed: "Changed since approval", approved: "Approved",
  };
  const changeLabels = {added:"Added", modified:"Modified", deleted:"Deleted"};
  function openContentReview(kind = "all", status = "pending", offset = 0, change = "", returnKey = null, initialQuery = "") {
    const domain = current()?.domain;
    if (!domain) return;
    const filters = el("div", "filters review-filters"), results = el("div"), pager = el("div", "actions"), summary = el("p", "details");
    summary.setAttribute("role", "status");
    const category = field("review-kind", "Content", {type:"select", value:kind,
      choices:[["all","All content"],["definition","Definitions"],["context","Context"],["glossary","Glossary terms"],
        ["ontology","Ontology records"],["concept","Ontology concepts"],["relation","Ontology relations"],
        ["taxonomy","Taxonomies"],["category","Taxonomy categories"],["analysis","Topic analyses"],
        ["source","Sources"],["evaluation","Evaluations"],["operator","Operators"]]});
    const state = field("review-status", "Status", {type:"select", value:status,
      choices:[["pending","Pending"],["approved","Approved"]]});
    const counts = current().content_review?.change_counts;
    const changes = field("review-change", "Change", {type:"select", value:change, choices:[
      ["","All changes"], ...Object.entries(changeLabels)
    ]});
    changes.querySelector("select").setAttribute("aria-label", "Change");
    category.querySelector("select").setAttribute("aria-label", "Content");
    state.querySelector("select").setAttribute("aria-label", "Status");
    filters.append(category, state);
    if (counts) filters.append(changes);
    const lookup = el("div","review-search"), search = el("input");
    lookup.setAttribute("role","search");
    search.type="search"; search.setAttribute("aria-label","Search by title or identifier");
    search.placeholder="Title or identifier"; search.value=initialQuery;
    let query=initialQuery;
    const doSearch = () => {
      const term = search.value.trim();
      search.setCustomValidity(Array.from(term).length > 160 ? "Use up to 160 characters." : "");
      if (search.reportValidity()) { query = term; void load(0); }
    };
    search.addEventListener("input",()=>search.setCustomValidity(""));
    const apply=button("Search",doSearch);
    search.addEventListener("keydown",e=>{if(e.key==="Enter"){e.preventDefault();doSearch();}});
    search.addEventListener("search",()=>{if(!search.value && query) doSearch();});
    lookup.append(search,apply);
    openDialog("Review content", scopeOf(domain), [filters,lookup,summary,results,pager], null, null);
    dialogOwner = domain;
    let ticket = 0;
    const active = () => dlg.open && filters.isConnected && current()?.domain.id === domain.id &&
      current().domain.revision === domain.revision;
    async function load(start, focusPage = false) {
      const run = ++ticket;
      const filter = category.querySelector("select").value, selected = state.querySelector("select").value;
      changes.hidden = selected !== "pending";
      const type = counts && !changes.hidden ? changes.querySelector("select").value : "";
      results.replaceChildren(); pager.replaceChildren(); summary.textContent = "Loading content…";
      try {
        const page = await call("review_domain_content", {domain_id:domain.id, expected_revision:domain.revision,
          status:selected, ...(filter !== "all" && {kind:filter}), ...(type && {change:type}), ...(query && {query}), offset:start, limit:8});
        if (!active() || run !== ticket) return;
        if (page.domain_id !== domain.id || page.revision !== domain.revision || (page.query || "") !== query || !Array.isArray(page.rows) ||
            page.offset !== start || page.limit !== 8 || !Number.isSafeInteger(page.total) || page.total < start + page.rows.length ||
            page.rows.some(row => !row.key || row.status !== selected ||
              (row.change === "deleted" ? row.content_sha256 !== null || !row.last_approved_sha256 : !row.content_sha256) ||
              (filter === "definition" ? !row.is_definition : filter !== "all" && filter !== row.category) ||
              (type && row.change !== type) || (row.domain_id && row.domain_id !== domain.id)))
          throw Error("The review results do not match this domain or revision.");
        const end = start + page.rows.length;
        summary.textContent = page.total ? (start + 1) + "–" + end + " of " + fmt.format(page.total) + " " + selected :
          (query ? "No " + selected + " titles or identifiers match “" + query + "”." : "No " + selected + " entries in this selection.");
        let focusTarget;
        for (const row of page.rows) {
          const card = el("article", "review-entry");
          card.append(el("span", "mono", row.category + (row.topic_id ? " · " + row.topic_id : "")),
            el("h3", "", row.label), el("p", "details", changeLabels[row.change] || approvalReasons[row.reason] || row.reason));
          const duplicate = page.rows.some(other=>other.key!==row.key && other.label===row.label);
          if (query || duplicate) card.append(el("p","mono",row.key));
          const back = () => openContentReview(filter,selected,start,type,row.key,query);
          const inspect = button("Inspect", () => { if (active()) inspectReviewEntry(domain,row,back,query); });
          inspect.setAttribute("aria-label","Inspect "+row.label+(duplicate ? " · "+row.key : ""));
          if (row.key === returnKey || (focusPage && !focusTarget)) focusTarget = inspect;
          card.append(inspect); results.append(card);
        }
        returnKey = null;
        if (start) pager.append(button("Previous entries", () => load(Math.max(0, start - 8), true)));
        if (end < page.total && end > start) pager.append(button("Next entries", () => load(end, true)));
        focusTarget?.focus();
      } catch (err) {
        if (active() && run === ticket) { summary.textContent = err.message || String(err); pager.append(button("Retry", () => load(start))); }
      }
    }
    filters.addEventListener("change", () => load(0));
    void load(offset);
  }
  function changedFields(row) {
    const fields = el("div", "review-changes");
    if (row.before_available === false && row.change !== "added")
      fields.append(el("p", "details", "The previous approved wording is unavailable."));
    for (const diff of row.changed_fields || []) {
      const block = el("details");
      const name = diff.field.replaceAll("_", " ");
      block.append(el("summary", "", name.charAt(0).toUpperCase() + name.slice(1)));
      for (const [label, value] of [["Before",diff.before],["After",diff.after]]) {
        if (value === undefined || value === null) continue;
        block.append(el("strong", "", label), typeof value === "object"
          ? el("pre", "", JSON.stringify(value, null, 2)) : el("p", "details", String(value)));
      }
      fields.append(block);
    }
    return fields;
  }
  function inspectReviewEntry(domain,row,back,query = "") {
    const detail = current();
    if (!detail || detail.domain.id !== domain.id || detail.domain.revision !== domain.revision) return;
    const pending = row.status === "pending";
    const content = [button("Back to review", back), el("p", "mono",
      [row.category, row.topic_id, pending ? "Pending" : "Approved", changeLabels[row.change]].filter(Boolean).join(" · "))];
    if (row.description) content.push(el("p", "proof-context", row.description));
    if (pending && row.change) content.push(changedFields(row));
    if (row.approved_revision != null) content.push(el("p", "details",
      ["Approved at revision " + row.approved_revision, row.reviewer, row.note].filter(Boolean).join(" · ")));
    const proofs = Array.isArray(row.evidence) ? row.evidence : row.evidence ? [row.evidence] : [];
    const sources = new Map(detail.items.filter(i => i.kind === "source").map(i => [i.id, i]));
    const returnHere = () => inspectReviewEntry(domain,row,back,query);
    const cited = new Set();
    for (const proof of proofs) {
      const source = sources.get(proof.source_id);
      if (!source) {
        content.push(el("strong", "", [proof.source_id,proof.locator].filter(Boolean).join(" · ")));
        if (proof.quote) content.push(el("blockquote", "proof-quote", proof.quote));
        continue;
      }
      cited.add(source.id);
      content.push(el("strong", "", [source.title, proof.locator].filter(Boolean).join(" · ")));
      if (proof.quote) content.push(el("blockquote", "proof-quote", proof.quote));
      if (proof.sha256 || source.document?.sha256) content.push(button("Read source · " + source.title,
        () => readDocument(source, proof.sha256 || source.document.sha256, 0, returnHere, "Back to entry", true)));
    }
    for (const id of row.source_ids || []) {
      const source = sources.get(id);
      if (cited.has(id) || !source) continue;
      if (source.document?.sha256) content.push(button("Read source · " + source.title,
        () => readDocument(source, source.document.sha256, 0, returnHere, "Back to entry", true)));
      else content.push(el("p", "details", source.title));
    }
    if (pending) content.push(field("reviewer", "Reviewer (optional)", {limit:256}),
      field("note", "Review note (optional)", {type:"textarea", limit:4096}));
    const verifyScope = () => {
      if (current()?.domain.id !== domain.id || current().domain.revision !== domain.revision)
        throw Error("This domain changed. Open the current revision before approving.");
    };
    openDialog(row.label, scopeOf(domain), content, pending ? "Preview approval" : null, pending ? async input => {
      verifyScope();
      const proposal = await call("preview_domain_approval", {domain_id:domain.id, expected_revision:domain.revision,
        keys:[row.key], reviewer:input.reviewer, note:input.note});
      verifyScope();
      if (proposal.domain_id !== domain.id || proposal.expected_revision !== domain.revision ||
          !proposal.proposal_id || proposal.selected_count !== 1 || proposal.changes?.[0]?.key !== row.key ||
          proposal.changes[0].content_sha256 !== row.content_sha256 ||
          (row.change && proposal.changes[0].change !== row.change))
        throw Error("This proposal does not match the selected content.");
      const preview = [el("h3", "", row.label), el("p", "details",
        row.change === "deleted" ? "Approve removal of this entry" : "Pending → Approved")];
      if (row.change === "modified") preview.push(changedFields(row));
      if (row.description) preview.push(el("p", "proof-context", row.description));
      if (input.reviewer || input.note) preview.push(el("p", "details", [input.reviewer, input.note].filter(Boolean).join(" · ")));
      openDialog("Approve content", scopeOf(domain), preview, "Approve item", async () => {
        verifyScope();
        const receipt = await call("apply_domain_approval", {domain_id:domain.id, expected_revision:domain.revision,
          proposal_id:proposal.proposal_id});
        verifyScope();
        if (receipt.domain_id !== domain.id || receipt.proposal_id !== proposal.proposal_id ||
            receipt.approved_count !== 1 || !Number.isSafeInteger(receipt.applied_revision))
          throw Error("The approval receipt does not match this proposal.");
        const updated = await call("open_domain", {domain_id:domain.id});
        verifyScope();
        if (updated.domain?.revision < receipt.applied_revision) throw Error("Refresh to see the approved revision.");
        applyDetail(updated, true);
        if (row.change === "deleted") openContentReview("all","pending",0,"deleted",null,query);
        else openContentReview(row.is_context ? "context" : row.is_definition ? "definition" : "all","approved",0,"",null,query);
        message(row.label + " approved at revision " + receipt.applied_revision + ".");
      });
      dialogOwner = domain;
    } : null);
    dialogOwner = domain;
  }
  function glossaryLookup(detail, initialQuery = model.search || "", initialOffset = 0, returnTerm = null, historical = false, returnProof = null) {
    const domain = detail.domain, size = 5;
    const form = el("div", "filters"), input = el("input"), submit = el("button", "button", "Look up");
    form.setAttribute("role", "search");
    input.type = "search";
    input.required = true;
    input.maxLength = 512;
    input.value = initialQuery;
    input.placeholder = "Name or abbreviation";
    input.setAttribute("aria-label", "Glossary name or abbreviation");
    submit.type = "button";
    form.append(input, submit);
    const results = el("div", "fields"), summary = el("p", "details"), pages = el("div", "actions");
    summary.setAttribute("role", "status");
    openDialog("Look up a glossary term", scopeOf(domain), [form, summary, results, pages], null, null);
    dialogOwner = domain;
    let sequence = 0;
    const live = () => dlg.open && form.isConnected && current()?.domain.id === domain.id &&
      current()?.domain.revision === domain.revision;
    const sources = new Map(detail.items.filter(i => i.kind === "source").map(i => [i.id, i]));
    function cite(container, caption, evidence, row, kind, back) {
      const source = sources.get(evidence.source_id);
      const scoped = Object.hasOwn(evidence,"passage_status");
      if ((!scoped && (evidence.read_domain_document || evidence.domain_id!=null && evidence.domain_id!==domain.id ||
          evidence.term_id!=null && evidence.term_id!==row.id || evidence.domain_revision!=null && evidence.domain_revision!==domain.revision)) ||
          scoped && (!source || evidence.domain_id!==domain.id || evidence.domain_revision!==domain.revision ||
          evidence.term_id!==row.id || evidence.citation_kind!==kind ||
          !/^[0-9a-f]{64}$/.test(evidence.sha256) || !evidence.locator || typeof evidence.quote!=="string" ||
          !["current","historical_verified","ambiguous_quotation","quotation_exceeds_page_limit"].includes(evidence.passage_status) ||
          (evidence.read_domain_document && (!matchesPassage(domain,evidence) ||
            evidence.read_domain_document.expected_revision!==domain.revision ||
            !["current","historical_verified"].includes(evidence.passage_status)))))
        throw Error("The returned citation does not match this glossary entry.");
      container.append(el("strong", "", caption), el("span", "mono", (source?.title || evidence.source_id) + " · " + evidence.locator),
        el("blockquote", "proof-quote", evidence.quote));
      if(evidence.source_is_current===false)
        container.append(el("span","details","Historical source version · a newer capture is available."));
      if (source && (source.document || scoped && evidence.read_domain_document)) {
        if (scoped && evidence.read_domain_document) {
          const label=kind==="alias" ? "Open abbreviation passage" : "Open definition passage";
          container.append(button(label, () => {
            if(live()) void openCitedPassage(domain,source,{...evidence,question:caption+" · "+row.preferred_label},back);
          }));
        } else {
          if (scoped && evidence.passage_status==="ambiguous_quotation")
            container.append(el("span","details","The quotation occurs more than once in this passage."));
          container.append(button("Read cited document", () => {
            if (live()) readDocument(source,evidence.sha256,0,back,"Back to glossary",scoped);
          }));
        }
      }
    }
    async function load(query, offset) {
      const token = ++sequence;
      results.replaceChildren();
      pages.replaceChildren();
      summary.textContent = "Looking up “" + query + "”…";
      try {
        const data = await call("lookup_domain_glossary", {domain_id:domain.id, expected_revision:domain.revision,
          query, offset, limit:size, ...(historical && {include_historical:true})});
        if (!live() || token !== sequence) return;
        if (data.domain_id !== domain.id || data.domain_revision !== domain.revision || data.query !== query ||
            data.offset !== offset || !Array.isArray(data.rows) || data.rows.some(row => row.domain_id !== domain.id || row.kind !== "glossary"))
          throw Error("The returned glossary does not match the selected domain and revision.");
        summary.textContent = data.total ? counted(data.total, "matching term") + " · " +
          (data.resolution === "ambiguous" ? "Multiple cited meanings" : data.verified_total === 1 ? "One cited meaning" : "No verified definition") :
          "No registered name or abbreviation matches “" + query + "”.";
        let restored=null;
        for (const row of data.rows) {
          const entry = el("section", "fields");
          if(row.id===returnTerm) { entry.tabIndex=-1; restored=entry; }
          const back=()=>glossaryLookup(detail,query,offset,row.id,historical);
          entry.append(el("h3", "", row.preferred_label), el("p", "proof-context", row.definition));
          if (row.definition_status === "verbatim" && row.definition_citation) {
            cite(entry, "Definition source", row.definition_citation,row,"definition",back);
          } else {
            entry.append(el("span", "details", row.definition_status === "uncited" ? "No citation registered" :
              "Definition evidence · " + row.definition_status.replaceAll("_", " ")));
          }
          if (row.alias?.basis === "cited_pair" && row.alias.citation)
            cite(entry, "Source for the abbreviation", row.alias.citation,row,"alias",back);
          else if (row.alias) entry.append(el("span", "details", "Abbreviation registered in the editorial glossary"));
          const claims = new Map(), questionCounts = new Map();
          for (const proof of row.supporting_passages || []) {
            if (!claims.has(proof.claim_id)) {
              claims.set(proof.claim_id, []);
              questionCounts.set(proof.question, (questionCounts.get(proof.question) || 0) + 1);
            }
            claims.get(proof.claim_id).push(proof);
          }
          for (const [claimId, passages] of claims) {
            const question = passages[0].question;
            const label = questionCounts.get(question) > 1 ? question + " · " + claimId : question;
            const group = el("section", "fields");
            group.setAttribute("aria-label", label);
            group.append(el("strong", "", label));
            for (const proof of passages) {
              const source = sources.get(proof.source_id);
              if (!source || proof.domain_id !== domain.id || proof.term_id !== row.id || !matchesPassage(domain,proof) ||
                  (proof.read_domain_document.expected_revision!=null && proof.read_domain_document.expected_revision!==domain.revision))
                throw Error("A supporting passage could not be verified for this term.");
              const card = el("div", "fields");
              const sourceLabel = source.title + " · " + proof.locator;
              card.append(el("span", "mono", sourceLabel));
              if(proof.version_status==="historical_verified") card.append(el("span","details","Historical source version"));
              const returnHere = () => glossaryLookup(detail, query, offset, row.id, historical, proof);
              const open = button("Open cited passage", () => {
                if (live()) void openCitedPassage(domain, source, proof, returnHere);
              });
              open.setAttribute("aria-description", sourceLabel);
              if (row.id === returnTerm && returnProof && ["claim_id","source_id","sha256","locator","quote"].every(key=>proof[key]===returnProof[key]))
                restored=open;
              card.append(open);
              group.append(card);
            }
            entry.append(group);
          }
          if (row.review_issues?.length) {
            const issues = el("details"), list = el("ul");
            issues.append(el("summary", "", "Supporting evidence awaiting review (" + row.review_issues.length + ")"), list);
            for (const issue of row.review_issues) {
              if (issue.term_id !== row.id) throw Error("The review finding belongs to another term.");
              const reason = issue.reason === "historical_verified" ? "Source has a newer version" :
                issue.reason.replaceAll("_", " ");
              list.append(el("li", "details", issue.claim_id + " · " + reason +
                (issue.locator ? " · " + issue.locator : "")));
            }
            entry.append(issues);
          }
          results.append(entry);
        }
        if(historical || data.rows.some(row=>row.review_issues?.some(issue=>issue.reason==="historical_verified")))
          pages.append(button(historical?"Show current supporting evidence":"Include historical supporting evidence",()=>{
            if(live()) glossaryLookup(detail,query,offset,null,!historical);
          }));
        if (offset) pages.append(button("Previous terms", () => load(query, Math.max(0, offset - size))));
        if (data.next_offset != null) {
          if (data.next_offset !== offset + data.rows.length || data.next_offset <= offset)
            throw Error("The glossary returned inconsistent pagination.");
          pages.append(button("Next terms", () => load(query, data.next_offset)));
        }
        if(restored) { restored.focus(); returnTerm=null; }
      } catch (error) {
        if (!live() || token !== sequence) return;
        results.replaceChildren();
        pages.replaceChildren();
        summary.textContent = error.message || String(error);
      }
    }
    const search = () => {
      const query = input.value.trim();
      if (query && live()) void load(query, 0);
    };
    submit.addEventListener("click", search);
    input.addEventListener("keydown", event => {
      if (event.key !== "Enter" || event.isComposing) return;
      event.preventDefault();
      search();
    });
    if (input.value.trim()) void load(input.value.trim(), initialOffset);
    input.focus();
  }
  function matchesPassage(domain, proof) {
    const r=proof.read_domain_document;
    return r && r.domain_id===domain.id && r.source_id===proof.source_id && r.sha256===proof.sha256 &&
      /^[0-9a-f]{64}$/.test(proof.sha256) && typeof proof.quote==="string" && !!proof.quote.trim() &&
      !!proof.locator && Number.isSafeInteger(r.offset) && r.offset>=0 &&
      r.limit===Array.from(proof.quote).length && r.limit<=16000;
  }
  async function openCitedPassage(domain, source, proof, back, graph = null) {
    const area = el("div", "fields");
    area.setAttribute("aria-live", "polite");
    area.append(el("p", "details", "Reading the cited passage…"));
    const backLabel=graph?.backLabel || (graph ? "Back to graph" : "Back to glossary");
    const title = graph?.title || (graph ? (graph.concept ? "Cited concept passage" : "Cited relationship passage") : proof.question);
    openDialog(title, graph?.scope || scopeOf(domain), [button(backLabel, back), area], null, null);
    dialogOwner = domain;
    const live = () => dlg.open && area.isConnected && current()?.domain.id === domain.id &&
      current()?.domain.revision === domain.revision;
    try {
      const request = proof.read_domain_document;
      const pinRevision = !!graph || request.expected_revision!==undefined;
      const data = await call("read_domain_document", {domain_id:domain.id, source_id:source.id,
        sha256:proof.sha256, offset:request.offset, limit:request.limit,
        ...(pinRevision && {expected_revision:domain.revision})});
      if (!live()) return;
      const span = data.passages?.[0];
      if (data.domain_id !== domain.id || (pinRevision && data.domain_revision!==domain.revision) || data.document?.source_id !== source.id ||
          data.document.sha256 !== proof.sha256 || data.passages?.length !== 1 ||
          span?.locator !== proof.locator || span.offset !== request.offset || span.text !== proof.quote)
        throw Error("The saved passage no longer matches the reviewed citation.");
      area.replaceChildren(...(graph ? [el("p","details",graph.assertion)] : []),
        el("strong", "", data.document.title || source.title),
        ...(!graph && (proof.passage_status==="historical_verified" || proof.version_status==="historical_verified") ?
          [el("span","details","Historical source version")] : []),
        el("span","mono",data.document.url || source.id), el("span", "mono", span.locator),
        el("blockquote", "proof-quote", span.text), button("Read in context", () => {
          if (live()) readDocument(source, proof.sha256, Math.max(0, span.offset - 300), back,backLabel,pinRevision);
        }));
      if (!graph && host.canAskChat?.()) {
        const review = button("Review this citation in chat", async () => {
          if (!live()) return;
          review.disabled = true;
          try {
            const scope = {domain_id:domain.id, expected_revision:domain.revision, term_id:proof.term_id,
              ...(proof.claim_id && {claim_id:proof.claim_id}), ...(proof.citation_kind && {citation_kind:proof.citation_kind}),
              source_id:source.id, sha256:proof.sha256, locator:proof.locator};
            await host.askChat("Review the glossary definition and its supporting passage for " +
              JSON.stringify(scope) + ". Cite the saved text and propose any wording change for review.");
            if (live()) review.textContent = "Review requested in this conversation";
          } catch (err) {
            if (live()) {
              area.append(el("p", "error", err.message || String(err)));
              review.disabled = false;
            }
          }
        });
        area.append(review);
      }
    } catch (err) {
      if (live()) area.replaceChildren(el("p", "error", err.message || String(err)));
    }
  }
  function readDocument(source, version = source.document?.sha256, start = 0, back = null, backLabel="Back to glossary", pinRevision=false, selection=null) {
    const domain = current()?.domain;
    if (!domain || source.domain_id !== domain.id || !version) return;
    const area = el("div", "fields"), nav = el("div", "actions");
    const pageSize = 3000;
    const fields = back ? [button(backLabel, back), area, nav] : [area, nav];
    openDialog(source.title, scopeOf(domain), fields, null, null);
    if (back) dialogOwner = domain;
    async function load(offset) {
      area.replaceChildren(el("p", "details", "Reading document passages…"));
      nav.replaceChildren();
      try {
        const selectedWindow = selection && offset === start;
        const limit = selectedWindow ? selection.read_domain_document.limit : pageSize;
        const result = await call("read_domain_document", {domain_id:domain.id, source_id:source.id,
          sha256:version, offset, limit, ...(pinRevision && {expected_revision:domain.revision})});
        if (!area.isConnected || !dlg.open || model.selected !== domain.id) return;
        if (result.domain_id !== domain.id || (pinRevision && result.domain_revision !== domain.revision) || result.document?.source_id !== source.id ||
            result.document.sha256 !== version || !Array.isArray(result.passages))
          throw Error("The returned document does not match the requested source.");
        area.replaceChildren(el("span", "mono", result.document.url || source.reference));
        let mark;
        for (const p of result.passages) {
          const paragraph=el("p","proof-context",p.text);
          if (selectedWindow && p.locator===selection.locator && p.offset<=selection.excerpt_offset) {
            // The catalog counts Unicode code points. JavaScript string offsets count UTF-16 units.
            const chars=Array.from(p.text), i=selection.excerpt_offset-p.offset;
            const wanted=Array.from(selection.excerpt).slice(0,chars.length-i);
            if (i>=0 && i<chars.length && wanted.length && wanted.join("")===chars.slice(i,i+wanted.length).join("")) {
              mark=el("mark","",wanted.join(""));
              paragraph.replaceChildren(document.createTextNode(chars.slice(0,i).join("")),mark,
                document.createTextNode(chars.slice(i+wanted.length).join("")));
            }
          }
          area.append(el("strong","mono",p.locator),paragraph);
        }
        if (selectedWindow && selection.excerpt && !mark)
          throw Error("The source text does not match the selected passage at its pinned character offset.");
        const status = el("span", "mono", start ? "From character " + (offset + 1) : "Page " + (Math.floor(offset / pageSize) + 1));
        const previous = button("Previous page", () => load(Math.max(0, offset - pageSize)));
        const next = button("Next page", () => load(result.next_offset));
        previous.disabled = !offset;
        next.disabled = result.next_offset == null;
        nav.append(previous, status, next);
        $("fields").scrollTop = 0;
        mark?.scrollIntoView({block:"nearest"});
      } catch (err) {
        if (!area.isConnected || !dlg.open || model.selected !== domain.id) return;
        area.replaceChildren(el("p", "error", err.message || String(err)));
        nav.append(button("Try reading again", () => load(offset)));
      }
    }
    void load(start);
  }
  function evidenceDialog(item, source, returnFeature) {
    const scope = current();
    if (!scope || source.domain_id !== scope.domain.id || item.domain_id !== scope.domain.id) return;
    const fields = [el("p", "proof-context", item.description)];
    if (returnFeature)
      fields.unshift(button("Back to comparison", () => compareFeatures(returnFeature)));
    if (item.evidence) {
      fields.push(el("strong", "", source.title), el("span", "mono", item.evidence.locator),
        el("blockquote", "proof-quote", item.evidence.quote));
      const target = scope.items.find((x) => x.kind === item.kind && x.id === item.evidence.target_id);
      if (target && ["is_a", "broader"].includes(item.evidence.relation)) {
        const relation = item.assessment ? "Feature" :
          item.evidence.relation === "is_a" ? "Subclass of" : "Parent category";
        fields.push(el("p", "", relation + " · " + target.title));
      }
    }
    if (source.document)
      fields.push(button("Read saved document", () => readDocument(source, item.evidence?.sha256)));
    const url = safeLink(source.reference);
    if (url) {
      const link = el("a", "", "Open original document");
      link.href = url;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      if (host.canOpenLinks?.()) link.addEventListener("click", (event) => {
        event.preventDefault();
        host.openLink(url).catch(error => { $("dialog-error").textContent = error.message; });
      });
      fields.push(link);
    }
    openDialog(item.title, scopeOf(scope.domain), fields, null, null);
  }
  function renderEvidence(target, note) {
    const scope = current();
    if (!scope) {
      target.append(el("p", "empty", "Opening selected domain…"));
      return;
    }
    const concepts = scope.items.filter((item) => proofKinds[item.kind] && item.evidence?.source_id);
    const documents = scope.items.filter((source) => source.kind === "source" &&
      (source.document || concepts.some((item) => item.evidence.source_id === source.id)));
    const controls = el("div", "proof-controls");
    controls.append(scopedPicker("Domain shown in graph", model.domains, scope.domain.id, selectDomain, domainChoiceLabel),
      scopedPicker("Relationships", [
        { id: "documents", title: "Documents and concepts" },
        { id: "ontology", title: "Ontology classes" },
        { id: "taxonomy", title: "Taxonomy hierarchy" },
      ], model.proofView, (view) => {
        model.proofView = view; model.proofPage = 0; model.conceptParent = null;
        renderMap(); target.querySelectorAll("select")[1]?.focus({ preventScroll: true });
      }));
    target.append(controls);
    if (model.proofView !== "documents") {
      const kind = model.proofView;
      const relation = kind === "ontology" ? "is_a" : "broader";
      const candidates = concepts.filter((i) => i.kind === kind);
      const parents = candidates.filter((i) => candidates.some((child) =>
        child.evidence.relation === relation && child.evidence.target_id === i.id));
      if (!parents.length) {
        target.append(el("p", "empty", "This domain has no documented relationships of this type yet."));
        return;
      }
      const parent = parents.find((i) => i.id === model.conceptParent) || parents[0];
      const children = candidates.filter((i) => i.evidence.relation === relation && i.evidence.target_id === parent.id);
      controls.append(scopedPicker(kind === "ontology" ? "Parent class" : "Parent category",
        parents, parent.id, (id) => {
          model.conceptParent = id; model.proofPage = 0;
          renderMap(); target.querySelectorAll("select")[2]?.focus({ preventScroll: true });
        }));
      const openProof = (item) => {
        const source = documents.find((doc) => doc.id === item.evidence.source_id);
        if (source) evidenceDialog(item, source);
      };
      drawEvidence(target, note, parent, kind === "ontology" ? "Parent class" : "Parent category",
        children, () => kind === "ontology" ? "Subclass" : "Subcategory", openProof, openProof);
      return;
    }
    if (!documents.length) {
      target.append(el("p", "empty", "This domain has no documents with extracted passages yet."));
      return;
    }
    const source = documents.find((x) => x.id === model.proofSource) ||
      documents.find((doc) => concepts.some((i) => i.evidence.source_id === doc.id)) || documents[0];
    const filtered = concepts.filter((i) => i.evidence.source_id === source.id &&
      (!model.proofKind || model.proofKind === i.kind));
    controls.append(scopedPicker("Source document", documents, source.id, (id) => {
      model.proofSource = id; model.proofPage = 0;
      renderMap(); target.querySelectorAll("select")[2]?.focus({ preventScroll: true });
    }), scopedPicker("Concept type", [{ id: "", title: "All" },
      ...Object.entries(proofKinds).map(([id, title]) => ({ id, title }))], model.proofKind, (kind) => {
      model.proofKind = kind; model.proofPage = 0;
      renderMap(); target.querySelectorAll("select")[3]?.focus({ preventScroll: true });
    }));
    if (!filtered.length) {
      target.append(el("p", "empty", "This document has no concepts of the selected type."));
      return;
    }
    drawEvidence(target, note, source, "Source document", filtered, (i) => proofKinds[i.kind],
      readDocument, (i) => evidenceDialog(i, source));
  }
  function drawEvidence(target, note, origin, originType, concepts, labelOf, openRoot, openConcept) {
    const graph = el("div", "proof-network");
    graph.setAttribute("role", "group");
    graph.setAttribute("aria-label", "Relationships for " + origin.title);
    const root = button("", () => openRoot(origin), { cls: "proof-root" });
    root.append(el("small", "", originType), el("strong", "", origin.title));
    const branches = el("ul", "proof-branches");
    const pageSize = 4, pages = Math.ceil(concepts.length / pageSize);
    model.proofPage = Math.min(model.proofPage, pages - 1);
    for (const item of concepts.slice(model.proofPage * pageSize, (model.proofPage + 1) * pageSize)) {
      const branch = el("li");
      const node = button("", () => openConcept(item));
      node.dataset.kind = item.kind;
      node.dataset.itemId = item.id;
      node.append(el("small", "", labelOf(item)), el("strong", "", item.title));
      branch.append(node); branches.append(branch);
    }
    graph.append(root, branches); target.append(graph);
    note.className = "inline";
    note.append(el("span", "", counted(concepts.length, "concept")));
    if (pages > 1) {
      const prev = button("Previous", () => { model.proofPage--; renderMap(); });
      prev.disabled = model.proofPage === 0;
      const next = button("Next", () => { model.proofPage++; renderMap(); });
      next.disabled = model.proofPage + 1 === pages;
      note.append(prev, el("span", "mono", (model.proofPage + 1) + " / " + pages), next);
    }
  }
  function domainChoiceLabel(d) {
    const repeated = model.domains.some(other => other.id !== d.id && other.title === d.title);
    return [d.title, repeated && d.id, homeLabel(d)].filter(Boolean).join(" · ");
  }
  function scopedPicker(label, records, selected, onChange, labelFor = row => row.title) {
    const field = el("label", "", label);
    const select = el("select");
    select.setAttribute("aria-label", label);
    for (const record of records) {
      const option = el("option", "", labelFor(record));
      option.value = record.id;
      select.append(option);
    }
    select.value = selected;
    select.addEventListener("change", () => onChange(select.value));
    field.append(select);
    return field;
  }
  async function openCollection(domain, kind) {
    if (domain.id !== model.selected) await selectDomain(domain.id);
    if (current()?.domain.id === domain.id) changeTab(kind);
  }
  function renderComparison() {
    const box = $("comparison");
    const active = model.domains.find((d) => d.id === model.selected);
    box.replaceChildren(el("h2", "", "Compare domains"));
    if (!active) {
      box.append(el("p", "details", "Open a domain to see its counts."));
      return;
    }
    const peer = comparisonPeer();
    if (peer) box.append(scopedPicker("Compare with",
      model.domains.filter((d) => d.id !== active.id), peer.id, (id) => {
        model.peer = id;
        model.pairOnly = model.domains.length > 2;
        renderMap();
        renderComparison();
        box.querySelector("select")?.focus({ preventScroll: true });
      }, domainChoiceLabel));
    const table = el("table");
    table.setAttribute("aria-label", "Inventory by domain");
    const owners = peer ? [active, peer] : [active];
    const scopes = el("dl", "comparison-scopes");
    scopes.setAttribute("aria-label", "Domain identities");
    for (const owner of owners) {
      const label = owner === active ? "Selected" : "Compared";
      const entry = el("dd"), saved = snapshotRevision(owner);
      entry.append(el("strong", "", owner.title), el("span", "", owner.id + (owner.project ? " · " + homeLabel(owner) : "")),
        el("span", "", "Workspace r" + owner.revision + (saved ? " · Google r" + saved : "")));
      scopes.append(el("dt", "", label), entry);
    }
    box.append(scopes);
    const header = table.createTHead().insertRow();
    const category = el("th", "", "Category");
    category.scope = "col";
    header.append(category);
    for (const owner of owners) {
      const cell = el("th", owner === active ? "selected-cell" : "", owner === active ? "Selected" : "Compared");
      cell.scope = "col";
      cell.title = [owner.id, homeLabel(owner)].filter(Boolean).join(" · ");
      header.append(cell);
    }
    const body = table.createTBody();
    for (const [kind, label] of Object.entries(inventoryLabels)) {
      const row = body.insertRow();
      row.dataset.kind = kind;
      const heading = el("th", "", label);
      heading.scope = "row";
      row.append(heading);
      for (const owner of owners) {
        const td = row.insertCell();
        td.dataset.owner = owner.id;
        if (owner === active) td.className = "selected-cell";
        const count = owner.counts?.[kind];
        if (!Number.isInteger(count)) {
          td.textContent = "—";
          continue;
        }
        const b = button(fmt.format(count), () => openCollection(owner, kind), { cls: "number" });
        const sameTitle = owners.some(d => d.id !== owner.id && d.title === owner.title);
        const ownerLabel = sameTitle ? domainChoiceLabel(owner) : owner.title;
        b.setAttribute("aria-label", ownerLabel + " · " + label + " · " + fmt.format(count));
        td.append(b);
      }
    }
    box.append(table);
    if (peer && model.domains.length > 2 && model.mode === "map") {
      const filter = el("label", "pair-filter");
      const check = el("input");
      check.type = "checkbox";
      check.checked = model.pairOnly;
      check.addEventListener("change", () => {
        model.pairOnly = check.checked;
        model.page = Math.floor(model.domains.findIndex((d) => d.id === active.id) / 4);
        renderMap();
      });
      filter.append(check, document.createTextNode("Show only this pair on the map"));
      box.append(filter);
    }
  }
  function changeTab(kind) {
    if (!categories[kind]) return;
    model.tab = kind;
    model.search = "";
    renderSections();
    if (kind === "capabilities" && !model.caps) getCaps();
    const active = $("tabs").querySelector('[aria-pressed="true"]');
    if (active) active.scrollIntoView({ block: "nearest", inline: "nearest" });
  }
  async function getCaps() {
    try {
      const value = await call("catalog_capabilities");
      if (!Array.isArray(value.capabilities))
        throw Error("The capability catalog could not be read.");
      model.caps = value.capabilities;
      if (model.tab === "capabilities") renderSections();
    } catch (err) {
      notifyError(err);
    }
  }
  function safeLink(url) {
    try {
      const u = new URL(url);
      return u.protocol === "https:" ? u.href : null;
    } catch {
      return null;
    }
  }
  function inspectJson(container, label, value) {
    const d = el("details");
    d.append(
      el("summary", "", label),
      el("pre", "", JSON.stringify(value, null, 2)),
    );
    container.append(d);
  }
  function dataRow(heading, body, kind) {
    const row = el("div", "row"),
      main = el("div", "row-main"),
      title = el("div", "source-title");
    const mark = el("span", "node-icon");
    mark.append(icon(kind));
    title.append(mark, el("span", "", heading));
    main.append(title);
    if (body) main.append(el("p", "row-info", body));
    row.append(main);
    const acts = el("div", "actions");
    row.append(acts);
    return { row, main, acts };
  }
  function addWrite(container, label, fn, options = {}) {
    const b = button(label, fn, options);
    b.dataset.write = "";
    b.disabled = model.busy || !current();
    container.append(b);
    return b;
  }
  function reviewSourcePassages(source, topics) {
    const d = current()?.domain;
    if (!d || d.id !== source.domain_id) return;
    const active = () => current()?.domain.id === d.id && current()?.domain.revision === d.revision;
    const choice = field("passage-topic","Ontology topic",{type:"select",required:true,choices:[
      ...(topics.length>1 ? [["","Choose a topic"]] : []),
      ...topics.map(t=>[t.topic_id,(t.title || t.topic_id)+" · r"+t.analysis_revision]),
    ],value:topics.length===1 ? topics[0].topic_id : ""});
    const start = async id => {
      const topic=topics.find(t=>t.topic_id===id);
      if (!active() || !topic) throw Error("Choose a topic from the selected domain.");
      const result=await call("read_domain_ontology",{domain_id:d.id,topic_id:id,view:"source",source_id:source.id,
        part:"concepts",revision:topic.analysis_revision,limit:1});
      if (!active() || (topics.length>1 && !choice.isConnected)) return;
      if (result.domain_id!==d.id || result.domain_revision!==d.revision || result.topic_id!==id ||
          result.analysis_revision!==topic.analysis_revision || result.source?.source_id!==source.id ||
          !/^[a-f0-9]{64}$/.test(result.source.sha256 || ""))
        throw Error("This topic has no matching captured version of the selected source.");
      openOntologyAnalysis(id,{view:"source",part:"passages",source_id:source.id,
        source_sha256:result.source.sha256,revision:topic.analysis_revision});
    };
    if (topics.length === 1) { void start(topics[0].topic_id).catch(err=>{if (active()) notifyError(err);}); return; }
    openDialog("Review topic passages",scopeOf(d),[el("h3","",source.title),choice],"Open passages",
      input=>start(input["passage-topic"]));
  }
  function renderItem(item) {
    const review = current()?.content_review;
    const entry = review?.domain_id === item.domain_id ? review.entries?.["record/" + item.kind + "/" + item.id] : null;
    const status = entry?.status === "pending" ? "Pending approval" : entry?.status === "approved" ? "Approved" : "";
    const r = dataRow(
      item.title,
      [item.subtype, item.id].filter(Boolean).join(" · "),
      item.kind,
    );
    if (status) r.main.append(el("span", "row-info", status));
    const info = el("details");
    info.append(el("summary", "", "View details"));
    if (item.description) info.append(el("p", "details", item.description));
    if (item.reference) {
      const http = safeLink(item.reference);
      if (http) {
        const a = el("a", "", "Open reference");
        a.href = http;
        a.target = "_blank";
        a.rel = "noopener noreferrer";
        info.append(a);
      } else info.append(el("p", "mono", item.reference));
    }
    if (item.operator_id) {
      const op = current().items.find(
        (i) => i.kind === "operator" && i.id === item.operator_id,
      );
      info.append(
        el("p", "details", "Operator · " + (op?.title || item.operator_id)),
      );
      if (op?.reference) info.append(el("p", "mono", op.reference));
    }
    if (item.access)
      info.append(el("p", "details", "Access request · " + item.access));
    if (item.document) {
      info.append(el("p", "mono", counted(item.document.passage_count, "passage")),
        button("Read saved document", () => readDocument(item)));
      const topics = current().ontology_topics?.filter(t => Number.isSafeInteger(t.analysis_revision));
      if (item.kind === "source" && topics?.length)
        r.acts.append(button("Review topic passages", () => reviewSourcePassages(item,topics)));
    }
    if (item.evidence?.source_id) {
      const source = current().items.find((i) => i.kind === "source" && i.id === item.evidence.source_id);
      if (source) info.append(button("View passage in " + source.title, () => evidenceDialog(item, source)));
    }
    if (info.childElementCount > 1) r.main.append(info);
    if (item.origin === "google") {
      if (item.kind === "source")
        r.acts.append(
          button("Remote context", () =>
            queryTool("Source context", "domain_context", {
              source_id: item.id,
            }),
          ),
          button("Read Google entry", () =>
            queryTool("Google Knowledge Catalog entry", "google_mcp_entry", {
              source_id: item.id,
              transport: "rest",
            }),
          ),
        );
    } else if (item.origin === "web") {
      addWrite(r.acts, "Assign operator", () => assignWebSource(item), { icon: "operator" });
    } else if (item.origin !== "semantic") {
      addWrite(r.acts, "Edit " + item.title, () => editItem(item), {
        cls: "icon-button",
        icon: "edit",
        iconOnly: true,
      });
      addWrite(r.acts, "Remove " + item.title, () => removeItem(item), {
        cls: "icon-button",
        icon: "remove",
        iconOnly: true,
      });
    }
    return r.row;
  }
  function assignWebSource(item) {
    const detail = current();
    if (!detail || item.domain_id !== detail.domain.id) return;
    const choices = detail.items.filter((i) => i.kind === "operator").map((i) => [i.id, i.title]);
    writeDialog("Assign operator to " + item.title, [
      field("operator_id", "Access operator", { type: "select", choices: [["", "Unassigned"], ...choices], value: item.operator_id }),
      field("access", "How to request access", { type: "textarea", value: item.access }),
    ], "Save assignment", "edit", ({ operator_id, access }) => ({ kind: "source", id: item.id, operator_id, access }));
  }
  function renderGovernance(detail, area, acts) {
    const d = detail.domain;
    const toolbar = el("div", "actions");
    addWrite(toolbar, "Update", editDomain, { icon: "edit" });
    addWrite(toolbar, "Review", reviewDomain);
    if (d.status === "reviewed")
      addWrite(toolbar, "Publish revision", publishDomain);
    if (d.binding) {
      addWrite(toolbar, "Sync with Google", syncDomain);
      toolbar.append(
        button("Remote context", () =>
          queryTool("Domain context", "domain_context", {}),
        ),
      );
    }
    if (d.published_revision) {
      toolbar.append(
        button("View publication", () =>
          queryTool("Published revision", "published_domain", {}),
        ),
      );
      toolbar.append(button("Download plugin", downloadPlugin));
    }
    toolbar.append(button("Prepare Google Cloud plan", () => prepareGooglePlan(d), { icon: "cloud" }));
    acts.append(toolbar);
    if (d.binding) area.append(el("p", "mono", d.binding));
    const history = Array.isArray(detail.history) ? detail.history.slice() : [];
    for (const h of history.sort((a, b) => b.revision - a.revision)) {
      const date = Date.parse(h.at);
      const when = Number.isFinite(date)
        ? new Date(date).toLocaleString("en")
        : h.at;
      const r = dataRow(actions[h.action] || h.action, when, "clock");
      r.acts.append(el("span", "mono", "rev. " + h.revision));
      if (h.note) r.main.append(el("p", "row-info", h.note));
      area.append(r.row);
    }
    if (!history.length)
      area.append(el("p", "empty", "No revisions recorded yet."));
    return history.length;
  }
  function renderCapabilities(area, acts) {
    const caps = model.caps;
    if (!caps) {
      area.append(el("p", "empty", "Loading capabilities…"));
      acts.append(button("Refresh capabilities", getCaps));
      return 0;
    }
    const modes = {
      live: "Live query",
      handoff: "External workflow",
      runtime: "Local CLI",
    };
    let shown = 0,
      needsBinding = false;
    for (const c of caps) {
      const chatReads = Object.entries(c)
        .filter(([field, name]) => (field === "read_tool" || field.endsWith("_read_tool")) && typeof name === "string")
        .map(([, name]) => name);
      if (
        !matches(c, model.search, chatReads) ||
        (model.capabilityHost &&
          !c.host?.split(" / ").includes(model.capabilityHost)) ||
        (model.capabilityStage && c.stage !== model.capabilityStage)
      )
        continue;
      const r = dataRow(
        c.title || c.id,
        c.description || c.mode,
        "capabilities",
      );
      r.main.append(
        el(
          "p",
          "row-info",
          [modes[c.mode] || c.mode, c.host].filter(Boolean).join(" · "),
        ),
      );
      if (chatReads.length) {
        const reads = el("p", "row-info");
        reads.append(el("strong", "", "Read in this chat via Google REST"));
        for (const name of chatReads) reads.append(" · ", el("code", "", name));
        r.main.append(reads);
      }
      if (c.tools?.length) {
        const tools = el("details");
        let label = "Google API methods";
        if (c.mode === "handoff") label = "External operator tools";
        if (c.mode === "runtime") label = "CLI commands";
        tools.append(
          el("summary", "", label),
          el("pre", "", c.tools.join("\n")),
        );
        r.main.append(tools);
      }
      shown++;
      if (c.stage) r.acts.append(el("span", "cap-status", c.stage));
      if (c.url && safeLink(c.url)) {
        const a = el("a", "", "Reference");
        a.href = safeLink(c.url);
        a.target = "_blank";
        a.rel = "noopener noreferrer";
        r.acts.append(a);
      }
      if (c.can_prepare || c.mode === "handoff") {
        if (current()?.domain.binding)
          r.acts.append(button("Prepare skill", () => prepareSkill(c)));
        else needsBinding = true;
      } else if (c.mode === "live" && current()?.domain.binding) {
        if (c.id === "data-domains")
          r.acts.append(
            button("Query domain", () =>
              queryTool("Domain context", "domain_context", {}),
            ),
          );
        if (c.id === "domain-discovery")
          addWrite(r.acts, "Sync sources", syncDomain);
        if (c.id === "lookup-context")
          r.acts.append(button("View sources", () => changeTab("source")));
      }
      area.append(r.row);
    }
    if (needsBinding)
      area.prepend(
        el(
          "p",
          "details",
          "Link this domain to Google in Governance to prepare capability inputs.",
        ),
      );
    if (!shown)
      area.append(
        el("p", "empty", "No capabilities match your search."),
      );
    return shown;
  }
  function matches(item, search, additionalTerms = []) {
    const fold = (s) =>
      String(s || "")
        .normalize("NFD")
        .replace(/[\u0300-\u036f]/g, "")
        .toLocaleLowerCase("en");
    return (
      !search ||
      [
        item.title,
        item.id,
        item.description,
        item.subtype,
        item.stage,
        item.mode,
        item.host,
        ...additionalTerms,
      ].some((v) => fold(v).includes(fold(search)))
    );
  }
  function renderSections() {
    $("category-picker").value = model.tab;
    const nav = $("tabs");
    nav.replaceChildren();
    for (const [id, [label]] of Object.entries(categories)) {
      const b = button(label, () => changeTab(id), { cls: "tab", icon: id });
      b.setAttribute("aria-pressed", String(id === model.tab));
      nav.append(b);
    }
    const [category, singular] = categories[model.tab],
      area = $("rows"),
      acts = $("section-actions"),
      detail = current();
    area.replaceChildren();
    acts.replaceChildren();
    $("section-name").textContent = category;
    const owner = $("record-owner");
    owner.hidden = !detail || model.tab === "capabilities";
    owner.textContent = owner.hidden ? "" : "Domain · " + detail.domain.title;
    owner.title = owner.hidden ? "" : detail.domain.id;
    if (model.tab !== "capabilities" && !detail) {
      $("record-count").textContent = "—";
      area.append(
        el("p", "empty", "Select a domain to see its contents."),
      );
      return;
    }
    if (model.tab === "governance") {
      $("record-count").textContent = renderGovernance(detail, area, acts);
      return;
    }
    const items = detail?.items.filter((i) => i.kind === model.tab) || [];
    if (model.tab === "capabilities" || items.length > 4 || model.search) {
      const label = el("label", "filters"),
        input = el("input");
      input.type = "search";
      input.placeholder = "Filter " + category.toLowerCase();
      input.setAttribute("aria-label", input.placeholder);
      input.value = model.search;
      input.addEventListener("input", () => {
        model.search = input.value;
        const fresh = $("rows");
        fresh.replaceChildren();
        if (model.tab === "capabilities")
          $("record-count").textContent = renderCapabilities(fresh, el("div"));
        else paintItems(fresh, items, singular);
      });
      label.append(input);
      acts.append(label);
    }
    if (model.tab === "capabilities") {
      for (const [key, label, options] of [
        ["capabilityHost", "All operator hosts", ["Codex", "Cloud"]],
        [
          "capabilityStage",
          "All stages",
          [...new Set((model.caps || []).map((c) => c.stage))],
        ],
      ]) {
        const select = el("select", "cap-filter");
        select.setAttribute("aria-label", label);
        const all = el("option", "", label);
        all.value = "";
        select.append(all);
        options.forEach((option) => {
          const o = el("option", "", option);
          o.value = option;
          select.append(o);
        });
        select.value = model[key];
        select.addEventListener("change", () => {
          model[key] = select.value;
          area.replaceChildren();
          $("record-count").textContent = renderCapabilities(area, acts);
        });
        acts.append(select);
      }
      $("record-count").textContent = renderCapabilities(area, acts);
      return;
    }
    addWrite(acts, "Add " + singular, () => editItem(), { icon: "add" });
    if (model.tab === "glossary" && model.available)
      acts.append(button("Look up term", () => glossaryLookup(detail)),
        button("Export full glossary evidence ZIP", () => exportDomainReport(null, "glossary_zip"), { icon: "download" }));
    if (model.tab === "source")
      addWrite(acts, "Discover documents", () => discoverDocuments());
    paintItems(area, items, singular);
  }
  function paintItems(area, items, singular) {
    const visible = items.filter((i) => matches(i, model.search));
    $("record-count").textContent = visible.length;
    if (!visible.length)
      area.append(
        el(
          "p",
          "empty",
          model.search
            ? "No items match your search."
            : "This category has no items yet.",
        ),
      );
    visible.forEach((i) => area.append(renderItem(i)));
  }
  function render() {
    if (dialogOwner && (current()?.domain.id !== dialogOwner.id || current()?.domain.revision !== dialogOwner.revision)) {
      dialogOwner = null;
      if (dlg.open) dlg.close();
    }
    if (activeGraph && (current()?.domain.id !== activeGraph.domainId || current()?.domain.revision !== activeGraph.domainRevision)) {
      disposeGraph();
      if (dlg.open) dlg.close();
    }
    $("catalog-id").textContent =
      model.catalog + (current()?.domain.example ? " · Sample" : "");
    renderMap();
    renderInspector();
    renderComparison();
    renderSections();
    $("scope").textContent = model.selected
      ? titleOf(model.selected) + " / " + model.selected
      : "None selected";
    $("revision").textContent = current()
      ? "Revision " + current().domain.revision
      : "";
  }
  const dlg = $("dialog");
  let submitDialog = null;
  function field(key, label, options = {}) {
    const wrap = el("label", "field");
    wrap.append(document.createTextNode(label));
    const type = options.type || "input";
    const input = el(type);
    input.name = key;
    input.id = "field-" + key;
    if (options.choices) {
      for (const [value, name] of options.choices) {
        const opt = el("option", "", name);
        opt.value = value;
        input.append(opt);
      }
    }
    if (options.suggest) {
      const list = el("datalist");
      list.id = key + "-hints";
      input.setAttribute("aria-label", label);
      options.suggest.forEach((v) => {
        const opt = el("option");
        opt.value = v;
        list.append(opt);
      });
      input.setAttribute("list", list.id);
      wrap.append(list);
    }
    if (type === "textarea") input.rows = 3;
    input.required = !!options.required;
    if (options.readOnly) input.readOnly = true;
    if (options.limit) input.maxLength = options.limit;
    if (options.hint) input.placeholder = options.hint;
    if (options.idRule) {
      input.pattern = "[a-z][a-z0-9\\-]{0,62}";
      input.maxLength = 63;
      input.title =
        "Use 1–63 lowercase letters, digits or hyphens, starting with a letter.";
    }
    input.value = options.value ?? "";
    wrap.append(input);
    return wrap;
  }
  function values() {
    const result = {};
    for (const input of $("fields").querySelectorAll("[name]")) {
      if (!input.reportValidity()) return null;
      if (!input.name.startsWith("_")) result[input.name] = input.value.trim();
    }
    return result;
  }
  function openDialog(title, scope, fields, submit, run) {
    disposeGraph();
    dialogOwner = null;
    if (dlg.open) dlg.close();
    $("dialog-title").textContent = title;
    $("dialog-scope").textContent = scope || "";
    $("fields").replaceChildren(...fields);
    $("dialog-error").textContent = "";
    submitDialog = run;
    $("submit").textContent = submit || "";
    $("submit").hidden = !run;
    $("cancel").textContent = run ? "Cancel" : "Close";
    $("submit").disabled = false;
    $("cancel").disabled = false;
    dlg.showModal();
  }
  dlg.addEventListener("close", () => { if (!dlg.open) disposeGraph(); });
  dlg.addEventListener("cancel", (e) => {
    if (model.busy) e.preventDefault();
  });
  $("cancel").addEventListener("click", () => dlg.close());
  $("submit").addEventListener("click", async () => {
    if (model.busy || !submitDialog) return;
    const fields = values();
    if (!fields) return;
    const fn = submitDialog;
    setBusy(true);
    try {
      await fn(fields);
    } catch (err) {
      if (dlg.open) $("dialog-error").textContent = err.message || String(err);
      else notifyError(err);
    } finally {
      setBusy(false);
    }
  });
  function scopeOf(d) {
    return d.title + " / " + d.id + " · revision " + d.revision;
  }
  function discoverDocuments(initial = {}) {
    const d = current()?.domain;
    if (!d) return message("Select a domain to discover documents.", true);
    const checkScope = () => {
      if (d.id !== model.selected || d.revision !== current()?.domain.revision)
        throw Error("The domain or its revision changed. Reopen document discovery.");
    };
    const sets = [
      ["max_pages", "Page budget", 24, 1, 64],
      ["max_depth", "Link depth", 2, 0, 4],
      ["max_results", "Maximum matches", 10, 1, 32],
    ];
    const budgets = el("div", "discovery-budgets");
    for (const [key, label, value, min, max] of sets) {
      const wrap = field(key, label, { value: initial[key] ?? value, required: true });
      Object.assign(wrap.querySelector("input"), { type: "number", min, max, step: 1 });
      budgets.append(wrap);
    }
    openDialog("Discover documents", scopeOf(d), [
      field("seeds", "Starting URLs (one per line)", {
        type: "textarea", required: true, limit: 20000, value: initial.seeds,
        hint: "HTTPS documentation pages or Markdown indexes",
      }),
      field("topics", "Search topics (one phrase per line)", {
        type: "textarea", required: true, limit: 2000, value: initial.topics,
        hint: "self-hosted\ncloud\nsandbox",
      }), budgets,
    ], "Preview search", async (v) => {
      checkScope();
      const lines = (s) => s.split(/\r?\n/).map((line) => line.trim()).filter(Boolean);
      const report = await call("discover_domain_documents", {
        domain_id: d.id, expected_revision: d.revision, seeds: lines(v.seeds), topics: lines(v.topics),
        max_pages: Number(v.max_pages), max_depth: Number(v.max_depth), max_results: Number(v.max_results), save: false,
      });
      checkScope();
      if (report.domain?.id !== d.id || report.domain.revision !== d.revision || !Array.isArray(report.matches))
        throw Error("Discovery returned an unexpected domain or revision. Reopen the search.");
      const summary = el("p", "details",
        counted(report.pages_examined, "page") + " examined · " + report.pages_parsed + " parsed · " +
        report.pages_matched + " unique matches · " + report.matches.length + " shown");
      const rows = el("div", "fields");
      const selected = [];
      for (const match of report.matches) {
        const doc = el("div", "discovery-match");
        const label = el("label", "discovery-pick");
        const checkbox = el("input");
        checkbox.type = "checkbox";
        checkbox.checked = true;
        label.append(checkbox, document.createTextNode(match.title));
        selected.push({ checkbox, match });
        doc.append(label);
        const href = safeLink(match.url);
        if (href) {
          const link = el("a", "details", href);
          Object.assign(link, { href, target: "_blank", rel: "noopener noreferrer" });
          doc.append(link);
        }
        doc.append(el("p", "details", match.matched_topics.join(" · ")));
        for (const p of match.passages)
          doc.append(el("p", "details", "“" + p.text + "” " + p.locator));
        rows.append(doc);
      }
      if (!selected.length)
        rows.append(el("p", "empty", "No matching documents. Try another starting page or a broader search phrase."));
      const audit = el("details");
      audit.append(el("summary", "", "Scan details"));
      const reasons = { frontier_exhausted: "Reached the end of the discovered links.",
        page_budget: "Reached the page budget.", time_budget: "Reached the scan time limit.",
        download_budget: "Reached the document download budget." };
      audit.append(el("p", "details", (reasons[report.stop_reason] || "") + " " +
        counted(report.remaining_candidates, "link") + " remaining."));
      for (const [reason, count] of Object.entries(report.excluded_link_counts))
        audit.append(el("p", "details", reason.replaceAll("_", " ") + " · " + count));
      for (const skip of report.skipped)
        audit.append(el("p", "details", skip.url + " — " + skip.reason + (skip.duplicate_of ? " " + skip.duplicate_of : "")));
      const fields = [summary, rows, audit, button("Edit search", () => discoverDocuments(v))];
      openDialog("Discovered documents", scopeOf(d), fields, "Save selected documents", selected.length ? async () => {
        checkScope();
        const candidates = selected.filter((s) => s.checkbox.checked)
          .map(({ match }) => ({ url: match.url, sha256: match.sha256 }));
        if (!candidates.length) throw Error("Select at least one document.");
        const saved = await call("capture_discovered_documents", {
          domain_id: d.id, expected_revision: d.revision, candidates,
        });
        if (saved.domain?.id !== d.id || model.selected !== d.id)
          throw Error("Capture returned an unexpected domain. Refresh the catalog.");
        dlg.close();
        changeTab("source");
        if (await selectDomain(d.id))
          message(counted(saved.changed.length, "document") + " added or updated in " + d.title + ".");
      } : null);
    });
  }
  function writeDialog(title, fields, submit, action, makePayload = (v) => v) {
    const d = current()?.domain;
    if (!d || model.busy) return;
    openDialog(title, scopeOf(d), fields, submit, async (fields) => {
      if (d.id !== model.selected || d.revision !== current()?.domain.revision)
        throw Error("The domain or its revision has changed. Reopen the action.");
      const value = await call("domain_action", {
        domain_id: d.id,
        expected_revision: d.revision,
        action,
        payload: makePayload(fields),
      });
      if (d.id !== model.selected) return;
      applyDetail(value);
      dlg.close();
      message(
        "Changes saved to " +
          d.title +
          " · revision " +
          value.domain.revision +
          ".",
      );
    });
  }
  function googleDirectory(onSelect, manage = false) {
    const box = el("div", "fields");
    const result = el("div", "fields");
    const status = el("p", "details", "Checking the Google Knowledge Catalog API…");
    status.setAttribute("role", "status");
    result.setAttribute("aria-live", "polite");
    const project = field("_project", "Google Cloud project");
    const location = field("_location", "Region", { hint: "us-central1" });
    const projectInput = project.querySelector("input");
    const locationInput = location.querySelector("input");
    let generation = 0;
    function resetResults(event) {
      event.target.dataset.edited = "true";
      generation++;
      result.replaceChildren();
      find.disabled = false;
    }
    const find = button("Find domains", async () => {
      const p = projectInput.value.trim(), l = locationInput.value.trim();
      if (!p || !l) {
        result.textContent = "Enter a project and region.";
        return;
      }
      const ticket = ++generation;
      find.disabled = true;
      result.textContent = "Finding domains…";
      try {
        const listing = await call("list_google_domains", {
          project: p,
          location: l,
        });
        if (ticket !== generation || !box.isConnected) return;
        if (!Array.isArray(listing.domains))
          throw Error("Google returned an invalid directory.");
        const count = listing.domains.length;
        result.replaceChildren(el("p", "details", p + " / " + l + " · " +
          (count ? counted(count, "visible domain") : "No visible domains.")));
        for (const d of listing.domains) {
          result.append(button(d.title + " · " + d.binding, () => onSelect(d)));
        }
        if (manage) {
          if (listing.can_create) {
            result.append(button("Create domain in Google Cloud", () => createGoogleDomain(p, l), { icon: "add" }));
          } else {
            result.append(el("p", "details", "This connection has read access to the directory. To create domains, an administrator must enable writes for this project and region."));
          }
          for (const op of listing.operations || []) {
            result.append(button("Check operation · " + op.binding.split("/").pop(), () =>
              showGoogleOperation(p, l, op)));
          }
        }
      } catch (err) {
        if (ticket === generation) result.textContent = err.message;
      } finally {
        if (ticket === generation) find.disabled = false;
      }
    });
    projectInput.addEventListener("input", resetResults);
    locationInput.addEventListener("input", resetResults);
    box.append(project, location, find, status, result);
    async function loadDefaults() {
      try {
        const info = await call("google_mcp_status");
        if (!box.isConnected) return;
        if (!projectInput.dataset.edited) projectInput.value = info.project || "";
        if (!locationInput.dataset.edited) locationInput.value = info.location || "us-central1";
        const auth = { gcloud: "gcloud", adc: "Application Default Credentials (ADC)" };
        status.textContent = (info.reachable && info.tools?.includes("entries.get") ? "Google Knowledge Catalog REST API is available" :
          (info.message || "Google catalog connection status is unavailable")) +
          (auth[info.auth_mode] ? " · Authentication via " + auth[info.auth_mode] : "");
      } catch (err) {
        if (!locationInput.dataset.edited) locationInput.value = "us-central1";
        status.textContent = err.message;
      }
    }
    return { box, loadDefaults };
  }
  function googlePicker(bindingField) {
    const details = el("details");
    details.append(el("summary", "", "Find an existing Google domain"));
    const directory = googleDirectory((d) => {
      const input = bindingField.querySelector("input");
      input.value = d.binding;
      input.dispatchEvent(new Event("input"));
      details.open = false;
    });
    details.addEventListener("toggle", () => {
      if (details.open && !details.dataset.loaded) {
        details.dataset.loaded = "true";
        void directory.loadDefaults();
      }
    });
    details.append(directory.box);
    return details;
  }
  function openGoogleCloud() {
    const directory = googleDirectory((remote) => {
      const existing = model.domains.find((d) =>
        remote.uid && d.google_uid ? d.google_uid === remote.uid : d.binding === remote.binding
      );
      if (existing) {
        dlg.close();
        void selectDomain(existing.id);
      } else requestDomain(remote);
    }, true);
    openDialog("Google Cloud", "Knowledge Catalog directory", [directory.box], null, null);
    void directory.loadDefaults();
  }
  function createGoogleDomain(project, location) {
    const fields = [
      field("id", "Google ID", { idRule: true, required: true, hint: "sales" }),
      field("title", "Domain name", { required: true, limit: 200 }),
      field("contact_name", "Owner’s name", { required: true }),
      field("contact_role", "Google role", { value: "owner", readOnly: true }),
      field("description", "Description", { type: "textarea" }),
    ];
    openDialog("Create domain in Google Cloud", project + " / " + location, fields, "Create in Google Cloud",
      async (values) => {
        const creation = await call("create_google_domain", { project, location, ...values });
        showGoogleOperation(project, location, creation);
      });
  }
  function showGoogleOperation(project, location, operation) {
    const body = el("div", "fields");
    const labels = { created: "Domain created", pending: "Creation in progress", failed: "Creation failed" };
    const status = el("p", "details", labels[operation.status] || "Operation recorded");
    status.setAttribute("role", "status");
    body.append(status, el("p", "mono", operation.binding), el("p", "mono", operation.operation));
    if (operation.error_code) body.append(el("p", "details", String(operation.error_code)));
    if (!operation.done) {
      const refresh = button("Check status", async () => {
        refresh.disabled = true;
        try {
          const next = await call("google_domain_creation_status", {
            project, location, operation: operation.operation,
          });
          if (body.isConnected && dlg.open) showGoogleOperation(project, location, next);
        } catch (err) {
          status.textContent = err.message;
        } finally {
          refresh.disabled = false;
        }
      });
      body.append(refresh);
    }
    body.append(button("Back to directory", openGoogleCloud));
    openDialog("Domain creation", project + " / " + location, [body], null, null);
  }
  function bindingFields(value = "", domain = null) {
    const bind = field("binding", "Google domain (optional)", {
      value,
      readOnly: !!value,
      hint: "projects/…/locations/…/dataDomains/…",
    });
    if (value) return [bind];
    const excluded = new Set();
    const pending = domain ? [domain.id] : [];
    while (pending.length) {
      const id = pending.pop();
      if (excluded.has(id)) continue;
      excluded.add(id);
      for (const child of model.domains)
        if (child.parent_id === id) pending.push(child.id);
    }
    const eligible = model.domains.filter((d) => !d.binding && !excluded.has(d.id));
    const picker = googlePicker(bind);
    if (!eligible.length) return [bind, picker];
    const parent = field("parent_id", "Editorial parent domain", {
      type: "select",
      choices: [["", "No parent domain"], ...eligible.map((d) => [d.id, d.title + " / " + d.id])],
      value: domain?.parent_id,
    });
    bind.querySelector("input").addEventListener("input", (event) => {
      const hasBinding = Boolean(event.target.value.trim());
      parent.hidden = hasBinding;
      if (hasBinding) parent.querySelector("select").value = "";
    });
    return [parent, bind, picker];
  }
  function hostingFields(binding) {
    const [, boundProject, , boundRegion] = (binding || "").split("/");
    const project = field("project", boundProject ? "Hosting project" : "Project ID", {
      required: true, value: boundProject, readOnly: !!boundProject, hint: "Enter a Google Cloud project ID",
    });
    const location = field("location", "Hosting region", {
      required: true, value: boundRegion, readOnly: !!boundRegion, hint: "us-central1", suggest: [],
    });
    if (boundProject) return {fields: [project, location], load: () => {}};
    const manual = "__manual__";
    const picker = field("_hosting_project", "Hosting project", {
      type:"select", required:true, choices:[["", "Choose a project"], [manual, "Enter a project ID…"]],
    });
    const projectChoice = picker.querySelector("select");
    const projectInput = project.querySelector("input"), regionInput = location.querySelector("input");
    const regionList = location.querySelector("datalist");
    project.hidden = true;
    const destination = el("p", "details");
    destination.setAttribute("aria-live", "polite");
    destination.setAttribute("aria-label", "Selected hosting destination");
    function showDestination() {
      const project = projectInput.value.trim(), region = regionInput.value.trim();
      destination.textContent = project && region ? "Hosting destination · " + project + " / " + region : "";
    }
    projectInput.pattern = "(?:[a-z][a-z0-9\\-]{4,28}[a-z0-9]|[0-9]{6,30})";
    projectInput.title = "Use a 6–30 character Google Cloud project ID or a project number.";
    regionInput.pattern = "[a-z][a-z0-9\\-]{0,62}";
    regionInput.title = "Enter a Google Cloud location such as us-central1.";
    let projects = [], defaultRegion = "", regionEdited = false;
    function updateRegions() {
      if (regionInput.readOnly) return;
      const choice = projects.find((p) => p.project_id === projectInput.value.trim());
      const regions = choice?.locations || [];
      regionList.replaceChildren(...regions.map((region) => new Option(region, region)));
      if (!regionEdited) regionInput.value = regions.includes(defaultRegion) ? defaultRegion : (regions[0] || defaultRegion);
      showDestination();
    }
    projectChoice.addEventListener("change", () => {
      const isManual = projectChoice.value === manual;
      project.hidden = !isManual;
      projectInput.value = isManual ? "" : projectChoice.value;
      regionEdited = false;
      updateRegions();
      if (isManual) projectInput.focus();
    });
    projectInput.addEventListener("input", updateRegions);
    regionInput.addEventListener("input", () => { regionEdited = true; showDestination(); });
    const {controls, load} = projectDiscovery((rows, result) => {
      projects = rows;
      defaultRegion = result.default_location || "";
      const selected = projectChoice.value;
      const options = rows.map(p => new Option(projectLabel(p) + (p.write_enabled === false ? " · Publishing disabled" : ""), p.project_id));
      projectChoice.replaceChildren(new Option("Choose a project", ""), ...options, new Option("Enter a project ID…", manual));
      projectChoice.value = selected;
      if (selected && !projectChoice.value) {
        projectChoice.value = manual;
        if (!projectInput.readOnly) project.hidden = false;
      }
      updateRegions();
    });
    function followBinding(input) {
      let previous;
      input.addEventListener("input", () => {
        const bound = /^projects\/([^/]+)\/locations\/([^/]+)\/dataDomains\/[^/]+$/.exec(input.value.trim());
        if (bound) {
          previous ??= [projectChoice.value, projectInput.value, regionInput.value];
          projectInput.value = bound[1];
          regionInput.value = bound[2];
        } else if (previous) {
          [projectChoice.value, projectInput.value, regionInput.value] = previous;
          previous = null;
        }
        projectChoice.disabled = picker.hidden = !!bound;
        project.hidden = !bound && projectChoice.value !== manual;
        projectInput.readOnly = regionInput.readOnly = !!bound;
        controls.hidden = !!bound;
        showDestination();
      });
    }
    return {fields: [picker, project, controls, location, destination], load, followBinding};
  }
  function assignHome(d) {
    const home = hostingFields();
    openDialog("Assign hosting project", scopeOf(d), home.fields, "Assign", async (values) => {
      if (current()?.domain.id !== d.id || current().domain.revision !== d.revision)
        throw Error("Reopen this action for the current domain revision.");
      const result = validDetail(await call("assign_domain_home", {
        domain_id:d.id, expected_revision:d.revision, ...values,
      }), d.id);
      if (result.domain.project !== values.project || result.domain.location !== values.location)
        throw Error("The saved destination differs from the selected project and region.");
      applyDetail(result);
      dlg.close();
      message("Hosting project assigned to " + d.title + ".");
    });
    void home.load();
  }
  function publicationOptions(group) {
    const fields = el("fieldset", "fields");
    fields.append(el("legend", "", "Snapshot contents"));
    const option = text => {
      const label = el("label", "inline"), input = el("input");
      input.type = "checkbox";
      label.append(input, document.createTextNode(text));
      fields.append(label);
      return input;
    };
    const projection = option("Include published ontology table");
    const native = option("Index editorial records as native Google entries");
    function setGroup(required) {
      native.disabled = required;
      native.checked = required;
    }
    setGroup(group);
    return {fields, setGroup, args: () => ({
      include_published_projection: projection.checked,
      native_entries: native.checked,
    })};
  }
  function indexConflictNote(conflict) {
    const original = conflict.include_published_projection ? "included" : "omitted";
    return el("p", "details", "The registered native index for this revision " + original +
      " the published ontology table. Keep the original publication options or publish a new editorial revision.");
  }
  function saveDomainToGoogle(d) {
    const group = !d.binding;
    const scope = group ? "entry_group" : "data_domain";
    const home = "projects/" + d.project + "/locations/" + d.location;
    const options = publicationOptions(group);
    const checkSelection = () => {
      if (current()?.domain.id !== d.id || current().domain.revision !== d.revision)
        throw Error("Reopen this action for the current domain revision.");
    };
    openDialog("Save to Google", scopeOf(d), [
      el("p", "details", group ? "Destination · revision-specific entry group" : "Destination · bound Google DataDomain"),
      el("p", "mono", d.binding || home), options.fields,
    ], "Preview snapshot", async () => {
      checkSelection();
      const args = {domain_id:d.id, expected_revision:d.revision, ...options.args()};
      const plan = await call("publish_google_snapshot", args);
      checkSelection();
      const targetValid = group ? (plan.target?.split("/").slice(0, -1).join("/") === home + "/entryGroups" &&
        plan.target.split("/").at(-1).startsWith("kc-"))
        : plan.target === d.binding && plan.gates?.verifiedLocalGoogleUid === d.google_uid;
      if (plan.mode !== "preview" || plan.scope_mode !== scope || plan.domain_id !== d.id || plan.revision !== d.revision ||
          plan.project !== d.project || plan.location !== d.location || !targetValid || !/^[0-9a-f]{64}$/.test(plan.confirmation) ||
          plan.native_entries !== args.native_entries || !!plan.planned_projection !== args.include_published_projection)
        throw Error("The preview does not match this domain, destination and publication options.");
      const notes = [
        el("p", "details", group ? "Google entry group" : "Google DataDomain"),
        el("p", "mono", plan.target),
        el("p", "details", counted(plan.rows.editorial_content_v1, "editorial record")),
        el("p", "details", "Native editorial index · " + (plan.native_entries ? "Included" : "Omitted")),
        el("p", "details", "Published ontology table · " + (plan.planned_projection
          ? counted(plan.planned_projection.rows, "row") : "Omitted")),
      ];
      const conflict = plan.gates.nativeIndexConflict;
      if (conflict) notes.push(indexConflictNote(conflict));
      const writes = plan.gates.projectAndLocationWriteEnabled;
      if (!writes) notes.push(el("p", "details", "Enable writes for this project and region to save the snapshot."));
      const allowed = writes && !conflict;
      openDialog("Save snapshot to Google", scopeOf(d), notes, allowed ? "Save snapshot" : null, allowed ? async () => {
        checkSelection();
        const receipt = await call("publish_google_snapshot", {...args, confirmation:plan.confirmation});
        checkSelection();
        // Earlier formal DataDomain receipts identify their home through the binding itself.
        const destination = group ? receipt.entry_group : receipt.binding;
        const uidValid = group ? receipt.entry_group_uid : (receipt.uid === d.google_uid && receipt.assignment_uid);
        const index = receipt.native_entries;
        if ((receipt.scope_mode ?? "data_domain") !== scope || receipt.domain_id !== d.id || receipt.revision !== d.revision ||
            (receipt.project ?? destination?.split("/")[1]) !== d.project || (receipt.location ?? destination?.split("/")[3]) !== d.location ||
            !["published", "previously_published"].includes(receipt.mode) || receipt.confirmation !== plan.confirmation ||
            receipt.resource !== plan.resource || destination !== plan.target || !uidValid || !!index !== plan.native_entries ||
            (index && (index.verified_count !== plan.rows.editorial_content_v1 ||
              index.table_resource !== plan.resource + "/tables/editorial_content_v1")) ||
            (receipt.published_projection?.row_sha256 ?? null) !== (plan.planned_projection?.row_sha256 ?? null))
          throw Error("Google returned a receipt for a different snapshot destination or publication plan.");
        const detail = validDetail(await call("open_domain", {domain_id:d.id}), d.id);
        checkSelection();
        applyDetail(detail);
        dlg.close();
        message("Saved revision " + d.revision + " to " + homeLabel(d) + ".");
      } : null);
    });
  }
  function requestDomain(remote) {
    if (model.busy || !model.available) return;
    const home = hostingFields(remote?.binding);
    openDialog(
      "Request domain",
      "Creates a workspace domain with the selected Google Cloud destination.",
      [
        field("id", "ID", {
          idRule: true,
          required: true,
          hint: "sales",
          value: remote?.binding?.split("/").pop(),
        }),
        field("title", "Name", { required: true, limit: 200, value: remote?.title }),
        ...home.fields,
        field("description", "Description", { type: "textarea", limit: 4096, value: remote?.description }),
        ...bindingFields(remote?.binding),
      ],
      "Request",
      async (data) => {
        if (!data.parent_id) delete data.parent_id;
        const result = await call("request_domain", data);
        validDetail(result, data.id);
        if (result.domain.project !== data.project || result.domain.location !== data.location)
          throw Error("The saved destination differs from the selected project and region.");
        selectScope(data.id);
        model.tab = "source";
        model.search = "";
        applyDetail(result);
        dlg.close();
        message("Request recorded for " + result.domain.title + ".");
      },
    );
    home.followBinding?.($("field-binding"));
    void home.load();
  }
  function editDomain() {
    const d = current().domain;
    writeDialog(
      "Update domain",
      [
        field("title", "Name", {
          value: d.title,
          required: true,
          limit: 200,
        }),
        field("description", "Description", {
          type: "textarea",
          value: d.description,
          limit: 4096,
        }),
        ...bindingFields(d.binding, d),
      ],
      "Save",
      "update",
      (data) => {
        if (!("parent_id" in data) || (data.parent_id || "") === (d.parent_id || "")) delete data.parent_id;
        else if (!data.parent_id) data.parent_id = null;
        return data;
      },
    );
  }
  function editItem(item) {
    const kind = item?.kind || model.tab;
    const d = current();
    if (!d || !categories[kind]?.[1]) return;
    const fields = [
      field("id", "ID", {
        value: item?.id,
        idRule: true,
        required: true,
        readOnly: !!item,
      }),
      field("title", "Name", {
        value: item?.title,
        required: true,
        limit: 512,
      }),
      field("subtype", "Type", {
        value: item?.subtype,
        suggest: subtypes[kind],
        limit: 256,
      }),
      field("description", "Description", {
        type: "textarea",
        value: item?.description,
        limit: 65536,
      }),
      field("reference", "Reference", {
        value: item?.reference,
        limit: 8192,
        hint:
          kind === "operator"
            ? "Workflow URL or ID"
            : "Resource URL or ID",
      }),
    ];
    if (kind === "source") {
      const ops = d.items
        .filter((i) => i.kind === "operator")
        .map((i) => [i.id, i.title + " / " + i.id]);
      fields.push(
        field("operator_id", "Access operator", {
          type: "select",
          choices: [["", "Unassigned"], ...ops],
          value: item?.operator_id,
        }),
      );
      fields.push(
        field("access", "How to request access", {
          type: "textarea",
          value: item?.access,
          limit: 4096,
        }),
      );
    }
    writeDialog(
      (item ? "Edit " : "Add ") + categories[kind][1],
      fields,
      item ? "Save changes" : "Add",
      item ? "edit" : "add",
      (v) => ({ ...v, kind }),
    );
  }
  function removeItem(item) {
    writeDialog(
      "Remove " + categories[item.kind][1],
      [
        el(
          "p",
          "details",
          "Remove “" +
            item.title +
            "” (" +
            item.id +
            ") from the selected domain?",
        ),
      ],
      "Remove",
      "remove",
      () => ({ kind: item.kind, id: item.id }),
    );
  }
  function reviewDomain() {
    writeDialog(
      "Review domain",
      [field("note", "Review note", { type: "textarea", limit: 4096 })],
      "Mark as reviewed",
      "review",
    );
  }
  function publishDomain() {
    writeDialog(
      "Publish revision",
      [
        el(
          "p",
          "details",
          "Publishing saves a copy of this revision’s items in the workspace. You can download that copy as a plugin.",
        ),
      ],
      "Publish to this workspace",
      "publish",
    );
  }
  function syncDomain() {
    writeDialog(
      "Sync Google sources",
      [
        el(
          "p",
          "details",
          "This will update the list of sources imported from " +
            current().domain.binding +
            ".",
        ),
      ],
      "Sync",
      "sync",
    );
  }
  function showData(title, d, result) {
    const body = el("div");
    if (result.handoff) {
      const h = result.handoff;
      body.append(el("h3", "", h.title || h.capability_id));
      body.append(
        el(
          "p",
          "details",
          Array.isArray(h.instructions)
            ? h.instructions.join("\n")
            : h.instructions,
        ),
      );
      if (h.url && safeLink(h.url)) {
        const a = el("a", "", "Open skill guide");
        a.href = safeLink(h.url);
        a.target = "_blank";
        a.rel = "noopener noreferrer";
        body.append(a);
      }
      inspectJson(body, "Inputs and tools", h);
    } else if (Array.isArray(result.items)) {
      body.append(
        el("p", "details", counted(result.items.length, "item")),
      );
      result.items.forEach((i) => {
        const r = dataRow(
          i.title,
          (categories[i.kind]?.[0] || i.kind) + " · " + i.id,
          i.kind,
        );
        if (i.description) r.main.append(el("p", "row-info", i.description));
        body.append(r.row);
      });
    } else {
      const v = result.context || result.entry || result;
      if (result.entry && ["rest", "managed_mcp"].includes(result.transport)) {
        const provider = result.transport === "rest" ? "Google Knowledge Catalog REST API" : "Google managed MCP";
        body.append(el("p", "details", provider + " · " + result.endpoint));
      }
      if (v.title) body.append(el("h3", "", v.title));
      if (v.description) body.append(el("p", "details", v.description));
      body.append(el("pre", "", JSON.stringify(v, null, 2)));
    }
    openDialog(title, scopeOf(result.domain || d), [body], null, null);
  }
  async function queryTool(title, tool, args) {
    const d = current()?.domain;
    if (!d) return;
    const ticket = model.epoch;
    message("Querying " + d.title + "…");
    try {
      const value = await call(tool, { ...args, domain_id: d.id });
      if (ticket !== model.epoch || model.selected !== d.id) return;
      if (value.domain?.id !== d.id)
        throw Error("The query returned a different domain.");
      if (Array.isArray(value.items)) validDetail(value, d.id);
      message();
      showData(title, d, value);
    } catch (e) {
      if (ticket === model.epoch) notifyError(e);
    }
  }
  function prepareGooglePlan(d) {
    const binding = d.binding?.split("/") || [];
    const scope = field("scope_mode", "Google catalog scope", {type:"select", choices:[
      ["data_domain", "Data domain"], ["entry_group", "Entry group"]],
      value: d.project && !d.binding ? "entry_group" : "data_domain"});
    const select = scope.querySelector("select");
    const options = publicationOptions(select.value === "entry_group");
    select.addEventListener("change", () => options.setGroup(select.value === "entry_group"));
    openDialog("Prepare Google Cloud plan", scopeOf(d), [
      field("project", "Target project", { value: d.project || binding[1], readOnly: !!(d.project || binding[1]), hint: "Google Cloud project ID" }),
      field("location", "Target region", { value: d.location || binding[3], readOnly: !!(d.location || binding[3]), hint: "Google Cloud region" }),
      scope, options.fields,
      field("owner_name", "Google owner’s name", { hint: "Optional when preparing the plan", limit: 200 }),
    ], "Preview", async ({ project, location, owner_name, scope_mode }) => {
      const plan = await call("prepare_google_publication", {
        domain_id: d.id, expected_revision: d.revision,
        project: project || null, location: location || null, owner_name: owner_name || null,
        scope_mode, ...options.args(),
      });
      if (model.selected !== d.id || plan.domain_id !== d.id || plan.revision !== d.revision)
        throw Error("The domain revision has changed. Refresh the catalog.");
      const notes = [
        el("p", "details", counted(plan.items, "item") + " and " + counted(plan.document_versions, "document version") + "."),
        el("p", "mono", plan.target),
        el("p", "details", "Proposed dataset"),
        el("p", "mono", plan.proposed_dataset),
        el("p", "details", "Confirmation hash for this revision and target"),
        el("p", "mono", plan.confirmation),
      ];
      if (!plan.gates.currentRevisionPublished) notes.push(el("p", "details", "Editorial publication pending."));
      if (!plan.gates.projectAndLocationWriteEnabled) notes.push(el("p", "details", "Google Cloud is read-only for this target."));
      if (plan.gates.nativeIndexConflict) notes.push(indexConflictNote(plan.gates.nativeIndexConflict));
      if (scope_mode !== "entry_group" && !d.binding && !plan.gates.ownerContactProvided) notes.push(el("p", "details", "Enter the owner’s name to prepare domain creation in Google Cloud."));
      showDownload("Google Cloud publication plan", scopeOf(d), plan, "application/zip", notes);
    });
  }
  const editionInfo = {
    approved: {suffix:"", description:"Approved content only."},
    pending_changes: {suffix:"-pending-changes", description:"Pending changes only."},
    all: {suffix:"-including-pending", description:"Full domain including pending content."},
  };
  function reportSuffix(format, filter) {
    if (format === "glossary_zip") return "-glossary.zip";
    if (!Object.hasOwn(editionInfo, filter)) return null;
    const base = format === "pdf_with_specimens" ? "-specimen-review" : "-report";
    return base + editionInfo[filter].suffix + ".pdf";
  }
  function oldCombinedFilename(file, format) {
    if (!file || file.approval_filter !== "all" || !["pdf","pdf_with_specimens"].includes(format)) return false;
    const base = format === "pdf_with_specimens" ? "-specimen-review" : "-report";
    return file.filename === file.domain_id + "-r" + file.revision + base + "-with-pending.pdf";
  }
  function reportSourceFor(d) {
    const revision = snapshotRevision(d);
    return revision ? (model.reportSource ?? (revision === d.revision ? "google" : "workspace")) : "workspace";
  }
  async function exportDomainReport(received, format = "pdf") {
    const d = current()?.domain;
    if (!d) return message("Select a domain to export its report.", true);
    if (model.busy) return;
    const google = received ? received.source === "google" : reportSourceFor(d) === "google";
    const revision = google ? (received?.revision ?? snapshotRevision(d)) : d.revision;
    const sameGoogleSnapshot = file => {
      const origin = file.google_snapshot;
      if (file.source !== "google" || origin?.domain_id !== d.id || origin.revision !== revision ||
          origin.origin !== "verified_bigquery_table") return false;
      if (revision === snapshotRevision(d) && receiptVerification(d)) return matchesReceipt(d,origin);
      if (!d.project || !d.location) return !d.storage && revision === d.google_snapshot_revision &&
        !origin.project && !origin.location && !origin.dataset;
      if (origin.project !== d.project || origin.location !== d.location || origin.table !== "editorial_content_v1" ||
          !/^[a-f0-9]{64}$/.test(origin.row_sha256 || "")) return false;
      const path = "//bigquery.googleapis.com/projects/" + d.project + "/datasets/kc_" + d.id.replaceAll("-","_") + "_r" + revision + "_";
      return typeof origin.dataset === "string" && origin.dataset.startsWith(path) && /^[a-f0-9]{12}$/.test(origin.dataset.slice(path.length));
    };
    if (google && (!Number.isSafeInteger(revision) || revision < 1 || (received && !sameGoogleSnapshot(received))))
      return message("Select a verified Google snapshot for this domain.", true);
    if (received && (received.domain_id !== d.id || received.revision !== revision || (!google && received.google_snapshot)))
      return message("This export belongs to an earlier domain revision. Export it again from the current domain.", true);
    const ticket = model.epoch;
    const inScope = () => ticket === model.epoch && model.selected === d.id && current()?.domain.revision === d.revision;
    setBusy(true);
    const glossary = format === "glossary_zip";
    const specimen = format === "pdf_with_specimens";
    const filter = glossary ? null : (received ? received.approval_filter || "approved" : model.reportFilter);
    const prefix = d.id + "-r" + revision;
    const suffix = reportSuffix(format, filter);
    const historical = oldCombinedFilename(received,format);
    if (!suffix || (received && !historical && received.filename !== prefix + suffix)) {
      setBusy(false);
      return message("The report filename does not match its edition.", true);
    }
    const title = glossary ? "Domain glossary" : specimen ? "Specimen review" : "Domain report";
    message("Preparing " + title.toLowerCase() + " for " + d.title + "…");
    try {
      const file = received?.content_base64 ? received :
        await call("export_domain_report", { domain_id: d.id, expected_revision: revision, ...(google && {source:"google"}),
          ...(format !== "pdf" && {format}), ...(filter && filter !== "approved" && {approval_filter:filter}) });
      if (!inScope()) return;
      const delivered = glossary ? null : file.approval_filter || "approved";
      const original = historical && !!received.content_base64;
      if (file.domain_id !== d.id || file.revision !== revision || (google ? !sameGoogleSnapshot(file) : !!file.google_snapshot || (file.source !== undefined && file.source !== "workspace")) ||
          delivered !== filter || (!original && file.filename !== prefix + reportSuffix(format, delivered)))
        throw Error("The report belongs to a different domain or revision. Refresh the catalog and try again.");
      const notes = delivered && file.approval_filter ? [el("p", "details", original ?
        "Historical edition with approved and pending content." : editionInfo[delivered].description)] : [];
      if (google) notes.push(el("p", "details", "Google Knowledge Catalog · revision " + revision +
        (d.revision > revision ? ". Current workspace revision " + d.revision + "." : ".")));
      if (google && file.google_snapshot.dataset && file.google_snapshot.location)
        notes.push(el("p","details",file.google_snapshot.location+" · "+file.google_snapshot.dataset+"/tables/"+file.google_snapshot.table));
      if (!google) notes.push(el("p","details",file.source==="workspace" ? "Editorial workspace · revision "+revision+"." :
        "Source not recorded in this attachment · revision "+revision+"."));
      if (historical && !original) notes.push(el("p", "details", "The original combined file was unavailable. This full report was generated for the same revision."));
      showDownload(title, scopeOf({...d, revision}), file,
        glossary ? "application/zip" : "application/pdf", notes, inScope);
      message();
    } catch (error) {
      if (inScope()) notifyError(error);
    } finally {
      if (ticket === model.epoch) setBusy(false);
    }
  }
  async function downloadPlugin() {
    const d = current()?.domain;
    if (!d || model.busy) return;
    setBusy(true);
    try {
      const value = await call("build_domain_plugin", { domain_id: d.id });
      if (model.selected !== d.id) return;
      if (
        value.domain_id !== d.id ||
        value.revision !== d.published_revision ||
        value.content_type !== "application/zip"
      )
        throw Error(
          "The download is for a different revision. Refresh and try again.",
        );
      showDownload("Domain plugin", d.title + " / " + d.id + " · release " + value.revision, value, "application/zip", [
        el("p", "details", "The archive contains the items in the selected publication."),
      ]);
      message();
    } catch (err) {
      notifyError(err);
    } finally {
      setBusy(false);
    }
  }
  function showDownload(title, scope, value, expectedType, notes, inScope = () => true) {
    if (value.content_type !== expectedType || !value.content_base64 || !value.filename)
      throw Error("The server did not return the expected file.");
    const scopeError = "The selected domain or revision has changed. Open the report again.";
    if (host.canDownload?.()) {
      openDialog(title, scope, [...notes, el("p", "details", value.filename)], "Save file", async () => {
        if (!inScope()) throw Error(scopeError);
        const receipt = await host.download(value);
        if (receipt?.isError || receipt?.canceled || receipt?.cancelled)
          throw Error("The host canceled the download.");
        dlg.close();
        message("Download request sent to the host.");
      });
      return;
    }
    const bytes = Uint8Array.from(atob(value.content_base64), (x) => x.charCodeAt(0));
    const url = URL.createObjectURL(new Blob([bytes], { type: value.content_type }));
    const link = document.createElement("a");
    link.href = url;
    link.download = value.filename;
    link.textContent = "Save " + value.filename;
    link.addEventListener("click", (event) => {
      if (!inScope()) {
        event.preventDefault();
        $("dialog-error").textContent = scopeError;
      }
    });
    openDialog(title, scope, [...notes, link,
      el("p", "details", "If this chat blocks downloads, use another client connected to the same catalog."),
    ], null, null);
    // An earlier dialog may have been closed and reopened in the same turn.
    dlg.addEventListener("close", function releaseUrl() {
      if (dlg.open && link.isConnected) return;
      dlg.removeEventListener("close", releaseUrl);
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    });
  }
  function prepareSkill(cap) {
    const detail = current();
    if (!detail) return;
    const wrap = el("fieldset", "fields");
    wrap.append(el("legend", "", "Domain sources"));
    const sources = detail.items.filter(
      (i) => i.kind === "source" && i.origin === "google",
    );
    if (!sources.length)
      wrap.append(
        el("p", "details", "The skill will use the selected domain."),
      );
    for (const i of sources) {
      const label = el("label", "inline"),
        cb = el("input");
      cb.type = "checkbox";
      cb.value = i.id;
      label.append(cb, document.createTextNode(i.title + " / " + i.id));
      wrap.append(label);
    }
    openDialog(
      "Prepare " + cap.title,
      scopeOf(detail.domain),
      [wrap],
      "Prepare inputs",
      async () => {
        const d = detail.domain;
        const ids = Array.from(
          wrap.querySelectorAll(":checked"),
          (n) => n.value,
        );
        const result = await call("prepare_catalog_skill", {
          domain_id: d.id,
          capability_id: cap.id,
          source_ids: ids,
        });
        if (model.selected !== d.id || result.domain?.id !== d.id)
          throw Error("The prepared inputs belong to a different domain.");
        showData("Skill inputs", d, result);
      },
    );
  }
  function explore() {
    const d = current()?.domain;
    if (!d) return;
    openDialog(
      "Explore knowledge",
      scopeOf(d),
      [
        field("query", "Search across all categories", {
          hint: "Name, concept or reference",
          limit: 512,
        }),
      ],
      "Search",
      async (data) => {
        const value = await call("explore_knowledge", {
          domain_id: d.id,
          query: data.query,
        });
        if (model.selected !== d.id) throw Error("The selected domain has changed.");
        validDetail(value, d.id);
        showData("Search results", d, value);
      },
    );
  }
  const sectionTabs = {sources:"source", ontology:"ontology", glossary:"glossary", taxonomy:"taxonomy",
    context:"context", evaluations:"evaluation", operators:"operator", governance:"governance", capabilities:"capabilities"};

  function displaySection(view) {
    if (view === "evidence") showGraphMode("evidence", true);
    else if (Object.hasOwn(sectionTabs, view)) {
      changeTab(sectionTabs[view]);
      $("section-name").scrollIntoView({block:"nearest"});
    }
  }
  async function displayDomainView(detail) {
    if (detail.workspace_view) displaySection(detail.workspace_view);
    const focus = detail.graph_focus;
    if (!focus) return;
    const topics = (detail.ontology_topics || []).filter(topic => topic.analysis_revision);
    const topic = topics.find(t => t.topic_id === focus.topic_id && t.analysis_revision === focus.analysis_revision);
    if (topic || (!topics.length && !focus.topic_id)) {
      await openOntologyGraph(topic, null, focus.concept_id, focus.layer, null,
        focus.component_anchor ? {component:focus.component_anchor} : null);
      if (activeGraph?.error) throw Error(activeGraph.error);
    } else if (!focus.topic_id && topics.length) {
      openDialog("Choose an ontology", scopeOf(detail.domain), topics.map(t => button(t.title+" · r"+t.analysis_revision,
        () => openOntologyGraph(t,null,null,focus.layer), {icon:"ontology"})), null, null);
    } else throw Error("This ontology has changed. Choose a topic in the selected domain.");
  }
  function inspectCuratorView() {
    const detail = current();
    const graph = dlg.open && activeGraph;
    return {
      directory_project:model.directoryProject, directory_location:model.directoryLocation,
      domain_id:detail?.domain.id ?? null, domain_project:detail?.domain.project ?? null,
      domain_location:detail?.domain.location ?? null, revision:detail?.domain.revision ?? null,
      map_mode:model.mode, section:categories[model.tab]?.[0], item_count:detail?.items.length ?? 0, loading:model.busy,
      dialog:dlg.open ? $("dialog-title").textContent : null,
      available_domains:model.domains.slice(0,100).map(d => ({id:d.id,title:d.title})),
      domain_count:model.domains.length,
      topics:(detail?.ontology_topics || []).filter(t => t.analysis_revision)
        .map(t => ({topic_id:t.topic_id,analysis_revision:t.analysis_revision})),
      graph:graph ? {topic_id:graph.topicId ?? null, layer:graph.layer, concept_id:graph.selected ?? null} : null,
    };
  }
  let navigationRequest = 0;
  async function navigateCuratorView({view, project, location, domain_id, topic_id, concept_id}) {
    const directory = ["directory","list","projects"].includes(view);
    const graph = ["ontology_graph","catalogued_graph"].includes(view);
    if ((directory && domain_id) || (view !== "directory" && view !== "list" && (project || location)) ||
        (location && !project) || (!graph && (topic_id || concept_id)))
      throw Error("These fields do not apply to the requested view.");
    const id = domain_id ?? current()?.domain.id;
    if (!directory && !id) throw Error("Select a domain in this panel.");
    if (dlg.open && submitDialog && $("dialog-title").textContent !== "Select project")
      throw Error("Finish or cancel the open form before navigating.");
    const request = ++navigationRequest;
    if (!directory && !model.domains.some(d => d.id === id)) {
      // A conversation can create a domain after this panel's last refresh.
      const projectBefore = model.directoryProject, locationBefore = model.directoryLocation;
      const listing = await listWorkspaceDomains();
      if (request !== navigationRequest || projectBefore !== model.directoryProject || locationBefore !== model.directoryLocation)
        throw Error("The directory changed during navigation.");
      const found = listing.domains.find(d => d.id === id);
      if (!found) throw Error("Choose a domain from this panel's directory or change its project first.");
      if (!model.domains.some(d => d.id === id)) model.domains.push(found);
    }
    if (dlg.open) dlg.close();
    if (view === "projects") {
      chooseDirectoryProject();
    } else if (directory) {
      const loaded = await switchProject(project ?? null, location ?? null);
      if (!loaded || request !== navigationRequest) throw Error("The directory navigation did not complete.");
      showGraphMode(view === "list" ? "list" : "map", true);
    } else {
      if (!await selectDomain(id, {view, ...(topic_id && {topic_id}), ...(concept_id && {concept_id})}) ||
          request !== navigationRequest) throw Error("The domain navigation was superseded.");
    }
    return inspectCuratorView();
  }
  host?.bindChatView?.({inspect:inspectCuratorView, navigate:navigateCuratorView});
  $("new-domain").addEventListener("click", () => requestDomain());
  $("select-project").addEventListener("click", chooseDirectoryProject);
  $("google-cloud").addEventListener("click", openGoogleCloud);
  for (const [kind, [label]] of Object.entries(categories)) {
    const opt = el("option", "", label);
    opt.value = kind;
    $("category-picker").append(opt);
  }
  $("category-picker").addEventListener("change", (event) =>
    changeTab(event.target.value),
  );
  async function requestDisplayMode(button, requested) {
    button.disabled = true;
    try {
      const result = await host.setDisplayMode(requested);
      if (result?.mode) applyPresentation({ displayMode: result.mode });
      if (result?.unsupported || (result?.mode && result.mode !== requested))
        message("The chat kept the current view.");
    } catch (error) {
      notifyError(error);
    } finally {
      button.disabled = false;
    }
  }
  $("display-mode").addEventListener("click", () =>
    requestDisplayMode($("display-mode"), display === "fullscreen" ? "inline" : "fullscreen"));
  $("refresh").addEventListener("click", () => refresh());
  function showGraphMode(mode, scroll = false) {
    model.mode = mode;
    renderMap();
    renderComparison();
    if (scroll) {
      $("show-" + mode).focus({ preventScroll: true });
      document.querySelector(".main-pane").scrollIntoView({ block: "start" });
    }
  }
  $("footer-map").addEventListener("click", () => showGraphMode("map", true));
  $("footer-expand").addEventListener("click", async () => {
    showGraphMode("map", true);
    await requestDisplayMode($("footer-expand"), "fullscreen");
  });
  for (const mode of ["map", "evidence", "list"]) {
    $("show-" + mode).addEventListener("click", () => showGraphMode(mode));
  }
  window.addEventListener("blur", markAway);
  window.addEventListener("focus", checkOnReturn);
  document.documentElement.addEventListener("pointerleave", markAway);
  document.documentElement.addEventListener("pointerenter", checkOnReturn);
  document.addEventListener("visibilitychange", () => document.hidden ? markAway() : checkOnReturn());
  $("dialog").addEventListener("close", revalidateDirectory);
  new IntersectionObserver(([entry]) => {
    if (entry.isIntersecting) checkOnReturn();
    else markAway();
  }).observe(document.documentElement);
  new ResizeObserver((entries) => {
    const w = entries[0].contentRect.width,
      wasCompact = model.width > 0 && model.width < 470;
    model.width = w;
    if (model.available && wasCompact !== w < 470) renderMap();
  }).observe($("graph"));
  function start() {
    if (!host || host.surface !== "mcp") {
      $("graph").replaceChildren(
        el(
          "p",
          "empty",
          "Open the explorer in chat with the list_domains tool.",
        ),
      );
      message(
        "The interactive explorer requires a chat that supports MCP Apps.",
        true,
      );
      return;
    }
    applyPresentation();
    host.onContext?.(applyPresentation);
    let initial, portableInput,
      ready = false,
      sent = false;
    host.onResult((value,input) => {
      if (!value?.domain && !Array.isArray(value?.domains) && value?.content_type !== "application/pdf" &&
          !(value?.content_type==="application/zip" && value.topic_id) && value?.google_snapshot?.receipt_source !== "caller_supplied") return;
      initial = value; portableInput = input;
      if (ready) {
        sent = true;
        refresh(initial,portableInput);
      }
    });
    Promise.resolve(host.ready)
      .then(() => {
        ready = true;
        model.available = true;
        setBusy(false);
        if (initial) {
          if (!sent) refresh(initial,portableInput);
        } else refresh();
      })
      .catch((err) => {
        notifyError(err);
        $("graph").replaceChildren(
          el("p", "empty", "Could not open the catalog."),
        );
      });
  }
  start();
})();
