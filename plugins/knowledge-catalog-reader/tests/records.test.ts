import { expect, test } from "claude-code/testing";

const project = "demo-project", location = "us-central1";
const domain = { id: "harnesses", project, location, reference: `kc-domain://projects/${project}/locations/${location}/domains/harnesses`,
  revision: 4, selected_publication: { fingerprint: "c".repeat(64) } };
const server = "plugin:knowledge-catalog-reader:knowledge-catalog-reader";
const pane = { plugin: "knowledge-catalog-reader", component: "Pane", requestId: "knowledge-catalog", surface: "desktop",
  viewport: { columns: 100, rows: 40 }, props: { title: "Knowledge Catalog", isFocused: true, bodyColumns: 84,
    placement: "dock", scroll: { offset: 0, bodyRows: 32 }, view: {} } } as const;
const reply = data => ({ value: { isError: false, content: [], structuredContent: data } });
const directory = { domains: [domain], complete: true, total: 1, next_offset: null };
const counters = { state: "catalog_counts", domain, revision: domain.revision, records: { approved: 1, pending: 6 } };
const scope = { project, reference: domain.reference, revision: 4, origin: "google", connection: "google",
  expected_publication: domain.selected_publication.fingerprint };

function record(kind, status, index) {
  return { label: `${status} ${kind} entry ${index}`, category: kind, content_key: `record/${kind}/entry-${index}`,
    approval_status: status, taxonomy_link: kind === "taxonomy" ? { state: "asserted", broader_id: "delivery" } : undefined };
}
function matches(args, values) {
  for (const [key, value] of Object.entries(values)) expect(args[key]).toBe(value);
}
function install(on, read) {
  on("ui.open", () => ({ value: { isPlaced: true } }));
  on("mcp.connect", () => ({ value: { isConnected: true, server } }));
  on("mcp.call", ($, e) => {
    if (e.tool === "find_catalog_domains") return reply(e.args.project === project ? directory : { domains: [], total: 0, next_offset: null });
    if (e.tool === "get_catalog_counts") return reply(counters);
    matches(e.args, scope);
    return reply(read(e));
  });
}

test("desktop selects four sections and both approval states, pages labels, and reads the pinned original", async ($, on) => {
  const calls = [];
  install(on, e => {
    calls.push(e);
    const args = e.args;
    if (e.tool === "read_catalog_record") {
      matches(args, { content_key: "record/taxonomy/entry-5", status: "pending" });
      return { state: "ready", origin: "google_snapshot", domain, revision: 4, ...record("taxonomy","pending",5),
        description: "Categorizes a managed deployment.", value_state: "available", value: "α".repeat(1100) + "Final paragraph." };
    }
    expect(e.tool).toBe("get_domain_consumption");
    expect(args.limit).toBe(5);
    const total = args.status === "approved" ? 0 : 6;
    const records = Array.from({ length: Math.min(5, total - args.offset) }, (_, i) => record(args.kind,args.status,i+args.offset));
    return { state: "ready", origin: "google_snapshot", domain, revision: 4, records, total, limit: 5, offset: args.offset,
      next_offset: total > args.offset + 5 ? 5 : null, filters: { status: args.status, kind: args.kind } };
  });
  await $.command.run({ command: "catalog", args: "project " + project + " " + location });
  const ui = await $.ui.mount(pane);
  await ui.press({ key: "domain-0" });
  await ui.press({ key: "record-browser" });
  expect(await ui.find({ type: "Text", text: "Sources · No approved records in this revision." })).toBeDefined();
  await ui.select({ key: "record-approval", value: "pending" });
  for (const kind of ["source", "glossary", "context", "taxonomy"]) {
    if (kind !== "source") await ui.select({ key: "record-section", value: kind });
    expect(await ui.find({ type: "Button", text: "pending " + kind + " entry 0" })).toBeDefined();
  }
  await ui.press({ key: "records-next" });
  expect(await ui.find({ type: "Text", text: "Taxonomy · pending · 6–6 of 6" })).toBeDefined();
  await ui.press({ key: "record-0" });
  expect(await ui.find({ type: "Text", text: "Categorizes a managed deployment." })).toBeDefined();
  expect(await ui.find({ type: "Text", text: "Broader term: delivery" })).toBeDefined();
  await ui.press({ key: "record-value" });
  await ui.press({ key: "value-next" });
  expect(await ui.find({ type: "Text", text: "Final paragraph." })).toBeDefined();
  await ui.press({ key: "records-previous" });
  expect(await ui.find({ key: "record-value" })).toBeUndefined();
  await $.command.run({ command: "catalog", args: "project next-project" });
  expect(await ui.find({ key: "record-browser" })).toBeUndefined();
  expect(await ui.find({ key: "record-0" })).toBeUndefined();
  expect(calls.length).toBe(8);
  await ui.unmount();
});

