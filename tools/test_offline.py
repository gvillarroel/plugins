#!/usr/bin/env python3
"""Run the lightweight plugin regressions without credentials or remote services."""

import os
from pathlib import Path
import subprocess
import sys


PLUGINS = Path(__file__).resolve().parents[1] / "plugins"

# Each installed skill owns its import path. Some ship unrelated modules with
# identical names, so never collect all tests into a single Python process.
SUITES = {
    "cloud-operations/skills/google-cloud-sku-pricing": ["test_sku_pricing"],
    "confluence-publishing/skills/roundtrip-confluence-pages": ["test_confluence_roundtrip"],
    "data-simulation/skills/simulation-data-lab": ["test_analyze_simulation_hypotheses"],
    "design-assets/skills/iconify-icon-search": ["test_iconify", "test_asset_io"],
    "harbor/skills/harbor-author-evaluation-datasets": ["test_consolidate_harbor_reports"],
    "knowledge-authoring/skills/build-specialized-skill": ["test_specialized_skill"],
    "knowledge-authoring/skills/compare-harbor-knowledge-reports": ["test_knowledge_reports"],
    "knowledge-tools/skills/openwiki-knowledge": ["test_client"],
    "knowledge-tools/skills/television": ["test_generate_bundle"],
    "knowledge-tools/skills/xerj": ["test_xerj_api.OfflineTests"],
    "openai-media/skills/generate-openai-media": ["test_openai_media"],
    "plugin-authoring/skills/desktop-plugin-ui": ["test_check_mcp_view", "test_check_skill_surface", "test_check_sources"],
    "reflex-xy/skills/reflex-xy": ["test_connected_spec"],
    "semantic-analysis/skills/index-knowledge-questions": ["test_question_index"],
    "store-studio/skills/create-printify-product": ["test_printify"],
    "vertex-ai-media/skills/generate-vertex-ai-media": ["test_vertex_media"],
    "workflow-engineering/skills/jev-batch-decisions": ["test_jev_batch"],
    "workflow-engineering/skills/pi-durable-evolution": ["test_verify_cited_answers"],
}
NODE_TESTS = [
    "agent-foundry/tests/skill-discovery.test.mjs",
    "agent-utilities/skills/delegate-map-reduce/scripts/check-coverage.test.mjs",
    "ui-touch-test/widget.test.cjs",
]


def main():
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", PYTHONUTF8="1")
    failures = []

    def run(label, cwd, command):
        print(f"\nRunning {label}", flush=True)
        try:
            subprocess.run(command, cwd=cwd, env=env, check=True, timeout=120)
        except (OSError, subprocess.SubprocessError) as error:
            print(error, file=sys.stderr)
            failures.append(label)

    for skill, tests in SUITES.items():
        run(skill, PLUGINS / skill / "scripts", [sys.executable, "-m", "unittest", *tests])
    run("Media commands", PLUGINS.parent / "tools", [sys.executable, "-m", "unittest", "test_media_cli"])
    run("Node tests", PLUGINS, ["node", "--test", *NODE_TESTS])
    run("Packaged touch card", PLUGINS / "ui-touch-test", [
        sys.executable, str(PLUGINS / "plugin-authoring/skills/desktop-plugin-ui/scripts/check_mcp_view.py"),
        "--tool", "abrir_prueba_tactil", "--", "node", "runtime/stdio.cjs",
    ])
    if failures:
        sys.exit("Failed suites\n" + "\n".join(failures))


if __name__ == "__main__":
    main()
