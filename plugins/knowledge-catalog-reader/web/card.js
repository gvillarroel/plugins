import { App, applyDocumentTheme, applyHostStyleVariables } from "@modelcontextprotocol/ext-apps";

const root = document.querySelector("#card");
const statusLine = document.querySelector("#status");
const app = new App({name: "Knowledge Catalog Reader", version: "1.0.0"}, {});
const find = "find_catalog_domains";
const read = "get_domain_consumption";
let view, busy = false, ticket = 0, input = {}, hostInput = {};
let directoryReturn;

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

function notice(message = "") { statusLine.textContent = message; }

const qualified = /^kc-domain:\/\/projects\/([^/]+)\/locations\/([^/]+)\/(domains|dataDomains)\/([^/]+)$/;
const legacy = "kc-domain://catalog/";

function matchesDomain(domain, {reference, project, location}, native = domain?.state === "native_domain") {
  if (!domain?.id || !domain.reference) return false;
  const sameProject = value => value === domain.project || value === domain.project_number;
  if ((project && !sameProject(project)) || (location && location !== domain.location)) return false;
  const actual = qualified.exec(domain.reference);
  const matchesHome = match => sameProject(match[1]) && match[2] === domain.location && match[4] === domain.id
    && (match[3] === "dataDomains") === native;
  if (actual ? !matchesHome(actual) : domain.reference !== legacy + domain.id || native) return false;
  const wanted = qualified.exec(reference);
  if (wanted) return !!actual && matchesHome(wanted);
  if (reference?.startsWith("kc-domain://projects/")) return false;
  if (reference?.startsWith(legacy)) return reference === legacy + domain.id;
  return !reference?.startsWith("@") || reference === "@" + domain.id;
}

function checkScope(data, args) {
  const error = "The response does not match the selected domain, revision or filters. Reopen the domain.";
  if (data?.choices || data?.domains) {
    const reference = data.choices ? args.reference : qualified.test(args.query) ? args.query : undefined;
    if (!(data.choices || data.domains).every(row => matchesDomain(row, {...args, reference}))) throw Error(error);
    return;
  }
  const native = data?.state === "native_domain";
  if (!native && data?.state !== "ready") return;
  if (!matchesDomain(data.domain, args, native)) throw Error(error);
  if (native) {
    const parent = `projects/${data.domain.project}/locations/${data.domain.location}/dataDomains/${data.domain.id}`;
    if (data.binding !== parent || !Array.isArray(data.bindings)
        || !data.bindings.every(row => row.name?.startsWith(parent + "/bindings/"))) throw Error(error);
    return;
  }
  if ((args.revision != null && data.revision !== args.revision)
      || (args.origin === "google" && data.origin !== "google_snapshot")
      || (args.origin === "workspace" && data.origin !== "editorial_workspace")
      || (args.status && data.filters.status !== args.status) || (args.kind && data.filters.kind !== args.kind))
    throw Error(error);
}

async function request(name, args, focus, fromDirectory) {
  if (busy || ![find, read].includes(name)) return;
  busy = true;
  const id = ++ticket;
  const controls = [...root.querySelectorAll("button:not(:disabled),select:not(:disabled)")];
  controls.forEach(node => { node.disabled = true; });
  root.setAttribute("aria-busy", "true");
  notice("Reading the catalog…");
  try {
    const data = unwrap(await app.callServerTool({name, arguments: args}));
    if (id !== ticket) return;
    checkScope(data, args);
    if (fromDirectory && ["ready", "native_domain"].includes(data.state)) directoryReturn = {view, input, domain:fromDirectory};
    input = args;
    render(data);
    (root.querySelector(focus || "h1") || root.querySelector("h1"))?.focus();
  } catch (err) {
    if (id === ticket) {
      // Restore the old page and its filters on a failed or stale revision.
      render(view);
      notice(String(err.message || err));
      root.querySelector(focus || "h1")?.focus();
    }
  } finally {
    if (id === ticket) {
      busy = false;
      root.setAttribute("aria-busy", "false");
    }
  }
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
  return {reference: data.domain.reference, revision: data.revision,
    origin: data.origin === "google_snapshot" ? "google" : "workspace",
    ...(data.domain.project && {project: data.domain.project}),
    status: data.filters.status, kind: data.filters.kind, limit: data.limit, offset: 0, ...extra};
}

