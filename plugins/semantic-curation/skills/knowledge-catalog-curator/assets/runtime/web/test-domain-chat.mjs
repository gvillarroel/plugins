/**
 * Chat widget regression test. Run from the runtime directory with Node 20+,
 * uv, npm and Chromium. The test creates a temporary two-domain catalog.
 *
 *   npm ci --prefix web
 *   npm install --prefix web --no-save --package-lock=false playwright@1.57.0
 *   npm exec --prefix web -- playwright install chromium
 *   uv run node web/test-domain-chat.mjs
 *
 * KC_QA_BROWSER_CHANNEL optionally selects an installed browser, e.g. chrome.
 * KC_QA_PYTHON and KC_QA_PLAYWRIGHT_MODULE can select existing test runtimes.
 * KC_QA_HOST_NAME selects the advertised name of the MCP Apps host fixture.
 */
import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { execFileSync } from "node:child_process";
import { mkdtemp, readFile, rm } from "node:fs/promises";
import { createRequire } from "node:module";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { Client } from "@modelcontextprotocol/client";
import { StdioClientTransport } from "@modelcontextprotocol/client/stdio";
import { build } from "esbuild";

const web = dirname(fileURLToPath(import.meta.url));
const python = process.env.KC_QA_PYTHON || "python";
const { chromium } = createRequire(import.meta.url)(
  process.env.KC_QA_PLAYWRIGHT_MODULE || "playwright",
);
const scratchRoot = resolve(tmpdir());
const home = await mkdtemp(join(scratchRoot, "kc-domain-chat-test-"));
const env = {
  ...process.env,
  PYTHONPATH: resolve(web, "../src"),
  KC_HOME: home,
};
const client = new Client({ name: "domain-chat-test", version: "1" });
const project = "kc-widget-test";
const region = "europe-west1";
const secondProject = "kc-widget-west";
const secondRegion = "us-west1";
const remotePath = `projects/${project}/locations/${region}/dataDomains/`;
const storedSalesBinding = remotePath + "ventas";
let browser;

function deferred() {
  let resolve;
  const promise = new Promise((done) => {
    resolve = done;
  });
  return { promise, resolve };
}

// This function runs in the fixture's browser. Its only dependencies are the
// official SDK classes supplied by the bundle and the forwarded stdio tool.
async function mount(html, initial, hostName, AppBridge, PostMessageTransport) {
  const iframe = document.querySelector("iframe:last-of-type");
  const bridge = new AppBridge(
    null,
    { name: hostName, version: "1" },
    { serverTools: {}, downloadFile: {}, openLinks: {}, message:{text:{}}, updateModelContext: { structuredContent: {} } },
    {
      hostContext: {
        theme: "light",
        displayMode: "inline",
        availableDisplayModes: ["inline"],
      },
    },
  );
  (window.curatorPanels ??= []).push(bridge);
  window.listViewTools = () => bridge.listTools({});
  window.callViewTool = (name,input) => bridge.callTool({name,arguments:input});
  window.setCatalogTheme = (theme) => bridge.setHostContext({ theme });
  window.deliverCatalogResult = (result) => bridge.sendToolResult(result);
  window.deliverPortableResult = async (args,result) => {
    await bridge.sendToolInput({arguments:args}); await bridge.sendToolResult(result);
  };
  bridge.oncalltool = (params) => window.callCatalog(params);
  bridge.onopenlink = async ({ url }) => { window.openedCatalogUrl = url; return {}; };
  bridge.onmessage = async ({content}) => {
    if (window.declineCatalogMessage) return {isError: true};
    window.requestedOntology = content[0].text;
    return {};
  };
  bridge.ondownloadfile = (request) => window.saveCatalogArchive(request);
  bridge.onupdatemodelcontext = async (params) => {
    window.currentDomain = params.structuredContent.selectedDomain;
    return {};
  };
  bridge.oninitialized = async () => {
    await bridge.sendToolInput({ arguments: {} });
    await bridge.sendToolResult(initial);
  };
  await bridge.connect(
    new PostMessageTransport(iframe.contentWindow, iframe.contentWindow),
  );
  const webmcp = "<script>const testRegistry = new Map();"
    + "Object.defineProperty(document,'modelContext',{value:{registerTool(tool){testRegistry.set(tool.name,tool);}}});"
    + "window.webCuratorTool=(name,input)=>testRegistry.get(name).execute(input);</script>";
  iframe.srcdoc = html.replace("<head>", "<head>" + webmcp);
}

