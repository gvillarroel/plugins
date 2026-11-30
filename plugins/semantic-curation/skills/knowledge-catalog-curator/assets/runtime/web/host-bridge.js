import { registerCuratorChat } from "./curator-chat.js";
import {
  App,
  applyDocumentTheme,
  applyHostStyleVariables,
} from "@modelcontextprotocol/ext-apps";

// The official SDK owns postMessage validation, request correlation and teardown.
// No tokens, localhost calls, CDN scripts or model-facing approval tool are used.
const domains = !!document.querySelector('meta[name="kc-domain-workspace"]');
const app = new App(
  domains
    ? { name: "Knowledge Catalog Domains", version: "0.4.0" }
    : { name: "Knowledge Catalog Lineage", version: "0.3.0" },
  domains ? { tools: {}, availableDisplayModes: ["inline", "fullscreen"] } : {},
);
const ready = [];
window.kcHost = {
  result: null,
  onResult(callback) {
    ready.push(callback);
    if (this.result) callback(this.result, this.portableInput);
  },
  async call(action, args) {
    const names = {
      list: "lineage_list",
      get: "review_lineage",
      demo: "create_lineage_demo",
      revise: "revise_lineage",
      history: "lineage_history",
      revision: "lineage_revision",
      diff: "lineage_diff",
      export: "export_lineage",
      attach: "attach_lineage",
    };
    if (!names[action])
      throw new Error("This decision requires the local human review panel.");
    const result = await app.callServerTool({
      name: names[action],
      arguments: args,
    });
    if (result.isError)
      throw new Error(
        result.content?.find((c) => c.type === "text")?.text ||
          "The operation could not be completed.",
      );
    return (
      result.structuredContent ||
      JSON.parse(result.content.find((c) => c.type === "text").text)
    );
  },
  async openReview() {
    const result = await app.callServerTool({
      name: "open_lineage_panel",
      arguments: {},
    });
    if (result.isError)
      throw new Error(
        result.content?.find((c) => c.type === "text")?.text ||
          "The review panel could not be opened.",
      );
    return result;
  },
};
let portableInput = null;
app.ontoolinput = ({arguments: args}) => {
  portableInput = domains && ((args?.source === "google" && args.portable_scope && args.receipt) ||
    (args?.topic_id && Number.isSafeInteger(args.expected_revision))) ? args : null;
};
app.ontoolresult = (result) => {
  const input = portableInput;
  portableInput = null;
  if (result.isError) return;
  const value =
    result.structuredContent ||
    JSON.parse(result.content.find((c) => c.type === "text").text);
  const downloadable = value?.content_type === "application/pdf" || (value?.content_type === "application/zip" && (value.topic_id || value.google_snapshot?.receipt_source === "caller_supplied"));
  const isPortable = value?.google_snapshot?.receipt_source === "caller_supplied";
  const visible = isPortable ? {...value, content_base64:result._meta?.content_base64} :
    downloadable && typeof result._meta?.content_base64 === "string" ? {...value,content_base64:result._meta.content_base64} : value;
  window.kcHost.result = visible;
  window.kcHost.portableInput = input;
  ready.forEach((callback) => callback(visible, input));
};
const contextListeners = new Set();
function contextSnapshot() {
  const current = app.getHostContext() ?? {};
  return {
    hostName: app.getHostVersion()?.name,
    theme: current.theme,
    safeAreaInsets: current.safeAreaInsets,
    displayMode: current.displayMode,
    availableDisplayModes: current.availableDisplayModes ?? [],
  };
}
function theme(context) {
  if (context?.theme) applyDocumentTheme(context.theme);
  if (context?.styles?.variables)
    applyHostStyleVariables(context.styles.variables);
  for (const callback of contextListeners) callback(contextSnapshot());
}
app.onhostcontextchanged = theme;
if (domains) {
  let pendingContext = Promise.resolve();
  window.catalogHost = {
    surface: "mcp",
    bindChatView: registerCuratorChat(app),
    onResult: (callback) => window.kcHost.onResult(callback),
    onContext(callback) {
      contextListeners.add(callback);
      callback(contextSnapshot());
      return () => contextListeners.delete(callback);
    },
    async setDisplayMode(mode) {
      await this.ready;
      if (!app.getHostContext()?.availableDisplayModes?.includes(mode)) return { unsupported: true };
      const result = await app.requestDisplayMode({ mode });
      return { mode: result.mode };
    },
    setDomainContext(value) {
      const selectedDomain = value ? structuredClone(value) : null;
      const send = async () => {
        await this.ready;
        const supported = app.getHostCapabilities()?.updateModelContext;
        if (!(supported?.text || supported?.structuredContent)) return { unsupported: true };
        const data = { selectedDomain };
        const params = {};
        if (supported.structuredContent) params.structuredContent = data;
        if (supported.text) params.content = [{ type: "text", text: JSON.stringify(data) }];
        await app.updateModelContext(params);
        return { ok: true };
      };
      pendingContext = pendingContext.then(send, send);
      return pendingContext;
    },
    canOpenLinks: () => !!app.getHostCapabilities()?.openLinks,
    canAskChat: () => !!app.getHostCapabilities()?.message?.text,
    async askChat(text) {
      const result = await app.sendMessage({role: "user", content: [{type: "text", text}]});
      if (result.isError) throw new Error("The host declined the message.");
    },
    async openLink(url) {
      const result = await app.openLink({ url });
      if (result.isError) throw new Error("The host declined to open this document.");
    },
    canDownload: () => !!app.getHostCapabilities()?.downloadFile,
    async download(value) {
      if (!this.canDownload()) throw new Error("This host does not support downloads from the panel.");
      const result = await app.downloadFile({
        contents: [{ type: "resource", resource: {
          uri: "file:///" + encodeURIComponent(value.filename), mimeType: value.content_type, blob: value.content_base64,
        } }],
      });
      if (result.isError) throw new Error("The host canceled or declined the download.");
    },
    async call(name, args = {}) {
      await this.ready;
      const result = await app.callServerTool({ name, arguments: args });
      if (result.isError) {
        throw new Error(result.content?.find((c) => c.type === "text")?.text || "The host declined the operation.");
      }
      const data = result.structuredContent ?? JSON.parse(result.content.find((c) => c.type === "text").text);
      if (["build_domain_plugin", "prepare_google_publication", "export_domain_report", "export_domain_ontology"].includes(name) && typeof result._meta?.content_base64 === "string") {
        return {...data, content_base64: result._meta.content_base64};
      }
      return data;
    },
  };
}
const connection = app.connect().then(() => theme(app.getHostContext()));
if (domains) window.catalogHost.ready = connection;
connection.catch((error) => {
    window.dispatchEvent(
      new CustomEvent("kc-host-error", { detail: error.message }),
    );
});
