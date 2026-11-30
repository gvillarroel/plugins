import { read, scopeOf } from "./reader";

const PAGE = 4;
const CONCEPTS = 8;

export function emptyOntology() {
  return { open: false, status: "approved", message: "", analyses: [], offset: 0, next: null,
    graph: null, activeId: "", conceptPage: 0, edgePage: 0, generation: 0 };
}

function inScope(result, domain) {
  const fingerprint = domain.selected_publication?.fingerprint;
  return result.origin === "google_snapshot" && result.revision === domain.revision
    && result.domain?.reference === domain.reference && result.domain?.project === domain.project
    && result.domain?.location === domain.location && result.domain?.id === domain.id
    && (!fingerprint || result.domain?.selected_publication?.fingerprint === fingerprint);
}

export async function loadAnalyses($, state, status, offset = 0) {
  const view = state.ontology, domain = state.selected;
  const generation = ++view.generation;
  Object.assign(view, { open: true, status, offset, next: null, analyses: [], graph: null, message: "Loading analyses…" });
  $.ui.invalidate("ui.render");
  try {
    const data = await read($, "get_domain_consumption", {
      ...scopeOf(domain), kind: "analysis", origin: "google", status, limit: PAGE, offset,
    });
    if (state.ontology !== view || generation !== view.generation) return;
    if (data.state !== "ready") throw new Error(data.message || "The selected publication is unavailable.");
    if (!inScope(data, domain) || data.filters?.kind !== "analysis" || data.filters?.status !== status
        || data.offset !== offset || data.limit !== PAGE || !Array.isArray(data.records)
        || data.records.some(row => row.category !== "analysis" || row.approval_status !== status
           || !/^topic\/[a-z][a-z0-9-]{0,62}\/analysis$/.test(row.content_key))) {
      throw new Error("The analyses do not match this domain, revision or approval filter.");
    }
    view.analyses = data.records;
    view.next = data.next_offset;
    view.message = data.total ? "" : `No ${status} ontology analyses in this revision.`;
    if (data.total === 1 && data.records[0]?.read_graph) {
      await loadGraph($, state, data.records[0]);
    }
  } catch (error) {
    if (state.ontology === view && generation === view.generation) view.message = String(error.message || error).slice(0, 420);
  }
  $.ui.invalidate("ui.render");
}

function graphData(data, domain, record, status) {
  if (!inScope(data, domain) || data.content_key !== record.content_key
      || data.approval_scope !== "analysis_record" || data.approval_status !== status || data.status !== status) {
    throw new Error("The ontology does not match the selected analysis.");
  }
  if (data.state === "graph_unavailable") throw new Error(`No graph is available for this analysis (${data.reason}).`);
  const graph = data.graph, topic = record.content_key.split("/")[1];
  if (data.state !== "ontology_graph" || graph?.domain_id !== domain.id || graph.topic_id !== topic
      || data.topic_id !== topic || !Array.isArray(graph.nodes) || !Array.isArray(graph.edges)) {
    throw new Error("The graph refers to another domain or topic.");
  }
  const byId = new Map(graph.nodes.map(node => [node.id, node]));
  if (byId.size !== graph.nodes.length || !byId.size || graph.nodes.some(node => !node.id || !node.label)
      || graph.edges.some(edge => !byId.has(edge.from_id) || !byId.has(edge.to_id) || !edge.predicate)) {
    throw new Error("The published ontology contains an invalid node or relationship.");
  }
  return { nodes: graph.nodes, edges: graph.edges, byId, topic };
}

