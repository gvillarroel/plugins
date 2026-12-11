// Run with pi --offline --no-session -e ./micro-choice.ts
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { Key, matchesKey, truncateToWidth, wrapTextWithAnsi } from "@earendil-works/pi-tui";

const command = "taxonomy-choice";
const usage = "Use /taxonomy-choice knowledge-modeling, /taxonomy-choice data-integration or /taxonomy-choice defer.";
const options = [
  {
    id: "knowledge-modeling",
    label: "Knowledge modeling",
    sibling: "Concept definition",
    evidence: "Relates equivalent, broader and narrower concepts.",
  },
  {
    id: "data-integration",
    label: "Data integration",
    sibling: "Schema mapping",
    evidence: "Connects independently described datasets.",
  },
] as const;

type OptionId = (typeof options)[number]["id"];
type Decision = {
  decisionId: "ontology-alignment-parent";
  optionId: OptionId | null;
  outcome: "selected" | "deferred";
};

export default function (pi: ExtensionAPI) {
  pi.registerMessageRenderer<Decision>(command, (message, _, theme) => ({
    render(width) {
      if (width < 1) return [];
      const tone = message.details?.outcome === "selected" ? "success" : "muted";
      return wrapTextWithAnsi(String(message.content), width)
        .map(line => theme.fg(tone, theme.bold(truncateToWidth(line, width))));
    },
    invalidate() {},
  }));

  pi.registerCommand(command, {
    description: "Resolve one primary-parent ambiguity. [knowledge-modeling|data-integration|defer]",
    handler: async (args, ctx) => {
      const emit = (content: string, details?: Decision) => {
        // Pi reserves plain stdout for the final assistant response.
        if (ctx.mode === "print") process.stderr.write(content + "\n");
        pi.sendMessage({ customType: command, content, details, display: true }, { triggerTurn: false });
      };
      const argument = args.trim();
      let answer: OptionId | undefined;
      if (argument) {
        answer = options.find(option => option.id === argument)?.id;
        if (!answer && argument !== "defer") {
          if (ctx.hasUI) ctx.ui.notify(usage, "warning");
          else emit(usage);
          return;
        }
      } else if (ctx.mode === "tui") {
        let cursor = 0;
        let evidence = false;
        answer = await ctx.ui.custom<OptionId | undefined>((tui, theme, _, done) => ({
          render(width) {
            if (width < 1) return [];
            const padding = width > 8 ? "  " : "";
            const columns = width - padding.length;
            const divider = theme.fg("border", "─".repeat(Math.min(54, columns)));
            const rows = [
              theme.bold("Where does Ontology alignment belong?"),
              theme.fg("muted", "Choose one primary parent."),
              divider,
            ];
            options.forEach((option, index) => {
              const label = `${String.fromCharCode(65 + index)}  ${theme.bold(option.label)}`;
              if (evidence) {
                rows.push(label, theme.fg("muted", `   ${option.evidence}`));
              } else {
                const selected = index === cursor;
                rows.push(
                  theme.fg(selected ? "accent" : "text", `${selected ? "●" : "○"} ${label}`),
                  theme.fg("dim", `     ├─ ${option.sibling}`),
                  theme.fg("dim", "     └─ ") + theme.fg("warning", "Ontology alignment"),
                );
              }
            });
            const hint = evidence
              ? "E / Esc to return to the same choice"
              : "↑/↓ choose · E evidence · Enter use · Esc defer";
            rows.push(divider, theme.fg("muted", hint));
            return rows.flatMap(row => wrapTextWithAnsi(row, columns))
              .map(line => padding + truncateToWidth(line, columns));
          },
          invalidate() {},
          handleInput(input) {
            if (matchesKey(input, "e")) {
              evidence = !evidence;
            } else if (matchesKey(input, Key.escape)) {
              if (!evidence) return done(undefined);
              evidence = false;
            } else if (evidence) {
              return;
            } else if (matchesKey(input, Key.enter)) {
              return done(options[cursor].id);
            } else if (matchesKey(input, Key.up) || matchesKey(input, Key.left)) {
              cursor = (cursor + options.length - 1) % options.length;
            } else if (matchesKey(input, Key.down) || matchesKey(input, Key.right)) {
              cursor = (cursor + 1) % options.length;
            } else {
              return;
            }
            tui.requestRender();
          },
        }));
      } else if (ctx.hasUI) {
        const labels = options.map(option => `${option.label} — beside ${option.sibling}`);
        const value = await ctx.ui.select(
          "Where should Ontology alignment belong?",
          [...labels, "Defer to the agent"],
          { timeout: 30000 },
        );
        answer = options.find((_, index) => labels[index] === value)?.id;
      } else {
        emit(usage);
        return;
      }

      const chosen = options.find(option => option.id === answer);
      const details: Decision = {
        decisionId: "ontology-alignment-parent",
        optionId: chosen?.id ?? null,
        outcome: chosen ? "selected" : "deferred",
      };
      const content = chosen
        ? `✓ Placement chosen: Ontology alignment → ${chosen.label}`
        : "Decision deferred. No placement chosen.";
      emit(content, details);
    },
  });
}
