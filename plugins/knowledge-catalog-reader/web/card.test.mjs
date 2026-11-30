import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { fileURLToPath } from "node:url";
import { after, before, test } from "node:test";
import { build } from "esbuild";
import { chromium } from "playwright";

const web = fileURLToPath(new URL(".", import.meta.url));
const domain = {id:"research", title:"Research", project:"catalog-east", location:"us-east1",
  reference:"kc-domain://catalog/research", revision:8};
const table = "catalog-east.research_r7.editorial_content_v1";
const resource = "//bigquery.googleapis.com/projects/catalog-east/datasets/research_r7/tables/editorial_content_v1";
const article = "https://example.org/research/sources";
const first = {
  state:"ready", domain, origin:"google_snapshot", revision:7, newer_local_revision:true,
  filters:{kind:"source", status:"pending"}, offset:0, total:2, limit:1, next_offset:1,
  targets:{bigquery:{table,resource,sql:"SELECT label FROM `"+table+"` WHERE domain_id = @domain_id",
    parameters:{domain_id:"research"}}, catalog:{entry_group:"projects/catalog-east/locations/us-east1/entryGroups/research-r7"}},
  records:[{content_key:"record/source/observations", label:"Field observations", approval_status:"pending",
    source_references:[{source_id:"observations", url:article, quote:"Source observations from the field.", locator:"Fieldwork, paragraph 2"}]}],
  next_page:{tool:"get_domain_consumption",arguments:{offset:1}},
};
const approved = {...first, total:0, records:[], next_offset:null, next_page:null,
  filters:{kind:"source",status:"approved"}};

let browser, html, hostJs;
before(async () => {
  const markup = await readFile(new URL("../server/card.html",import.meta.url),"utf8");
  const script = await readFile(new URL("../server/card.bundle.js",import.meta.url),"utf8");
  html = markup.replace("<!-- reader script -->", () => "<script>"+script.replaceAll("</script","<\\/script")+"</script>");
  const source = `
    import { AppBridge, PostMessageTransport } from "@modelcontextprotocol/ext-apps/app-bridge";
    window.mount = async (html, args, state, theme, canOpen, expanded) => {
      const frame = document.querySelector("iframe");
      const mode = expanded ? "fullscreen" : "inline";
      const bridge = new AppBridge(null, {name:"Reader QA", version:"1.0"}, {serverTools:{},updateModelContext:{text:{}},...(canOpen ? {openLinks:{}} : {})},
        {hostContext:{theme,displayMode:mode,availableDisplayModes:[mode]}});
      bridge.oncalltool = async params => window.callReader(params);
      bridge.onupdatemodelcontext = async params => { window.selectionContext = params.content[0]; return {}; };
      window.panelTools = () => bridge.listTools({});
      window.panelCall = (name,args) => bridge.callTool({name,arguments:args});
      bridge.onopenlink = async ({url}) => { await window.openExternal(url); window.lastOpenedUrl=url; return {}; };
      bridge.oninitialized = async () => {
        await bridge.sendToolInput({arguments:args});
        await bridge.sendToolResult({content:[],structuredContent:state});
      };
      window.input = args => bridge.sendToolInput({arguments:args});
      window.result = result => bridge.sendToolResult({content:[],structuredContent:result});
      window.update = async (args,result) => {
        await bridge.sendToolInput({arguments:args});
        await bridge.sendToolResult({content:[],structuredContent:result});
      };
      await bridge.connect(new PostMessageTransport(frame.contentWindow,frame.contentWindow));
      frame.srcdoc=html;
    };
  `;
  hostJs = (await build({stdin:{contents:source,resolveDir:web},bundle:true,write:false,format:"iife",logLevel:"silent"})).outputFiles[0].text;
  browser=await chromium.launch({headless:true});
});
after(async () => { await browser?.close(); });

async function mount(t, state, args, handler, {width=680,theme="light",open=true,touch=false,webBrowser,expanded=false}={}) {
  const page=await (webBrowser || browser).newPage({viewport:{width,height:840},hasTouch:touch});
  t.after(()=>page.close());
  const requests=[], urls=[];
  await page.exposeFunction("callReader",async params => {
    requests.push(params);
    try { return {content:[],structuredContent:await handler(params)}; }
    catch (err) { return {isError:true,content:[{type:"text",text:String(err.message)}]}; }
  });
  await page.exposeFunction("openExternal",url=>urls.push(url));
  await page.route("https://reader.test/",route=>route.fulfill({contentType:"text/html",body:
    '<!doctype html><style>*{box-sizing:border-box}body{margin:0}iframe{width:100%;height:820px;border:0}</style><iframe title="Reader" '+(webBrowser ? 'allow="tools" sandbox="allow-scripts allow-same-origin"' : 'sandbox="allow-scripts"')+'></iframe>'}));
  await page.goto("https://reader.test/");
  await page.addScriptTag({content:hostJs});
  await page.evaluate(p=>window.mount(...p),[html,args,state,theme,open,expanded]);
  const frame=page.frameLocator("iframe");
  await frame.locator("h1").waitFor();
  return {page,frame,requests,urls};
}

test("the card opens the original source and pins the next page, approval and revision", async t => {
  const {frame,requests,urls}=await mount(t,first,{reference:domain.reference},({arguments:a})=>{
    if (a.status==="approved") return approved;
    return {...first, offset:a.offset, records:[{...first.records[0],label:"Second source"}],next_page:null};
  });
  assert.equal(await frame.getByRole("heading",{level:1}).innerText(),"Research");
  assert.ok(await frame.getByText("Workspace revision 8 is newer.").isVisible());
  await frame.getByText("Field observations",{exact:true}).click();
  await frame.getByRole("button",{name:"Open example.org"}).click();
  await frame.getByRole("button",{name:"Open table in BigQuery"}).click();
  await frame.getByRole("button",{name:"Next",exact:true}).click();
  await frame.getByText("Second source",{exact:true}).waitFor();
  assert.equal(urls[0],article);
  assert.equal(new URL(urls[1]).searchParams.get("d"),"research_r7");
  assert.deepEqual(requests[0].arguments,{reference:domain.reference,project:domain.project,revision:7,
    origin:"google",status:"pending",kind:"source",limit:1,offset:1});
  await frame.getByLabel("Approval").selectOption("approved");
  await frame.getByText("No records match this filter at this revision.").waitFor();
  assert.equal(requests[1].arguments.offset,0);
  assert.equal(requests[1].arguments.status,"approved");
});

test("the first-run card opens offline and can retry the same directory after sign-in",async t=>{
  let attempts = 0;
  const {frame,requests} = await mount(t, {state:"reader_home",preferred_connection:"google"}, {}, ({name}) => {
    if (name === "list_reader_projects") return {source:"unavailable",projects:[],next_page_token:"",
      discovery_note:"Sign in with gcloud to discover projects."};
    if (++attempts === 1) throw Error("Run gcloud auth login to connect.");
    return {domains:[], total:0, offset:0, limit:30, next_offset:null};
  });
  await frame.getByRole("heading",{name:"Knowledge Catalog Reader"}).waitFor();
  await frame.getByText("Sign in with gcloud to discover projects.", {exact:false}).waitFor();
  assert.deepEqual(requests.map(r => r.name), ["list_reader_projects"]);
  await frame.getByLabel("Project ID or number").fill("catalog-east");
  await frame.getByLabel("Location",{exact:true}).fill("us-east1");
  const browse = frame.getByRole("button",{name:"Browse domains"});
  await browse.click();
  await frame.getByRole("status").getByText("Run gcloud auth login to connect.").waitFor();
  assert.equal(await frame.getByLabel("Project ID or number").inputValue(),"catalog-east");
  await browse.press("Enter");
  await frame.getByRole("heading",{name:"Catalog domains"}).waitFor();
  assert.deepEqual(requests.filter(r => r.name==="find_catalog_domains").map(r => [r.name,r.arguments]), Array(2).fill(
    ["find_catalog_domains",{project:"catalog-east",location:"us-east1",connection:"google"}]));
  await frame.getByRole("button",{name:"Change project or location"}).click();
  assert.equal(await frame.getByLabel("Location",{exact:true}).inputValue(),"us-east1");
  await frame.getByLabel("Connection",{exact:true}).selectOption("configured");
  await frame.getByRole("button",{name:"Browse domains"}).click();
  await frame.getByRole("heading",{name:"Catalog domains"}).waitFor();
  assert.deepEqual(requests.filter(r => r.name==="find_catalog_domains")[2].arguments,{project:"catalog-east",location:"us-east1"});
});

test("opening the project picker discovers visible projects, pages them and browses only the selection", async t => {
  const home = {state:"reader_home",preferred_connection:"google"};
  const east = {project_id:"catalog-east",display_name:"Research"};
  const west = {project_id:"catalog-west",display_name:"Research"};
  const directory = {domains:[],total:0,offset:0,limit:30,next_offset:null};
  const {frame,requests} = await mount(t, home, {}, ({name, arguments:args}) => {
    if (name === "find_catalog_domains") return directory;
    assert.equal(name, "list_reader_projects");
    assert.equal(args.connection, "google");
    return {source:"google",projects:args.page_token ? [east,west] : [east],
      next_page_token:args.page_token ? "" : "next-visible",discovery_note:null};
  });
  const picker = frame.getByLabel("Available projects");
  await picker.getByRole("option",{name:"Research · catalog-east"}).waitFor({state:"attached"});
  assert.equal(await frame.getByLabel("Project ID or number").inputValue(),"");
  assert.deepEqual(requests.map(r => r.arguments),[{connection:"google"}]);
  await frame.getByRole("button",{name:"More projects"}).click();
  await picker.getByRole("option",{name:"Research · catalog-west"}).waitFor({state:"attached"});
  assert.equal(await picker.locator("option").count(),3);
  await picker.selectOption("catalog-west");
  assert.equal(await frame.getByLabel("Project ID or number").inputValue(),"catalog-west");
  await picker.selectOption("");
  assert.equal(await frame.getByLabel("Project ID or number").inputValue(),"");
  await picker.selectOption("catalog-west");
  await frame.getByRole("button",{name:"Browse domains"}).click();
  await frame.getByRole("heading",{name:"Catalog domains"}).waitFor();
  assert.deepEqual(requests.map(r => [r.name,r.arguments]), [
    ["list_reader_projects",{connection:"google"}],
    ["list_reader_projects",{connection:"google",page_token:"next-visible"}],
    ["find_catalog_domains",{connection:"google",project:"catalog-west"}],
  ]);
});

test("an old connection cannot replace project choices, scope or manual input on refresh",async t=>{
  let finishGoogle;
  const pendingGoogle = new Promise(resolve => {finishGoogle=resolve;});
  let configuredCalls = 0;
  const pageOf = project_id => ({source:"configured",projects:[{project_id,display_name:project_id}],
    next_page_token:"",discovery_note:"Configured for this connection."});
  const {frame,requests} = await mount(t, {state:"reader_home",preferred_connection:"google"}, {},
    async ({name,arguments:a}) => {
      assert.equal(name,"list_reader_projects");
      if (a.connection==="google") return pendingGoogle;
      if (++configuredCalls===1) throw Error("Connection temporarily unavailable.");
      return pageOf("hosted-project");
    });
  await frame.getByText("Finding available projects…",{exact:true}).waitFor();
  const project = frame.getByLabel("Project ID or number");
  await project.fill("manual-project");
  await frame.getByLabel("Connection",{exact:true}).selectOption("configured");
  await frame.getByText("Connection temporarily unavailable.",{exact:false}).waitFor();
  await frame.getByRole("button",{name:"Refresh projects"}).click();
  await frame.getByText("Configured for this connection.",{exact:false}).waitFor();
  await frame.locator("body").evaluate(body => {
    window.addEventListener("message", function reply(event) {
      if (!JSON.stringify(event.data)?.includes("previous-project")) return;
      window.removeEventListener("message",reply);
      body.dataset.lateReply = "delivered";
    });
  });
  finishGoogle(pageOf("previous-project"));
  await frame.locator("body[data-late-reply=delivered]").waitFor();
  assert.equal(await project.inputValue(),"manual-project");
  await frame.getByLabel("Available projects").selectOption("hosted-project");
  assert.equal(await frame.getByRole("option",{name:"previous-project"}).count(),0);
  await project.fill("manual-project");
  await frame.getByRole("button",{name:"Refresh projects"}).click();
  await frame.getByText("Configured for this connection.",{exact:false}).waitFor();
  assert.equal(await project.inputValue(),"manual-project");
  assert.equal(await frame.getByLabel("Available projects").inputValue(),"");
  assert.deepEqual(requests.map(r=>r.arguments.connection),["google","configured","configured","configured"]);
});