async function loadGraph($, state, record) {
  const view = state.ontology, domain = state.selected;
  if (!view.analyses.includes(record) || !record.read_graph) return;
  const generation = ++view.generation;
  Object.assign(view, { graph: null, message: "Loading ontology…", activeId: "", conceptPage: 0, edgePage: 0 });
  $.ui.invalidate("ui.render");
  try {
    // Keep the server, method, Google home and approval state local to this selection.
    const nodes = [], edges = [];
    let offset = 0, pin = "", nodeCount = 0, edgeCount = 0;
    while (true) {
      const data = await read($, "read_catalog_graph", { ...scopeOf(domain), origin: "google", status: view.status,
        content_key: record.content_key, projection: "pane", offset });
      if (state.ontology !== view || generation !== view.generation) return;
      if (data.state !== "ontology_graph") {
        graphData(data, domain, record, view.status);
        break;
      }
      if (!inScope(data, domain) || data.status !== view.status || data.approval_status !== view.status
          || data.approval_scope !== "analysis_record" || data.content_key !== record.content_key
          || data.topic_id !== record.content_key.split("/")[1] || data.graph?.domain_id !== domain.id
          || data.graph?.topic_id !== data.topic_id) throw new Error("The ontology does not match the selected analysis.");
      const page = data.projection;
      if (!Array.isArray(data.graph.nodes) || !Array.isArray(data.graph.edges) || page?.kind !== "pane"
          || page.offset !== offset || !/^[0-9a-f]{64}$/.test(page.sha256)
          || !Number.isSafeInteger(page.node_count) || page.node_count < 1
          || !Number.isSafeInteger(page.edge_count) || page.edge_count < 1
          || (offset && (pin !== page.sha256 || nodeCount !== page.node_count || edgeCount !== page.edge_count))) {
        throw new Error("The ontology pages do not match the verified analysis.");
      }
      pin = page.sha256; nodeCount = page.node_count; edgeCount = page.edge_count;
      nodes.push(...data.graph.nodes); edges.push(...data.graph.edges);
      const end = nodes.length + edges.length;
      if (end <= offset || nodes.length > nodeCount || edges.length > edgeCount
          || page.next_offset !== (end < nodeCount + edgeCount ? end : null)) throw new Error("Invalid ontology page boundaries.");
      if (page.next_offset == null) {
        view.graph = graphData({ ...data, graph: { ...data.graph, nodes, edges } }, domain, record, view.status);
        break;
      }
      offset = page.next_offset;
    }
    view.activeId = view.graph.nodes[0].id;
    view.message = "";
  } catch (error) {
    if (state.ontology === view && generation === view.generation) view.message = String(error.message || error).slice(0, 420);
  }
  $.ui.invalidate("ui.render");
}

function xml(label, limit) {
  const text = label.length > limit ? label.slice(0, limit - 1) + "…" : label;
  return text.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;").replace(/'/g, "&apos;");
}

function neighborhoodSvg(node, edges, graph) {
  // Render a bounded, directed neighborhood. The controls below retain full names and keyboard navigation.
  const h = 12 + edges.length * 48;
  const cy = h / 2;
  const box = (x, y, w, label, accent) => `<rect x="${x}" y="${y-14}" width="${w}" height="28" rx="7" fill="${accent ? "#fff1f2" : "#f5f6f7"}" stroke="${accent ? "#981b38" : "#52606a"}"/><text x="${x+w/2}" y="${y+4}" text-anchor="middle" fill="#182531">${label}</text>`;
  const rows = edges.map((edge, index) => {
    const outgoing = edge.from_id === node.id, peer = graph.byId.get(outgoing ? edge.to_id : edge.from_id);
    const y = 28 + index * 48;
    const port = cy + (index - (edges.length-1)/2) * 5;
    const d = outgoing ? `M136 ${port} L176 ${y} H309` : `M309 ${y} H176 L136 ${port}`;
    return `<path d="${d}" fill="none" stroke="#52606a" marker-end="url(#arrow)"/><text x="242" y="${y-5}" text-anchor="middle" fill="#344552">${xml(edge.predicate, 22)}</text>`
      + box(313, y, 132, xml(peer.label, 19), false);
  });
  return `<svg xmlns="http://www.w3.org/2000/svg" width="450" height="${h}" viewBox="0 0 450 ${h}" font-family="sans-serif" font-size="11"><rect width="450" height="${h}" fill="white"/><defs><marker id="arrow" markerWidth="8" markerHeight="8" refX="7" refY="4" orient="auto"><path d="M0 0 L8 4 L0 8 Z" fill="#52606a"/></marker></defs>${box(4, cy, 128, xml(node.label, 19), true)}${rows.join("")}</svg>`;
}

