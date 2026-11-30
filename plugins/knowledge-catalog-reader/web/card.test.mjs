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
    window.mount = async (html, args, state, theme, canOpen) => {
      const frame = document.querySelector("iframe");
      const bridge = new AppBridge(null, {name:"Reader QA", version:"1.0"}, {serverTools:{},...(canOpen ? {openLinks:{}} : {})},
        {hostContext:{theme,displayMode:"inline",availableDisplayModes:["inline"]}});
      bridge.oncalltool = async params => window.callReader(params);
      bridge.onopenlink = async ({url}) => { await window.openExternal(url); return {}; };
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

async function mount(t, state, args, handler, {width=680,theme="light",open=true}={}) {
  const page=await browser.newPage({viewport:{width,height:840}});
  t.after(()=>page.close());
  const requests=[], urls=[];
  await page.exposeFunction("callReader",async params => {
    requests.push(params);
    try { return {content:[],structuredContent:await handler(params)}; }
    catch (err) { return {isError:true,content:[{type:"text",text:String(err.message)}]}; }
  });
  await page.exposeFunction("openExternal",url=>urls.push(url));
  await page.route("https://reader.test/",route=>route.fulfill({contentType:"text/html",body:
    '<!doctype html><style>*{box-sizing:border-box}body{margin:0}iframe{width:100%;height:820px;border:0}</style><iframe title="Reader" sandbox="allow-scripts"></iframe>'}));
  await page.goto("https://reader.test/");
  await page.addScriptTag({content:hostJs});
  await page.evaluate(p=>window.mount(...p),[html,args,state,theme,open]);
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

test("read a Google definition in its row with the approval and project that produced it", async t=>{
  const definition = {...entry,content_key:"topic/research/concept/observation",label:"Observation",category:"concept"};
  let calls=0;
  const {frame,requests}=await mount(t,{...first,domain:home,records:[definition]},{reference:home.reference},({name,arguments:a})=>{
    assert.equal(name,"read_catalog_record");
    return {state:"ready",domain:home,revision:7,origin:"google_snapshot",approval_status:"pending",content_key:a.content_key,
      label:definition.label,category:calls++===0 ? "wrong" : "concept",description:"An event recorded at its source.",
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
