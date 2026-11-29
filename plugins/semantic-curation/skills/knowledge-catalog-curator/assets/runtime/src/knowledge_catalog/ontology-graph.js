/* The native MCP App and its source inspector share this offline graph renderer. */
window.KCOntologyGraph = (() => {
  "use strict";
  const ns = "http://www.w3.org/2000/svg";
  const svg = (name, attrs = {}, text) => {
    const e = document.createElementNS(ns, name);
    for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, v);
    if (text != null) e.textContent = text;
    return e;
  };
  const html = (name, cls, text) => {
    const e = document.createElement(name);
    if (cls) e.className = cls;
    if (text != null) e.textContent = text;
    return e;
  };
  const button = (text, run, label) => {
    const b = html("button", "button", text);
    b.type = "button"; b.addEventListener("click", run);
    if (label) { b.setAttribute("aria-label", label); b.title = label; }
    return b;
  };
  const count = (n, word) => n + " " + word + (n === 1 ? "" : "s");
  const predicateLabel = id => id.replace(/[_-]/g, " ");
  const omissionReasons = {
    scoped_canonical_relations_only: "The evidence describes a particular implementation. A reusable relationship still needs review.",
    source_relations_only: "Source documents record relationships. Their mappings to the domain ontology still need review.",
    no_recorded_relation: "No relationship to another concept has been recorded.",
    no_supported_neighbor: "The recorded relationships do not establish a supported connection to another concept.",
    schema_review_required: "The concept's role in the reusable ontology still needs review.",
  };
  const between = (n, low, high) => Math.min(high, Math.max(low, n));
  const byLabel = (a, b) => a.label.localeCompare(b.label) || a.id.localeCompare(b.id);
  const cited = row => typeof row?.source_id === "string" && row.source_id.trim() &&
    typeof row.locator === "string" && row.locator.trim() && typeof row.quote === "string" && row.quote.trim();
  function hasEvidence(edge) {
    if (Object.hasOwn(edge, "evidence_count")) return Number.isInteger(edge.evidence_count) && edge.evidence_count > 0;
    return cited(edge) || (Array.isArray(edge.evidence) && edge.evidence.some(cited));
  }

  function verifyGroups(rows, inventory, supported) {
    const {graphlib} = window.KCGraphLayout;
    const graph = new graphlib.Graph({multigraph:true});
    for (const e of supported) if (e.from_id !== e.to_id) graph.setEdge(e.from_id,e.to_id,{},e.predicate);
    const components = new Map(graphlib.alg.components(graph).map(ids => {
      ids.sort();
      return [ids[0],ids];
    }));
    const groups = new Map();
    for (const row of rows) {
      const ids = components.get(row.anchor_id), r = row.representative;
      if (!ids || groups.has(row.anchor_id) || !Array.isArray(row.node_ids) || row.node_count !== ids.length ||
          row.node_ids.length !== ids.length || ids.some((id,i)=>row.node_ids[i]!==id) ||
          row.edge_count !== ids.reduce((n,id)=>n+graph.outEdges(id).length,0) ||
          !r || !ids.includes(r.from_id) || !graph.hasEdge(r.from_id,r.to_id,r.predicate) ||
          r.from_label !== inventory.get(r.from_id)?.label || r.to_label !== inventory.get(r.to_id)?.label)
        throw Error("The connected groups do not match the cited relationships in this graph.");
      groups.set(row.anchor_id,{...row,members:new Set(ids)});
    }
    if (components.size !== groups.size) throw Error("The connected group directory is incomplete.");
    return groups;
  }

  // Lay out each weakly connected component without implying links between components.
  function place(nodes, edges) {
    const { graphlib, layout } = window.KCGraphLayout;
    const model = new graphlib.Graph({ multigraph: true });
    const ctx = document.createElement("canvas").getContext("2d");
    ctx.font = '600 15px "Open Sans", Arial, sans-serif';
    for (const n of nodes) {
      if (!n.id || model.hasNode(n.id)) throw Error("Duplicate or missing concept in this graph.");
      const lines = []; let line = "";
      for (const word of n.label.split(/\s+/)) {
        if (line && ctx.measureText(line + " " + word).width > 175) { lines.push(line); line = ""; }
        line += (line ? " " : "") + word;
      }
      lines.push(line);
      model.setNode(n.id, { ...n, lines, width: Math.ceil(Math.max(...lines.map(s => ctx.measureText(s).width))) + 24,
        height: lines.length * 19 + 16 });
    }
    ctx.font = '13px "Open Sans", Arial, sans-serif';
    const keys = new Set();
    edges.forEach((e, index) => {
      const key = JSON.stringify([e.from_id, e.predicate, e.to_id]);
      if (keys.has(key) || !model.hasNode(e.from_id) || !model.hasNode(e.to_id))
        throw Error("The graph contains a duplicate relationship or a missing endpoint.");
      keys.add(key);
      const label = predicateLabel(e.predicate);
      model.setEdge(e.from_id, e.to_id, { ...e, label, index, labelpos:"c",
        width:Math.ceil(ctx.measureText(label).width) + 14, height:20 }, String(index));
    });
    const parts = graphlib.alg.components(model).map(ids => {
      const g = new graphlib.Graph({multigraph:true}).setGraph({rankdir:"LR", ranksep:31, nodesep:19, edgesep:14, marginx:12, marginy:12});
      ids.forEach(id => g.setNode(id, model.node(id)));
      for (const id of ids) for (const k of model.outEdges(id)) g.setEdge(k, model.edge(k));
      layout(g);
      return g;
    }).sort((a,b) => b.graph().height - a.graph().height || b.graph().width - a.graph().width);
    const ideal = Math.max(...parts.map(g => g.graph().width),
      Math.sqrt(parts.reduce((sum,g) => sum + (g.graph().width+18)*(g.graph().height+18),0)*1.5));
    let x = 0, y = 0, rowHeight = 0, width = 0;
    for (const g of parts) {
      const size = g.graph();
      if (x && x + size.width > ideal) { x = 0; y += rowHeight + 18; rowHeight = 0; }
      for (const id of g.nodes()) { const n = g.node(id); n.x += x; n.y += y; }
      for (const k of g.edges()) {
        const e = g.edge(k); e.x += x; e.y += y;
        e.points.forEach(p => {p.x += x; p.y += y;});
      }
      width = Math.max(width, x+size.width); x += size.width+18; rowHeight = Math.max(rowHeight,size.height);
    }
    return {nodes:model.nodes().map(id=>model.node(id)), edges:model.edges().map(k=>model.edge(k)),
      width,height:y+rowHeight,components:parts.length};
  }

  function mount(body, options) {
    const {nodes, edges, title} = options;
    const header = html("header", "rdf-heading");
    header.append(html("h3", "", title));
    if (options.scopeNote) header.append(html("p","details",options.scopeNote));
    if (options.switchView) header.append(button(options.switchView.label,options.switchView.run));
    const inventory = new Map();
    for (const n of [...nodes, ...(options.omittedNodes || [])]) {
      if (!n.id || inventory.has(n.id)) throw Error("Duplicate or missing concept in this graph.");
      inventory.set(n.id, n);
    }
    if (options.totalConcepts != null && options.totalConcepts !== inventory.size)
      throw Error("The concept inventory does not match this graph revision.");
    const available = new Set(nodes.map(n => n.id));
    const degree = new Set(), selfLoops = new Set(), triples = new Set(), withoutEvidence = new Set();
    const evidenced = [];
    for (const e of edges) {
      const key = JSON.stringify([e.from_id, e.predicate, e.to_id]);
      if (!available.has(e.from_id) || !available.has(e.to_id) || triples.has(key))
        throw Error("The graph contains a duplicate relationship or a missing endpoint.");
      triples.add(key);
      if (!hasEvidence(e)) {
        withoutEvidence.add(e.from_id); withoutEvidence.add(e.to_id); continue;
      }
      evidenced.push(e);
      if (e.from_id === e.to_id) selfLoops.add(e.from_id);
      else { degree.add(e.from_id); degree.add(e.to_id); }
    }
    const omitted = [...(options.omittedNodes || [])];
    for (const n of nodes) if (!degree.has(n.id))
      omitted.push({...n, reason:selfLoops.has(n.id) ? "Only a self-reference has supporting evidence." :
        withoutEvidence.has(n.id) ? "The recorded relationships have no supporting passage in this view." :
        "No relationship to another concept is recorded in this view."});
    const supported = evidenced.filter(e => degree.has(e.from_id) && degree.has(e.to_id));
    const groups = options.components ? verifyGroups(options.components,inventory,supported) : new Map();
    const groupPicker = html("select");
    const groupState = () => ({filter:selector.value,component:groupPicker.value});
    const stats = html("p", "rdf-stats");
    stats.setAttribute("aria-live", "polite");
    header.append(stats);
    let restoreOmission;
    if (omitted.length) {
      const more = html("details", "rdf-omitted");
      more.append(html("summary", "", count(omitted.length, "concept") + " outside the graph"));
      const list = html("ul");
      for (const n of omitted.sort(byLabel)) {
        const row = html("li");
        const explanation = Object.hasOwn(omissionReasons, n.reason) ? omissionReasons[n.reason] :
          (n.reason || "No relationship to another concept is recorded in this view.").replaceAll("_", " ");
        const title = html("strong", "", n.label);
        row.append(title, document.createTextNode(" — " + explanation));
        if (options.sourceOrigin && options.focusId===n.id) {
          title.tabIndex = -1;
          restoreOmission = title;
          row.append(html("p","details","Selected source term."));
        }
        if (options.openAlignments) {
          if (Array.isArray(n.source_ids) && !n.source_ids.length) {
            row.append(html("p","details","No source alignment was recorded for this concept."));
          } else {
            const inspect = button("Source alignments",()=>options.openAlignments(n.id,groupState(),n),
              "Source alignments for "+n.label);
            row.append(inspect);
            if (options.returnTo?.omission === n.id) restoreOmission = inspect;
          }
        }
        if (options.openObservations)
          row.append(button("Source observations",()=>options.openObservations(n.id,groupState()),"Source observations for "+n.label));
        list.append(row);
      }
      more.append(list);
      if (restoreOmission || (options.focusId && omitted.some(n => n.id === options.focusId))) more.open = true;
      header.append(more);
    }
    const stage = html("div", "rdf-stage"), selector = html("select");
    groupPicker.setAttribute("aria-label","Connected group");
    const allGroups = html("option","","All connected groups"); allGroups.value=""; groupPicker.append(allGroups);
    for (const group of groups.values()) {
      const r = group.representative;
      const option = html("option","",r.from_label + " → " + predicateLabel(r.predicate) + " → " + r.to_label +
        " · " + count(group.node_count,"concept") + " · " + count(group.edge_count,"relationship"));
      option.value = group.anchor_id; groupPicker.append(option);
    }
    if (groups.size>1) {
      const label = html("label","rdf-filter","Connected group");
      label.append(groupPicker); header.append(label);
    }
    selector.setAttribute("aria-label", "Filter relationships");
    const all = html("option", "", "All relationships"); all.value = ""; selector.append(all);
    for (const predicate of [...new Set(supported.map(e => e.predicate))].sort()) {
      const option = html("option", "", predicateLabel(predicate)); option.value = predicate; selector.append(option);
    }
    if (selector.options.length > 2) {
      const label = html("label", "rdf-filter", "Relationship");
      label.append(selector); header.append(label);
    }
    body.replaceChildren(header, stage);
    let remembered = options.focusId, initialEdge = options.returnTo?.edge, dispose;
    if(options.returnTo?.filter) selector.value = options.returnTo.filter;
    if(options.returnTo?.component) {
      if(!groups.has(options.returnTo.component)) throw Error("This connected group is outside the selected graph.");
      groupPicker.value = options.returnTo.component;
    }
    function render() {
      dispose?.(); stage.replaceChildren();
      const group = groups.get(groupPicker.value);
      const matched = supported.filter(e => (!selector.value || e.predicate === selector.value) &&
        (!group || (e.from_id!==e.to_id && group.members.has(e.from_id))));
      const visible = new Set();
      for (const e of matched) if (e.from_id !== e.to_id) { visible.add(e.from_id); visible.add(e.to_id); }
      const visibleNodes = nodes.filter(n => visible.has(n.id));
      const visibleEdges = matched.filter(e => visible.has(e.from_id) && visible.has(e.to_id));
      stats.textContent = group
        ? visible.size + " of " + count(group.node_count, "concept") + " in this group · " +
          visibleEdges.length + " of " + count(group.edge_count, "relationship") + " shown"
        : visible.size + " of " + count(inventory.size, "concept") + " shown · " + count(visibleEdges.length, "relationship");
      if (!visible.size) {
        const message = !inventory.size ? "This scope has no ontology concepts yet." :
          group ? "This group has no matching relationship. Choose All relationships to see the group." :
          selector.value ? "This relationship does not connect distinct concepts in this view." : "No relationships between distinct concepts are available in this view.";
        stage.append(html("p", "details", message)); return;
      }
      dispose = draw(stage, {...options, nodes:visibleNodes, edges:visibleEdges, focusId:remembered,
        initialEdge, graphState:groupState()}, stats, id => {
        remembered = id;
        options.onSelection?.(id);
      });
      initialEdge = null;
    }
    selector.addEventListener("change", render);
    groupPicker.addEventListener("change",()=>{selector.value="";render();});
    render();
    restoreOmission?.focus();
    return () => dispose?.();
  }

  function draw(body, options, stats, selectionChanged) {
    const {nodes, edges, loadEvidence, readProof, canReadProof, live} = options;
    const graph = place(nodes, edges);
    const index = new Map(graph.nodes.map(n=>[n.id,n]));
    const adjacency = new Map(graph.nodes.map(n=>[n.id,[]]));
    for (const edge of graph.edges) {
      adjacency.get(edge.from_id).push(edge);
      if (edge.to_id !== edge.from_id) adjacency.get(edge.to_id).push(edge);
    }
    stats.textContent += " · " + count(graph.components,"connected component");
    const bar = html("div","rdf-toolbar"), search = html("input"), matches = html("select");
    search.type="search"; search.placeholder="Find a concept…"; search.setAttribute("aria-label","Search concepts");
    matches.setAttribute("aria-label","Select a concept");
    const zoomOut = button("−",()=>zoomBy(1/1.35),"Zoom out"), zoomIn = button("+",()=>zoomBy(1.35),"Zoom in");
    const status = html("output","rdf-zoom"), fit = button("Fit all",()=>{showAll();fitAll();},"Fit all concepts");
    const zoomBar=html("div","rdf-zoom-controls");zoomBar.append(zoomOut,status,zoomIn,fit);bar.append(search,matches,zoomBar);
    const layout = html("div","rdf-layout"), pane = html("div","rdf-canvas"), side = html("aside","rdf-inspector");
    side.setAttribute("aria-label","Graph inspector");
    const canvas = svg("svg",{class:"rdf-svg",tabindex:"0",role:"group","aria-label":"Interactive ontology graph"});
    const description = "Drag to pan. Scroll or press + and − to zoom. Arrow keys pan. Home fits the full graph.";
    canvas.append(svg("desc",{},description));
    const defs = svg("defs");
    for (const id of ["edge","active"]) {
      const marker=svg("marker",{id:"rdf-arrow-"+id,viewBox:"0 0 10 10",refX:9,refY:5,
        markerWidth:7,markerHeight:7,orient:"auto-start-reverse",markerUnits:"strokeWidth"});
      marker.append(svg("path",{d:"M 0 0 L 10 5 L 0 10 z",class:"rdf-marker-"+id}));defs.append(marker);
    }
    const layer=svg("g"), edgeLayer=svg("g"), nodeLayer=svg("g");
    layer.append(edgeLayer,nodeLayer);canvas.append(defs,layer);pane.append(canvas);layout.append(pane,side);
    body.append(bar,layout,html("p","rdf-hint",description));
    let selected=null, chosenEdge=null, proofTicket=0;
    const nodeGroups = new Map(), edgeGroups = new Map();
    const nodeName = id=>index.get(id).label;
    const triple = e=>nodeName(e.from_id)+" → "+e.label+" → "+nodeName(e.to_id);
    for (const edge of graph.edges) {
      const g=svg("g",{class:"rdf-edge","data-predicate":edge.predicate,"data-from":edge.from_id,"data-to":edge.to_id});
      g.append(svg("title",{},triple(edge)));
      const route=edge.points.map((p,i)=>(i?"L":"M")+p.x+" "+p.y).join(" ");
      g.append(svg("path",{d:route,class:"rdf-hit"}),svg("path",{d:route,class:"rdf-path","marker-end":"url(#rdf-arrow-edge)"}),
        svg("rect",{x:edge.x-edge.width/2,y:edge.y-9,width:edge.width,height:18,rx:6}),
        svg("text",{x:edge.x,y:edge.y,dy:"0.35em","text-anchor":"middle"},edge.label));
      g.addEventListener("click",()=>inspectEdge(edge)); edgeGroups.set(edge.index,g);edgeLayer.append(g);
    }
    for (const n of graph.nodes) {
      const g=svg("g",{class:"rdf-node","data-concept":n.id,transform:"translate("+n.x+" "+n.y+")",role:"button",tabindex:"-1","aria-label":n.label});
      g.append(svg("title",{},n.label),svg("rect",{x:-n.width/2,y:-n.height/2,width:n.width,height:n.height,rx:9}));
      const label=svg("text",{"text-anchor":"middle"});
      n.lines.forEach((s,i)=>label.append(svg("tspan",{x:0,y:(i-(n.lines.length-1)/2)*19+5},s)));
      g.append(label);g.addEventListener("click",()=>select(n));g.addEventListener("dblclick",()=>{select(n);focus(n);});
      g.addEventListener("keydown",e=>{
        if(e.key==="Enter" || e.key===" "){e.preventDefault();select(n);focus(n);}
      });
      nodeLayer.append(g); nodeGroups.set(n.id,g);
    }
    let scale=1, cx=0, cy=0, mode="all";
    const dims=()=>({w:Math.max(1,canvas.clientWidth),h:Math.max(1,canvas.clientHeight)});
    const allBounds={x:0,y:0,w:graph.width,h:graph.height};
    function display() {
      const {w,h}=dims();
      canvas.setAttribute("viewBox",[cx-w/(2*scale),cy-h/(2*scale),w/scale,h/scale].join(" "));
      canvas.style.setProperty("--rdf-stroke",between(1/scale,1.7,5));
      status.textContent=Math.round(scale*100)+"%";
    }
    function fitBounds(b, cap=1.7) {
      const {w,h}=dims();
      scale=Math.min(cap,(w-24)/(b.w+22),(h-24)/(b.h+22)); scale=Math.max(scale,0.001);
      cx=b.x+b.w/2;cy=b.y+b.h/2;display();
    }
    function fitAll() {mode="all";fitBounds(allBounds);}
    function focus(n) {
      mode="focus";
      const neighbors=new Set([n.id]);const points=[];
      for (const e of adjacency.get(n.id)) {
        neighbors.add(e.from_id);neighbors.add(e.to_id);points.push(...e.points,
          {x:e.x-e.width/2,y:e.y-10},{x:e.x+e.width/2,y:e.y+10});
      }
      for (const id of neighbors) {const v=index.get(id);points.push({x:v.x-v.width/2,y:v.y-v.height/2},{x:v.x+v.width/2,y:v.y+v.height/2});}
      const xs=points.map(p=>p.x),ys=points.map(p=>p.y);
      const x=Math.min(...xs),y=Math.min(...ys);fitBounds({x,y,w:Math.max(...xs)-x,h:Math.max(...ys)-y});
    }
    function zoomBy(factor,pos) {
      mode="manual";const {w,h}=dims();const old=scale;
      scale=between(scale*factor,Math.min(.08,(w-8)/(graph.width+24),(h-8)/(graph.height+24)),4);
      if(pos) {cx+=(pos.x-w/2)*(1/old-1/scale);cy+=(pos.y-h/2)*(1/old-1/scale);} display();
    }
    function resize() {
      if (mode==="all") fitAll(); else if(mode==="focus" && selected) focus(selected); else display();
    }
    const resizeObserver=new ResizeObserver(resize);resizeObserver.observe(canvas);
    function paint() {
      const incident=selected?adjacency.get(selected.id):[];
      const relevant=new Set(incident.flatMap(e=>[e.from_id,e.to_id]));
      if(selected) relevant.add(selected.id);
      if(chosenEdge){relevant.clear();relevant.add(chosenEdge.from_id);relevant.add(chosenEdge.to_id);}
      for (const [id,g] of nodeGroups) {
        g.classList.toggle("rdf-selected",id===selected?.id);
        g.setAttribute("tabindex",id===(selected?.id||graph.nodes[0].id)?"0":"-1");
        g.classList.toggle("rdf-related",relevant.has(id));g.classList.toggle("rdf-muted",relevant.size>0&&!relevant.has(id));
      }
      for (const [i,g] of edgeGroups) {
        const active=chosenEdge?i===chosenEdge.index:incident.some(e=>e.index===i);
        g.classList.toggle("rdf-active",active);
        g.classList.toggle("rdf-muted",relevant.size>0&&!active);
        g.querySelector(".rdf-path").setAttribute("marker-end","url(#rdf-arrow-"+(active?"active":"edge")+")");
      }
    }
    const candidates=[...graph.nodes].sort(byLabel);
    function fillMatches() {
      const q=search.value.trim().toLowerCase();
      const rows=candidates.filter(n=>!q||n.label.toLowerCase().includes(q)||n.id.toLowerCase().includes(q));
      const empty=html("option","",q?count(rows.length,"matching concept"):"Jump to a concept");empty.value="";
      matches.replaceChildren(empty,...rows.map(n=>{const e=html("option","",n.label);e.value=n.id;return e;}));
      if(!q && selected) matches.value=selected.id;
      return rows;
    }
    search.addEventListener("input",fillMatches);
    search.addEventListener("keydown",e=>{if(e.key==="Enter"){const rows=fillMatches();if(rows.length){e.preventDefault();select(rows[0]);focus(rows[0]);}}});
    matches.addEventListener("change",()=>{const n=index.get(matches.value);if(n){select(n);focus(n);}});
    function proofCard(row, showSourceRecord = false, assertion = "") {
      const article=html("article","rdf-proof");
      article.append(html("strong","",row.source_title||row.source_id||"Source passage"));
      if(showSourceRecord && row.source_id) article.append(html("div","mono",row.source_url || row.source_id));
      if(row.locator) article.append(html("div","mono",row.locator));
      if(row.quote) article.append(html("blockquote","proof-quote",row.quote));
      if(["foreign_domain","foreign_topic","pinned_version_missing","document_digest_mismatch"].includes(row.passage_status)) {
        article.append(html("p","details","The source version for this citation could not be verified in this scope."));
      } else if(readProof && canReadProof(row)) {
        if(row.passage_status && !row.read_domain_document)
          article.append(html("p","details","The exact citation could not be located uniquely in this saved version."));
        article.append(button(row.read_domain_document ? "Open cited passage" : "Read saved document",
          ()=>readProof(row,{edge:chosenEdge,...options.graphState,assertion})));
      }
      return article;
    }
    function showAll(announce = true) {
      selected=null;chosenEdge=null;proofTicket++;paint();search.value="";fillMatches();
      if (announce) selectionChanged(null);
      side.replaceChildren(html("h4","","Explore concepts"),html("p","details","Select a node to see its definition and connections. Select an arrow to read its evidence."));
      const hubs=[...graph.nodes].sort((a,b)=>adjacency.get(b.id).length-adjacency.get(a.id).length||byLabel(a,b)).slice(0,5);
      const shortcuts=html("div","rdf-list");side.append(html("h5","","Most connected"),shortcuts);
      for(const n of hubs) shortcuts.append(button(n.label+" · "+adjacency.get(n.id).length,()=>{select(n);focus(n);}));
    }
    function askControl(selection) {
      const b=button("Ask chat",async ()=>{
        b.disabled=true;
        try {await options.askAbout(selection); b.textContent="Sent to chat";}
        catch(err) {b.disabled=false;b.after(html("p","error",err.message||String(err)));}
      });
      return b;
    }
    function setSelectedConcept(n) {
      selected=n;
      if (![...matches.options].some(o=>o.value===n.id)) {search.value="";fillMatches();}
      matches.value=n.id;
      selectionChanged(n.id);
    }
    function select(n) {
      setSelectedConcept(n);chosenEdge=null;proofTicket++;paint();
      const incident=adjacency.get(n.id);
      const role = {schema:"Schema concept",specimen:"Specimen",observation:"Scoped observation"}[n.role] || "Concept";
      side.replaceChildren(html("p","rdf-kicker",role),html("h4","",n.label));
      if(n.definition) side.append(html("p","details",n.definition));
      if(n.iri) {const more=html("details","rdf-id");more.append(html("summary","","Concept IRI"),html("code","",n.iri));side.append(more);}
      if(n.quote) side.append(proofCard(n,false,n.label));
      const actions=html("div","rdf-actions");
      actions.append(button("Fit connections",()=>focus(n)));
      if(options.openAlignments) actions.append(button("Source alignments",()=>options.openAlignments(n.id,options.graphState)));
      if(options.openObservations) actions.append(button("Source observations",()=>options.openObservations(n.id,options.graphState)));
      if(options.askAbout)actions.append(askControl(n));
      side.append(actions,html("h5","",count(incident.length,"relationship")));
      const list=html("div","rdf-list");side.append(list);
      for(const e of incident) {
        const outgoing=e.from_id===n.id, other=outgoing?e.to_id:e.from_id;
        const b=button((outgoing?"→ ":"← ")+e.label+" · "+nodeName(other),()=>inspectEdge(e));
        b.title=triple(e);list.append(b);
      }
      if(!incident.length)list.append(html("p","details","No asserted relationships in this graph."));
    }
    async function inspectEdge(e) {
      if (!live()) return;
      const endpoint=selected?.id===e.to_id ? selected : index.get(e.from_id);
      setSelectedConcept(endpoint);
      const ticket=++proofTicket;chosenEdge=e;paint();
      const role = {schema:"Schema relationship",observation:"Scoped relationship"}[e.role] || "Relationship";
      side.replaceChildren(html("p","rdf-kicker",role),html("h4","",e.label));
      const ends=html("div","rdf-endpoints");
      for (const [role,id] of [["Subject",e.from_id],["Object",e.to_id]]) {
        ends.append(html("span","mono",role),button(nodeName(id),()=>{const n=index.get(id);select(n);focus(n);}));
      }
      side.append(ends);
      if(e.predicate_iri){const more=html("details","rdf-id");more.append(html("summary","","Predicate IRI"),html("code","",e.predicate_iri));side.append(more);}
      if(options.askAbout)side.append(askControl(e));
      const evidence=html("section","rdf-evidence");side.append(evidence);
      const heading=html("h5","","Source evidence");evidence.append(heading);
      function showMeaning(meaning) {
        const card=meaning.definition;
        if(!card)return;
        const section=html("section","rdf-evidence");
        section.append(html("h5","","Predicate definition"),html("p","details",card.definition),
          html("p","details","Reverse reading · "+card.reverse_reading),
          html("p","details","Scope · "+card.scope));
        side.insertBefore(section,evidence);
        if(meaning.status==="predicate_reviewed_only")
          section.append(html("p","details","This arrow awaits an individual review."));
        function cases(part,label) {
          if(!meaning.counts[part])return;
          const list=html("div","rdf-list");section.append(list);
          function more(offset) {
            const next=button(offset ? "More passages" : label,async()=>{
              next.disabled=true;
              try {
                const page=await loadEvidence(e,offset,part);
                if(!live() || ticket!==proofTicket)return;
                next.remove();
                for(const row of page.rows){
                  const item=html("article","rdf-proof");
                  const assertion=row.from_label+" → "+predicateLabel(row.predicate)+" → "+row.to_label;
                  item.append(html("strong","",assertion),
                    html("p","details",row.interpretation),proofCard(row.witness,false,assertion));
                  list.append(item);
                }
                if(page.next_offset!=null)more(page.next_offset);
              } catch(err) {
                if(live() && ticket===proofTicket){next.disabled=false;list.append(html("p","error",err.message||String(err)));}
              }
            });list.append(next);
          }
          more(0);
        }
        cases("assertion_readings","Read this arrow’s interpretation");
        cases("counterexamples","Compare a contrasting assertion");
      }
      async function read(offset) {
        const progress=html("p","details","Reading evidence…");evidence.append(progress);
        try {
          const page=await loadEvidence(e,offset);
          if(!live() || ticket!==proofTicket) return;progress.remove();
          if(offset===0 && page.predicate_meaning)showMeaning(page.predicate_meaning);
          const passages = e.cited_passage_count ?? page.total;
          heading.textContent = count(passages,"supporting passage") +
            (passages < page.total ? " · " + count(page.total,"evidence record") : "");
          const sharedText = e.document_content_count < e.source_count;
          if(!offset && sharedText)
            evidence.append(html("p","details",count(e.source_count,"source record") + " · " +
              count(e.document_content_count,"distinct document text")));
          for(const row of page.rows) evidence.append(proofCard(row,sharedText,triple(e)));
          if(!page.total)evidence.append(html("p","details","No source passage recorded for this relationship."));
          if(page.next_offset!=null){const next=button("More passages",()=>{next.remove();void read(page.next_offset);});evidence.append(next);}
        } catch(err) {if(live()&&ticket===proofTicket)progress.textContent=err.message||String(err);}
      }
      await read(0);
    }
    const pos=e=>{const r=canvas.getBoundingClientRect();return {x:e.clientX-r.left,y:e.clientY-r.top};};
    const pointers=new Map();let moved=false;
    canvas.addEventListener("pointerdown",e=>{
      if(e.button!==0)return;
      if(!pointers.size)moved=false;
      const here=pos(e);pointers.set(e.pointerId,{...here,start:here});
    });
    canvas.addEventListener("pointermove",e=>{
      const old=pointers.get(e.pointerId);if(!old)return;
      const here=pos(e);
      if(!moved && Math.hypot(here.x-old.start.x,here.y-old.start.y)<4)return;
      moved=true; canvas.setPointerCapture(e.pointerId);mode="manual";
      const other=[...pointers].find(([id])=>id!==e.pointerId)?.[1];
      if(other) {
        const before=Math.hypot(old.x-other.x,old.y-other.y),after=Math.hypot(here.x-other.x,here.y-other.y);
        if(before>1 && after>1)zoomBy(after/before,{x:(old.x+other.x)/2,y:(old.y+other.y)/2});
      }
      cx-=(here.x-old.x)/(scale*(other?2:1));cy-=(here.y-old.y)/(scale*(other?2:1));
      pointers.set(e.pointerId,{...here,start:old.start});display();
    });
    const end=e=>pointers.delete(e.pointerId);
    for(const type of ["pointerup","pointercancel","lostpointercapture"]) canvas.addEventListener(type,end);
    canvas.addEventListener("pointerleave",e=>{if(!canvas.hasPointerCapture(e.pointerId))end(e);});
    canvas.addEventListener("click",e=>{if(moved){e.stopPropagation();moved=false;}},{capture:true});
    canvas.addEventListener("wheel",e=>{e.preventDefault();zoomBy(Math.exp(between(-e.deltaY*.003,-1,1)),pos(e));},{passive:false});
    canvas.addEventListener("keydown",e=>{
      const amount=55/scale;
      if(["+","="].includes(e.key))zoomBy(1.35);
      else if(e.key==="-")zoomBy(1/1.35);
      else if(e.key==="Home"){showAll();fitAll();}
      else if(["ArrowUp","ArrowDown","ArrowLeft","ArrowRight"].includes(e.key)){
        mode="manual";cx+=e.key==="ArrowLeft"?-amount:e.key==="ArrowRight"?amount:0;
        cy+=e.key==="ArrowUp"?-amount:e.key==="ArrowDown"?amount:0;display();
      } else return;
      e.preventDefault();
    });
    showAll(false);fitAll();
    const requested=options.focusId && index.get(options.focusId);
    if(requested){select(requested);focus(requested);}
    if(options.initialEdge) {
      const e=graph.edges.find(row=>["from_id","predicate","to_id"].every(k=>row[k]===options.initialEdge[k]));
      if(e) void inspectEdge(e);
    }
    return ()=>{resizeObserver.disconnect();proofTicket++;};
  }
  return {mount};
})();
