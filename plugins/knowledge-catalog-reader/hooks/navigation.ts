import { NAME, browse, inspect, scopeError } from "./directory";
import { emptyOntology, loadAnalyses } from "./ontology";
import { emptyRecords, loadPage } from "./records";
import { emptyProjects, loadProjects, projectLabel } from "./projects";

export const PANE = "knowledge-catalog";
const TOOL = "navigate_catalog";
const SECTIONS = ["overview", "ontology", "sources", "glossary", "taxonomy", "context"];
const STATUSES = ["approved", "pending"];
const HELP = [
  "/catalog project [PROJECT_ID] [LOCATION]",
  "/catalog open PROJECT_ID LOCATION DOMAIN_ID [SECTION] [approved|pending]",
  "/catalog domain DOMAIN_ID [SECTION] [approved|pending]",
  "/catalog view SECTION [approved|pending]",
  "Sections: " + SECTIONS.join(", ") + ".",
].join("\n");
const SUPERSEDED = "A newer navigation replaced this request.";

interface Route { project?: string; location?: string; domain?: string; section?: string; status?: string }

function parse(args): Route | null {
  const [action, ...parts] = args ? args.trim().split(/\s+/) : ["project"];
  const [a, b, c, d, e] = parts;
  switch (action) {
    case "project": return parts.length <= 2 ? { project: a, location: b } : null;
    case "open": return c && parts.length <= 5 ? { project: a, location: b, domain: c, section: d, status: e } : null;
    case "domain": return a && parts.length <= 3 ? { domain: a, section: b, status: c } : null;
    case "view": return a && parts.length <= 2 ? { section: a, status: b } : null;
    default: return null;
  }
}

async function openPane($, focus) {
  try {
    if ((await $.ui.open({ id: PANE, title: "Knowledge Catalog", focus }))?.isPlaced) return "";
  } catch {
    // Headless sessions can still read the scoped result in the conversation.
  }
  return "Open Claude Desktop’s Code tab, an interactive Claude Code terminal or the Claude Code VS Code extension. Type /catalog in the main prompt to display the native pane.";
}

function validate(route, state) {
  const { project, location, domain, section, status } = route;
  if (Object.values(route).some(v => v !== undefined && (typeof v !== "string" || !v.length))) return HELP;
  if (project || location || domain) {
    if (!project && !state.project) return "Choose a project first with /catalog project PROJECT_ID [LOCATION].";
    const invalid = scopeError(project || state.project, location);
    if (invalid) return invalid;
  }
  if (domain && !NAME.test(domain)) return "Use the exact catalog domain ID.";
  if (section && !SECTIONS.includes(section)) return HELP;
  if (status && (!STATUSES.includes(status) || !section || section === "overview")) return "Choose an approval filter with an ontology or records section.\n" + HELP;
  if (section && !domain && (project || location || !state.selected)) return "Select a domain with /catalog open PROJECT_ID LOCATION DOMAIN_ID [SECTION] [approved|pending].";
  return "";
}

async function showSection($, state, section, status) {
  const domain = state.selected;
  state.ontology = emptyOntology();
  state.records = emptyRecords();
  $.ui.invalidate("ui.render");
  if (section === "overview" || domain.state === "native_domain" || !Number.isInteger(domain.revision) || domain.revision <= 0) {
    return [state.message, ...state.counts].join("\n");
  }
  if (section === "ontology") {
    const view = state.ontology;
    await loadAnalyses($, state, status);
    if (view !== state.ontology || view.status !== status) return SUPERSEDED;
    if (view.graph) return `${status} ontology · ${view.graph.nodes.length} concepts · ${view.graph.edges.length} relationships`;
    return [view.message, ...view.analyses.map(row => row.label || row.content_key)].filter(Boolean).join("\n");
  }
  const view = state.records;
  await loadPage($, state, section === "sources" ? "source" : section, status);
  if (view !== state.records || view.status !== status) return SUPERSEDED;
  return [view.message, ...view.rows.map(row => row.label)].join("\n");
}

