import { read, scopeOf } from "./reader";
import { emptyOntology } from "./ontology";
import { emptyRecords } from "./records";
import { PROJECT_ID } from "./projects";

export const PAGE_SIZE = 5;
export const NAME = /^[a-z][a-z0-9-]{0,62}$/;

export function scopeError(project, location) {
  if (!PROJECT_ID.test(project)) return "Enter a valid GCP project ID or project number.";
  if (location && !NAME.test(location)) return "Enter a Google Cloud location such as us-central1.";
  return "";
}

function formatCounts(data) {
  const rows = [
    ["All records", data.records], ["Definitions", data.definitions], ["Context-related records", data.context],
    ["Context entries", data.categories?.context],
    ["Glossary", data.categories?.glossary], ["Taxonomy", data.categories?.taxonomy],
    ["Ontology", data.categories?.ontology], ["Sources", data.categories?.source],
  ];
  return rows.map(([label, count]) =>
    `${label}: ${count?.approved ?? 0} approved · ${count?.pending ?? 0} pending`);
}

export async function browse($, state, offset = null, query = "") {
  const generation = ++state.generation;
  // Navigation follows the displayed page until the user applies the edited fields.
  const project = offset == null ? state.draftProject.trim() : state.project;
  const location = offset == null ? state.draftLocation.trim() : state.location;
  query = offset == null ? query : state.query;
  offset = offset ?? 0;
  Object.assign(state, { project, location, query, offset, domains: [], selected: null, counts: [], next: null, total: 0, complete: false,
    ontology: emptyOntology(), records: emptyRecords() });
  state.message = scopeError(project, location);
  if (!state.message) {
    state.message = "Loading domains…";
    $.ui.invalidate("ui.render");
    try {
      const page = await read($, "find_catalog_domains", { project, ...(location ? { location } : {}), ...(query ? { query } : {}), limit: PAGE_SIZE, offset });
      if (state.generation !== generation) return;
      if (!Array.isArray(page.domains) || page.domains.some(d =>
        (d.project !== project && d.project_number !== project) || (location && d.location !== location))) {
        throw new Error("The directory returned an unexpected project or location.");
      }
      Object.assign(state, { domains: page.domains, next: page.next_offset, total: page.total, complete: page.complete !== false });
      state.message = page.total ? `Domains ${offset + 1}–${offset + page.domains.length} of ${page.total}` : "No domains found in this scope.";
      if (page.complete === false) state.message += " Discovery is incomplete.";
      $.ui.invalidate("ui.render");
      return true;
    } catch (error) {
      if (state.generation === generation) state.message = String(error.message || error).slice(0, 420);
    }
  }
  $.ui.invalidate("ui.render");
  return false;
}

export async function inspect($, state, domain) {
  if (!state.domains.includes(domain)) return;
  const generation = ++state.generation;
  state.selected = domain;
  state.ontology = emptyOntology();
  state.records = emptyRecords();
  state.counts = [];
  state.message = "Loading editorial counts…";
  $.ui.invalidate("ui.render");
  try {
    if (!Number.isInteger(domain.revision) || domain.state === "native_domain") {
      state.message = "This catalog domain has no published editorial revision.";
    } else {
      const data = await read($, "get_catalog_counts", scopeOf(domain));
      if (state.generation !== generation) return;
      if (data.state !== "catalog_counts" || !data.records) {
        state.message = data.message || "Counts are unavailable for this publication. Inspect its publication variants in Reader.";
      } else {
        const fingerprint = domain.selected_publication?.fingerprint;
        if (data.domain?.reference !== domain.reference || data.revision !== domain.revision
            || (fingerprint && data.domain?.selected_publication?.fingerprint !== fingerprint)) {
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
