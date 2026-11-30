// Exercise the same manifest expansion as a desktop MCPB host.
const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const path = require("node:path");
const { getMcpConfigForManifest, hasRequiredConfigMissing } = require("@anthropic-ai/mcpb");

async function check(extensionPath) {
  const manifest = JSON.parse(readFileSync(path.join(extensionPath, "manifest.json"), "utf8"));
  const cases = [
    [{}, ["false", "", ""]],
    [{ use_google_cloud: false }, ["false", "", ""]],
    [{ use_google_cloud: true }, ["true", "", ""]],
    [{ google_projects: "", google_locations: "   " }, ["false", "", "   "]],
    [{ use_google_cloud: true, google_projects: "first-project, 123456", google_locations: "us-east1, us-west1" },
      ["true", "first-project, 123456", "us-east1, us-west1"]],
    [{use_google_cloud: true, gcloud_path: "/opt/Catalog Tools/bin/gcloud"},
      ["true", "", "", "/opt/Catalog Tools/bin/gcloud"]],
  ];
  for (const [userConfig, [direct, projects, locations, executable = ""]] of cases) {
    assert.equal(hasRequiredConfigMissing({ manifest, userConfig }), false);
    const launch = await getMcpConfigForManifest({
      manifest, extensionPath, userConfig, systemDirs: {}, pathSeparator: path.sep,
    });
    assert.equal(launch.command, "uv");
    assert.ok(launch.args.includes(extensionPath));
    assert.ok(launch.args.some(arg => path.normalize(arg) === path.join(extensionPath, "main.py")));
    assert.deepEqual(launch.env, {
      KC_READER_DESKTOP_GCLOUD: direct,
      KC_READER_DESKTOP_PROJECTS: projects,
      KC_READER_DESKTOP_LOCATIONS: locations,
      KC_READER_DESKTOP_GCLOUD_PATH: executable,
    });
  }
  console.log(`Verified ${cases.length} launch configurations with the MCPB SDK.`);
}

check(path.resolve(process.argv[2])).catch(error => {
  console.error(error);
  process.exitCode = 1;
});
