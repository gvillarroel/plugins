import assert from "node:assert/strict";
import test from "node:test";
import { mountScopedView } from "./scoped-view.mjs";

const choices = { east: ["shared", "geology"], west: ["shared", "rivers"] };
const summary = (project, selection, count) => ({ project, selection, count });

function panel(project, document = {}) {
  const app = {};
  const renders = [];
  const requests = [];
  const mounted = mountScopedView({
    app, document, choices, initial: summary(project, "shared", 0),
    render: state => renders.push(state),
    load: (target, signal) => new Promise(resolve => requests.push({ target, signal, resolve })),
  });
  return { ...mounted, app, renders, requests, call: (name, args = {}) => app.oncalltool({ name, arguments: args }) };
}

test("MCP Apps routes identical tool names to their own panels and ignores late results", async () => {
  const left = panel("east");
  const right = panel("west");
  assert.equal(await left.webToolsReady, false);
  assert.deepEqual((await left.app.onlisttools()).tools.map(tool => tool.name), ["inspect_view", "navigate_view"]);
  const old = left.call("navigate_view", { selection: "geology" });
  const latest = left.call("navigate_view", { project: "west", selection: "rivers" });
  left.requests[1].resolve(summary("west", "rivers", 7));
  assert.deepEqual((await latest).structuredContent, summary("west", "rivers", 7));
  left.requests[0].resolve(summary("east", "geology", 32));
  assert.equal((await old).isError, true);
  assert.deepEqual((await left.call("inspect_view")).structuredContent, summary("west", "rivers", 7));
  assert.deepEqual((await right.call("inspect_view")).structuredContent, summary("west", "shared", 0));
  assert.equal(left.renders.length, 2);
  assert.equal(right.renders.length, 1);
  assert.equal(right.requests.length, 0);
});

test("rejects unexpected fields, foreign scopes and unrelated resource replies", async () => {
  const view = panel("east");
  for (const [name, args] of [
    ["inspect_view", { project: "west" }], ["navigate_view", { selection: "rivers" }],
    ["navigate_view", { project: "__proto__", selection: "shared" }],
    ["navigate_view", { selection: "shared", script: "edit" }], ["publish_view", {}],
  ]) assert.equal((await view.call(name, args)).isError, true);
  assert.equal(view.requests.length, 0);
  const pending = view.call("navigate_view", { selection: "shared" });
  view.requests[0].resolve(summary("west", "shared", 99));
  assert.equal((await pending).isError, true);
  assert.equal(view.renders.length, 1);
});

test("WebMCP shares the same view and teardown invalidates outstanding work and retained callbacks", async () => {
  const tools = new Map();
  const registry = { registerTool(tool, { signal }) {
    tools.set(tool.name, tool);
    signal.addEventListener("abort", () => tools.delete(tool.name), { once: true });
  } };
  const view = panel("west", { modelContext: registry });
  assert.equal(await view.webToolsReady, true);
  const navigate = tools.get("navigate_view").execute;
  const first = navigate({ selection: "rivers" });
  view.requests[0].resolve(summary("west", "rivers", 4));
  assert.deepEqual(JSON.parse(await first), (await view.call("inspect_view")).structuredContent);
  const late = navigate({ selection: "shared" });
  await view.app.onteardown();
  assert.equal(view.requests[1].signal.aborted, true);
  assert.equal(tools.size, 0);
  assert.equal(view.app.oncalltool, undefined);
  view.requests[1].resolve(summary("west", "shared", 26));
  await assert.rejects(late, /closed/);
  await assert.rejects(navigate({ selection: "shared" }), /closed/);
  assert.equal(view.renders.length, 2);
  view.dispose();
});

test("a blocked registry or partial registration leaves the MCP Apps handlers usable", async () => {
  let firstRegistration;
  const blockedGetter = { get modelContext() { throw Error("disallowed"); } };
  const partial = { modelContext: { async registerTool(tool, { signal }) {
    if (tool.name === "navigate_view") throw Error("unsupported");
    firstRegistration = signal;
  } } };
  for (const document of [blockedGetter, partial]) {
    const view = panel("east", document);
    assert.equal(await view.webToolsReady, false);
    assert.deepEqual((await view.call("inspect_view")).structuredContent, summary("east", "shared", 0));
  }
  assert.equal(firstRegistration.aborted, true);
});
