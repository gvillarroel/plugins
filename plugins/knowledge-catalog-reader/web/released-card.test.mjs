// Run against a fixture emitted by tools/check_catalog_desktop.py --emit-fixture.
import assert from "node:assert/strict";
import { mkdir, readFile } from "node:fs/promises";
import { dirname } from "node:path";
import { fileURLToPath } from "node:url";
import { build } from "esbuild";
import { chromium } from "playwright";

const [fixturePath, screenshotPath] = process.argv.slice(2);
if (!fixturePath || !screenshotPath) throw Error("Usage: node released-card.test.mjs FIXTURE.json SCREENSHOT.png");
const capture = JSON.parse(await readFile(fixturePath, "utf8"));
const isCurator = capture.plugin === "knowledge-catalog-domains";
assert.ok(isCurator || capture.plugin === "knowledge-catalog-reader");
assert.equal(capture.tool, isCurator ? "list_domains" : "open_catalog_reader");
assert.equal(capture.resource.mimeType, "text/html;profile=mcp-app");
assert.match(capture.bundleSha256, /^[a-f0-9]{64}$/);
if (isCurator) assert.deepEqual(capture.toolResult.structuredContent.domains, []);
else assert.equal(capture.toolResult.structuredContent.state, "reader_home");

const hostScript = await build({
  stdin: {
    contents: `
      import { AppBridge, PostMessageTransport } from "@modelcontextprotocol/ext-apps/app-bridge";
      window.mountReleasedCard = async ({ resource, tool, toolInput, toolResult }) => {
        const frame = document.querySelector("iframe");
        const bridge = new AppBridge(null, {name:"Knowledge Catalog desktop QA",version:"1"},
          {serverTools:{}}, {hostContext:{theme:"light", displayMode:"inline", availableDisplayModes:["inline"]}});
        window.callPanel = (name, args = {}) => bridge.callTool({name, arguments:args});
        window.panelTools = () => bridge.listTools({});
        window.unexpectedCalls = [];
        bridge.oncalltool = async ({name, arguments: args}) => {
          if (name === tool && !Object.keys(args ?? {}).length) return toolResult;
          if (tool === "open_catalog_reader" && name === "list_reader_projects"
              && ["google","configured"].includes(args.connection) && !args.page_token) {
            return {content:[],structuredContent:{source:"google",projects:[
              {project_id:"example-project",display_name:"Example project"}],next_page_token:"",discovery_note:null}};
          }
          if (tool === "list_domains" && name === "list_catalog_projects" && args.discover === true) {
            return {content:[],structuredContent:{projects:[],default_project:"",default_location:"",
              next_page_token:"",discovery_note:"No projects visible in this test profile."}};
          }
          window.unexpectedCalls.push(name);
          throw Error("Unexpected first-screen request: " + name);
        };
        bridge.oninitialized = async () => {
          await bridge.sendToolInput(toolInput);
          await bridge.sendToolResult(toolResult);
          window.delivered = true;
        };
        await bridge.connect(new PostMessageTransport(frame.contentWindow, frame.contentWindow));
        frame.srcdoc = resource.text;
      };
    `,
    resolveDir: fileURLToPath(new URL(".", import.meta.url)),
  },
  bundle: true, write: false, format: "iife", platform: "browser",
});

