import { z } from "zod";

const project = z.string().regex(/^(?:[a-z][a-z0-9-]{4,28}[a-z0-9]|[0-9]{6,30})$/);
const id = z.string().regex(/^[a-z][a-z0-9-]{0,62}$/);
const navigate = z.strictObject({
  view: z.enum(["directory","projects","list","evidence","domain","sources","glossary","ontology","taxonomy",
    "context","evaluations","operators","governance","capabilities","ontology_graph","catalogued_graph"]),
  domain_id: id.optional().describe("Exact domain in this panel's current project and location."),
  project: project.optional().describe("Directory or list scope. Omit for all projects."),
  location: z.string().regex(/^[a-z][a-z0-9-]{0,62}$/).optional(),
  topic_id: id.optional(),
  concept_id: z.string().min(1).max(256).optional(),
});
export function registerCuratorChat(app) {
  // Both registries bind closures to this particular mounted application document.
  let controls;
  const tools = [
    ["inspect_curator_view", "Read the visible Curator project, domain, revision, section and graph selection in this panel.", z.strictObject({}), () => controls.inspect()],
    ["navigate_curator_view", "Navigate this existing Curator panel in place. Use directory or list with optional project and location, projects for the project picker, or a domain section or ontology graph. Omit domain_id to use the domain displayed in this panel. This changes only the view.", navigate, input => controls.navigate(input)],
  ];
  for (const [name, description, schema, execute] of tools) {
    async function run(input) {
      if (!controls) throw Error("This Curator panel is loading.");
      return execute(schema.parse(input));
    }
    app.registerTool(name, { description, inputSchema:schema, annotations:{readOnlyHint:true} }, async input => {
      try {
        const result = await run(input);
        return {content:[{type:"text", text:JSON.stringify(result)}], structuredContent:result};
      } catch (error) {
        return {isError:true, content:[{type:"text", text:error.message}]};
      }
    });
    if (typeof document.modelContext?.registerTool === "function") {
      // A host may provide only one protocol. A rejected extension leaves the MCP route available.
      try {
        Promise.resolve(document.modelContext.registerTool({name, description, inputSchema:z.toJSONSchema(schema),
          annotations:{readOnlyHint:true}, execute:async input => JSON.stringify(await run(input))})).catch(() => {});
      } catch {}
    }
  }
  return handlers => { controls = handlers; };
}
