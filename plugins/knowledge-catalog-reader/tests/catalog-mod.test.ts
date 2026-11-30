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
  on("command.register", ($, e) => { commands.push(e.name); return { value: undefined }; });
  on("session.start", () => ({ cwd: "/work" }));
  await $.session.start({ surface: "desktop", isInteractive: true, cwd: "/work" });
  expect(commands).toEqual(["catalog"]);
});

for (const surface of ["terminal", "desktop", "vscode"]) {
  test(`${surface}: open without a cloud call, browse, select a revision, and switch scope`, async ($, on) => {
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
      if (e.tool === "get_catalog_counts") return result(counts);
      return result(e.args.project === project ? page : { ...page, total: 0, domains: [] });
    });
    const opened = await $.command.run({ command: "catalog", args: "" });
    expect(opened.text).toBeUndefined();
    const ui = await $.ui.mount({ ...pane, surface });
    expect(calls.length).toBe(0);
    expect(await ui.find({ key: "browse" })).toBeDefined();
    await ui.input({ key: "project", text: project, kind: "change" });
    await ui.input({ key: "location", text: location, kind: "change" });
    await ui.press({ key: "browse" });
    expect(calls[0]).toEqual({ name: "find_catalog_domains", connection: "google", project, location, limit: 5, offset: 0 });
    expect(await ui.find({ key: "domain-0" })).toBeDefined();
    await ui.press({ key: "domain-0" });
    expect(calls[1]).toEqual({ name: "get_catalog_counts", connection: "google", project, reference, revision: 3,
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

test("a scoped response containing another project is withheld", async ($, on) => {
  on("ui.open", () => ({ value: { isPlaced: false } }));
  on("mcp.connect", () => ({ value: { isConnected: true, server } }));
  on("mcp.call", () => result({ ...page, domains: [{ ...domain, project: "other-project" }] }));
  const answer = await $.command.run({ command: "catalog", args: "project " + project });
  expect(answer.text).toContain("unexpected project or location");
  expect(answer.text).not.toContain(domain.id + " · ");
});