const browser = await chromium.launch();
try {
  const page = await browser.newPage({viewport:{width:960, height:isCurator ? 820 : 320}, colorScheme:"light", reducedMotion:"reduce"});
  const errors = [], external = [];
  page.on("pageerror", error => errors.push(error.message));
  await page.route("**/*", route => {
    if (route.request().url() === "https://host.test/") {
      return route.fulfill({contentType:"text/html", body:
        '<!doctype html><html lang="en"><style>body{margin:0;background:white}iframe{display:block;width:100vw;height:100vh;border:0}</style><iframe sandbox="allow-scripts" title="Knowledge Catalog"></iframe></html>'});
    }
    external.push(route.request().url());
    return route.abort();
  });
  await page.goto("https://host.test/");
  await page.addScriptTag({content:hostScript.outputFiles[0].text});
  await page.evaluate(data => window.mountReleasedCard(data), capture);
  await page.waitForFunction(() => window.delivered === true, null, {timeout:15000});
  const frame = page.frameLocator("iframe");
  const title = isCurator ? "Domain map" : "Knowledge Catalog Reader";
  const action = isCurator ? "Open published domains" : "Browse domains";
  await frame.getByRole("heading", {name:title, exact:true}).waitFor({timeout:8000});
  const control = frame.getByRole("button", {name:action, exact:true});
  await control.waitFor({timeout:8000});
  assert.ok(await control.isEnabled(), action + " should be available on a new installation");
  if (isCurator) {
    await frame.getByText("This editorial workspace has no registered domains.", {exact:true}).waitFor();
  } else {
    await frame.getByLabel("Available projects").selectOption("example-project");
    assert.equal(await frame.getByLabel("Project ID or number", {exact:true}).inputValue(), "example-project");
  }
  const geometry = await frame.locator("body").evaluate(node => ({
    opaque: self.origin === "null", width:node.getBoundingClientRect().width, height:node.getBoundingClientRect().height,
  }));
  assert.ok(geometry.opaque && geometry.width > 200 && geometry.height > 40, JSON.stringify(geometry));
  await mkdir(dirname(screenshotPath), {recursive:true});
  const png = await page.screenshot({path:screenshotPath, animations:"disabled"});
  const ink = await page.evaluate(async encoded => {
    const image = new Image();
    image.src = "data:image/png;base64," + encoded;
    await image.decode();
    const canvas = document.createElement("canvas");
    canvas.width = image.width;
    canvas.height = image.height;
    const ctx = canvas.getContext("2d");
    ctx.drawImage(image, 0, 0);
    const {data} = ctx.getImageData(0, 0, canvas.width, canvas.height);
    let inkSamples = 0;
    for (let i = 0; i < data.length; i += 32) {
      if (Math.max(data[i], data[i + 1], data[i + 2]) < 170) inkSamples++;
    }
    return inkSamples;
  }, png.toString("base64"));
  assert.ok(ink > 70, "The first screen painted too few dark pixels for a visible heading and controls");
  const panel = isCurator ? "curator" : "reader";
  const tools = await page.evaluate(() => window.panelTools());
  for (const name of ["inspect_" + panel + "_view", "navigate_" + panel + "_view"])
    assert.ok(tools.tools.some(tool => tool.name === name), "Missing document tool " + name);
  const inspect = await page.evaluate(id => window.callPanel("inspect_" + id + "_view"), panel);
  assert.ok(!inspect.isError && inspect.content.length > 0);
  const navigate = await page.evaluate(id => window.callPanel("navigate_" + id + "_view",
    id === "reader" ? {view:"projects", project:"release-project", location:"us-west1"} : {view:"projects"}), panel);
  assert.ok(!navigate.isError, JSON.stringify(navigate.content));
  if (isCurator) {
    const selector = frame.getByRole("dialog", {name:"Select project"});
    await selector.waitFor({timeout:5000});
    await selector.getByRole("button", {name:"Cancel", exact:true}).click();
  } else {
    assert.equal(await frame.getByLabel("Project ID or number", {exact:true}).inputValue(), "release-project");
  }
  if (isCurator) {
    await control.click();
    await frame.getByRole("dialog", {name:"Open published domains"}).waitFor({timeout:5000});
    await frame.getByLabel("Google Cloud project ID", {exact:true}).waitFor();
  } else {
    await frame.getByText("Connection settings", {exact:true}).click();
    await frame.locator("details[open]").first().waitFor();
  }
  assert.deepEqual(await page.evaluate(() => window.unexpectedCalls), []);
  assert.deepEqual(errors, [], "Packaged UI raised an uncaught browser error");
  assert.deepEqual(external, [], "The first screen needs an unpackaged external asset");
  console.log(`${capture.plugin} ${capture.version} | ${capture.tool} | rendered and interactive | MCPB ${capture.bundleSha256}`);
} finally {
  await browser.close();
}
