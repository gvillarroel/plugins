// Claude Code renders this pane with its own controls. Data comes from this plugin's Reader MCP server.
const PANE = "knowledge-catalog";
const PAGE_SIZE = 5;
const PROJECT = /^(?:[a-z][a-z0-9-]{4,28}[a-z0-9]|[0-9]{6,30})$/;
const LOCATION = /^[a-z][a-z0-9-]{0,62}$/;
const HELP = "Use /catalog to open the domain map. Use /catalog-project PROJECT_ID [LOCATION] to browse a Google project.";

interface Domain {
  id: string;
  project: string;
  location: string;
  reference: string;
  revision: number | null;
  state?: string;
  selected_publication?: { fingerprint: string };
}

function initialState() {
  return {
    draftProject: "", draftLocation: "", project: "", location: "",
    domains: [] as Domain[], offset: 0, next: null as number | null, total: 0,
    message: "Choose a GCP project.", selected: null as Domain | null, counts: [] as string[],
    generation: 0,
  };
}

async function read($, tool, args) {
  const connection = await $.mcp.connect("knowledge-catalog-reader");
  if (!connection.isConnected) throw new Error(connection.message || "Enable Knowledge Catalog Reader in /mcp.");
  const result = await $.mcp.call(connection.server, tool, { ...args, connection: "google" });
  const text = result.content?.find(block => block.type === "text")?.text || "";
  if (result.isError) throw new Error(text || "The Reader could not complete this request.");
  return result.structuredContent || JSON.parse(text);
}

function scopeError(project, location) {
  if (!PROJECT.test(project)) return "Enter a valid GCP project ID or project number.";
  if (location && !LOCATION.test(location)) return "Enter a Google Cloud location such as us-central1.";
  return "";
}

function formatCounts(data) {
  const rows = [
    ["All records", data.records], ["Definitions", data.definitions], ["Context", data.context],
    ["Glossary", data.categories?.glossary], ["Taxonomy", data.categories?.taxonomy],
    ["Ontology", data.categories?.ontology], ["Sources", data.categories?.source],
  ];
  return rows.map(([label, count]) =>
    `${label}: ${count?.approved ?? 0} approved · ${count?.pending ?? 0} pending`);
}

async function browse($, state, offset = null) {
  const generation = ++state.generation;
  // Navigation follows the displayed page until the user applies the edited fields.
  const project = offset == null ? state.draftProject.trim() : state.project;
  const location = offset == null ? state.draftLocation.trim() : state.location;
  offset = offset ?? 0;
  Object.assign(state, { project, location, offset, domains: [], selected: null, counts: [], next: null, total: 0 });
  state.message = scopeError(project, location);
  if (!state.message) {
    state.message = "Loading domains…";
    $.ui.invalidate("ui.render");
    try {
      const page = await read($, "find_catalog_domains", { project, ...(location ? { location } : {}), limit: PAGE_SIZE, offset });
      if (state.generation !== generation) return;
      if (!Array.isArray(page.domains) || page.domains.some(d =>
        (d.project !== project && d.project_number !== project) || (location && d.location !== location))) {
        throw new Error("The directory returned an unexpected project or location.");
      }
      Object.assign(state, { domains: page.domains, next: page.next_offset, total: page.total });
      state.message = page.total ? `Domains ${offset + 1}–${offset + page.domains.length} of ${page.total}` : "No domains found in this scope.";
      if (page.complete === false) state.message += " Discovery is incomplete.";
    } catch (error) {
      if (state.generation === generation) state.message = String(error.message || error).slice(0, 420);
    }
  }
  $.ui.invalidate("ui.render");
}

