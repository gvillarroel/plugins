# Animated sea in one ink

Use colorset1 primary red `#9e1b32` on white for a one-ink sea. When contrast
falls below 3:1, automatic ink selects black or white. Honor explicit ink.
Use the [local renderer](../scripts/one_bit_sea.py) for a silent ocean loop
or a background under editable titles. Run from the Line World video root.
Python 3.11+, NumPy, Pillow, FFmpeg and FFprobe are sufficient. With uv,
replace `python` with `uv run --script`. Choose an unused output path.

```sh
python scripts/line_world.py film assets/examples/films/mar.json --project /path/to/sea-loop
python scripts/one_bit_sea.py --no-birds --density sparse --output out/sea.mp4
python scripts/one_bit_sea.py --size 1080x1920 --cell 3 --horizon .66 --no-birds --output out/vertical.mp4
python scripts/one_bit_sea.py --sun none --no-birds --ink "#9e1b32" --output out/waves.mov
```

| Request | Direction |
| --- | --- |
| Mar con pocos puntos | Use `sparse`, an unmarked upper sky and a few broken wave crests. Prefer a fixed camera. |
| Less detail | Increase `--cell` from 3 to 4 at 1080p. Try `--sun none --no-birds` for water and coast only. |
| More engraving | Try `--density medium`, then `rich`. Preserve the legibility of native text. |
| Different layout | Set `--sun left` to mirror the composition. Adjust `--horizon` from .36 to .76. Put text in the open sky, away from the entire flight path. |
| Motion | Use `--seconds 12 --fps 30` for one relaxed cycle. Longer durations slow the same wave train. Keep `--seed 7` for repeatable placement. |
| Transparent ink | Use MOV for a straight-alpha overlay. Set `--paper` to the expected backing for contrast checks. MP4 has an opaque paper color. |

The 1920×1080 default enlarges a 640×360 binary grid using nearest neighbors.
The renderer chooses a cell that divides both dimensions when omitted. For 1280×720 it chooses `--cell 2`. It uses a lower horizon in portrait. The default sky is still. Add `--birds` for flight or `--lighthouse` for a landmark only when the scene calls for them.
MP4 uses H.264 with BT.709 color. For sharper red edges on the same 640×360
grid use `--size 3840x2160 --cell 6`. For exact cutouts use MOV.

Keep the wave layer behind live content. For an intro only, trim to
`start <= t < end`. If it spans shots, preserve the same global time origin
and loop the clip without extra dissolves. For frame-based rendering, sample
`Ocean(...).frame(((t - start) % duration) / duration)` to obtain the ink mask.
Decode a representative frame, the last frame and the restart. Check that
the final transition is comparable to an ordinary motion step. Avoid a
duplicated final frame, randomized grain, camera zooms and global filters.

For stills, use the [separate layer commands](documentary-images.md#one-bit-artwork).
