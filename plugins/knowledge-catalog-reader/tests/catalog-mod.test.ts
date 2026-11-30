import { expect, test } from "claude-code/testing";

const pane = {
  plugin: "knowledge-catalog-reader", component: "Pane", requestId: "knowledge-catalog",
  viewport: { columns: 86, rows: 30 },
  props: { title: "Knowledge Catalog", isFocused: true, bodyColumns: 60, placement: "dock",
    scroll: { offset: 0, bodyRows: 24 }, view: {} },
} as const;
const project = "demo-project";
const location = "us-central1";
const reference = `kc-domain://projects/${project}/locations/${location}/domains/example`;
const domain = { id: "example", project, location, revision: 3, reference,
  selected_publication: { fingerprint: "a".repeat(64) } };
const measure = { approved: 3, pending: 2 };
const counts = { state: "catalog_counts", origin: "google_bigquery_counts", backend: "gcloud", connection: "google",
  domain, revision: 3, records: measure, definitions: measure, context: measure,
  categories: { ontology: { approved: 1, pending: 4 } } };
const page = { domains: [domain], backend: "gcloud", connection: "google", complete: true, limit: 5,
  offset: 0, total: 1, next_offset: null };
const server = "plugin:knowledge-catalog-reader:knowledge-catalog-reader";
const result = data => ({ value: { isError: false, content: [{ type: "text", text: JSON.stringify(data) }], structuredContent: data } });

test("registers a single command without colliding with the catalog-project skill", async ($, on) => {
  const commands = [];
  const tools = [];
  on("tool.register", ($, e) => { tools.push(e.name); return { value: { tool: e.name } }; });
  on("command.register", ($, e) => { commands.push(e.name); return { value: undefined }; });
  on("session.start", () => ({ cwd: "/work" }));
  await $.session.start({ surface: "desktop", isInteractive: true, cwd: "/work" });
  expect(commands).toEqual(["catalog"]);
  expect(tools).toEqual(["navigate_catalog"]);
});

for (const surface of ["terminal", "desktop", "vscode"]) {
  test(`${surface}: discover projects on open, select one, inspect a revision and switch scope`, async ($, on) => {
    const calls = [];
    let closes = 0;
    on("ui.open", () => ({ value: { isPlaced: true } }));
    on("ui.close", () => { closes++; return { value: undefined }; });
    on("mcp.connect", ($, e) => {
      expect(e.server).toBe("knowledge-catalog-reader");
      return { value: { isConnected: true, server } };
    });
    on("mcp.call", ($, e) => {
      expect(e.server).toBe(server);
      calls.push({ name: e.tool, ...e.args });
      if (e.tool === "list_reader_projects") return result({ source: "google", projects: [
        { project_id: project, display_name: "Demo project" }], next_page_token: "", discovery_note: null });
      if (e.tool === "get_catalog_counts") return result(counts);
      return result(e.args.project === project ? page : { ...page, total: 0, domains: [] });
    });
    const opened = await $.command.run({ command: "catalog", args: "" });
    expect(opened.text).toBeUndefined();
    const ui = await $.ui.mount({ ...pane, surface });
    expect(calls).toEqual([{ name: "list_reader_projects", connection: "google" }]);
    expect(await ui.find({ key: "browse" })).toBeDefined();
    await ui.input({ key: "location", text: location, kind: "change" });
    await ui.select({ key: "available-projects", value: project });
    expect(calls[1]).toEqual({ name: "find_catalog_domains", connection: "google", project, location, limit: 5, offset: 0 });
    expect(await ui.find({ key: "domain-0" })).toBeDefined();
    await ui.press({ key: "domain-0" });
    expect(calls[2]).toEqual({ name: "get_catalog_counts", connection: "google", project, reference, revision: 3,
      expected_publication: domain.selected_publication.fingerprint });
    expect(await ui.find({ type: "Text", text: "Ontology: 1 approved · 4 pending" })).toBeDefined();
    await $.command.run({ command: "catalog", args: "project other-project europe-west1" });
    expect(await ui.find({ type: "Text", text: "No domains found in this scope." })).toBeDefined();
    expect(await ui.find({ key: "domain-0" })).toBeUndefined();
    expect(await ui.find({ type: "Text", text: "Ontology: 1 approved · 4 pending" })).toBeUndefined();
    await ui.press({ key: "close" });
    expect(closes).toBe(1);
    await ui.unmount();
  });
}