test("a reference with two matches keeps its requested filters and selected project",async t=>{
  const other={...domain,id:"research-west", reference:"kc-domain://catalog/research-west",project:"catalog-west"};
  const {frame,requests}=await mount(t,{state:"ambiguous",choices:[domain,other],total:2},
    {reference:"Research",kind:"context",status:"approved",origin:"google",revision:7},
    async()=>({...approved,domain:other,filters:{kind:"context",status:"approved"}}));
  await frame.getByRole("listitem").filter({hasText:"catalog-west"}).getByRole("button").click();
  await frame.getByText("No records match this filter at this revision.").waitFor();
  assert.deepEqual(requests[0].arguments,{reference:other.reference,project:"catalog-west",origin:"google",status:"approved",kind:"context",revision:7});
  await frame.getByRole("button",{name:"Back to domains"}).click();
  assert.ok(await frame.getByRole("button",{name:/catalog-west/}).evaluate(node=>node===document.activeElement));
  await frame.getByRole("button",{name:/catalog-east/}).click();
  await frame.getByRole("status").getByText("The response does not match",{exact:false}).waitFor();
  assert.ok(await frame.getByRole("heading",{name:"Choose a domain"}).isVisible());
});

test("switching away from a published domain clears its revision, records and old filters",async t=>{
  const selected = hosted("us-east1");
  const {frame,requests,page}=await mount(t,{...first,domain:selected},{reference:selected.reference,revision:7},
    () => ({domains:[],total:0,limit:30,offset:0,next_offset:null}));
  await frame.getByRole("button",{name:"Change project or location"}).click();
  assert.equal(await frame.getByLabel("Project ID or number").inputValue(), selected.project);
  assert.equal(await frame.getByLabel("Location",{exact:true}).inputValue(), "us-east1");
  assert.equal(await frame.getByText("Field observations",{exact:true}).count(),0);
  await frame.getByLabel("Project ID or number").fill("catalog-west");
  await frame.getByLabel("Location",{exact:true}).fill("us-west1");
  await frame.getByRole("button",{name:"Browse domains"}).click();
  await frame.getByRole("heading",{name:"Catalog domains"}).waitFor();
  assert.deepEqual(requests.find(r=>r.name==="find_catalog_domains").arguments,
    {connection:"google",project:"catalog-west",location:"us-west1"});
  await page.evaluate(() => window.update({project:"third-project"}, {
    state:"reader_home",preferred_connection:"google",scope:{project:"third-project"}}));
  await frame.getByRole("heading",{name:"Knowledge Catalog Reader"}).waitFor();
  assert.equal(await frame.getByLabel("Project ID or number").inputValue(),"third-project");
  assert.equal(await frame.getByLabel("Location",{exact:true}).inputValue(),"");
});

test("a disappearing publication clears previous content and reopens only the selected Google location",async t=>{
  const selected={...hosted("us-east1"),revision:7,selected_publication:{revision:7,fingerprint:"c".repeat(64)}};
  const initial={...first,domain:selected};
  const inventory={backend:"gcloud",domains:[],total:0,limit:30,offset:0,next_offset:null};
  const {frame,requests,page}=await mount(t,initial,{reference:selected.reference},({name})=>name==="find_catalog_domains"
    ? inventory : {state:"publication_unavailable",reason:"not_visible",backend:"gcloud",complete:true,diagnostics:[]});
  await frame.getByRole("button",{name:"Next",exact:true}).click();
  const title=frame.getByRole("heading",{name:"Selected publication unavailable"});
  await title.waitFor();
  assert.ok(await title.evaluate(n=>n===document.activeElement));
  assert.ok(await frame.getByText("research · catalog-east · us-east1 · Revision 7").isVisible());
  assert.equal(await frame.getByText("Field observations").count(),0);
  assert.equal(await frame.getByRole("button",{name:"Back to domains"}).count(),0);
  await frame.getByRole("button",{name:"Find available domains here"}).click();
  await frame.getByRole("heading",{name:"Catalog domains"}).waitFor();
  assert.equal(requests[1].name,"find_catalog_domains");
  assert.deepEqual(requests[1].arguments,{project:"catalog-east",location:"us-east1"});
  await page.evaluate(args=>window.update(args,{state:"publication_unavailable",reason:"discovery_incomplete",
    backend:"gcloud",complete:false,diagnostics:[{operation:"entryGroups.list",status:403,reason:"PERMISSION_DENIED"}]}),
    {...requests[0].arguments});
  await title.waitFor();
  assert.ok(await frame.getByText("Google could not verify this publication because discovery was incomplete.").isVisible());
  assert.ok(await frame.getByText(/entryGroups.list.*HTTP 403/).isVisible());
});

test("a narrow dark host can read addresses, SQL and errors without open-link support",async t=>{
  const {frame}=await mount(t,first,{},()=>{throw Error("Workspace revision changed. Open the domain again.");},
    {theme:"dark",width:320,open:false});
  await frame.getByText("Query and parameters",{exact:true}).click();
  assert.equal(await frame.locator("pre").first().innerText(),first.targets.bigquery.sql);
  assert.equal(await frame.getByRole("button",{name:"Open table in BigQuery"}).count(),0);
  assert.ok(await frame.getByText("https://console.cloud.google.com/",{exact:false}).isVisible());
  assert.equal(await frame.locator("html").evaluate(node=>node.scrollWidth<=innerWidth),true);
  await frame.getByLabel("Approval").selectOption("approved");
  await frame.getByRole("status").getByText("Workspace revision changed.",{exact:false}).waitFor();
  assert.equal(await frame.getByLabel("Approval").inputValue(),"pending");
  assert.ok(await frame.getByRole("button",{name:"Next",exact:true}).isEnabled());
});

test("a newly selected host domain supersedes an unfinished page request",async t=>{
  let resolvePage, awaitingRequest;
  const called=new Promise(r=>{awaitingRequest=r;});
  const slow=new Promise(r=>{resolvePage=r;});
  const {page,frame}=await mount(t,first,{reference:domain.reference},()=>{awaitingRequest();return slow;});
  await frame.getByRole("button",{name:"Next"}).click();
  await called;
  const secondDomain={...domain,id:"field-ops",title:"Field operations",reference:"kc-domain://catalog/field-ops"};
  await page.evaluate(ref=>window.input({reference:ref}),secondDomain.reference);
  await frame.getByText("Reading the selected domain…",{exact:true}).waitFor();
  resolvePage({...first,offset:1});
  await page.evaluate(body=>window.result(body),{...approved,domain:secondDomain});
  await frame.getByRole("heading",{name:"Field operations"}).waitFor();
  assert.equal(await frame.getByRole("heading",{name:"Research",exact:true}).count(),0);
});

test("the referenced passage stays bound to the selected row and approval version",async t=>{
  const row={...first.records[0],read_citation:{tool:"read_catalog_citation"},source_reference_count:1};
  const {frame,requests}=await mount(t,{...first,records:[row]}, {}, async ({name,arguments:a})=>{
    assert.equal(name,"read_catalog_citation");
    return {state:"ready",domain,origin:"google_snapshot",revision:7,content_key:row.content_key,
      approval_status:"pending",citation_index:a.citation_index,citation:row.source_references[0],
      document_passage:{state:"verified",quote_offset:48051,excerpt:"Evidence in the pinned document."}};
  });
  await frame.getByText("Field observations",{exact:true}).click();
  await frame.getByRole("button",{name:"Read cited passage"}).click();
  await frame.getByText("Evidence in the pinned document.").waitFor();
  assert.deepEqual(requests[0].arguments,{reference:domain.reference,project:domain.project,
    content_key:row.content_key,revision:7,origin:"google",status:"pending",citation_index:0});
});

function hosted(location, native = false, project = domain.project) {
  return {...domain, project, location, ...(native && {state:"native_domain", revision:null}),
    reference:`kc-domain://projects/${project}/locations/${location}/${native ? "dataDomains" : "domains"}/research`};
}

function nativeResult(domain, complete = true) {
  const binding = `projects/${domain.project}/locations/${domain.location}/dataDomains/${domain.id}`;
  return {state:"native_domain", backend:"gcloud", domain, binding, uid:"native-identity",
    editorial_status:complete ? "unpublished" : "unknown", bindings_complete:complete,
    bindings:[{uid:"binding-identity", name:binding + "/bindings/engineering",
      resource:"//bigquery.googleapis.com/projects/catalog-west/datasets/engineering"}]};
}

test("shared IDs resolve by region and resource type and restore focus to the exact selection", async t => {
  const east = hosted("us-east1"), west = hosted("us-west1"), native = hosted("us-west1", true);
  const {frame,requests}=await mount(t,{state:"ambiguous",choices:[east, west, native],total:3},
    {reference:"@research",project:"catalog-east"}, ({arguments:a}) => a.reference === native.reference
      ? nativeResult(native, false) : {...approved,domain:west});
  const choice = frame.getByRole("button",{name:/us-west1 · Native data domain/});
  await choice.click();
  await frame.getByRole("heading",{name:"Resource bindings"}).waitFor();
  assert.ok(await frame.getByText("The binding list is incomplete.").isVisible());
  assert.ok(await frame.getByText(/could not confirm whether/).isVisible());
  assert.ok(await frame.getByText("//bigquery.googleapis.com/projects/catalog-west/datasets/engineering",{exact:true}).isVisible());
  assert.equal(await frame.getByLabel("Approval").count(),0);
  assert.equal(requests[0].arguments.reference,native.reference);
  await frame.getByRole("button",{name:"Back to domains"}).click();
  assert.ok(await choice.evaluate(node=>node===document.activeElement));
  const publication = frame.getByRole("button",{name:/us-west1 · Editorial publication/});
  await publication.click();
  await frame.getByLabel("Approval").waitFor();
  await frame.getByRole("button",{name:"Back to domains"}).click();
  assert.ok(await publication.evaluate(node=>node===document.activeElement));
});

test("a native domain opens the verified editorial dataset and returns to its own binding", async t => {
  const selected = hosted("us-east1", true), editorial = hosted("us-east1");
  const data = nativeResult(selected);
  const dataset = "kc_research_r7_123456789abc";
  const target = "//bigquery.googleapis.com/projects/catalog-east/datasets/" + dataset;
  const row = {id:"research",project:selected.project,location:selected.location,revision:7,dataset};
  data.editorial_status = "published";
  data.publications = [row];
  data.bindings.push({name:data.binding + "/bindings/dataset-123456789abc123456789abc",uid:"assignment",resource:target});
  let resource = target + "/tables/editorial_content_v1";
  const {frame,requests,page} = await mount(t,data,{reference:selected.reference},()=>({...approved,domain:editorial,
    targets:{...approved.targets,bigquery:{...approved.targets.bigquery,resource}}}));
  const open = frame.getByRole("button",{name:"Open research · Revision 7"});
  await open.click();
  await frame.getByLabel("Approval").waitFor();
  assert.deepEqual(requests[0].arguments,{reference:editorial.reference,project:"catalog-east",revision:7,origin:"google"});
  await frame.getByRole("button",{name:"Back to native domain"}).click();
  assert.ok(await open.evaluate(node=>node===document.activeElement));
  resource = resource.replace("123456789abc", "abcdef012345");
  await open.click();
  await frame.getByRole("status").getByText(/no longer points to the selected dataset/).waitFor();
  assert.ok(await open.isVisible());
  await page.evaluate(([args,result])=>window.update(args,result), [{reference:selected.reference},
    {...data,publications:[{...row,project:"sibling-project"}]}]);
  await frame.getByRole("status").getByText(/does not match/).waitFor();
  assert.equal(await open.count(),0);
});

