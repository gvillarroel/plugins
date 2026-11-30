// Optional browser proof. Resolve QA dependencies from the caller's scratch directory.
import assert from "node:assert/strict";
import { createRequire } from "node:module";
import { resolve } from "node:path";
import { fileURLToPath } from "node:url";

const require = createRequire(resolve("package.json"));
const { chromium } = require("playwright");
const { build } = require("esbuild");
const component = fileURLToPath(new URL("./scoped-view.mjs", import.meta.url)).replaceAll("\\", "/");
async function bundle(contents) {
  const result = await build({ stdin: { contents, resolveDir: process.cwd() }, bundle: true, write: false, format: "iife" });
  return result.outputFiles[0].text;
}

const viewCode = await bundle(`
  import { App } from "@modelcontextprotocol/ext-apps";
  import { mountScopedView } from ${JSON.stringify(component)};
  const app = new App({ name: "Fixture view", version: "1" }, { tools: {} });
  if (window.name === "right") Object.defineProperty(document, "modelContext", { value: undefined });
  const mount = mountScopedView({
    app, document, choices: { east: ["shared", "geology"], west: ["shared", "rivers"] },
    initial: { project: window.name === "left" ? "east" : "west", selection: "shared", count: 0 },
    async load(target, signal) {
      return (await app.callServerTool({ name: "read_summary", arguments: target }, { signal })).structuredContent;
    },
    render({ project, selection, count }) { document.querySelector("output").textContent = [project, selection, count].join("/"); }
  });
  window.webToolsReady = mount.webToolsReady;
  app.connect();
`);
const hostCode = await bundle(`
  import { AppBridge, PostMessageTransport } from "@modelcontextprotocol/ext-apps/app-bridge";
  window.bridges = {};
  window.ready = {};
  window.pending = [];
  window.mount = async (id, html) => {
    const frame = document.getElementById(id);
    const bridge = new AppBridge(null, { name: "Routing fixture", version: "1" }, { serverTools: {} },
      { hostContext: { theme: "light", displayMode: "inline", availableDisplayModes: ["inline"] } });
    window.bridges[id] = bridge;
    bridge.oninitialized = () => { window.ready[id] = true; };
    bridge.oncalltool = async ({ name, arguments: scope }) => {
      if (name !== "read_summary") throw Error("Unexpected server tool");
      const count = await new Promise(resolve => window.pending.push({ id, resolve }));
      return { content: [], structuredContent: { ...scope, count } };
    };
    await bridge.connect(new PostMessageTransport(frame.contentWindow, frame.contentWindow));
    frame.srcdoc = html;
  };
  window.call = (id, name, args = {}) => window.bridges[id].callTool({ name, arguments: args });
`);

const browser = await chromium.launch({
  channel: process.env.PLAYWRIGHT_CHROMIUM_CHANNEL || undefined,
  headless: true, args: ["--enable-experimental-web-platform-features"],
});
try {
  const page = await browser.newPage();
  const frames = ["left", "right"].map(id =>
    `<iframe id="${id}" name="${id}" sandbox="allow-scripts allow-same-origin" allow="tools"></iframe>`).join("");
  await page.route("https://panels.test/**", route => route.fulfill({ contentType: "text/html", body: frames }));
  await page.goto("https://panels.test/");
  await page.addScriptTag({ content: hostCode });
  const html = '<!doctype html><output aria-live="polite"></output><script>' + viewCode.replaceAll("</script", "<\\/script") + "</script>";
  await page.evaluate(html => Promise.all(["left", "right"].map(id => window.mount(id, html))), html);
  await page.waitForFunction(() => window.ready.left && window.ready.right);
  const left = page.frame({ name: "left" });
  const right = page.frame({ name: "right" });
  assert.equal(await left.locator("output").innerText(), "east/shared/0");
  assert.equal(await right.locator("output").innerText(), "west/shared/0");
  await page.evaluate(() => { window.old = window.call("left", "navigate_view", { selection: "geology" }); });
  await page.waitForFunction(() => window.pending.length === 1);
  await page.evaluate(() => { window.latest = window.call("left", "navigate_view", { project: "west", selection: "rivers" }); });
  await page.waitForFunction(() => window.pending.length === 2);
  await page.evaluate(() => window.pending[1].resolve(7));
  assert.equal((await page.evaluate(() => window.latest)).structuredContent.count, 7);
  await page.evaluate(() => window.pending[0].resolve(82));
  assert.equal((await page.evaluate(() => window.old)).isError, true);
  assert.equal(await left.locator("output").innerText(), "west/rivers/7");
  assert.equal(await right.locator("output").innerText(), "west/shared/0");
  assert.deepEqual(await page.evaluate(() => window.pending.map(request => request.id)), ["left", "left"]);
  assert.equal(await right.evaluate(() => window.webToolsReady), false);

  const hasWebTools = await left.evaluate(() => window.webToolsReady);
  if (hasWebTools) {
    const state = await left.evaluate(async () => {
      const tool = (await document.modelContext.getTools()).find(tool => tool.name === "inspect_view");
      return JSON.parse(await document.modelContext.executeTool(tool, {}));
    });
    assert.deepEqual(state, { project: "west", selection: "rivers", count: 7 });
  }
  await page.evaluate(() => window.bridges.left.teardownResource({}));
  const sibling = await page.evaluate(() => window.call("right", "inspect_view"));
  assert.deepEqual(sibling.structuredContent, { project: "west", selection: "shared", count: 0 });
  console.log(JSON.stringify({ browser: browser.version(), mcpApps: "passed", webMcp: hasWebTools ? "executed" : "unavailable" }));
} finally {
  await browser.close();
}
