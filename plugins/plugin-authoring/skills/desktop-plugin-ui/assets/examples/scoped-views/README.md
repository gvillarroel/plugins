# Chat navigation in a mounted view

Use one MCP Apps `App` and one `mountScopedView` per document. The host calls
`inspect_view` or `navigate_view` on the bridge for the addressed panel.
Its current project supplies the default when the chat omits a project.
Project and selection must match an authorized pair. The server handling the
data request must also authorize that pair for the current user.

The following inputs illustrate an initialized view. Supply the current
authorized choices and initial summary from your application.

```js
import { App } from "@modelcontextprotocol/ext-apps";
import { mountScopedView } from "./scoped-view.mjs";

const app = new App({ name: "Project selections", version: "1" }, { tools: {} });
const view = mountScopedView({
  app, document,
  choices: { east: ["shared", "geology"], west: ["shared", "rivers"] },
  initial: { project: "east", selection: "shared", count: 3 },
  async load(target, signal) {
    const reply = await app.callServerTool({ name: "read_summary", arguments: target }, { signal });
    if (reply.isError) throw Error("The requested summary could not be loaded.");
    return reply.structuredContent;
  },
  render({ project, selection, count }) {
    document.querySelector("output").textContent = project + " / " + selection + " · " + count;
  },
});
await app.connect();
```

The document needs an `<output aria-live="polite"></output>` element. The helper
installs the SDK's MCP Apps handlers before connection and also tries the
document's optional WebMCP registry. Both routes use the same validated
functions. A host can inspect the current panel, then call `navigate_view`
with `{"project":"west","selection":"rivers"}`. Each result carries the
project and selection actually displayed. Newer navigation takes precedence,
including when earlier loads complete later.

On resource teardown or `pagehide`, the helper cancels ongoing work, removes
its registrations and ignores late replies. Use `view.dispose()` when your
own component unmounts, then close its SDK transport if you own it.

Run the isolated regression scenarios with `node --test scoped-view.test.mjs`.
They cover two mounted views with the same tool names, project switching,
stale replies, foreign scope, denied WebMCP registration and teardown.

## Run the browser fixture

Copy this example to an empty scratch directory and run these commands there.
Only the test needs the three development packages.

```sh
npm install --no-save --package-lock=false playwright@1.58.2 esbuild@0.28.2 @modelcontextprotocol/ext-apps@2.0.3
npx playwright install chromium
node browser-test.mjs
```

To exercise your installed Chrome, set `PLAYWRIGHT_CHROMIUM_CHANNEL=chrome`
in the test process environment. You can also run the script by absolute path
from a directory that already has these packages. It uses an intercepted test
origin and opens two real iframe documents. Each has its own SDK bridge.

In Chrome 158.0.8127.37 with SDK 2.0.3, the left view displayed
`west/rivers/7` after two navigations completed out of order. The right view
kept `west/shared/0`, issued zero data reads and still answered after teardown
of its sibling. The left document also executed `inspect_view` through the
browser's WebMCP registry. The right document ran with that registry disabled.
The fixture reports its browser version and whether WebMCP executed. Record
in-product painting and chat routing separately for each desktop host.