test("a native binding whose dataset is inaccessible reports the incomplete inventory", async t => {
  const selected = hosted("us-east1",true);
  const data = {...nativeResult(selected),editorial_status:"unknown",publications_complete:false,
    diagnostics:[{operation:"datasets.get",reason:"PERMISSION_DENIED",status:403,project:selected.project,location:selected.location}]};
  const {frame} = await mount(t,data,{reference:selected.reference},()=>approved);
  assert.ok(await frame.getByText("The editorial publication inventory is incomplete.").isVisible());
  assert.ok(await frame.getByText(/datasets.get · HTTP 403/).isVisible());
  assert.equal(await frame.getByRole("button",{name:/Open research/}).count(),0);
});

test("a readable publication keeps directory coverage visible alongside the selected domain",async t=>{
  const {frame}=await mount(t,{...approved,complete:false,diagnostics:[
    {operation:"dataDomains.list",status:403,project:"catalog-west",location:"us-west1",reason:"PERMISSION_DENIED"}]},
    {reference:"@research"},()=>approved);
  assert.ok(await frame.getByRole("heading",{name:"Research",exact:true}).isVisible());
  assert.ok(await frame.getByText(/catalog-west · us-west1 · dataDomains.list · HTTP 403/).isVisible());
});

test("incoming host results and clicks reject another home, resource kind or binding", async t => {
  const selected = hosted("us-east1"), elsewhere = hosted("us-west1"), otherProject = hosted("us-east1",false,"catalog-west");
  const {frame,page}=await mount(t,{...approved,domain:elsewhere},{reference:selected.reference},()=>approved);
  await frame.getByRole("heading",{name:"Catalog read unavailable"}).waitFor();
  for (const other of [otherProject, {...selected, reference:elsewhere.reference}, hosted("us-east1",true)]) {
    await page.evaluate(([args,state])=>window.update(args,state),[{reference:selected.reference},
      other.state === "native_domain" ? nativeResult(other) : {...approved,domain:other}]);
    await frame.getByRole("status").getByText(/does not match/).waitFor();
    assert.equal(await frame.getByLabel("Approval").count(),0);
  }
  const native = nativeResult(hosted("us-east1",true));
  await page.evaluate(([args,state])=>window.update(args,state),[{reference:native.domain.reference},
    {...native,bindings:[{...native.bindings[0],name:"projects/catalog-west/locations/us-east1/dataDomains/research/bindings/x"}]}]);
  await frame.getByRole("status").getByText(/does not match/).waitFor();
  assert.equal(await frame.getByRole("heading",{name:"Resource bindings"}).count(),0);
  // A numeric scope can resolve to the canonical project ID in the directory.
  const number = "123456789";
  await page.evaluate(([args,state])=>window.update(args,state),[{reference:selected.reference.replace("catalog-east", number),project:number},
    {...approved,domain:{...selected,project_number:number}}]);
  await frame.getByLabel("Approval").waitFor();
});

test("a zero-result partial discovery shows the failed operation and regional coverage",async t=>{
  const scope = {project:"catalog-east",location:"us-east1"};
  const {frame}=await mount(t,{state:"discovery_incomplete",choices:[],total:0,complete:false,
    diagnostics:[{...scope,operation:"dataDomains.list",status:403,reason:"PERMISSION_DENIED"}],
    native_coverage:[{...scope,directory_complete:false}]}, {reference:"Research",...scope},()=>approved);
  await frame.getByRole("heading",{name:"Partial discovery"}).waitFor();
  assert.ok(await frame.getByRole("heading",{name:"Domain lookup incomplete"}).isVisible());
  assert.ok(await frame.getByText("No matching domain in the results received.").isVisible());
  assert.ok(await frame.getByText(/catalog-east · us-east1 · dataDomains.list · HTTP 403 · PERMISSION_DENIED/).isVisible());
  assert.ok(await frame.getByText("Check read access for this operation in the indicated scope.").isVisible());
  await frame.getByText("Native domain discovery by region").click();
  assert.ok(await frame.getByText("catalog-east · us-east1 · Incomplete").isVisible());
});

test("directory paging keeps the requested region and rejects mismatched rows",async t=>{
  const east=hosted("us-east1");
  const {frame,requests}=await mount(t,{domains:[east],total:2,offset:0,limit:1,next_offset:1,complete:true},
    {location:"us-east1",project:domain.project},()=>({domains:[hosted("us-west1")],total:2,offset:1,limit:1,next_offset:null}));
  await frame.getByRole("button",{name:"Next"}).click();
  await frame.getByRole("status").getByText(/does not match/).waitFor();
  assert.equal(requests[0].arguments.location,"us-east1");
  assert.equal(await frame.getByRole("button",{name:/us-west1/}).count(),0);
});

test("the citation validates the complete home and names the actual document store",async t=>{
  const selected=hosted("us-east1"), row={...first.records[0],read_citation:{tool:"read_catalog_citation"},source_reference_count:1};
  const versions = [hosted("us-west1"), hosted("us-east1",false,"catalog-west"), selected, selected];
  let count=0;
  const {frame,requests}=await mount(t,{...first,domain:selected,records:[row]}, {reference:selected.reference}, () => {
    const i=count++;
    return {state:"ready",domain:versions[i],origin:"google_snapshot",revision:7,content_key:row.content_key,
      approval_status:"pending",citation_index:0,citation:{...row.source_references[0], quote:"Published quotation"},
      document_passage:{state:"pinned_version_missing",origin:i === 3 ? "editorial_workspace" : "google_snapshot"}};
  });
  await frame.getByText("Field observations",{exact:true}).click();
  for (let i=0; i<2; i++) {
    await frame.getByRole("button",{name:"Read cited passage"}).click();
    await frame.getByText("The returned citation does not match this record version.").waitFor();
    assert.equal(await frame.getByText("Published quotation",{exact:true}).count(),0);
  }
  for (const source of ["the Google snapshot","the editorial workspace"]) {
    await frame.getByRole("button",{name:"Read cited passage"}).click();
    await frame.getByText(`The cited document version is unavailable in ${source}.`).waitFor();
  }
  assert.ok(requests.every(request=>request.arguments.reference===selected.reference));
});

const digest = "ace0".repeat(16);
const home = hosted("us-east1");
const printed = "🟣".repeat(3999) + "A document\n\nField observations.";
const entry = {...first.records[0], category:"source", source_reference_count:2,
  read_record:{tool:"read_catalog_record"},source_references:[
    {source_id:"observations",reference:article},
    {source_id:"observations",source_title:"Field notebook",sha256:digest}]};

function documentPage(a, selected=home) {
  const characters = [...printed], stop = Math.min(a.offset+a.limit,characters.length);
  const next = stop < characters.length ? stop : null;
  return {state:"ready",domain:selected,origin:"google_snapshot",revision:7,approval_status:"pending",content_key:entry.content_key,
    citation_index:a.citation_index,document:{source_id:"observations",title:"Field notebook",sha256:digest,
      text_length:characters.length,document_id:"pinned-notebook",origin:"google_snapshot",revision:7},
    text:characters.slice(a.offset,stop).join(""),limit:a.limit,offset:a.offset,next_offset:next,
    next_page:next == null ? null : {server:"knowledge-catalog-reader",tool:"read_catalog_document",arguments:{...a,offset:next}}};
}

test("read the captured source inside the card, follow a Unicode page and return without losing the selection", async t=>{
  const {frame,requests,urls} = await mount(t,{...first,domain:home,records:[entry]}, {reference:home.reference}, ({name,arguments:a})=>{
    assert.equal(name,"read_catalog_document"); return documentPage(a);
  },{width:375});
  await frame.getByText(entry.label,{exact:true}).click();
  assert.equal(await frame.getByRole("button",{name:"Read captured document"}).count(),1);
  await frame.getByRole("button",{name:"Read captured document"}).click();
  const articleRegion=frame.locator("article").filter({has:frame.getByRole("heading",{name:"Field notebook"})});
  await articleRegion.getByText("Characters 1–4,000 of " + [...printed].length.toLocaleString("en-US"),{exact:true}).waitFor();
  assert.ok(await articleRegion.getByRole("heading").evaluate(node=>node===document.activeElement));
  assert.ok(await articleRegion.getByText("Google snapshot · Revision 7 · Pending record").isVisible());
  await articleRegion.getByRole("button",{name:"Next"}).click();
  await articleRegion.getByText("document Field observations.",{exact:true}).waitFor();
  await articleRegion.getByRole("button",{name:"Previous"}).click();
  await articleRegion.getByRole("button",{name:"Next"}).waitFor();
  await frame.getByRole("button",{name:"Close document"}).click();
  assert.ok(await frame.getByRole("button",{name:"Read captured document"}).evaluate(node=>node===document.activeElement));
  assert.equal(await frame.getByLabel("Approval").inputValue(),"pending");
  assert.equal(await frame.locator("html").evaluate(node=>node.scrollWidth<=innerWidth),true);
  assert.deepEqual(requests.map(r=>r.arguments),[0,4000,0].map(offset=>({
    reference:home.reference,project:home.project,revision:7,origin:"google",status:"pending",
    content_key:entry.content_key,citation_index:1,offset,limit:4000})));
  assert.deepEqual(urls,[]);
});

test("invalid document home, version, source, digest, range and continuation never paint returned text", async t=>{
  const changes = [
    x=>{x.domain=hosted("us-west1");}, x=>{x.domain=hosted("us-east1",false,"project-west");},
    x=>{x.citation_index=0;}, x=>{x.approval_status="approved";}, x=>{x.revision++;},
    x=>{x.document.sha256="b".repeat(64);}, x=>{x.document.source_id="other";},
    x=>{x.document.origin="editorial_workspace";}, x=>{x.document.revision++;}, x=>{x.offset=2;},
    x=>{x.next_page.arguments.citation_index=0;},x=>{x.next_page.tool="write_document";}
  ];
  const {frame}=await mount(t,{...first,domain:home,records:[entry]},{reference:home.reference},({arguments:a})=>{
    const response = documentPage(a);
    const change = changes.shift();
    change(response);
    return response;
  });
  await frame.getByText(entry.label,{exact:true}).click();
  while (changes.length) {
    await frame.getByRole("button",{name:"Read captured document"}).click();
    await frame.getByRole("status").getByText(/does not match/).waitFor();
    assert.equal(await frame.getByRole("heading",{name:"Field notebook"}).count(),0);
  }
});

