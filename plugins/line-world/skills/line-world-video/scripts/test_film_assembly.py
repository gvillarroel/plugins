"""Exercise the real MP4 mux, decode and cut checks with local synthetic shots."""
from array import array
from fractions import Fraction
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch
import wave

import film_assembly as film
from narration_track import attach, digest, picture_hash


@unittest.skipUnless(shutil.which("ffprobe") and shutil.which("ffmpeg"), "Requires FFmpeg")
class FilmAssembly(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.target = self.root / "film.mp4"

    def shot(self, color, frames, channels=0, fps=24, size="1280x720", tick=None, movie_scale=48000):
        path = self.root / f"Vídeo '{color}' {len(list(self.root.iterdir()))}.mp4"
        command = ["ffmpeg", "-nostdin", "-v", "error", "-f", "lavfi", "-i",
                   f"color={color}:size={size}:rate={fps}"]
        if channels:
            command.extend(["-f", "lavfi", "-i", "sine=sample_rate=48000",
                            "-ac", str(channels), "-c:a", "aac"])
        if tick:
            command.extend(["-video_track_timescale", str(tick)])
        subprocess.run([*command, "-t", str(float(frames / fps)), "-c:v", "libx264", "-preset", "veryfast",
                        "-pix_fmt", "yuv420p", "-movie_timescale", str(movie_scale), str(path)], check=True)
        return path

    def probe(self, path):
        command = ["ffprobe", "-v", "error", "-show_streams", "-of", "json", str(path)]
        return json.loads(subprocess.check_output(command))["streams"]

    def test_mixed_sdr_matrices_keep_the_original_samples_and_signalling(self):
        paths=[]
        for matrix in ("bt709","bt470bg"):
            path=self.root/(matrix+".mp4")
            subprocess.run(["ffmpeg","-v","error","-f","lavfi","-i","smptebars=s=640x360:r=24",
                            "-frames:v","12","-c:v","libx264","-pix_fmt","yuv420p","-colorspace",matrix,
                            "-color_range","tv",str(path)],check=True)
            paths.append(path)
        report=film.assemble([*paths,paths[0]],self.target)
        self.assertTrue(report["verification"]["framecrc_match"])
        labels=film._color_labels(self.target,film._inspect(self.target))
        self.assertEqual([labels[i]["color_space"] for i in (0,12,24)],["bt709","bt470bg","bt709"])
        specs={p:film._inspect(p) for p in paths}
        with self.assertRaisesRegex(ValueError,"colour information"):
            film._check_colors(paths[::-1],specs,self.target,film._inspect(self.target))

    def test_repeated_shot_keeps_its_hold_and_each_cut(self):
        red = self.shot("red", 7)
        gray = self.shot("gray", 8)
        receipt = film.assemble([red, gray, red], self.target)
        self.assertEqual(receipt["frames"], 22)
        self.assertEqual(receipt["shot_frames"], [7, 8, 7])
        self.assertEqual(receipt["duration_s"], 22 / 24)
        self.assertFalse(receipt["audio"])
        self.assertTrue(receipt["verification"]["framecrc_match"])
        self.assertEqual(receipt["output_sha256"], hashlib.sha256(self.target.read_bytes()).hexdigest())
        with self.assertRaisesRegex(ValueError, "unused"):
            film.assemble([red], self.target)
        self.assertEqual(receipt["output_sha256"], hashlib.sha256(self.target.read_bytes()).hexdigest())

    def test_silent_shots_stay_silent_between_mono_and_stereo_clips(self):
        silent = self.shot("white", 7)
        mono = self.shot("gray", 8, channels=1)
        stereo = self.shot("red", 10, channels=2)
        receipt = film.assemble([silent, mono, silent, stereo], self.target)
        self.assertTrue(receipt["audio"])
        self.assertEqual(receipt["verification"]["audio_channels"], 2)
        self.assertEqual(receipt["verification"]["audio_samples"], 64000)
        raw = subprocess.check_output(["ffmpeg", "-v", "error", "-i", str(self.target),
                                       "-map", "0:a:0", "-ac", "1", "-f", "s16le", "-"])
        pcm = array("h", raw)
        # Ignore AAC overlap immediately around an audible cut.
        for start, end, audible in [(0, 7, False), (7, 15, True), (15, 22, False), (22, 32, True)]:
            peak = max(abs(v) for v in pcm[start * 2000 + 1024:end * 2000 - 1024])
            self.assertEqual(peak > 1000, audible)

    def test_single_shot_is_bit_exact(self):
        shot = self.shot("white", 8, channels=1)
        film.assemble([shot], self.target)
        self.assertEqual(shot.read_bytes(), self.target.read_bytes())

    def test_project_format_and_samples_survive_different_mp4_clocks(self):
        for fps, width, height in [(12, 160, 90), (25, 128, 128), (30, 90, 160), (60, 96, 128)]:
            with self.subTest(fps=fps):
                size = f"{width}x{height}"
                voice = self.shot("red", 7, 1, fps, size, tick=fps * 500, movie_scale=1000)
                silent = self.shot("gray", 8, 0, fps, size, tick=fps * 250)
                target = self.root / f"film-{fps}.mp4"
                result = film.assemble([voice, silent, voice], target, width=width, height=height, fps=fps)
                video, audio = self.probe(target)
                self.assertEqual((result["fps"], result["width"], result["height"]), (fps, width, height))
                self.assertEqual((video["width"], video["height"]), (width, height))
                self.assertEqual(Fraction(video["avg_frame_rate"]), fps)
                self.assertEqual(Fraction(video["time_base"]) * video["duration_ts"], Fraction(22, fps))
                self.assertEqual((video["start_pts"], audio["start_pts"]), (0, 0))
                self.assertEqual((int(video["nb_frames"]), result["frames"]), (22, 22))
                self.assertEqual(result["video_encoding"], "copy")
                self.assertEqual(result["verification"]["audio_samples"], 22 * 48000 // fps)
                self.assertEqual(audio["duration_ts"], 22 * 48000 // fps)

    def test_fractional_samples_round_at_the_cumulative_boundary(self):
        shot = self.shot("red", 7, 1, 29, "96x128")
        result = film.assemble([shot] * 5, self.target)
        expected = round(Fraction(35 * 48000, 29))
        self.assertNotEqual(expected, 5 * round(Fraction(7 * 48000, 29)))
        self.assertEqual(result["verification"]["audio_samples"], expected)
        video, audio = self.probe(self.target)
        self.assertEqual(Fraction(video["time_base"]) * video["duration_ts"], Fraction(35, 29))
        self.assertEqual(audio["duration_ts"], expected)

    def test_single_rounded_aac_track_is_realigned(self):
        shot = self.shot("white", 7, 1, 60, "90x160", movie_scale=1000)
        result = film.assemble([shot], self.target)
        self.assertEqual(result["verification"]["audio_samples"], 5600)
        self.assertEqual(self.probe(self.target)[1]["duration_ts"], 5600)
        self.assertTrue(result["verification"]["framecrc_match"])

    def test_single_frame_insert_keeps_decode_order(self):
        insert = self.shot("white", 1, fps=60, size="90x160")
        shot = self.shot("red", 7, fps=60, size="90x160")
        result = film.assemble([shot, insert, shot], self.target)
        self.assertEqual(result["shot_frames"], [7, 1, 7])
        self.assertEqual(result["verification"]["decoded_frames"], 15)

    def test_attached_voice_uses_full_frame_duration_and_nearest_sample(self):
        for fps, frames, rate, source_samples, expected in [
            (29, 3, 48000, 4966, 4966), (60, 7, 44100, 2205, 5600),
        ]:
            with self.subTest(fps=fps):
                video = self.shot("red", frames, fps=fps, size="90x160", movie_scale=1000)
                report, voice = video.with_suffix(".json"), video.with_suffix(".wav")
                report.write_text(json.dumps({"output_sha256": digest(video)}), encoding="utf-8")
                picture = picture_hash(video)
                with wave.open(str(voice), "wb") as track:
                    track.setparams((1, 2, rate, 0, "NONE", ""))
                    track.writeframes(bytes(source_samples * 2))
                attach(video, report, {"audio": voice.name, "duration_s": source_samples / rate}, self.root)
                measured = json.loads(report.read_text(encoding="utf-8"))["narration"]
                self.assertEqual(measured["audio_samples"], expected)
                self.assertEqual(picture_hash(video), picture)
                self.assertEqual(self.probe(video)[1]["duration_ts"], expected)
                target = self.root / f"single-{fps}.mp4"
                film.assemble([video], target, fps=fps)
                self.assertEqual(digest(video), digest(target))

    def test_mixed_dimensions_or_rates_fail_before_publishing(self):
        portrait = self.shot("red", 7, fps=30, size="90x160")
        landscape = self.shot("gray", 7, fps=30, size="160x90")
        fast = self.shot("white", 7, fps=60, size="90x160")
        for shots, constraints, message in [
            ([portrait, landscape], {}, "160x90"), ([portrait, fast], {}, "60 fps"),
            ([portrait], {"width": 160}, "160x160"), ([portrait], {"height": 90}, "90x90"),
            ([portrait], {"fps": 24}, "24 fps"), ([portrait], {"fps": 30.0}, "integer"),
        ]:
            with self.subTest(message=message), self.assertRaisesRegex(ValueError, message):
                film.assemble(shots, self.target, **constraints)
            self.assertFalse(self.target.exists())
        for fps in (11, 61, Fraction(24000, 1001)):
            shot = self.shot("red", 7, fps=fps, size="160x90")
            with self.subTest(fps=fps), self.assertRaisesRegex(ValueError, "12 to 60"):
                film.assemble([shot], self.target)
            self.assertFalse(self.target.exists())

    def test_rejected_or_reordered_shots_do_not_publish(self):
        with self.assertRaisesRegex(ValueError, "at least one"):
            film.assemble([], self.target)
        red, gray = self.shot("red", 9), self.shot("gray", 9)
        join = film._join
        with patch.object(film, "_join", lambda paths, *args: join(paths[::-1], *args)):
            with self.assertRaisesRegex(ValueError, "changed"):
                film.assemble([red, gray], self.target)
        self.assertFalse(self.target.exists())
        self.assertEqual(list(self.root.glob(".film-*")), [])


if __name__ == "__main__":
    unittest.main()
