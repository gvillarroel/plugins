import { App, applyDocumentTheme, applyHostStyleVariables } from "@modelcontextprotocol/ext-apps";
import { registerReaderChat } from "./chat-view.js";

const root = document.querySelector("#card");
const statusLine = document.querySelector("#status");
const app = new App({name: "Knowledge Catalog Reader", version: "1.0.0"}, {tools:{}, availableDisplayModes: ["inline", "fullscreen"]});
const find = "find_catalog_domains";
const read = "get_domain_consumption";
const documentTool = "read_catalog_document";
const recordTool = "read_catalog_record";
const graphTool = "read_catalog_graph", assetsTool = "list_catalog_assets";
const countsTool = "get_catalog_counts";
let view, busy = false, ticket = 0, input = {}, hostInput = {};
let directoryReturn;
let connection = "configured";
let detailReturn;
let liveNavigation = false;
let projectDiscovery;

function el(tag, text, className) {
  const node = document.createElement(tag);
  if (text != null) node.textContent = text;
  if (className) node.className = className;
  return node;
}

function action(title, fn, className) {
  const btn = el("button", title, className);
  btn.type = "button";
  btn.addEventListener("click", fn);
  return btn;
}

function details(label, ...children) {
  const block = el("details");
  block.append(el("summary", label), ...children);
  return block;
}

function unwrap(result) {
  if (result?.isError) throw Error(result.content?.find(c => c.type === "text")?.text || "The catalog read failed.");
  return result?.structuredContent ?? JSON.parse(result.content.find(c => c.type === "text").text);
}

function callReader(name, args) {
  const scoped = connection === "google" ? {...args, connection} : args;
  return app.callServerTool({name, arguments:scoped});
}

function notice(message = "") { statusLine.textContent = message; }

const qualified = /^kc-domain:\/\/projects\/([^/]+)\/locations\/([^/]+)\/(domains|dataDomains)\/([^/]+)$/;
const snapshotPrefix = "kc-snapshot://";
const snapshotPattern = /^kc-snapshot:\/\/(?<project>[a-z][a-z0-9-]{4,28}[a-z0-9]|[0-9]{6,30})\/(?<location>[a-z][a-z0-9-]{0,62})\/(?<id>[a-z][a-z0-9-]{0,62})\/(?<revision>[1-9][0-9]{0,18})\/(?<stamp>[a-f0-9]{24})\/(?<uid>[\w-]{1,128})\/(?<anchor>[a-f0-9]{64})$/;
const legacy = "kc-domain://catalog/";

function googleReference(value) {
  return qualified.test(value) || snapshotPattern.test(value);
}

function publicationScope(domain, revision) {
  const receipt = domain.selected_publication;
  if (receipt && (!Number.isSafeInteger(receipt.revision) || receipt.revision < 1
      || !/^[a-f0-9]{64}$/.test(receipt.fingerprint))) throw Error("The publication fingerprint is invalid.");
  return {reference:domain.reference, ...(domain.project && {project:domain.project}), revision,
    ...(receipt?.revision === revision && {expected_publication:receipt.fingerprint})};
}

function matchesPublication(data, args = {}) {
  if (args.expected_publication != null && (data.domain?.selected_publication?.fingerprint !== args.expected_publication
      || data.domain.selected_publication.revision !== data.revision)) return false;
  const variants=data.domain?.publication_variants, receipt=data.domain?.selected_publication;
  if (variants && receipt) {
    if (!Array.isArray(variants)) return false;
    const physical=variants.find(v=>v.fingerprint===receipt.fingerprint && v.revision===data.revision);
    if (!physical) return false;
    const dataset="//bigquery.googleapis.com/projects/"+data.domain.project+"/datasets/"+physical.dataset;
    const ledger=dataset+"/tables/editorial_content_v1";
    if (!datasetMatches(data,dataset) || (data.dataset && data.dataset!==dataset) || (data.table && data.table!==ledger)
        || (data.storage?.table && data.storage.table!==ledger) || (data.targets?.bigquery && data.targets.bigquery.resource!==ledger)
        || [data.document?.document_table,data.document_passage?.document_table].some(table=>
          table && table!==dataset+"/tables/documents")) return false;
  }
  const reference = data.domain?.reference;
  const pinned = typeof reference === "string" && reference.startsWith(snapshotPrefix);
  if (!pinned && data.snapshot_reference == null) return true;
  const uri = pinned ? reference : data.snapshot_reference;
  const pin = snapshotPattern.exec(uri)?.groups;
  if (!pin || (data.snapshot_reference != null && data.snapshot_reference !== uri)
      || data.domain?.project !== pin.project || data.domain?.location !== pin.location || data.domain?.id !== pin.id
      || !Number.isSafeInteger(data.revision) || String(data.revision) !== pin.revision
      || !["google_snapshot","google_bigquery_counts","google_bigquery_metadata"].includes(data.origin)) return false;
  const datasetId = "kc_" + pin.id.replaceAll("-","_") + "_r" + pin.revision + "_" + pin.stamp.slice(0,12);
  const dataset = "//bigquery.googleapis.com/projects/" + pin.project + "/datasets/" + datasetId;
  const table = dataset + "/tables/editorial_content_v1";
  const catalog = data.targets?.catalog ?? data.storage?.catalog ?? (data.dataset ? data : null);
  if (catalog) {
    const group = typeof catalog.entry_group === "string" ? catalog.entry_group.split("/") : [];
    const groupPrefix = "kc-" + pin.id.slice(0,24).replace(/-+$/,"") + "-r" + pin.revision + "-";
    if (catalog.scope_mode !== "entry_group" || catalog.entry_group_uid !== pin.uid
        || group.length !== 6 || group[0] !== "projects" || ![pin.project, data.domain.project_number].includes(group[1])
        || group[2] !== "locations" || group[3] !== pin.location || group[4] !== "entryGroups"
        || !group[5].startsWith(groupPrefix) || !/^[a-f0-9]{20}$/.test(group[5].slice(groupPrefix.length))) return false;
  }
  if ((data.dataset != null && data.dataset !== dataset) || (data.table != null && data.table !== table)
      || (data.storage && data.storage.table !== table) || (data.targets && (data.targets.bigquery?.resource !== table
        || data.targets.bigquery.table !== pin.project + "." + datasetId + ".editorial_content_v1"))
      || ((data.targets || data.storage || data.dataset) && !catalog)) return false;
  // A newly issued receipt names its verified page record. Subsequent pages can contain different records.
  const anchorEntry = data.records?.[0]?.catalog_entry;
  return pinned || (qualified.test(reference) && typeof anchorEntry === "string" && anchorEntry.endsWith("/entries/record-" + pin.anchor));
}

function matchesDomain(domain, {reference, project, location}, native = domain?.state === "native_domain") {
  if (!domain?.id || !domain.reference) return false;
  const sameProject = value => value === domain.project || value === domain.project_number;
  if ((project && !sameProject(project)) || (location && location !== domain.location)) return false;
  const actual = qualified.exec(domain.reference);
  const pin = snapshotPattern.exec(domain.reference)?.groups;
  const matchesHome = match => sameProject(match[1]) && match[2] === domain.location && match[4] === domain.id
    && (match[3] === "dataDomains") === native;
  if (pin) {
    if (native || domain.project !== pin.project || domain.location !== pin.location || domain.id !== pin.id
        || !Number.isSafeInteger(domain.revision) || String(domain.revision) !== pin.revision) return false;
  } else if (actual ? !matchesHome(actual) : domain.reference !== legacy + domain.id || native) return false;
  if (reference?.startsWith(snapshotPrefix)) return !!pin && domain.reference === reference;
  const wanted = qualified.exec(reference);
  if (wanted) return (!!actual || !!pin) && matchesHome(wanted);
  if (reference?.startsWith("kc-domain://projects/")) return false;
  if (reference?.startsWith(legacy)) return reference === legacy + domain.id;
  return !reference?.startsWith("@") || reference === "@" + domain.id;
}

function checkScope(data, args) {
  const error = "The response does not match the selected domain, revision or filters. Reopen the domain.";
  if (data?.choices || data?.domains) {
    const exact = googleReference(args.query) || args.query?.startsWith(snapshotPrefix);
    const reference = data.choices ? args.reference : exact ? args.query : undefined;
    if (!(data.choices || data.domains).every(row => matchesDomain(row, {...args, reference}))) throw Error(error);
    return;
  }
  const native = data?.state === "native_domain";
  if (data?.domain && !matchesPublication(data, args)) throw Error(error);
  if (data?.state === "ambiguous_publication") {
    if (args.expected_publication || !matchesDomain(data.domain,args,false) || data.origin!=="google_snapshot"
        || !Number.isSafeInteger(data.revision) || data.revision<1 || (args.revision!=null && data.revision!==args.revision))
      throw Error(error);
    return;
  }
  if (["ontology_graph","catalog_assets","asset_inventory_changed","catalog_counts"].includes(data?.state)) {
    if (!matchesDomain(data.domain, args, false) || !Number.isSafeInteger(data.revision) || data.revision < 1
        || (args.revision != null && data.revision !== args.revision)) throw Error(error);
    if (data.state === "ontology_graph") {
      if (data.origin !== "google_snapshot" || data.approval_scope !== "analysis_record" || !["approved","pending"].includes(data.status)
          || data.approval_status !== data.status || (args.status && args.status !== data.status)
          || !/^topic\/[^/]+\/analysis$/.test(data.content_key) || (args.content_key && args.content_key !== data.content_key)
          || (data.topic_id && data.topic_id!==data.content_key.split("/")[1])
          || (data.graph?.domain_id && data.graph.domain_id!==data.domain.id)
          || (data.graph?.topic_id && data.graph.topic_id!==data.content_key.split("/")[1])
          || !/^[a-f0-9]{64}$/.test(data.storage?.sha256)) throw Error(error);
    } else if (data.state === "catalog_counts") {
      if (data.origin !== "google_bigquery_counts") throw Error(error);
    } else {
      if (data.origin !== "google_bigquery_metadata" || (args.offset ?? 0) !== data.offset
          || (args.limit != null && args.limit !== data.limit)) throw Error(error);
      if (args.expected_inventory !== undefined && (data.state==="asset_inventory_changed"
          ? data.expected_inventory!==args.expected_inventory || data.inventory_fingerprint===args.expected_inventory
          : data.inventory_fingerprint!==args.expected_inventory)) throw Error(error);
    }
    return;
  }
  if (!native && data?.state !== "ready") return;
  if (!matchesDomain(data.domain, args, native)) throw Error(error);
  if (native) {
    const parent = `projects/${data.domain.project}/locations/${data.domain.location}/dataDomains/${data.domain.id}`;
    if (data.binding !== parent || !Array.isArray(data.bindings)
        || !data.bindings.every(row => row.name?.startsWith(parent + "/bindings/"))) throw Error(error);
    if (data.editorial_status === "published") {
      if (!Array.isArray(data.publications) || !data.publications.length || !data.publications.every(row =>
        row.project === data.domain.project && row.location === data.domain.location
        && typeof row.id === "string" && /^[a-z][a-z0-9-]{0,62}$/.test(row.id) && Number.isSafeInteger(row.revision) && row.revision > 0
        && new RegExp("^kc_" + row.id.replaceAll("-","_") + "_r" + row.revision + "_[0-9a-f]{12}$").test(row.dataset)
        && data.bindings.some(b => [data.domain.project,data.domain.project_number].some(p =>
          p && b.resource === "//bigquery.googleapis.com/projects/" + p + "/datasets/" + row.dataset)))) throw Error(error);
    }
    return;
  }
  if ((args.revision != null && data.revision !== args.revision)
      || (args.origin === "google" && data.origin !== "google_snapshot")
      || (args.origin === "workspace" && data.origin !== "editorial_workspace")
      || (args.status && data.filters.status !== args.status) || (args.kind && data.filters.kind !== args.kind))
    throw Error(error);
  if (data.filters.kind === "analysis" && data.records.some(row => row.category !== "analysis"
      || !["approved","pending"].includes(row.approval_status)
      || (data.filters.status !== "all" && row.approval_status !== data.filters.status)))
    throw Error("The returned analysis does not match the requested category or approval state.");
}

async function request(name, args, focus, fromDirectory, detailButton, expectedDataset) {
  if (busy || ![find, read, graphTool, assetsTool, countsTool].includes(name)) return;
  busy = true;
  const id = ++ticket;
  const controls = [...root.querySelectorAll("button:not(:disabled),select:not(:disabled),.reader-search input:not(:disabled)")];
  controls.forEach(node => { node.disabled = true; });
  root.setAttribute("aria-busy", "true");
  notice("Reading the catalog…");
  try {
    const data = unwrap(await callReader(name, args));
    if (id !== ticket) return;
    if (showLostPublication(data,args)) return data;
    checkScope(data, args);
    if (expectedDataset && data.targets?.bigquery?.resource !== expectedDataset + "/tables/editorial_content_v1")
      throw Error("This publication no longer points to the selected dataset.");
    if (data.state !== "ambiguous_publication" && ((name === graphTool && data.state !== "ontology_graph")
        || (name === assetsTool && !["catalog_assets","asset_inventory_changed"].includes(data.state))
        || (name === countsTool && data.state !== "catalog_counts") || (detailButton && name===read && data.state!=="ready")))
      throw Error(unavailable(data));
    if (fromDirectory && ["ready", "native_domain"].includes(data.state)) directoryReturn = {view, input, domain:fromDirectory};
    const previous = {view, input, nodes: [...root.childNodes], parent: detailReturn};
    if (detailButton) detailReturn = {...previous, button:detailButton};
    input = args;
    try { render(data,name); }
    catch (err) {
      root.replaceChildren(...previous.nodes); view = previous.view; input = previous.input; detailReturn=previous.parent;
      throw err;
    }
    if (detailButton) {
      controls.forEach(node => { node.disabled = false; });
      addBack();
    }
    (root.querySelector(focus || "h1") || root.querySelector("h1"))?.focus();
    return data;
  } catch (err) {
    if (id === ticket) {
      // Restore the old page and its filters on a failed or stale revision.
      if (detailButton || view?.state === "catalog_assets" || view?.state === "reader_home")
        controls.forEach(node => { node.disabled = false; });
      else render(view);
      notice(String(err.message || err));
      (detailButton || root.querySelector(focus || "h1"))?.focus();
    }
  } finally {
    if (id === ticket) {
      busy = false;
      root.setAttribute("aria-busy", "false");
      queueReaderContext();
    }
  }
}