test("scope errors and unrelated panes retain host behavior", async ($, on) => {
  on("ui.render", () => ({ type: "Text", props: {}, children: ["Host pane"] }));
  expect((await $.command.run({ command: "catalog", args: "project ../file" })).text).toContain("valid GCP");
  expect((await $.command.run({ command: "catalog", args: "project demo-project bad/region" })).text).toContain("Cloud location");
  const ui = await $.ui.mount({ ...pane, requestId: "other-pane", surface: "desktop" });
  expect(await ui.find({ type: "Text", text: "Host pane" })).toBeDefined();
  await ui.unmount();
});

test("startup remains useful if panels or the MCP server are unavailable", async ($, on) => {
  on("ui.open", () => ({ value: { isPlaced: false } }));
  on("mcp.connect", () => ({ value: { isConnected: false, reason: "disabled", message: "Reader is disabled." } }));
  const answer = await $.command.run({ command: "catalog", args: "project " + project });
  expect(answer.text).toContain("interactive Claude Code terminal");
  expect(answer.text).toContain("Reader is disabled.");
});

test("paging follows the displayed scope while the next project is still a draft", async ($, on) => {
  const calls = [];
  on("ui.open", () => ({ value: { isPlaced: true } }));
  on("mcp.connect", () => ({ value: { isConnected: true, server } }));
  on("mcp.call", ($, e) => {
    calls.push(e.args);
    const domains = e.args.offset ? [domain] : Array.from({ length: 5 }, (_, i) => ({
      ...domain, id: "domain-" + i, reference: reference.replace("/example", "/domain-" + i),
    }));
    return result({ ...page, domains, offset: e.args.offset, next_offset: e.args.offset ? null : 5, total: 6 });
  });
  await $.command.run({ command: "catalog", args: "project " + project + " " + location });
  const ui = await $.ui.mount({ ...pane, surface: "desktop" });
  await ui.input({ key: "project", text: "next-project", kind: "change" });
  await ui.press({ key: "next" });
  await ui.press({ key: "previous" });
  expect(calls.map(c => [c.project, c.location, c.offset])).toEqual([
    [project, location, 0], [project, location, 5], [project, location, 0],
  ]);
  await ui.unmount();
});

