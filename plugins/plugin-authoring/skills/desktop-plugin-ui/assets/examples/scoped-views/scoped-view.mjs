// Give each mounted document its own MCP Apps App, state and authorized choices.
export function mountScopedView({ app, document, choices, initial, load, render }) {
  let current;
  let generation = 0;
  const lifetime = new AbortController();
  const registrations = new AbortController();
  const idSchema = { type: "string", minLength: 1, maxLength: 128 };
  const tools = [
    { name: "inspect_view", description: "Read the project, selection and count shown in this view.",
      inputSchema: { type: "object", properties: {}, additionalProperties: false } },
    { name: "navigate_view", description: "Show an authorized selection in this view. Project defaults to its displayed project.",
      inputSchema: { type: "object", properties: { project: idSchema, selection: idSchema },
        required: ["selection"], additionalProperties: false } },
  ];

  function scope(project, selection) {
    if (![project, selection].every(id => typeof id === "string" && id.length > 0 && id.length <= 128)
        || !Object.hasOwn(choices, project) || !Array.isArray(choices[project]) || !choices[project].includes(selection)) {
      throw Error("Unknown project or selection for this view.");
    }
    return { project, selection };
  }

  function commit(target, data) {
    if (data?.project !== target.project || data.selection !== target.selection
        || !Number.isSafeInteger(data.count) || data.count < 0) {
      throw Error("The response does not match the requested project and selection or has an invalid count.");
    }
    current = Object.freeze({ ...target, count: data.count });
    render(current);
    return current;
  }
  commit(scope(initial.project, initial.selection), initial);

  async function execute(name, input) {
    if (lifetime.signal.aborted) throw Error("This view is closed.");
    if (!input || typeof input !== "object" || Array.isArray(input)) throw Error("Expected an argument object.");
    if (name === "inspect_view" && Object.keys(input).length === 0) return current;
    if (name !== "navigate_view" || !Object.hasOwn(input, "selection")
        || Object.keys(input).some(key => key !== "project" && key !== "selection")) {
      throw Error("Unknown view action or arguments.");
    }
    const target = scope(Object.hasOwn(input, "project") ? input.project : current.project, input.selection);
    const request = ++generation;
    const data = await load(target, lifetime.signal);
    if (lifetime.signal.aborted || request !== generation) throw Error("This navigation was superseded or closed.");
    return commit(target, data);
  }

  app.onlisttools = async () => ({ tools });
  app.oncalltool = async ({ name, arguments: args }) => {
    try {
      const state = await execute(name, args === undefined ? {} : args);
      return { content: [{ type: "text", text: JSON.stringify(state) }], structuredContent: state };
    } catch (error) {
      return { isError: true, content: [{ type: "text", text: error.message }] };
    }
  };

  async function registerWebTools() {
    try {
      const registry = document.modelContext;
      if (typeof registry?.registerTool !== "function") return false;
      for (const definition of tools) {
        await registry.registerTool({ ...definition,
          execute: async input => JSON.stringify(await execute(definition.name, input)),
        }, { signal: registrations.signal });
      }
      return !registrations.signal.aborted;
    } catch {
      registrations.abort(); // Remove any partially registered tools. The MCP Apps bridge remains available.
      return false;
    }
  }

  function dispose() {
    if (lifetime.signal.aborted) return;
    lifetime.abort();
    registrations.abort();
    app.oncalltool = undefined;
    app.onlisttools = undefined;
    app.onteardown = undefined;
  }
  app.onteardown = async () => { dispose(); return {}; };
  document.defaultView?.addEventListener("pagehide", dispose, { once: true, signal: lifetime.signal });
  return { webToolsReady: registerWebTools(), dispose };
}
