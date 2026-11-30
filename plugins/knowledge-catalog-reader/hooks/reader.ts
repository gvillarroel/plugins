// Use the connection Claude registered for this plugin and the Reader's Google identity.
export async function read($, tool, args) {
  const connection = await $.mcp.connect("knowledge-catalog-reader");
  if (!connection.isConnected) throw new Error(connection.message || "Enable Knowledge Catalog Reader in /mcp.");
  const result = await $.mcp.call(connection.server, tool, { ...args, connection: "google" });
  const text = result.content?.find(block => block.type === "text")?.text || "";
  if (result.isError) throw new Error(text || "The Reader could not complete this request.");
  return result.structuredContent || JSON.parse(text);
}

export function scopeOf(domain) {
  const fingerprint = domain.selected_publication?.fingerprint;
  return { project: domain.project, reference: domain.reference, revision: domain.revision,
    ...(fingerprint ? { expected_publication: fingerprint } : {}) };
}