test("a pending document read cannot replace a newer selection, even when the reader reopens the same source", async t=>{
  let release, started;
  const slow=new Promise(r=>{release=r;}), sent=new Promise(r=>{started=r;});
  let calls=0;
  const {frame,page}=await mount(t,{...first,domain:home,records:[entry]},{reference:home.reference}, async ({arguments:a})=>{
    const result=documentPage(a);
    if (++calls===1) { started(); await slow; result.document.title="Obsolete title"; }
    return result;
  });
  await frame.getByText(entry.label,{exact:true}).click();
  await frame.getByRole("button",{name:"Read captured document"}).click();
  await sent;
  const west=hosted("us-west1");
  await page.evaluate(([args,result])=>window.update(args,result),[{reference:west.reference},{...approved,domain:west}]);
  await frame.getByText("No records match this filter at this revision.").waitFor();
  await page.evaluate(([args,result])=>window.update(args,result),[{reference:home.reference},{...first,domain:home,records:[entry]}]);
  await frame.getByText(entry.label,{exact:true}).click();
  await frame.getByRole("button",{name:"Read captured document"}).click();
  await frame.getByRole("heading",{name:"Field notebook"}).waitFor();
  release();
  await frame.getByRole("navigation",{name:"Document pages in characters"}).getByRole("button",{name:"Next"}).click();
  await frame.getByRole("button",{name:"Previous",exact:true}).waitFor();
  assert.equal(await frame.getByText("Obsolete title",{exact:true}).count(),0);
});

test("the record reader uses the definition flag of the selected version instead of guessing from its category",async t=>{
  const term={...entry,content_key:"record/taxonomy/field",label:"Field note",category:"taxonomy",is_definition:false,is_context:true};
  const category={...first,domain:home,filters:{kind:"taxonomy",status:"pending"},records:[term]};
  const {frame,page}=await mount(t,category,{reference:home.reference},()=>({
    state:"ready",domain:home,revision:7,origin:"google_snapshot",approval_status:"pending",content_key:term.content_key,
    label:term.label,category:"taxonomy",description:"Wrong version flags",is_definition:true,is_context:false
  }));
  await frame.getByText(term.label,{exact:true}).click();
  await frame.getByRole("button",{name:"Read record",exact:true}).click();
  await frame.getByRole("status").getByText("The response does not match the selected record.").waitFor();
  assert.equal(await frame.getByText("Wrong version flags").count(),0);
  assert.equal(await frame.getByRole("button",{name:"Read definition"}).count(),0);
  const legacy={...term};delete legacy.is_definition;delete legacy.is_context;
  await page.evaluate(([args,data])=>window.update(args,data),[{reference:home.reference},{...category,records:[legacy]}]);
  await frame.getByText(term.label,{exact:true}).click();
  await frame.getByRole("button",{name:"Read record",exact:true}).waitFor();
});

test("read a Google definition in its row with the approval and project that produced it", async t=>{
  const definition = {...entry,content_key:"topic/research/concept/observation",label:"Observation",category:"concept",is_definition:true};
  let calls=0;
  const {frame,requests}=await mount(t,{...first,domain:home,records:[definition]},{reference:home.reference},({name,arguments:a})=>{
    assert.equal(name,"read_catalog_record");
    return {state:"ready",domain:home,revision:7,origin:"google_snapshot",approval_status:"pending",content_key:a.content_key,
      label:definition.label,category:calls++===0 ? "wrong" : "concept",is_definition:true,description:"An event recorded at its source.",
      value:{scope:"Field research"}};
  });
  await frame.getByText(definition.label,{exact:true}).click();
  await frame.getByRole("button",{name:"Read definition"}).click();
  await frame.getByRole("status").getByText("The response does not match the selected record.").waitFor();
  assert.equal(await frame.getByText("An event recorded at its source.").count(),0);
  await frame.getByRole("button",{name:"Read definition"}).click();
  await frame.getByText("An event recorded at its source.").waitFor();
  await frame.getByText("Catalog value",{exact:true}).click();
  assert.ok(await frame.getByText(/"scope": "Field research"/).isVisible());
  assert.deepEqual(requests[1].arguments,{reference:home.reference,project:home.project,revision:7,
    origin:"google",status:"pending",content_key:definition.content_key});
});

test("changing the citation number supersedes its pending read and opens the chosen capture",async t=>{
  const row={...entry,source_reference_count:17,next_reference_offset:2,read_citation:{tool:"read_catalog_citation"}};
  let resolveFirst, markSent;
  const pending=new Promise(r=>{resolveFirst=r;}), sent=new Promise(r=>{markSent=r;});
  const {frame,requests}=await mount(t,{...first,domain:home,records:[row]},{reference:home.reference},async ({name,arguments:a})=>{
    if (name==="read_catalog_document") return documentPage(a);
    if (a.citation_index===2) { markSent(); await pending; }
    return {state:"ready",domain:home,origin:"google_snapshot",revision:7,approval_status:"pending",content_key:row.content_key,
      citation_index:a.citation_index,citation:{source_id:"observations",sha256:digest,locator:"Introduction"},
      document_passage:{state:"verified",origin:"google_snapshot",quote_offset:10,excerpt:"Witness " + (a.citation_index+1)}};
  });
  await frame.getByText(row.label,{exact:true}).click();
  await frame.getByRole("button",{name:"Read cited passage"}).click();
  await sent;
  await frame.getByRole("spinbutton",{name:"Citation"}).fill("14");
  await frame.getByRole("button",{name:"Read cited passage"}).click();
  await frame.getByText("Witness 14",{exact:true}).waitFor();
  resolveFirst();
  await frame.getByRole("status").filter({hasText:"Witness 14"}).getByRole("button",{name:"Read captured document"}).click();
  await frame.getByRole("heading",{name:"Field notebook"}).waitFor();
  assert.equal(requests.at(-1).arguments.citation_index,13);
  assert.equal(await frame.getByText("Witness 3",{exact:true}).count(),0);
});

test("a dark compact host labels a workspace capture and the separate published record revision",async t=>{
  const {frame}=await mount(t,{...first,records:[entry]},{reference:domain.reference},({arguments:a})=>{
    const result=documentPage(a,domain);
    result.document={...result.document,origin:"editorial_workspace",revision:domain.revision};
    return result;
  },{width:320,theme:"dark",open:false});
  await frame.getByText(entry.label,{exact:true}).click();
  await frame.getByRole("button",{name:"Read captured document"}).click();
  await frame.getByText("Editorial workspace · Revision 8 · Pending record (revision 7)").waitFor();
  assert.equal(await frame.locator("html").evaluate(node=>node.scrollWidth<=innerWidth),true);
  assert.equal(await frame.getByRole("button",{name:"Open example.org"}).count(),0);
});

const snapshotDataset = "//bigquery.googleapis.com/projects/catalog-east/datasets/kc_research_r7_bac012345678";
const analysis = "topic/field-science/analysis";
const scope = {reference:home.reference,project:home.project,revision:7};
const graphArgs = {...scope,content_key:analysis,origin:"google",status:"pending"};

test("standard MCP Apps tools navigate only the addressed Reader and return its displayed selection",async t=>{
  const start={...approved,domain:home,backend:"gcloud"};
  const otherHome={...domain,id:"elsewhere",title:"Elsewhere",reference:"kc-domain://catalog/elsewhere"};
  const other=await mount(t,{...approved,domain:otherHome},{reference:otherHome.reference},()=>{throw Error("Wrong Reader");});
  const {frame,page,requests}=await mount(t,start,{reference:home.reference},({name,arguments:a})=>{
    if (name==="read_catalog_graph") return graphFixture();
    if (name==="get_domain_consumption") return {...start,filters:{kind:a.kind,status:a.status},
      ...(a.kind==="analysis" && {records:[analysisRow],total:1})};
    throw Error("Unexpected tool");
  });
  const call=async args=>page.evaluate(args=>window.panelCall("navigate_reader_view",args),args);
  const listed=await page.evaluate(()=>window.panelTools());
  assert.deepEqual(listed.tools.map(tool=>tool.name),["inspect_reader_view","navigate_reader_view"]);
  for (const view of ["glossary","context","taxonomy"]) {
    const result=await call({view,status:"pending"});
    assert.equal(JSON.parse(result.content[0].text).kind,view);
    assert.equal(await frame.getByLabel("Approval").inputValue(),"pending");
    assert.equal(requests.at(-1).arguments.reference,home.reference);
    assert.equal(requests.at(-1).arguments.revision,7);
  }
  for (const bad of [{view:"counts",status:"pending"},{view:"graph",reference:"kc-domain://projects/catalog-west/locations/us-west1/domains/research"},
      {view:"directory",project:"../file"},{view:"projects",script:"anything"}])
    assert.equal((await call(bad)).isError,true);
  assert.equal(requests.length,3);
  assert.equal(JSON.parse((await call({view:"graph",status:"pending"})).content[0].text).screen,"ontology_graph");
  await frame.getByRole("heading",{name:"Ontology graph"}).waitFor();
  assert.equal(JSON.parse((await call({view:"concept",concept:"Observation"})).content[0].text).concept,"observation");
  assert.equal(await frame.getByRole("combobox",{name:"Concept"}).inputValue(),"observation");
  await page.waitForFunction(()=>window.selectionContext?.text.includes('"concept":"observation"'));
  assert.deepEqual(await page.evaluate(()=>window.selectionContext.annotations.audience),["assistant"]);
  assert.equal(await other.frame.getByRole("heading",{level:1}).innerText(),"Elsewhere");
  assert.equal(other.requests.length,0);
});

test("a real browser WebMCP tool navigates the mounted document through the MCP Apps bridge",async t=>{
  // Playwright's pinned Chromium predates document.modelContext. Exercise the
  // actual newer API when system Chrome is installed, without mocking a registry.
  let webBrowser;
  try { webBrowser=await chromium.launch({channel:"chrome",headless:true,args:["--enable-experimental-web-platform-features"]}); }
  catch (error) { if (String(error).includes("not found") || String(error).includes("doesn't exist")) return t.skip("System Chrome unavailable"); throw error; }
  t.after(()=>webBrowser.close());
  const {page,frame,requests}=await mount(t,{state:"reader_home",preferred_connection:"google",scope:{project:"catalog-east",location:"us-east1"}},{},
    ({name})=>name==="list_reader_projects" ? {source:"google",projects:[],next_page_token:""}
      : {domains:[home],total:1,offset:0,limit:30,next_offset:null}, {webBrowser,expanded:true});
  const panel=page.frames().find(f=>f.parentFrame());
  if (!await panel.evaluate(()=>Boolean(document.modelContext?.getTools))) return t.skip("This browser predates document.modelContext");
  await panel.waitForFunction(async()=> (await document.modelContext.getTools()).some(t=>t.name==="navigate_reader_view"));
  const navigate=await panel.evaluate(async()=>{
    const tools=await document.modelContext.getTools();
    return JSON.parse(await document.modelContext.executeTool(tools.find(t=>t.name==="navigate_reader_view"),{view:"directory"}));
  });
  assert.equal(navigate.screen,"directory");
  assert.equal(navigate.domains[0].reference,home.reference);
  assert.equal(requests.at(-1).name,"find_catalog_domains");
  assert.deepEqual(requests.at(-1).arguments,{project:"catalog-east",location:"us-east1",connection:"google"});
  await frame.getByRole("heading",{name:"Catalog domains"}).waitFor();
});

test("chat keeps short names unresolved during partial discovery and refuses graph approval mismatches",async t=>{
  const pageOf={domains:[{...home,revision:7}],limit:30,offset:0,total:1,next_offset:null,complete:false};
  const {page,requests}=await mount(t,pageOf,{project:home.project,location:home.location},({name})=>{
    if (name==="find_catalog_domains") return pageOf;
    if (name==="get_domain_consumption") return {...first,domain:home,total:1,next_offset:null,
      filters:{kind:"analysis",status:"pending"},records:[{...analysisRow,approval_status:"approved"}]};
    throw Error("Only scoped directory and analysis reads were expected");
  });
  const call=args=>page.evaluate(args=>window.panelCall("navigate_reader_view",args),args);
  const unresolved=JSON.parse((await call({view:"domain",reference:home.id})).content[0].text);
  assert.equal(unresolved.screen,"directory"); assert.equal(unresolved.complete,false);
  assert.equal(unresolved.outcome,"discovery_incomplete");
  assert.equal(unresolved.reference,undefined);
  const rejected=await call({view:"graph",reference:home.reference,status:"pending"});
  assert.equal(rejected.isError,true);
  assert.match(rejected.content[0].text,/approval state/);
  assert.deepEqual(requests.map(r=>r.name),["find_catalog_domains","get_domain_consumption"]);
});