async function inspect($, state, domain) {
  if (!state.domains.includes(domain)) return;
  const generation = ++state.generation;
  state.selected = domain;
  state.counts = [];
  state.message = "Loading editorial counts…";
  $.ui.invalidate("ui.render");
  try {
    if (!Number.isInteger(domain.revision) || domain.state === "native_domain") {
      state.message = "This catalog domain has no published editorial revision.";
    } else {
      const fingerprint = domain.selected_publication?.fingerprint;
      const data = await read($, "get_catalog_counts", {
        project: domain.project, reference: domain.reference, revision: domain.revision,
        ...(fingerprint ? { expected_publication: fingerprint } : {}),
      });
      if (state.generation !== generation) return;
      if (data.state !== "catalog_counts" || !data.records) {
        state.message = data.message || "Counts are unavailable for this publication. Inspect its publication variants in Reader.";
      } else {
        if (data.domain?.reference !== domain.reference || data.revision !== domain.revision) {
          throw new Error("The response refers to a different domain or revision.");
        }
        state.message = `Revision ${domain.revision}`;
        state.counts = formatCounts(data);
      }
    }
  } catch (error) {
    if (state.generation === generation) state.message = String(error.message || error).slice(0, 420);
  }
  $.ui.invalidate("ui.render");
}

async function openPane($) {
  try {
    if ((await $.ui.open({ id: PANE, title: "Knowledge Catalog", focus: true }))?.isPlaced) return {};
  } catch {
    // Headless sessions and hosts that cannot place a pane still receive the real command receipt.
  }
  return { text: "Open Claude Desktop’s Code tab, an interactive Claude Code terminal or the Claude Code VS Code extension to display the native pane." };
}

export function register(on) {
  const state = initialState();
  on("session.start", async ($, event, next) => {
    Object.assign(state, initialState(), { generation: state.generation + 1 });
    await $.command.register({ name: "catalog", description: "Open the native Knowledge Catalog domain map" });
    await $.command.register({ name: "catalog-project", description: "Select a GCP project for Knowledge Catalog", argumentHint: "[PROJECT_ID] [LOCATION]" });
    return next(event);
  });
  on("command.run", { command: "catalog" }, async ($, event) => {
    if (event.args?.trim()) return { text: HELP };
    return await openPane($);
  });
  on("command.run", { command: "catalog-project" }, async ($, event) => {
    const args = event.args?.trim();
    if (!args) return await openPane($);
    const [project, location = "", extra] = args.split(/\s+/);
    const error = scopeError(project, location);
    if (extra || error) return { text: error || HELP };
    state.draftProject = project;
    state.draftLocation = location;
    const placement = await openPane($);
    await browse($, state);
    if (!placement.text) return {};
    const rows = state.domains.map(d => `${d.id} · ${d.location}`);
    return { text: [placement.text, project, state.message, ...rows].join("\n") };
  });
  on("ui.render", { component: "Pane" }, ($, event, next) => {
    if (event.requestId !== PANE || !["terminal", "desktop", "vscode"].includes(event.surface)) return next(event);
    const { Box, Text, Input, Button } = $.ui.resolve(event);
    const children = [
      Input({ key: "project", label: "GCP project", placeholder: "Project ID or number", value: state.draftProject,
        onInput: value => { state.draftProject = value; },
        onSubmit: value => { state.draftProject = value; return browse($, state); } }),
      Input({ key: "location", label: "Location", placeholder: "Optional", value: state.draftLocation,
        onInput: value => { state.draftLocation = value; },
        onSubmit: value => { state.draftLocation = value; return browse($, state); } }),
      Button({ key: "browse", children: "Browse domains", onPress: () => browse($, state) }),
    ];
    if (state.project) children.push(Text({ bold: true, children: [state.project, state.location].filter(Boolean).join(" · ") }));
    for (const [index, domain] of state.domains.entries()) {
      children.push(Box({ flexDirection: "row", children: [
        Text({ dimColor: true, children: `${index === state.domains.length - 1 ? "└" : "├"}─ hosts → ` }),
        Button({ key: `domain-${index}`, children: `${domain.id} · ${domain.location}`, onPress: () => inspect($, state, domain) }),
      ] }));
    }
    if (state.offset > 0) children.push(Button({ key: "previous", children: "Previous domains", onPress: () => browse($, state, state.offset - PAGE_SIZE) }));
    if (state.next != null) children.push(Button({ key: "next", children: "More domains", onPress: () => browse($, state, state.next) }));
    if (state.selected) children.push(Text({ bold: true, children: state.selected.id }));
    children.push(Text({ children: state.message }));
    for (const line of state.counts) children.push(Text({ children: line }));
    children.push(Button({ key: "close", children: "Close", onPress: async () => { await $.ui.close({ id: PANE }); } }));
    return Box({ flexDirection: "column", children });
  });
}
