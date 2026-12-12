# Dedicated producer copies

Add a skill to Line World when it supports a specific part of making these
films. Document where `line-world-video` should use it and which asset or check
it contributes. The current specialized producer skills are
materialized from the current general D3, Mermaid, Iconify and HyperFrames
Explainer runtime bundles. Keep the general canonical sources intact; apply
video changes only to the distributable copies.

The [Three.js producer](../../line-world-threejs/SKILL.md) is native to this plugin.
Keep its two bundled Three.js modules at the same revision. It shares the video
palette, browser discovery and transparent export code with this orchestrator.
Run its [render tests](../../line-world-threejs/scripts/test_three_shot.py) after
changing any of these resources. It has no generated profile copy.

## Profile sources

- [Shared video contract](../assets/plugin-profiles/video-contract.md)
- [D3 instructions](../assets/plugin-profiles/line-world-d3.md.in)
- [Mermaid instructions](../assets/plugin-profiles/line-world-mermaid.md.in)
- [Icon instructions](../assets/plugin-profiles/line-world-icons.md.in)
- [HyperFrames instructions](../assets/plugin-profiles/line-world-hyperframes.md.in)
- [Native Mermaid video finish](../assets/plugin-profiles/video_style.py)
- [Shipping D3 builder](../../line-world-d3/scripts/video_chart.py), [palette selector](../../line-world-d3/scripts/palette_policy.py), [responsive scene](../../line-world-d3/assets/templates/video-chart.html), [geometry checks](../../line-world-d3/scripts/video_chart_audit.js) and [timed attention check](../../line-world-d3/scripts/video_chart_motion_audit.js). Copy all five together when materializing a producer.
- [D3 operations](../assets/plugin-profiles/d3-operations.md.in)
- [Mermaid operations](../assets/plugin-profiles/mermaid-operations.md.in)
- [Icon operations](../assets/plugin-profiles/icons-operations.md.in)
- [HyperFrames operations](../assets/plugin-profiles/hyperframes-operations.md.in)

These are output resources for the plugin packager, not additional ambient
skills to load during an ordinary standalone run. Each resulting producer
bundle contains its own instructions, shared contract and original runtime.
General human-readable galleries and document guidance are omitted from these
copies. Each has a compact producer-operations reference for needed syntax and
export details; original executable resources remain available in the copy.

## Default decisions

Use simple geometry, white surfaces, neutral strokes, red focus and a single
seekable parent clock. Omit unrequested titles, subtitle bands, chapter badges,
closing slogans, promotional cards, decorative gradients, drop shadows, stock
embellishments and standalone preview chrome. Preserve actual data marks,
essential legends, units, notation and useful entity labels.

Give red the leading role and use light or medium grays for context. For D3
and Three.js categories in colorset1, alternate from opposite ends of the gray
scale after red (900, 100, 800, 200, 700, 300, 600, 400, 500). Keep charcoal
for text and fine detail. Reserve black for a last contrast need.
Every materialized copy receives the private red/gray-first palette and records
its hash. Avoid large dark neutral fills, including imported quantitative bands.

Partition the complete frame, put margins inside sections, choose complementary
views, connect stable entity IDs and budget reading time. Expose pure time-based
state rather than independent producer playback. Use colorset2 only for a
documented category distinction.

## Materialization and verification

Run `python scripts/sync_producer_profiles.py --write` from the video skill
after editing these producers. Its read-only default detects stale copies.
The shipping D3 skill owns its builder, palette selector, chart HTML and two browser audits.
The five paths and their fingerprints are listed in its `video-profile.json`.
A packager using the older `video_chart.py.in` entry point must bring the
HTML, palette selector and both audit scripts to those same relative locations.

Record original skill name, source digest, profile digest, shared-contract
digest and any executable patch in each copied skill's `video-profile.json`.
The Mermaid renderer patch must replace exactly one known import/call site;
fail clearly on upstream drift. Its native video finish preserves quantitative
geometry, removes automatic diagram headings and gives CS1 items borderless
gray/red surfaces while retaining white outlined groups. It leaves contextual
words to the parent story.

Validate each materialized skill bundle, check profile names and runtime
resources, execute the patched Mermaid renderer against real source, inspect
rendered style and metadata, and perform an isolated integration test. Keep
these checks separate from standalone orchestrator forward tests. Do not claim
that copied producers were individually release-tested unless their runs exist.
