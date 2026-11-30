import { expect, test } from "claude-code/testing";

const pane = { plugin: "knowledge-catalog-reader", requestId: "knowledge-catalog", component: "Pane",
  surface: "desktop", viewport: { columns: 80, rows: 30 }, props: { title: "Knowledge Catalog",
    isFocused: true, placement: "dock", bodyColumns: 70, scroll: { offset: 0, bodyRows: 24 }, view: {} } } as const;
const connected = { value: { isConnected: true, server: "plugin:knowledge-catalog-reader:knowledge-catalog-reader" } };
const result = data => ({ value: { isError: false, content: [], structuredContent: data } });
const page = (projectIds, next = "") => result({ source: "google", discovery_note: null, next_page_token: next,
  projects: projectIds.map(id => ({ project_id: id, display_name: "Project " + id })) });
const domains = result({ domains: [], total: 0, next_offset: null, complete: true });

test("project discovery pages use opaque cursors and every selected ID is browsed explicitly", async ($, on) => {
  const calls = [];
  on("ui.open", () => ({ value: { isPlaced: true } }));
  on("mcp.connect", () => connected);
  on("mcp.call", ($, e) => {
    calls.push({ tool: e.tool, ...e.args });
    if (e.tool === "find_catalog_domains") return domains;
    return e.args.page_token ? page(["first-project", "other-project"]) : page(["first-project"], "opaque.token==");
  });
  await $.command.run({ command: "catalog", args: "project" });
  const ui = await $.ui.mount(pane);
  await ui.press({ key: "more-projects" });
  expect(await ui.find({ key: "more-projects" })).toBeUndefined();
  await ui.select({ key: "available-projects", value: "other-project" });
  expect(calls).toEqual([
    { tool: "list_reader_projects", connection: "google" },
    { tool: "list_reader_projects", connection: "google", page_token: "opaque.token==" },
    { tool: "find_catalog_domains", connection: "google", project: "other-project", offset: 0, limit: 5 },
  ]);
  await ui.press({ key: "refresh-projects" });
  expect(calls[calls.length - 1]).toEqual({ tool: "list_reader_projects", connection: "google" });
  expect(await ui.find({ key: "more-projects" })).toBeDefined();
  await ui.unmount();
});

test("failed discovery preserves manual project access and refresh retries the read", async ($, on) => {
  const calls = [];
  let enabled = false;
  on("ui.open", () => ({ value: { isPlaced: true } }));
  on("mcp.connect", () => connected);
  on("mcp.call", ($, e) => {
    calls.push(e.tool);
    if (e.tool === "find_catalog_domains") return domains;
    if (!enabled) return { deny: "Permission required to list projects." };
    return result({ source: "google", projects: [], next_page_token: "", discovery_note: null });
  });
  await $.command.run({ command: "catalog", args: "" });
  const ui = await $.ui.mount(pane);
  expect(await ui.find({ key: "available-projects" })).toBeUndefined();
  expect(await ui.find({ key: "project" })).toBeDefined();
  await ui.input({ key: "project", text: "private-project", kind: "change" });
  await ui.press({ key: "browse" });
  expect(calls).toEqual(["list_reader_projects", "find_catalog_domains"]);
  enabled = true;
  await ui.press({ key: "refresh-projects" });
  expect(await ui.find({ type: "Text", text: "No accessible projects returned by Google." })).toBeDefined();
  await ui.unmount();
});

test("the headless project chooser reports visible IDs and a partial list", async ($, on) => {
  on("ui.open", () => ({ value: { isPlaced: false } }));
  on("mcp.connect", () => connected);
  on("mcp.call", () => page(["first-project"], "more"));
  const answer = await $.command.run({ command: "catalog", args: "project" });
  expect(answer.text).toContain("Project first-project · first-project");
  expect(answer.text).toContain("More projects are available");
});

test("an explicit project supersedes a late discovery response", async ($, on) => {
  let started, finish;
  const pending = new Promise(resolve => { started = resolve; });
  const wait = new Promise(resolve => { finish = resolve; });
  const calls = [];
  on("ui.open", () => ({ value: { isPlaced: true } }));
  on("mcp.connect", () => connected);
  on("mcp.call", async ($, e) => {
    calls.push(e.tool);
    if (e.tool !== "list_reader_projects") return domains;
    started();
    await wait;
    return page(["older-project"]);
  });
  const opening = $.command.run({ command: "catalog", args: "" });
  await pending;
  try {
    await $.command.run({ command: "catalog", args: "project selected-project" });
  } finally { finish(); }
  await opening;
  const ui = await $.ui.mount(pane);
  expect(await ui.find({ key: "available-projects" })).toBeUndefined();
  expect(await ui.find({ type: "Text", text: "selected-project" })).toBeDefined();
  expect(calls).toEqual(["list_reader_projects", "find_catalog_domains"]);
  await ui.unmount();
});