try {
  execFileSync(
    python,
    ["-m", "knowledge_catalog.cli", "--home", home, "domains", "demo"],
    { env },
  );
  await client.connect(
    new StdioClientTransport({
      command: python,
      args: [resolve(web, "../tests/stdio_web_fixture.py")],
      env,
      stderr: "pipe",
    }),
  );
  const tools = (await client.listTools()).tools;
  const directory = tools.find((tool) => tool.name === "list_domains");
  const resource = await client.readResource({ uri: directory._meta.ui.resourceUri });
  const initial = await client.callTool({
    name: "list_domains",
    arguments: {},
  });
  assert.equal(initial.isError || false, false);
  const [sales, support] = await Promise.all(["ventas", "soporte"].map(async (domain_id) => {
    const result = await client.callTool({ name: "open_domain", arguments: { domain_id } });
    return result.structuredContent;
  }));
  const salesTitle = sales.domain.title, supportTitle = support.domain.title;
  const orderTitle = sales.items.find((item) => item.kind === "ontology" && item.id === "pedido").title;
  const supportSource = support.items.find((item) => item.kind === "source" && item.id === "clientes");
  const supportSourceLabel = supportSource.subtype + " · " + supportSource.id;
  const linked = { title: salesTitle, binding: storedSalesBinding.replace(project, "123456789"), uid: "fixture-sales" };
  const unlinked = {
    title: salesTitle,
    uid: "fixture-finance",
    description: "Treasury domain",
    binding: remotePath + "finanzas",
  };
  const entry =
    'import {AppBridge,PostMessageTransport} from "@modelcontextprotocol/ext-apps/app-bridge";\n' +
    "window.mount=(html,initial,hostName)=>(" +
    mount.toString() +
    ")(html,initial,hostName,AppBridge,PostMessageTransport);";
  const host = await build({
    stdin: { contents: entry, resolveDir: web },
    write: false,
    bundle: true,
    format: "iife",
  });
  browser = await chromium.launch({
    channel: process.env.KC_QA_BROWSER_CHANNEL,
  });
  const page = await browser.newPage({
    viewport: { width: 1000, height: 900 },
  });
  page.setDefaultTimeout(8000);
  const errors = [];
  page.on("pageerror", (error) => errors.push(error.message));
  const started = deferred(),
    release = deferred();
  const searched = [];
  const creationCalls = [];
  const statusCalls = [];
  let preparedArchive;
  const reportCalls = [];
  let portableResponse;
  const portableReads=[];
  let snapshotReport;
  const ontologyExportCalls = [];
  let ontologyArchiveFault, ontologyPublication, passagePageFault;
  const savedOntologies = new Map();
  const reportStarted = deferred(), releaseReport = deferred();
  let holdReport = false, holdGraph = false, projectedGraphPage;
  const graphStarted=deferred(), releaseGraph=deferred();
  const savedArchives = [];
  await page.exposeFunction("saveCatalogArchive", ({ contents }) => {
    assert.equal(contents.length, 1);
    const { uri, mimeType, blob } = contents[0].resource;
    assert.equal(uri, "file:///" + encodeURIComponent(preparedArchive.filename));
    assert.equal(mimeType, preparedArchive.content_type);
    assert.equal(blob, preparedArchive.bytes);
    const bytes = Buffer.from(blob, "base64");
    if (mimeType === "application/pdf") assert.equal(bytes.toString("ascii", 0, 5), "%PDF-");
    else assert.equal(bytes.readUInt32LE(), 0x04034b50);
    savedArchives.push(preparedArchive.filename);
    return {};
  });
  const createdId = "auditoria";
  const creationPath = `projects/${project}/locations/${region}/operations/test-audit`;
  let creation = null;
  const snapshotCalls = [];
  let savedZoneReceipt, zoneVerificationFault, failBoundUid = true;
  let recoveryPage, nextRecovery, recoveryOutcome, recoveryPageFault, readerReferenceFault;
  const recoveryCalls=[];
  function attempt(revision, digest) {
    const scope_uid="test-zone-uid", confirmation=digest.repeat(64);
    return {domain_id:"zones", project:secondProject, location:secondRegion, revision, confirmation, scope_uid,
      scope_mode:"entry_group", resource:"//bigquery.googleapis.com/projects/"+secondProject+"/datasets/kc_zones_r"+revision,
      action:{tool:"recover_google_publication",arguments:{domain_id:"zones",project:secondProject,location:secondRegion,
        expected_revision:revision,expected_confirmation:confirmation,expected_scope_uid:scope_uid}}};
  }
  let holdSales = false;
  const slowProject = deferred(), releaseProject = deferred();
  const directoryReads = [];
  await page.exposeFunction("callCatalog", async (params) => {
    if (params.name === "list_domains") {
      directoryReads.push(params.arguments);
      if (params.arguments.project === "slow-project") {
        slowProject.resolve();
        await releaseProject.promise;
      }
    }
    if (params.arguments?.portable_scope && portableResponse) {
      assert.ok(["export_domain_report","export_domain_ontology"].includes(params.name));
      portableReads.push(params);return portableResponse;
    }
    if (params.name === "list_catalog_projects") {
      assert.equal(params.arguments.discover, true);
      const continuation = params.arguments.page_token;
      if (continuation) assert.equal(continuation, "projects-2");
      const projects = continuation
        ? [{project_id:secondProject, display_name:"West catalog", locations:[secondRegion], write_enabled:true}]
        : [{project_id:project, display_name:"Primary catalog", locations:[region], write_enabled:false}];
      return {content:[], structuredContent:{projects, next_page_token:continuation ? "" : "projects-2",
        default_project:project, default_location:region}};
    }
    if (params.name === "list_google_publication_recoveries") {
      assert.deepEqual(params.arguments,recoveryPage.next_page.arguments);
      return {content:[],structuredContent:{domain_id:"zones",project:secondProject,location:recoveryPageFault?"us-central1":secondRegion,
        total:2,candidates:[nextRecovery]}};
    }
    if (params.name === "recover_google_publication") {
      recoveryCalls.push(params.arguments);
      assert.deepEqual(params.arguments,nextRecovery.action.arguments);
      if (recoveryOutcome==="denied") throw Error("Google returned HTTP 403 for this marker.");
      const {action,...details}=nextRecovery;
      const origins={incomplete:"google_marker_not_found",recovered:"verified_google_completion_marker",
        already_recorded:"registered_publication_receipt","wrong-uid":"verified_google_completion_marker"};
      if (recoveryOutcome==="recovered" || recoveryOutcome==="already_recorded") recoveryPage=undefined;
      return {content:[],structuredContent:{...details,scope_uid:recoveryOutcome==="wrong-uid"?"unrelated-scope":details.scope_uid,
        state:recoveryOutcome==="wrong-uid"?"recovered":recoveryOutcome,origin:origins[recoveryOutcome]}};
    }
    if (params.name === "publish_google_snapshot") {
      snapshotCalls.push(params.arguments);
      const {confirmation, ...options} = params.arguments;
      const plan = await client.callTool({name:"publish_google_snapshot", arguments:options});
      assert.ok(!plan.isError);
      const preview = plan.structuredContent;
      const group = options.domain_id === "zones";
      assert.equal(preview.project, group ? secondProject : project);
      assert.equal(preview.location, group ? secondRegion : region);
      assert.equal(preview.scope_mode, group ? "entry_group" : "data_domain");
      if (!confirmation) {
        preview.gates.projectAndLocationWriteEnabled = true;
        return plan;
      }
      assert.equal(confirmation, preview.confirmation);
      const receipt = {
        mode:"published", domain_id:options.domain_id, revision:preview.revision, confirmation, resource:preview.resource,
        ...(group ? {scope_mode:"entry_group", project:preview.project, location:preview.location,
          entry_group:preview.target, entry_group_uid:"test-zone-uid"} :
          {binding:preview.target, uid:failBoundUid ? "wrong" : "fixture-sales", assignment_uid:"test-assignment"}),
        ...(preview.native_entries && {native_entries:{verified_count:preview.rows.editorial_content_v1,
          table_resource:preview.resource + "/tables/editorial_content_v1"}}),
        ...(preview.planned_projection && {published_projection:preview.planned_projection}),
      };
      if (group) savedZoneReceipt = receipt;
      failBoundUid = false;
      return {content:[], structuredContent:receipt};
    }
    if (projectedGraphPage && params.name === "read_domain_ontology" && params.arguments.view === "graph")
      return projectedGraphPage(params.arguments);
    if (params.name === "read_google_domain_content" && params.arguments.domain_id === "zones") {
      assert.deepEqual(params.arguments, {domain_id:"zones", expected_revision:savedZoneReceipt.revision,
        expected_confirmation:savedZoneReceipt.confirmation, limit:1});
      if (zoneVerificationFault === "denied") throw Error("Google returned 403 for the selected dataset.");
      return {content:[], structuredContent:{origin:"verified_bigquery_table", domain_id:"zones",
        revision:savedZoneReceipt.revision, project:secondProject, location:secondRegion,
        dataset:zoneVerificationFault === "other" ? "another domain dataset" : savedZoneReceipt.resource,
        table:"editorial_content_v1", row_sha256:(zoneVerificationFault === "digest" ? "a" : "e").repeat(64), total:2}};
    }
    if (params.name === "google_mcp_status") {
      return {
        content: [],
        structuredContent: { reachable: true, project, location: "us-east4", auth_mode: "gcloud", tools: ["entries.get"], transport: "rest" },
      };
    }
    if (params.name === "google_mcp_entry") {
      assert.deepEqual(params.arguments, {domain_id: "soporte", source_id: "verified-google", transport: "rest"});
      return { content: [], structuredContent: {domain: support.domain, source_id: "verified-google",
        transport: "rest", endpoint: "https://dataplex.googleapis.com/v1",
        entry: {displayName: "Published warehouse", description: "Scoped source metadata."}}};
    }
    if (params.name === "list_google_domains") {
      searched.push(params.arguments);
      const matches = params.arguments.project === project && params.arguments.location === region;
      return { content: [], structuredContent: {
        domains: matches ? [linked, unlinked] : [],
        can_create: matches,
        operations: matches && creation ? [creation] : [],
      } };
    }
    if (params.name === "create_google_domain") {
      creationCalls.push(params.arguments);
      creation = { status: "pending", done: false, binding: remotePath + createdId, operation: creationPath };
      return { content: [], structuredContent: creation };
    }
    if (params.name === "google_domain_creation_status") {
      statusCalls.push(params.arguments);
      creation = { ...creation, status: "created", done: true };
      return { content: [], structuredContent: creation };
    }
    const cloudReport = params.name === "export_domain_report" && params.arguments.source === "google";
    if (cloudReport) assert.deepEqual(params.arguments, {
      domain_id:"soporte", expected_revision:support.domain.revision, source:"google",
    });
    const cloudOntology = params.name === "export_domain_ontology" && params.arguments.source === "google";
    if (cloudOntology) {
      assert.equal(params.arguments.domain_id,"ontology-lab");
      assert.equal(params.arguments.expected_revision,ontologyPublication.revision);
    }
    const result = cloudReport ? structuredClone(snapshotReport) : cloudOntology ?
      structuredClone(savedOntologies.get(!!params.arguments.include_documents)) : await client.callTool(params);
    if (params.name==="get_domain_reader_references" && !result.isError) {
      const handoff=result.structuredContent;
      if (params.arguments.domain_id==="zones" && savedZoneReceipt) handoff.targets.unshift({
        kind:"publication",arguments:{reference:"kc-domain://projects/"+secondProject+"/locations/"+secondRegion+"/domains/zones",
          project:secondProject,origin:"google",revision:savedZoneReceipt.revision,status:"approved",kind:"source"},
        match:{dataset:savedZoneReceipt.resource,writer_confirmation:savedZoneReceipt.confirmation}});
      if (readerReferenceFault) handoff.targets[0].arguments.reference="kc-domain://catalog/another-domain";
    }
    const headers = result.structuredContent?.domains || [result.structuredContent?.domain];
    for (const d of headers.filter(header => header?.id === "zones")) {
      const revision = savedZoneReceipt?.revision ?? null;
      d.storage = {state:revision ? (d.revision === revision ? "at_google_revision" : "local_ahead") : "workspace_only",
        workspace_revision:d.revision, google_revision:revision, project:d.project, location:d.location,
        resource:savedZoneReceipt?.resource, editorial_row_sha256:revision ? "e".repeat(64) : null, verification:revision ? {tool:"read_google_domain_content",
          arguments:{domain_id:d.id, expected_revision:revision, expected_confirmation:savedZoneReceipt.confirmation, limit:1}} : null};
      if (revision) d.google_snapshot_revision = revision;
      if (recoveryPage) d.storage.publication_recovery=recoveryPage;
    }
    if (!snapshotReport && params.name === "export_domain_report" && !result.isError && params.arguments.domain_id === "soporte") {
      snapshotReport = structuredClone(result);
      Object.assign(snapshotReport.structuredContent, {source:"google", google_snapshot:{
        domain_id:"soporte", revision:support.domain.revision, origin:"verified_bigquery_table",
      }});
    }
    if (snapshotReport && params.name === "open_domain" && result.structuredContent?.domain.id === "soporte") {
      result.structuredContent.domain.google_snapshot_revision = support.domain.revision;
      // Older hosts expose only the flat receipt revision.
      delete result.structuredContent.domain.storage;
    }
    if (params.name==="read_domain_ontology" && params.arguments.part==="passages" && passagePageFault && !result.isError) {
      const output=result.structuredContent;
      if (passagePageFault==="other-domain") output.rows[0].read_domain_document.domain_id="another-domain";
      if (passagePageFault==="other-version") output.sha256="b".repeat(64);
    }
    if (ontologyPublication) for (const d of headers.filter(header => header?.id === "ontology-lab")) {
      d.storage = {state:"local_ahead", workspace_revision:d.revision, google_revision:ontologyPublication.revision,
        project:d.project, location:d.location, editorial_row_sha256:ontologyPublication.row_sha256, resource:ontologyPublication.dataset,
        verification:{tool:"read_google_domain_content", arguments:{domain_id:d.id, expected_revision:ontologyPublication.revision,
          expected_confirmation:"f".repeat(64), limit:1}}};
    }
    if (params.name === "export_domain_ontology" && !result.isError) {
      ontologyExportCalls.push(params.arguments);
      if (!ontologyArchiveFault && !cloudOntology && !savedOntologies.has(!!params.arguments.include_documents))
        savedOntologies.set(!!params.arguments.include_documents,structuredClone(result));
      if (cloudOntology) {
        Object.assign(result.structuredContent,{source:"google",google_snapshot:{...ontologyPublication}});
        if (ontologyArchiveFault === "wrong-table") result.structuredContent.google_snapshot.dataset="another-dataset";
        if (ontologyArchiveFault === "wrong-project") result.structuredContent.google_snapshot.project=secondProject;
        if (ontologyArchiveFault === "wrong-origin") result.structuredContent.source="workspace";
      }
      if (ontologyArchiveFault === "legacy") delete result.structuredContent.includes_documents;
      if (ontologyArchiveFault === "stale") result.structuredContent.analysis_revision--;
      if (ontologyArchiveFault === "truncated") result._meta.content_base64 = result._meta.content_base64.slice(0, -4);
    }
    if (holdGraph && params.name==="read_domain_ontology" && params.arguments.view==="graph") {
      holdGraph=false;graphStarted.resolve();await releaseGraph.promise;
    }
    if (["build_domain_plugin", "prepare_google_publication", "export_domain_report", "export_domain_ontology"].includes(params.name) && !result.isError) {
      preparedArchive = { ...result.structuredContent, bytes: result._meta.content_base64 };
    }
    if (params.name === "export_domain_report") {
      reportCalls.push(params.arguments);
      if (holdReport) {
        holdReport = false;
        reportStarted.resolve();
        await releaseReport.promise;
      }
    }
    if (
      holdSales &&
      params.name === "open_domain" &&
      params.arguments.domain_id === "ventas"
    ) {
      holdSales = false;
      started.resolve();
      await release.promise;
    }
    return result;
  });
  // The test intercepts this URL inside Chromium. No web server listens.
  const address = "http://127.0.0.1:37533/";
  await page.route("**/*", (route) =>
    route.request().url() === address
      ? route.fulfill({
          contentType: "text/html; charset=utf-8",
          body: '<!doctype html><button>Test conversation</button><iframe title="MCP App test" sandbox="allow-scripts allow-downloads" style="width:100%;height:850px"></iframe>',
        })
      : route.abort(),
  );
  await page.goto(address);
  await page.addScriptTag({ content: host.outputFiles[0].text });
  await page.evaluate(
    ([html, opening, hostName]) => window.mount(html, opening, hostName),
    [resource.contents[0].text, initial, process.env.KC_QA_HOST_NAME || "Test chat"],
  );
  const app = page.frameLocator("iframe");
  const select = (title) =>
    app
      .getByRole("button", { name: "Open domain " + title, exact: true })
      .click();
  // A fresh computer can have no local registrations for a real Google project.
  await app.getByRole("button", {name: "Open domain " + supportTitle, exact: true}).waitFor();
  // Each mounted document owns its protocol handlers, including across two conversations.
  const firstFrame = page.frames().find(frame => frame.parentFrame() === page.mainFrame());
  await firstFrame.evaluate(() => window.webCuratorTool("navigate_curator_view",{view:"glossary",domain_id:"ventas"}));
  await page.evaluate(async ([html,result]) => {
    const frame = document.querySelector("iframe").cloneNode(false);
    frame.removeAttribute("srcdoc"); document.body.append(frame);
    const names = ["listViewTools","callViewTool","setCatalogTheme","deliverCatalogResult","deliverPortableResult"];
    const original = names.map(name => window[name]);
    await window.mount(html, result, "Second conversation");
    names.forEach((name,index) => {window[name] = original[index];});
  }, [resource.contents[0].text, initial]);
  await page.frameLocator("iframe").nth(1).getByRole("button",{name:"Open domain "+supportTitle,exact:true}).waitFor();
  const secondTools = await page.evaluate(() => window.curatorPanels[1].listTools({}));
  assert.deepEqual(secondTools.tools.map(t => t.name).sort(), ["inspect_curator_view","navigate_curator_view"]);
  const second = await page.evaluate(() => window.curatorPanels[1].callTool({
    name:"navigate_curator_view",arguments:{view:"taxonomy",domain_id:"soporte"},
  }));
  assert.ok(!second.isError, JSON.stringify(second));
  assert.equal(second.structuredContent.section, "Taxonomies");
  assert.equal(second.structuredContent.domain_id, "soporte");
  const stillFirst = JSON.parse(await firstFrame.evaluate(() => window.webCuratorTool("inspect_curator_view",{})));
  assert.equal(stillFirst.domain_id, "ventas");
  assert.equal(stillFirst.section, "Glossary");
  await page.evaluate(() => document.querySelectorAll("iframe")[1].remove());
  await firstFrame.evaluate(() => window.webCuratorTool("navigate_curator_view",{view:"sources",domain_id:"soporte"}));
  const emptyProject = "portable-project";
  const empty = await tool("list_domains", {project: emptyProject});
  await page.evaluate(result => window.deliverCatalogResult(result), {
    content: [], structuredContent: empty,
  });
  await app.getByText("This editorial workspace has no domains registered in " + emptyProject + ".").waitFor();
  await app.getByRole("button", {name: "Refresh catalog"}).click();
  await app.getByRole("button", {name: "Open published domains"}).click();
  const handoff = app.getByRole("dialog", {name: "Open published domains"});
  assert.equal(await handoff.getByLabel("Google Cloud project ID").inputValue(), emptyProject);
  await handoff.getByLabel("Available projects").selectOption(project);
  assert.equal(await handoff.getByLabel("Google Cloud project ID").inputValue(), project);
  await handoff.getByLabel("Google Cloud project ID").fill(emptyProject);
  await handoff.getByLabel("Location", {exact: true}).fill("europe-west1");
  const request = await handoff.getByLabel("Request to paste in chat").inputValue();
  assert.ok(request.includes('find_catalog_domains with {"connection":"google","project":"portable-project","location":"europe-west1"}'));
  await page.evaluate(() => { window.declineCatalogMessage = true; });
  await handoff.getByRole("button", {name: "Ask in chat"}).click();
  await handoff.getByText("This host could not send the request. Copy the text above into your chat.").waitFor();
  assert.equal(await handoff.getByLabel("Request to paste in chat").inputValue(), request);
  await page.evaluate(() => { window.declineCatalogMessage = false; });
  await handoff.getByRole("button", {name: "Ask in chat"}).click();
  await page.waitForFunction(value => window.requestedOntology === value, request);
  await handoff.waitFor({state: "hidden"});
  await page.evaluate(result => window.deliverCatalogResult(result), initial);
  await select(supportTitle);
  await app.getByText(supportSourceLabel, { exact: true }).waitFor();
  const catalogGraph = app.getByRole("dialog");
  await app.getByRole("button",{name:"Ontology graph",exact:true}).click();
  const catalogClasses=support.items.filter(i=>i.kind==="ontology");
  const catalogIds = new Set(catalogClasses.map(x=>x.id));
  const connectedClasses = new Set(catalogClasses.filter(x=>x.evidence?.relation==="is_a" &&
    x.evidence.source_id && x.evidence.locator && x.evidence.quote?.trim() &&
    x.id!==x.evidence.target_id && catalogIds.has(x.evidence.target_id)).flatMap(x=>[x.id,x.evidence.target_id]));
  if(connectedClasses.size) {
    await catalogGraph.locator(".rdf-svg").waitFor();
    assert.deepEqual((await catalogGraph.locator(".rdf-node").evaluateAll(xs=>xs.map(x=>x.dataset.concept))).sort(),
      [...connectedClasses].sort());
  } else await catalogGraph.getByText(catalogClasses.length ? "No relationships between distinct concepts are available in this view."
    : "This scope has no ontology concepts yet.",{exact:true}).waitFor();
  await catalogGraph.getByRole("button",{name:"Close",exact:true}).click();
  const compareFeatures = app.getByRole("button", { name: "Compare features", exact: true });
  assert.equal(await compareFeatures.count(), 0);
  const scoped = (id, title, fields) => ({ domain_id: support.domain.id, kind: "taxonomy", id, title, ...fields });
  const comparisonItems = [
    scoped("alpha", "Alpha", { subtype: "Product profile" }),
    scoped("beta", "Beta", { subtype: "Product profile" }),
    scoped("hosting", "Hosting", {}),
    scoped("cloud", "Cloud execution", { subtype: "Comparison dimension", evidence: { target_id: "hosting" } }),
    scoped("local", "Local execution", { subtype: "Comparison dimension", evidence: { target_id: "hosting" } }),
  ];
  const showComparisonFixture = async (items) => {
    await page.evaluate((value) => window.deliverCatalogResult(value), {
      content: [], structuredContent: { domain: support.domain, items: [...support.items, ...items] },
    });
    await page.waitForFunction(async count => {
      const result = await window.callViewTool("inspect_curator_view",{});
      return !result.structuredContent.loading && result.structuredContent.item_count === count;
    }, support.items.length + items.length);
    await compareFeatures.click();
  };
  const comparisonDialog = app.getByRole("dialog");
  await showComparisonFixture(comparisonItems);
  await comparisonDialog.getByLabel("Feature").selectOption("local");
  assert.equal(await comparisonDialog.getByText("Unverified", { exact: true }).count(), 2);
  assert.equal(await comparisonDialog.getByRole("button", { name: "View evidence" }).count(), 0);
  await comparisonDialog.getByRole("button", { name: "Close" }).click();
  const citationUrl = "https://example.org/deployment";
  const citationText = "This runtime starts in the local terminal.";
  await showComparisonFixture([...comparisonItems,
    scoped("guide", "Deployment guide", { kind: "source", reference: citationUrl }),
    scoped("alpha-local", "Terminal process", {
      description: "Alpha runs on the user's machine.",
      assessment: { subject_id: "alpha", state: "conditional" },
      evidence: { relation: "broader", target_id: "local", source_id: "guide",
        locator: "#deployment", quote: citationText },
    }),
  ]);
  await comparisonDialog.getByLabel("Feature").selectOption("local");
  await comparisonDialog.getByText("Alpha runs on the user's machine.", { exact: true }).waitFor();
  assert.equal(await comparisonDialog.getByText("Conditional", { exact: true }).count(), 1);
  assert.equal(await comparisonDialog.getByText("Unverified", { exact: true }).count(), 1);
  await comparisonDialog.getByRole("button", { name: "View evidence" }).click();
  await comparisonDialog.getByText(citationText, { exact: true }).waitFor();
  await comparisonDialog.getByText("#deployment", { exact: true }).waitFor();
  await comparisonDialog.getByRole("link", { name: "Open original document" }).click();
  await page.waitForFunction((url) => window.openedCatalogUrl === url, citationUrl);
  await comparisonDialog.getByRole("button", { name: "Back to comparison" }).click();
  assert.equal(await comparisonDialog.getByLabel("Feature").inputValue(), "local");
  await comparisonDialog.getByRole("button", { name: "Close" }).click();
  await page.evaluate((value) => window.deliverCatalogResult(value), {
    content: [], structuredContent: {domain: support.domain, items: [...support.items,
      scoped("verified-google", "Published warehouse", {kind: "source", origin: "google", subtype: "BigQuery"})]},
  });
  await app.locator("#tabs").getByRole("button", {name: "Sources", exact: true}).click();
  await app.getByRole("button", {name: "Read Google entry", exact: true}).click();
  const entryDetails = app.getByRole("dialog", {name: "Google Knowledge Catalog entry"});
  await entryDetails.getByText("Scoped source metadata.", {exact: true}).waitFor();
  await entryDetails.getByText("Google Knowledge Catalog REST API · https://dataplex.googleapis.com/v1", {exact: true}).waitFor();
  await entryDetails.getByRole("button", {name: "Close", exact: true}).click();
  for (const scopedDomain of [support, sales]) {
    await select(scopedDomain.domain.title);
    const record = scopedDomain.items.find(item => item.kind === "glossary" && item.id === "cliente");
    await app.locator("#tabs").getByRole("button", {name:"Glossary", exact:true}).click();
    await app.getByRole("button", {name:"Look up term", exact:true}).click();
    const lookup = app.getByRole("dialog", {name:"Look up a glossary term"});
    const query = lookup.getByRole("searchbox", {name:"Glossary name or abbreviation"});
    await query.fill(record.title);
    await query.press("Enter");
    await lookup.getByText(record.description, {exact:true}).waitFor();
    await lookup.getByText("No citation registered", {exact:true}).waitFor();
    await query.fill("nonexistent term in the catalog");
    await query.press("Enter");
    await lookup.getByRole("status").getByText(/No registered name/).waitFor();
    await lookup.getByRole("button", {name:"Close", exact:true}).click();
  }
  await app.locator("#tabs").getByRole("button", {name:"Sources", exact:true}).click();
  await select(salesTitle);
  await app.getByText("BigQuery · clientes", { exact: true }).waitFor();
  assert.equal(await compareFeatures.count(), 0);
  await page.waitForFunction(() => window.currentDomain?.id === "ventas");
  await select(supportTitle);
  await app.getByText(supportSourceLabel, { exact: true }).waitFor();
  // Counts stay visible for both domains and the cells select the owning collection.
  const compare = app.getByRole("table", { name: "Inventory by domain" });
  assert.equal(await compare.locator("tbody tr").count(), 7);
  assert.equal(await compare.locator("tr[data-kind=ontology] td[data-owner=soporte]").innerText(), "0");
  assert.equal(await compare.locator("tr[data-kind=ontology] td[data-owner=ventas]").innerText(), "1");
  await compare.getByRole("button", { name: salesTitle + " · Ontology classes / models · 1" }).click();
  await app.getByText(orderTitle, { exact: true }).waitFor();
  await app.locator("#tabs").getByRole("button", { name: "Sources", exact: true }).click();
  await select(supportTitle);
  await app.getByText(supportSourceLabel, { exact: true }).waitFor();
  await app.getByRole("button", { name: "List", exact: true }).click();
  const viewTools = await page.evaluate(() => window.listViewTools());
  assert.deepEqual(viewTools.tools.map(t => t.name).sort(), ["inspect_curator_view", "navigate_curator_view"]);
  const callView = (name, input) => page.evaluate(([name,input]) => window.callViewTool(name,input), [name,input]);
  const navigate = async input => {
    const result = await callView("navigate_curator_view", input);
    assert.ok(!result.isError, result.content[0].text);
    return result.structuredContent;
  };
  assert.equal(await app.getByRole("combobox", {name:"Domain command"}).count(), 0);
  assert.equal(await app.locator("html").getAttribute("lang"), "en");
  const slowNavigation = callView("navigate_curator_view", {view:"directory",project:"slow-project"});
  await slowProject.promise;
  assert.equal(await app.getByRole("button", {name:"Open domain " + supportTitle}).count(), 0);
  await navigate({view:"directory",project:"portable-project",location:"europe-west1"});
  const regionalEmpty = app.getByText("This editorial workspace has no domains registered in portable-project / europe-west1.");
  await regionalEmpty.waitFor();
  releaseProject.resolve();
  assert.ok((await slowNavigation).isError);
  await app.getByRole("button", {name:"Refresh catalog"}).click();
  await app.getByRole("button", {name:"Refresh catalog"}).waitFor();
  await regionalEmpty.waitFor();
  assert.deepEqual(directoryReads.at(-1), {project:"portable-project", location:"europe-west1"});
  await navigate({view:"projects"});
  const projectDialog = app.getByRole("dialog", {name:"Select project"});
  assert.equal(await projectDialog.getByLabel("Google Cloud project ID").inputValue(), "portable-project");
  await projectDialog.getByRole("button", {name:"Load more projects"}).click();
  await projectDialog.getByLabel("Available projects").locator('option[value="' + secondProject + '"]').waitFor({state:"attached"});
  assert.equal(await projectDialog.getByLabel("Google Cloud project ID").inputValue(), "portable-project");
  assert.equal(await projectDialog.getByLabel("Location (optional)").inputValue(), "europe-west1");
  await projectDialog.getByLabel("Location (optional)").fill("");
  await projectDialog.getByRole("button", {name:"Open map"}).click();
  await app.getByText("This editorial workspace has no domains registered in portable-project.").waitFor();
  assert.deepEqual(directoryReads.at(-1), {project:"portable-project"});
  await navigate({view:"directory"});
  await app.getByRole("button", {name:"Open domain " + supportTitle}).waitFor();
  assert.deepEqual(directoryReads.at(-1), {});
  await navigate({view:"list"});
  await app.getByRole("heading", {name:"Domain directory"}).waitFor();
  await navigate({view:"directory"});
  await app.getByRole("heading", {name:"Domain map"}).waitFor();
  assert.equal((await navigate({view:"glossary",domain_id:"ventas"})).section, "Glossary");
  assert.equal((await callView("inspect_curator_view",{})).structuredContent.domain_id, "ventas");
  assert.ok((await callView("navigate_curator_view",{view:"context",domain_id:"does-not-exist"})).isError);
  assert.equal((await callView("inspect_curator_view",{})).structuredContent.domain_id, "ventas");
  await navigate({view:"domain",domain_id:"soporte"});
  await app.getByText(supportTitle + " / soporte", {exact:true}).waitFor();
  await navigate({view:"capabilities"});
  const stages = app.getByRole("combobox", {name:"All stages"});
  await stages.locator('option[value="Preview"]').waitFor({ state: "attached" });
  const capability = (heading) => app.locator("#rows .row").filter({has: app.getByText(heading, {exact:true})});
  for (const [heading, name] of [
    ["Glossaries, categories and terms", "read_google_glossary"],
    ["Data products and assets", "read_google_data_product"],
    ["Data quality, profiling and discovery", "read_google_data_scans"],
    ["Data lineage", "read_google_lineage"],
  ]) {
    await capability(heading).getByText("Read in this chat via Google REST", {exact:true}).waitFor();
    await capability(heading).getByText(name, {exact:true}).waitFor();
  }
  const productRow = capability("Data products and assets");
  await productRow.getByText("External operator tools", {exact:true}).click();
  assert.match(await productRow.locator("pre").innerText(), /create_data_product/);
  await stages.selectOption("Preview");
  const toolFilter = app.getByRole("searchbox", {name:"Filter capabilities"});
  await toolFilter.fill("read_google_lineage");
  await capability("Data lineage MCP").getByText("read_google_lineage", {exact:true}).waitFor();
  assert.equal(await capability("Data products and assets").count(), 0);
  await toolFilter.fill("");
  const previewStages = await app.locator("#rows .cap-status").allTextContents();
  assert.ok(previewStages.length > 0 && previewStages.every((stage) => stage === "Preview"));
  await navigate({view:"sources"});
  await app.getByRole("button", { name: "Add source", exact: true }).click();
  const sourceForm = app.getByRole("dialog", { name: "Add source" });
  await sourceForm.getByLabel("How to request access").waitFor();
  await sourceForm.getByRole("button", { name: "Cancel" }).click();
  await app.getByRole("group", { name: "Catalog domain map" }).waitFor();
  await app.getByRole("button", { name: "Evidence", exact: true }).click();
  await app.getByText("This domain has no documents with extracted passages yet.").waitFor();
  assert.equal(await app.getByRole("button", { name: "Expand map", exact: true }).count(), 0);
  await app.getByRole("button", { name: "View map", exact: true }).click();
  await app.getByRole("group", { name: "Catalog domain map" }).waitFor();
  await app.getByRole("button", { name: "Evidence", exact: true }).click();
  await app.getByLabel("Domain shown in graph").selectOption("ventas");
  await app.getByText("BigQuery · clientes", { exact: true }).waitFor();
  await app.getByRole("button", { name: "Map", exact: true }).click();
  await select(supportTitle);
  await app.getByText(supportSourceLabel, { exact: true }).waitFor();

  const dialog = app.getByRole("dialog");
  const inspector = app.locator("#inspector");
  const frame = page.frames().find((frame) => frame.parentFrame());
  // A report requested for one domain must not appear after switching to another.
  await frame.evaluate(() => {
    window.addEventListener("message", (event) => {
      if (event.data?.result?.structuredContent?.content_type === "application/pdf")
        window.reportResponseReceived = true;
    });
  });
  holdReport = true;
  await inspector.getByRole("button", { name: "Export PDF report" }).click();
  await Promise.race([
    reportStarted.promise,
    new Promise((_, reject) => AbortSignal.timeout(8000).addEventListener("abort", () => reject(Error("Report did not start")))),
  ]);
  await select(salesTitle);
  await app.getByText("BigQuery · clientes", { exact: true }).waitFor();
  releaseReport.resolve();
  await frame.waitForFunction(() => window.reportResponseReceived);
  assert.equal(await dialog.count(), 0);
  assert.deepEqual(reportCalls[0], { domain_id: "soporte", expected_revision: support.domain.revision });
  // A chat with file-download support receives the exact generated bytes.
  await app.getByRole("button", {name:"Export PDF report",exact:true}).click();
  await dialog.getByText(salesTitle + " / ventas · revision " + sales.domain.revision).waitFor();
  assert.deepEqual(reportCalls[1], { domain_id: "ventas", expected_revision: sales.domain.revision });
  await dialog.getByRole("button", { name: "Save file" }).click();
  await dialog.waitFor({ state: "hidden" });
  await select(supportTitle);
  await app.getByText(supportSourceLabel, { exact: true }).waitFor();
  // The registered snapshot still matches this workspace revision.
  assert.equal(await inspector.getByLabel("Report source").inputValue(), "google");
  await inspector.getByLabel("Report source").selectOption("workspace");
  const changeParent = async (id) => {
    await inspector.getByRole("button", { name: "Governance" }).click();
    await app.getByRole("button", { name: "Update", exact: true }).click();
    await dialog.getByLabel("Editorial parent domain").selectOption(id);
    await dialog.getByRole("button", { name: "Save" }).click();
    await dialog.waitFor({ state: "hidden" });
    await app.locator("#tabs").getByRole("button", { name: "Sources" }).click();
  };
  await changeParent("ventas");
  const edge = app.getByRole("img", { name: salesTitle + " contains the subdomain " + supportTitle });
  await edge.waitFor({ state: "attached" });
  assert.ok(await edge.evaluate((path) => path.getTotalLength() > 20));
  assert.equal(await edge.getAttribute("marker-end"), "url(#subdomain-arrow)");
  await inspector.getByRole("button", { name: salesTitle, exact: true }).press("Enter");
  await app.getByText("BigQuery · clientes", { exact: true }).waitFor();
  assert.equal(await app.getByText(supportSourceLabel, { exact: true }).count(), 0);
  await inspector.getByText("Subdomains", { exact: true }).waitFor();
  await inspector.getByRole("button", { name: supportTitle, exact: true }).press("Enter");
  await app.getByText(supportSourceLabel, { exact: true }).waitFor();
  assert.equal(await app.getByText("BigQuery · clientes", { exact: true }).count(), 0);
  for (const [theme, stroke] of [["dark", "rgb(255, 204, 213)"], ["light", "rgb(158, 27, 50)"]]) {
    await page.evaluate((v) => window.setCatalogTheme(v), theme);
    await frame.waitForFunction((expected) =>
      getComputedStyle(document.querySelector(".hierarchy-edge")).stroke === expected, stroke);
  }
  await page.setViewportSize({ width: 320, height: 900 });
  await app.locator(".hierarchy-compact").waitFor();
  assert.ok(await frame.evaluate(() => document.body.scrollWidth <= innerWidth));
  await page.setViewportSize({ width: 1000, height: 900 });
  await app.locator(".hierarchy-compact").waitFor({ state: "detached" });
  await changeParent("");
  assert.equal(await edge.count(), 0);
  assert.equal(await inspector.getByRole("button", { name: salesTitle, exact: true }).count(), 0);
  // Only the provider identity lookup is simulated. A fresh directory read
  // picks up the binding stored by the same domain action used in the widget.
  execFileSync(python, ["-c", [
    "import sys",
    "from unittest.mock import patch",
    "from knowledge_catalog.domains import DomainStore, domain_path",
    "store = DomainStore(domain_path(sys.argv[1]))",
    "with patch('knowledge_catalog.domain_provider.domain_context', return_value={'uid': 'fixture-sales'}):",
    "    store.domain_action('ventas', 'update', 1, {'binding': sys.argv[2]})",
  ].join("\n"), home, storedSalesBinding], { env });
  await app.getByRole("button", { name: "Refresh catalog" }).click();
  await app.getByText(supportSourceLabel, { exact: true }).waitFor();
  await select(salesTitle);
  await inspector.getByRole("button", {name:"Save to Google"}).click();
  await dialog.getByText(storedSalesBinding, {exact:true}).waitFor();
  await dialog.getByLabel("Include published ontology table").check();
  await dialog.getByLabel("Index editorial records as native Google entries").check();
  await dialog.getByRole("button", {name:"Preview snapshot"}).click();
  await dialog.getByText("Google DataDomain", {exact:true}).waitFor();
  await dialog.getByRole("button", {name:"Save snapshot"}).click();
  await dialog.getByText("Google returned a receipt for a different snapshot destination or publication plan.").waitFor();
  await dialog.getByRole("button", {name:"Save snapshot"}).click();
  await dialog.waitFor({state:"hidden"});
  assert.equal(snapshotCalls[0].include_published_projection, true);
  assert.equal(snapshotCalls[1].confirmation, snapshotCalls[2].confirmation);
  await select(supportTitle);
  const openDirectory = async () => {
    await app.getByRole("button", { name: "Google Cloud", exact: true }).click();
    await dialog.getByText("Google Knowledge Catalog REST API is available · Authentication via gcloud").waitFor();
    assert.equal(await dialog.getByLabel("Google Cloud project").inputValue(), project);
    assert.equal(await dialog.getByLabel("Region", { exact: true }).inputValue(), "us-east4");
  };
  const search = () => dialog.getByRole("button", { name: "Find domains" }).click();
  await openDirectory();
  await search();
  await dialog.getByText(project + " / us-east4 · No visible domains.").waitFor();
  const createRemote = dialog.getByRole("button", { name: "Create domain in Google Cloud", exact: true });
  assert.equal(await createRemote.count(), 0);
  await dialog.getByText("This connection has read access to the directory.", { exact: false }).waitFor();
  await dialog.getByLabel("Region", { exact: true }).fill(region);
  await search();
  await dialog.getByRole("button", { name: unlinked.title + " · " + unlinked.binding }).click();
  await dialog.getByRole("heading", { name: "Request domain" }).waitFor();
  assert.equal(await dialog.getByLabel("ID").inputValue(), "finanzas");
  assert.equal(await dialog.getByLabel("Name", { exact: true }).inputValue(), unlinked.title);
  assert.equal(await dialog.getByLabel("Description").inputValue(), unlinked.description);
  const binding = dialog.getByLabel("Google domain (optional)");
  assert.equal(await binding.inputValue(), unlinked.binding);
  assert.equal(await binding.isEditable(), false);
  assert.equal(await dialog.getByLabel("Hosting project", {exact:true}).inputValue(), project);
  assert.equal(await dialog.getByLabel("Hosting project", {exact:true}).isEditable(), false);
  assert.equal(await dialog.getByLabel("Hosting region", {exact:true}).inputValue(), region);
  await dialog.getByRole("button", { name: "Cancel" }).click();
  await dialog.waitFor({ state: "hidden" });
  assert.equal(await app.locator("#scope").innerText(), supportTitle + " / soporte");
  assert.equal(await app.locator("#domain-count").innerText(), "2");
  await openDirectory();
  await dialog.getByLabel("Region", { exact: true }).fill(region);
  await search();
  await dialog.getByRole("button", { name: linked.title + " · " + linked.binding }).click();
  await dialog.waitFor({ state: "hidden" });
  await app.getByText("BigQuery · clientes", { exact: true }).waitFor();
  await page.waitForFunction(() => window.currentDomain?.id === "ventas");
  assert.deepEqual(searched, [
    { project, location: "us-east4" },
    { project, location: region },
    { project, location: region },
  ]);
  const openWritableRegion = async () => {
    await dialog.getByLabel("Region", { exact: true }).fill(region);
    await search();
    await createRemote.waitFor();
  };
  await openDirectory();
  await openWritableRegion();
  await createRemote.click();
  await dialog.getByRole("heading", { name: "Create domain in Google Cloud" }).waitFor();
  await dialog.getByText(project + " / " + region, { exact: true }).waitFor();
  const role = dialog.getByLabel("Google role");
  assert.equal(await role.inputValue(), "owner");
  assert.equal(await role.isEditable(), false);
  await dialog.getByLabel("Google ID").fill(createdId);
  await dialog.getByLabel("Domain name").fill("Audit");
  await dialog.getByLabel("Owner’s name").fill("Audit team");
  await dialog.getByLabel("Description").fill("Evidence of control");
  await dialog.getByRole("button", { name: "Create in Google Cloud" }).click();
  await dialog.getByText("Creation in progress", { exact: true }).waitFor();
  await dialog.getByText(creationPath, { exact: true }).waitFor();
  await dialog.getByText(remotePath + createdId, { exact: true }).waitFor();
  assert.deepEqual(creationCalls, [{
    project, location: region, id: createdId, title: "Audit",
    contact_name: "Audit team", contact_role: "owner", description: "Evidence of control",
  }]);
  await dialog.getByRole("button", { name: "Close" }).click();
  await openDirectory();
  await openWritableRegion();
  const reopen = dialog.getByRole("button", { name: "Check operation · " + createdId });
  await reopen.click();
  await dialog.getByText("Creation in progress", { exact: true }).waitFor();
  const refresh = dialog.getByRole("button", { name: "Check status" });
  await refresh.click();
  await dialog.getByText("Domain created", { exact: true }).waitFor();
  assert.equal(await refresh.count(), 0);
  assert.deepEqual(statusCalls, [{ project, location: region, operation: creationPath }]);
  await dialog.getByRole("button", { name: "Back to directory" }).click();
  await dialog.getByText("Google Knowledge Catalog REST API is available · Authentication via gcloud").waitFor();
  await openWritableRegion();
  await reopen.click();
  await dialog.getByText("Domain created", { exact: true }).waitFor();
  await dialog.getByRole("button", { name: "Close" }).click();
  assert.equal(await app.locator("#scope").innerText(), salesTitle + " / ventas");
  assert.equal(await app.locator("#domain-count").innerText(), "2");
  await select(supportTitle);
  await app.getByText(supportSourceLabel, { exact: true }).waitFor();

  await frame.evaluate(() => document.fonts.ready);
  assert.ok(
    await frame.evaluate(() =>
      [...document.fonts].some((f) => f.family === "Open Sans" && f.status === "loaded"),
    ),
    "Open Sans loads in the sandbox with all network requests blocked",
  );
  for (const [theme, surface] of [
    ["light", "rgb(255, 255, 255)"],
    ["dark", "rgb(54, 54, 54)"],
  ]) {
    await page.evaluate((value) => window.setCatalogTheme(value), theme);
    await frame.waitForFunction(
      (expected) => getComputedStyle(document.querySelector(".main-pane")).backgroundColor === expected,
      surface,
    );
    const primary = await app.locator("#new-domain").evaluate((el) => {
      const css = getComputedStyle(el);
      return [css.backgroundColor, css.color];
    });
    assert.deepEqual(primary, ["rgb(158, 27, 50)", "rgb(255, 255, 255)"]);
  }
  await page.setViewportSize({ width: 320, height: 900 });
  await frame.waitForFunction(() => innerWidth <= 320);
  assert.ok(await frame.evaluate(() => document.body.scrollWidth <= innerWidth));
  await page.setViewportSize({ width: 1000, height: 900 });
  // Observe the actual delayed result arriving in the component before
  // asserting. An unresolved callback would not exercise the stale-result guard.
  await frame.evaluate(() => {
    window.addEventListener("message", (event) => {
      if (event.data?.result?.structuredContent?.domain?.id === "ventas")
        window.delayedSalesReceived = true;
    });
  });
  holdSales = true;
  await select(salesTitle);
  const timeout = AbortSignal.timeout(8000);
  await Promise.race([
    started.promise,
    new Promise((_, reject) =>
      timeout.addEventListener("abort", () => reject(timeout.reason)),
    ),
  ]);
  await select(supportTitle);
  await app.getByText(supportSourceLabel, { exact: true }).waitFor();
  release.resolve();
  await frame.waitForFunction(() => window.delayedSalesReceived);
  await page.waitForFunction(() => window.currentDomain?.id === "soporte");
  assert.equal(await app.locator("#scope").innerText(), supportTitle + " / soporte");
  assert.equal(
    await app.getByText("BigQuery · clientes", { exact: true }).count(),
    0,
  );
  assert.equal(
    await app.getByText(supportSourceLabel, { exact: true }).count(),
    1,
  );
  assert.deepEqual(await page.evaluate(() => window.currentDomain), {
    id: "soporte",
    title: supportTitle,
    revision: 3,
  });
  const useInReader=inspector.getByRole("button",{name:"Use in Reader",exact:true});
  readerReferenceFault=true;
  await useInReader.click();
  await dialog.getByRole("status").getByText(/do not match the selected domain/).waitFor();
  assert.equal(await dialog.getByRole("button",{name:"Ask in chat"}).count(),0);
  await dialog.getByRole("button",{name:"Close",exact:true}).click();
  readerReferenceFault=false;
  await useInReader.click();
  await dialog.getByText("Requires a Reader connected to this same editorial workspace.",{exact:true}).waitFor();
  const readFrom=dialog.getByLabel("Read from",{exact:true}), uri=dialog.getByLabel("Domain reference",{exact:true});
  assert.equal(await readFrom.locator("option").count(),1);
  assert.equal(await uri.inputValue(),"kc-domain://catalog/soporte");
  await dialog.getByRole("button",{name:"Copy reference",exact:true}).click();
  await dialog.getByRole("status").getByText(/Domain reference (selected|copied)/).waitFor();
  await dialog.getByRole("button",{name:"Close",exact:true}).click();
  await app.getByRole("button", { name: "Request domain", exact: true }).click();
  await dialog.getByLabel("ID", { exact: true }).fill("zones");
  await dialog.getByLabel("Name", { exact: true }).fill("Zones");
  await dialog.getByLabel("Description", {exact:true}).fill("Original domain purpose.");
  const hostingProject = dialog.getByRole("combobox", {name:"Hosting project", exact:true});
  assert.equal(await hostingProject.inputValue(), "");
  await dialog.getByRole("button", { name:"Request", exact:true }).click();
  assert.equal(await hostingProject.evaluate(input => input.validity.valueMissing), true);
  await hostingProject.selectOption("__manual__");
  const projectId=dialog.getByRole("textbox",{name:"Project ID",exact:true});
  await projectId.fill("bad_id");
  await dialog.getByLabel("Hosting region",{exact:true}).fill("BAD REGION");
  assert.equal(await projectId.evaluate(input=>input.validity.patternMismatch),true);
  assert.equal(await dialog.getByLabel("Hosting region",{exact:true}).evaluate(input=>input.validity.patternMismatch),true);
  await projectId.fill("1234567890");
  assert.equal(await projectId.evaluate(input=>input.checkValidity()),true);
  await dialog.getByRole("button", {name:"Load more projects"}).click();
  assert.equal(await projectId.inputValue(),"1234567890");
  await hostingProject.locator('option[value="' + secondProject + '"]').waitFor({state:"attached"});
  await hostingProject.focus();
  await hostingProject.press("Home");
  await hostingProject.press("ArrowDown");
  assert.equal(await hostingProject.locator("option:checked").textContent(), "Primary catalog · " + project + " · Publishing disabled");
  await hostingProject.press("ArrowDown");
  assert.equal(await hostingProject.inputValue(), secondProject);
  assert.equal(await hostingProject.locator("option:checked").textContent(), "West catalog · " + secondProject);
  assert.equal(await dialog.getByLabel("Hosting region", {exact:true}).inputValue(), secondRegion);
  await dialog.getByText("Hosting destination · "+secondProject+" / "+secondRegion,{exact:true}).waitFor();
  for (const width of [320,390,1000]) {
    await page.setViewportSize({width,height:900});
    assert.ok(await dialog.evaluate(node => node.scrollWidth <= node.clientWidth + 1));
  }
  if (process.env.KC_QA_PROJECT_SCREENSHOT) {
    await page.evaluate(() => window.setCatalogTheme("light"));
    await frame.waitForFunction(() => getComputedStyle(document.querySelector(".main-pane")).backgroundColor === "rgb(255, 255, 255)");
    await hostingProject.focus();
    await page.locator("iframe").screenshot({path:process.env.KC_QA_PROJECT_SCREENSHOT});
  }
  await dialog.getByLabel("Editorial parent domain").selectOption("soporte");
  await dialog.getByRole("button", { name: "Request", exact: true }).click();
  await dialog.waitFor({ state: "hidden" });
  await inspector.getByText("Hosting project · " + secondProject + " / " + secondRegion, {exact:true}).waitFor();
  await inspector.getByRole("button", {name:"Save to Google"}).click();
  assert.equal(await dialog.getByLabel("Index editorial records as native Google entries").isDisabled(), true);
  assert.equal(await dialog.getByLabel("Index editorial records as native Google entries").isChecked(), true);
  assert.equal(await dialog.getByLabel("Include published ontology table").isChecked(), false);
  await dialog.getByRole("button", {name:"Preview snapshot"}).click();
  await dialog.getByText("Google entry group", {exact:true}).waitFor();
  await dialog.getByRole("button", {name:"Save snapshot"}).click();
  await dialog.waitFor({state:"hidden"});
  const storage = inspector.getByRole("region", {name:"Domain storage"});
  await storage.getByText("Workspace matches the Google save", {exact:true}).waitFor();
  assert.equal(await storage.getByText("Revision 1", {exact:true}).count(), 2);
  await useInReader.click();
  const readerStatus=dialog.getByLabel("Approval",{exact:true}), code=dialog.getByLabel("Reader tool call JSON",{exact:true});
  await dialog.getByRole("button",{name:"Ask in chat",exact:true}).waitFor();
  assert.equal(await readFrom.inputValue(),"publication");
  assert.equal(await readerStatus.inputValue(),"approved");
  await dialog.getByText("Reader tool call",{exact:true}).click();
  const readArgs=JSON.parse(await code.inputValue()).arguments;
  await page.setViewportSize({width:320,height:900});
  assert.ok(await uri.evaluate(n=>n.scrollHeight<=n.clientHeight+1),"The entire domain reference is visible on mobile");
  assert.equal(readArgs.reference,"kc-domain://projects/"+secondProject+"/locations/"+secondRegion+"/domains/zones");
  assert.equal(readArgs.revision,1); assert.equal(readArgs.origin,"google"); assert.equal(readArgs.expected_publication,undefined);
  await readerStatus.selectOption("pending");
  await dialog.getByRole("button",{name:"Ask in chat",exact:true}).press("Enter");
  await dialog.getByText("Requested in this conversation.",{exact:true}).waitFor();
  const handoffPrompt=await page.evaluate(()=>window.requestedOntology);
  assert.ok(handoffPrompt.includes(savedZoneReceipt.confirmation) && handoffPrompt.includes(savedZoneReceipt.resource) &&
    handoffPrompt.includes('"status":"pending"'));
  await readFrom.selectOption("workspace");
  assert.equal(await readerStatus.inputValue(),"approved");
  assert.equal(JSON.parse(await code.inputValue()).arguments.origin,"workspace");
  for (const width of [320,390,1000]){
    await page.setViewportSize({width,height:900});
    assert.ok(await dialog.evaluate(n=>n.scrollWidth<=n.clientWidth+1),"Reader references at "+width);
  }
  await dialog.getByRole("button",{name:"Close",exact:true}).click();
  const verifySnapshot = storage.getByRole("button", {name:"Verify in Google"});
  for (const [fault, feedback] of [["denied", /Could not verify.*403/], ["other", /different snapshot/], ["digest", /different snapshot/],
                                  [null, /Verified in Google · revision 1 · 2 editorial records/]]) {
    zoneVerificationFault = fault;
    await verifySnapshot.click();
    await storage.getByRole("status").getByText(feedback).waitFor();
  }
  const approval = inspector.getByRole("region", {name:"Content approval"});
  const oldCounts = await approval.locator(".approval-count").allTextContents();
  async function checkStorageLayout(label) {
    await page.evaluate(() => window.setCatalogTheme("light"));
    await frame.waitForFunction(() => getComputedStyle(document.querySelector(".main-pane")).backgroundColor === "rgb(255, 255, 255)");
    for (const width of [320, 390, 1000]) {
      await page.setViewportSize({width, height:900});
      assert.ok(await frame.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1));
      const fits = await storage.evaluate(node => node.scrollWidth <= node.clientWidth + 1);
      assert.ok(fits, "Storage panel clips at " + width + "px");
      if (process.env.KC_QA_STORAGE_SCREENSHOT && width !== 390) {
        await inspector.screenshot({path:process.env.KC_QA_STORAGE_SCREENSHOT + "-" + label + "-" + width + ".png"});
      }
    }
  }
  await checkStorageLayout("saved");
  await page.waitForFunction(()=>window.currentDomain?.storage?.state==="at_google_revision");
  const selectedContext=await page.evaluate(()=>window.currentDomain);
  assert.equal(selectedContext.project,secondProject); assert.equal(selectedContext.location,secondRegion);
  assert.equal(selectedContext.storage.resource,savedZoneReceipt.resource);
  assert.equal(selectedContext.storage.expected_confirmation,savedZoneReceipt.confirmation);
  assert.equal(selectedContext.storage.google_revision,1);
  const editedZone = await client.callTool({name:"domain_action", arguments:{domain_id:"zones",
    action:"update", expected_revision:1, payload:{description:"A locally revised domain purpose."}}});
  assert.ok(!editedZone.isError);
  await app.getByRole("button", {name:"Refresh catalog",exact:true}).click();
  await storage.getByText("Local changes since the Google save", {exact:true}).waitFor();
  await storage.getByText("Revision 2", {exact:true}).waitFor();
  await storage.getByText("Revision 1", {exact:true}).waitFor();
  assert.deepEqual(await approval.locator(".approval-count").allTextContents(), oldCounts);
  assert.equal(await inspector.getByLabel("Report source").inputValue(), "workspace");
  await checkStorageLayout("draft");
  await page.waitForFunction(()=>window.currentDomain?.storage?.state==="local_ahead");
  assert.equal((await page.evaluate(()=>window.currentDomain)).storage.google_revision,1);
  // The assistant can save the current revision elsewhere while the iframe lacks focus.
  await page.getByRole("button", {name:"Test conversation"}).click();
  savedZoneReceipt = {...savedZoneReceipt, revision:2, confirmation:"f".repeat(64)};
  await app.locator("#select-project").focus();
  await storage.getByText("Workspace matches the Google save", {exact:true}).waitFor();
  assert.equal(await storage.getByText("Revision 2", {exact:true}).count(), 2);
  await page.waitForFunction(()=>window.currentDomain?.storage?.google_revision===2);
  assert.deepEqual(await approval.locator(".approval-count").allTextContents(), oldCounts);
  const newerAttempt=attempt(2,"6"), olderAttempt=attempt(1,"7"), invalidAttempt={...attempt(2,"8"),location:region};
  nextRecovery=olderAttempt;
  const initialRecovery={total:2,candidates:[newerAttempt,invalidAttempt],unverified_count:1,
    next_page:{tool:"list_google_publication_recoveries",arguments:{domain_id:"zones",project:secondProject,location:secondRegion,
      limit:1,after_revision:2,after_confirmation:newerAttempt.confirmation}}};
  async function showInterrupted() {
    recoveryPage=initialRecovery;
    await page.getByRole("button",{name:"Test conversation"}).click();
    await app.locator("#select-project").focus();
    await storage.getByText("1 publication attempt with incomplete identifying information.",{exact:true}).waitFor();
    await storage.getByRole("button",{name:"Check interrupted publication",exact:true}).click();
    assert.equal(await dialog.getByRole("button",{name:/Check final marker for/}).count(),1);
  }
  await showInterrupted();
  for (const width of [320,390,1000]) {
    await page.setViewportSize({width,height:900});
    assert.ok(await dialog.evaluate(node=>node.scrollWidth<=node.clientWidth+1),"Interrupted publication dialog at "+width);
  }
  const moreAttempts=dialog.getByRole("button",{name:"More attempts",exact:true});
  recoveryPageFault=true;
  await moreAttempts.click();
  await dialog.getByRole("status").getByText(/does not match this domain/).waitFor();
  recoveryPageFault=false;
  await moreAttempts.click();
  const checkMarker=dialog.getByRole("button",{name:/Check final marker for Revision 1/});
  for (const [outcome,expected] of [["incomplete",/no final marker/],["denied",/403/],["wrong-uid",/does not match this publication attempt/]]) {
    recoveryOutcome=outcome;
    await checkMarker.click();
    await dialog.getByRole("status").getByText(expected).waitFor();
  }
  recoveryOutcome="recovered";await checkMarker.press("Enter");
  await dialog.waitFor({state:"hidden"});
  await app.getByText("Revision 1 · Recovered the workspace receipt from Google.",{exact:true}).waitFor();
  assert.equal(await storage.getByRole("button",{name:"Check interrupted publication"}).count(),0);
  await showInterrupted();await moreAttempts.click();
  recoveryOutcome="already_recorded";await checkMarker.click();
  await app.getByText("Revision 1 · The workspace receipt was already recorded.",{exact:true}).waitFor();
  assert.equal(recoveryCalls.length,5);
  assert.deepEqual(await approval.locator(".approval-count").allTextContents(),oldCounts);
  assert.equal(snapshotCalls.length, 5);
  await inspector.getByRole("button", { name:"Governance", exact:true }).click();
  await dialog.waitFor({state:"hidden"});
  await app.getByRole("button", {name:"Prepare Google Cloud plan"}).click();
  assert.equal(await dialog.getByLabel("Target project").inputValue(), secondProject);
  assert.equal(await dialog.getByLabel("Target project").isEditable(), false);
  assert.equal(await dialog.getByLabel("Target region").inputValue(), secondRegion);
  await dialog.getByRole("button", {name:"Cancel",exact:true}).click();
  await app.locator("#tabs").getByRole("button", { name: "Sources", exact:true }).click();
  const supportEdge = app.getByRole("img", { name: supportTitle + " contains the subdomain Zones" });
  await supportEdge.waitFor({ state: "attached" });
  for (const [id, title] of [["abasto", "Acquisitions"], ["banca", "Banking"]]) {
    const result = await client.callTool({ name: "request_domain", arguments: { id, title, project, location:region } });
    assert.ok(!result.isError);
  }
  await app.getByRole("button", { name: "Refresh catalog" }).click();
  await app.getByText("2 / 2", { exact: true }).waitFor();
  await supportEdge.waitFor({ state: "attached" });
  await inspector.getByRole("button", { name: supportTitle, exact: true }).click();
  await app.getByText("1 / 2", { exact: true }).waitFor();
  await supportEdge.waitFor({ state: "attached" });
  await app.getByText(supportSourceLabel, { exact: true }).waitFor();
  // An assistant tool can edit either column from the chat while the card lacks focus.
  const chat = page.getByRole("button", { name: "Test conversation" });
  await app.getByLabel("Compare with", { exact: true }).selectOption("ventas");
  await app.locator("#tabs").getByRole("button", { name: "Contexts", exact: true }).click();
  await app.getByText("Domain · " + supportTitle, { exact: true }).waitFor();
  const peerCount = compare.locator('tr[data-kind="context"] td[data-owner="ventas"]');
  const oldPeerCount = Number(await peerCount.innerText());
  async function externalChange(id) {
    const detail = await client.callTool({ name: "open_domain", arguments: { domain_id: id } });
    const added = await client.callTool({ name: "domain_action", arguments: {
      domain_id: id, expected_revision: detail.structuredContent.domain.revision, action: "add",
      payload: { kind: "context", id: "cambio-chat", title: "Context added in chat to " + id },
    } });
    assert.ok(!added.isError);
  }
  await chat.click();
  await externalChange("ventas");
  await app.locator("#select-project").focus();
  await peerCount.getByRole("button", { name: salesTitle + " · Contexts · " + (oldPeerCount + 1) }).waitFor();
  assert.equal(await app.locator("#record-owner").textContent(), "Domain · " + supportTitle);
  assert.equal(await app.getByText("Context added in chat to ventas", { exact: true }).count(), 0);
  await app.getByRole("button", { name: "Request domain", exact: true }).click();
  await dialog.getByLabel("Name", { exact: true }).fill("Unsaved draft");
  await chat.click();
  await externalChange("soporte");
  await dialog.getByLabel("Name", { exact: true }).focus();
  assert.equal(await dialog.getByLabel("Name", { exact: true }).inputValue(), "Unsaved draft");
  await dialog.getByRole("button", { name: "Cancel", exact: true }).click();
  await app.getByText("Context added in chat to soporte", { exact: true }).waitFor();
  assert.equal(await app.getByLabel("Compare with", { exact: true }).inputValue(), "ventas");
  await inspector.getByRole("button", { name: "Governance", exact: true }).click();
  await app.getByRole("button", { name: "Prepare Google Cloud plan" }).click();
  await dialog.getByLabel("Target project").fill(project);
  await dialog.getByLabel("Target region").fill(region);
  await dialog.getByRole("button", { name: "Preview" }).click();
  await dialog.getByText("Editorial publication pending.").waitFor();
  await dialog.getByText("Google Cloud is read-only for this target.").waitFor();
  await dialog.getByText("Enter the owner’s name to prepare domain creation in Google Cloud.").waitFor();
  assert.equal(preparedArchive.domain_id, "soporte");
  assert.equal(preparedArchive.target, remotePath + "soporte");
  const pendingRevision = preparedArchive.revision;
  await dialog.getByRole("button", { name: "Save file" }).click();
  await dialog.waitFor({ state: "hidden" });
  await app.getByRole("button", { name: "Review", exact: true }).click();
  await dialog.getByRole("button", { name: "Mark as reviewed" }).click();
  await dialog.waitFor({ state: "hidden" });
  await app.getByRole("button", { name: "Publish revision", exact: true }).click();
  await dialog.getByRole("button", { name: "Publish to this workspace" }).click();
  await dialog.waitFor({ state: "hidden" });
  await app.getByRole("button", { name: "Download plugin", exact: true }).click();
  await dialog.getByText(supportTitle + " / soporte · release " + (pendingRevision + 2)).waitFor();
  await dialog.getByRole("button", { name: "Save file" }).click();
  await dialog.waitFor({ state: "hidden" });
  assert.deepEqual(savedArchives, [
    "ventas-r" + sales.domain.revision + "-report.pdf",
    "google-soporte-r" + pendingRevision + ".zip", "kc-soporte-r" + (pendingRevision + 2) + ".zip",
  ]);
  // A conversational tool result opens the correct domain and reuses the private bytes.
  const salesRevision = (await client.callTool({ name: "open_domain", arguments: { domain_id: "ventas" } })).structuredContent.domain.revision;
  const direct = await client.callTool({ name: "export_domain_report", arguments: { domain_id: "ventas", expected_revision: salesRevision } });
  assert.ok(!direct.isError);
  preparedArchive = { ...direct.structuredContent, bytes: direct._meta.content_base64 };
  const reportCount = reportCalls.length;
  await page.evaluate((result) => window.deliverCatalogResult(result), direct);
  await dialog.getByText(salesTitle + " / ventas · revision " + salesRevision).waitFor();
  await dialog.getByRole("button", { name: "Save file" }).click();
  await dialog.waitFor({ state: "hidden" });
  assert.equal(reportCalls.length, reportCount);
  assert.equal(savedArchives.at(-1), preparedArchive.filename);
  // Hosts omitting binary metadata fetch the exact revision. Without downloadFile, save via the link.
  const { _meta, ...stripped } = await client.callTool({ name: "export_domain_report", arguments: {
    domain_id: "soporte", expected_revision: pendingRevision + 2,
  } });
  assert.ok(_meta.content_base64 && !stripped.isError);
  await frame.evaluate(() => { window.catalogHost.canDownload = () => false; });
  await page.evaluate((result) => window.deliverCatalogResult(result), stripped);
  const link = dialog.getByRole("link", { name: "Save soporte-r" + (pendingRevision + 2) + "-report.pdf" });
  const [download] = await Promise.all([page.waitForEvent("download"), link.click()]);
  assert.equal(download.suggestedFilename(), preparedArchive.filename);
  assert.deepEqual(await readFile(await download.path()), Buffer.from(preparedArchive.bytes, "base64"));
  assert.deepEqual(reportCalls.at(-1), { domain_id: "soporte", expected_revision: pendingRevision + 2 });
  await dialog.getByRole("button", { name: "Close" }).click();
  const reviewRequest = { domain_id:"soporte", expected_revision:pendingRevision+2, format:"pdf_with_specimens" };
  const { _meta:reviewBytes, ...strippedReview } = await client.callTool({name:"export_domain_report",arguments:reviewRequest});
  await page.evaluate(result => window.deliverCatalogResult(result), strippedReview);
  await dialog.getByRole("heading",{name:"Specimen review",exact:true}).waitFor();
  const reviewLink = dialog.getByRole("link",{name:/-specimen-review\.pdf$/});
  const [reviewDownload] = await Promise.all([page.waitForEvent("download"),reviewLink.click()]);
  assert.equal(reviewDownload.suggestedFilename(), strippedReview.structuredContent.filename);
  assert.deepEqual(await readFile(await reviewDownload.path()), Buffer.from(reviewBytes.content_base64,"base64"));
  assert.deepEqual(reportCalls.at(-1), reviewRequest);
  await dialog.getByRole("button",{name:"Close"}).click();
  // A portable export can open without a local domain. The original tool input and private bytes have separate pins.
  const foreign="portable-unregistered", googleRevision=5, group="projects/"+project+"/locations/"+region+"/entryGroups/foreign";
  const dataset="//bigquery.googleapis.com/projects/"+project+"/datasets/kc_portable_unregistered_r5_abcdef012345";
  const receipt={domain_id:foreign,revision:googleRevision,scope_mode:"entry_group",entry_group:group,entry_group_uid:"uid-foreign",
    project,location:region,resource:dataset,confirmation:"1".repeat(64),row_sha256:{editorial_content_v1:"2".repeat(64)}};
  const pins={domain_id:foreign,expected_revision:googleRevision,source:"google",receipt,
    portable_scope:{project,location:region,scope_uid:receipt.entry_group_uid,confirmation:receipt.confirmation}};
  const gs={origin:"verified_bigquery_table",receipt_source:"caller_supplied",confirmation_evidence:"legacy_receipt_only",
    domain_id:foreign,revision:googleRevision,scope_mode:"entry_group",scope_uid:receipt.entry_group_uid,project,location:region,
    entry_group:group,entry_group_uid:receipt.entry_group_uid,confirmation:receipt.confirmation,
    dataset,table:"editorial_content_v1",row_sha256:receipt.row_sha256.editorial_content_v1};
  const priorSelected=await page.evaluate(()=>window.currentDomain?.id);
  for (const archive of [false,true]) {
    const args={...pins,...(archive?{topic_id:"evidence",include_documents:true}:{format:"pdf",approval_filter:"all"})};
    const blob=Buffer.from(archive?"PK\x03\x04fixture":"%PDF-1.4 fixture");
    const filename=foreign+(archive?"-evidence-r5-ontologies-with-documents.zip":"-r5-report-including-pending.pdf");
    const file={domain_id:foreign,revision:googleRevision,google_snapshot:gs,source:"google",
      content_type:archive?"application/zip":"application/pdf",filename,size_bytes:blob.length,
      artifact_sha256:createHash("sha256").update(blob).digest("hex"),
      ...(archive?{topic_id:"evidence",includes_documents:true,analysis_revision:3}:{approval_filter:"all"})};
    portableResponse={content:[],structuredContent:file,_meta:{content_base64:blob.toString("base64")}};
    const deliver=(input,result)=>page.evaluate(([a,r])=>window.deliverPortableResult(a,r),[input,result]);
    await deliver(args,portableResponse);
    const ready=dialog.getByRole("link",{name:"Save "+filename,exact:true});
    await ready.waitFor();
    assert.equal(await page.evaluate(()=>window.currentDomain?.id),priorSelected);
    await dialog.getByRole("button",{name:"Close",exact:true}).click();
    if (!archive) {
      for(const [badArgs,badResult,notice] of [
        [{...args,portable_scope:{...pins.portable_scope,location:"us-south1"}},portableResponse,/does not match the requested Google domain/],
        [args,{...portableResponse,_meta:{content_base64:Buffer.alloc(blob.length).toString("base64")}},/file bytes do not match/],
        [{},portableResponse,/must provide the original export arguments/],
      ]){
        await deliver(badArgs,badResult);await app.getByText(notice).waitFor();
        assert.equal(await ready.count(),0);
      }
    }
    const readsBefore=portableReads.length;
    await deliver(args,{content:[],structuredContent:{...file,content_base64:blob.toString("base64")}});
    await dialog.getByRole("button",{name:"Prepare verified download",exact:true}).click();
    await ready.waitFor();
    assert.equal(portableReads.length,readsBefore+1);
    assert.deepEqual(portableReads.at(-1).arguments,args);
    assert.equal(await page.evaluate(()=>window.currentDomain?.id),priorSelected);
    await dialog.getByRole("button",{name:"Close",exact:true}).click();
  }
  portableResponse=null;
  // Old conversations may contain the original combined PDF or only its metadata.
  const oldFilename = "soporte-r" + (pendingRevision + 2) + "-specimen-review-with-pending.pdf";
  const legacy = {...strippedReview, structuredContent:{...strippedReview.structuredContent,
    filename:oldFilename, approval_filter:"all"}};
  delete legacy.structuredContent.source;
  const originalCalls = reportCalls.length;
  await page.evaluate(result => window.deliverCatalogResult(result), {...legacy,_meta:reviewBytes});
  await dialog.getByText("Historical edition with approved and pending content.").waitFor();
  await dialog.getByText("Source not recorded in this attachment · revision "+(pendingRevision+2)+".",{exact:true}).waitFor();
  const oldLink = dialog.getByRole("link",{name:"Save " + oldFilename,exact:true});
  const [historicDownload] = await Promise.all([page.waitForEvent("download"),oldLink.click()]);
  assert.deepEqual(await readFile(await historicDownload.path()), Buffer.from(reviewBytes.content_base64, "base64"));
  assert.equal(reportCalls.length,originalCalls);
  await dialog.getByRole("button",{name:"Close"}).click();
  await page.evaluate(result => window.deliverCatalogResult(result), legacy);
  await dialog.getByText(/original combined file was unavailable/).waitFor();
  await dialog.getByRole("link",{name:/-specimen-review-including-pending\.pdf$/}).waitFor();
  assert.deepEqual(reportCalls.at(-1), {...reviewRequest, approval_filter:"all"});
  assert.equal(preparedArchive.approval_filter,"all");
  await dialog.getByRole("button",{name:"Close"}).click();
  await navigate({view:"domain",domain_id:"soporte"});
  assert.equal(await inspector.getByLabel("Report source").inputValue(), "workspace");
  await inspector.getByLabel("Report source").selectOption("google");
  await inspector.getByRole("button",{name:"Export PDF report", exact:true}).click();
  const googleNotice = "Google Knowledge Catalog · revision " + support.domain.revision +
    ". Current workspace revision " + (pendingRevision + 2) + ".";
  await dialog.getByText(googleNotice,{exact:true}).waitFor();
  assert.equal(reportCalls.at(-1).expected_revision, support.domain.revision);
  await dialog.getByRole("button",{name:"Close"}).click();
  // A chat artifact that names a foreign cloud home cannot open against the selected domain.
  const otherHomeReport=structuredClone(snapshotReport);
  Object.assign(otherHomeReport.structuredContent.google_snapshot,{project:secondProject, location:secondRegion,
    dataset:"//bigquery.googleapis.com/projects/"+secondProject+"/datasets/foreign",table:"editorial_content_v1",row_sha256:"a".repeat(64)});
  await page.evaluate(result=>window.deliverCatalogResult(result),otherHomeReport);
  await app.getByText("Select a verified Google snapshot for this domain.",{exact:true}).waitFor();
  assert.equal(await dialog.count(),0);
  // A pinned historical cloud artifact also opens from a conversational result.
  await page.evaluate(result => window.deliverCatalogResult(result), snapshotReport);
  await dialog.getByText(googleNotice,{exact:true}).waitFor();
  await dialog.getByRole("button",{name:"Close"}).click();
  await inspector.getByLabel("Report source").selectOption("workspace");
  await navigate({view:"sources"});
  await app.getByRole("button", { name: "Discover documents", exact: true }).click();
  const seed = "https://docs.example.org/guides/";
  await dialog.getByLabel("Starting URLs").fill(seed);
  await dialog.getByLabel("Search topics").fill("cloud\nself-host");
  await dialog.getByLabel("Page budget").fill("12");
  await dialog.getByRole("button", { name: "Preview search" }).click();
  await dialog.getByText(/allow-web-prefix/).waitFor();
  execFileSync(python, ["-m", "knowledge_catalog.cli", "--home", home, "domains", "allow-web-prefix", "soporte", seed], {env});
  await dialog.getByRole("button", { name: "Preview search" }).click();
  await dialog.getByText("3 pages examined · 3 parsed · 2 unique matches · 2 shown").waitFor();
  await dialog.getByRole("checkbox", { name: "Local runner guide" }).uncheck();
  await dialog.getByText("Scan details").click();
  await dialog.getByText(/No topic matches in captured content/).waitFor();
  await dialog.getByRole("button", { name: "Save selected documents" }).click();
  await dialog.waitFor({ state: "hidden" });
  await app.locator("#rows").getByText("Cloud runner guide", {exact:true}).waitFor();
  assert.equal(await app.locator("#rows").getByText("Local runner guide", {exact:true}).count(), 0);
  const updated = await client.callTool({name: "open_domain", arguments: {domain_id: "soporte"}});
  assert.equal(updated.structuredContent.domain.revision, pendingRevision + 3);
  assert.equal(updated.structuredContent.items.filter((i) => i.reference?.startsWith(seed)).length, 1);
  const untouched = await client.callTool({name: "open_domain", arguments: {domain_id: "ventas"}});
  assert.equal(untouched.structuredContent.domain.revision, salesRevision);
  assert.equal(untouched.structuredContent.items.filter((i) => i.reference?.startsWith(seed)).length, 0);
  await app.getByRole("button", {name:"Discover documents",exact:true}).click();
  await dialog.getByLabel("Starting URLs").waitFor();
  await dialog.getByRole("button", { name: "Cancel" }).click();
  async function tool(name, input) {
    const received = await client.callTool({name, arguments:input});
    assert.ok(!received.isError, received.content?.[0]?.text);
    return received.structuredContent;
  }
  const analysisOwner = "ontology-lab", topic = {domain_id:analysisOwner, topic_id:"deployments"};
  await tool("request_domain",{id:analysisOwner,title:"Ontology lab",project,location:region});
  for (const [i,id] of ["alpha","beta"].entries()) await tool("domain_action",{
    domain_id:analysisOwner,expected_revision:i+1,action:"add",payload:{kind:"taxonomy",id,title:id.toUpperCase()}});
  execFileSync(python, ["-m", "knowledge_catalog.cli", "--home", home, "domains", "allow-web-prefix", analysisOwner, seed], {env});
  await tool("crawl_domain_documents",{domain_id:analysisOwner,expected_revision:3,seed_url:seed+"long-cloud",max_pages:1});
  const manifest = await tool("ontology_source_manifest",topic);
  const source = manifest.rows[0], revision = manifest.domain_revision;
  const pinned = {source_id:source.source_id,sha256:source.sha256};
  const document = await tool("read_domain_document",{domain_id:analysisOwner,...pinned});
  const passage = document.passages.find(p=>p.text.includes("managed sandbox"));
  const evidence = {locator:passage.locator,quote:passage.text};
  const concepts = [{id:"worker",label:"Cloud runner",definition:"A worker that runs a task."},
    {id:"sandbox",label:"Managed sandbox",definition:"A managed execution environment."},
    {id:"alpha-runner",label:"Alpha runner",definition:"The runner referenced by the Alpha guide."}];
  const localEdge = {from_id:"worker",predicate:"uses",to_id:"sandbox"};
  await tool("stage_source_ontology",{...topic,expected_revision:revision,source:{...pinned,status:"analyzed",
    note:"Deployment terminology.",concepts:concepts.map(c=>({...c,...evidence})),relations:[{...localEdge,...evidence}],
    observations:[{subject_id:"alpha",local_id:"sandbox",state:"present",qualifier:"Runner scope.",...evidence}]}});
  const model = {title:"Deployment vocabulary",scope:"Runtime terminology",questions:["Where do tasks execute?"],
    subjects:["alpha","beta"],concepts,mappings:concepts.map(c=>({source_id:source.source_id,local_id:c.id,
      canonical_id:c.id,match:"exact",rationale:"Same definition and scope."})),
    relations:[{...localEdge,evidence:[{source_id:source.source_id,...localEdge}]}],
    schema_review:{aliases:[],concepts:concepts.map(c=>({id:c.id,role:c.id==="alpha-runner"?"specimen":"schema",
      reason:c.id==="alpha-runner"?"Names one deployed runner.":"Has a reusable architectural definition."})),
      relations:[{...localEdge,role:"schema",reason:"A runner can use an execution environment."}]},
    specimen_cases:[
      {id:"alpha-sandbox",subject_id:"alpha",concept_id:"sandbox",expected:"present",
        rationale:"The Alpha guide describes a managed sandbox.",scope:{source_id:source.source_id,local_id:"sandbox"}},
      {id:"beta-sandbox",subject_id:"beta",concept_id:"sandbox",expected:"unknown",
        rationale:"Beta has no qualifying observation for a managed sandbox."},
    ]};
  const preview = await tool("preview_domain_ontology",{...topic,expected_revision:revision,model});
  await tool("apply_domain_ontology",{...topic,expected_revision:revision,proposal_id:preview.proposal_id});
  const updatedDomain = await client.callTool({name:"open_domain",arguments:{domain_id:analysisOwner}});
  await page.evaluate(r=>window.deliverCatalogResult(r),updatedDomain);
  await app.getByText("Ontology lab / ontology-lab",{exact:true}).waitFor();
  const focusedGraph = await client.callTool({name:"open_domain", arguments:{
    domain_id:analysisOwner, view:"ontology_graph", topic_id:topic.topic_id, concept_id:"worker",
  }});
  assert.ok(!focusedGraph.isError);
  await page.evaluate(r=>window.deliverCatalogResult(r),focusedGraph);
  await dialog.getByRole("heading",{name:"Cloud runner",exact:true}).waitFor();
  const canvas=dialog.locator(".rdf-svg");
  assert.equal(await canvas.locator(".rdf-node").count(),2);
  assert.match(await dialog.locator(".rdf-stats").textContent(), /2 of 2 concepts shown · 1 relationship · 1 connected component/);
  await dialog.getByRole("heading",{name:"Ontology schema",exact:true}).waitFor();
  assert.equal(await canvas.locator('[data-concept="alpha-runner"]').count(),0);
  assert.equal(await canvas.locator(".rdf-path[marker-end]").count(),1);
  const arrow=canvas.locator(".rdf-edge[data-from=worker][data-predicate=uses][data-to=sandbox]");
  assert.equal(await arrow.locator("text").textContent(),"uses");
  await dialog.getByLabel("Search concepts").fill("sandbox");
  await dialog.getByLabel("Search concepts").press("Enter");
  assert.equal(await dialog.getByLabel("Select a concept").inputValue(),"sandbox");
  await dialog.getByRole("button",{name:"Ask chat",exact:true}).click();
  await page.waitForFunction(()=>window.requestedOntology?.includes('concept "sandbox" in domain ontology-lab'));
  const viewBox=await canvas.getAttribute("viewBox");
  await dialog.getByRole("button",{name:"Zoom in",exact:true}).click();
  assert.notEqual(await canvas.getAttribute("viewBox"),viewBox);
  await canvas.focus();await canvas.press("ArrowDown");await canvas.press("Home");
  await dialog.getByRole("heading",{name:"Explore concepts"}).waitFor();
  await arrow.locator("text").click();
  await dialog.locator(".rdf-proof blockquote").getByText(passage.text,{exact:true}).waitFor();
  await dialog.getByRole("button",{name:"Open cited passage",exact:true}).click();
  await dialog.getByText(passage.text,{exact:true}).waitFor();
  await dialog.getByRole("button",{name:"Read in context",exact:true}).click();
  await dialog.locator(".proof-context").first().waitFor();
  await dialog.getByRole("button",{name:"Close",exact:true}).click();
  await app.getByRole("button",{name:"Ontology graph",exact:true}).click();
  await dialog.getByLabel("Select a concept").waitFor();
  await dialog.getByRole("button",{name:"View specimen evidence graph",exact:true}).click();
  await dialog.getByRole("heading",{name:"Specimen evidence graph",exact:true}).waitFor();
  await dialog.locator(".rdf-omitted summary").click();
  await dialog.locator(".rdf-omitted").getByText("Alpha runner",{exact:true}).waitFor();
  assert.equal(await dialog.getByLabel("Select a concept").locator('option[value="alpha-runner"]').count(),0);
  assert.equal(await canvas.locator(".rdf-node").count(),2);
  await dialog.getByLabel("Select a concept").selectOption("worker");
  await dialog.getByRole("button",{name:"Return to ontology schema",exact:true}).click();
  await dialog.getByRole("heading",{name:"Cloud runner",exact:true}).waitFor();
  assert.equal(await canvas.locator('[data-concept="alpha-runner"]').count(),0);
  await dialog.getByRole("button",{name:"Close",exact:true}).click();
  const omittedPages = [];
  const lensRows = {
    concepts: ["worker","sandbox","queue","self-only","unsupported","uncited"].map(id=>({id,label:id})),
    relations: [
      {from_id:"worker",predicate:"uses",to_id:"sandbox",evidence_count:1},
      {from_id:"queue",predicate:"enqueues",to_id:"worker",evidence:[{source_id:"manual",locator:"§3",quote:"A queue sends tasks to the worker."}]},
      {from_id:"worker",predicate:"reflects",to_id:"worker",evidence_count:1},
      {from_id:"self-only",predicate:"reflects",to_id:"self-only",evidence_count:1},
      {from_id:"worker",predicate:"allegedly_uses",to_id:"unsupported",evidence_count:0},
      {from_id:"uncited",predicate:"allegedly_uses",to_id:"queue"},
    ],
    omitted: Array.from({length:41},(_,i)=>({id:"pending-"+i,label:"Pending "+i,reason:"scoped_canonical_relations_only"})),
  };
  projectedGraphPage = ({part,offset,limit}) => {
    if (part === "omitted") omittedPages.push(offset);
    const rows = lensRows[part], pageRows = rows.slice(offset,offset+limit);
    return {content:[],structuredContent:{
      domain_id:analysisOwner, domain_revision:updatedDomain.structuredContent.domain.revision,
      analysis_revision:focusedGraph.structuredContent.graph_focus.analysis_revision, topic_id:topic.topic_id,
      rows:pageRows, total:rows.length, offset, next_offset:offset+pageRows.length<rows.length ? offset+pageRows.length : null,
      counts:{concepts:6,relations:6,total_concepts:47,omitted_concepts:41},
    }};
  };
  await page.evaluate(r=>window.deliverCatalogResult(r),focusedGraph);
  const predicateFilter = dialog.getByLabel("Filter relationships");
  await predicateFilter.waitFor();
  assert.deepEqual(omittedPages,[0,40]);
  assert.equal(await canvas.locator(".rdf-node").count(),3);
  assert.equal(await canvas.locator('[data-concept="self-only"],[data-concept="unsupported"],[data-concept="uncited"]').count(),0);
  assert.equal(await predicateFilter.locator('option[value="allegedly_uses"]').count(),0);
  assert.equal(await dialog.locator(".rdf-omitted li").count(),44);
  assert.match(await dialog.locator(".rdf-omitted li").first().textContent(),/describes a particular implementation/);
  assert.match(await dialog.locator(".rdf-stats").textContent(),/3 of 47 concepts shown/);
  await dialog.getByLabel("Select a concept").selectOption("queue");
  await predicateFilter.selectOption("uses");
  assert.equal(await dialog.getByLabel("Select a concept").locator('option[value="queue"]').count(),0);
  assert.equal(await canvas.locator(".rdf-edge").count(),1);
  await predicateFilter.selectOption("reflects");
  assert.equal(await canvas.count(),0);
  await dialog.getByText("This relationship does not connect distinct concepts in this view.",{exact:true}).waitFor();
  await predicateFilter.selectOption("");
  assert.equal(await dialog.getByLabel("Select a concept").inputValue(),"queue");
  await dialog.getByRole("heading",{name:"queue",exact:true}).waitFor();
  // Selecting an unrelated arrow anchors the picker and restored graph at its subject.
  const conceptPicker = dialog.getByLabel("Select a concept");
  await dialog.getByLabel("Search concepts").fill("queue");
  await arrow.locator("text").dispatchEvent("click");
  await dialog.getByRole("heading",{name:"uses",exact:true}).waitFor();
  assert.deepEqual(await dialog.locator(".rdf-endpoints button").allTextContents(),["worker","sandbox"]);
  assert.equal(await conceptPicker.inputValue(),"worker");
  assert.equal(await canvas.locator(".rdf-node.rdf-selected").getAttribute("data-concept"),"worker");
  await predicateFilter.selectOption("uses");
  assert.equal(await conceptPicker.inputValue(),"worker");
  // An endpoint already chosen by the reader survives the same click and a redraw.
  await conceptPicker.selectOption("sandbox");
  await arrow.locator("text").dispatchEvent("click");
  await dialog.getByRole("heading",{name:"uses",exact:true}).waitFor();
  assert.equal(await conceptPicker.inputValue(),"sandbox");
  await predicateFilter.selectOption("");
  assert.equal(await conceptPicker.inputValue(),"sandbox");
  const groupScope = {domain_id:analysisOwner,domain_revision:updatedDomain.structuredContent.domain.revision,
    topic_id:topic.topic_id,analysis_revision:focusedGraph.structuredContent.graph_focus.analysis_revision,layer:"schema"};
  const pairs = [["sandbox","worker"],["document","reader"]];
  const groups = pairs.map(([a,b])=>({...groupScope,anchor_id:a,node_ids:[a,b],node_count:2,edge_count:1,
    representative:{from_id:b,predicate:"uses",to_id:a,from_label:b,to_label:a}}));
  const groupedRows = {components:groups,concepts:pairs.flat().map(id=>({id,label:id})),
    relations:groups.map(({representative})=>({...representative,evidence_count:1}))};
  projectedGraphPage = ({part,offset}) => ({content:[],structuredContent:{...groupScope,part,component_directory:true,
    rows:groupedRows[part],total:groupedRows[part].length,offset,next_offset:null,
    counts:{components:2,concepts:4,relations:2,total_concepts:4,omitted_concepts:0}}});
  await page.evaluate(r=>window.deliverCatalogResult(r),focusedGraph);
  const groupPicker = dialog.getByLabel("Connected group",{exact:true});
  await groupPicker.selectOption("document");
  assert.match(await dialog.locator(".rdf-stats").textContent(),/2 of 2 concepts in this group · 1 of 1 relationship shown/);
  assert.deepEqual(await canvas.locator(".rdf-node").evaluateAll(ns=>ns.map(n=>n.dataset.concept).sort()),["document","reader"]);
  await groupPicker.selectOption("");
  assert.equal(await canvas.locator(".rdf-node").count(),4);
  // A foreign directory can contain identical names and memberships.
  groups[1].domain_id = "wrong-domain";
  await page.evaluate(r=>window.deliverCatalogResult(r),focusedGraph);
  await dialog.getByText("The connected group belongs to a different graph or source version.",{exact:true}).waitFor();
  assert.equal(await canvas.count(),0);
  projectedGraphPage = null;
  await dialog.getByRole("button",{name:"Close",exact:true}).click();
  const openTopicForExport = () => app.getByRole("button",{name:/Topic ontology · Deployment vocabulary · r/}).click();
  await openTopicForExport();
  const noCloud = dialog.getByLabel("Ontology archive source").locator('option[value="google"]');
  assert.equal(await noCloud.evaluate(option => option.disabled),true,await noCloud.evaluate(option => option.outerHTML));
  await dialog.getByRole("button",{name:"Export ontologies",exact:true}).click();
  await dialog.getByRole("heading",{name:"Ontology archive",exact:true}).waitFor();
  await dialog.getByText("source-coverage.json · 1 assigned source · 1 verified document version.",{exact:true}).waitFor();
  await dialog.getByRole("link",{name:/-ontologies\.zip$/}).waitFor();
  assert.equal(ontologyExportCalls.at(-1).include_documents,undefined);
  await dialog.getByRole("button",{name:"Close",exact:true}).click();
  await openTopicForExport();
  for (const fault of ["legacy","stale","truncated"]) {
    ontologyArchiveFault = fault;
    await dialog.getByRole("button",{name:"Export with full source documents",exact:true}).click();
    await dialog.getByText(fault === "truncated" ? /complete source archive did not reach/ : /server did not confirm/).waitFor();
    assert.equal(await dialog.getByRole("link",{name:/-with-documents\.zip$/}).count(),0);
  }
  ontologyArchiveFault = undefined;
  await dialog.getByRole("button",{name:"Export with full source documents",exact:true}).click();
  await dialog.getByRole("heading",{name:"Ontology archive with source documents",exact:true}).waitFor();
  await dialog.getByText(/full captured text of the sources/).waitFor();
  const fullLink = dialog.getByRole("link",{name:/-ontologies-with-documents\.zip$/});
  const [fullDownload] = await Promise.all([page.waitForEvent("download"), fullLink.click()]);
  assert.deepEqual(await readFile(await fullDownload.path()),Buffer.from(preparedArchive.bytes,"base64"));
  assert.equal(ontologyExportCalls.at(-1).include_documents,true);
  await dialog.getByRole("button",{name:"Close",exact:true}).click();
  await app.getByRole("button",{name:/Topic ontology · Deployment vocabulary · r/}).click();
  await dialog.getByText("Deployment vocabulary",{exact:true}).waitFor();
  await dialog.getByRole("button",{name:"Specimen checks",exact:true}).click();
  await dialog.getByRole("heading",{name:"Specimen checks",exact:true}).waitFor();
  await dialog.getByText("2 passed · 0 failed · 0 unresolved",{exact:true}).waitFor();
  const positiveCase = dialog.locator(".ontology-row").filter({hasText:"Expected present · Observed present"});
  await positiveCase.getByText("Cited passage",{exact:true}).click();
  await positiveCase.getByText(passage.text,{exact:true}).waitFor();
  const unknownCase = dialog.locator(".ontology-row").filter({hasText:"Expected unknown · Observed unknown"});
  await unknownCase.getByText("Beta has no qualifying observation for a managed sandbox.",{exact:true}).waitFor();
  assert.equal(await unknownCase.locator(".ontology-proof").count(),0);
  await dialog.getByRole("button",{name:"Export specimen review PDF"}).click();
  await dialog.getByRole("heading",{name:"Specimen review",exact:true}).waitFor();
  await dialog.getByRole("link",{name:/-specimen-review\.pdf$/}).waitFor();
  assert.equal(reportCalls.at(-1).format,"pdf_with_specimens");
  await dialog.getByRole("button",{name:"Close",exact:true}).click();
  await app.getByRole("button",{name:/Topic ontology · Deployment vocabulary · r/}).click();
  await dialog.getByRole("button",{name:"Specimen checks",exact:true}).click();
  await dialog.getByLabel("PDF contents",{exact:true}).selectOption({label:"Pending changes only"});
  await dialog.getByRole("button",{name:"Export specimen review PDF"}).click();
  await dialog.getByRole("link",{name:/-specimen-review-pending-changes\.pdf$/}).waitFor();
  assert.equal(preparedArchive.approval_filter,"pending_changes");
  await dialog.getByRole("button",{name:"Close",exact:true}).click();
  assert.equal(await inspector.getByLabel("PDF contents").inputValue(),"pending_changes");
  await app.getByRole("button",{name:/Topic ontology · Deployment vocabulary · r/}).click();
  await dialog.getByRole("button",{name:"Source coverage",exact:true}).click();
  await dialog.getByText("1 cited passage · " + source.passage_count + " captured passages",{exact:true}).waitFor();
  await dialog.getByLabel("Source order").selectOption("lowest_citation_share");
  await dialog.getByText(/Ranked across this topic/).waitFor();
  const coverageRow=dialog.locator(".ontology-row").filter({hasText:source.source_id});
  for (const fault of ["other-domain","other-version"]) {
    passagePageFault=fault;
    await coverageRow.getByRole("button",{name:"Review passages",exact:true}).click();
    await dialog.getByText("The passages do not match the selected source, version or citation filter.",{exact:true}).waitFor();
    assert.equal(await dialog.getByRole("button",{name:"Open passage",exact:true}).count(),0);
    await dialog.getByRole("button",{name:"Source coverage",exact:true}).click();
  }
  passagePageFault=null;
  await coverageRow.getByRole("button",{name:"Review passages",exact:true}).click();
  assert.equal(await dialog.locator(".ontology-topic-details").evaluate(n=>n.open),false);
  await dialog.getByLabel("Passage citations").selectOption("cited");
  const query=dialog.getByRole("searchbox",{name:"Search captured passages"});
  await query.fill("managed sandbox");
  await query.press("Enter");
  await dialog.getByRole("button",{name:"Open passage",exact:true}).first().waitFor();
  await dialog.getByRole("button",{name:"Open passage",exact:true}).first().click();
  await dialog.locator(".proof-context").getByText(/managed sandbox/).first().waitFor();
  await dialog.getByRole("button",{name:"Back to passages",exact:true}).click();
  await query.waitFor();
  assert.equal(await query.inputValue(),"managed sandbox");
  assert.equal(await dialog.getByLabel("Passage citations").inputValue(),"cited");
  await dialog.getByLabel("Passage citations").selectOption("uncited");
  for (const needle of ["within the first window","milestone beyond the first window"]) {
    await query.fill(needle);
    await query.press("Enter");
    const record=await tool("read_domain_ontology",{...topic,view:"source",part:"passages",source_id:source.source_id,
      citation_filter:"uncited",passage_query:needle,limit:8});
    assert.equal(record.total,1);
    const reference=record.rows[0];
    assert.equal(reference.read_domain_document.offset,needle.startsWith("milestone") ? reference.excerpt_offset : reference.offset);
    assert.ok(reference.excerpt_offset-reference.offset > (needle.startsWith("milestone") ? 16000 : 3000));
    await dialog.getByRole("button",{name:"Open passage",exact:true}).first().click();
    const highlighted=dialog.locator("mark");
    await highlighted.waitFor();
    assert.ok((await highlighted.textContent()).includes(needle));
    await dialog.getByRole("button",{name:"Back to passages",exact:true}).click();
    await query.waitFor();
    assert.equal(await query.inputValue(),needle);
  }
  await query.fill("nonexistent exact phrase");
  await query.press("Enter");
  await dialog.getByText("No captured passages match this selection.",{exact:true}).waitFor();
  await dialog.locator(".ontology-topic-details summary").click();
  await dialog.getByRole("button",{name:"Source coverage",exact:true}).click();
  await dialog.getByLabel("Source order").selectOption("lowest_citation_share");
  await coverageRow.getByRole("button",{name:"Read saved document",exact:true}).click();
  await dialog.locator(".proof-context").first().waitFor();
  await dialog.getByRole("button",{name:"Back to source coverage"}).click();
  await dialog.getByText(/Ranked across this topic/).waitFor();
  assert.equal(await dialog.getByLabel("Source order").inputValue(),"lowest_citation_share");
  await dialog.getByRole("button",{name:"Open source ontology"}).click();
  await dialog.getByRole("button",{name:"Source graph",exact:true}).click();
  await dialog.getByLabel("Select a concept").selectOption("worker");
  await dialog.locator(".rdf-proof blockquote").getByText(passage.text,{exact:true}).waitFor();
  await dialog.getByRole("button",{name:"Open cited passage",exact:true}).click();
  await dialog.getByRole("heading",{name:"Cited concept passage",exact:true}).waitFor();
  await dialog.getByText(passage.locator,{exact:true}).waitFor();
  await dialog.locator("blockquote").getByText(passage.text,{exact:true}).waitFor();
  await dialog.getByRole("button",{name:"Back to graph",exact:true}).click();
  await dialog.getByRole("heading",{name:"Source ontology graph",exact:true}).waitFor();
  assert.equal(await dialog.getByLabel("Select a concept").inputValue(),"worker");
  await arrow.locator("text").click();
  await dialog.getByRole("button",{name:"Open cited passage",exact:true}).click();
  await dialog.getByRole("heading",{name:"Cited relationship passage",exact:true}).waitFor();
  await dialog.locator("blockquote").getByText(passage.text,{exact:true}).waitFor();
  await dialog.getByRole("button",{name:"Read in context",exact:true}).click();
  await dialog.locator(".proof-context").first().waitFor();
  await dialog.getByRole("button",{name:"Back to graph",exact:true}).click();
  await dialog.getByRole("heading",{name:"uses",exact:true}).waitFor();
  assert.equal(await canvas.locator(".rdf-node").count(),2);
  assert.equal(await dialog.locator(".rdf-omitted li").count(),1);
  await dialog.getByRole("button",{name:"Close",exact:true}).click();
  await app.getByRole("button",{name:/Topic ontology · Deployment vocabulary · r/}).click();
  await dialog.getByRole("button",{name:"Open source ontology"}).click();
  await dialog.getByRole("button",{name:"Relations (1)",exact:true}).click();
  await dialog.getByLabel("Graph focus").selectOption("worker");
  await dialog.locator(".ontology-branches").getByRole("button",{name:"Managed sandbox",exact:true}).click();
  assert.equal(await dialog.getByLabel("Graph focus").inputValue(),"sandbox");
  await dialog.locator(".ontology-edge").getByText("Cloud runner",{exact:true}).waitFor();
  await dialog.getByText("Cited passage",{exact:true}).click();
  await dialog.getByText(passage.text,{exact:true}).waitFor();
  await dialog.getByRole("button",{name:"Catalogued concepts"}).click();
  await dialog.locator("section").filter({hasText:"Managed sandbox"})
    .getByRole("button",{name:"Inspect pattern"}).click();
  await dialog.locator(".feature-state").filter({hasText:"Unknown"}).waitFor();
  await dialog.locator(".feature-state").filter({hasText:"Present"}).waitFor();
  await dialog.getByRole("button",{name:"Inspect evidence (1)"}).click();
  await dialog.getByText("Runner scope.",{exact:true}).waitFor();
  await dialog.getByRole("button",{name:"Source alignments",exact:true}).click();
  await dialog.getByText("Same definition and scope.",{exact:true}).waitFor();
  await dialog.getByRole("button",{name:"Show term in source graph",exact:true}).click();
  await dialog.getByRole("heading",{name:"Source ontology graph",exact:true}).waitFor();
  await dialog.getByRole("heading",{name:"Managed sandbox",exact:true}).waitFor();
  assert.equal(await dialog.getByLabel("Select a concept").inputValue(),"sandbox");
  await dialog.getByRole("button",{name:"Source observations",exact:true}).click();
  await dialog.getByRole("heading",{name:"Observations for Managed sandbox",exact:true}).waitFor();
  await dialog.getByText("Runner scope.",{exact:true}).waitFor();
  const topicDetails=dialog.locator("details.ontology-topic-details");
  assert.equal(await topicDetails.isVisible(),true);
  assert.equal(await topicDetails.getAttribute("open"),null);
  await dialog.getByLabel("Product",{exact:true}).selectOption("beta");
  await dialog.getByText("No recorded observation matches these filters.",{exact:true}).waitFor();
  await dialog.getByLabel("Product",{exact:true}).selectOption("alpha");
  await dialog.getByText("Runner scope.",{exact:true}).waitFor();
  await dialog.getByLabel("Documented state",{exact:true}).selectOption("absent");
  await dialog.getByText("No recorded observation matches these filters.",{exact:true}).waitFor();
  await dialog.getByLabel("Documented state",{exact:true}).selectOption("present");
  await dialog.getByText("Runner scope.",{exact:true}).waitFor();
  await dialog.getByRole("button",{name:"Back to source graph",exact:true}).click();
  await dialog.getByRole("heading",{name:"Managed sandbox",exact:true}).waitFor();
  assert.equal(await dialog.getByLabel("Select a concept").inputValue(),"sandbox");
  await dialog.getByRole("button",{name:"Source observations",exact:true}).click();
  await dialog.getByText("Runner scope.",{exact:true}).waitFor();
  assert.equal(await dialog.getByLabel("Product",{exact:true}).inputValue(),"alpha");
  assert.equal(await dialog.getByLabel("Documented state",{exact:true}).inputValue(),"present");
  await dialog.getByRole("button",{name:"Back to source graph",exact:true}).click();
  await dialog.getByLabel("Select a concept").selectOption("worker");
  await dialog.getByRole("button",{name:"Source observations",exact:true}).click();
  await dialog.getByText("No observation was recorded for this concept in this source.",{exact:true}).waitFor();
  assert.equal(await dialog.getByLabel("Product",{exact:true}).inputValue(),"");
  assert.equal(await dialog.getByLabel("Documented state",{exact:true}).inputValue(),"");
  await dialog.getByRole("button",{name:"Back to source graph",exact:true}).click();
  await dialog.getByRole("heading",{name:"Cloud runner",exact:true}).waitFor();
  await dialog.getByRole("button",{name:"Back to source alignments",exact:true}).click();
  await dialog.getByText("Same definition and scope.",{exact:true}).waitFor();
  await dialog.getByLabel("Alignment type").selectOption("broader");
  await dialog.getByText("No records in this view.",{exact:true}).waitFor();
  await dialog.getByRole("button",{name:"Subjects",exact:true}).click();
  await dialog.locator(".ontology-row").filter({hasText:"ALPHA"}).getByRole("button",{name:"Compare subject"}).click();
  await dialog.getByLabel("Evidence state").selectOption("present");
  await dialog.getByRole("button",{name:"View subject evidence (1)"}).click();
  await dialog.getByText("Runner scope.",{exact:true}).waitFor();
  await dialog.getByRole("button",{name:"Catalogued relationships",exact:true}).click();
  await dialog.getByRole("button",{name:"Supporting source edges (1)"}).click();
  await dialog.getByText("Cited passage",{exact:true}).click();
  await dialog.getByText(passage.text,{exact:true}).waitFor();
  await dialog.getByRole("button",{name:"Cloud runner guide"}).click();
  await dialog.locator(".ontology-edge").getByText("Cloud runner",{exact:true}).waitFor();
  await dialog.getByRole("button",{name:"Analyze topic in chat"}).click();
  await page.waitForFunction(()=>window.requestedOntology?.includes("topic deployments in domain ontology-lab"));
  await dialog.getByRole("button",{name:"Close",exact:true}).click();
  holdGraph=true;
  await app.getByRole("button",{name:"Ontology graph",exact:true}).click();
  await graphStarted.promise;
  const otherDomain = await client.callTool({name:"open_domain",arguments:{domain_id:support.domain.id}});
  await page.evaluate(r=>window.deliverCatalogResult(r),otherDomain);
  await dialog.waitFor({state:"hidden"});releaseGraph.resolve();
  await app.getByRole("button",{name:"Ontology graph",exact:true}).click();
  await dialog.getByRole("heading",{name:"Catalog ontology classes",exact:true}).waitFor();
  assert.equal(await canvas.locator("[data-concept=worker]").count(),0);
  await dialog.getByRole("button",{name:"Close",exact:true}).click();
  const glossaryDomain=await tool("open_domain",{domain_id:analysisOwner});
  const glossaryScope={domain_id:analysisOwner,expected_revision:glossaryDomain.domain.revision};
  const glossaryLabel="Cloud runner passage";
  const proposal=await tool("preview_semantic_changes",{...glossaryScope,changes:[{kind:"glossary",id:"runner-proof",
    title:glossaryLabel,description:"A documented runner.",source_id:source.source_id,locator:passage.locator,quote:passage.text}]});
  await tool("apply_semantic_changes",{...glossaryScope,proposal_id:proposal.proposal_id});
  const glossaryHome=await client.callTool({name:"open_domain",arguments:{domain_id:analysisOwner}});
  await page.evaluate(r=>window.deliverCatalogResult(r),glossaryHome);
  await app.locator("#tabs").getByRole("button",{name:"Glossary",exact:true}).click();
  await app.getByRole("button",{name:"Look up term",exact:true}).click();
  await dialog.getByRole("searchbox").fill(glossaryLabel);
  await dialog.getByRole("button",{name:"Look up",exact:true}).click();
  await dialog.getByRole("button",{name:"Open definition passage",exact:true}).click();
  await dialog.getByRole("heading",{name:"Definition source · "+glossaryLabel,exact:true}).waitFor();
  await dialog.locator("blockquote").getByText(passage.text,{exact:true}).waitFor();
  await dialog.getByRole("button",{name:"Read in context",exact:true}).click();
  await dialog.getByText(passage.locator,{exact:true}).waitFor();
  await dialog.getByRole("button",{name:"Back to glossary",exact:true}).click();
  await dialog.getByRole("heading",{name:glossaryLabel,exact:true}).waitFor();
  assert.equal(await dialog.getByRole("searchbox").inputValue(),glossaryLabel);
  await dialog.getByRole("button",{name:"Close",exact:true}).click();
  await inspector.getByRole("button", {name:"Review content",exact:true}).click();
  await dialog.getByLabel("Content", {exact:true}).selectOption("glossary");
  await dialog.getByRole("button", {name:"Inspect " + glossaryLabel,exact:true}).click();
  await dialog.getByRole("button", {name:/^Read source · /}).first().click();
  await dialog.getByRole("button", {name:"Back to entry",exact:true}).click();
  await dialog.getByLabel("Reviewer (optional)").fill("Editorial QA");
  await dialog.getByRole("button", {name:"Preview approval",exact:true}).click();
  await dialog.getByRole("heading", {name:"Approve content",exact:true}).waitFor();
  const beforeApproval = await tool("review_domain_content", {domain_id:analysisOwner, status:"pending", kind:"glossary"});
  assert.ok(beforeApproval.rows.some(row => row.label === glossaryLabel));
  await dialog.getByRole("button", {name:"Approve item",exact:true}).click();
  await dialog.getByRole("button", {name:"Inspect " + glossaryLabel,exact:true}).click();
  await dialog.getByText(/Approved at revision .*Editorial QA/).waitFor();
  await dialog.getByRole("button",{name:"Close",exact:true}).click();
  assert.deepEqual(await inspector.getByLabel("PDF contents").locator("option").allTextContents(),["Approved only","Pending changes only","Full domain including pending"]);
  for (const [approval, suffix] of [["approved", "-report.pdf"], ["pending_changes", "-report-pending-changes.pdf"], ["all","-report-including-pending.pdf"]]) {
    await inspector.getByLabel("PDF contents").selectOption(approval);
    await inspector.getByRole("button", {name:"Export PDF report",exact:true}).click();
    const save = dialog.getByRole("link", {name:new RegExp(suffix.replaceAll(".", "\\.") + "$")});
    await save.waitFor();
    assert.equal(preparedArchive.approval_filter, approval);
    assert.equal(preparedArchive.source,"workspace");
    await dialog.getByText("Editorial workspace · revision "+preparedArchive.revision+".",{exact:true}).waitFor();
    assert.ok(Buffer.from(preparedArchive.bytes, "base64").subarray(0,4).equals(Buffer.from("%PDF")));
    await dialog.getByRole("button",{name:"Close",exact:true}).click();
  }
  await app.locator("#tabs").getByRole("button",{name:"Glossary",exact:true}).click();
  await app.getByRole("button",{name:"Export full glossary evidence ZIP",exact:true}).click();
  await dialog.getByRole("link",{name:/-glossary\.zip$/}).waitFor();
  assert.equal(reportCalls.at(-1).approval_filter,undefined);
  assert.equal(preparedArchive.approval_filtered,false);
  assert.equal(preparedArchive.source,"workspace");
  await dialog.getByText("Editorial workspace · revision "+preparedArchive.revision+".",{exact:true}).waitFor();
  assert.equal(preparedArchive.content_scope,"evidence_archive");
  await dialog.getByRole("button",{name:"Close",exact:true}).click();
  const delta = {domain_id:"change-lab"};
  await tool("request_domain",{id:delta.domain_id,title:"Editorial changes", project,location:region});
  const context = {kind:"context", id:"venue", title:"Service venue", description:"Operates in a local terminal."};
  await tool("domain_action",{...delta,expected_revision:1,action:"add",payload:context});
  const baseline = await tool("preview_domain_approval",{...delta,expected_revision:2,baseline:true});
  await tool("apply_domain_approval",{...delta,expected_revision:2,proposal_id:baseline.proposal_id});
  await tool("domain_action",{...delta,expected_revision:3,action:"edit",payload:{...context,description:"Operates in a browser."}});
  const deliverChanges = async () => {
    const state = await client.callTool({name:"open_domain",arguments:delta});
    await page.evaluate(result => window.deliverCatalogResult(result),state);
  };
  await deliverChanges();
  await inspector.getByRole("button",{name:"Pending changes · 1 modified",exact:true}).click();
  await dialog.getByRole("button",{name:"Inspect Service venue",exact:true}).click();
  await dialog.locator("summary").filter({hasText:/^Description$/}).click();
  await dialog.getByText("Operates in a local terminal.",{exact:true}).waitFor();
  await dialog.getByText("Operates in a browser.",{exact:true}).last().waitFor();
  await dialog.getByRole("button",{name:"Cancel",exact:true}).click();
  await tool("domain_action",{...delta,expected_revision:4,action:"remove",payload:{kind:context.kind,id:context.id}});
  await deliverChanges();
  await inspector.getByRole("button",{name:"Pending changes · 1 deleted",exact:true}).click();
  await dialog.getByRole("button",{name:"Inspect Service venue",exact:true}).click();
  await dialog.getByRole("button",{name:"Preview approval",exact:true}).click();
  await dialog.getByText("Approve removal of this entry",{exact:true}).waitFor();
  await dialog.getByRole("button",{name:"Approve item",exact:true}).click();
  await dialog.getByText("No pending entries in this selection.",{exact:true}).waitFor();
  const remaining = await tool("review_domain_content",{...delta,expected_revision:6,status:"pending"});
  assert.deepEqual(remaining.change_counts,{added:0,modified:0,deleted:0});
  const unassignedDomain = await client.callTool({name:"open_domain", arguments:{domain_id:"soporte"}});
  await page.evaluate(r => window.deliverCatalogResult(r), unassignedDomain);
  await inspector.getByRole("button", {name:"Assign hosting project"}).click();
  await dialog.getByRole("combobox", {name:"Hosting project", exact:true}).selectOption({label:"Enter a project ID…"});
  await dialog.getByLabel("Project ID", {exact:true}).fill("kc-manual-project");
  await dialog.getByLabel("Hosting region", {exact:true}).fill("asia-northeast1");
  await dialog.getByRole("button", {name:"Assign", exact:true}).click();
  await inspector.getByText("Hosting project · kc-manual-project / asia-northeast1").waitFor();
  const hostedZone = await tool("open_domain", {domain_id:"zones"});
  assert.equal(hostedZone.domain.project, secondProject);
  assert.equal(hostedZone.domain.location, secondRegion);
  // Keyboard users return to the same reviewed row and can immediately continue on the next page.
  const reviewOwner="review-keyboard";
  await tool("request_domain",{id:reviewOwner,title:"Review navigation",project,location:region});
  for (let i=1;i<=9;i++) await tool("domain_action",{domain_id:reviewOwner,expected_revision:i,
    action:"add",payload:{kind:"context",id:"claim-"+i,title:"Policy "+i}});
  await app.getByRole("button",{name:"Refresh catalog",exact:true}).click();
  for (const [i,id] of ["key-alpha","key-beta"].entries())
    await tool("domain_action",{domain_id:reviewOwner,expected_revision:10+i,action:"add",
      payload:{kind:"context",id,title:"Café policy",description:"Selected context "+id}});
  await navigate({view:"domain",domain_id:reviewOwner});
  await inspector.getByRole("button",{name:"Review content",exact:true}).click();
  const reviewSearch=dialog.getByRole("searchbox",{name:"Search by title or identifier"});
  await dialog.getByLabel("Content",{exact:true}).selectOption("context");
  await dialog.getByLabel("Change",{exact:true}).selectOption("added");
  for (const value of ["ontology","relation","category","analysis","evaluation","operator"])
    assert.equal(await dialog.getByLabel("Content",{exact:true}).locator('option[value="'+value+'"]').count(),1);
  await reviewSearch.fill("🟦".repeat(161));
  await reviewSearch.press("Enter");
  assert.equal(await reviewSearch.evaluate(node=>node.validationMessage),"Use up to 160 characters.");
  await reviewSearch.fill("🟦".repeat(160));
  await reviewSearch.press("Enter");
  await dialog.getByText("No pending titles or identifiers match “"+"🟦".repeat(160)+"”.",{exact:true}).waitFor();
  await reviewSearch.fill("CAFE\u0301");
  await reviewSearch.press("Enter");
  await dialog.getByText("1–2 of 2 pending",{exact:true}).waitFor();
  await dialog.getByRole("button",{name:"Inspect Café policy · record/context/key-beta",exact:true}).press("Enter");
  await dialog.getByText("Selected context key-beta",{exact:true}).waitFor();
  await dialog.getByRole("button",{name:"Back to review",exact:true}).press("Enter");
  assert.equal(await reviewSearch.inputValue(),"CAFE\u0301");
  assert.equal(await dialog.getByLabel("Change",{exact:true}).inputValue(),"added");
  await frame.waitForFunction(()=>document.activeElement?.getAttribute("aria-label")?.includes("key-beta"));
  await reviewSearch.fill("record/context/key-alp"); await reviewSearch.press("Enter");
  await dialog.getByText("1–1 of 1 pending",{exact:true}).waitFor();
  await reviewSearch.fill("no such item"); await reviewSearch.press("Enter");
  await dialog.getByText("No pending titles or identifiers match “no such item”.",{exact:true}).waitFor();
  assert.equal(await dialog.getByRole("button",{name:/^Inspect /}).count(),0);
  await reviewSearch.fill(""); await reviewSearch.press("Enter");
  const nextEntries=dialog.getByRole("button",{name:"Next entries",exact:true});
  await nextEntries.press("Enter");
  const firstOnPage=dialog.getByRole("button",{name:/^Inspect /}).first();
  await frame.waitForFunction(()=>document.activeElement?.getAttribute("aria-label")?.startsWith("Inspect "));
  const focusedName=await firstOnPage.getAttribute("aria-label");
  await firstOnPage.press("Enter");
  await dialog.getByRole("button",{name:"Back to review",exact:true}).press("Enter");
  await frame.waitForFunction(expected=>document.activeElement?.getAttribute("aria-label")===expected,focusedName);
  for (const width of [320,390,1000]) {
    await page.setViewportSize({width,height:900});
    const bounds=await dialog.evaluate(node=>({width:node.clientWidth, content:node.scrollWidth,
      overflowing:[...node.querySelectorAll("*")].filter(el=>el.getBoundingClientRect().right>node.getBoundingClientRect().right)
        .map(el=>[el.tagName,el.className,el.getBoundingClientRect().width])}));
    assert.ok(bounds.content<=bounds.width+1,"Review layout at "+width+"px: "+JSON.stringify(bounds));
  }
  await dialog.getByRole("button",{name:"Close",exact:true}).click();
  // Reopen the selected topic from its saved revision after later local glossary and approval work.
  const currentAnalysis=(await tool("open_domain",{domain_id:analysisOwner})).domain;
  const currentArchiveArgs={domain_id:analysisOwner,topic_id:savedOntologies.get(true).structuredContent.topic_id,
    expected_revision:currentAnalysis.revision,include_documents:false,source:"workspace"};
  const currentArchive=await client.callTool({name:"export_domain_ontology",arguments:currentArchiveArgs});
  assert.ok(!currentArchive.isError);
  await page.evaluate(([a,r])=>window.deliverPortableResult(a,r),[currentArchiveArgs,currentArchive]);
  await dialog.getByRole("link",{name:"Save "+currentArchive.structuredContent.filename,exact:true}).waitFor();
  await dialog.getByRole("button",{name:"Close",exact:true}).click();
  const oldArchive = savedOntologies.get(true).structuredContent;
  ontologyPublication={origin:"verified_bigquery_table",domain_id:analysisOwner,revision:oldArchive.revision,
    project,location:region,dataset:"//bigquery.googleapis.com/projects/"+project+"/datasets/kc_ontology_lab_r"+oldArchive.revision+"_fixture",
    table:"editorial_content_v1",row_sha256:"a".repeat(64)};
  await navigate({view:"domain",domain_id:analysisOwner});
  await inspector.getByText("Local changes since the Google save",{exact:true}).waitFor();
  await openTopicForExport();
  const archiveOrigin=dialog.getByLabel("Ontology archive source");
  assert.equal(await archiveOrigin.inputValue(),"workspace");
  await archiveOrigin.selectOption("google");
  for (const fault of ["wrong-table","wrong-project","wrong-origin"]) {
    ontologyArchiveFault=fault;
    await dialog.getByRole("button",{name:"Export with full source documents",exact:true}).click();
    await dialog.getByText("The archive origin differs from the selected publication.",{exact:true}).waitFor();
    assert.equal(await dialog.getByRole("link",{name:/-with-documents\.zip$/}).count(),0);
  }
  ontologyArchiveFault=null;
  await dialog.getByRole("button",{name:"Export with full source documents",exact:true}).click();
  await dialog.getByText("Google Knowledge Catalog · domain revision "+oldArchive.revision+
    " · topic analysis revision "+oldArchive.analysis_revision+".",{exact:true}).waitFor();
  await dialog.getByText(ontologyPublication.dataset+"/tables/editorial_content_v1",{exact:true}).waitFor();
  assert.equal(ontologyExportCalls.at(-1).source,"google");
  await dialog.getByRole("button",{name:"Close",exact:true}).click();

  await navigate({view:"sources"});
  const sourceCard=app.locator("#rows .row").filter({hasText:source.source_id});
  await sourceCard.getByRole("button",{name:"Review topic passages",exact:true}).click();
  await dialog.getByLabel("Passage citations").waitFor();
  await dialog.getByRole("button",{name:"Close",exact:true}).click();
  // Titles can coincide across GCP projects. The chooser, table and scoped drilldown identify each owner.
  const twins=[["ops-east",project,region],["ops-west",secondProject,secondRegion]];
  for (const [id,project,location] of twins) {
    await tool("request_domain",{id,title:"Operations",project,location});
    await tool("domain_action",{domain_id:id,expected_revision:1,action:"add",payload:{kind:"glossary",id:"policy",title:id+" policy"}});
  }
  await app.getByRole("button",{name:"Refresh catalog",exact:true}).click();
  await navigate({view:"domain",domain_id:"ops-east"});
  const comparison=app.getByRole("complementary",{name:"Domain comparison"});
  const picker=comparison.getByLabel("Compare with");
  await picker.selectOption("ops-west");
  assert.equal(await picker.locator("option:checked").textContent(),"Operations · ops-west · "+secondProject+" / "+secondRegion);
  const identities=comparison.locator("dl");
  for (const [id,p,l] of twins) await identities.getByText(id+" · "+p+" / "+l,{exact:true}).waitFor();
  for (const width of [320,390,1000]) {
    await page.setViewportSize({width,height:900});
    assert.ok(await comparison.evaluate(n=>n.scrollWidth <= n.clientWidth+1));
  }
  const peerTerms=compare.getByRole("button",{name:"Operations · ops-west · "+secondProject+" / "+secondRegion+" · Glossary terms · 1"});
  await peerTerms.press("Enter");
  await app.locator("#rows").getByText("ops-west policy",{exact:true}).waitFor();
  assert.equal(await app.locator("#rows").getByText("ops-east policy",{exact:true}).count(),0);
  assert.equal(await app.locator("#scope").textContent(),"Operations / ops-west");
  await app.getByRole("button",{name:"Map",exact:true}).click();
  const node=app.getByRole("button",{name:"Open domain Operations · ops-east · "+project+" / "+region,exact:true});
  assert.equal(await node.locator(".sub").textContent(),"ops-east");
  await node.press("Enter");
  await page.waitForFunction(id=>window.currentDomain?.id===id,"ops-east");
  assert.equal((await page.evaluate(()=>window.currentDomain)).project,project);
  assert.deepEqual(errors, []);
  console.log(
    "PASS — Domain navigation, bound and unbound Google snapshot destinations, Colorset 1, report editions, evidence archives, document discovery, RDF graphs, scoped chat, pinned evidence, delayed domain switches, reviewed alignments, subject evidence and editorial approval.",
  );
} finally {
  await browser?.close();
  await client.close();
  assert.equal(dirname(home), scratchRoot);
  await rm(home, { recursive: true, force: true });
}
