# Measure two local text normalizers

This exercise runs two Python functions on ten hand-written English inputs. It uses no model, network service or external dataset. The results describe these fixtures only.

From the `compare-harness-components` directory, use Python 3.11+ with ReportLab 4 or 5 installed. Choose a fresh output directory outside the plugin.

~~~sh
python scripts/example_normalizers.py --out "$HOME/normalizer-run"
~~~

## What runs

[The example](../scripts/example_normalizers.py) freezes each input and its expected string before either function runs. **Trim edges** calls `strip()`. **Collapse spaces** adds a single operation that splits on whitespace and rejoins the words with one space. Both functions receive only the input string.

The [paired schedule](protocol.md) interleaves one call per function on each task. The script checks SHA-256 hashes of fixtures and configurations, including the selected function's source. A task passes on exact string equality. Three diagnostics check horizontal spacing, line endings and spacing before punctuation. A changed word sequence counts as a critical event.

## Read the two tables

The task table counts passes. The failure table counts misses. For example, `Room\tseven` must become `Room seven`. Only Collapse spaces passes that task, so the missed task appears under **Trim edges only** in the failure table. For `First floor\nMain entrance`, the line break must stay in place. Only Trim edges passes that task.

Across 20 completed calls, both functions pass four tasks. Only Trim edges passes one task, only Collapse spaces passes three and neither passes the remaining two. Timings cover each function call and vary between runs. With ten observations per function, the nearest-rank 95th percentile is the slowest observed call. Token use and cost are unmeasured.

The output directory contains `report.md` with its companion `reliability.svg`, plus a self-contained `report.pdf`. The remaining files are private records of the schedule, measurements, aggregate statistics and development cases.
