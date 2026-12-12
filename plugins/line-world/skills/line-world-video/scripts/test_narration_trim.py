"""Exercise the spoken-shot revision path using only generated tones and local FFmpeg."""
import hashlib
from fractions import Fraction
import math
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
import wave

from brief_film import KITS, prepare, read, write_json
from narration_track import attach, digest, metadata, picture_hash, stream_hash
from narration_trim import trim_intro


def ffmpeg(*args):
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", *map(str, args)], check=True)


class NarrationRevision(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = root = Path(tmp.name)
        self.request, self.output = root/"base.json", root/"short"
        self.audio, self.srt = root/"voice.wav", root/"base.srt"
        self.spec = read(KITS/"mejora.json")
        target = self.spec["focus"]
        self.spec["narration"] = dict(audio=self.audio.name, duration_s=7,
            words=[dict(text=target, start_s=2)],
            cues=[dict(target=target, role="emphasis", word_index=0, offset_s=-.2),
                  dict(target=target, role="emphasis", mention_s=5)])
        write_json(self.request, self.spec)
        # Equal and opposite values would disappear in a mono silence check.
        self.pcm = b"\x00"*4*24000 + b"\x01\x00\xff\xff"*312000
        with wave.open(str(self.audio), "wb") as out:
            out.setparams((2, 2, 48000, 0, "NONE", ""))
            out.writeframes(self.pcm)
        self.srt.write_text("1\n00:00:01,500 --> 00:00:03,000\n<i>Búsqueda</i>\n"
                            "y registro.\n\n2\n00:00:04,500 --> 00:00:06,980\nÚltimo dato.\n", encoding="utf-8")

    def test_retimed_take_preserves_every_remaining_pcm_sample_and_word(self):
        originals = {path:digest(path) for path in (self.request, self.audio, self.srt)}
        report = trim_intro(self.request, self.output, 12, self.srt)
        self.assertEqual(report, read(self.output/"trim.json"))
        self.assertEqual((report["keptFrames"], report["removedSamples"]), (156, 24000))
        self.assertEqual(report["retainedPcmSha256"], hashlib.sha256(self.pcm[96000:]).hexdigest())
        with wave.open(str(self.output/"voice.wav"), "rb") as wav:
            self.assertEqual(wav.readframes(wav.getnframes()), self.pcm[96000:])
        voice = read(self.output/"request.json")["narration"]
        self.assertEqual((voice["duration_s"], voice["words"][0]["start_s"]), (6.5, 1.5))
        self.assertEqual(voice["cues"][0], self.spec["narration"]["cues"][0])
        self.assertEqual(voice["cues"][1]["mention_s"], 4.5)
        text = (self.output/"captions.srt").read_text(encoding="utf-8")
        self.assertIn("00:00:01,000 --> 00:00:02,500\n<i>Búsqueda</i>\ny registro.", text)
        self.assertIn("00:00:04,000 --> 00:00:06,480", text)
        self.assertTrue(all(digest(path)==sha for path,sha in originals.items()))
        with self.assertRaises(FileExistsError):
            trim_intro(self.request, self.output, 12)

    def test_crossing_audio_marks_or_subtitles_never_publishes_a_take(self):
        with self.assertRaisesRegex(ValueError, "señal de audio"):
            trim_intro(self.request, self.output, 13)
        self.srt.write_text("1\n00:00:00,200 --> 00:00:01,500\nEn la costa.\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "primero"):
            trim_intro(self.request, self.output, 12, self.srt)
        self.spec["narration"]["words"][0]["start_s"] = .3
        write_json(self.request, self.spec)
        with self.assertRaisesRegex(ValueError, "palabra"):
            trim_intro(self.request, self.output, 12)
        self.spec["narration"]["words"][0]["start_s"] = .6
        write_json(self.request, self.spec)
        with self.assertRaisesRegex(ValueError, "pose"):
            trim_intro(self.request, self.output, 12)
        self.assertFalse(self.output.exists())

    def test_half_sample_boundary_does_not_add_a_frame_or_shift_the_srt(self):
        with wave.open(str(self.audio), "wb") as out:
            out.setparams((1, 3, 44100, 0, "NONE", ""))
            out.writeframes(bytes(3*44100*7))
        report = trim_intro(self.request, self.output, 3, self.srt)
        self.assertEqual((report["removedSamples"], report["keptFrames"]), (5513, 165))
        self.assertEqual(report["subtitleShiftMs"], 125)
        with wave.open(str(self.output/"voice.wav"), "rb") as wav:
            self.assertEqual(wav.getsampwidth(), 3)
            self.assertEqual(wav.getnframes(), 44100*7-5513)

    def test_variable_rate_trim_preserves_total_duration_tail_and_pose_frames(self):
        for fps,frames,total in ((12,3,8),(25,5,7.4),(29,2,7.03),(30,1,8),(60,13,7)):
            with self.subTest(fps=fps, frames=frames):
                self.spec.update(fps=fps,width=360,height=640,totalDuration=total)
                write_json(self.request, self.spec)
                original = prepare(self.request,{})
                folder = self.root/f"short-{fps}"
                report = trim_intro(self.request, folder, frames, self.srt)
                after = read(folder/"request.json")
                self.assertEqual((report["width"],report["height"],report["fps"]),(360,640,fps))
                self.assertEqual(report["keptFrames"], original["frames"]-frames)
                self.assertEqual(report["poseFrames"], [cue["frame"]-frames
                                 for cue in original["notes"]["narration"]["cues"]])
                self.assertAlmostEqual(after["totalDuration"],total-frames/fps)
                self.assertEqual(report["subtitleShiftMs"], round(Fraction(1000*frames,fps)))
                self.assertEqual(report["removedSamples"], math.ceil(Fraction(48000*frames,fps)))
                with wave.open(str(folder/"voice.wav"),"rb") as wav:
                    self.assertEqual(wav.readframes(wav.getnframes()),self.pcm[4*report["removedSamples"]:])

    def test_narrated_native_sequence_preserves_final_reading_hold(self):
        spec = read(KITS/"flujo.json")
        voice = dict(audio=self.audio.name,duration_s=7,cues=[
            dict(target=spec["rows"][0]["source"],role="context",mention_s=1),
            dict(target=spec["rows"][0]["target"],role="readable",mention_s=2),
            dict(target=spec["rows"][-1]["target"],role="readable",mention_s=5)])
        spec.update(narration=voice,fps=30,width=568,height=320,totalDuration=12)
        write_json(self.request,spec)
        original = prepare(self.request,{})
        report = trim_intro(self.request,self.output,1,self.srt)
        revised = prepare(self.output/"request.json",{})
        self.assertEqual(report["keptFrames"],359)
        self.assertEqual(report["poseFrames"],[29,59,149])
        self.assertEqual(original["plan"]["scenes"][0]["hold"],revised["plan"]["scenes"][0]["hold"])

    def test_final_audio_sample_is_protected_even_with_a_rounded_voice_duration(self):
        self.spec.update(fps=30,totalDuration=7)
        write_json(self.request,self.spec)
        with wave.open(str(self.audio),"wb") as out:
            out.setparams((2,2,48000,0,"NONE",""))
            out.writeframes(self.pcm+b"\x01\x00\x02\x00")
        with self.assertRaisesRegex(ValueError,"final de la grabación"):
            trim_intro(self.request,self.output,1)
        self.assertFalse(self.output.exists())


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "Requires FFmpeg and ffprobe")
class NarratedDelivery(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = root = Path(tmp.name)
        self.movie, self.report = root/"clip.mp4", root/"qa.json"
        ffmpeg("-f", "lavfi", "-i", "color=white:size=160x284:rate=24:duration=1",
               "-c:v", "libx264", "-threads", 1, self.movie)
        write_json(self.report, dict(output_sha256=digest(self.movie)))

    def test_matching_aac_packets_survive_attachment_and_open_captions(self):
        from open_captions import encode
        voice = self.root/"take.m4a"
        ffmpeg("-f", "lavfi", "-i", "sine=f=420:r=48000:d=1", "-c:a", "aac", voice)
        picture = picture_hash(self.movie)
        attach(self.movie, self.report, dict(audio=voice.name, duration_s=1), self.root)
        self.assertEqual(read(self.report)["narration"]["audio_mode"], "copy")
        self.assertEqual(picture, picture_hash(self.movie))
        subtitles, delivery = self.root/"voice.srt", self.root/"delivery.mp4"
        subtitles.write_text("1\n00:00:00,150 --> 00:00:01,000\n<i>¡Ahora!</i>\n", encoding="utf-8")
        result = encode(self.movie, delivery, language="spa", srt=subtitles)
        self.assertEqual(result["cues"][0]["lines"], ["¡Ahora!"])
        self.assertEqual(result["cues"][0]["firstFrame"], 4)
        self.assertEqual(stream_hash(voice,"a:0"), stream_hash(delivery,"a:0"))

    def test_twenty_ms_overrun_cannot_silently_cut_the_last_word(self):
        voice = self.root/"take.wav"
        ffmpeg("-f", "lavfi", "-i", "sine=f=420:r=48000:d=1.02", voice)
        before = digest(self.movie), digest(self.report)
        with self.assertRaisesRegex(ValueError, "20.00 ms"):
            attach(self.movie, self.report, dict(audio=voice.name, duration_s=1), self.root)
        self.assertEqual(before, (digest(self.movie), digest(self.report)))

    def test_recording_from_an_offset_video_starts_on_the_shot_clock(self):
        voice = self.root/"late.mp4"
        ffmpeg("-i", self.movie, "-itsoffset", "0.15", "-f", "lavfi", "-i",
               "sine=f=420:r=48000:d=0.8", "-c:v", "copy", "-c:a", "aac", voice)
        self.assertGreater(float(metadata(voice,"a:0")["start_time"]), .1)
        attach(self.movie, self.report, dict(audio=voice.name, duration_s=.82), self.root)
        audio = metadata(self.movie, "a:0")
        self.assertEqual(audio["start_pts"], 0)
        self.assertAlmostEqual(float(audio["duration"]), 1, delta=.002)


if __name__ == "__main__":
    unittest.main()
