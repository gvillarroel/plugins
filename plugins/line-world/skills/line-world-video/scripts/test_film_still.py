# /// script
# requires-python = ">=3.11"
# dependencies = ["Pillow>=11", "numpy>=1.26", "playwright>=1.52"]
# ///
"""Exercise offline still planning, decoded holds, orientation and film joins."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
from PIL import Image, ImageDraw

import film_assembly as assembly
import film_still as still
from film_still import inspect_still, render_still


PORTRAIT = dict(width=320,height=568,fps=23)
SQUARE = dict(width=320,height=320,fps=12)


def first_frame(path):
    shot = assembly._inspect(path)
    raw = subprocess.check_output([*assembly.FFMPEG,"-i",str(path),"-frames:v","1","-pix_fmt","rgb24",
                                   "-f","rawvideo","-"])
    return np.frombuffer(raw,np.uint8).reshape(shot.height,shot.width,3)


class StillFixture(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.source = self.root/"lámina 1.PNG"
        image = Image.new("RGBA",(640,320),(12,25,38,0))
        draw = ImageDraw.Draw(image)
        draw.rectangle((80,40,319,279),fill=(16,48,192,255))
        draw.rectangle((320,40,559,279),fill=(0,0,0,128))
        image.save(self.source)
        self.slide = {"still":{"source":self.source.name}}

    def deliver(self,name,request,fmt=PORTRAIT):
        output = self.root/name
        plan = inspect_still(self.root,request,fmt)
        receipt = render_still(self.root,request,fmt,json.loads(json.dumps(plan)),output)
        self.assertEqual(receipt["output_sha256"],hashlib.sha256(output.read_bytes()).hexdigest())
        self.assertEqual({key:receipt[key] for key in fmt},fmt)
        self.assertEqual(receipt["frames"],plan["frames"])
        self.assertEqual(receipt["verification"]["decoded_frames"],plan["frames"])
        self.assertTrue(receipt["verification"]["static_picture"])
        self.assertFalse(receipt["audio"])
        return output,receipt


class StillPlan(StillFixture):
    def test_local_plan_preserves_input_and_warns_about_small_slide(self):
        source = self.source.read_bytes()
        with patch("film_still.subprocess.run",side_effect=AssertionError("unexpected tool")):
            plan = inspect_still(self.root,self.slide,PORTRAIT)
            portrait = inspect_still(self.root,{"still":{"scene":"gioconda"}},SQUARE)
            sea = inspect_still(self.root,{"still":{"scene":"sea"}},PORTRAIT)
        self.assertEqual(list(self.root.iterdir()),[self.source])
        self.assertEqual(self.source.read_bytes(),source)
        self.assertEqual(plan["source_sha256"],hashlib.sha256(source).hexdigest())
        self.assertEqual((plan["frames"],plan["duration_s"],plan["fit"],plan["style"]),(92,4,"contain","original"))
        self.assertTrue(plan["source_alpha"])
        self.assertEqual(plan["picture"],[0,204,320,160])
        self.assertIn("lettering"," ".join(plan["warnings"]))
        self.assertIn("AI-generated",portrait["credit"])
        self.assertEqual(portrait["renderer_sha256"],sea["renderer_sha256"])
        self.assertNotEqual(portrait["source_sha256"],sea["source_sha256"])
        self.assertNotEqual(plan["renderer_sha256"],sea["renderer_sha256"])
        for meta in (portrait,sea):
            self.assertEqual((meta["ink"],meta["paper"],meta["colorset"]),("#9e1b32","#ffffff","colorset1"))
            self.assertEqual(meta["style"],"one-bit")
            self.assertEqual(len(meta["renderer_sha256"]),64)
            self.assertEqual(meta,json.loads(json.dumps(meta)))

    def test_unsupported_fields_remote_paths_and_conflicting_sizes(self):
        for options in (None,True,{},{"scene":"portrait"},{"scene":"gioconda","style":"original"},
                        {"scene":"sea","source":self.source.name},{"scene":"sea","ink":"#abcd00"},
                        {"source":""},{"source":True},{"source":"https://site.invalid/a.jpg"},
                        {"source":"//server/share/p.png"},{"source":"file:///a.webp"},
                        {"source":self.source.name,"style":"color"},{"source":self.source.name,"fit":"stretch"},
                        {"source":self.source.name,"zoom":1.2}):
            with self.subTest(options=options),self.assertRaises(ValueError):
                inspect_still(self.root,{"still":options},PORTRAIT)
        for extra in ({"width":640},{"fps":True},{"audio":"keep"},{"clip":"another.mp4"},{"title":""},
                      {"totalDuration":0},{"totalDuration":False},{"totalDuration":float("inf")}):
            with self.subTest(extra=extra),self.assertRaises(ValueError):
                inspect_still(self.root,{**self.slide,**extra},PORTRAIT)
        for bad in ({"width":319},{"width":403},{"height":4098},{"fps":11},{"fps":24.0},{"fps":61}):
            with self.subTest(bad=bad),self.assertRaises(ValueError):
                inspect_still(self.root,self.slide,{**SQUARE,**bad})

    def test_rejects_animation_wrong_format_and_invisible_images(self):
        red,blue = (Image.new("RGB",(36,24),color) for color in ("red","blue"))
        for ext in ("png","webp"):
            red.save(self.root/f"moving.{ext}",save_all=True,append_images=[blue],duration=50)
        Image.new("RGBA",(10,20),(255,0,0,0)).save(self.root/"blank.png")
        (self.root/"fake.jpg").write_bytes(self.source.read_bytes())
        (self.root/"drawing.svg").write_text("<svg/>")
        for name in ("moving.png","moving.webp","blank.png","fake.jpg","drawing.svg"):
            with self.subTest(source=name),self.assertRaises(ValueError):
                inspect_still(self.root,{"still":{"source":name}},PORTRAIT)

    def test_visibility_checks_cover_empty_center_and_pale_labels(self):
        image = Image.new("RGBA",(640,320),(0,0,0,0))
        ImageDraw.Draw(image).rectangle((0,0,80,320),fill=(0,0,0,12))
        image.save(self.source)
        plan = inspect_still(self.root,self.slide,SQUARE)
        self.assertIn("Low tonal contrast"," ".join(plan["warnings"]))
        request = {"still":{"source":self.source.name,"fit":"cover"}}
        with self.assertRaisesRegex(ValueError,"center crop hides"):
            inspect_still(self.root,request,SQUARE)

    def test_stale_plan_no_overwrite_or_partial_publication(self):
        plan = inspect_still(self.root,self.slide,SQUARE)
        target = self.root/"hold.mp4"
        target.write_bytes(b"original")
        with self.assertRaisesRegex(ValueError,"unused"):
            render_still(self.root,self.slide,SQUARE,plan,target)
        self.assertEqual(target.read_bytes(),b"original")
        output = self.root/"export.mp4"
        for stale in (dict(plan,renderer_sha256="other"),dict(plan,frames=1)):
            with self.assertRaisesRegex(ValueError,"planning"):
                render_still(self.root,self.slide,SQUARE,stale,output)
        with patch("film_still.assembly._pictures",return_value=[b"a",b"b"]),self.assertRaisesRegex(ValueError,"inconsistent"):
            render_still(self.root,self.slide,SQUARE,plan,output)
        Image.new("RGB",(640,320),"red").save(self.source)
        with self.assertRaisesRegex(ValueError,"planning"):
            render_still(self.root,self.slide,SQUARE,plan,output)
        self.assertEqual(set(self.root.iterdir()),{self.source,target})

    def test_offline_worker_fallback(self):
        failed = subprocess.CompletedProcess([],1)
        success = subprocess.CompletedProcess([],0,b'{}')
        with patch("film_still.shutil.which",side_effect=[None,"uv"]), \
                patch("film_still.subprocess.run",side_effect=[failed,success]) as run:
            still._local_worker({},True)
        self.assertEqual(run.call_args.args[0][:4],["uv","run","--offline","--script"])

    def test_film_parent_without_site_packages_uses_local_worker(self):
        payload = dict(base=str(self.root),request=self.slide,fmt=SQUARE)
        code = "import json,sys,film_still; print(json.dumps(film_still.inspect_still(**json.load(sys.stdin))))"
        raw = subprocess.check_output([sys.executable,"-B","-S","-c",code],input=json.dumps(payload).encode(),
                                      cwd=Path(still.__file__).parent)
        self.assertEqual(json.loads(raw),inspect_still(self.root,self.slide,SQUARE))
        self.assertEqual(list(self.root.iterdir()),[self.source])


class StillDelivery(StillFixture):
    def test_transparent_slide_preserves_color_and_white_margins(self):
        before = self.source.read_bytes()
        movie,receipt = self.deliver("slide.mp4",self.slide)
        self.assertEqual(receipt["frames"],92)
        frame = first_frame(movie)
        np.testing.assert_allclose(frame[284,80],[16,48,192],atol=4)
        np.testing.assert_allclose(frame[284,230],[127]*3,atol=3)
        for y,x in ((284,10),(100,160),(490,160)):
            np.testing.assert_allclose(frame[y,x],[255]*3,atol=2)
        self.assertEqual(self.source.read_bytes(),before)

    def test_jpeg_exif_rotation_and_single_frame_hold(self):
        image = Image.new("RGB",(320,160),(220,20,50))
        ImageDraw.Draw(image).rectangle((160,0,319,159),fill=(8,185,128))
        exif = Image.Exif()
        exif[274] = 6
        image.save(self.root/"rotated.jpeg",quality=96,exif=exif)
        movie,receipt = self.deliver("upright.mp4",{"still":{"source":"rotated.jpeg"},"totalDuration":.01},SQUARE)
        self.assertEqual((receipt["source_width"],receipt["source_height"],receipt["exif_orientation"]),(160,320,6))
        self.assertEqual(receipt["picture"],[80,0,160,320])
        self.assertEqual(receipt["frames"],1)
        frame = first_frame(movie)
        np.testing.assert_allclose(frame[60,160],[220,20,50],atol=5)
        np.testing.assert_allclose(frame[250,160],[8,185,128],atol=5)
        np.testing.assert_allclose(frame[160,30],[255]*3,atol=2)

    def test_webp_cover_center_crop_keeps_equal_axes(self):
        image = Image.new("RGB",(640,320),"black")
        ImageDraw.Draw(image).ellipse((220,60,419,259),fill="white")
        image.save(self.root/"center.webp",lossless=True)
        request = {"still":{"source":"center.webp","fit":"cover"},"totalDuration":.22}
        movie,receipt = self.deliver("center.mp4",request,SQUARE)
        self.assertEqual(receipt["frames"],3)
        self.assertIn("50%"," ".join(receipt["warnings"]))
        mask = first_frame(movie)[:,:,0]>128
        self.assertEqual(mask[160].sum(),200)
        self.assertEqual(mask[:,160].sum(),200)

    def test_16_bit_png_midtones_survive_original_and_ink_conversion(self):
        # All three tones are above 255. A clipped conversion loses the entire image.
        row = np.repeat(np.array([64,128,192],dtype=np.uint16)*257,160)
        source = self.root/"tonal.png"
        Image.fromarray(np.tile(row,(320,1))).save(source)
        fmt = dict(width=480,height=320,fps=12)
        for style in ("original","one-bit"):
            request = {"still":{"source":source.name,"style":style},"totalDuration":.25}
            movie,receipt = self.deliver(style+".mp4",request,fmt)
            frame = first_frame(movie)
            self.assertTrue(receipt["source_mode"].startswith("I;16"))
            if style=="original":
                np.testing.assert_allclose(frame[160,[80,240,400],0],[64,128,192],atol=3)
            else:
                dark,middle,light = [(band[:,:,1]<127).mean() for band in np.hsplit(frame,3)]
                self.assertGreater(dark,middle+.15)
                self.assertGreater(middle,light+.15)

    def test_join_silent_still_between_two_audio_clips(self):
        fmt = dict(PORTRAIT,fps=24)
        movie,receipt = self.deliver("cut.mp4",{**self.slide,"totalDuration":.55},fmt)
        clip = self.root/"tone.mp4"
        subprocess.run([*assembly.FFMPEG,"-f","lavfi","-i","testsrc2=size=320x568:rate=24:duration=1",
                        "-f","lavfi","-i","sine=f=400:r=48000:d=1","-c:v","libx264","-pix_fmt","yuv420p",
                        "-c:a","aac",str(clip)],check=True)
        output = self.root/"joined.mp4"
        result = assembly.assemble([clip,movie,clip],output,**fmt)
        self.assertEqual(result["shot_frames"],[24,receipt["frames"],24])
        self.assertEqual(result["verification"]["audio_samples"],124000)
        self.assertTrue(result["verification"]["framecrc_match"])
        raw = subprocess.check_output([*assembly.FFMPEG,"-i",str(output),"-vn","-f","f32le","-"])
        samples = np.frombuffer(raw,dtype=np.float32)
        self.assertLess(np.max(np.abs(samples[50000:74000])),1e-4)
        for section in (samples[5000:41000],samples[80000:117000]):
            self.assertGreater(np.std(section),.04)

    def test_red_ink_source_and_both_local_scenes_join_as_distinct_holds(self):
        movies = []
        for i,options in enumerate(({"source":self.source.name,"style":"one-bit"},
                                    {"scene":"gioconda"},{"scene":"sea"})):
            movie,receipt = self.deliver(f"{i}.mp4",{"still":options,"totalDuration":.51})
            self.assertEqual(receipt["frames"],12)
            frame = first_frame(movie)
            mask = frame[:,:,1]<127
            self.assertTrue(.02<mask.mean()<.95)
            np.testing.assert_allclose(np.median(frame[mask],axis=0),[158,27,50],atol=4)
            np.testing.assert_allclose(np.median(frame[~mask],axis=0),[255]*3,atol=3)
            if i==0:
                self.assertFalse(mask[:204].any())
            movies.append(movie)
        film = self.root/"film.mp4"
        receipt = assembly.assemble(movies,film,**PORTRAIT)
        self.assertEqual(receipt["shot_frames"],[12,12,12])
        self.assertTrue(receipt["verification"]["framecrc_match"])
        self.assertFalse(receipt["audio"])
        pictures = assembly._pictures(film,assembly._inspect(film))
        self.assertEqual(len(set(pictures)),3)
        self.assertEqual(pictures,[pictures[i//12*12] for i in range(36)])


if __name__=="__main__":
    unittest.main()