function graphFixture() {
  return {state:"ontology_graph",domain:home,revision:7,status:"pending",approval_status:"pending",origin:"google_snapshot",
    approval_scope:"analysis_record",content_key:analysis,storage:{table:snapshotDataset+"/tables/editorial_content_v1",sha256:digest},
    graph:{nodes:[{id:"observation",label:"Observation",definition:"A recorded event."},{id:"source",label:"Source"},
      {id:"capture",label:"Capture"},{id:"standalone",label:"Unlinked concept"}],
    edges:[{from_id:"observation",predicate:"uses",to_id:"source",evidence_count:2},
      {from_id:"source",predicate:"supports",to_id:"observation"},
      {from_id:"source",predicate:"has-version",to_id:"capture"},
      {from_id:"capture",predicate:"refines",to_id:"capture"}],summary:{node_count:4,edge_count:4,omitted_node_count:2}}};
}
function assetPage(offset=0) {
  const id=offset ? "editorial_content_v1" : "ontologies", next=offset ? null : 1;
  return {state:"catalog_assets",domain:home,revision:7,origin:"google_bigquery_metadata",dataset:snapshotDataset,
    assets:[{table_id:id,classification:offset ? "editorial_content" : "source_ontologies",table_type:"TABLE",
      resource:snapshotDataset+"/tables/"+id,description:offset ? "Domain contents." : "Aligned source graphs.",
      approval_semantics:offset ? "content_status" : "not_asserted",console_url:"https://somewhere.example/ignored"}],
    offset,limit:1,total:2,next_offset:next,next_page:next==null ? null : {tool:"list_catalog_assets",arguments:{...scope,limit:1,offset:next}}};
}
const analysisRow={...entry,label:"Field science analysis",content_key:analysis,category:"analysis",
  read_graph:{tool:"read_catalog_graph",arguments:graphArgs,server:"knowledge-catalog-reader"}};

const pinStamp = "1234567890abcdef12345678", groupUid = "test-group-uid", anchor = "b".repeat(64);
const pin = "kc-snapshot://catalog-east/us-east1/research/7/" + pinStamp + "/" + groupUid + "/" + anchor;
const pinnedHome = {...home,revision:7,reference:pin};
const pinnedCatalog = {scope_mode:"entry_group",entry_group_uid:groupUid,
  entry_group:"projects/catalog-east/locations/us-east1/entryGroups/kc-research-r7-f7a5af5cd6f150a6839c"};
const pinDatasetId = "kc_research_r7_" + pinStamp.slice(0,12);
const pinDataset = "//bigquery.googleapis.com/projects/catalog-east/datasets/" + pinDatasetId;
const pinTable = pinDataset + "/tables/editorial_content_v1";
function publicationPage(domain=pinnedHome) {
  const readScope={reference:domain.reference,project:domain.project,revision:7};
  return {...first,domain,backend:"gcloud",snapshot_reference:pin,newer_local_revision:false,total:1,next_offset:null,next_page:null,
    filters:{kind:"analysis",status:"pending"},records:[{...analysisRow,catalog_entry:pinnedCatalog.entry_group+"/entries/record-"+anchor,
      read_graph:{...analysisRow.read_graph,arguments:{...graphArgs,...readScope}}}],
    targets:{catalog:pinnedCatalog,bigquery:{...first.targets.bigquery,table:"catalog-east."+pinDatasetId+".editorial_content_v1",resource:pinTable}}};
}

test("a Google publication receipt renders from its exact reference and from an issuing domain page",async t=>{
  const graph={...graphFixture(),domain:pinnedHome,storage:{...graphFixture().storage,catalog:pinnedCatalog,table:pinTable}};
  const {page,frame,requests}=await mount(t,publicationPage(),{reference:pin},()=>graph);
  await frame.getByText("Snapshot reference",{exact:true}).click();
  assert.ok(await frame.getByText(pin,{exact:true}).isVisible());
  await frame.getByRole("button",{name:"Copy snapshot reference"}).click();
  await frame.getByRole("status").getByText(/Copied\.|Text selected\./).waitFor();
  await frame.getByRole("button",{name:"Open ontology graph"}).click();
  await frame.locator("svg.kc-graph").waitFor();
  assert.equal(requests[0].arguments.reference,pin);
  await frame.getByRole("button",{name:"Back to records"}).click();
  await page.evaluate(([a,r])=>window.update(a,r),[{reference:home.reference},publicationPage(home)]);
  await frame.getByRole("heading",{name:home.title}).waitFor();
  await frame.getByText("Snapshot reference",{exact:true}).click();
  assert.ok(await frame.getByRole("button",{name:"Copy snapshot reference"}).isVisible());
  await page.evaluate(([a,r])=>window.update(a,r),[{query:pin},{domains:[pinnedHome],total:1,offset:0,limit:30}]);
  await frame.getByRole("button",{name:/Research/}).waitFor();
});

test("a pinned source opens its captured Google document and refuses a different receipt on the next page",async t=>{
  const records={...publicationPage(),filters:{kind:"source",status:"pending"},records:[entry]};
  let forged=false;
  const {frame,requests}=await mount(t,records,{reference:pin},({arguments:a})=>{
    const data=documentPage(a,pinnedHome);
    if (forged) data.domain={...data.domain,reference:pin.replace(pinStamp,"0".repeat(24))};
    return data;
  });
  await frame.getByText(entry.label,{exact:true}).click();
  await frame.getByRole("button",{name:"Read captured document"}).click();
  const doc=frame.getByRole("navigation",{name:"Document pages in characters"});
  await doc.getByRole("button",{name:"Next"}).waitFor();
  forged=true;
  await doc.getByRole("button",{name:"Next"}).click();
  await frame.getByText("The response does not match the selected record version.").waitFor();
  assert.ok(await doc.getByRole("button",{name:"Next"}).isEnabled());
  assert.ok(requests.every(r=>r.arguments.reference===pin && r.arguments.revision===7 && r.arguments.origin==="google"));
});

test("a pinned card rejects a downgrade, a different domain, anchor, revision, group or fingerprint",async t=>{
  const initial=publicationPage();
  const {page,frame}=await mount(t,initial,{reference:pin},()=>initial);
  const wrong=[
    data=>{data.domain.reference=home.reference;},
    data=>{data.domain.id="another";},
    data=>{data.domain.revision=8;},
    data=>{data.revision=8;},
    data=>{data.domain.reference=pin.slice(0,-1)+"0";},
    data=>{data.domain.reference=pin.replace(groupUid,"different-uid");},
    data=>{data.snapshot_reference=pin.replace(pinStamp,pinStamp.slice(0,-1)+"0");},
    data=>{data.targets.catalog.entry_group_uid="different-uid";},
    data=>{data.targets.catalog.entry_group=data.targets.catalog.entry_group.replace("catalog-east","catalog-west");},
    data=>{data.targets.bigquery.resource=data.targets.bigquery.resource.replace(pinStamp.slice(0,12),"f".repeat(12));},
  ];
  for (const change of wrong) {
    await frame.getByRole("heading",{name:home.title,exact:true}).waitFor();
    const invalid=structuredClone(initial);
    change(invalid);
    await page.evaluate(([a,r])=>window.update(a,r),[{reference:pin},invalid]);
    await frame.getByRole("heading",{name:"Catalog read unavailable"}).waitFor();
    assert.equal(await frame.getByRole("button",{name:"Open ontology graph"}).count(),0);
    await page.evaluate(([a,r])=>window.update(a,r),[{reference:pin},initial]);
  }
});

test("the empty approved landing page opens pending ontology graphs by explicit request",async t=>{
  const landing={...approved,domain:home,backend:"gcloud"};
  const pending={...first,domain:home,backend:"gcloud",limit:25,total:1,next_offset:null,next_page:null,
    filters:{kind:"analysis",status:"pending"},records:[analysisRow]};
  const {frame,requests}=await mount(t,landing,{reference:home.reference},({name})=>name==="read_catalog_graph" ? graphFixture() : pending);
  const pendingButton=frame.getByRole("button",{name:"Pending ontology graphs"});
  assert.equal(requests.length,0);
  await pendingButton.click();
  await frame.getByRole("heading",{name:"Ontology analyses"}).waitFor();
  assert.equal(await frame.getByLabel("Approval").inputValue(),"pending");
  assert.deepEqual(requests[0].arguments,{...scope,origin:"google",status:"pending",kind:"analysis",limit:25,offset:0});
  const open=frame.getByRole("button",{name:"Open ontology graph"});
  await open.click();
  await frame.locator("svg.kc-graph").waitFor();
  assert.deepEqual(requests[1].arguments,graphArgs);
  await frame.getByRole("button",{name:"Back to records"}).click();
  assert.ok(await open.evaluate(node=>document.activeElement===node));
  await frame.getByRole("button",{name:"Back to records"}).click();
  assert.ok(await pendingButton.evaluate(node=>document.activeElement===node));
});

test("the analysis row opens its directed ontology, preserves each edge and returns to the exact record",async t=>{
  const {frame,requests}=await mount(t,{...first,domain:home,records:[analysisRow]},{reference:home.reference},()=>graphFixture());
  await frame.getByText(analysisRow.label,{exact:true}).click();
  await frame.getByRole("button",{name:"Open ontology graph"}).click();
  const svg=frame.locator("svg.kc-graph");
  await svg.waitFor();
  assert.equal(requests[0].name,"read_catalog_graph"); assert.deepEqual(requests[0].arguments,graphArgs);
  assert.equal(await svg.locator("[data-node]").count(),4);
  assert.equal(await svg.locator("[data-edge]").count(),4);
  assert.equal(await svg.locator("path[marker-end]").count(),4);
  assert.ok(await frame.getByText("Pending analysis",{exact:true}).isVisible());
  const node=svg.getByRole("button",{name:"Observation",exact:true});
  await node.focus(); await node.press("Enter");
  await frame.getByText("A recorded event.",{exact:true}).waitFor();
  const relation=frame.locator(".graph-inspector").getByRole("button",{name:"Observation → uses → Source"});
  await relation.focus(); await relation.press("Enter");
  await frame.getByRole("heading",{name:"Directed relationship"}).waitFor();
  assert.ok(await frame.getByText("2 evidence references",{exact:true}).isVisible());
  await frame.locator(".graph-inspector").getByRole("button",{name:"Source"}).click();
  assert.equal(await frame.getByLabel("Concept",{exact:true}).inputValue(),"source");
  await svg.getByRole("button",{name:"Capture → refines → Capture"}).focus();
  await svg.getByRole("button",{name:"Capture → refines → Capture"}).press("Space");
  await frame.getByText("→ refines →",{exact:true}).waitFor();
  await frame.getByRole("button",{name:"Back to records"}).click();
  const back=frame.getByRole("button",{name:"Open ontology graph"});
  assert.ok(await back.evaluate(n=>n===document.activeElement));
  assert.ok(await back.isEnabled());
});

