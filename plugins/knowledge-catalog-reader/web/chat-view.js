// ChatGPT Desktop discovers WebMCP tools on the expanded app document. Tool
// callbacks close over that document, including its project and publication.
const schemas = {
  project: {type:"string", pattern:"^([a-z][a-z0-9-]{4,28}[a-z0-9]|[0-9]{6,30})$"},
  location: {type:"string", pattern:"^[a-z][a-z0-9-]{0,62}$"},
  query: {type:"string", maxLength:256},
  reference: {type:"string", minLength:1, maxLength:512, description:"Exact domain ID, title or reference. Defaults to the visible domain."},
  revision: {type:"integer", minimum:1},
  status: {enum:["approved","pending","all"]},
  content_key: {type:"string", pattern:"^topic/[a-z][a-z0-9-]{0,62}/analysis$", description:"Analysis key from the domain's records."},
  concept: {type:"string", minLength:1, maxLength:512, description:"Exact concept ID or label from the visible graph."},
};
const fields = {
  projects:["project","location"], directory:["project","location","query"],
  domain:["reference","revision"], records:["reference","revision","kind","status"],
  glossary:["reference","revision","status"], context:["reference","revision","status"], taxonomy:["reference","revision","status"],
  counts:["reference","revision"],
  assets:["reference","revision"], graph:["reference","revision","content_key","status"], concept:["concept"],
};

function validated(input, properties) {
  const allowed = fields[input?.view];
  if (!Object.hasOwn(fields, input?.view) || !Array.isArray(allowed)) throw Error("Choose a supported Reader view.");
  for (const [name,value] of Object.entries(input)) {
    if (name === "view") continue;
    if (!allowed.includes(name)) throw Error("The " + name + " field does not apply to the " + input.view + " view.");
    const schema = properties[name];
    const valid = schema.enum ? schema.enum.includes(value)
      : schema.type === "integer" ? Number.isSafeInteger(value) && value >= schema.minimum
      : typeof value === "string" && value.length >= (schema.minLength ?? 0) && value.length <= (schema.maxLength ?? 1024)
        && (!schema.pattern || new RegExp(schema.pattern).test(value));
    if (!valid) throw Error("Invalid Reader field: " + name);
  }
  return input;
}

export function registerReaderChat(app, inspect, navigate, kinds, discovered) {
  const properties = {view:{enum:Object.keys(fields)}, ...schemas, kind:{enum:kinds}};
  const tools = [{
    name:"inspect_reader_view", description:"Read the displayed project, region, domain, revision, filters and available choices in this open Reader panel.",
    inputSchema:{type:"object",properties:{},additionalProperties:false}, annotations:{readOnlyHint:true},
    execute:async () => JSON.stringify(inspect()),
  }, {
    name:"navigate_reader_view",
    description:"Change this already-open Reader panel in place. Use projects to choose a home, directory to browse a project, domain to open its exact reference, glossary/context/taxonomy for that category, records for other filters, counts or assets for inventory, graph for ontology analyses and concept to highlight a node. Use inspect_reader_view for exact references. This only changes what is displayed.",
    inputSchema:{type:"object",properties,required:["view"],additionalProperties:false},
    execute:async input => JSON.stringify(await navigate(validated(input, properties))),
  }];
  // Register the standard MCP Apps tools/list and tools/call handlers before
  // initialize. Both transports use the identical schemas and implementation.
  app.onlisttools = async () => {
    discovered();
    return {tools:tools.map(({execute,...definition}) => definition)};
  };
  app.oncalltool = async ({name,arguments:args}) => {
    const tool = tools.find(item => item.name === name);
    if (!tool) throw Error("Unknown Reader view tool.");
    try {
      return {content:[{type:"text",text:await tool.execute(args || {})}]};
    } catch (error) {
      return {isError:true,content:[{type:"text",text:String(error.message || error)}]};
    }
  };
  return async () => {
    const registry = document.modelContext;
    if (!registry?.registerTool) return false;
    await Promise.all(tools.map(tool => registry.registerTool(tool)));
    return true;
  };
}
