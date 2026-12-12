# D3 video operations

Use real D3 for the geometry that needs it. The copied runtime includes original
builders/exporters and their assets, but a synchronized SVG group is the normal
video output. Do not invoke a full dashboard or logo studio to get a simple mark.

## An animated target comparison

The [six-second example](../assets/examples/video-threshold.json) uses fictional order preparation times.
Its `threshold` is an optional object with a short `label` and a finite numeric `value` in
the same unit as the series. Replace the target only when there is evidence for it.
Remove `title` unless a visible heading is requested. The dashed rule, key and value
stay visible when an observation is missing. The vertical scale includes the target
even when all observations are above or below it. Numeric time and ISO dates both work.

Run these commands from outside the installed skill. Set `<skill-root>` to its path.

```text
uv run --script <skill-root>/scripts/video_chart.py build --data <skill-root>/assets/examples/video-threshold.json --project orders
uv run --script <skill-root>/scripts/video_chart.py export --project orders --width 1080 --height 1920 --svg review/orders.svg --screenshot review/orders.png --receipt review/orders.json --mp4 review/orders.mp4
```

Omit the colorset for automatic selection. Start with red and neutrals. If a
connected segment crosses the target or an observation touches it, give the
target, trace and progress rail separate colors in `colorset2`. A gap alone
cannot create a crossing. A comparison with many rows still uses two roles.
Use `--colorset auto` to remove a JSON pin, or name a colorset to lock it.
The same roles apply to the comparison bars, paired endpoints and secondary
equations in pooled rates. The CLI option overrides the JSON `colorset` at build time.
Export reads the saved choice and checks actual solid paints against the selected
roles in [video-colors.json](../assets/palettes/video-colors.json). Look for
`paletteMatchesScene` and `thresholdMatchesScale` in the receipt. Update the scene after
any palette or source edit. Portrait HD uses a stacked composition, with focus positions
reported in output pixels.

## Revising an existing chart

For a request such as “quita el título, corrige febrero y deja marzo sin dato”,
edit the project's `data.json`. Remove the `title` key, correct the February value
and keep March's date with an explicit `null`. Keep IDs, units and any requested
palette pin. For automatic selection, omit `colorset` or set it to `"auto"`.

```text
uv run --script <skill-root>/scripts/video_chart.py update --project orders
uv run --script <skill-root>/scripts/video_chart.py export --project orders --width 1080 --height 1920 --svg review/revised.svg --screenshot review/revised.png --receipt review/revised.json --mp4 review/revised.mp4
```

The update validates the data and recalculates the scene, including pooled totals
and automatic palette selection. It replaces only the stock `scene.html` and reports
`sceneChanged`. Existing exports stay intact. If the HTML or D3 runtime was customized
or built with another template, build a separate project from the edited JSON and
preserve the original. For an embedded chart, refresh its use in the parent film.

## Signed comparisons and dated series

For two to eight categories, use the existing `records` array and a shared unit.
Each nonzero bar grows to the right or left of a common zero. A zero has a dot
on the baseline. An explicit null has a missing-value label and an empty mark.
Set `signed` to show plus signs, or `focus` to keep one entity selected.

For narrated comparisons, use `focusCues` for timed emphasis in simple bars,
paired changes and rate comparisons. Bind each `target` to the stable row ID.
The intervals use seconds, in order and without overlap. Each starts at
`start`, releases at `end` and keeps the final pose when `end` equals the clip
duration. Between cues every row is neutral. Zero and missing values receive
an underline without inventing a bar. Pooled rates and timelines use their own
reveal sequence.

```json
{"unit":"USD","locale":"en-US","duration":4,
 "records":[{"id":"east","label":"East","value":-1200000,"sourceRow":8},
            {"id":"west","label":"West","value":null,"sourceRow":11}],
 "focusCues":[{"target":"west","start":0.5,"end":1.75},
              {"target":"east","start":2,"end":4}]}
```

Use `locale` for generated captions, dates and number formatting. In `es-ES`
and `en-US`, missing values read “Sin dato” and “No data” respectively. Supply
the category names, unit and target label in the intended language. The exporter
keeps each complete row in `sourceValues`, including an optional `sourceRow`
identifier or the original input record supplied by a brief.
If supplied, chart-level `source` and `sources` also appear in the receipt and
editable project. They add no visible credits.

For percentages, set `encoding` to `rate-comparison` or `pooled-rate`, use
`unit: "%"` and include `numerator`, `denominator` and `value` in each row.
Compute the percentage from the exact counts, rounding once to hundredths
with ties to even (1 of 32 gives 3.12%, 3 of 32 gives 9.38%). Use a null
value for a zero denominator. Pooling requires all counts and at least six
seconds. It divides total cases by total observations and shows the separate
equal-weight mean only when every group has a defined rate.

```json
{"title":"Weekly change","unit":"Price change (%)","duration":8,"signed":true,
 "records":[{"id":"equity","label":"Equities","value":-3.2},
            {"id":"bonds","label":"Bonds","value":1.6},
            {"id":"cash","label":"Cash","value":0},
            {"id":"other","label":"Other","value":null}]}
```

For a trend, supply one series with two or more distinct, increasing ISO dates.
Values are spaced by elapsed UTC days. A null breaks the line and adds a mark
on the missing-data rail. Include an explicit null when a scheduled observation
is missing. An irregular interval between two supplied values simply joins those
observations. The headline shows the value on the final calendar date, including
its missing status. Supply `locale` for the numeric and date labels.