function pages(total, offset, length, previous, next) {
  const nav = el("nav", null, "pager");
  nav.setAttribute("aria-label", "Result pages");
  if (total && length) nav.append(el("span", `${offset + 1}–${offset + length} of ${total}`, "muted"));
  if (previous) nav.append(action("Previous", previous));
  if (next) nav.append(action("Next", next));
  return nav;
}

function chosen(domain, ambiguous) {
  const args = {reference: domain.reference, ...(domain.project && {project: domain.project})};
  if (ambiguous) for (const k of ["origin", "status", "kind", "revision", "limit"]) {
    if (input[k] != null) args[k] = input[k];
  }
  return request(read, args, null, domain);
}

function discovery(data) {
  const incomplete = data.state === "discovery_incomplete" || data.complete === false || !!data.diagnostics?.length;
  if (!incomplete && !data.native_coverage?.length) return;
  const section = el("section");
  if (incomplete) {
    section.className = "target";
    section.append(el("h2", "Partial discovery"),
      el("p", "Some catalog requests were incomplete. Other matching domains may exist."));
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

function directory(data) {
  const ambiguous = data.state === "ambiguous", incomplete = data.state === "discovery_incomplete";
  const rows = data.domains ?? data.choices ?? [];
  root.append(heading(ambiguous ? "Choose a domain" : incomplete ? "Domain lookup incomplete" : "Catalog domains",
    ambiguous ? "Select the domain by project, region and resource type." : [input.project, input.location].filter(Boolean).join(" · ")));
  const list = el("ul", null, "rows");
  for (const row of rows) {
    const li = el("li");
    const choose = action(row.title, () => chosen(row, ambiguous));
    choose.dataset.domain = domainIdentity(row);
    const type = row.state === "native_domain" ? "Native data domain" : qualified.test(row.reference) ? "Editorial publication" : null;
    const label = [row.id, row.project || "Project unassigned", row.location, type].filter(Boolean).join(" · ");
    choose.setAttribute("aria-label", row.title + " · " + label);
    li.append(choose, el("p", label, "muted"));
    list.append(li);
  }
  const section = el("section");
  if (rows.length) section.append(list);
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

function tableLink(bq) {
  const match = /^\/\/bigquery\.googleapis\.com\/projects\/([^/]+)\/datasets\/([^/]+)\/tables\/([^/]+)$/.exec(bq.resource);
  if (!match) return null;
  const [, project, dataset, table] = match;
  const url = new URL("https://console.cloud.google.com/bigquery");
  url.search = new URLSearchParams({project, p: project, d: dataset, t: table, page: "table"});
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
  } else {
    panel.append(el("h2", "Editorial workspace"), details("MCP read", el("pre", JSON.stringify(route.mcp, null, 2))));
    if (data.scope_note) panel.append(details("Workspace review scope", el("p", data.scope_note)));
  }
  return panel;
}

function passageControl(record, index) {
  const area = el("div"), output = el("div");
  const button = action("Read cited passage", async () => {
    const scope = ticket, data = view;
    const args = {reference: data.domain.reference, content_key:record.content_key,
      revision:data.revision, origin:data.origin === "google_snapshot" ? "google" : "workspace",
      ...(data.domain.project && {project:data.domain.project}),
      status:record.approval_status, citation_index:typeof index === "function" ? index() : index};
    if (!Number.isInteger(args.citation_index) || args.citation_index < 0 || args.citation_index >= record.source_reference_count) {
      output.textContent = "Choose an available citation number.";
      return;
    }
    button.disabled = true;
    output.textContent = "Reading the cited document version…";
    try {
      const result = unwrap(await app.callServerTool({name:"read_catalog_citation",arguments:args}));
      if (scope !== ticket || !area.isConnected) return;
      if (result.state !== "ready" || !matchesDomain(result.domain, {...args, location:data.domain.location}, false)
          || domainIdentity(result.domain) !== domainIdentity(data.domain)
          || result.revision !== data.revision || result.origin !== data.origin || result.content_key !== args.content_key
          || result.approval_status !== args.status || result.citation_index !== args.citation_index)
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
    } catch (err) {
      if (scope === ticket && area.isConnected) output.textContent = String(err.message || err);
    } finally { if (area.isConnected) button.disabled = false; }
  });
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
      list.append(label,passageControl(record,()=>number.valueAsNumber - 1));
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
      [...root.querySelectorAll("[data-domain]")].find(btn => btn.dataset.domain === domainIdentity(prior.domain))?.focus();
    });
    root.append(back);
  }
}