test("withholds cross-publication pages and record details with the wrong approval", async ($, on) => {
  let wrongPage = true;
  install(on, e => {
    const row = record("source", "approved", 0);
    if (e.tool === "read_catalog_record") return { state: "ready", origin: "google_snapshot", domain, revision: 4,
      ...row, approval_status: "pending", value_state: "available", description: "Foreign record" };
    return { state: "ready", origin: "google_snapshot", domain: wrongPage ? { ...domain, location: "europe-west1" } : domain,
      revision: 4, records: [row], total: 1, offset: 0, limit: 5, next_offset: null, filters: { kind: "source", status: "approved" } };
  });
  await $.command.run({ command: "catalog", args: "project " + project });
  const ui = await $.ui.mount(pane);
  await ui.press({ key: "domain-0" });
  await ui.press({ key: "record-browser" });
  expect(await ui.find({ type: "Text", text: "The records do not match the selected publication and filters." })).toBeDefined();
  expect(await ui.find({ key: "record-0" })).toBeUndefined();
  wrongPage = false;
  await ui.press({ key: "records-close" });
  await ui.press({ key: "record-browser" });
  await ui.press({ key: "record-0" });
  expect(await ui.find({ type: "Text", text: "The returned record does not match the selected publication and entry." })).toBeDefined();
  expect(await ui.find({ type: "Text", text: "Foreign record" })).toBeUndefined();
  await ui.unmount();
});


test("changing domains in the same project clears details even for identical record keys", async ($, on) => {
  const next = { ...domain, id: "processes", revision: 7, reference: domain.reference.replace("harnesses", "processes"),
    selected_publication: { fingerprint: "f".repeat(64) } };
  const key = "record/source/shared";
  on("ui.open", () => ({ value: { isPlaced: true } }));
  on("mcp.connect", () => ({ value: { isConnected: true, server } }));
  on("mcp.call", ($, e) => {
    if (e.tool === "find_catalog_domains") return reply({ ...directory, domains: [domain, next], total: 2 });
    const target = e.args.reference === domain.reference ? domain : next;
    matches(e.args, { project, reference: target.reference, revision: target.revision, expected_publication: target.selected_publication.fingerprint });
    if (e.tool === "get_catalog_counts") return reply({ ...counters, domain: target, revision: target.revision });
    const identity = { state: "ready", origin: "google_snapshot", domain: target, revision: target.revision };
    const row = { category: "source", approval_status: "approved", label: target.id + " document", content_key: key };
    if (e.tool === "read_catalog_record") return reply({ ...identity, ...row, value_state: "available",
      description: target.id + " document body", value: "Source for " + target.id });
    return reply({ ...identity, records: [row], total: 1, limit: 5, offset: 0, next_offset: null, filters: { kind: "source", status: "approved" } });
  });
  await $.command.run({ command: "catalog", args: "project " + project });
  const ui = await $.ui.mount(pane);
  await ui.press({ key: "domain-0" });
  await ui.press({ key: "record-browser" });
  await ui.press({ key: "record-0" });
  expect(await ui.find({ type: "Text", text: "harnesses document body" })).toBeDefined();
  await ui.press({ key: "domain-1" });
  expect(await ui.find({ type: "Text", text: "harnesses document body" })).toBeUndefined();
  expect(await ui.find({ key: "record-0" })).toBeUndefined();
  await ui.press({ key: "record-browser" });
  await ui.press({ key: "record-0" });
  expect(await ui.find({ type: "Text", text: "processes document body" })).toBeDefined();
  await ui.unmount();
});