export function ontologyControls($, event, state) {
  const { Text, Button, Select, Svg } = $.ui.resolve(event);
  const view = state.ontology;
  if (!view.open) return [Button({ key: "ontology-open", children: "Open ontology graph", onPress: () => loadAnalyses($, state, "approved") })];
  const controls = [Text({ bold: true, children: "Ontology graph" }),
    Select({ key: "ontology-status", label: "Analysis status", value: view.status,
      options: [{ value: "approved", label: "Approved" }, { value: "pending", label: "Pending" }],
      onSelect: status => { if (status === "approved" || status === "pending") return loadAnalyses($, state, status); } })];
  if (view.message) controls.push(Text({ children: view.message }));
  if (view.analyses.length > 1 || !view.graph) {
    for (const [i, row] of view.analyses.entries()) {
      controls.push(row.read_graph ? Button({ key: "analysis-" + i, children: row.label || row.content_key, onPress: () => loadGraph($, state, row) })
        : Text({ children: `${row.label || row.content_key} · No graph in this record` }));
    }
  }
  if (view.offset > 0) controls.push(Button({ key: "previous-analyses", children: "Previous analyses", onPress: () => loadAnalyses($, state, view.status, view.offset-PAGE) }));
  if (view.next != null) controls.push(Button({ key: "next-analyses", children: "More analyses", onPress: () => loadAnalyses($, state, view.status, view.next) }));
  const graph = view.graph;
  if (graph) {
    const node = graph.byId.get(view.activeId);
    const incident = graph.edges.filter(edge => edge.from_id === node.id || edge.to_id === node.id);
    const visible = incident.slice(view.edgePage, view.edgePage + PAGE);
    controls.push(Text({ children: `${graph.topic} · ${graph.nodes.length} concepts · ${graph.edges.length} relationships` }));
    const options = graph.nodes.slice(view.conceptPage, view.conceptPage+CONCEPTS).map(n => ({ value: n.id, label: n.label }));
    controls.push(Select({ key: "active-concept", label: "Concept", options, value: node.id, onSelect: id => {
      if (!graph.byId.has(id)) return;
      view.activeId = id;
      view.edgePage = 0;
      $.ui.invalidate("ui.render");
    } }));
    if (graph.nodes.length > CONCEPTS) {
      for (const [key, label, offset] of [["previous-concepts","Previous concepts",-CONCEPTS],["more-concepts","More concepts",CONCEPTS]] as const) {
        const start = view.conceptPage + offset;
        if (start >= 0 && start < graph.nodes.length) controls.push(Button({ key, children: label, onPress: () => {
          view.conceptPage = start; view.activeId = graph.nodes[start].id; view.edgePage = 0; $.ui.invalidate("ui.render");
        } }));
      }
    }
    controls.push(Text({ children: node.definition }));
    if (event.surface !== "terminal" && visible.length) {
      controls.push(Svg({ source: neighborhoodSvg(node, visible, graph), alt: `Directed relationships for ${node.label}` }));
    }
    for (const [index, edge] of visible.entries()) {
      const from = graph.byId.get(edge.from_id), to = graph.byId.get(edge.to_id);
      const peer = from.id === node.id ? to : from;
      controls.push(Button({ key: "relationship-" + index, children: `${from.label} — ${edge.predicate} → ${to.label}`, onPress: () => {
        view.activeId = peer.id;
        view.conceptPage = Math.floor(graph.nodes.findIndex(n => n.id === peer.id) / CONCEPTS) * CONCEPTS;
        view.edgePage = 0; $.ui.invalidate("ui.render");
      } }));
    }
    for (const [key, label, offset] of [["previous-edges","Previous relationships",-PAGE],["more-edges","More relationships",PAGE]] as const) {
      const start = view.edgePage + offset;
      if (start >= 0 && start < incident.length) controls.push(Button({ key, children: label, onPress: () => {
        view.edgePage = start; $.ui.invalidate("ui.render");
      } }));
    }
  }
  controls.push(Button({ key: "close-ontology", children: "Close graph", onPress: () => {
    state.ontology = emptyOntology(); $.ui.invalidate("ui.render");
  } }));
  return controls;
}