Use `"revealObservations": true` to tell the story chronologically. The axes and positions are fixed from frame zero. Each point or missing mark appears when the cursor reaches its date, and the value and date above the plot follow the latest revealed record. The complete series stays visible through the last 35 percent of the clip. The ordinary `line_world.py from-brief` route uses this mode for a time-series binding.

```json
{"kind":"time-series","id":"air","title":"Temperatura exterior","unit":"°C",
 "duration":8,"locale":"es-ES","observations":[
  {"date":"2026-01-01","value":-2.5},{"date":"2026-01-02","value":1.1},
  {"date":"2026-01-06","value":null},{"date":"2026-01-10","value":3.4}]}
```

```text
uv run --script <skill-root>/scripts/video_chart.py build --data data.json --project film
uv run --script <skill-root>/scripts/video_chart.py export --project film --svg film/asset.svg --screenshot review/frame.png --receipt review/receipt.json
uv run --script <skill-root>/scripts/video_chart.py export --project film --width 390 --height 844 --fps 30 --at 4 --svg review/mobile.svg --screenshot review/mobile.png --receipt review/mobile.json --mp4 review/mobile.mp4
uv run --script <skill-root>/scripts/test_video_chart.py -v
```

Build in a new directory. The project ships its own D3 runtime and opens from
disk. After changing `data.json`, update the generated scene. Export checks
the complete embedded input against that file, including IDs, units, dates,
labels and cues. It also checks visible labels and values at the selected
reading pose. `--at` selects the SVG and PNG reading pose. Optional MP4 export needs
FFmpeg and renders the whole scene from clock zero at 24 fps by default.
Use even MP4 dimensions and integer `--fps` from 1 to 60. Match the parent film.
The receipt's `viewport`, `fps`, `duration`, `frameCount` and `locale` describe
the full timeline, including when exporting only a still. A partial last frame
counts once. For example, 2.2 seconds gives 55 frames at 25 fps or 53 at 24 fps.
After encoding, compare `movie.fps` and `movie.frames` to the requested clock.
Builds keep the 1920×1080 default for existing callers. Mobile viewports stack
labels and values above each quantitative mark and keep the unit visible.
Large signed amounts retain their exact source labels. Narrow axes prioritize
the zero and ends of the scale, then add intermediate tick labels where they fit.
Inspect `labelsClearOfMarks`, `pairwiseLabelClearance`, `localizedLabels` and `titleMatchesSource` in
the receipt. For dense inputs, check `details.markOverlaps` before deciding how to
reflow the shot. Keep every row and observation unless a shorter selection is requested.
The full plugin embeds its OFL-licensed Space Grotesk in the HTML and exported SVG for values, labels and headings. A standalone copy of the D3 skill can also run with system fonts. The date below the last value is positioned from actual text bounds with at least six SVG pixels of clearance.

The comparison moves one emphasis stroke and one marker over a complete,
stationary value bar. Each focus window has a reveal followed by a still hold.
The time series draws the line, advances a date guide and moves the date cursor.
Across a missing interval only the two date cues advance. The export records
the focus ID, screen coordinates, phase and active elements every second and
compares rendered track geometry every eighth of a second. It also measures
font size, label clearance, source values, visible numbers, solid paint, signed
scales, calendar positions, line gaps and repeated seeking in a real browser.
An export with a failed check returns a nonzero status and writes the receipt.

## Data and geometry

Use `d3.select(...).selectAll(...).data(records, d => d.id).join(...)` with stable
IDs. Use `scaleLinear` for measured positions and lengths, `scaleBand` for
discrete slots, `line`/`area` for ordered observations, `hierarchy` plus `tree`,
`pack`, `treemap` or `partition` for nested records. Use `Delaunay.from` for
neighbor/cell views and `geoPath` with a declared projection for geographic data.

Seed `randomLcg`; stop and pre-tick force simulations. Preserve one canonical
dataset, equal units and shared domains across linked representations. Keep
source record IDs on marks and expose sensible focus ports above labels.

The runtime inventory is available in `assets/vendor/` and the exact palette
in `assets/palettes/video-colors.json`. Automatic selection uses the shared
contrast and OKLab checks for simultaneously visible series and categories.
When colors repeat, keep direct labels and use a distinct line or shape for each group.
Locate actual filenames before wiring the
project; copy only the runtime files needed by the output. Keep all output
outside the copied skill bundle.

## Time contract

Build settled geometry once. Let `renderAt(t)` update reveal, selected paint,
markers or camera state from project timing. Use the parent's pure clock when
embedded. Keep controls in a separate preview. Export an SVG from the rendered
state after flattening computed presentation and local font dependencies.

## Useful pairings

Use table + bars/dumbbells for precise comparison, timeline + lines for events
and change, hierarchy + treemap/pack for membership and magnitude, Sankey +
matrix for direction and exact transfers. Do not add all possible chart types
to a production scene merely because the library supports them.

## Checks

Measure text and native bounds after fitting. Check zero values, shared scales,
missing data, direct labels, focus linkage, meaningful transitions and repeated
seeking. Check exact palette on actual computed paint, not source declarations.

Primary API references: [D3 API](https://d3js.org/api),
[hierarchy](https://d3js.org/d3-hierarchy),
[Delaunay](https://d3js.org/d3-delaunay).
