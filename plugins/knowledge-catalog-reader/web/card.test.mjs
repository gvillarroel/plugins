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
