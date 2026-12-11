import assert from "node:assert/strict";
import { test } from "node:test";
import { GhResolver, InvalidSkillDocumentError, parseSkillDocument } from "../runtime/dist/core/github.js";
import { filterTrustedSkills } from "../runtime/dist/core/scout.js";

const skill = { kind: "github", name: "audit", repo: "owner/tools", path: "audit/SKILL.md", track: "refs/heads/main" };
const document = (metadata) => `---\nname: audit\n${metadata}\n---\nPrivate instructions.`;

test("literal and folded descriptions expose only the advertised metadata", () => {
    for (const style of ["|", ">-", "|+", ">2- # folded"]) {
        const raw = document(`description: ${style}\n  Audit data\n\n  from a workbook.\nmetadata:\n  internal: hidden`);
        assert.deepEqual(parseSkillDocument(raw.replaceAll("\n", "\r\n"), skill.name), {
            name: skill.name, description: "Audit data from a workbook.", body: "Private instructions.",
        });
    }
});

test("scalar and absent descriptions preserve their existing semantics", () => {
    assert.equal(parseSkillDocument(document("description: 'It''s a tool'")).description, "It's a tool");
    assert.equal(parseSkillDocument(document('description: "|"')).description, "|");
    assert.equal(parseSkillDocument(document("metadata: {}")).description, "");
});

test("descriptions remain bounded and unique, and the configured name must match", () => {
    assert.throws(() => parseSkillDocument(document("description: |\n  " + "x".repeat(1001))), /exceeds 1000/);
    assert.throws(() => parseSkillDocument(document("description: >\n  First\ndescription: Second")), /at most one/);
    assert.throws(() => parseSkillDocument(document("description: |\n  Test"), "other"), InvalidSkillDocumentError);
});

test("scout finds accented words in pinned multiline descriptions without returning the body", async () => {
    const sha = "a".repeat(40);
    const resolver = new GhResolver(async (_file, args) => {
        if (args.includes(".object.sha")) return sha;
        assert.ok(args.includes(`ref=${sha}`));
        return document("description: >-\n  Revisa archivos\n  con información financiera");
    });
    const found = await filterTrustedSkills("informacion.", [skill], resolver);
    assert.deepEqual(found, [{ ...skill, description: "Revisa archivos con información financiera" }]);
    assert.deepEqual(await filterTrustedSkills("private", [skill], resolver), []);
});
