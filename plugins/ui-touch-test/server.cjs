const { readFile } = require("node:fs/promises");
const { basename, join } = require("node:path");
const { McpServer } = require("@modelcontextprotocol/sdk/server/mcp.js");
const { StdioServerTransport } = require("@modelcontextprotocol/sdk/server/stdio.js");

const server = new McpServer({ name: "ui-touch-test", version: "1.0.1" });
const resourceUri = "ui://touch-test/counter-v1.html";
const widgetPath = join(__dirname, basename(__dirname) === "runtime" ? ".." : ".", "widget.html");
const mimeType = "text/html;profile=mcp-app";
const description = "Una tarjeta con un contador que responde a los toques y se puede reiniciar.";
const metadata = {
  ui: { csp: { connectDomains: [], resourceDomains: [] } },
  "openai/widgetDescription": description
};

server.registerResource("prueba-tactil", resourceUri, { mimeType, description }, async () => ({
  contents: [{
    uri: resourceUri,
    mimeType,
    text: await readFile(widgetPath, "utf8"),
    _meta: metadata
  }]
}));

server.registerTool("abrir_prueba_tactil", {
  title: "Abrir la prueba táctil",
  description,
  inputSchema: {},
  annotations: { readOnlyHint: true, destructiveHint: false, openWorldHint: false },
  _meta: {
    ui: { resourceUri },
    "openai/outputTemplate": resourceUri
  }
}, async () => ({
  content: [{ type: "text", text: "La prueba táctil empieza en 0. Cada toque en el botón suma uno." }],
  structuredContent: { count: 0 }
}));

server.connect(new StdioServerTransport()).catch(error => {
  console.error(error);
  process.exitCode = 1;
});
