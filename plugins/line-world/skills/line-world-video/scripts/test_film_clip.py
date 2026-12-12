"""Exercise local footage through FFmpeg, the clip renderer and the actual film assembler."""
from array import array
from fractions import Fraction
import json
import math
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from film_assembly import assemble
from film_clip import inspect_clip, render_clip
from narration_track import digest, stream_hash


def ffmpeg(*args):
    return subprocess.check_output(["ffmpeg","-nostdin","-v","error","-xerror",*map(str,args)])


def luma(movie,x,y):
    raw = ffmpeg("-i",movie,"-vf",f"extractplanes=y,crop=2:2:{x}:{y}",
                 "-fps_mode","passthrough","-f","rawvideo","-")
    return list(raw[::4])


def sound(movie):
    return array("h",ffmpeg("-i",movie,"-map","0:a:0","-ac",1,"-ar",48000,"-f","s16le","-"))


class FilmClip(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        root = tempfile.TemporaryDirectory()
        cls.addClassCleanup(root.cleanup)
        cls.base = Path(root.name)/"opening.mp4"
        cls.timed = Path(root.name)/"cámara con pausa.mov"
        cls.square = dict(width=320,height=320,fps=24)
        ffmpeg("-f","lavfi","-i","testsrc2=s=320x320:r=24:d=1",
               "-f","lavfi","-i","sine=frequency=440:r=48000:d=1",
               "-c:v","libx264","-threads",1,"-c:a","aac",cls.base)
        # The central half encodes each frame number as a unique grayscale.
        # Distinct side panels reveal stretching or an off-center crop.
        source = "nullsrc=s=320x160:r=12:d=2,geq=lum='if(lt(X,W/4),210,if(gt(X,3*W/4),40,16+N*8))':cb=128:cr=128"
        ffmpeg("-f","lavfi","-i",source,"-itsoffset","0.4","-f","lavfi","-i","sine=frequency=420:r=44100:d=0.8",
               "-c:v","libx264","-qp",0,"-threads",1,"-c:a","pcm_s16le",cls.timed)

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def shot(self,source,fmt,name,**options):
        request = dict(clip=source.name,**options)
        target = self.root/f"{name}.mp4"
        plan = inspect_clip(source,request,fmt)
        self.assertEqual(plan,json.loads(json.dumps(plan)))
        self.assertFalse(target.exists())
        report = render_clip(source,request,fmt,plan,target)
        self.assertEqual(report["source_sha256"],digest(source))
        self.assertEqual(report["output_sha256"],digest(target))
        self.assertEqual(report["verification"]["decoded_frames"],plan["frames"])
        return target,report

    def test_unchanged_streams_and_muted_copy_assemble_with_correct_silence(self):
        original = digest(self.base)
        first,keep = self.shot(self.base,self.square,"keep")
        second,muted = self.shot(self.base,self.square,"mute",audio="mute")
        self.assertEqual(digest(self.base),original)
        self.assertEqual((keep["video_encoding"],keep["audio_encoding"]),("copy","copy"))
        self.assertEqual((muted["video_encoding"],muted["audio"]),("copy",False))
        for stream in ("a:0","v:0"):
            self.assertEqual(stream_hash(self.base,stream),stream_hash(first,stream))
        self.assertEqual(stream_hash(self.base,"v:0"),stream_hash(second,"v:0"))
        film = self.root/"film.mp4"
        joined = assemble([first,second,first],film,**self.square)
        self.assertEqual(joined["shot_frames"],[24]*3)
        self.assertTrue(joined["verification"]["framecrc_match"])
        samples = sound(film)
        self.assertGreater(max(samples[:45000]),3000)
        self.assertLess(max(map(abs,samples[49000:95000])),16)
        self.assertGreater(max(samples[97000:143000]),3000)

    def test_portrait_contain_keeps_the_entire_width_and_audio_offset(self):
        fmt = dict(width=320,height=568,fps=24)
        movie,report = self.shot(self.timed,fmt,"fit",start=.1,totalDuration=1.5)
        self.assertEqual(report["geometry"]["picture"],[0,204,320,160])
        self.assertEqual(report["frames"],36)
        self.assertTrue(all(y>=230 for y in luma(movie,160,100)))
        self.assertAlmostEqual(luma(movie,20,280)[10],210,delta=2)
        self.assertAlmostEqual(luma(movie,300,280)[10],40,delta=2)
        samples = sound(movie)
        self.assertLess(max(map(abs,samples[:14000])),32)
        self.assertGreater(max(samples[15000:52000]),3200)
        self.assertLess(max(map(abs,samples[54000:71000])),32)

    def test_center_cover_and_frame_selection_at_fractional_cut(self):
        fmt = dict(width=320,height=568,fps=29)
        movie,report = self.shot(self.timed,fmt,"crop",start=.1,totalDuration=.44,fit="cover")
        self.assertEqual(report["frames"],13)
        self.assertEqual(report["end_s"],.54)
        self.assertEqual(report["geometry"]["picture"],[0,0,320,568])
        expected = [math.floor(12*(Fraction(1,10)+Fraction(i,29))) for i in range(13)]
        for x,y in ((10,10),(160,280),(310,550)):
            self.assertEqual([round((v-16)/8) for v in luma(movie,x,y)],expected)
        film = self.root/"portrait.mp4"
        joined = assemble([movie,movie],film,**fmt)
        self.assertEqual(joined["frames"],26)
        self.assertEqual(joined["verification"]["audio_samples"],round(26*48000/29))

    def test_last_partial_frame_and_silent_audio_tail(self):
        movie,report = self.shot(self.timed,self.square,"last",start=1.98)
        self.assertEqual((report["frames"],report["end_s"]),(1,2))
        self.assertEqual(luma(movie,160,160),[16+23*8])
        self.assertEqual(max(map(abs,sound(movie))),0)

    def test_sound_past_the_picture_is_not_lost_implicitly(self):
        source = self.root/"longer.mp4"
        ffmpeg("-i",self.base,"-f","lavfi","-i","sine=r=48000:d=1.15",
               "-map","0:v","-map","1:a","-c:v","copy","-c:a","aac",source)
        with self.assertRaisesRegex(ValueError,"ends after"):
            inspect_clip(source,dict(clip=source.name),self.square)
        movie,report = self.shot(source,self.square,"explicit",totalDuration=1)
        self.assertEqual((report["video_encoding"],report["audio_encoding"]),("copy","aac"))
        self.assertGreater(report["source_audio_end_s"],1.1)
        self.assertGreater(max(sound(movie)[44000:47800]),3000)

    def test_rotated_video_and_non_square_pixels_fit_display_geometry(self):
        fmt = dict(width=320,height=640,fps=12)
        rotated = self.root/"portrait.mov"
        ffmpeg("-display_rotation:v:0",90,"-i",self.timed,"-an","-c:v","copy",rotated)
        movie,report = self.shot(rotated,fmt,"upright")
        self.assertEqual(report["geometry"]["picture"],[0,0,320,640])
        self.assertEqual(abs(report["geometry"]["rotation"]),90)
        self.assertAlmostEqual(luma(movie,160,20)[0],40,delta=3)
        self.assertAlmostEqual(luma(movie,160,620)[0],210,delta=3)
        wide = self.root/"anamorphic.mp4"
        ffmpeg("-i",self.timed,"-an","-vf","setsar=2/1","-threads",1,"-c:v","libx264",wide)
        _,report = self.shot(wide,fmt,"wide")
        self.assertEqual(report["geometry"]["picture"],[0,280,320,80])

    def test_variable_presentation_intervals_keep_the_active_picture(self):
        source = self.root/"uneven.mp4"
        ffmpeg("-i",self.timed,"-vf","select='not(mod(n,2))+eq(n,19)+eq(n,23)'","-fps_mode","vfr",
               "-c:v","libx264","-threads",1,"-qp",0,"-an",source)
        movie,report = self.shot(source,self.square,"regular",start=1.5,totalDuration=.5)
        self.assertEqual(report["frames"],12)
        self.assertEqual([round((v-16)/8) for v in luma(movie,160,160)],
                         [18,18,19,19,20,20,20,20,22,22,23,23])

    def test_webm_millisecond_clock_and_silent_clip(self):
        source = self.root/"loop.webm"
        ffmpeg("-f","lavfi","-i","color=white:s=320x320:r=24:d=1",
               "-c:v","libvpx-vp9","-deadline","realtime","-threads",1,source)
        movie,report = self.shot(source,self.square,"loop")
        self.assertEqual((report["frames"],report["audio"],report["source_duration_s"]),(24,False,1))
        self.assertFalse(assemble([movie],self.root/"silent.mp4",**self.square)["audio"])

    def test_bad_request_or_remote_reference_cannot_reach_a_decoder(self):
        with patch("film_clip.subprocess.run") as run:
            for options in (dict(clip="https://example.com/clip.mp4"),dict(clip="//server/share/movie.mp4"),
                            dict(clip="file:secret.mp4"),dict(start=-1),dict(start=True),dict(totalDuration=0),
                            dict(totalDuration=float("nan")),dict(fit="stretch"),dict(audio="mix"),dict(end=1)):
                with self.subTest(options=options), self.assertRaises(ValueError):
                    inspect_clip(self.base,{"clip":self.base.name,**options},self.square)
            run.assert_not_called()
        for options in (dict(start=1),dict(start=.9,totalDuration=.10001)):
            with self.subTest(options=options),self.assertRaisesRegex(ValueError,"outside"):
                inspect_clip(self.base,dict(clip=self.base.name,**options),self.square)

    def test_multiple_tracks_and_subtitles_require_a_deliberate_choice(self):
        srt = self.root/"caption.srt"
        srt.write_text("1\n00:00:00,000 --> 00:00:00,800\nVoz.\n",encoding="utf-8")
        for name,args in (("sub",["-i",srt,"-map","0","-map","1:s","-c:s","mov_text"]),
                          ("voices",["-map","0","-map","0:a"]),("angles",["-map","0","-map","0:v"])):
            source = self.root/f"{name}.mp4"
            ffmpeg("-i",self.base,*args,"-c:v","copy","-c:a","copy",source)
            with self.subTest(name=name),self.assertRaisesRegex(ValueError,"one video"):
                inspect_clip(source,dict(clip=source.name),self.square)

    def test_edited_source_and_existing_target_are_protected(self):
        source,target = self.root/"source.mp4",self.root/"film.mp4"
        source.write_bytes(self.base.read_bytes())
        req = {"clip":source.name}
        meta = inspect_clip(source,req,self.square)
        for destination in (source,target):
            if destination==target:
                target.write_bytes(b"approved")
            original = digest(destination)
            with self.assertRaisesRegex(ValueError,"unused"):
                render_clip(source,req,self.square,meta,destination)
            self.assertEqual(digest(destination),original)
        new = self.root/"new.mp4"
        with source.open("ab") as changed:
            changed.write(b"\x00\x00\x00\x08free")
        with self.assertRaisesRegex(ValueError,"changed"):
            render_clip(source,req,self.square,meta,new)
        self.assertFalse(new.exists())


if __name__=="__main__":
    unittest.main()
