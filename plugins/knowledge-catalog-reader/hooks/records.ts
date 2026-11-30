import { read, scopeOf } from "./reader";

const sections = [
  { value: "source", label: "Sources" }, { value: "glossary", label: "Glossary" },
  { value: "taxonomy", label: "Taxonomy" }, { value: "context", label: "Context" },
];
const approvals = [{ value: "approved", label: "Approved" }, { value: "pending", label: "Pending" }];
const pageSize = 5;
const textPage = 1100;

export function emptyRecords() {
  return { open: false, kind: "source", status: "approved", rows: [], offset: 0, next: null, total: 0,
    version: 0, message: "", detail: null, valueShown: false, valueOffset: 0 };
}

function matchesDomain(data, domain) {
  const pin = domain.selected_publication?.fingerprint;
  return data.domain?.reference === domain.reference && data.domain?.project === domain.project
    && data.domain?.location === domain.location && data.revision === domain.revision
    && (!pin || data.domain?.selected_publication?.fingerprint === pin) && data.origin === "google_snapshot";
}

async function loadPage($, state, kind, status, offset = 0) {
  const records = state.records, domain = state.selected;
  const version = ++records.version;
  Object.assign(records, { open: true, status, kind, rows: [], detail: null, next: null, offset,
    total: 0, valueShown: false, valueOffset: 0, message: "Loading records…" });
  $.ui.invalidate("ui.render");
  try {
    const data = await read($, "get_domain_consumption", { ...scopeOf(domain), status, kind, origin: "google", offset, limit: pageSize });
    if (state.records !== records || records.version !== version || state.selected !== domain) return;
    if (data.state !== "ready" || !matchesDomain(data, domain) || data.filters?.status !== status || data.filters?.kind !== kind
        || data.offset !== offset || data.limit !== pageSize || !Number.isSafeInteger(data.total) || data.total < 0
        || !Array.isArray(data.records) || data.records.length !== Math.max(0, Math.min(pageSize, data.total - offset))
        || data.next_offset !== (offset + pageSize < data.total ? offset + pageSize : null)
        || data.records.some(row => row?.approval_status !== status || row?.category !== kind
            || typeof row?.label !== "string" || !row.label || typeof row?.content_key !== "string" || !row.content_key)) {
      throw new Error("The records do not match the selected publication and filters.");
    }
    const section = sections.find(item => item.value === kind).label;
    Object.assign(records, { rows: data.records, total: data.total, next: data.next_offset,
      message: data.total ? `${section} · ${status} · ${offset + 1}–${offset + data.records.length} of ${data.total}`
        : `${section} · No ${status} records in this revision.` });
  } catch (error) {
    if (state.records !== records || records.version !== version || state.selected !== domain) return;
    records.message = String(error.message || error).slice(0, 420);
  }
  $.ui.invalidate("ui.render");
}

async function loadRecord($, state, row) {
  const records = state.records, domain = state.selected;
  if (!records.rows.includes(row)) return;
  const version = ++records.version;
  Object.assign(records, { detail: null, valueShown: false, valueOffset: 0, message: "Reading record…" });
  $.ui.invalidate("ui.render");
  try {
    const data = await read($, "read_catalog_record", { ...scopeOf(domain), status: records.status, origin: "google", content_key: row.content_key });
    if (state.records !== records || records.version !== version || state.selected !== domain) return;
    if (data.state !== "ready" || !matchesDomain(data, domain) || data.content_key !== row.content_key
        || data.category !== records.kind || data.approval_status !== records.status || data.label !== row.label
        || !["available", "digest_only", "deleted"].includes(data.value_state)) {
      throw new Error("The returned record does not match the selected publication and entry.");
    }
    records.detail = { label: data.label, description: data.description, change: data.change,
      valueState: data.value_state, broader: row.taxonomy_link?.state === "asserted" ? row.taxonomy_link.broader_id : null,
      value: data.value_state === "available" && data.value != null
        ? Array.from(typeof data.value === "string" ? data.value : JSON.stringify(data.value, null, 2)) : [] };
    records.message = `${data.approval_status === "approved" ? "Approved" : "Pending"} · Revision ${data.revision}`;
  } catch (error) {
    if (state.records !== records || records.version !== version || state.selected !== domain) return;
    records.message = String(error.message || error).slice(0, 420);
  }
  $.ui.invalidate("ui.render");
}

export function recordControls($, event, state) {
  if (!state.selected || !state.counts.length) return [];
  const { Text, Select, Button } = $.ui.resolve(event);
  const records = state.records;
  if (!records.open) return [Button({ key: "record-browser", children: "Browse records",
    onPress: () => loadPage($, state, records.kind, records.status) })];
  const nodes = [
    Text({ bold: true, children: "Domain records" }),
    Select({ key: "record-section", value: records.kind, options: sections, onSelect: kind => {
      if (sections.some(item => item.value === kind)) return loadPage($, state, kind, records.status);
    } }),
    Select({ key: "record-approval", value: records.status, options: approvals, onSelect: status => {
      if (approvals.some(item => item.value === status)) return loadPage($, state, records.kind, status);
    } }),
    Text({ children: records.message }),
  ];
  for (const [index, row] of records.rows.entries()) {
    nodes.push(Button({ key: "record-" + index, children: row.label, onPress: () => loadRecord($, state, row) }));
  }
  if (records.offset) nodes.push(Button({ key: "records-previous", children: "Previous records", onPress: () =>
    loadPage($, state, records.kind, records.status, Math.max(0, records.offset - pageSize)) }));
  if (records.next != null) nodes.push(Button({ key: "records-next", children: "More records", onPress: () =>
    loadPage($, state, records.kind, records.status, records.next) }));
  const detail = records.detail;
  if (detail) {
    nodes.push(Text({ bold: true, children: detail.label }));
    if (detail.description) nodes.push(Text({ children: detail.description }));
    if (detail.broader) nodes.push(Text({ children: "Broader term: " + detail.broader }));
    if (detail.valueState === "deleted") nodes.push(Text({ children: "This revision proposes removing the record." }));
    if (detail.valueState === "digest_only") nodes.push(Text({ children: "This revision retains the approved value’s digest." }));
    if (detail.value.length) {
      nodes.push(Button({ key: "record-value", children: records.valueShown ? "Hide catalog value" : "Read catalog value", onPress: () => {
        records.valueShown = !records.valueShown; records.valueOffset = 0; $.ui.invalidate("ui.render");
      } }));
      if (records.valueShown) {
        const start = records.valueOffset;
        nodes.push(Text({ children: detail.value.slice(start, start + textPage).join("") }));
        if (start) nodes.push(Button({ key: "value-previous", children: "Previous text", onPress: () => {
          records.valueOffset = Math.max(0, start - textPage); $.ui.invalidate("ui.render");
        } }));
        if (start + textPage < detail.value.length) nodes.push(Button({ key: "value-next", children: "More text", onPress: () => {
          records.valueOffset = start + textPage; $.ui.invalidate("ui.render");
        } }));
      }
    }
  }
  nodes.push(Button({ key: "records-close", children: "Close records", onPress: () => {
    state.records = emptyRecords(); $.ui.invalidate("ui.render");
  } }));
  return nodes;
}