async function navigate($, state, route: Route, fromModel = false) {
  const error = validate(route, state);
  if (error) return error;
  const seq = ++state.sequence;
  const placement = openPane($, !fromModel);
  // An older read or placement must never claim another request's selection.
  async function receipt(text) {
    const fallback = await placement;
    if (state.sequence !== seq) return SUPERSEDED;
    if (!fallback && !fromModel && !route.domain && !route.section) return "";
    return [fallback, text].filter(Boolean).join("\n");
  }
  if (!route.project && !route.location && !route.domain && !route.section) {
    await loadProjects($, state);
    return receipt([...state.projects.rows.map(projectLabel), state.projects.message,
      state.projects.next ? "More projects are available in the native pane." : "",
      "Use /catalog project PROJECT_ID [LOCATION] to browse domains."].filter(Boolean).join("\n"));
  }
  if (route.project || route.location || route.domain) {
    state.draftLocation = route.location || (route.project ? "" : state.location);
    state.draftProject = route.project || state.project;
    state.projects = emptyProjects();
    const generation = state.generation + 1;
    const ready = await browse($, state, null, route.domain ? "@" + route.domain : "");
    if (state.generation !== generation || state.sequence !== seq) return SUPERSEDED;
    if (!ready || !route.domain) return receipt([state.project, state.message, ...state.domains.map(d => `${d.id} · ${d.location}`)].join("\n"));
    if (!state.complete && !state.location) {
      state.message = "Domain discovery is incomplete. Specify its location with /catalog open PROJECT_ID LOCATION DOMAIN_ID.";
      $.ui.invalidate("ui.render");
      return receipt(state.message);
    }
    const matches = state.domains.filter(d => d.id === route.domain);
    if (matches.length !== 1 || (state.next != null && matches.length === state.domains.length)) {
      state.message = matches.length ? "Several domains match this ID. Choose its location and publication in the pane."
        : `No exact match for ${route.domain} in this scope. ${state.message}`;
      $.ui.invalidate("ui.render");
      return receipt(state.message);
    }
    const domain = matches[0];
    const group = domain.state === "native_domain" ? "dataDomains" : "domains";
    if (domain.reference !== `kc-domain://projects/${domain.project}/locations/${domain.location}/${group}/${domain.id}`) {
      state.message = "The directory returned a domain reference outside the selected scope.";
      state.domains = [];
      $.ui.invalidate("ui.render");
      return receipt(state.message);
    }
    await inspect($, state, domain);
    if (state.sequence !== seq || state.selected !== domain || state.generation !== generation + 1) return SUPERSEDED;
  }
  const domain = state.selected;
  const section = route.section || "overview";
  const summary = await showSection($, state, section, route.status || "approved");
  if (state.selected !== domain || summary === SUPERSEDED) return SUPERSEDED;
  return receipt([domain.reference, section, summary].filter(Boolean).join("\n"));
}

export function registerNavigation(on, state, reset) {
  on("session.start", async ($, event, next) => {
    reset();
    await $.tool.register({ name: TOOL, description: "Show or change the native Knowledge Catalog Reader pane in this conversation. Use when asked to display or switch project, domain, ontology graph or records. Empty input lists accessible projects. With only a section, reuse the selected domain. Supply a location to disambiguate a domain. Results are read-only; approval defaults to approved.", isDeferred: false,
      inputSchema: { type: "object", additionalProperties: false, properties: {
        project: { type: "string", description: "GCP project ID or number" }, location: { type: "string", description: "Google Cloud location" },
        domain: { type: "string", description: "Exact domain ID" }, section: { type: "string", enum: SECTIONS },
        status: { type: "string", enum: STATUSES },
      } } });
    await $.command.register({ name: "catalog", description: "Open or navigate the native Knowledge Catalog domain map",
      argumentHint: "[project | open PROJECT LOCATION DOMAIN [SECTION] [STATUS] | domain DOMAIN | view SECTION [STATUS]]" });
    return next(event);
  });
  on("command.run", { command: "catalog" }, async ($, event) => {
    const route = parse(event.args?.trim());
    const text = route ? await navigate($, state, route) : HELP;
    return text ? { text } : {};
  });
  on("tool.call", { tool: "mcp__knowledge-catalog-reader__navigate_catalog" }, async ($, event) => {
    const { project, location, domain, section, status } = event;
    const result = await navigate($, state, { project, location, domain, section, status }, true)
      .catch(() => "Claude could not complete navigation. Type /catalog to open the Reader pane and retry.");
    return { result };
  });
}