function nativeDomain(data) {
  backToDirectory();
  root.append(heading(data.domain.title, ["Native data domain", data.domain.project, data.domain.location].join(" · ")));
  const status = el("section", null, "target");
  status.append(el("h2", "Editorial publication"),
    el("p", data.editorial_status === "unpublished" ? "No editorial snapshot is published for this domain."
      : "Google could not confirm whether this domain has a published editorial snapshot."),
    details("Catalog resource", el("code", data.binding), el("p", data.domain.reference)));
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
}

function ready(data) {
  const google = data.origin === "google_snapshot";
  backToDirectory();
  root.append(heading(data.domain.title, [google ? "Google Knowledge Catalog" : "Local workspace",
    data.domain.project || "Project unassigned", data.domain.location, "Revision " + data.revision].filter(Boolean).join(" · ")));
  if (data.newer_local_revision) root.append(el("p", "Workspace revision " + data.domain.revision + " is newer.", "muted"));
  root.append(target(data));
  const section = el("section"), bar = el("div", null, "controls");
  const kind = data.filters.kind === "all" ? "Records" : data.filters.kind[0].toUpperCase() + data.filters.kind.slice(1) + " records";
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
    const list = el("ul", null, "rows");
    for (const record of data.records) {
      const item = el("li");
      const title = data.filters.status === "all" ? record.label + " · " + record.approval_status : record.label;
      const row = details(title);
      row.addEventListener("toggle", () => {
        if (row.open && row.children.length === 1) {
          if (record.approval_status === "pending" && record.change) row.append(el("p", "Pending · " +
            ({added:"Addition",modified:"Edit",deleted:"Removal"}[record.change] || record.change), "muted"));
          row.append(el("code", record.content_key), citations(record));
        }
      });
      item.append(row); list.append(item);
    }
    section.append(list);
  }
  const next = data.next_page?.tool === read ? data.next_page.arguments : null;
  section.append(pages(data.total, data.offset, data.records.length,
    data.offset > 0 && (() => request(read, pinned(data, {offset: Math.max(0, data.offset-data.limit)}))),
    next && (() => request(read, pinned(data, {offset: next.offset})))));
  root.append(section);
}

function render(data) {
  if (!data) return;
  view = data;
  notice();
  root.replaceChildren();
  root.setAttribute("aria-busy", "false");
  if (data.state === "ready") ready(data);
  else if (data.state === "native_domain") nativeDomain(data);
  else if (data.domains || data.choices || data.state === "discovery_incomplete") directory(data);
  else root.append(heading("Catalog response unavailable", "Read the tool response in the conversation."));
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
  busy = true;
  hostInput = args || {};
  if (view) {
    root.replaceChildren(el("p","Reading the selected domain…","muted"));
    root.setAttribute("aria-busy","true");
    notice();
  }
};
app.ontoolcancelled = () => {
  ++ticket;
  busy = false;
  root.setAttribute("aria-busy","false");
  root.replaceChildren(heading("Catalog read cancelled"));
  notice();
};
app.ontoolresult = result => {
  ++ticket;
  busy = false;
  directoryReturn = undefined;
  try {
    const data = unwrap(result);
    input = hostInput;
    checkScope(data, input);
    render(data);
  }
  catch (err) {
    root.replaceChildren(heading("Catalog read unavailable"));
    root.setAttribute("aria-busy", "false");
    notice(String(err.message || err));
  }
};
app.onhostcontextchanged = theme;
app.connect().then(() => theme(app.getHostContext())).catch(() => {
  root.replaceChildren(heading("Catalog connection unavailable", "Read the tool result in your conversation."));
  root.setAttribute("aria-busy", "false");
});
