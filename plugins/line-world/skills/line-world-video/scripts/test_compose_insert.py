"""Composite real transparent animation clips and verify pixels on both sides of each cut."""
import json
from fractions import Fraction
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import compose_insert as studio


def ffmpeg(*args):
    return subprocess.check_output(["ffmpeg", "-nostdin", "-v", "error", *map(str, args)])


class ClockTests(unittest.TestCase):
    def test_square_pixel_width_precedes_the_display_rotation(self):
        for sar, angle, expected in [("1:1", 90, (108, 144)), ("4:3", 0, (192, 108)),
                                     ("4:3", -90, (108, 192)), ("8:9", 180, (128, 108)),
                                     ("40:33", 0, (174, 108)), ("N/A", 0, (144, 108))]:
            frame = dict(width=144, height=108, sample_aspect_ratio=sar, side_data_list=[dict(rotation=angle)])
            upright = studio.display_picture(frame, Path("phone.mp4"))
            self.assertEqual((upright["width"], upright["height"]), expected)
            self.assertEqual(frame["width"], 144)
        for sar, angle in [("1:1", 45), ("1:0", 0), ("-2:1", 0)]:
            with self.assertRaises(ValueError):
                studio.display_picture(dict(width=144, height=108, sample_aspect_ratio=sar,
                                            side_data_list=[dict(rotation=angle)]), Path("bad.mp4"))

    def test_fractional_clock_and_frame_based_times(self):
        rate = Fraction(30000, 1001)
        for value, expected in [("90f", 90), ("00:03.003", 90), ("00:03.004", 91),
                                ("1:01:00.500", 109706), ("00:00:03,003", 90), ("3003/1000", 90)]:
            self.assertEqual(studio.frame_at(value, rate, "cut"), expected)
        for value in ("17.5f", "-1f", "00:03:60", "3.5:03", True, None, "nan"):
            with self.assertRaises(ValueError):
                studio.frame_at(value, rate, "cut")


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "Requires FFmpeg.")
class InsertTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        self.movie = self.root / "versión #2.mp4"
        self.report = self.root / "QA.json"

    def video(self, audio=None, rate=24):
        path = self.root / "original.mov"
        sound = ["-f", "lavfi", "-i", "sine=f=780:r=48000:d=2", "-c:a", audio] if audio else []
        ffmpeg("-f", "lavfi", "-i", f"color=blue:s=128x72:r={rate}:d=2", *sound, "-c:v", "libx264", path)
        return path

    def insert(self, size="128x72", rate=24, frames=12, alpha="1", name="overlay.mov"):
        path = self.root / name
        graphic = (f"color=black@0:s={size}:r={rate},format=argb,"
                   f"drawbox=x=iw/4:y=ih/4:w=iw/2:h=ih/2:color=red@{alpha}:t=fill:replace=1")
        ffmpeg("-f", "lavfi", "-i", graphic, "-frames:v", frames, "-c:v", "qtrle", "-pix_fmt", "argb", path)
        return path

    def still(self, name="etiqueta.png", size="128x72", background="black@0"):
        path = self.root / name
        ffmpeg("-f", "lavfi", "-i",
               f"color={background}:s={size},format=rgba,"
               "drawbox=x=iw/4:y=ih/4:w=iw/2:h=ih/2:color=lime:t=fill:replace=1",
               "-frames:v", "1", "-pix_fmt", "rgba", "-threads:v", "1", path)
        return path

    def samples(self):
        pixels = ffmpeg("-i", self.movie, "-f", "rawvideo", "-pix_fmt", "rgb24", "-")

        def at(index, x=64):
            start = 3 * (index * 128 * 72 + 36 * 128 + x)
            return tuple(pixels[start:start + 3])
        return at

    def test_script_resizes_and_retimes_with_exact_sound_and_half_open_cut(self):
        video, layer = self.video("aac"), self.insert("192x108", 10, 5)
        result = json.loads(subprocess.check_output([
            sys.executable, studio.__file__, "--video", video, "--insert", layer, "--at", ".49",
            "--output", self.movie, "--report", self.report]))
        self.assertEqual(result, json.loads(self.report.read_text(encoding="utf-8")))
        self.assertEqual((result["frames"], result["start_frame"], result["end_frame_exclusive"]), (48, 12, 24))
        self.assertEqual(result["audio"], [dict(mode="copy", codec="aac", packets_verified=True)])
        self.assertEqual(studio.audio_hash(video, 0), studio.audio_hash(self.movie, 0))
        self.assertEqual(result["output_sha256"], studio.digest(self.movie))
        at = self.samples()
        for f in range(48):
            self.assertGreater(at(f, 8)[2], 235)
            self.assertGreater(at(f)[0 if 12 <= f < 24 else 2], 235, (f, at(f)))

    def test_partial_alpha_and_audio_conversion(self):
        result = studio.compose(self.video("pcm_s16le"), self.insert(alpha="0.5"), "0", self.movie)
        self.assertEqual(result["audio"][0]["mode"], "encode")
        self.assertEqual(result["audio"][0]["codec"], "aac")
        at = self.samples()
        for f in (0, 11):
            red, green, blue = at(f)
            self.assertTrue(110 < red < 146 and 110 < blue < 146 and green < 12, at(f))
        self.assertGreater(at(12)[2], 235)

    def test_prepared_widescreen_art_fits_anamorphic_source_after_even_rounding(self):
        source = self.root / "anamorphic.mp4"
        ffmpeg("-f", "lavfi", "-i", "color=blue:s=180x120:r=25:d=1,setsar=32/27", "-c:v", "libx264", source)
        result = studio.compose(source, self.still(), "0f", self.movie, until="25f")
        self.assertEqual((result["width"], result["height"]), (214, 120))
        with self.assertRaisesRegex(ValueError, "aspect"):
            studio.compose(source, self.still("wrong.png", size="128x74"), 0, self.root / "wrong.mp4", until=1)

    def test_labeled_phone_corners_stay_upright_and_the_source_is_untouched(self):
        if b"-display_rotation" not in ffmpeg("-h", "full"):
            self.skipTest("The test encoder cannot write a display matrix.")
        raw = self.root / "camera.mp4"
        ffmpeg("-f", "lavfi", "-i", "color=blue:s=144x108:r=24000/1001:d=1,"
               "drawbox=x=0:y=0:w=72:h=108:color=red:t=fill,setsar=8/9", "-c:v", "libx264", raw)
        for angle, w, h, top_color in [(0,128,108,0), (90,108,128,2), (-90,108,128,0), (180,128,108,2)]:
            with self.subTest(angle=angle):
                camera = self.root / f"phone-{angle}.mp4"
                output = self.root / f"display-{angle}.mp4"
                ffmpeg("-display_rotation", angle, "-i", raw, "-c", "copy", camera)
                original = studio.digest(camera)
                layer = self.still(f"pose-{angle}.png", f"{w}x{h}")
                result = studio.compose(camera, layer, "0f", output, until="24f")
                self.assertEqual(studio.digest(camera), original)
                self.assertEqual((result["width"], result["height"], result["fps"]), (w,h,"24000/1001"))
                self.assertEqual(result["source_picture"]["sample_aspect_ratio"], "8:9")
                video = studio.streams_of(output)[0]
                self.assertEqual(video.get("sample_aspect_ratio", "1:1"), "1:1")
                self.assertFalse(any(s.get("rotation", 0) for s in video.get("side_data_list", [])))
                data = ffmpeg("-i", output, "-frames:v", 1, "-pix_fmt", "rgb24", "-f", "rawvideo", "-")
                for x,y,channel in [(8,8,top_color), (w-8,h-8,2-top_color), (w//2,h//2,1)]:
                    self.assertGreater(data[3*(y*w+x)+channel], 235)

    def test_two_selectable_subtitles_keep_text_language_timing_and_default(self):
        video = self.root / "captions.mp4"
        for language, content in [("spa", "¿Cuándo llegó?"), ("eng", "When did it arrive?")]:
            (self.root / f"{language}.srt").write_text(
                f"1\n00:00:00,250 --> 00:00:01,100\n{content}\n\n"
                f"2\n00:00:01,500 --> 00:00:01,800\n{language}\n", encoding="utf-8")
        ffmpeg("-i", self.video("aac"), "-i", self.root / "spa.srt", "-i", self.root / "eng.srt",
               "-map", "0", "-map", "1", "-map", "2", "-c", "copy", "-c:s", "mov_text",
               "-metadata:s:s:0", "language=spa", "-metadata:s:s:1", "language=eng",
               "-disposition:s:0", "0", "-disposition:s:1", "default", video)
        mov = self.root / "captions.mov"
        ffmpeg("-i", video, "-map", "0", "-c", "copy", mov)
        layer = self.still()
        for source in (video, mov):
            with self.subTest(source=source.name):
                output = self.root / (source.name + "-edited.mp4")
                result = studio.compose(source, layer, "00:00:00,250", output, until="1.25")
                self.assertEqual([(s["codec"], s["language"], s["default"]) for s in result["subtitles"]],
                                 [("mov_text", "spa", False), ("mov_text", "eng", True)])
                self.assertEqual(result["subtitles"], studio.subtitle_tracks(source, studio.streams_of(source)))
                self.assertTrue(result["audio"][0]["packets_verified"])
                for index in range(2):
                    def subtitles(path):
                        return ffmpeg("-i", path, "-map", f"0:s:{index}", "-f", "srt", "-")
                    self.assertEqual(subtitles(source), subtitles(output))

    def test_single_png_matches_each_frame_on_fractional_source(self):
        video = self.video("aac", rate="30000/1001")
        result = json.loads(subprocess.check_output([
            sys.executable, studio.__file__, "--video", video, "--insert", self.still(size="256x144"),
            "--at", "00:00.350", "--until", "30f", "--output", self.movie]))
        self.assertEqual((result["start_frame"], result["end_frame_exclusive"]), (11, 30))
        self.assertAlmostEqual(result["actual_end_s"], 1.001)
        self.assertTrue(result["audio"][0]["packets_verified"])
        at = self.samples()
        for index in range(result["frames"]):
            self.assertGreater(at(index)[1 if 11 <= index < 30 else 2], 235)
            self.assertGreater(at(index, 8)[2], 235)

    def test_one_bit_indexed_png_keeps_ink_and_transparent_paper(self):
        try:
            from PIL import Image
        except ImportError:
            self.skipTest("Pillow creates the indexed PNG and APNG fixtures.")
        path = self.root / "tinta.png"
        art = Image.new("P", (128, 72), 0)
        art.putpalette([255, 255, 255, 158, 27, 50])
        art.paste(1, (32, 18, 96, 54))
        art.save(path, bits=1, transparency=0)
        studio.compose(self.video(), path, "5f", self.movie, until="6f")
        at = self.samples()
        for actual, expected in zip(at(5), (158, 27, 50)):
            self.assertLess(abs(actual - expected), 8)
        for background in (at(4), at(5, 8), at(6)):
            self.assertGreater(background[2], 235)
        animated = self.root / "motion.png"
        art.convert("RGBA").save(animated, save_all=True,
                                 append_images=[Image.new("RGBA", (128, 72))], duration=100)
        with self.assertRaisesRegex(ValueError, "still PNG"):
            studio.inspect_png(animated)

    def test_adjacent_stills_and_mixed_rates_share_a_single_output_clock(self):
        still = self.still()
        red = self.insert(rate=10, frames=5)
        plan = self.root / "timeline.json"
        plan.write_text(json.dumps([
            dict(insert=still.name, at="0f", until="1f"),
            dict(insert=red.name, at="1f"),
            dict(insert=still.name, at="13f", until="00:00.725"),
            dict(insert=still.name, at="1", until="2")]))
        studio.compose(self.video(), output=self.movie, timeline=plan)
        at = self.samples()
        for index in range(48):
            color = 0 if 1 <= index < 13 else 2 if 18 <= index < 24 else 1
            self.assertGreater(at(index)[color], 235, (index, at(index)))

    def test_invalid_still_clock_or_alpha_leaves_no_output(self):
        video, still, movie = self.video(), self.still(), self.insert()
        opaque = self.still("opaque.png", background="white")
        for insert, start, until in [(still, 0, None), (still, 1, 1), (still, .01, .02),
                                     (still, 0, "49f"), (movie, 0, 1), (opaque, 0, 1)]:
            with self.subTest(insert=insert, start=start, until=until), self.assertRaises(ValueError):
                studio.compose(video, insert, start, self.movie, self.report, until=until)
            self.assertFalse(self.movie.exists())
            self.assertFalse(self.report.exists())

    def test_vertical_hd_full_alpha_range_rejects_empty_and_opaque_but_keeps_sparse_ink(self):
        source = self.root / "vertical.mp4"
        ffmpeg("-f", "lavfi", "-i", "color=white:s=720x1280:r=24", "-frames:v", 2, "-c:v", "libx264", source)
        path = self.root / "ink.png"
        for background in ("black@0", "black@1"):
            ffmpeg("-y", "-f", "lavfi", "-i", f"color={background}:s=720x1280,format=rgba",
                   "-frames:v", 1, "-threads:v", 1, path)
            with self.assertRaisesRegex(ValueError, "transparent"):
                studio.compose(source, path, "0f", self.movie, until="2f")
            self.assertFalse(self.movie.exists())
        ffmpeg("-y", "-f", "lavfi", "-i", "color=white@0:s=720x1280,format=rgba,"
               "drawbox=x=247:y=634:w=1:h=1:color=0x9e1b32:t=fill:replace=1",
               "-frames:v", 1, "-threads:v", 1, path)
        result = studio.compose(source, path, "0f", self.movie, until="2f")
        self.assertTrue(result["alpha_verified"])

    def test_internal_animation_cues_never_arrive_early_when_resampling(self):
        layer = self.root / "two.mov"
        ffmpeg("-f", "lavfi", "-i",
               "color=black@0:s=128x72:r=10:d=0.5,format=argb,"
               "drawbox=x=32:y=18:w=64:h=36:color=red:t=fill:replace=1:enable='lt(n,2)',"
               "drawbox=x=32:y=18:w=64:h=36:color=lime:t=fill:replace=1:enable='gte(n,2)'",
               "-c:v", "qtrle", "-pix_fmt", "argb", layer)
        studio.compose(self.video(), layer, ".5", self.movie)
        at = self.samples()
        # Source cue .2 s lands at ceil(.2 * 24) = 5 in the new clock.
        for f in range(12, 24):
            self.assertGreater(at(f)[0 if f < 17 else 1], 235, (f, at(f)))

    def test_fractional_rate_insert_ends_on_last_frame(self):
        report = studio.compose(self.video(rate="30000/1001"), self.insert(rate=24, frames=12),
                                "1.5015", self.movie)
        self.assertEqual(report["audio"], [])
        self.assertEqual(report["fps"], "30000/1001")
        self.assertEqual((report["start_frame"], report["end_frame_exclusive"]), (45, 60))
        at = self.samples()
        self.assertGreater(at(44)[2], 235)
        self.assertGreater(at(45)[0], 235)
        self.assertGreater(at(59)[0], 235)

    def test_ten_layers_one_encode_mixed_inputs_gaps_and_repeated_assets(self):
        folder = self.root / "horizontal"
        folder.mkdir()
        red = self.insert("192x108", 12, 2, name="horizontal/Rótulo #1.mov")
        dim = self.insert("128x72", 24, 4, alpha="0.5", name="horizontal/medio.mov")
        self.assert_stack(red, dim, 10)

    def test_ten_compatible_layers_share_one_decoder(self):
        red = self.insert("192x108", 24, 4, name="Rótulo d'abril #1.mov")
        dim = self.insert("192x108", 24, 4, alpha="0.5", name="medio.mov")
        self.assert_stack(red, dim, 1)

    def test_late_graphics_do_not_queue_whole_clips_while_waiting(self):
        if b"-filter_buffered_frames" not in ffmpeg("-h", "full"):
            self.skipTest("This FFmpeg version cannot cap filter graph buffering.")
        video = self.root / "intro.mov"
        ffmpeg("-f", "lavfi", "-i", "color=blue:s=128x72:r=24:d=12", "-c:v", "libx264", video)
        layer = self.insert(frames=72)
        with patch.object(studio, "FFMPEG", [*studio.FFMPEG, "-filter_buffered_frames", "48"]):
            result = studio.compose(video, layer, 9, self.movie)
        self.assertEqual(result["decoded_frames"], 288)
        at = self.samples()
        self.assertGreater(at(215)[2], 235)
        self.assertGreater(at(216)[0], 235)
        self.assertGreater(at(287)[0], 235)

    def assert_stack(self, red, dim, decoders):
        starts = [0, 4, 8, 13, 17, 21, 27, 31, 35, 44]
        entries = [dict(at=n / 24, insert=(red if i % 2 == 0 else dim).relative_to(self.root).as_posix())
                   for i, n in enumerate(starts)]
        timeline = self.root / "lista.json"
        timeline.write_text(json.dumps(entries, ensure_ascii=False), encoding="utf-8-sig")
        video = self.video("aac")
        with patch.object(studio, "overlay_graph", wraps=studio.overlay_graph) as graph:
            result = studio.compose(video, output=self.movie, timeline=timeline)
            graph.assert_called_once()
            self.assertEqual(len(graph.call_args.args[0]), decoders)
        self.assertEqual([r["start_frame"] for r in result["inserts"]], starts)
        self.assertTrue(all(r["alpha_verified"] for r in result["inserts"]))
        self.assertEqual(result["frames"], 48)
        self.assertTrue(result["audio"][0]["packets_verified"])
        at = self.samples()
        for f in range(48):
            layer = next((i for i, start in enumerate(starts) if start <= f < start + 4), None)
            red, green, blue = at(f)
            if layer is None:
                self.assertGreater(blue, 235, (f, at(f)))
            elif layer % 2 == 0:
                self.assertGreater(red, 235, (f, at(f)))
            else:
                self.assertTrue(110 < red < 146 and 110 < blue < 146, (f, at(f)))

    def test_bad_plan_or_one_empty_layer_stops_before_publication(self):
        video, layer = self.video(), self.insert()
        timeline = self.root / "bad.json"
        empty = self.insert(alpha="0", name="empty.mov")
        valid = dict(insert=layer.name, at=0)
        for plan in [[], [valid, valid], [valid, dict(insert=layer.name, at="1/3")],
                     [dict(insert=layer.name, at=1), valid], [dict(insert=layer.name)],
                     [dict(insert="../x.mov", at=0)], [dict(insert=str(layer), at=0)],
                     [dict(insert="https://example.invalid/layer.mov", at=0)],
                     [dict(insert=layer.name, at=True)], [valid, dict(insert=empty.name, at=.5)]]:
            timeline.write_text(json.dumps(plan))
            with self.subTest(plan=plan), self.assertRaises(ValueError):
                studio.compose(video, output=self.movie, report=self.report, timeline=timeline)
            self.assertFalse(self.movie.exists())
            self.assertFalse(self.report.exists())
        with self.assertRaisesRegex(ValueError, "either"):
            studio.compose(video, layer, 0, self.movie, timeline=timeline)

    def test_incompatible_sources_never_publish(self):
        video, layer = self.video(), self.insert()
        for offset in ("-0.1", "1.51", "nan", "1/0"):
            with self.subTest(at=offset), self.assertRaises(ValueError):
                studio.compose(video, layer, offset, self.movie, self.report)
        with self.assertRaisesRegex(ValueError, "aspect"):
            studio.compose(video, self.insert("72x128", name="phone.mov"), 0, self.movie, self.report)
        with self.assertRaisesRegex(ValueError, "transparent"):
            studio.compose(video, self.insert(alpha="0", name="empty.mov"), 0, self.movie, self.report)
        self.assertFalse(self.movie.exists())
        self.assertFalse(self.report.exists())
        self.report.write_bytes(b"original")
        with self.assertRaisesRegex(ValueError, "replace"):
            studio.compose(video, layer, 0, self.movie, self.report)
        self.assertEqual(self.report.read_bytes(), b"original")

    def test_last_second_collision_preserves_other_output_and_rolls_back_report(self):
        video, layer = self.video(), self.insert()
        publish = studio.publish

        def competing_writer(source, dest):
            if dest == self.movie:
                self.movie.write_bytes(b"other editor")
            publish(source, dest)

        with patch.object(studio, "publish", competing_writer), self.assertRaises(FileExistsError):
            studio.compose(video, layer, 0, self.movie, self.report)
        self.assertEqual(self.movie.read_bytes(), b"other editor")
        self.assertFalse(self.report.exists())


if __name__ == "__main__":
    unittest.main()