function unavailable(data) {
  if (data?.state === "publication_unavailable") return data.reason === "discovery_incomplete"
    ? "Google could not verify this publication because discovery was incomplete."
    : "The current Google identity can no longer see this publication.";
  if (data?.state === "record_not_found") return "No record matches this revision and approval state.";
  if (data?.state === "graph_unavailable") return ({
    no_witnessed_connections:"This analysis has no witnessed relationships to draw.",
    unwitnessed_relations:"Some relationships lack evidence required for publication.",
    unreviewed:"The ontology schema has not been reviewed.",schema_review_failed:"The ontology schema review has unresolved issues.",
    invalid_analysis:"The recorded analysis cannot be projected as an ontology graph.",
    deleted:"This revision proposes removing the analysis.",digest_only:"This revision retains only the analysis digest."
  })[data.reason] || "The selected analysis has no published ontology graph.";
  if (data?.state === "digest_only") return "This revision retains the analysis digest only.";
  return "The catalog returned no data for this view" + (typeof data?.state === "string" ? " (" + data.state + ")." : ".");
}

function showLostPublication(data,args) {
  if (data?.state !== "publication_unavailable") return false;
  if (!/^[a-f0-9]{64}$/.test(args.expected_publication || "")) throw Error("The missing publication has no matching selection.");
  ++ticket;
  busy=false;
  input=args;
  directoryReturn=undefined;
  detailReturn=undefined;
  render(data);
  root.querySelector("h1").focus();
  return true;
}

function lostPublication(data) {
  const qualifiedHome=qualified.exec(input.reference), snapshot=snapshotPattern.exec(input.reference)?.groups;
  const project=qualifiedHome?.[1] ?? snapshot?.project, location=qualifiedHome?.[2] ?? snapshot?.location;
  const id=qualifiedHome?.[4] ?? snapshot?.id;
  root.append(heading("Selected publication unavailable",[id,project,location,input.revision && "Revision "+input.revision]
    .filter(Boolean).join(" · ")),el("p",unavailable(data)));
  if (project && location && (!input.project || input.project===project)) {
    root.append(action("Find available domains here",()=>request(find,{project,location})));
  }
  if (data.complete===false) discovery(data);
}

function datasetMatches(data, dataset) {
  const prefix = "//bigquery.googleapis.com/projects/" + data.domain.project + "/datasets/kc_"
    + data.domain.id.replaceAll("-","_") + "_r" + data.revision + "_";
  return typeof dataset === "string" && dataset.startsWith(prefix) && /^[0-9a-f]{12}$/.test(dataset.slice(prefix.length));
}

function matchesActionArguments(actual, expected, exact = true) {
  if (!actual) return false;
  const scope = Object.hasOwn(actual, "connection") ? {...expected, connection} : expected;
  const keys = Object.keys(actual);
  return (!exact || keys.length === Object.keys(scope).length)
    && keys.every(key => Object.hasOwn(scope, key) && actual[key] === scope[key]);
}

function detailButton(title, name, route, args) {
  if (route?.tool !== name) return null;
  const btn = action(title, () => {
    if (!matchesActionArguments(route.arguments, args, false)
        || (route.server && route.server !== "knowledge-catalog-reader")) {
      notice("The catalog action does not match this domain and revision.");
      return;
    }
    request(name,args,null,null,btn);
  });
  return btn;
}

function inventoryChanged(data) {
  const args={...publicationScope(data.domain,data.revision),limit:data.limit,offset:0}, restart=data.restart_page;
  if (!datasetMatches(data,data.dataset) || !/^[a-f0-9]{64}$/.test(data.inventory_fingerprint)
      || !/^[a-f0-9]{64}$/.test(data.expected_inventory) || data.expected_inventory===data.inventory_fingerprint
      || !Number.isSafeInteger(data.limit) || data.limit<1 || data.limit>100 || !restart?.arguments
      || restart.tool!==assetsTool || restart.server!=="knowledge-catalog-reader"
      || !matchesActionArguments(restart.arguments, args))
    throw Error("The table inventory restart does not match the selected publication.");
  directoryReturn=undefined;
  detailReturn=undefined;
  root.append(heading("Table inventory changed",[data.domain.title,data.domain.project,data.domain.location,"Revision "+data.revision].join(" · ")),
    el("p","The visible tables or their metadata changed between pages. Reload the inventory to browse the current list."),
    action("Reload from the first table",()=>request(assetsTool,args)));
}

function assetsView(data) {
  const {assets,offset,limit,total,next_offset:next} = data;
  if (!datasetMatches(data,data.dataset) || !Array.isArray(assets) || !Number.isSafeInteger(limit) || limit<=0
      || !Number.isSafeInteger(offset) || offset<0 || !Number.isSafeInteger(total) || total<0
      || assets.length!==Math.max(0,Math.min(limit,total-offset)) || next!==(offset+limit<total ? offset+limit : null))
    throw Error("The asset inventory does not match the selected snapshot dataset.");
  const tableIds = new Set();
  for (const row of assets) {
    const target=tableResource(row?.resource);
    if (!target || ![data.domain.project,data.domain.project_number].includes(target.projectId)
        || target.datasetId!==data.dataset.split("/").at(-1) || target.tableId!==row.table_id || tableIds.has(row.table_id)
        || (row.table_reference && Object.keys(target).some(key=>row.table_reference[key]!==target[key])))
      throw Error("A table falls outside the snapshot dataset.");
    tableIds.add(row.table_id);
  }
  if (data.inventory_fingerprint!=null && !/^[a-f0-9]{64}$/.test(data.inventory_fingerprint))
    throw Error("The table inventory fingerprint is invalid.");
  const args={...publicationScope(data.domain,data.revision),limit,
    ...(data.inventory_fingerprint && {expected_inventory:data.inventory_fingerprint})};
  if (next!==null && (!data.next_page || data.next_page.tool!==assetsTool || data.next_page.arguments?.offset!==next
      || Object.entries(args).some(([k,v])=>data.next_page.arguments[k]!==v)))
    throw Error("The next asset page belongs to a different snapshot.");
  addBack();
  root.append(heading("Catalog assets",[data.domain.title,data.domain.project,data.domain.location,"Revision "+data.revision].join(" · ")));
  const list=el("ul",null,"rows");
  for (const row of assets) {
    const li=el("li"), detail=details(row.table_id);
    const english=value=>String(value || "").replaceAll("_"," ");
    const meanings={not_asserted:"Table membership does not establish record approval.",content_status:"Approval is recorded on individual rows.",
      decision_history:"This table records editorial decisions."};
    li.append(detail,el("p",[row.table_type,english(row.classification)].filter(Boolean).join(" · "),"muted"));
    if (row.description) detail.append(el("p",row.description));
    detail.append(el("p",meanings[row.approval_semantics] || english(row.approval_semantics),"muted"),el("code",row.resource));
    const link=openLink(tableLink(row,data.domain.project),"Open table in BigQuery");
    if (link) detail.append(link);
    list.append(li);
  }
  const body=el("section");
  body.append(assets.length ? list : el("p","No tables were returned on this page.","muted"),
    pages(total,offset,assets.length,offset>0 && (()=>request(assetsTool,{...args,offset:Math.max(0,offset-limit)})),
      next!==null && (()=>request(assetsTool,{...args,offset:next}))),details("Snapshot dataset",el("code",data.dataset)));
  root.append(body);
}

function checkedCounts(data) {
  const ending="/tables/editorial_content_v1", measures=["approved","pending","added","modified","deleted","after_acceptance"];
  const kinds=new Set(["source","ontology","taxonomy","glossary","context","evaluation","operator","analysis","concept","category","relation"]);
  const groups=data.categories && typeof data.categories==="object" && !Array.isArray(data.categories)
    ? Object.entries(data.categories) : null;
  const valid=t=>t && measures.every(k=>Number.isSafeInteger(t[k]) && t[k]>=0)
    && t.pending===t.added+t.modified+t.deleted;
  const totals=data.records;
  if (typeof data.table!=="string" || !data.table.endsWith(ending) || !datasetMatches(data,data.table.slice(0,-ending.length))
      || !groups || ![totals,data.definitions,data.context].every(valid)
      || groups.some(([kind,t])=>!kinds.has(kind) || !valid(t))
      || measures.some(k=>groups.reduce((sum,[,t])=>sum+t[k],0)!==totals[k] || data.definitions[k]>totals[k] || data.context[k]>totals[k])
      || totals.after_acceptance!==totals.approved+totals.added-totals.deleted)
    throw Error("The approval counts do not reconcile with the selected snapshot.");
  const route=data.read_category, scope={...publicationScope(data.domain,data.revision),origin:"google"};
  const expected={...scope,kind:"all",status:"approved"};
  if (route?.tool!==read || route.server!=="knowledge-catalog-reader" || !route.arguments
      || !matchesActionArguments(route.arguments, expected))
    throw Error("The category read does not match this domain and revision.");
  return {totals,groups,scope};
}

function countsView(data) {
  const {totals,groups,scope} = checkedCounts(data);
  addBack();
  root.append(heading("Approval counts",[data.domain.title,data.domain.project,data.domain.location,"Revision "+data.revision].join(" · ")));
  const format=n=>n.toLocaleString("en-US");
  const summary=el("dl",null,"count-summary");
  for (const [title,facet] of [["Pending definitions",data.definitions],["Pending context",data.context]]) {
    const item=el("div"), number=el("dd",format(facet.pending));
    if (facet.pending) number.className="count-pending";
    item.append(el("dt",title),number);
    if (title==="Pending context") {
      const state=facet.pending ? (facet.approved ? "Partially approved" : "Pending review") : (facet.approved ? "Approved" : "No context records");
      item.append(el("dd",state,"muted count-caption"));
    } else item.append(el("dd",format(facet.approved)+" approved","muted count-caption"));
    summary.append(item);
  }
  const table=el("table",null,"count-table"), head=el("thead"), labels=el("tr"), body=el("tbody");
  table.append(el("caption","Editorial records by category"));
  for (const label of ["Category","Approved","Pending","If accepted"]) { const th=el("th",label); th.scope="col"; labels.append(th); }
  head.append(labels); table.append(head,body);
  function row(name,kind,counts,section) {
    const tr=el("tr"), label=el("th",name); label.scope="row"; tr.append(label);
    for (const status of ["approved","pending"]) {
      const cell=el("td"), count=counts[status];
      if (count) {
        const btn=action(format(count),()=>request(read,{...scope,kind,status},null,null,btn),"count-link");
        btn.setAttribute("aria-label","Read "+format(count)+" "+status+" records in "+name);
        cell.append(btn);
      } else cell.textContent="0";
      tr.append(cell);
    }
    tr.append(el("td",format(counts.after_acceptance))); section.append(tr);
  }
  for (const [key,tally] of groups.sort(([a],[b])=>a.localeCompare(b))) row(inventoryLabel(key),key,tally,body);
  const foot=el("tfoot"); row("All records","all",totals,foot); table.append(foot);
  const projection=el("section",null,"counts-explanation");
  projection.append(el("h2","If all pending changes are accepted"),
    el("p",format(totals.added)+" additions · "+format(totals.modified)+" edits · "+format(totals.deleted)+" removals"),
    el("p","Additions create records, edits replace their approved values, and removals retire records. An edit can change a record’s category or definition status.","muted"));
  root.append(summary,table,projection,details("Count source",el("code",data.table)));
}

function addBack() {
  if (!detailReturn || root.querySelector("[data-back-records]")) return;
  const parentLabels = {catalog_counts:"Back to approval counts", native_domain:"Back to native domain"};
  const previous = detailReturn.view;
  const label = previous.domains || previous.choices ? "Back to domain map" : parentLabels[previous.state] || "Back to records";
  const back = action(label, () => {
    ++ticket;
    const prior = detailReturn;
    detailReturn = prior.parent;
    view = prior.view; input = prior.input;
    root.replaceChildren(...prior.nodes);
    notice();
    prior.button.focus();
  });
  back.dataset.backRecords = "";
  root.prepend(back);
}

function external(url) {
  if (typeof url !== "string") return null;
  try {
    const value = new URL(url);
    return ["http:", "https:"].includes(value.protocol) && !value.username && !value.password ? value : null;
  } catch { return null; }
}

function openLink(url, title) {
  const value = external(url);
  if (!value || !app.getHostCapabilities()?.openLinks) return null;
  return action(title, async () => {
    try {
      const result = await app.openLink({url: value.href});
      if (result?.isError) throw Error("The host declined to open this link.");
      notice();
    } catch { notice("The host could not open this link. Its address is available in the details."); }
  }, "primary");
}

function heading(title, line) {
  const header = el("header"), h = el("h1", title);
  h.tabIndex = -1;
  header.append(h);
  if (line) header.append(el("p", line, "muted"));
  return header;
}

