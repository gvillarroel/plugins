# /// script
# requires-python = ">=3.11"
# dependencies = ["numpy>=1.26", "Pillow>=11"]
# ///
"""Verify ocean planning, real H.264 pixels and the restart after a film cut."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
import film_assembly as assembly
from film_ocean import inspect_ocean, render_ocean
from one_bit_sea import Ocean


PORTRAIT = dict(width=320,height=568,fps=12)


class OceanPlan(unittest.TestCase):
    def test_defaults_on_square_landscape_portrait_and_uhd(self):
        for w,h,cell in ((320,320,2),(320,568,2),(1280,720,2),(1920,1080,3),
                         (1080,1920,3),(3840,2160,6),(4096,4094,2)):
            with self.subTest(size=(w,h)):
                meta = inspect_ocean({"ocean":{}},dict(width=w,height=h,fps=24))
                self.assertEqual(meta,json.loads(json.dumps(meta)))
                self.assertEqual((meta["frames"],meta["duration_s"],meta["cell"]),(192,8,cell))
                self.assertEqual((meta["ink"],meta["paper"],meta["colorset"]),("#9e1b32","#ffffff","colorset1"))
                self.assertEqual(meta["density"],"sparse")
                self.assertEqual(meta["horizon"],.66 if h>w else .55)
                self.assertFalse(meta["audio"] or meta["birds"] or meta["lighthouse"])
                self.assertEqual(len(meta["renderer_sha256"]),64)

    def test_explicit_scene_and_legible_color_overrides(self):
        options = dict(cell=1,seed=0,density="rich",ink="#007298",horizon=.58,
                       sun="left",birds=True,lighthouse=True)
        meta = inspect_ocean(dict(ocean=options,totalDuration=.51),PORTRAIT)
        self.assertEqual({key:meta[key] for key in options},options)
        self.assertEqual((meta["colorset"],meta["frames"]),("colorset2",7))
        dark = inspect_ocean(dict(ocean={"paper":"#1C1C1C"}),PORTRAIT)
        self.assertEqual((dark["paper"],dark["ink"]),("#1c1c1c","#ffffff"))
        self.assertEqual(inspect_ocean(dict(ocean={"ink":"#9E1B32"}),PORTRAIT)["ink"],"#9e1b32")

    def test_incompatible_edits_fail_before_encoding(self):
        for bad in ({"cell":3},{"cell":True},{"cell":8},{"density":"minimal"},{"seed":-1},
                    {"sun":"center"},{"horizon":.9},{"birds":1},{"lighthouse":"yes"},{"audio":"keep"},
                    {"ink":"#abcdef"},{"ink":"#e7e7e7"},{"ink":"#ffffff"},{"paper":"transparent"}):
            with self.subTest(ocean=bad),self.assertRaises(ValueError):
                inspect_ocean(dict(ocean=bad),PORTRAIT)
        for request in ({"ocean":True},{"ocean":{},"duration":3},{"ocean":{},"totalDuration":.01},
                        {"ocean":{},"clip":"intro.mp4"},{"ocean":{},"fps":60},{"ocean":{},"totalDuration":float("nan")}):
            with self.subTest(request=request),self.assertRaises(ValueError):
                inspect_ocean(request,PORTRAIT)

    def test_uv_worker_only_uses_offline_dependencies(self):
        missing = ModuleNotFoundError("Missing Pillow",name="PIL")
        with patch("film_ocean._plan",side_effect=missing), patch("film_ocean.shutil.which",side_effect=[None,"uv"]), \
                patch("film_ocean.subprocess.run",return_value=subprocess.CompletedProcess([],0,b'{}')) as run:
            inspect_ocean({"ocean":{}},PORTRAIT)
        self.assertEqual(run.call_args.args[0][:4],["uv","run","--offline","--script"])


class OceanDelivery(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def test_decoded_red_grid_and_seam_are_the_authored_cycle(self):
        movie = self.root/"intro.mp4"
        request = dict(ocean={"density":"sparse"},totalDuration=1.01)
        meta = inspect_ocean(request,PORTRAIT)
        result = render_ocean(request,PORTRAIT,meta,movie)
        self.assertEqual(result["output_sha256"],hashlib.sha256(movie.read_bytes()).hexdigest())
        self.assertEqual(result["frames"],13)
        self.assertEqual(result["verification"]["decoded_frames"],13)
        self.assertTrue(result["verification"]["closing_pose_distinct"])
        self.assertLess(result["coverage_max"],.06)
        self.assertEqual(result["changed_steps"],12)
        self.assertLess(result["closing_change"],result["change_mean"]*1.6)
        rgb = subprocess.check_output(["ffmpeg","-v","error","-nostdin","-i",str(movie),
                                       "-pix_fmt","rgb24","-f","rawvideo","-"])
        frames = np.frombuffer(rgb,np.uint8).reshape(13,568,320,3)
        ocean = Ocean(160,284,horizon=.66,birds=False)
        for index in (0,3,12):
            mask = ocean.frame(index/13).repeat(2,axis=0).repeat(2,axis=1)
            frame = frames[index]
            self.assertLess(np.mean((frame[:,:,1]<127)!=mask),.001)
            np.testing.assert_allclose(np.median(frame[mask],axis=0),[158,27,50],atol=3)
            np.testing.assert_allclose(np.median(frame[~mask],axis=0),[255]*3,atol=2)
        film = self.root/"loop.mp4"
        receipt = assembly.assemble([movie,movie],film,**PORTRAIT)
        self.assertTrue(receipt["verification"]["framecrc_match"])
        self.assertEqual(receipt["frames"],26)
        self.assertFalse(receipt["audio"])
        pictures = assembly._pictures(film,assembly._inspect(film))
        self.assertEqual(pictures[:13],pictures[13:])
        self.assertNotEqual(pictures[12],pictures[13])

    def test_local_python_worker_keeps_a_non_integral_duration(self):
        request = dict(ocean=dict(sun="none",lighthouse=True),totalDuration=.201)
        fmt = dict(width=568,height=320,fps=30)
        movie = self.root/"mar.mp4"
        expected = inspect_ocean(request,fmt)
        missing = ModuleNotFoundError("Missing NumPy",name="numpy")
        with patch("film_ocean._plan",side_effect=missing), patch("film_ocean.shutil.which",return_value=sys.executable):
            meta = inspect_ocean(request,fmt)
            result = render_ocean(request,fmt,meta,movie)
        self.assertEqual(meta,expected)
        self.assertEqual((result["frames"],result["duration_s"]),(7,7/30))
        self.assertEqual(assembly._inspect(movie).format,(568,320,30))

    def test_stale_request_existing_target_and_failed_verification_never_publish(self):
        request = dict(ocean={},totalDuration=.25)
        meta = inspect_ocean(request,PORTRAIT)
        existing,new = self.root/"accepted.mp4",self.root/"new.mp4"
        existing.write_bytes(b"approved")
        with self.assertRaisesRegex(ValueError,"unused"):
            render_ocean(request,PORTRAIT,meta,existing)
        self.assertEqual(existing.read_bytes(),b"approved")
        with self.assertRaisesRegex(ValueError,"changed"):
            render_ocean(dict(request,ocean={"seed":9}),PORTRAIT,meta,new)
        with patch("film_ocean.assembly._pictures",return_value=[b"a"]*3),self.assertRaisesRegex(ValueError,"motion"):
            render_ocean(request,PORTRAIT,meta,new)
        self.assertFalse(new.exists())


if __name__=="__main__":
    unittest.main()
