// Loaded directly by Claude Code. Check with: claude plugin validate <plugin> --strict --json
const TASKS = Object.freeze([
  Object.freeze({ id: "T-1", state: "open" }),
  Object.freeze({ id: "T-2", state: "closed" }),
  Object.freeze({ id: "T-3", state: "open" }),
]);
const FILTERS = ["all", "open", "closed"];
const HELP = "Use /task-view for the pane or /task-view show <all|open|closed> to change its filter. For text, use /task-view all, /task-view open or /task-view closed.";
function rows(filter: string) {
  return TASKS.filter(task => filter === "all" || task.state === filter)
    .map(task => `${task.id}: ${task.state}`).join("\n");
}

export function register(on) {
  let filter = "all";
  on("session.start", async ($, event, next) => {
    filter = "all";
    await $.command.register({ name: "task-view", description: "Inspect local tasks", argumentHint: "show <filter> | all | open | closed | help" });
    return next(event);
  });
  // Registration uses name; the command event and its matcher use command.
  on("command.run", { command: "task-view" }, async ($, event) => {
    const argument = typeof event.args === "string" ? event.args.trim().toLowerCase() : "";
    if (argument === "help") return { text: HELP };
    if (FILTERS.includes(argument)) return { text: rows(argument) };
    const [action, selection, ...extra] = argument.split(/\s+/);
    if (argument && (action !== "show" || !FILTERS.includes(selection) || extra.length)) {
      return { text: `Unknown task view. ${HELP}` };
    }
    const requestedFilter = selection || "all";
    filter = requestedFilter;
    $.ui.invalidate("ui.render");
    try {
      const placement = await $.ui.open({ id: "task-view", title: "Task view" });
      if (placement?.isPlaced) return argument ? { text: `Task view: ${selection}.` } : {};
    } catch {
      // A denied or unavailable pane still has a useful deterministic text route.
    }
    return { text: `The native pane is unavailable.\n${rows(requestedFilter)}\n${HELP}` };
  });
  on("ui.render", { component: "Pane" }, ($, event, next) => {
    if (event.requestId !== "task-view" || !["terminal", "desktop", "vscode"].includes(event.surface)) return next(event);
    const { Box, Text, Select, Button } = $.ui.resolve(event);
    return Box({ flexDirection: "column", children: [
      Text({ children: "Task view — read-only" }),
      Text({ children: "Choose a view; results update immediately." }),
      Select({ key: "view", value: filter, autoFocus: true,
        options: [{ value: "all", label: "All tasks" }, { value: "open", label: "Open" }, { value: "closed", label: "Closed" }],
        onSelect: value => {
          if (!FILTERS.includes(value)) return;
          filter = value;
          $.ui.invalidate("ui.render");
        },
      }),
      Text({ children: rows(filter) }),
      Button({ key: "cancel", children: "Close", onPress: async () => { await $.ui.close({ id: "task-view" }); } }),
    ] });
  });
}