function pinned(data, extra = {}) {
  return {...publicationScope(data.domain,extra.revision ?? data.revision),
    origin: data.origin === "google_snapshot" ? "google" : "workspace",
    status: data.filters.status, kind: data.filters.kind, limit: data.limit, offset: 0, ...extra};
}

function pages(total, offset, length, previous, next, units = "") {
  const nav = el("nav", null, "pager");
  nav.setAttribute("aria-label", "Result pages");
  if (total && length) {
    const count = n => n.toLocaleString("en-US");
    nav.append(el("span", units + count(offset + 1) + "–" + count(offset + length) + " of " + count(total), "muted"));
  }
  if (previous) nav.append(action("Previous", previous));
  if (next) nav.append(action("Next", next));
  return nav;
}

function chosen(domain, ambiguous) {
  const args = {reference: domain.reference, ...(domain.project && {project: domain.project})};
  if (ambiguous) for (const k of ["origin", "status", "kind", "revision", "limit"]) {
    if (input[k] != null) args[k] = input[k];
  }
  if (domain.selected_publication) Object.assign(args,publicationScope(domain,args.revision ?? domain.revision));
  return request(read, args, null, domain);
}

function discovery(data) {
  const incomplete = data.state === "discovery_incomplete" || data.complete === false || !!data.diagnostics?.length;
  if (!incomplete && !data.native_coverage?.length) return;
  const section = el("section");
  if (incomplete) {
    section.className = "target";
    section.append(el("h2", "Partial discovery"),
      el("p", data.state === "native_domain" ? "Some metadata for this domain could not be verified."
        : "Some catalog requests were incomplete. Other matching domains may exist."));
    const list = el("ul");
    for (const d of data.diagnostics || []) {
      const row = el("li", [d.project, d.location, d.operation, d.status && "HTTP " + d.status, d.reason].filter(Boolean).join(" · "));
      if (["PERMISSION_DENIED", "IAM_PERMISSION_DENIED", "ACCESS_DENIED"].includes(d.reason))
        row.append(el("p", "Check read access for this operation in the indicated scope.", "muted"));
      list.append(row);
    }
    if (list.childElementCount) section.append(list);
  }
  if (data.native_coverage?.length) {
    const regions = el("ul");
    for (const scope of data.native_coverage) regions.append(el("li",
      [scope.project, scope.location, scope.directory_complete ? "Listed" : "Incomplete"].join(" · ")));
    section.append(details("Native domain discovery by region", regions));
  }
  root.append(section);
}

function domainIdentity(domain) {
  return JSON.stringify([domain.reference, domain.project, domain.location]);
}

const inventoryKinds = [
  ["All records","all"],["Definitions","definition"],["Context records","context"],["Source records","source"],
  ["Glossary records","glossary"],["Taxonomy records","taxonomy"],["Ontology records","ontology"],
  ["Topic concepts","concept"],["Topic relations","relation"],["Topic groups","category"],["Topic analyses","analysis"],
  ["Evaluation records","evaluation"],["Operator records","operator"]
];

function inventoryLabel(kind) {
  return inventoryKinds.find(([,key])=>key===kind)?.[0] || "Records";
}

function inventoryTable(current, baseline) {
  const table=el("table",null,"count-table"), head=el("thead"), titles=el("tr"), body=el("tbody");
  const scope=d=>[d.domain.project,d.domain.location,"r"+d.revision].join(" · ");
  const label=el("th","Editorial inventory"); label.scope="col"; titles.append(label);
  if (baseline) {
    table.append(el("caption","Approved / pending by publication"));
    for (const data of [baseline,current]) {
      const cell=el("th",data.domain.title); cell.scope="col";
      cell.append(el("small",scope(data),"comparison-scope"));
      const chosen=data.domain.publication_variants?.find(v=>v.fingerprint===data.domain.selected_publication?.fingerprint);
      if (chosen) cell.append(el("small",chosen.dataset,"comparison-scope"));
      titles.append(cell);
    }
  } else {
    for (const title of ["Approved","Pending"]) {
      const cell=el("th",title); cell.scope="col"; titles.append(cell);
    }
  }
  head.append(titles); table.append(head,body);
  const publications=baseline ? [baseline,current] : [current];
  for (const [name,kind] of inventoryKinds) {
    if (["operator","evaluation"].includes(kind) && publications.every(d=>!d.categories[kind])) continue;
    const line=el("tr"), title=el("th",name); title.scope="row"; line.append(title);
    for (const result of publications) {
      const tally=kind==="all" ? result.records : kind==="definition" ? result.definitions : result.categories[kind];
      const pair=baseline && el("td");
      for (const status of ["approved","pending"]) {
        const cell=pair || el("td"), count=tally?.[status] ?? 0;
        if (pair && status==="pending") cell.append(" / ");
        if (count) {
          const args={...result.read_category.arguments,kind,status};
          if (kind==="taxonomy") args.limit=Math.min(count,100);
          const button=action(String(count),()=>request(read,args,null,null,button,
            result.table.slice(0,-"/tables/editorial_content_v1".length)),"inventory-count");
          button.setAttribute("aria-label",`Open ${name.toLowerCase()} · ${count} ${status} · ${result.domain.title} · revision ${result.revision}`);
          cell.append(button);
        } else cell.append("0");
        if (!pair) line.append(cell);
      }
      if (pair) line.append(pair);
    }
    body.append(line);
  }
  return table;
}

function revisionControl(parent, domain, current, choose) {
  if (!Array.isArray(domain.available_revisions) || domain.revision_discovery === "pinned") return;
  const versions=domain.available_revisions;
  if (!versions.includes(current) || versions[0]!==domain.revision
      || versions.some((v,i)=>!Number.isSafeInteger(v) || v<1 || (i && v>=versions[i-1])))
    throw Error("The reported revisions do not match this domain.");
  if (versions.length>1) {
    const label=el("label","Publication revision"), select=el("select");
    select.id="publication-revision";
    for (const revision of versions) select.add(new Option("Revision "+revision+(revision===versions[0] ? " · latest visible" : ""),String(revision)));
    select.value=String(current);
    select.addEventListener("change",()=>choose(Number(select.value)));
    label.append(select); parent.append(label);
  }
  if (domain.revision_discovery === "partial") parent.append(el("p",
    "Revision list incomplete. Google could not return all publication metadata for "+domain.project+" / "+domain.location+
    ". The latest visible revision is "+versions[0]+".","muted"));
  for (const issue of domain.revision_diagnostics || []) {
    if (issue.table!=="publication_receipt_v1" || !Number.isSafeInteger(issue.revision)) continue;
    const reason=issue.publication_state==="incomplete" ? "has no completion receipt yet."
      : issue.publication_state==="invalid" ? "has an invalid completion receipt."
      : "has a completion receipt that this Google identity could not verify.";
    parent.append(el("p","Revision "+issue.revision+" "+reason,"muted"));
  }
}

function publicationChoices(data,choose) {
  const list=el("ul",null,"rows"), seen=new Set();
  if (!Array.isArray(data.publications) || data.publications.length<2)
    throw Error("The publication choices are incomplete.");
  for (const variant of data.publications) {
    const guard=variant.fingerprint, dataset="//bigquery.googleapis.com/projects/"+data.domain.project+"/datasets/"+variant.dataset;
    const args={reference:data.domain.reference, project:data.domain.project, revision:data.revision, origin:"google",
      expected_publication:guard};
    if (!/^[a-f0-9]{64}$/.test(guard) || seen.has(guard) || !datasetMatches(data,dataset)
        || !["entry_group","data_domain"].includes(variant.scope_mode)
        || variant.project!==data.domain.project || variant.location!==data.domain.location || variant.revision!==data.revision
        || variant.read?.tool!==read || variant.read?.server!=="knowledge-catalog-reader" || !variant.read.arguments
        || !matchesActionArguments(variant.read.arguments, args)) throw Error("A publication choice belongs to another domain or revision.");
    seen.add(guard);
    const item=el("li"), button=action("Open "+variant.dataset,()=>choose(args));
    if (data.domain.selected_publication?.fingerprint===guard) {
      button.disabled=true;
      button.textContent="Selected "+variant.dataset;
    }
    const receipt=variant.completion_receipt, tables=receipt?.tables;
    item.append(button);
    if (Array.isArray(tables) && tables.every(t=>typeof t==="string"))
      item.append(el("p",tables.length+" published tables"+(tables.includes("published_ontology_v1") ? " · Includes the published ontology table" : ""),"muted"));
    if (receipt?.confirmation) item.append(details("Publication confirmation",el("code",receipt.confirmation)));
    list.append(item);
  }
  return list;
}

function variantPicker(parent,domain,revision,select) {
  if (domain.publication_variants?.length>1 && domain.selected_publication?.revision===revision)
    parent.append(details("Publications of this revision",publicationChoices({domain,revision,publications:domain.publication_variants},select)));
}

function domainMap(rows) {
  const map = el("section",null,"domain-map"), groups = new Map(), buttons = [];
  const selection = el("div",null,"map-selection");
  selection.setAttribute("aria-live","polite");
  map.append(el("h2","Domain map"), el("p","Select a publication to view its approval counts.","muted"));
  let latest = 0, baseline;
  function showInventory(domain, data, button) {
    const versionLabel=button.querySelector("small");
    versionLabel.textContent="Revision "+data.revision+" selected"+(data.revision!==domain.revision ? " · Latest visible "+domain.revision : "");
    const scope=publicationScope(domain,data.revision);
    selection.dataset.scope = JSON.stringify(scope);
    queueReaderContext();
    const comparing = baseline && (baseline.domain.reference !== domain.reference || baseline.revision!==data.revision
      || baseline.domain.selected_publication?.fingerprint!==domain.selected_publication?.fingerprint);
    const open=action("Open domain",()=>request(read,{...scope,origin:"google"},null,null,open));
    const counts=action("Full approval counts",()=>request(countsTool,scope,null,null,counts));
    const controls=el("div",null,"controls"); controls.append(open,counts);
    const note=el("p",[domain.project,domain.location,"Revision "+data.revision].join(" · "),"muted");
    selection.replaceChildren(el("h3",domain.title),note);
    revisionControl(selection,domain,data.revision,revision=>select(domain,button,revision,data.revision));
    variantPicker(selection,domain,data.revision,args=>select({...domain,selected_publication:{revision:data.revision,
      fingerprint:args.expected_publication}},button,data.revision));
    selection.append(inventoryTable(data,comparing ? baseline : null),
      details("What these counts measure",el("p","Each number opens editorial records in its column’s publication and approval state. Definitions can include the same term in several records. Taxonomy records hold classifications and their broader links. Topic groups organize ontology concepts within an analysis. Open a topic analysis to see its connected graph.")),
      controls);
    if (buttons.length < 2 && !(domain.available_revisions?.length>1) && !(domain.publication_variants?.length>1)) return;
    const compare=action(baseline ? "End comparison" : "Compare with another publication",()=>{
      baseline = baseline ? undefined : data;
      showInventory(domain,data,button);
      if (baseline) (buttons.find(b=>b.dataset.mapDomain!==domainIdentity(domain)) || selection.querySelector("select"))?.focus();
      else selection.querySelector("[data-compare]")?.focus();
    });
    compare.dataset.compare=""; controls.append(compare);
    if (baseline && !comparing) note.append(el("span","Choose another publication to compare with this revision.","comparison-scope"));
  }
  async function select(domain, button, revision=domain.revision, previousRevision=null) {
    const serial = ++latest, viewTicket = ticket;
    const current = () => serial === latest && viewTicket === ticket && map.isConnected;
    for (const node of buttons) {
      node.setAttribute("aria-pressed",String(node===button));
      if (node!==button) node.querySelector("small").textContent="Revision "+node.dataset.latestRevision;
    }
    const scope = publicationScope(domain,revision);
    const previous = previousRevision ? [...selection.childNodes] : [];
    const previousScope = selection.dataset.scope;
    delete selection.dataset.scope;
    queueReaderContext();
    selection.replaceChildren(el("p","Reading " + domain.title + "…","muted"));
    try {
      const data = unwrap(await callReader(countsTool, scope));
      if (!current()) return;
      if (showLostPublication(data,scope)) return;
      if (data.state==="ambiguous_publication") {
        checkScope(data,scope);
        selection.replaceChildren(el("h3","Choose a publication for revision "+data.revision),publicationChoices(data,args=>
          select({...data.domain,selected_publication:{revision:data.revision,fingerprint:args.expected_publication}},button,data.revision)));
        return;
      }
      if (data.state !== "catalog_counts") throw Error(unavailable(data));
      checkScope(data, scope);
      checkedCounts(data);
      showInventory(data.domain,data,button);
      if (previousRevision) selection.querySelector("select")?.focus();
    } catch (err) {
      if (current()) {
        selection.replaceChildren(...previous,el("p",domain.title+" · "+String(err.message || err)));
        if (previous.length && previousScope) selection.dataset.scope = previousScope;
        queueReaderContext();
        const picker=selection.querySelector("select");
        if (picker && previousRevision) picker.value=String(previousRevision);
        if (previousRevision) (picker || button).focus();
      }
    }
  }
  for (const domain of rows) {
    const key = JSON.stringify([domain.project, domain.location]);
    if (!groups.has(key)) groups.set(key,[]);
    groups.get(key).push(domain);
  }
  const viewport = el("div",null,"map-viewport");
  for (const domains of groups.values()) {
    const group=el("div",null,"map-group"), home=el("div",null,"map-home"), destinations=el("ul",null,"map-domains");
    home.append(el("strong",domains[0].project),el("span",domains[0].location,"muted"));
    group.append(home,el("span","hosts","map-edge"),destinations);
    for (const domain of domains) {
      const native = domain.state === "native_domain", li=el("li");
      const btn=action(domain.title,()=>native ? chosen({...domain,fromMap:true},false) : select(domain,btn),"map-node");
      btn.dataset.mapDomain=domainIdentity(domain);
      btn.setAttribute("aria-label",(native ? "Open bindings for " : "Select publication ") + domain.id + " in " + domain.project + " / " + domain.location);
      if (!native) { btn.setAttribute("aria-pressed","false"); btn.dataset.latestRevision=domain.revision; buttons.push(btn); }
      btn.append(el("small",native ? "Native data domain" : "Revision " + domain.revision));
      li.append(btn); destinations.append(li);
    }
    viewport.append(group);
  }
  map.append(viewport,selection);
  return map;
}

