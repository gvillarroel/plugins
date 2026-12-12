"""Check the low-cost export against independent full-resolution references."""
import io
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image
from playwright.sync_api import sync_playwright

import generate_motion as generator
from verify_movie import comparison_size, verify_movie


class EfficientRenderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        runtime=sync_playwright().start()
        cls.addClassCleanup(runtime.stop)
        browser=generator.launch(runtime,None)
        cls.addClassCleanup(browser.close)
        cls.page,cls.defaults,cls.transitions=generator.setup(browser)

    def plan(self,width,height):
        request=generator.example("data-chart",self.defaults,self.transitions)
        request.update(width=width,height=height,fps=12)
        return generator.load(self.page,request,generator.ROOT,self.defaults,self.transitions)

    def test_independent_reference_matches_the_full_png_filter_byte_for_byte(self):
        for width,height in [(640,360),(1280,720),(1920,1080),(1080,1920),(3840,2160)]:
            with self.subTest(size=(width,height)):
                plan=self.plan(width,height)
                size=comparison_size(plan)

                def compare(path,recipe,png_for_frame):
                    for frame in (0,11,plan["frames"]-1):
                        with Image.open(io.BytesIO(png_for_frame(frame))) as small:
                            self.assertEqual(small.size,size)
                            with Image.open(io.BytesIO(generator.image_at(self.page,frame))) as full:
                                target=full.convert("RGB").resize(size,Image.Resampling.BOX)
                            self.assertEqual(small.convert("RGB").tobytes(),target.tobytes())

                with patch.object(generator,"verify_movie",side_effect=compare) as verify:
                    generator.verify_render(self.page,plan,None)
                    verify.assert_called_once()

    def test_half_pixel_boundaries_and_small_frames_use_full_png(self):
        for width,height in [(1344,758),(384,216)]:
            with self.subTest(size=(width,height)):
                plan=self.plan(width,height)
                with patch.object(generator,"verify_movie") as verify:
                    generator.verify_render(self.page,plan,None)
                    with Image.open(io.BytesIO(verify.call_args.args[2](0))) as reference:
                        self.assertEqual(reference.size,(width,height))

    def test_batched_export_preserves_frame_order_pixels_and_per_frame_validation(self):
        self.plan(640,360)
        expected=[generator.image_at(self.page,frame,True) for frame in range(4,23)]
        self.page.evaluate("""() => {
            window.captured=[];
            window.originalPng=MotionRecipe.png;
            MotionRecipe.png=(f,validate)=>{
                window.captured.push([f,validate]);
                return window.originalPng(f,validate);
            };
        }""")
        try:
            self.assertEqual(list(generator.validated_frames(self.page,4,23)),expected)
            self.assertEqual(self.page.evaluate("window.captured"),[[f,True] for f in range(4,23)])
        finally:
            self.page.evaluate("MotionRecipe.png=window.originalPng")

    def test_cloned_final_pose_still_checks_every_frame_and_detects_damage(self):
        request=generator.example("type-title",self.defaults,self.transitions)
        request["scenes"].extend(generator.example("data-chart",self.defaults,self.transitions)["scenes"])
        request.update(width=640,height=360,fps=12)
        plan=generator.load(self.page,request,generator.ROOT,self.defaults,self.transitions)
        with tempfile.TemporaryDirectory() as tmp:
            movie,bad=(Path(tmp)/name for name in ("good.mp4","bad.mp4"))
            decoded=generator.render(self.page,plan,movie)
            self.assertEqual(decoded["frames"],plan["frames"])
            self.assertEqual(decoded,verify_movie(movie,plan,lambda f:generator.image_at(self.page,f)))
            last=plan["frames"]-1
            subprocess.run(["ffmpeg","-v","error","-i",str(movie),"-an","-vf",
                            f"drawbox=w=iw:h=ih:color=white:t=fill:enable='eq(n,{last})'",
                            "-c:v","libx264","-crf","17","-pix_fmt","yuv420p",str(bad)],check=True)
            with self.assertRaisesRegex(ValueError,f"fotograma {last}"):
                generator.verify_render(self.page,plan,bad)


if __name__=="__main__":
    unittest.main()