test("a direct graph tool result exposes fit, pan, zoom and a keyboard alternative on compact hosts",async t=>{
  const {frame,page}=await mount(t,graphFixture(),graphArgs,()=>{throw Error("The graph should operate locally.");},{width:375,theme:"dark"});
  const viewport=frame.locator("svg.kc-graph"), transform=()=>viewport.locator(":scope > g").getAttribute("transform");
  const initial=await transform();
  await frame.getByRole("button",{name:"Zoom in"}).click();
  assert.notEqual(await transform(),initial);
  await viewport.focus(); await viewport.press("Home"); assert.equal(await transform(),initial);
  await viewport.press("ArrowRight"); assert.notEqual(await transform(),initial);
  await frame.getByRole("button",{name:"Fit graph"}).click();
  const box=await viewport.boundingBox(), x=box.x+box.width/2, y=box.y+7;
  await page.mouse.move(x,y); await page.mouse.down(); await page.mouse.move(x+30,y+12); await page.mouse.up();
  assert.notEqual(await transform(),initial);
  await frame.getByLabel("All predicates").uncheck();
  assert.equal(await viewport.locator(".graph-edge.named").count(),0);
  await frame.getByLabel("Concept",{exact:true}).selectOption("capture");
  assert.equal(await viewport.locator(".graph-edge.named").count(),2);
  await frame.getByLabel("Concept",{exact:true}).selectOption("standalone");
  assert.ok(await frame.getByText("No relationships are recorded for this concept.").isVisible());
  assert.equal(await frame.locator("html").evaluate(node=>node.scrollWidth<=innerWidth),true);
});

test("large graphs expose keyboard group and relationship selectors, edge evidence and two-finger zoom",async t=>{
  const d=graphFixture(), example="Source text for this arrow.";
  d.graph.nodes=Array.from({length:36},(_,i)=>({id:"c"+i,label:"Concept "+String(i).padStart(2,"0"),
    group_id:i<10 ? "evaluation" : "storage"}));
  d.graph.edges=d.graph.nodes.slice(1).map((n,i)=>({from_id:"c"+i,to_id:n.id,predicate:"assesses",evidence_count:1,
    passage_previews:[{source_id:"study",source_title:"Evaluation study",source_url:article,sha256:digest,locator:"p7",quote:example}]}));
  d.graph.groups=[{id:"evaluation",label:"Evaluation"},{id:"storage",label:"Storage"}];
  d.graph.summary={node_count:36,edge_count:35};
  const {frame,page,urls}=await mount(t,d,graphArgs,()=>{throw Error("Unexpected read");},{width:390,touch:true});
  const svg=frame.locator("svg.kc-graph"), selector=frame.getByRole("combobox",{name:"Analysis group"});
  assert.equal(await svg.locator('[data-node][tabindex="0"],[data-edge][tabindex="0"]').count(),0);
  await selector.focus();await selector.press("ArrowDown");
  await frame.getByText("10 concepts · 9 relationships within this group", {exact:false}).waitFor();
  assert.ok(await selector.evaluate(n=>n===document.activeElement));
  const edge=frame.getByRole("combobox",{name:"Relationship",exact:true});
  await edge.focus();await edge.press("ArrowDown");
  await frame.getByText(example,{exact:true}).waitFor();
  assert.equal(await svg.locator("[data-edge].active").count(),1);
  await frame.getByText("Source reference",{exact:true}).click();
  await frame.getByRole("button",{name:"Open original source"}).tap();
  await page.waitForFunction(url=>window.lastOpenedUrl===url,article);
  assert.deepEqual(urls,[article]);
  await svg.scrollIntoViewIfNeeded();
  const size=await svg.boundingBox(), x=size.x+size.width*.5, y=size.y+size.height*.4;
  const transform=()=>svg.locator(":scope > g").getAttribute("transform"), before=await transform();
  const cdp=await page.context().newCDPSession(page);
  const touch=(type,span)=>cdp.send("Input.dispatchTouchEvent",{type,touchPoints:span ?
    [{x:x-span,y,id:1},{x:x+span,y,id:2}] : []});
  await touch("touchStart",16);await touch("touchMove",36);await touch("touchEnd",0);
  assert.notEqual(await transform(),before);
  assert.equal(await edge.inputValue(),"0");
  await selector.selectOption("storage");
  assert.equal(await svg.locator("[data-node]").count(),26);
  assert.equal(await svg.locator('[data-edge][tabindex="0"]').count(),0);
  await selector.focus();await selector.press("Home");
  assert.equal(await svg.locator("[data-node]").count(),36);
  assert.equal(await frame.getByText(example,{exact:true}).count(),0);
  assert.ok(await frame.locator("html").evaluate(n=>n.scrollWidth<=innerWidth));
});

test("graph reads isolate the analysis, home, decision, storage and endpoint references",async t=>{
  const bad=[
    g=>{g.content_key="topic/other/analysis";},g=>{g.domain=hosted("us-west1");},g=>{g.revision=6;},
    g=>{g.status="approved";},g=>{g.approval_scope="node";},g=>{g.storage.sha256="missing";},
    g=>{g.storage.table=g.storage.table.replace("kc_research_r7","kc_other_r7");},
    g=>{g.graph.edges[0].to_id="other";},g=>{g.graph.nodes.push(g.graph.nodes[0]);},g=>{g.graph.summary.edge_count=22;}
  ];
  const {frame}=await mount(t,{...first,domain:home,records:[analysisRow]},{reference:home.reference},()=>{
    const result=graphFixture(); bad.shift()(result); return result;
  });
  await frame.getByText(analysisRow.label,{exact:true}).click();
  while (bad.length) {
    await frame.getByRole("button",{name:"Open ontology graph"}).click();
    await frame.getByRole("status").getByText(/selected|graph|analysis/i).waitFor();
    assert.equal(await frame.locator("svg.kc-graph").count(),0);
    assert.ok(await frame.getByRole("button",{name:"Open ontology graph"}).isVisible());
  }
});

test("assets page by revision, open the verified BigQuery target and preserve the prior record filter",async t=>{
  const args={...scope,limit:1,offset:0};
  const {frame,requests,urls}=await mount(t,{...first,domain:home,read_assets:{tool:"list_catalog_assets",arguments:args}},
    {reference:home.reference},({arguments:a})=>assetPage(a.offset));
  await frame.getByRole("button",{name:"Browse catalog assets"}).click();
  await frame.getByText("ontologies",{exact:true}).click();
  assert.ok(await frame.getByText("Table membership does not establish record approval.").isVisible());
  await frame.getByRole("button",{name:"Open table in BigQuery"}).click();
  await frame.getByRole("button",{name:"Next",exact:true}).click();
  await frame.getByText("editorial_content_v1",{exact:true}).click();
  assert.equal(new URL(urls[0]).hostname,"console.cloud.google.com");
  assert.equal(new URL(urls[0]).searchParams.get("d"),"kc_research_r7_bac012345678");
  assert.equal(new URL(urls[0]).searchParams.get("t"),"ontologies");
  assert.ok(await frame.getByText("Approval is recorded on individual rows.").isVisible());
  await frame.getByRole("button",{name:"Previous",exact:true}).click();
  await frame.getByRole("button",{name:"Back to records"}).click();
  assert.equal(await frame.getByLabel("Approval").inputValue(),"pending");
  assert.ok(await frame.getByRole("button",{name:"Browse catalog assets"}).evaluate(n=>n===document.activeElement));
  assert.deepEqual(requests.map(r=>r.arguments),[0,1,0].map(offset=>({...args,offset})));
});

test("direct asset results refuse another project and an unscoped page continuation",async t=>{
  const wrong=assetPage(); wrong.assets[0].resource=wrong.assets[0].resource.replace(home.project,"other-project");
  const {frame,page}=await mount(t,wrong,{...scope,limit:1,offset:0},()=>assetPage(1));
  assert.ok(await frame.getByRole("heading",{name:"Catalog read unavailable"}).isVisible());
  const invalid=assetPage(); invalid.next_page.arguments.revision=8;
  await page.evaluate(([a,r])=>window.update(a,r),[{...scope,limit:1,offset:0},invalid]);
  await frame.getByRole("status").getByText("The next asset page belongs to a different snapshot.").waitFor();
  assert.equal(await frame.getByRole("button",{name:"Next"}).count(),0);
});

test("a changed table inventory restarts the same revision without presenting shifted rows",async t=>{
  const original="a".repeat(64), current="b".repeat(64);
  function inventory(fingerprint) {
    const page=assetPage();
    page.inventory_fingerprint=fingerprint;
    page.next_page.arguments.expected_inventory=fingerprint;
    return page;
  }
  const initial=inventory(original), initialArgs={...scope,limit:1,offset:0};
  const {frame,requests}=await mount(t,initial,initialArgs,({arguments:a})=>{
    if (a.offset===0) return inventory(current);
    return {state:"asset_inventory_changed",origin:initial.origin,domain:home,revision:7,dataset:initial.dataset,
      expected_inventory:a.expected_inventory,inventory_fingerprint:current,limit:1,offset:1,total:3,
      restart_page:{server:"knowledge-catalog-reader",tool:"list_catalog_assets",arguments:initialArgs}};
  });
  await frame.getByRole("button",{name:"Next",exact:true}).click();
  await frame.getByRole("heading",{name:"Table inventory changed"}).waitFor();
  assert.equal(await frame.getByText("ontologies",{exact:true}).count(),0);
  assert.equal(await frame.getByRole("button",{name:"Next",exact:true}).count(),0);
  assert.deepEqual(requests[0].arguments,{...initialArgs,offset:1,expected_inventory:original});
  await frame.getByRole("button",{name:"Reload from the first table"}).click();
  await frame.getByRole("heading",{name:"Catalog assets"}).waitFor();
  assert.deepEqual(requests[1].arguments,initialArgs);
  assert.ok(await frame.getByText("ontologies",{exact:true}).isVisible());
});

test("the native card chooses one dataset of an ambiguous revision and preserves its filters and next-page guard",async t=>{
  const variants=["1","2"].map((v,i)=>{
    const fingerprint=v.repeat(64), dataset="kc_research_r7_"+v.repeat(12);
    return {dataset,scope_mode:"data_domain",project:home.project,location:home.location,revision:7,fingerprint,
      completion_receipt:{confirmation:v.repeat(64),tables:i ? ["items","published_ontology_v1"] : ["items"]},
      read:{server:"knowledge-catalog-reader",tool:"get_domain_consumption",
        arguments:{...scope,origin:"google",expected_publication:fingerprint}}};
  });
  const choices={state:"ambiguous_publication",origin:"google_snapshot",domain:home,revision:7,publications:variants};
  const args={...scope,status:"pending",kind:"source",origin:"google",limit:1};
  const selected={...home,selected_publication:{revision:7,fingerprint:variants[1].fingerprint}};
  const {frame,requests}=await mount(t,choices,args,({arguments:a})=>({...first,domain:selected,offset:a.offset || 0,
    records:[{...first.records[0],label:a.offset ? "Second chosen source" : "Chosen source"}]}));
  assert.ok(await frame.getByRole("heading",{name:"Choose a publication"}).isVisible());
  assert.ok(await frame.getByText("2 published tables · Includes the published ontology table").isVisible());
  assert.equal(requests.length,0);
  await frame.getByRole("button",{name:"Open "+variants[1].dataset}).click();
  await frame.getByText("Chosen source",{exact:true}).waitFor();
  assert.deepEqual(requests[0].arguments,{...args,expected_publication:variants[1].fingerprint});
  await frame.getByRole("button",{name:"Next",exact:true}).click();
  await frame.getByText("Second chosen source",{exact:true}).waitFor();
  assert.deepEqual(requests[1].arguments,{...args,offset:1,expected_publication:variants[1].fingerprint});
});