function connectProjectPicker(connectionSelect, project, menu, controls) {
  const status = el("span", "", "muted");
  status.setAttribute("aria-live", "polite");
  const more = action("More projects", () => load(nextToken));
  const refresh = action("Refresh projects", () => load(""));
  controls.append(status, more, refresh);

  const projects = new Map(), pages = new Set();
  let generation = 0, nextToken = "";
  function sync() {
    menu.value = projects.has(project.value.trim()) ? project.value.trim() : "";
  }
  async function load(token) {
    const version = ++generation;
    const selectedConnection = connectionSelect.value;
    if (!token) {
      nextToken = "";
      pages.clear();
      projects.clear();
      const placeholder = el("option", "Choose a project");
      placeholder.value = "";
      menu.replaceChildren(placeholder);
      menu.disabled = true;
    }
    more.hidden = !token;
    more.disabled = true;
    refresh.disabled = true;
    status.textContent = token ? "Loading more projects…" : "Finding available projects…";
    try {
      // This lookup follows the connection in the form even before Browse domains is pressed.
      const result = await app.callServerTool({name:"list_reader_projects",
        arguments:{connection:selectedConnection, ...(token && {page_token:token})}});
      if (version !== generation || !menu.isConnected) return;
      const page = unwrap(result);
      if (!["google", "configured", "unavailable"].includes(page.source) || !Array.isArray(page.projects)
          || typeof page.next_page_token !== "string" || (page.next_page_token && pages.has(page.next_page_token))
          || (token && page.next_page_token === token)
          || page.projects.some(row => !row || typeof row.project_id !== "string"
            || !/^(?:[a-z][a-z0-9-]{4,28}[a-z0-9]|[0-9]{6,30})$/.test(row.project_id))) {
        throw Error("The project directory returned an incomplete page.");
      }
      pages.add(token);
      nextToken = page.next_page_token;
      for (const row of page.projects) {
        if (projects.has(row.project_id)) continue;
        projects.set(row.project_id, row);
        const label = row.display_name && row.display_name !== row.project_id
          ? row.display_name + " · " + row.project_id : row.project_id;
        const option = el("option", label);
        option.value = row.project_id;
        menu.append(option);
      }
      sync();
      const count = projects.size;
      const summary = count ? `${count} ${count === 1 ? "project" : "projects"} available.`
        : nextToken ? "More projects can be checked." : page.discovery_note ? "" : "No projects listed. You can enter a project ID.";
      status.textContent = [summary, page.discovery_note].filter(Boolean).join(" ");
    } catch (error) {
      if (version !== generation || !menu.isConnected) return;
      status.textContent = "Could not list projects. " + String(error.message || error).slice(0, 360)
        + " You can enter a project ID.";
    } finally {
      if (version === generation && menu.isConnected) {
        menu.disabled = projects.size === 0;
        more.hidden = !nextToken;
        more.disabled = !nextToken;
        refresh.disabled = false;
      }
    }
  }
  menu.addEventListener("change", () => {
    project.value = menu.value;
  });
  project.addEventListener("input", sync);
  connectionSelect.addEventListener("change", () => load(""));
  projectDiscovery = load("");
}

function readerHome() {
  root.append(heading("Knowledge Catalog Reader", "Browse the catalog your connection can access."));
  const fields = el("div", null, "reader-search");
  const select = el("select"), connectionLabel = el("label", "Connection");
  select.setAttribute("aria-label", "Connection");
  for (const [value,label] of [["google","Google publications"],["configured","Configured connection"]]) {
    const option = el("option", label);
    option.value = value;
    select.append(option);
  }
  select.value = view.preferred_connection || connection;
  connectionLabel.append(select);
  const project = el("input"), location = el("input");
  project.name = "project";
  location.name = "location";
  const projectLabel = el("label", "Project ID or number"), locationLabel = el("label", "Location");
  project.placeholder = "Optional";
  location.placeholder = "Optional";
  project.value = view.scope?.project || "";
  location.value = view.scope?.location || "";
  projectLabel.append(project);
  locationLabel.append(location);
  const available = el("select"), availableLabel = el("label", "Available projects");
  available.name = "available-projects";
  availableLabel.append(available);
  const projectControls = el("div", null, "controls project-discovery");
  const browse = action("Browse domains", () => {
    connection = select.value;
    const args = {};
    if (project.value.trim()) args.project = project.value.trim();
    if (location.value.trim()) args.location = location.value.trim();
    request(find, args, ".reader-search button");
  });
  fields.append(connectionLabel, availableLabel, projectLabel, locationLabel, browse);
  fields.addEventListener("keydown", event => {
    if (event.key === "Enter" && event.target.tagName === "INPUT" && !event.isComposing) browse.click();
  });
  root.append(fields, projectControls, details("Connection settings",
    el("p", "Google publications reads the hosting project with the active gcloud account. Sign in with gcloud auth login on the machine running the Reader. Configured connection uses your existing catalog or workspace settings."),
    el("p", "A hosted connector lists the projects its operator has configured. Select a project to browse its published domains.")),
    details("Chat commands",
      el("p", "In an expanded ChatGPT Desktop Reader, ask in the conversation: “List domains in my selected project”, “Open the glossary for this domain” or “Show its pending ontology graph”."),
      el("p", "Choose catalog-open in the connector's prompt menu to reopen this card. Choose catalog-project to enter another project and optional location."),
      el("p", "In a local Codex chat, type $catalog-open or $catalog-project followed by the project ID and region.")));
  connectProjectPicker(select, project, available, projectControls);
}

function directory(data) {
  const ambiguous = data.state === "ambiguous", incomplete = data.state === "discovery_incomplete";
  const rows = data.domains ?? data.choices ?? [];
  root.append(heading(ambiguous ? "Choose a domain" : incomplete ? "Domain lookup incomplete" : "Catalog domains",
    ambiguous ? "Select the domain by project, region and resource type." : [input.project, input.location].filter(Boolean).join(" · ")));
  const hasMap = data.backend === "gcloud" && rows.length && rows.every(row=>qualified.test(row.reference)
    && (row.state === "native_domain" || Number.isSafeInteger(row.revision) && row.revision > 0));
  if (hasMap) root.append(domainMap(rows));
  const list = el("ul", null, "rows");
  for (const row of rows) {
    const li = el("li");
    const choose = action(row.title, () => chosen(row, ambiguous));
    choose.dataset.domain = domainIdentity(row);
    const type = row.state === "native_domain" ? "Native data domain" : googleReference(row.reference) ? "Editorial publication" : null;
    const label = [row.id, row.project || "Project unassigned", row.location, type].filter(Boolean).join(" · ");
    choose.setAttribute("aria-label", row.title + " · " + label);
    li.append(choose, el("p", label, "muted"));
    list.append(li);
  }
  const section = el("section");
  if (rows.length) section.append(hasMap ? details("Browse as a list",list) : list);
  else section.append(el("p", incomplete || data.complete === false ? "No matching domain in the results received."
    : "No matching domain. Search by ID or exact title in the conversation.", "muted"));
  if (ambiguous && data.total > rows.length)
    section.append(el("p", `Showing ${rows.length} of ${data.total}. Use a domain ID or narrow the search by hosting project.`, "muted"));
  if (data.domains) {
    const args = {query: input.query || "", ...(input.project && {project: input.project}),
      ...(input.location && {location: input.location}), limit: data.limit};
    section.append(pages(data.total, data.offset, rows.length,
      data.offset > 0 && (() => request(find, {...args, offset: Math.max(0, data.offset-data.limit)})),
      data.next_offset != null && (() => request(find, {...args, offset: data.next_offset}))));
  }
  root.append(section);
  discovery(data);
}