const secondDomain = { ...domain, id: "second", revision: 7, reference: reference.replace("/example", "/second") };
const analysisKey = "topic/model/analysis";
const analysisRecord = { category: "analysis", content_key: analysisKey, label: "Domain model", approval_status: "pending", read_graph: {} };
function analysisPage(d, args) {
  const records = args.status === "approved" ? [] : [analysisRecord];
  return { state: "ready", origin: "google_snapshot", domain: d, revision: d.revision,
    filters: { kind: "analysis", status: args.status }, offset: 0, limit: 4, next_offset: null, total: records.length, records };
}
function sampleGraph(d) {
  const label = d.id === domain.id ? "Memory & cache" : "Archive";
  const nodes = ["Agent", label, ...Array.from({ length: 7 }, (_, i) => "Concept " + i)].map((name, i) => ({
    id: "n" + i, label: name, definition: "Definition of " + name,
  }));
  const edges = nodes.slice(1).map((n, i) => ({
    from_id: i ? n.id : "n0", to_id: i ? "n0" : n.id, predicate: i ? "belongs to" : "reads",
  }));
  return { state: "ontology_graph", origin: "google_snapshot", domain: d, revision: d.revision,
    content_key: analysisKey, approval_scope: "analysis_record", approval_status: "pending", status: "pending",
    topic_id: "model", projection: { kind: "pane", offset: 0, next_offset: null, node_count: nodes.length,
      edge_count: edges.length, sha256: "c".repeat(64) }, graph: { nodes, edges, domain_id: d.id, topic_id: "model" } };
}
for (const surface of ["desktop", "vscode", "terminal"]) {
  test(`${surface}: navigate a scoped ontology, direction, adjacent nodes, pages and a second domain`, async ($, on) => {
    const calls = [];
    on("ui.open", () => ({ value: { isPlaced: true } }));
    on("mcp.connect", () => ({ value: { isConnected: true, server } }));
    on("mcp.call", ($, e) => {
      const selected = e.args.reference === secondDomain.reference ? secondDomain : domain;
      calls.push({ name: e.tool, ...e.args });
      if (e.tool === "find_catalog_domains") return result({ ...page, total: 2, domains: [domain, secondDomain] });
      if (e.tool === "get_catalog_counts") return result({ ...counts, domain: selected, revision: selected.revision });
      if (e.tool === "get_domain_consumption") return result(analysisPage(selected, e.args));
      expect(e.tool).toBe("read_catalog_graph");
      return result(sampleGraph(selected));
    });
    await $.command.run({ command: "catalog", args: "project " + project + " " + location });
    const ui = await $.ui.mount({ ...pane, surface });
    await ui.press({ key: "domain-0" });
    await ui.press({ key: "ontology-open" });
    expect(await ui.find({ type: "Text", text: "No approved ontology analyses in this revision." })).toBeDefined();
    await ui.select({ key: "ontology-status", value: "pending" });
    const last = calls[calls.length-1];
    expect(last).toEqual({ name: "read_catalog_graph", ...{
      reference, revision: 3, project, expected_publication: domain.selected_publication.fingerprint },
      connection: "google", origin: "google", status: "pending", content_key: analysisKey, projection: "pane", offset: 0 });
    expect(await ui.find({ type: "Text", text: "model · 9 concepts · 8 relationships" })).toBeDefined();
    const diagram = await ui.find({ type: "Svg" });
    if (surface === "terminal") expect(diagram).toBeUndefined();
    else expect(diagram).toBeDefined();
    expect(await ui.find({ type: "Button", text: "Agent — reads → Memory & cache" })).toBeDefined();
    await ui.press({ key: "relationship-0" });
    expect(await ui.find({ type: "Text", text: "Definition of Memory & cache" })).toBeDefined();
    expect(await ui.find({ type: "Button", text: "Agent — reads → Memory & cache" })).toBeDefined();
    await ui.press({ key: "relationship-0" });
    await ui.press({ key: "more-edges" });
    expect(await ui.find({ type: "Button", text: "Concept 3 — belongs to → Agent" })).toBeDefined();
    await ui.press({ key: "more-concepts" });
    expect(await ui.find({ type: "Text", text: "Definition of Concept 6" })).toBeDefined();
    await ui.press({ key: "domain-1" });
    expect(await ui.find({ key: "relationship-0" })).toBeUndefined();
    await ui.press({ key: "ontology-open" });
    await ui.select({ key: "ontology-status", value: "pending" });
    expect(await ui.find({ type: "Button", text: "Agent — reads → Archive" })).toBeDefined();
    expect(await ui.find({ type: "Button", text: "Agent — reads → Memory & cache" })).toBeUndefined();
    expect(calls[calls.length-1].reference).toBe(secondDomain.reference);
    await ui.unmount();
  });
}
for (const wrong of [secondDomain, { ...domain, selected_publication: { fingerprint: "b".repeat(64) } }]) {
test("withhold a graph from a different domain or publication: " + wrong.id, async ($, on) => {
  on("ui.open", () => ({ value: { isPlaced: true } }));
  on("mcp.connect", () => ({ value: { isConnected: true, server } }));
  on("mcp.call", ($, e) => {
    if (e.tool === "find_catalog_domains") return result(page);
    if (e.tool === "get_catalog_counts") return result(counts);
    if (e.tool === "get_domain_consumption") return result(analysisPage(domain, e.args));
    return result(sampleGraph(wrong));
  });
  await $.command.run({ command: "catalog", args: "project " + project });
  const ui = await $.ui.mount({ ...pane, surface: "desktop" });
  await ui.press({ key: "domain-0" });
  await ui.press({ key: "ontology-open" });
  await ui.select({ key: "ontology-status", value: "pending" });
  expect(await ui.find({ type: "Text", text: "The ontology does not match the selected analysis." })).toBeDefined();
  expect(await ui.find({ key: "relationship-0" })).toBeUndefined();
  await ui.unmount();
});
}

test("a denied counts call leaves independent published revision reads available", async ($, on) => {
  on("ui.open", () => ({ value: { isPlaced: true } }));
  on("mcp.connect", () => ({ value: { isConnected: true, server } }));
  on("mcp.call", ($, e) => {
    if (e.tool === "find_catalog_domains") return result(page);
    if (e.tool === "get_catalog_counts") return { deny: "This call requires permission." };
    return result(analysisPage(domain, e.args));
  });
  await $.command.run({ command: "catalog", args: "project " + project });
  const ui = await $.ui.mount({ ...pane, surface: "desktop" });
  await ui.press({ key: "domain-0" });
  await ui.press({ key: "ontology-open" });
  expect(await ui.find({ type: "Text", text: "No approved ontology analyses in this revision." })).toBeDefined();
  await ui.unmount();
});

