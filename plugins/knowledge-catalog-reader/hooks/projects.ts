import { read } from "./reader";

export const PROJECT_ID = /^(?:[a-z][a-z0-9-]{4,28}[a-z0-9]|[0-9]{6,30})$/;

interface Project { project_id: string; display_name: string }

export function emptyProjects() {
  return { rows: [] as Project[], next: "", requested: [] as string[], loading: false, message: "" };
}

export function projectLabel(project: Project) {
  return project.display_name && project.display_name !== project.project_id
    ? `${project.display_name} · ${project.project_id}` : project.project_id;
}

export async function loadProjects($, state, token = "") {
  if (!token) state.projects = emptyProjects();
  const list = state.projects;
  if (list.loading || (token && list.next !== token)) return;
  list.loading = true;
  list.message = "Finding accessible projects…";
  $.ui.invalidate("ui.render");
  try {
    const page = await read($, "list_reader_projects", token ? { page_token: token } : {});
    if (state.projects !== list) return;
    if (!Array.isArray(page.projects) || !["google", "configured", "unavailable"].includes(page.source)
        || page.projects.some(p => typeof p?.project_id !== "string" || !PROJECT_ID.test(p.project_id)
          || typeof p.display_name !== "string") || typeof page.next_page_token !== "string") {
      throw new Error("The Reader returned an invalid project list.");
    }
    const ids = new Set(list.rows.map(p => p.project_id));
    for (const row of page.projects) {
      if (!ids.has(row.project_id)) { ids.add(row.project_id); list.rows.push(row); }
    }
    list.requested.push(token);
    list.next = page.next_page_token;
    list.message = page.discovery_note || (page.source === "unavailable" ? "Project discovery is unavailable." :
      page.source === "configured" ? "Showing projects configured for this connection." :
      list.rows.length ? "" : "No accessible projects returned by Google.");
    if (list.next && list.requested.includes(list.next)) {
      list.next = "";
      list.message = "The Reader repeated a project page. Refresh to try again.";
    }
  } catch (error) {
    if (state.projects !== list) return;
    list.message = String(error.message || error).slice(0, 420);
  } finally {
    if (state.projects === list) {
      list.loading = false;
      $.ui.invalidate("ui.render");
    }
  }
}

export function projectControls($, event, state, selectProject) {
  const { Select, Text, Button } = $.ui.resolve(event);
  const list = state.projects;
  const controls = [];
  if (list.rows.length) {
    controls.push(Select({ key: "available-projects", label: "Available projects",
      value: list.rows.some(p => p.project_id === state.draftProject) ? state.draftProject : "",
      options: [{ value: "", label: "Select a project" },
        ...list.rows.map(p => ({ value: p.project_id, label: projectLabel(p) }))],
      onSelect: id => {
        if (state.projects === list && list.rows.some(p => p.project_id === id)) return selectProject(id);
      } }));
  }
  if (list.message) controls.push(Text({ children: list.message }));
  if (!list.loading) {
    if (list.next) controls.push(Button({ key: "more-projects", children: "More projects", onPress: () => {
      if (state.projects === list) return loadProjects($, state, list.next);
    } }));
    controls.push(Button({ key: "refresh-projects", children: "Refresh projects", onPress: () => loadProjects($, state) }));
  }
  return controls;
}