function tableResource(resource) {
  const match = /^\/\/bigquery\.googleapis\.com\/projects\/([^/]+)\/datasets\/([^/]+)\/tables\/([^/]+)$/.exec(resource);
  if (!match) return null;
  let tableId;
  try { tableId=decodeURIComponent(match[3]); } catch { return null; }
  if (!tableId || tableId==="." || tableId===".." || /[/\\?#%]|\p{C}/u.test(tableId)) return null;
  return {projectId:match[1],datasetId:match[2],tableId};
}

function tableLink(bq, consoleProject) {
  const ref=tableResource(bq.resource);
  if (!ref) return null;
  const url = new URL("https://console.cloud.google.com/bigquery");
  url.search = new URLSearchParams({project:consoleProject || ref.projectId, p:ref.projectId, d:ref.datasetId,
    t:ref.tableId, page:"table"});
  return url.href;
}

function copyValue(text, fallbackNode) {
  return async () => {
    try {
      await navigator.clipboard.writeText(text);
      notice("Copied.");
    } catch {
      const range = document.createRange();
      range.selectNodeContents(fallbackNode);
      const selection = window.getSelection();
      selection.removeAllRanges();
      selection.addRange(range);
      notice("Text selected. Use your device’s copy command.");
    }
  };
}

function target(data) {
  const panel = el("section", null, "target"), route = data.targets;
  if (route.bigquery) {
    const bq = route.bigquery;
    panel.append(el("h2", "BigQuery table"), el("code", bq.table));
    const url = tableLink(bq);
    const launch = openLink(url, "Open table in BigQuery");
    if (launch) {
      const bar = el("div", null, "controls");
      bar.append(launch); panel.append(bar);
    }
    const sql = el("pre", bq.sql), params = el("pre", JSON.stringify(bq.parameters, null, 2));
    const query = details("Query and parameters", sql, action("Copy SQL", copyValue(bq.sql, sql)), params);
    const location = route.catalog?.entry_group || route.catalog?.binding;
    if (location) query.append(el("code", location));
    if (url) query.append(el("p", url, "muted"));
    panel.append(query);
    if (data.snapshot_reference) {
      const ref = el("code", data.snapshot_reference);
      panel.append(details("Snapshot reference", ref, action("Copy snapshot reference", copyValue(data.snapshot_reference, ref))));
    }
  } else {
    panel.append(el("h2", "Editorial workspace"), details("MCP read", el("pre", JSON.stringify(route.mcp, null, 2))));
    if (data.scope_note) panel.append(details("Workspace review scope", el("p", data.scope_note)));
  }
  return panel;
}

function recordArguments(data, record, index) {
  return {...publicationScope(data.domain,data.revision), content_key: record.content_key,
    origin: data.origin === "google_snapshot" ? "google" : "workspace", status: record.approval_status,
    ...(index != null && {citation_index: index})};
}

function sameRecord(result, data, args) {
  return matchesPublication(result,args) && matchesDomain(result.domain, {...args, location:data.domain.location}, false)
    && domainIdentity(result.domain) === domainIdentity(data.domain) && result.revision === args.revision
    && result.origin === data.origin && result.content_key === args.content_key && result.approval_status === args.status
    && (args.citation_index == null || result.citation_index === args.citation_index);
}

function captured(ref) {
  return typeof ref?.source_id === "string" && /^[a-z][a-z0-9-]{0,62}$/.test(ref.source_id)
    && typeof ref.sha256 === "string" && /^[a-f0-9]{64}$/.test(ref.sha256);
}

function inlineRead(record, index, tool, label, draw) {
  const data = view, args = recordArguments(data, record, index);
  const area = el("div"), panel = el("article"), feedback = el("p", "", "muted");
  feedback.setAttribute("role", "status");
  let sequence = 0, expanded = false;
  function toggle(open) {
    expanded = open;
    button.textContent = open ? (tool === documentTool ? "Close document" : "Close record") : label;
    button.setAttribute("aria-expanded", String(open));
  }
  const button = action(label, () => {
    if (expanded) {
      ++sequence;
      panel.replaceChildren();
      feedback.textContent = "";
      toggle(false);
      button.focus();
    } else load(tool === documentTool ? {...args, offset:0, limit:4000} : args);
  });
  toggle(false);
  async function load(parameters, prior) {
    const scope = ticket, seq = ++sequence;
    const selected = () => scope === ticket && seq === sequence && data === view && area.isConnected;
    toggle(true);
    feedback.textContent = tool === documentTool ? "Reading the captured document…" : "Reading the record…";
    const controls = [...panel.querySelectorAll("button")];
    controls.forEach(node => { node.disabled = true; });
    try {
      const result = unwrap(await callReader(tool, parameters));
      if (!selected()) return;
      if (showLostPublication(result,parameters)) return;
      if (result.state === "record_not_found") throw Error("This record is unavailable at the selected revision and approval state.");
      if (!sameRecord(result, data, parameters)) throw Error("The response does not match the selected record version.");
      const shown = draw(result, parameters, load, prior);
      panel.replaceChildren(...shown);
      feedback.textContent = "";
      const head = panel.firstElementChild;
      head.tabIndex = -1;
      if (!area.closest("details:not([open])") && (area.contains(document.activeElement) || document.activeElement === document.body))
        head.focus();
    } catch (err) {
      if (!selected()) return;
      feedback.textContent = String(err.message || err);
      if (!panel.childElementCount) toggle(false);
      controls.forEach(node => { node.disabled = false; });
    }
  }
  area.append(button, feedback, panel);
  return area;
}

function documentControl(record, index, ref) {
  const data = view;
  return inlineRead(record, index, documentTool, "Read captured document", (result, args, load, prior) => {
    const unavailable = {
      url_only: "This citation contains a URL only.", reference_only: "This citation contains a reference only.",
      no_pinned_document: "This citation has no captured document version.",
      pinned_version_missing: "The captured document version is unavailable.",
      workspace_revision_changed: "The workspace revision changed. Reopen the domain."
    };
    if (Object.hasOwn(unavailable, result.state)) return [el("p", unavailable[result.state], "muted")];
    const doc = result.document;
    const home = doc?.origin === "google_snapshot" ? "Google snapshot" : "Editorial workspace";
    const expectedOrigin = googleReference(data.domain.reference) ? "google_snapshot" : "editorial_workspace";
    const expectedRevision = expectedOrigin === "google_snapshot" ? data.revision : data.domain.revision;
    const offset = args.offset, limit = args.limit, end = Math.min(offset + limit, doc?.text_length);
    if (result.state !== "ready" || doc?.source_id !== ref.source_id || doc.sha256 !== ref.sha256
        || doc.origin !== expectedOrigin || doc.revision !== expectedRevision || !doc.document_id
        || (prior && (doc.document_id !== prior.document_id || doc.text_length !== prior.text_length))
        || result.offset !== offset || result.limit !== limit || !Number.isSafeInteger(doc.text_length)
        || doc.text_length < offset || typeof result.text !== "string" || [...result.text].length !== end - offset
        || result.next_offset !== (end < doc.text_length ? end : null))
      throw Error("The returned page does not match this captured document.");
    const next = result.next_page;
    if (result.next_offset == null ? next != null : next?.tool !== documentTool || next.server !== "knowledge-catalog-reader"
        || next.arguments?.offset !== end || Object.entries(args).some(([k,v]) => k !== "offset" && next.arguments[k] !== v))
      throw Error("The continuation does not match this document page.");
    const text = el("p", result.text);
    text.style.whiteSpace = "pre-wrap";
    text.style.maxWidth = "82ch";
    const nav = pages(doc.text_length, offset, end - offset,
      offset > 0 && (() => load({...args, offset:Math.max(0, offset-limit)}, doc)),
      next && (() => load({...args, offset:next.arguments.offset}, doc)), "Characters ");
    nav.setAttribute("aria-label","Document pages in characters");
    Object.assign(nav.style, {position:"sticky", top:"0", background:"var(--paper)"});
    const stamp = [home, "Revision " + doc.revision, args.status === "approved" ? "Approved record" : "Pending record"];
    if (args.revision !== doc.revision) stamp[2] += " (revision " + args.revision + ")";
    return [el("h3", doc.title || ref.source_title || ref.source_id),
      el("p", stamp.join(" · "), "muted"), nav, text];
  });
}

function recordControl(record) {
  return inlineRead(record, null, recordTool, record.is_definition===true ? "Read definition" : "Read record", result => {
    if (result.state !== "ready" || result.label !== record.label || result.category !== record.category
        || ["is_definition","is_context"].some(k=>typeof record[k]==="boolean" && result[k]!==record[k]))
      throw Error("The response does not match the selected record.");
    const children = [el("h3", result.label)];
    if (result.description) children.push(el("p", result.description));
    if (result.value_state === "deleted") children.push(el("p", "This revision proposes removing the record.", "muted"));
    else if (result.value_state === "digest_only") children.push(el("p", "This revision retains only the approved value’s digest.", "muted"));
    else if (typeof result.value === "string" && result.value !== result.description) children.push(el("p", result.value));
    else if (result.value != null && typeof result.value !== "string")
      children.push(details("Catalog value", el("pre", JSON.stringify(result.value, null, 2))));
    return children;
  });
}

function passageControl(record, index, picker) {
  const area = el("div"), output = el("div");
  let selection = 0;
  const button = action("Read cited passage", async () => {
    const scope = ticket, data = view, current = ++selection;
    const selected = () => current === selection && scope === ticket && area.isConnected;
    const args = recordArguments(data, record, typeof index === "function" ? index() : index);
    if (!Number.isInteger(args.citation_index) || args.citation_index < 0 || args.citation_index >= record.source_reference_count) {
      output.textContent = "Choose an available citation number.";
      return;
    }
    button.disabled = true;
    output.textContent = "Reading the cited document version…";
    try {
      const result = unwrap(await callReader("read_catalog_citation", args));
      if (!selected()) return;
      if (showLostPublication(result,args)) return;
      if (result.state !== "ready" || !sameRecord(result, data, args))
        throw Error("The returned citation does not match this record version.");
      const cite = result.citation, passage = result.document_passage;
      const capture = passage.origin === "google_snapshot" ? "the Google snapshot"
        : passage.origin === "editorial_workspace" ? "the editorial workspace" : "the captured documents";
      output.replaceChildren();
      if (passage.state === "verified") {
        output.append(el("strong","Verified captured passage"), el("blockquote",passage.excerpt),
          el("small",[cite.source_title || cite.source_id, cite.locator, "Character " + passage.quote_offset,
            passage.origin && "Verified in " + capture].filter(Boolean).join(" · ")));
      } else {
        if (cite.quote) output.append(el("blockquote",cite.quote + (cite.quote_truncated ? "…" : "")));
        output.append(el("p", {
          no_pinned_quotation:"This reference has no pinned quotation.", pinned_version_missing:`The cited document version is unavailable in ${capture}.`,
          workspace_revision_changed:"The workspace revision changed.", ambiguous_quotation:"This quotation occurs more than once at the recorded locator.",
          quotation_mismatch:"The captured passage differs from the quotation.", locator_missing:"The capture has no passage at this locator.",
        }[passage.state] || "The passage could not be verified.", "muted"));
        if (cite.url || cite.reference) output.append(el("p", cite.url || cite.reference));
      }
      if (typeof index === "function" && captured(cite)) output.append(documentControl(record, args.citation_index, cite));
    } catch (err) {
      if (selected()) output.textContent = String(err.message || err);
    } finally { if (selected()) button.disabled = false; }
  });
  picker?.addEventListener("input", () => { ++selection; output.replaceChildren(); button.disabled = false; });
  output.setAttribute("role","status");
  area.append(button,output);
  return area;
}

function citations(record) {
  const list = el("div");
  const refs = record.source_references ?? [];
  const seen = new Set();
  for (const [index, ref] of refs.entries()) {
    const url = external(ref.url ?? ref.reference)?.href;
    const refText = ref.reference || ref.url;
    const container = el("div", null, "citation");
    if (ref.source_title || ref.source_id) container.append(el("strong", ref.source_title || ref.source_id));
    if (ref.quote) container.append(el("blockquote", ref.quote + (ref.quote_truncated ? "…" : "")));
    if (ref.locator) container.append(el("p", ref.locator, "muted"));
    if (url && !seen.has(url)) {
      const link = openLink(url, "Open " + new URL(url).hostname);
      if (link) container.append(link);
      container.append(el("p", url, "muted"));
      seen.add(url);
    } else if (refText && !url) container.append(el("code", refText));
    if (ref.access_instructions) container.append(el("p", ref.access_instructions));
    if (ref.sha256 && !ref.quote) container.append(details("Document version",el("code",ref.sha256)));
    if (record.read_citation && ref.quote) container.append(passageControl(record,index));
    if (captured(ref)) container.append(documentControl(record,index,ref));
    if (container.childElementCount) list.append(container);
  }
  if (!list.childElementCount) list.append(el("p", record.change === "deleted" ? "This proposal removes the record." :
    (record.reference_note || "No direct citation on this record."), "muted"));
  if (record.next_reference_offset != null) {
    list.append(el("p", `Showing ${refs.length} of ${record.source_reference_count} references.`, "muted"));
    if (record.read_citation) {
      const label = el("label","Citation"), number = el("input");
      number.type = "number";
      number.min = "1"; number.max = String(record.source_reference_count);
      number.value = String(refs.length + 1);
      label.append(number);
      list.append(label,passageControl(record,()=>number.valueAsNumber - 1,number));
    }
  }
  return list;
}

function backToDirectory() {
  if (directoryReturn) {
    const back = action("Back to domains", () => {
      const prior = directoryReturn;
      directoryReturn = undefined;
      input = prior.input;
      render(prior.view);
      const key = domainIdentity(prior.domain);
      const button = prior.domain.fromMap
        ? [...root.querySelectorAll("[data-map-domain]")].find(node=>node.dataset.mapDomain===key)
        : [...root.querySelectorAll("[data-domain]")].find(node=>node.dataset.domain===key);
      const list = button?.closest("details");
      if (list) list.open = true;
      button?.focus();
    });
    root.append(back);
  }
}

function nativeDomain(data) {
  backToDirectory();
  root.append(heading(data.domain.title, ["Native data domain", data.domain.project, data.domain.location].join(" · ")));
  const status = el("section", null, "target");
  status.append(el("h2", "Editorial publication"),
    el("p", data.editorial_status === "published" ? "This domain has verified editorial datasets."
      : data.editorial_status === "unpublished" ? "No editorial snapshot is published for this domain."
      : "Google could not confirm whether this domain has a published editorial snapshot."),
    details("Catalog resource", el("code", data.binding), el("p", data.domain.reference)));
  if (data.publications?.length && data.editorial_status === "published") {
    const publications = el("ul", null, "rows");
    for (const row of data.publications) {
      const item = el("li");
      const args = {reference:`kc-domain://projects/${row.project}/locations/${row.location}/domains/${row.id}`,
        project:row.project, revision:row.revision, origin:"google"};
      if (row.expected_publication!=null) {
        if (!/^[a-f0-9]{64}$/.test(row.expected_publication)) throw Error("The native publication fingerprint is invalid.");
        args.expected_publication=row.expected_publication;
      }
      const dataset = "//bigquery.googleapis.com/projects/" + row.project + "/datasets/" + row.dataset;
      const repeated=data.publications.some(p=>p!==row && p.id===row.id && p.revision===row.revision);
      const title="Open "+row.id+" · Revision "+row.revision+(repeated ? " · "+row.dataset : "");
      const open = action(title, () => request(read, args, null, null, open, dataset));
      item.append(open, el("code", row.project + "." + row.dataset));
      if (row.completion_receipt?.tables?.includes("published_ontology_v1")) item.append(el("p","Includes the published ontology table.","muted"));
      publications.append(item);
    }
    status.append(publications);
  }
  if (data.publications_complete === false)
    status.append(el("p", "The editorial publication inventory is incomplete.", "muted"));
  const section = el("section");
  section.append(el("h2", "Resource bindings"));
  if (data.bindings_complete === false) section.append(el("p", "The binding list is incomplete.", "muted"));
  const list = el("ul", null, "rows");
  for (const binding of data.bindings) {
    const li = el("li");
    li.append(el("code", binding.resource), details("Binding details", el("code", binding.name), el("p", binding.uid)));
    list.append(li);
  }
  if (list.childElementCount) section.append(list);
  else section.append(el("p", data.bindings_complete === false ? "No bindings were returned." : "This domain has no resource bindings.", "muted"));
  root.append(status, section);
  discovery(data);
}

function svgNode(tag, attrs = {}, text) {
  const element = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [name,value] of Object.entries(attrs)) element.setAttribute(name,String(value));
  if (text != null) element.textContent = text;
  return element;
}

function graphLayout(nodes, edges) {
  const neighbors = new Map(nodes.map(n=>[n.id,new Set()]));
  for (const edge of edges) {
    neighbors.get(edge.from_id).add(edge.to_id);
    neighbors.get(edge.to_id).add(edge.from_id);
  }
  const ordered = [...nodes].sort((a,b)=>neighbors.get(b.id).size-neighbors.get(a.id).size || a.label.localeCompare(b.label));
  const seen = new Set(), groups = [];
  for (const rootNode of ordered) {
    if (seen.has(rootNode.id)) continue;
    const front = [[rootNode.id,0]], layers = [];
    seen.add(rootNode.id);
    for (let i=0; i<front.length; i++) {
      const [key, depth] = front[i];
      (layers[depth] ??= []).push(key);
      for (const next of neighbors.get(key)) if (!seen.has(next)) {
        seen.add(next); front.push([next,depth+1]);
      }
    }
    const points = [], rows = Math.ceil(Math.sqrt(front.length)*1.6);
    let columns = 0, height = 0;
    for (const layer of layers) {
      const n = Math.min(rows,layer.length);
      height = Math.max(height,n);
      layer.forEach((id,i)=>points.push({id,x:columns+Math.floor(i/rows),y:i%rows-(n-1)/2}));
      columns += Math.ceil(layer.length/rows);
    }
    groups.push({points,width:columns*274,height:height*112});
  }
  const area = groups.reduce((sum,g)=>sum+g.width*g.height,0), wrap = Math.sqrt(area*1.8);
  const positions = new Map();
  let x=0, y=0, rowHeight=0, width=0, height=0;
  for (const group of groups) {
    if (x && x + group.width > wrap) { x=0; y+=rowHeight+40; rowHeight=0; }
    for (const p of group.points) positions.set(p.id,{x:x+137+p.x*274,y:y+group.height/2+p.y*112});
    width=Math.max(width,x+group.width); height=Math.max(height,y+group.height);
    x+=group.width+40; rowHeight=Math.max(rowHeight,group.height);
  }
  return {positions,width,height};
}

function nodeLines(label) {
  const words=label.split(/\s+/u), lines=[""];
  for (const word of words) {
    const i=lines.length-1, line=(lines[i]+" "+word).trim();
    if ([...line].length<=21 || !lines[i]) lines[i]=line;
    else lines.push(word);
  }
  return lines.slice(0,2).map((line,i)=>[...line].length>21 || (i===1 && lines.length>2)
    ? [...line].slice(0,20).join("")+"…" : line);
}

function edgePath(a,b,bend,track) {
  if (a===b) return {path:`M ${a.x+34} ${a.y-23} c 78 -80 -102 -80 -70 0`,x:a.x,y:a.y-69};
  const dx=b.x-a.x, dy=b.y-a.y, distance=Math.hypot(dx,dy);
  // Route past intervening boxes through the space between rows or columns.
  if (dx===0 && Math.abs(dy)>113) {
    const side=Math.sign(bend || dy), lane=a.x+side*(105+Math.min(Math.abs(bend)/4,22)), port=a.x+side*78, turn=14*Math.sign(dy);
    return {path:`M ${port} ${a.y} Q ${lane} ${a.y} ${lane} ${a.y+turn} V ${b.y-turn} Q ${lane} ${b.y} ${port} ${b.y}`,
      x:lane,y:(a.y+b.y)/2};
  }
  if (dy===0 && Math.abs(dx)>275) {
    const side=Math.sign(bend || dx), lane=a.y+side*(43+Math.min(Math.abs(bend)/6,12)), port=a.y+side*24, turn=14*Math.sign(dx);
    return {path:`M ${a.x} ${port} Q ${a.x} ${lane} ${a.x+turn} ${lane} H ${b.x-turn} Q ${b.x} ${lane} ${b.x} ${port}`,
      x:(a.x+b.x)/2,y:lane};
  }
  if (Math.abs(dx)===274 && Math.abs(dy)>135) {
    const h=10*Math.sign(dx), v=12*Math.sign(dy), lane=(a.x+b.x)/2+track;
    return {path:`M ${a.x+78*Math.sign(dx)} ${a.y} H ${lane-h} Q ${lane} ${a.y} ${lane} ${a.y+v} V ${b.y-v} Q ${lane} ${b.y} ${lane+h} ${b.y} H ${b.x-78*Math.sign(dx)}`,
      x:lane,y:(a.y+b.y)/2};
  }
  const curve = {x:(a.x+b.x)/2 - dy/distance*bend, y:(a.y+b.y)/2 + dx/distance*bend};
  function port(center) {
    const vx=curve.x-center.x, vy=curve.y-center.y;
    const f=1/Math.max(Math.abs(vx)/78, Math.abs(vy)/24);
    return {x:center.x+vx*f,y:center.y+vy*f};
  }
  const start=port(a), end=port(b);
  return {path:`M ${start.x} ${start.y} Q ${curve.x} ${curve.y} ${end.x} ${end.y}`,
    x:(start.x+2*curve.x+end.x)/4,y:(start.y+2*curve.y+end.y)/4};
}

function graphView(data, branch="") {
  const {nodes:allNodes,edges:allEdges,groups=[],summary={}} = data.graph ?? {};
  const table=data.storage.table, ending="/tables/editorial_content_v1";
  if (typeof table!=="string" || !table.endsWith(ending) || !datasetMatches(data,table.slice(0,-ending.length)))
    throw Error("The graph storage does not belong to the selected revision.");
  const byId = new Map();
  if (!Array.isArray(allNodes) || !Array.isArray(allEdges) || !Array.isArray(groups)) throw Error("The catalog returned incomplete graph data.");
  for (const n of allNodes) {
    if (!n || typeof n.id !== "string" || !n.id || typeof n.label !== "string" || !n.label || byId.has(n.id))
      throw Error("The graph contains an invalid or duplicate concept.");
    byId.set(n.id,n);
  }
  if (allEdges.some(e=>!e || !byId.has(e.from_id) || !byId.has(e.to_id) || typeof e.predicate!=="string" || !e.predicate))
    throw Error("The graph contains a relationship outside this analysis.");
  if ((summary.node_count!=null && summary.node_count!==allNodes.length)
      || (summary.edge_count!=null && summary.edge_count!==allEdges.length))
    throw Error("The graph counts do not match its published analysis.");
  const nodes=branch ? allNodes.filter(n=>n.group_id===branch) : allNodes, members=new Set(nodes.map(n=>n.id));
  const edges=branch ? allEdges.filter(e=>members.has(e.from_id) && members.has(e.to_id)) : allEdges;
  addBack();
  const title = heading("Ontology graph", [data.domain.title,data.domain.project,data.domain.location,"Revision "+data.revision].join(" · "));
  const bar = el("div",null,"controls"), status = data.status === "approved" ? "Approved analysis" : "Pending analysis";
  bar.append(el("strong",status),el("span",allNodes.length+" concepts · "+allEdges.length+" relationships","muted"));
  root.append(title,bar);
  const usedGroups=groups.filter(g=>g && typeof g.id==="string" && typeof g.label==="string" && allNodes.some(n=>n.group_id===g.id));
  if (usedGroups.length>1) {
    const groupLabel=el("label","Analysis group"), groupSelect=el("select");
    groupSelect.id="graph-group"; groupSelect.setAttribute("aria-label","Analysis group"); groupSelect.append(new Option("Whole ontology",""));
    for (const g of usedGroups) groupSelect.append(new Option(g.label,g.id));
    groupSelect.value=branch;
    groupSelect.onchange=()=>{ root.replaceChildren(); graphView(data,groupSelect.value); root.querySelector("#graph-group").focus(); };
    groupLabel.append(groupSelect); root.append(groupLabel);
  }
  if (branch) {
    const crossings=allEdges.filter(e=>members.has(e.from_id)!==members.has(e.to_id)).length;
    root.append(el("p",nodes.length+" concepts · "+edges.length+" relationships within this group · "+crossings+
      " links to other groups in the whole ontology.","muted"));
  }
  const source = details("Analysis record",el("code",data.content_key),el("p","Approval applies to the analysis record."),
    el("code",data.storage.table),el("code",data.storage.sha256));
  if (Number.isSafeInteger(summary.omitted_node_count)) source.append(el("p",summary.omitted_node_count+" omitted concepts","muted"));
  if (!nodes.length) { root.append(el("p","This analysis contains no concepts."),source); return; }
  const {positions,width,height} = graphLayout(nodes,edges);
  const viewport = svgNode("svg",{class:"kc-graph",viewBox:"0 0 820 440",tabindex:0,role:"group","aria-label":"Ontology graph. Arrow keys pan, plus and minus zoom, Home fits all concepts."});
  const defs=svgNode("defs"), world=svgNode("g"), edgesLayer=svgNode("g"), nodesLayer=svgNode("g");
  for (const [name,color] of [["arrow","var(--quiet)"],["active-arrow","var(--accent)"]]) {
    const marker=svgNode("marker",{id:name,viewBox:"0 0 9 8",refX:9,refY:4,markerWidth:9,markerHeight:8,orient:"auto",markerUnits:"userSpaceOnUse"});
    marker.append(svgNode("path",{d:"M0,0 L9,4 L0,8 Z",fill:color})); defs.append(marker);
  }
  world.append(edgesLayer,nodesLayer); viewport.append(defs,world);
  const fit=Math.min(780/(width+32),404/(height+64),1.35);
  let zoom=fit, tx=(820-width*fit)/2, ty=(440-height*fit)/2;
  function move() { world.setAttribute("transform",`translate(${tx} ${ty}) scale(${zoom})`); }
  function magnify(factor, cx=410, cy=220) {
    const next=Math.max(fit/2,Math.min(Math.max(4,fit*10),zoom*factor));
    tx=cx-(cx-tx)*next/zoom; ty=cy-(cy-ty)*next/zoom; zoom=next; move();
  }
  function reset() { zoom=fit; tx=(820-width*fit)/2; ty=(440-height*fit)/2; move(); }
  function point(e) {
    return new DOMPoint(e.clientX,e.clientY).matrixTransform(viewport.getScreenCTM().inverse());
  }
  let drag, pinch, suppressClickUntil=0;
  const touches=new Map();
  function touchPair() {
    const [a,b]=[...touches.values()];
    return {x:(a.x+b.x)/2,y:(a.y+b.y)/2,d:Math.max(1,Math.hypot(a.x-b.x,a.y-b.y))};
  }
  viewport.addEventListener("pointerdown",e=>{
    if (e.pointerType==="touch") {
      touches.set(e.pointerId,point(e));
      if (touches.size===2) {
        pinch=touchPair();drag=undefined;
        for (const id of touches.keys()) viewport.setPointerCapture(id);
        return;
      }
    }
    if (pinch || e.button!==0 || e.target.closest("[data-node],[data-edge]")) return;
    drag={id:e.pointerId,p:point(e),x:tx,y:ty}; viewport.setPointerCapture(e.pointerId);
  });
  viewport.addEventListener("pointermove",e=>{
    if (touches.has(e.pointerId)) touches.set(e.pointerId,point(e));
    if (pinch && touches.size>=2) {
      const next=touchPair();magnify(next.d/pinch.d,pinch.x,pinch.y);
      tx+=next.x-pinch.x;ty+=next.y-pinch.y;move();pinch=next;return;
    }
    if (drag?.id!==e.pointerId) return;
    const p=point(e); tx=drag.x+p.x-drag.p.x; ty=drag.y+p.y-drag.p.y; move();
  });
  function finishPointer(e) {
    touches.delete(e.pointerId);
    if (pinch && touches.size<2) {pinch=undefined;suppressClickUntil=performance.now()+350;}
    if (drag?.id===e.pointerId) drag=undefined;
  }
  for (const type of ["pointerup","pointercancel","lostpointercapture"]) viewport.addEventListener(type,finishPointer);
  viewport.addEventListener("wheel",e=>{
    if (!e.ctrlKey && !e.metaKey) return;
    e.preventDefault(); const p=point(e); magnify(e.deltaY<0 ? 1.2 : 1/1.2,p.x,p.y);
  },{passive:false});
  viewport.addEventListener("keydown",e=>{
    if (e.target!==viewport) return;
    const delta={ArrowRight:[-40,0],ArrowLeft:[40,0],ArrowDown:[0,-40],ArrowUp:[0,40]}[e.key];
    if (delta) { e.preventDefault(); tx+=delta[0]; ty+=delta[1]; move(); }
    if (["Home","+","=","-"].includes(e.key)) { e.preventDefault(); if (e.key==="Home") reset(); else magnify(e.key==="-" ? 0.8 : 1.25); }
  });
  const controls=el("div",null,"graph-tools"), chooser=el("select"), label=el("label","Concept");
  chooser.setAttribute("aria-label","Concept");
  chooser.append(new Option("All concepts",""));
  for (const n of [...nodes].sort((a,b)=>a.label.localeCompare(b.label))) chooser.append(new Option(n.label,n.id));
  label.append(chooser);
  controls.append(label,action("Zoom in",()=>magnify(1.4)),action("Zoom out",()=>magnify(1/1.4)),action("Fit graph",reset));
  const predicates=el("input"), predicateLabel=el("label","All predicates");
  predicates.type="checkbox"; predicates.checked=edges.length<=18; predicateLabel.prepend(predicates);
  controls.append(predicateLabel);
  const inspector=el("section",null,"graph-inspector"), nodeElements=new Map(), edgeElements=[];
  const incident=new Map(nodes.map(n=>[n.id,[]])), pairs=new Map(), corridors=new Map();
  edges.forEach((e,i)=>{
    incident.get(e.from_id).push(i);
    if (e.from_id!==e.to_id) incident.get(e.to_id).push(i);
    const pair=JSON.stringify([e.from_id,e.to_id].sort());
    if (!pairs.has(pair)) pairs.set(pair,[]);
    pairs.get(pair).push(i);
    const a=positions.get(e.from_id),b=positions.get(e.to_id);
    if (Math.abs(a.x-b.x)===274 && Math.abs(a.y-b.y)>135) {
      const column=Math.min(a.x,b.x);
      if (!corridors.has(column)) corridors.set(column,[]);
      corridors.get(column).push(i);
    }
  });
  const tracks=new Map();
  for (const ids of corridors.values()) ids.forEach((id,i)=>tracks.set(id,ids.length===1 ? 0 : 72*i/(ids.length-1)-36));
  const edgeTitle=e=>byId.get(e.from_id).label+" → "+e.predicate+" → "+byId.get(e.to_id).label;
  const edgeChooser=el("select"), edgeLabel=el("label","Relationship");
  edgeChooser.setAttribute("aria-label","Relationship");
  edgeChooser.append(new Option("Choose a relationship",""));
  edges.forEach((e,i)=>edgeChooser.append(new Option(edgeTitle(e),String(i))));
  edgeLabel.append(edgeChooser); controls.insertBefore(edgeLabel,label.nextSibling);
  edgeChooser.onchange=()=>{if(edgeChooser.value!=="") selectEdge(Number(edgeChooser.value),true); else selectNode(undefined);};
  let selectedNode, selectedEdge;
  function highlight() {
    viewport.classList.toggle("has-selection",selectedNode!=null || selectedEdge!=null);
    for (const [id,g] of nodeElements) g.setAttribute("aria-pressed",String(id===selectedNode));
    edgeElements.forEach((g,i)=>{
      const e=edges[i], active=selectedEdge===i || e.from_id===selectedNode || e.to_id===selectedNode;
      g.classList.toggle("active",active); g.classList.toggle("named",active || predicates.checked);
      g.querySelector(".edge-line").setAttribute("marker-end",active?"url(#active-arrow)":"url(#arrow)");
    });
  }
  function selectNode(id,center=false) {
    const restore = inspector.contains(document.activeElement);
    selectedNode=id; selectedEdge=undefined; chooser.value=id||""; edgeChooser.value=""; inspector.replaceChildren(); highlight();
    queueReaderContext();
    if (!id) return;
    const n=byId.get(id);
    inspector.append(el("h2",n.label));
    if (typeof n.definition==="string" && n.definition) inspector.append(el("p",n.definition));
    const list=el("ul");
    for (const i of incident.get(id)) { const li=el("li"); li.append(action(edgeTitle(edges[i]),()=>selectEdge(i,true))); list.append(li); }
    if (list.childElementCount) inspector.append(list);
    else inspector.append(el("p","No relationships are recorded for this concept.","muted"));
    if (center) {
      const p=positions.get(id), near=incident.get(id).map(i=>positions.get(edges[i].from_id===id ? edges[i].to_id : edges[i].from_id));
      const center=(axis)=>p[axis]+Math.max(-135,Math.min(135,near.reduce((sum,n)=>sum+n[axis]-p[axis],0)/(2*Math.max(1,near.length))));
      zoom=Math.max(zoom,1); tx=410-zoom*center("x"); ty=220-zoom*center("y"); move();
    }
    if (restore) { inspector.firstElementChild.tabIndex=-1; inspector.firstElementChild.focus(); }
  }
  function selectEdge(i,center=false) {
    const restore = inspector.contains(document.activeElement);
    selectedEdge=i; selectedNode=undefined; chooser.value=""; edgeChooser.value=String(i); highlight();
    queueReaderContext();
    const edge=edges[i];
    const row=el("div",null,"controls");
    row.append(action(byId.get(edge.from_id).label,()=>selectNode(edge.from_id,true)),
      el("span","→ "+edge.predicate+" →"),action(byId.get(edge.to_id).label,()=>selectNode(edge.to_id,true)));
    inspector.replaceChildren(el("h2","Directed relationship"),row);
    if (Number.isInteger(edge.evidence_count)) inspector.append(el("p",edge.evidence_count+
      (edge.evidence_count===1 ? " evidence reference" : " evidence references"),"muted"));
    for (const w of edge.passage_previews || []) {
      if (!/^[a-f0-9]{64}$/.test(w.sha256) || !w.source_id || !w.locator || typeof w.quote!=="string" || !w.quote) continue;
      const citation=el("div",null,"graph-witness");
      citation.append(el("strong",w.source_title || w.source_id),el("small",w.locator,"muted"),el("blockquote",w.quote+(w.quote_truncated ? "…" : "")));
      const info=details("Source reference",el("code",w.source_id),el("code",w.sha256));
      const link=openLink(w.source_url,"Open original source"); if (link) info.append(link);
      citation.append(info); inspector.append(citation);
    }
    if (edge.passage_previews && edge.evidence_count>edge.passage_previews.length)
      inspector.append(el("p","Showing "+edge.passage_previews.length+" of "+edge.evidence_count+" evidence references.","muted"));
    if (center) {
      const a=positions.get(edge.from_id),b=positions.get(edge.to_id);
      zoom=Math.max(fit,Math.min(1.35,760/(Math.abs(a.x-b.x)+180),372/(Math.abs(a.y-b.y)+100)));
      tx=410-(a.x+b.x)/2*zoom;ty=220-(a.y+b.y)/2*zoom;move();
    }
    if (restore) { inspector.firstElementChild.tabIndex=-1; inspector.firstElementChild.focus(); }
  }
  function interactive(g,fn) {
    g.addEventListener("click",()=>{if (performance.now()>=suppressClickUntil) fn();});
    g.addEventListener("keydown",e=>{if(e.key==="Enter" || e.key===" ") {e.preventDefault();fn();}});
  }
  const tabIndex=nodes.length+edges.length>32 ? -1 : 0;
  for (const indices of pairs.values()) indices.forEach((i,order)=>{
    const e=edges[i], from=positions.get(e.from_id), to=positions.get(e.to_id);
    const bend=(order-(indices.length-1)/2)*92*(e.from_id<=e.to_id ? 1 : -1);
    const path=edgePath(from,to,bend,tracks.get(i) || 0), g=svgNode("g",{class:"graph-edge","data-edge":i,tabindex:tabIndex,role:"button","aria-label":edgeTitle(e)});
    g.append(svgNode("title",{},edgeTitle(e)),svgNode("path",{d:path.path,class:"edge-hit"}),
      svgNode("path",{d:path.path,class:"edge-line","marker-end":"url(#arrow)"}),
      svgNode("text",{x:path.x,y:path.y-6},e.predicate));
    interactive(g,()=>selectEdge(i,zoom<0.75)); edgesLayer.append(g); edgeElements[i]=g;
  });
  for (const n of nodes) {
    const p=positions.get(n.id), g=svgNode("g",{class:"graph-node",transform:`translate(${p.x} ${p.y})`,
      "data-node":n.id,tabindex:tabIndex,role:"button","aria-label":n.label,"aria-pressed":"false"});
    const lines=nodeLines(n.label);
    g.append(svgNode("title",{},n.label),svgNode("rect",{x:-78,y:-24,width:156,height:48,rx:10}));
    lines.forEach((line,i)=>g.append(svgNode("text",{y:5+17*(i-(lines.length-1)/2)},line)));
    interactive(g,()=>selectNode(n.id,zoom<0.75)); nodesLayer.append(g); nodeElements.set(n.id,g);
  }
  chooser.addEventListener("change",()=>selectNode(chooser.value || undefined,true));
  predicates.addEventListener("change",highlight);
  move();
  if (!predicates.checked && edges.length) {
    const hub = [...nodes].sort((a,b)=>incident.get(b.id).length-incident.get(a.id).length || a.label.localeCompare(b.label))[0];
    selectNode(hub.id);
  } else highlight();
  root.append(controls,viewport,inspector,source);
}

function taxonomyHierarchy(data, rows) {
  if (data.origin!=="google_snapshot" || data.filters.kind!=="taxonomy" || !rows.size) return null;
  const section=el("section",null,"taxonomy-hierarchy");
  section.append(el("h2","Taxonomy hierarchy"));
  if (data.filters.status==="all") {
    section.append(el("p","Choose Approved or Pending to see the broader links recorded in that state.","muted"));
    return section;
  }
  const nodes=new Map(), roots=[], outside=[], children=new Map(), slug=/^[a-z][a-z0-9-]{0,62}$/;
  let unavailable=0, assertions=0;
  for (const [record,opener] of rows) {
    const link=record.taxonomy_link;
    if (!link || ["deleted","value_unavailable","invalid_broader"].includes(link.state)) { unavailable++; continue; }
    if (record.category!=="taxonomy" || record.approval_status!==data.filters.status || typeof link.id!=="string" || !slug.test(link.id)
        || record.content_key!=="record/taxonomy/"+link.id || nodes.has(link.id)
        || !["no_broader_assertion","asserted"].includes(link.state)
        || (link.state==="asserted" ? typeof link.broader_id!=="string" || !slug.test(link.broader_id) : link.broader_id!=null))
      throw Error("A classification does not match this taxonomy page.");
    nodes.set(link.id,{record,opener,link});
  }
  for (const node of nodes.values()) {
    const parent=node.link.broader_id;
    if (!parent) { roots.push(node); continue; }
    assertions++;
    if (nodes.has(parent)) {
      if (!children.has(parent)) children.set(parent,[]);
      children.get(parent).push(node);
    } else outside.push(node);
  }
  const complete=data.offset===0 && data.total===rows.size && data.next_offset==null;
  const qualifier=complete ? " in this approval state." : " on this page.";
  if (nodes.size) section.append(el("p",assertions+" recorded broader "+(assertions===1 ? "link" : "links")+" · "+roots.length+
    " "+(roots.length===1 ? "record" : "records")+" with no broader assertion"+qualifier));
  if (unavailable) section.append(el("p",unavailable+(unavailable===1 ? " record has" : " records have")+
    " no usable classification value"+qualifier,"muted"));
  const ordered=items=>items.sort((a,b)=>a.record.label.localeCompare(b.record.label) || a.link.id.localeCompare(b.link.id));
  const visited=new Set();
  function branch(node) {
    visited.add(node.link.id);
    const li=el("li"), select=action(node.record.label,()=>{
      node.opener.open=true;
      node.opener.querySelector("summary").focus();
    },"taxonomy-term");
    li.append(select);
    if (node.link.subtype) li.append(el("small",node.link.subtype,"muted"));
    const childNodes=children.get(node.link.id);
    if (childNodes) {
      const list=el("ul");
      for (const child of ordered(childNodes)) list.append(branch(child));
      li.append(list);
    }
    return li;
  }
  const tree=el("ul",null,"classification-tree");
  for (const node of ordered(roots)) tree.append(branch(node));
  if (tree.childElementCount) section.append(tree);
  if (outside.length) {
    const other=el("ul",null,"classification-tree");
    for (const node of ordered(outside)) {
      const li=branch(node); li.prepend(el("small","Broader record: "+node.link.broader_id,"muted")); other.append(li);
    }
    section.append(details(complete ? "Broader records outside this approval state" : "Broader records outside this page",other));
  }
  if (visited.size!==nodes.size) {
    const cyclic=nodes.size-visited.size;
    section.append(el("p",cyclic+(cyclic===1 ? " classification belongs" : " classifications belong")+
      " to a cyclic branch. Open the records below.","muted"));
  }
  return section;
}

function ready(data) {
  const google = data.origin === "google_snapshot";
  if (detailReturn) addBack(); else backToDirectory();
  root.append(heading(data.domain.title, [google ? "Google Knowledge Catalog" : "Local workspace",
    data.domain.project || "Project unassigned", data.domain.location, "Revision " + data.revision].filter(Boolean).join(" · ")));
  if (google) revisionControl(root,data.domain,data.revision,revision=>request(read,pinned(data,{revision,offset:0}),"#publication-revision"));
  if (google) variantPicker(root,data.domain,data.revision,args=>request(read,{...pinned(data),...args,offset:0}));
  if (data.newer_local_revision) root.append(el("p", "Workspace revision " + data.domain.revision + " is newer.", "muted"));
  root.append(target(data));
  if (data.read_counts && detailReturn?.view.state!=="catalog_counts") {
    const counts=detailButton("View approval counts",countsTool,data.read_counts,
      publicationScope(data.domain,data.revision));
    if (counts) root.append(counts);
  }
  if (data.read_assets) {
    const args={...publicationScope(data.domain,data.revision),
      limit:data.read_assets.arguments?.limit ?? 25,offset:0};
    const browse=detailButton("Browse catalog assets",assetsTool,data.read_assets,args);
    if (browse) root.append(browse);
  }
  if (google && data.backend === "gcloud" && data.filters.kind !== "analysis") {
    const graphs = el("nav", null, "controls");
    graphs.setAttribute("aria-label", "Ontology graph views");
    for (const [status, label] of [["approved","Approved ontology graphs"],["pending","Pending ontology graphs"]]) {
      const args = pinned(data,{kind:"analysis",status,offset:0,limit:25});
      const button = action(label, () => request(read,args,null,null,button));
      graphs.append(button);
    }
    root.append(graphs);
  }
  const section = el("section"), bar = el("div", null, "controls");
  const graphList = google && data.filters.kind === "analysis";
  const kind = graphList ? "Ontology analyses" : data.filters.kind === "all" ? "Records" : inventoryLabel(data.filters.kind);
  bar.append(el("h2", kind));
  const label = el("label", "Approval"), filter = el("select");
  filter.id = "approval";
  for (const [id, title] of [["approved", "Approved"], ["pending", "Pending"], ["all", "All states"]])
    filter.append(new Option(title, id));
  filter.value = data.filters.status;
  filter.addEventListener("change", () => request(read, pinned(data, {status: filter.value}), "#approval"));
  label.append(filter); bar.append(label); section.append(bar);
  if (!data.records.length) section.append(el("p", data.total ? "This page has no records." : "No records match this filter at this revision.", "muted"));
  else {
    const list = el("ul", null, "rows"), taxonomy=new Map();
    for (const record of data.records) {
      const item = el("li");
      const title = data.filters.status === "all" ? record.label + " · " + record.approval_status : record.label;
      const row = details(title);
      if (data.filters.kind==="taxonomy") taxonomy.set(record,row);
      row.addEventListener("toggle", () => {
        if (row.open && row.children.length === 1) {
          if (record.approval_status === "pending" && record.change) row.append(el("p", "Pending · " +
            ({added:"Addition",modified:"Edit",deleted:"Removal"}[record.change] || record.change), "muted"));
          row.append(el("code", record.content_key));
          if (data.origin === "google_snapshot" && record.read_record?.tool === recordTool) row.append(recordControl(record));
          if (data.origin === "google_snapshot" && record.read_graph && !graphList) {
            const graph=detailButton("Open ontology graph",graphTool,record.read_graph,recordArguments(data,record));
            if (graph) row.append(graph);
          }
          row.append(citations(record));
        }
      });
      item.append(row);
      if (graphList && record.read_graph) {
        const button = detailButton("Open ontology graph",graphTool,record.read_graph,recordArguments(data,record));
        if (button) item.append(button);
      }
      list.append(item);
    }
    const hierarchy=taxonomyHierarchy(data,taxonomy);
    if (hierarchy) section.append(hierarchy);
    section.append(list);
  }
  const next = data.next_page?.tool === read ? data.next_page.arguments : null;
  section.append(pages(data.total, data.offset, data.records.length,
    data.offset > 0 && (() => request(read, pinned(data, {offset: Math.max(0, data.offset-data.limit)}))),
    next && (() => request(read, pinned(data, {offset: next.offset})))));
  root.append(section);
  if (data.complete === false) discovery(data);
}

function render(data,operation=read) {
  if (!data) return;
  view = data;
  notice();
  root.replaceChildren();
  root.setAttribute("aria-busy", "false");
  if (data.state === "reader_home") readerHome();
  else if (data.state === "catalog_counts") countsView(data);
  else if (data.state === "ambiguous_publication") {
    const scope=input;
    root.append(heading("Choose a publication",[data.domain.title,data.domain.project,data.domain.location,"Revision "+data.revision].join(" · ")),
      el("p","This revision has more than one published dataset."),publicationChoices(data,selected=>{
        const args={...selected};
        const fields=operation===read ? ["status","kind","limit","offset"]
          : operation===graphTool ? ["status","content_key"] : operation===assetsTool ? ["limit","offset","expected_inventory"] : [];
        for (const key of fields) if (scope[key]!=null) args[key]=scope[key];
        if (operation===countsTool || operation===assetsTool) delete args.origin;
        request(operation,args);
      }));
  }
  else if (data.state === "publication_unavailable") lostPublication(data);
  else if (data.state === "asset_inventory_changed") inventoryChanged(data);
  else if (data.state === "ontology_graph") graphView(data);
  else if (data.state === "catalog_assets") assetsView(data);
  else if (data.state === "ready") ready(data);
  else if (data.state === "native_domain") nativeDomain(data);
  else if (data.domains || data.choices || data.state === "discovery_incomplete") directory(data);
  else root.append(heading("Catalog response unavailable", unavailable(data)));
  if (data.state !== "reader_home") {
    const controls = el("div", null, "controls");
    controls.append(action("Change project or location", () => {
      const scope = {project:data.domain?.project || input.project, location:data.domain?.location || input.location};
      ++ticket;
      busy = false;
      directoryReturn = undefined;
      detailReturn = undefined;
      input = {};
      render({state:"reader_home", preferred_connection:"google", scope});
      root.querySelector(".reader-search input").focus();
    }));
    root.querySelector("header")?.append(controls);
  }
  queueReaderContext();
}

function currentReaderView(includeChoices = true) {
  if (busy || !view || !root.querySelector("h1")) return {screen:busy ? "loading" : "unavailable"};
  const mapScope = root.querySelector(".map-selection")?.dataset.scope;
  const mapped = mapScope ? JSON.parse(mapScope) : null;
  const rows = view.domains || view.choices;
  const domain = view.domain || rows?.find(row => row.reference === mapped?.reference && row.project === mapped.project);
  const home = view.state === "reader_home";
  const selected = name => root.querySelector('select[aria-label="' + name + '"]');
  const revision = mapped?.revision || view.revision;
  const guard = mapped ? mapped.expected_publication
    : domain?.selected_publication?.revision === revision ? domain?.selected_publication?.fingerprint : undefined;
  const concept = selected("Concept"), relationship = selected("Relationship")?.selectedOptions[0];
  const projectPicker = home && root.querySelector('[name="available-projects"]');
  return {
    screen:view.state || (rows ? "directory" : "unavailable"),
    connection:(home && selected("Connection")?.value) || connection,
    project:(home ? root.querySelector('[name="project"]')?.value.trim() : domain?.project || input.project) || undefined,
    location:(home ? root.querySelector('[name="location"]')?.value.trim() : domain?.location || input.location) || undefined,
    reference:domain?.reference, revision, expected_publication:guard,
    status:view.filters?.status || view.status, kind:view.filters?.kind, content_key:view.content_key,
    concept:concept?.value || undefined, relationship:relationship?.value ? relationship.text : undefined,
    ...(includeChoices && {
      projects:projectPicker ? [...projectPicker.options].filter(opt => opt.value).map(opt => ({id:opt.value,label:opt.text})) : undefined,
      project_discovery:home ? root.querySelector(".project-discovery [aria-live]")?.textContent : undefined,
      domains:rows?.map(({id,title,reference,project,location}) => ({id,title,reference,project,location})),
      complete:rows ? view.complete !== false && view.next_offset == null && (view.total == null || view.total === rows.length) : undefined,
      analyses:view.filters?.kind === "analysis" ? view.records.map(({content_key,approval_status}) => ({content_key,approval_status})) : undefined,
      concepts:concept ? [...concept.options].filter(opt => opt.value).slice(0,100).map(opt => ({id:opt.value,label:opt.text})) : undefined,
      concept_count:concept ? concept.options.length - 1 : undefined,
    }),
  };
}

let contextTimer, lastContext, publishingContext = false;
function queueReaderContext() {
  if (!app.getHostCapabilities()?.updateModelContext?.text) return;
  clearTimeout(contextTimer);
  contextTimer = setTimeout(async () => {
    if (publishingContext) return;
    // Keep catalog data in scoped read tools. The host only needs the current
    // display selection and the names of its document tools to route a request.
    const selection = currentReaderView(false);
    const context = JSON.stringify({...selection, ...(liveNavigation && {view_tool:"navigate_reader_view"})});
    if (context === lastContext) return;
    publishingContext = true;
    try {
      await app.updateModelContext({content:[{type:"text",text:"Knowledge Catalog Reader selection " + context,
        annotations:{audience:["assistant"]}}]});
      lastContext = context;
    } catch { return; }
    finally { publishingContext = false; }
    queueReaderContext();
  }, 100);
}

async function navigateReaderView(options) {
  const state = currentReaderView(false), target = options.view;
  if (busy || !view || ["unavailable","loading"].includes(state.screen)) throw Error("Wait for the Reader view to finish loading.");
  async function show(tool, args) {
    const result = await request(tool, args);
    if (!result || view !== result) throw Error(statusLine.textContent || "A newer selection replaced the requested view.");
    return result;
  }
  if (target === "projects" || target === "directory") {
    const project = options.project || state.project;
    const location = options.location || (options.project ? undefined : state.location);
    const scope = {...(project && {project}), ...(location && {location})};
    if (target === "projects") {
      ++ticket;
      input = {}; directoryReturn = undefined; detailReturn = undefined;
      render({state:"reader_home", preferred_connection:state.connection, scope});
      const home = view;
      await projectDiscovery;
      if (home !== view || busy) throw Error("A newer selection replaced the project picker.");
    } else {
      connection = state.connection;
      await show(find, {...scope,...(options.query && {query:options.query})});
    }
    return currentReaderView();
  }
  if (target === "concept") {
    if (state.screen !== "ontology_graph" || !options.concept) throw Error("Open the ontology graph and supply a concept ID or label.");
    const wanted = options.concept;
    const exact = view.graph.nodes.find(node => node.id === wanted);
    const matches = exact ? [exact] : view.graph.nodes.filter(node => node.label === wanted);
    if (matches.length !== 1) throw Error("Choose a unique concept ID from the displayed graph.");
    const group = root.querySelector("#graph-group");
    if (group?.value && group.value !== matches[0].group_id) {
      group.value = ""; group.dispatchEvent(new Event("change"));
    }
    const picker = root.querySelector('select[aria-label="Concept"]');
    picker.value = matches[0].id;
    picker.dispatchEvent(new Event("change"));
    return currentReaderView();
  }

  let reference = options.reference || state.reference;
  if (!reference) throw Error("Choose a domain from the directory or supply its exact reference.");
  connection = state.connection;
  // Unqualified identifiers must resolve inside the visible project AND
  // location. Never let a short name guess between publications or data domains.
  let domain = view.domain?.reference === reference ? view.domain : null;
  if (!domain) {
    const matches = rows => rows.filter(row => row.reference === reference || row.id === reference.replace(/^@/,"") || row.title === reference);
    const visible = matches(view.domains || view.choices || []);
    if (visible.length === 1 && (visible[0].reference === reference || (view.complete !== false && view.next_offset == null
        && view.total === (view.domains || view.choices).length)))
      domain = visible[0];
    if (!domain && !googleReference(reference)) {
      const page = await show(find, {query:reference, ...(state.project && {project:state.project}),
        ...(state.location && {location:state.location})});
      const filtered = matches(page.domains || []);
      if (filtered.length !== 1 || page.complete === false || page.next_offset != null) {
        const outcome = page.complete === false || page.next_offset != null ? "discovery_incomplete"
          : filtered.length ? "choose_domain" : "no_exact_domain";
        return {...currentReaderView(),outcome};
      }
      domain = filtered[0];
    }
  }
  reference = domain?.reference || reference;
  const qualifiedHome = qualified.exec(reference), pin = snapshotPattern.exec(reference)?.groups;
  const refProject = domain?.project || qualifiedHome?.[1] || pin?.project;
  const refLocation = domain?.location || qualifiedHome?.[2] || pin?.location;
  if ((state.project && refProject && ![refProject,domain?.project_number].includes(state.project))
      || (state.location && refLocation && state.location !== refLocation))
    throw Error("The domain belongs to a different catalog home. Open its project and location first.");
  const current = state.reference === reference;
  const revision = options.revision ?? (current ? state.revision : domain?.revision);
  const guard = current && revision === state.revision ? state.expected_publication
    : domain?.selected_publication?.revision === revision ? domain?.selected_publication?.fingerprint : undefined;
  const scope = {reference, ...(refProject && {project:refProject}), ...(revision && {revision}), ...(guard && {expected_publication:guard})};
  if (target === "counts" || target === "assets") {
    await show(target === "counts" ? countsTool : assetsTool, scope);
    return currentReaderView();
  }
  const status = options.status ?? (current ? state.status : undefined) ?? "approved";
  if (target === "graph") {
    if (status === "all" && options.content_key) throw Error("Choose approved or pending for an exact graph.");
    const page = await show(read, {...scope,kind:"analysis",status,origin:"google"});
    if (page.state !== "ready") return currentReaderView();
    const records = page.records.filter(row => row.read_graph?.tool === graphTool && (!options.content_key || row.content_key === options.content_key));
    if (records.length === 1 && (options.content_key || (page.total === 1 && page.next_offset == null))) {
      const record = records[0], args = recordArguments(page,record);
      if (!matchesActionArguments(record.read_graph.arguments,args,false) || (record.read_graph.server && record.read_graph.server !== "knowledge-catalog-reader"))
        throw Error("The graph action does not match the selected domain and revision.");
      await show(graphTool, args);
    } else if (options.content_key) {
      if (page.next_offset != null) await show(graphTool, {...publicationScope(page.domain,page.revision),origin:"google",status,content_key:options.content_key});
      else throw Error("The selected domain has no visible graph matching that key and approval state.");
    } else return {...currentReaderView(),outcome:records.length || page.next_offset != null ? "choose_analysis" : "no_visible_graph"};
  } else {
    const kind = ["glossary","context","taxonomy"].includes(target) ? target
      : options.kind || (target === "records" && current && state.kind) || "all";
    const origin = view.origin === "editorial_workspace" ? "workspace" : view.origin?.startsWith("google_") ? "google" : undefined;
    await show(read, {...scope,kind,status, ...(current && origin && {origin})});
  }
  return currentReaderView();
}

function theme(ctx) {
  if (ctx?.theme) {
    applyDocumentTheme(ctx.theme);
    document.documentElement.dataset.theme = ctx.theme;
  }
  if (ctx?.styles?.variables) applyHostStyleVariables(ctx.styles.variables);
}

app.ontoolinput = ({arguments: args}) => {
  ++ticket;
  detailReturn = undefined;
  busy = true;
  hostInput = args || {};
  connection = hostInput.connection === "google" ? "google" : "configured";
  if (view) {
    root.replaceChildren(el("p","Reading the selected domain…","muted"));
    root.setAttribute("aria-busy","true");
    notice();
  }
  queueReaderContext();
};
app.ontoolcancelled = () => {
  ++ticket;
  detailReturn = undefined;
  busy = false;
  view = undefined;
  root.setAttribute("aria-busy","false");
  root.replaceChildren(heading("Catalog read cancelled"));
  notice();
  queueReaderContext();
};
app.ontoolresult = result => {
  ++ticket;
  busy = false;
  directoryReturn = undefined;
  detailReturn = undefined;
  try {
    const data = unwrap(result);
    input = hostInput;
    if (data.connection === "google") connection = "google";
    checkScope(data, input);
    render(data);
  }
  catch (err) {
    view = undefined;
    root.replaceChildren(heading("Catalog read unavailable"));
    root.setAttribute("aria-busy", "false");
    notice(String(err.message || err));
    queueReaderContext();
  }
};
app.onhostcontextchanged = theme;
function foundViewTools() {
  liveNavigation = true;
  queueReaderContext();
}
const registerWebTools = registerReaderChat(app, currentReaderView, navigateReaderView,
  inventoryKinds.map(([,kind]) => kind), foundViewTools);
root.addEventListener("change", queueReaderContext);
root.addEventListener("input", queueReaderContext);
root.addEventListener("click", queueReaderContext);
app.connect().then(async () => {
  theme(app.getHostContext());
  try { if (await registerWebTools()) foundViewTools(); }
  catch { /* A host can disable WebMCP for embedded documents. The MCP card still works. */ }
  queueReaderContext();
}).catch(() => {
  root.replaceChildren(heading("Catalog connection unavailable", "Read the tool result in your conversation."));
  root.setAttribute("aria-busy", "false");
});