test("a scoped response containing another project is withheld", async ($, on) => {
  on("ui.open", () => ({ value: { isPlaced: false } }));
  on("mcp.connect", () => ({ value: { isConnected: true, server } }));
  on("mcp.call", () => result({ ...page, domains: [{ ...domain, project: "other-project" }] }));
  const answer = await $.command.run({ command: "catalog", args: "project " + project });
  expect(answer.text).toContain("unexpected project or location");
  expect(answer.text).not.toContain(domain.id + " · ");
});

const navigationTool = "mcp__knowledge-catalog-reader__navigate_catalog";

function navigationBackend(on, phased = false, changed = false) {
  on("ui.open", () => ({ value: { isPlaced: true } }));
  on("mcp.connect", () => ({ value: { isConnected: true, server } }));
  on("mcp.call", ($, e) => {
    const args = e.args;
    if (e.tool === "find_catalog_domains") {
      expect(args.query).toBe("@example");
      return result(page);
    }
    if (e.tool === "get_catalog_counts") return result(counts);
    if (e.tool === "read_catalog_graph") {
      const data = sampleGraph(domain);
      if (phased) {
        if (args.offset === 0) {
          data.graph.edges = [];
          data.projection.next_offset = data.graph.nodes.length;
        } else {
          data.projection.offset = data.graph.nodes.length;
          data.graph.nodes = [];
          if (changed) data.projection.sha256 = "d".repeat(64);
        }
      }
      return result(data);
    }
    if (args.kind === "analysis") return result(analysisPage(domain, args));
    const rows = [{ label: "Pending term", category: args.kind, approval_status: args.status, content_key: "record/glossary/term" }];
    return result({ state: "ready", domain, origin: "google_snapshot", revision: domain.revision, filters: { kind: args.kind, status: args.status },
      records: rows, total: 1, offset: 0, limit: 5, next_offset: null });
  });
}

for (const surface of ["desktop", "terminal", "vscode"]) {
  test(surface + ": main conversation commands and the model tool update one mounted pane", async ($, on) => {
    navigationBackend(on, true);
    const ui = await $.ui.mount({ ...pane, surface });
    const opened = await $.command.run({ command: "catalog", args: "open demo-project us-central1 example ontology pending" });
    expect(opened.text).toContain("9 concepts · 8 relationships");
    expect(await ui.find({ key: "relationship-0" })).toBeDefined();
    const selected = await $.tool.call({ tool: navigationTool, section: "glossary", status: "pending" });
    expect(selected.result).toContain("Pending term");
    expect(await ui.find({ type: "Button", text: "Pending term" })).toBeDefined();
    expect(await ui.find({ key: "relationship-0" })).toBeUndefined();
    await $.command.run({ command: "catalog", args: "view ontology approved" });
    expect(await ui.find({ type: "Text", text: "No approved ontology analyses in this revision." })).toBeDefined();
    expect(await ui.find({ key: "record-0" })).toBeUndefined();
    await ui.unmount();
  });
}

test("the pane withholds pages from different physical analyses", async ($, on) => {
  navigationBackend(on, true, true);
  const r = await $.tool.call({ tool: navigationTool, project, location, domain: "example", section: "ontology", status: "pending" });
  expect(r.result).toContain("pages do not match");
  const ui = await $.ui.mount({ ...pane, surface: "desktop" });
  expect(await ui.find({ key: "relationship-0" })).toBeUndefined();
  await ui.unmount();
});

test("a missing selection, invalid approval or ambiguous domain never reads another publication", async ($, on) => {
  const calls = [];
  on("ui.open", () => ({ value: { isPlaced: true } }));
  on("mcp.connect", () => ({ value: { isConnected: true, server } }));
  on("mcp.call", ($, e) => {
    calls.push(e.tool);
    return result({ ...page, total: 2, domains: [domain, { ...domain, state: "native_domain", revision: null }] });
  });
  expect((await $.command.run({ command: "catalog", args: "view glossary pending" })).text).toContain("Select a domain");
  expect((await $.tool.call({ tool: navigationTool, project, domain: "example", section: "ontology", status: "any" })).result).toContain("approval filter");
  expect((await $.tool.call({ tool: navigationTool, project, location, domain: "example" })).result).toContain("Several domains");
  expect(calls).toEqual(["find_catalog_domains"]);
});