test("selecting a domain map node with two publications requires a choice before displaying counts",async t=>{
  const header={...home,revision:7}, counts=countsFixture();
  const variants=["a","b"].map(v=>({project:home.project,location:home.location,revision:7,scope_mode:"data_domain",
    fingerprint:v.repeat(64),dataset:"kc_research_r7_"+v.repeat(12),read:{server:"knowledge-catalog-reader",tool:"get_domain_consumption",
      arguments:{...scope,expected_publication:v.repeat(64),origin:"google"}}}));
  const {frame,requests}=await mount(t,{backend:"gcloud",domains:[header],limit:10,total:1,offset:0,next_offset:null},
    {query:"research"},({arguments:a})=>a.expected_publication ? {...counts,
      domain:{...header,publication_variants:variants,selected_publication:{revision:7,fingerprint:a.expected_publication}},
      table:counts.table.replace("bac012345678",a.expected_publication.slice(0,12)),
      read_category:{...counts.read_category,arguments:{...counts.read_category.arguments,expected_publication:a.expected_publication}}}
      : {state:"ambiguous_publication",domain:header,revision:7,origin:"google_snapshot",publications:variants});
  await frame.getByRole("button",{name:/Select publication research/}).click();
  await frame.getByRole("heading",{name:"Choose a publication for revision 7"}).waitFor();
  assert.equal(await frame.getByRole("row",{name:/Definitions/}).count(),0);
  await frame.getByRole("button",{name:"Open "+variants[0].dataset}).click();
  await frame.getByRole("button",{name:"Full approval counts"}).waitFor();
  assert.deepEqual(requests[1].arguments,{...scope,expected_publication:variants[0].fingerprint});
  await frame.getByRole("button",{name:"Compare with another publication"}).click();
  await frame.getByText("Publications of this revision",{exact:true}).click();
  await frame.getByRole("button",{name:"Open "+variants[1].dataset}).click();
  await frame.getByRole("table",{name:"Approved / pending by publication"}).waitFor();
  assert.deepEqual(requests[2].arguments,{...scope,expected_publication:variants[1].fingerprint});
  assert.ok(await frame.getByRole("columnheader").filter({hasText:variants[0].dataset}).isVisible());
  assert.ok(await frame.getByRole("columnheader").filter({hasText:variants[1].dataset}).isVisible());
});

test("a valid variant fingerprint cannot display the sibling dataset's ledger",async t=>{
  const args={...scope,expected_publication:"a".repeat(64)};
  const result=countsFixture();
  result.domain={...home,selected_publication:{revision:7,fingerprint:args.expected_publication},
    publication_variants:[{revision:7,fingerprint:args.expected_publication,dataset:"kc_research_r7_aaaaaaaaaaaa"},
      {revision:7,fingerprint:"b".repeat(64),dataset:"kc_research_r7_bac012345678"}]};
  result.read_category.arguments.expected_publication=args.expected_publication;
  const {frame}=await mount(t,result,args,()=>null);
  assert.ok(await frame.getByRole("heading",{name:"Catalog read unavailable"}).isVisible());
  assert.equal(await frame.getByRole("table").count(),0);
});

test("catalog assets open flexible table names and verified numeric owners without double encoding",async t=>{
  const pageData=assetPage(), table="Résumé 2026–méthodes", number="100000000001";
  pageData.domain={...pageData.domain,project_number:number};
  const asset=pageData.assets[0], dataset=pageData.dataset.split("/").at(-1);
  asset.table_id=table;
  asset.table_reference={projectId:number,datasetId:dataset,tableId:table};
  asset.resource=pageData.dataset.replace(home.project,number)+"/tables/"+encodeURIComponent(table);
  const {frame,urls,page}=await mount(t,pageData,{...scope,limit:1,offset:0},()=>null);
  assert.equal(await frame.getByRole("heading",{level:1}).innerText(),"Catalog assets");
  await frame.getByText(table,{exact:true}).click();
  await frame.getByRole("button",{name:"Open table in BigQuery"}).click();
  await t.waitFor(()=>assert.equal(urls.length,1),{interval:20,timeout:2000});
  const query=new URL(urls[0]).searchParams;
  assert.deepEqual(["project","p","d","t"].map(k=>query.get(k)),[home.project,number,dataset,table]);
  const wrong=structuredClone(pageData);
  wrong.assets[0].table_reference.projectId="100000000002";
  await page.evaluate(([a,r])=>window.update(a,r),[{...scope,limit:1,offset:0},wrong]);
  await frame.getByRole("heading",{name:"Catalog read unavailable"}).waitFor();
  assert.equal(await frame.getByRole("button",{name:"Open table in BigQuery"}).count(),0);
});

function tally(approved,added,modified,deleted,after_acceptance) {
  return {approved,pending:added+modified+deleted,added,modified,deleted,after_acceptance};
}
function countsFixture() {
  return {state:"catalog_counts",domain:home,revision:7,origin:"google_bigquery_counts",
    table:snapshotDataset+"/tables/editorial_content_v1",records:tally(6,2,2,1,7),
    definitions:tally(2,0,0,1,1),context:tally(3,2,0,0,6),
    categories:{context:tally(3,2,0,0,6),source:tally(3,0,2,1,1)},
    read_category:{server:"knowledge-catalog-reader",tool:"get_domain_consumption",arguments:{...scope,origin:"google",kind:"all",status:"approved"}}};
}
const countsRead={tool:"get_catalog_counts",server:"knowledge-catalog-reader",arguments:scope};

test("revision selection pins the chosen home, reports partial discovery and rejects a replacement",async t=>{
  const guard=revision=>revision===10 ? "a".repeat(64) : "b".repeat(64);
  const header=revision=>({...home,revision:10,available_revisions:[10,7],revision_discovery:"partial",
    revision_diagnostics:[{table:"publication_receipt_v1",revision:12,publication_state:"incomplete"}],
    selected_publication:{revision,fingerprint:guard(revision)}});
  const callScope=revision=>({reference:home.reference,project:home.project,revision,expected_publication:guard(revision)});
  function counts(revision) {
    const data=countsFixture();
    return {...data,domain:header(revision),revision,table:data.table.replace("_r7_","_r"+revision+"_"),
      read_category:{...data.read_category,arguments:{...callScope(revision),origin:"google",kind:"all",status:"approved"}}};
  }
  function ready(revision,status="approved",replaced=false) {
    const d=header(revision);
    if (replaced) d.selected_publication.fingerprint="c".repeat(64);
    return {...approved,backend:"gcloud",domain:d,revision,filters:{kind:"all",status},read_counts:{
      ...countsRead,arguments:callScope(revision)}};
  }
  const directory={backend:"gcloud",domains:[header(10)],total:1,limit:10,offset:0,next_offset:null};
  const {frame,requests}=await mount(t,directory,{query:"research"},({name,arguments:a})=>
    name==="get_catalog_counts" ? counts(a.revision) : ready(a.revision,a.status,a.status==="pending"));
  await frame.getByRole("button",{name:/Select publication research/}).click();
  const picker=frame.getByRole("combobox",{name:"Publication revision"});
  await picker.waitFor();
  assert.equal(await picker.inputValue(),"10");
  assert.deepEqual(requests[0].arguments,callScope(10));
  assert.ok(await frame.getByText(/Revision list incomplete.*latest visible revision is 10/).isVisible());
  assert.ok(await frame.getByText("Revision 12 has no completion receipt yet.").isVisible());
  await picker.selectOption("7");
  await frame.getByText("catalog-east · us-east1 · Revision 7",{exact:true}).waitFor();
  assert.ok(await frame.getByRole("button",{name:/Select publication research/}).getByText("Revision 7 selected · Latest visible 10").isVisible());
  assert.deepEqual(requests[1].arguments,{reference:home.reference,project:home.project,revision:7});
  await frame.getByRole("button",{name:"Open domain",exact:true}).click();
  await frame.getByRole("heading",{name:"Research",exact:true}).waitFor();
  assert.deepEqual(requests[2].arguments,{...callScope(7),origin:"google"});
  assert.equal(await picker.inputValue(),"7");
  await picker.selectOption("10");
  await frame.getByText(/Google Knowledge Catalog.*Revision 10/).waitFor();
  assert.equal(requests[3].arguments.reference,home.reference);
  assert.equal(requests[3].arguments.revision,10);
  assert.equal(requests[3].arguments.expected_publication,undefined);
  await frame.getByRole("combobox",{name:"Approval",exact:true}).selectOption("pending");
  await frame.getByRole("status").getByText(/does not match/).waitFor();
  assert.equal(requests[4].arguments.expected_publication,guard(10));
  assert.equal(await frame.getByRole("combobox",{name:"Approval",exact:true}).inputValue(),"approved");
});

test("selecting either node in the domain map loads only that publication's counts",async t=>{
  const east={...home,revision:7,title:"Eastern research"}, west={...hosted("us-west1",false,"catalog-west"),revision:7,title:"Western research"};
  let finishEast;
  const eastResult={...countsFixture(),domain:east};
  const westResult={...countsFixture(),domain:west,table:snapshotDataset.replace("catalog-east","catalog-west")+"/tables/editorial_content_v1",
    definitions:tally(0,2,0,0,2),read_category:{...countsFixture().read_category,arguments:{...scope,
      reference:west.reference,project:west.project,kind:"all",status:"approved",origin:"google"}}};
  const {frame,requests}=await mount(t,{backend:"gcloud",domains:[east,west],limit:10,total:2,offset:0,next_offset:null},
    {query:"research"},({arguments:a})=>a.project===east.project
      ? new Promise(resolve=>{finishEast=()=>resolve(eastResult);}) : westResult,{width:345});
  assert.equal(requests.length,0);
  const eastButton=frame.getByRole("button",{name:"Select publication research in catalog-east / us-east1"});
  const westButton=frame.getByRole("button",{name:"Select publication research in catalog-west / us-west1"});
  await eastButton.click();
  await westButton.click();
  await frame.getByRole("heading",{name:west.title}).waitFor();
  assert.deepEqual(requests.map(r=>r.arguments),[
    {reference:east.reference,project:east.project,revision:7},{reference:west.reference,project:west.project,revision:7}]);
  await frame.getByRole("button",{name:/Open definitions · 2 pending/}).waitFor();
  finishEast();
  await frame.getByRole("button",{name:"Full approval counts"}).click();
  await frame.getByRole("heading",{name:"Approval counts"}).waitFor();
  await frame.getByRole("button",{name:"Back to domain map"}).click();
  assert.ok(await frame.getByRole("heading",{name:west.title}).isVisible());
  assert.equal(await eastButton.getAttribute("aria-pressed"),"false");
  assert.equal(await westButton.getAttribute("aria-pressed"),"true");
  assert.ok(await frame.getByRole("button",{name:"Full approval counts"}).evaluate(n=>n===document.activeElement));
  assert.ok(await frame.locator("html").evaluate(n=>n.scrollWidth<=innerWidth));
});

test("domain map discards a sibling's metrics and a host change clears the active selection",async t=>{
  const row={...home,revision:7}, native=hosted("us-east1",true);
  const directory={backend:"gcloud",domains:[row,native],total:2,limit:10,offset:0,next_offset:null};
  const {frame,page}=await mount(t,directory,{query:"research"},({name})=>name==="get_catalog_counts"
    ? {...countsFixture(),domain:hosted("us-west1")} : nativeResult(native));
  await frame.getByRole("button",{name:/Select publication research/}).click();
  await frame.locator(".map-selection").getByText(/does not match/).waitFor();
  assert.equal(await frame.locator(".map-selection table").count(),0);
  const bindings=frame.getByRole("button",{name:/Open bindings for research/});
  await bindings.click();
  await frame.getByRole("heading",{name:"Resource bindings"}).waitFor();
  await frame.getByRole("button",{name:"Back to domains"}).click();
  assert.ok(await bindings.evaluate(n=>n===document.activeElement));
  await page.evaluate(([args,data])=>window.update(args,data),[{query:"missing"},{backend:"gcloud",domains:[],total:0,limit:10,offset:0,next_offset:null}]);
  await frame.getByText("No matching domain. Search by ID or exact title in the conversation.").waitFor();
  assert.equal(await frame.locator(".map-selection").count(),0);
});

