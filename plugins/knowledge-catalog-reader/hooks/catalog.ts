// Claude Code renders this pane with its own controls. Data comes from this plugin's Reader MCP server.
import { PAGE_SIZE, browse, inspect } from "./directory";
import { emptyOntology, ontologyControls } from "./ontology";
import { emptyRecords, recordControls } from "./records";
import { emptyProjects, projectControls } from "./projects";
import { PANE, registerNavigation } from "./navigation";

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
    domains: [] as Domain[], query: "", offset: 0, next: null as number | null, total: 0, complete: false,
    message: "Choose a GCP project.", selected: null as Domain | null, counts: [] as string[],
    generation: 0, sequence: 0, projects: emptyProjects(), ontology: emptyOntology(), records: emptyRecords(),
  };
}

export function register(on) {
  const state = initialState();
  registerNavigation(on, state, () =>
    Object.assign(state, initialState(), { generation: state.generation + 1, sequence: state.sequence + 1 }));
  on("ui.render", { component: "Pane" }, ($, event, next) => {
    if (event.requestId !== PANE || !["terminal", "desktop", "vscode"].includes(event.surface)) return next(event);
    const { Box, Text, Input, Button } = $.ui.resolve(event);
    const children = [
      ...projectControls($, event, state, id => { state.draftProject = id; return browse($, state); }),
      Input({ key: "project", label: "Project ID or number", placeholder: "Enter a project manually", value: state.draftProject,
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
        Button({ key: `domain-${index}`, children: `${domain.id} · ${domain.location}${domain.state === "native_domain" ? " · Native domain" : ""}`,
          onPress: () => inspect($, state, domain) }),
      ] }));
    }
    if (state.offset > 0) children.push(Button({ key: "previous", children: "Previous domains", onPress: () => browse($, state, state.offset - PAGE_SIZE) }));
    if (state.next != null) children.push(Button({ key: "next", children: "More domains", onPress: () => browse($, state, state.next) }));
    if (state.selected) children.push(Text({ bold: true, children: state.selected.id }));
    children.push(Text({ children: state.message }));
    for (const line of state.counts) children.push(Text({ children: line }));
    if (state.selected && state.selected.state !== "native_domain" && Number.isInteger(state.selected.revision) && state.selected.revision > 0) {
      children.push(...ontologyControls($, event, state), ...recordControls($, event, state));
    }
    children.push(Button({ key: "close", children: "Close", onPress: async () => {
      state.projects = emptyProjects();
      await $.ui.close({ id: PANE });
    } }));
    return Box({ flexDirection: "column", children });
  });
}