test("a pinned comparison keeps both projects, revision numbers and approval states on the table",async t=>{
  const east={...home,revision:7}, west={...hosted("us-west1",false,"catalog-west"),revision:9};
  const fixture=domain=>{
    const result=countsFixture(), revision=domain.revision;
    result.domain={...domain,revision:revision+1}; result.revision=revision;
    result.table=snapshotDataset.replace("catalog-east",domain.project).replace("_r7_","_r"+revision+"_")+"/tables/editorial_content_v1";
    Object.assign(result.read_category.arguments,{project:domain.project,reference:domain.reference,revision});
    if (domain===west) result.definitions=tally(0,2,0,0,2);
    return result;
  };
  const {frame,requests}=await mount(t,{backend:"gcloud",domains:[east,west],limit:10,total:2,offset:0,next_offset:null},
    {query:"research"},({arguments:a})=>fixture(a.project===east.project ? east : west),{width:345});
  await frame.getByRole("button",{name:/Select publication research in catalog-east/}).click();
  await frame.getByRole("button",{name:"Compare with another publication"}).click();
  const other=frame.getByRole("button",{name:/Select publication research in catalog-west/});
  assert.ok(await other.evaluate(n=>document.activeElement===n));
  await other.click();
  const table=frame.getByRole("table",{name:"Approved / pending by publication"});
  await table.waitFor();
  assert.ok(await table.getByRole("columnheader",{name:/catalog-east · us-east1 · r7/}).isVisible());
  assert.ok(await table.getByRole("columnheader",{name:/catalog-west · us-west1 · r9/}).isVisible());
  assert.deepEqual(await table.getByRole("row",{name:/^Definitions/}).getByRole("cell").allTextContents(),["2 / 1","0 / 2"]);
  await frame.getByRole("button",{name:"End comparison"}).click();
  assert.equal(await table.count(),0);
  await frame.getByRole("button",{name:/Open definitions · 2 pending/}).waitFor();
  assert.equal(requests.length,2);
  assert.ok(await frame.locator("html").evaluate(n=>n.scrollWidth<=innerWidth));
});

test("map numbers open the exact record kind and approval state in the chosen comparison column",async t=>{
  const east={...home,revision:7},west={...hosted("us-west1",false,"catalog-west"),revision:9};
  function counts(d) {
    const base=countsFixture(), r=d.revision, categories={};
    for (const [kind,n] of [["taxonomy",r===7 ? 24 : 30],["category",5],["ontology",40],["concept",40],["context",13],["glossary",40]])
      categories[kind]=tally(0,n,0,0,n);
    const total=Object.values(categories).reduce((n,g)=>n+g.pending,0);
    return {...base,domain:d,revision:r,records:tally(0,total,0,0,total),categories,context:categories.context,
      definitions:tally(0,127,0,0,127),table:base.table.replace("catalog-east",d.project).replace("_r7_","_r"+r+"_"),
      read_category:{...base.read_category,arguments:{...base.read_category.arguments,reference:d.reference,project:d.project,revision:r}}};
  }
  const {frame,requests}=await mount(t,{backend:"gcloud",domains:[east,west],limit:10,total:2,offset:0,next_offset:null},
    {},({name,arguments:a})=>{
      const d=a.project===east.project ? east : west, c=counts(d);
      if (name==="get_catalog_counts") return c;
      return {...approved,domain:d,revision:d.revision,filters:{kind:a.kind,status:a.status},
        targets:{...approved.targets,bigquery:{...approved.targets.bigquery,resource:c.table}}};
    });
  await frame.getByRole("button",{name:/Select publication research in catalog-east/}).click();
  await frame.getByRole("button",{name:"Compare with another publication"}).click();
  await frame.getByRole("button",{name:/Select publication research in catalog-west/}).click();
  for (const [label,kind,revision,n] of [["Taxonomy records","taxonomy",7,24],["Topic groups","category",9,5],
      ["Ontology records","ontology",9,40],["Topic concepts","concept",7,40],["Glossary records","glossary",9,40],["Context records","context",7,13]]) {
    const btn=frame.getByRole("button",{name:new RegExp("Open "+label.toLowerCase()+" · "+n+" pending · .* · revision "+revision+"$")});
    await btn.click();
    await frame.getByRole("button",{name:"Back to domain map"}).waitFor();
    assert.deepEqual(requests.at(-1).arguments,{...counts(revision===7 ? east : west).read_category.arguments,kind,status:"pending",
      ...(kind==="taxonomy" ? {limit:n} : {})});
    await frame.getByRole("button",{name:"Back to domain map"}).click();
    assert.ok(await btn.evaluate(n=>n===document.activeElement));
  }
});

test("taxonomy hierarchy follows only asserted broader links and opens the record supporting each branch",async t=>{
  const classification=(id,label,broader,subtype="Classification")=>({content_key:"record/taxonomy/"+id,label,
    category:"taxonomy",approval_status:"pending",source_references:[],
    taxonomy_link:{id,subtype,state:broader ? "asserted" : "no_broader_assertion",...(broader && {broader_id:broader})}});
  const rows=[classification("ability","Memory ability"),classification("abstain","Abstention","ability","Evaluation ability"),
    classification("outside","External parent","other"),classification("cycle-a","Cycle A","cycle-b"),classification("cycle-b","Cycle B","cycle-a"),
    {...classification("old","No value"),taxonomy_link:{state:"value_unavailable"}}];
  const data={...first,filters:{kind:"taxonomy",status:"pending"},records:rows,total:rows.length,limit:rows.length,
    offset:0,next_offset:null,next_page:null};
  const {frame,page,requests}=await mount(t,data,{reference:domain.reference,kind:"taxonomy",status:"pending"},()=>{throw Error("Unexpected read");});
  await frame.getByText("4 recorded broader links · 1 record with no broader assertion in this approval state.").waitFor();
  await frame.getByText("2 classifications belong to a cyclic branch.",{exact:false}).waitFor();
  assert.equal(await frame.locator(".classification-tree li > ul .taxonomy-term").allTextContents().then(xs=>xs.join()),"Abstention");
  await frame.getByRole("button",{name:"Abstention",exact:true}).click();
  assert.equal(await frame.locator("summary:focus").textContent(),"Abstention");
  await frame.getByText("record/taxonomy/abstain").waitFor();
  await frame.getByText("Broader records outside this approval state").click();
  await frame.getByText("Broader record: other").waitFor();
  assert.equal(requests.length,0);
  await page.evaluate(([args,data])=>window.update(args,data),[{kind:"taxonomy",status:"pending"},{...data,total:9,next_offset:6}]);
  await frame.getByText("4 recorded broader links · 1 record with no broader assertion on this page.").waitFor();
  await page.evaluate(([args,data])=>window.update(args,data),[{kind:"taxonomy",status:"all"},{...data,filters:{kind:"taxonomy",status:"all"}}]);
  await frame.getByText("Choose Approved or Pending to see the broader links recorded in that state.").waitFor();
  assert.equal(await frame.locator(".classification-tree").count(),0);
  await page.evaluate(([args,data])=>window.update(args,data),[{kind:"taxonomy",status:"pending"},{...data,origin:"editorial_workspace",targets:{mcp:{}}}]);
  await frame.getByText(/Local workspace/).waitFor();
  assert.equal(await frame.getByRole("heading",{name:"Taxonomy hierarchy"}).count(),0);
});

test("approval counts show projection and navigate the selected pending category, with nested back and focus",async t=>{
  const initial={...first,domain:home,read_counts:countsRead};
  const {frame,requests}=await mount(t,initial,{reference:home.reference},({name,arguments:a})=>{
    if (name==="get_catalog_counts") return countsFixture();
    return {...first,domain:home,records:[entry],read_counts:countsRead,filters:{kind:a.kind,status:a.status}};
  },{width:320});
  await frame.getByText(entry.label,{exact:true}).click();
  await frame.getByRole("button",{name:"View approval counts"}).click();
  await frame.getByRole("heading",{name:"Approval counts"}).waitFor();
  assert.ok(await frame.getByText("Pending definitions",{exact:true}).isVisible());
  assert.ok(await frame.getByText("Partially approved",{exact:true}).isVisible());
  assert.ok(await frame.getByText("2 additions · 2 edits · 1 removals",{exact:true}).isVisible());
  const sourceRow=frame.getByRole("row",{name:/^Source /});
  assert.equal(await sourceRow.getByRole("cell").last().innerText(),"1");
  const chose=frame.getByRole("button",{name:"Read 3 pending records in Source records"});
  await chose.click();
  await frame.getByLabel("Approval").waitFor();
  assert.equal(await frame.getByLabel("Approval").inputValue(),"pending");
  assert.equal(await frame.getByRole("button",{name:"View approval counts"}).count(),0);
  await frame.getByRole("button",{name:"Back to approval counts"}).click();
  assert.ok(await chose.evaluate(n=>n===document.activeElement));
  assert.equal(await frame.locator("html").evaluate(n=>n.scrollWidth<=innerWidth),true);
  await frame.getByRole("button",{name:"Back to records"}).click();
  assert.ok(await frame.getByRole("button",{name:"View approval counts"}).evaluate(n=>n===document.activeElement));
  assert.ok(await frame.getByText(entry.content_key,{exact:true}).isVisible());
  assert.deepEqual(requests.map(r=>r.arguments),[scope,{...scope,origin:"google",kind:"source",status:"pending"}]);
});

test("a direct count card links both recorded approval states and keeps projected totals informational",async t=>{
  const {frame,requests}=await mount(t,countsFixture(),scope,({arguments:a})=>({...approved,domain:home,filters:{kind:a.kind,status:a.status}}));
  const total=frame.getByRole("row",{name:/^All records /});
  assert.equal(await total.getByRole("cell").last().getByRole("button").count(),0);
  await total.getByRole("button",{name:"Read 6 approved records in All records"}).click();
  await frame.getByLabel("Approval").waitFor();
  assert.deepEqual(requests[0].arguments,{...scope,origin:"google",kind:"all",status:"approved"});
  await frame.getByRole("button",{name:"Back to approval counts"}).click();
  assert.equal(await frame.getByRole("button",{name:"Back to records"}).count(),0);
});

test("inconsistent counts, unauthorized category routes and other revisions cannot replace the open inventory",async t=>{
  const changes=[
    c=>{c.revision=8;}, c=>{c.table=c.table.replace("kc_research","kc_other");}, c=>{c.origin="editorial_workspace";},
    c=>{c.definitions.pending=20;},c=>{c.categories.source.after_acceptance=8;},c=>{c.records.pending=-1;},
    c=>{c.read_category.arguments.project="other-project";},c=>{c.read_category.tool="write_catalog_record";},
    c=>{c.read_category.arguments.unknown=true;}
  ];
  const {frame}=await mount(t,{...first,domain:home,read_counts:countsRead},{reference:home.reference},()=>{
    const result=countsFixture(); changes.shift()(result); return result;
  });
  while (changes.length) {
    await frame.getByRole("button",{name:"View approval counts"}).click();
    await frame.getByRole("status").getByText(/selected|reconcile|does not match/).waitFor();
    assert.equal(await frame.getByRole("table").count(),0);
    assert.ok(await frame.getByRole("button",{name:"View approval counts"}).isEnabled());
  }
});

test("an empty Google revision renders zero totals without producing a fictitious category",async t=>{
  const empty={...countsFixture(),categories:{}}; empty.records=empty.definitions=empty.context=tally(0,0,0,0,0);
  const {frame}=await mount(t,empty,scope,()=>{throw Error("No records");},{theme:"dark"});
  assert.ok(await frame.getByText("No context records",{exact:true}).isVisible());
  assert.equal(await frame.getByRole("table").getByRole("button").count(),0);
  assert.equal(await frame.getByRole("table").getByRole("row").count(),2);
});
