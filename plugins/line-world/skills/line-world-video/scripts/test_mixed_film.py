"""Check the silent offline preview, published cuts, audio and cache of a mixed film."""
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
from playwright.sync_api import sync_playwright

import brief_film as studio
import line_world
from video_chart import browser_path


class MixedFilm(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.dir = Path(temp.name)
        self.manifest = self.dir / "film.json"
        self.project = self.dir / "output"
        self.movie = self.dir / "entrada técnica.mp4"
        self.clip = dict(clip=self.movie.name, start=.25, totalDuration=.75, fit="cover")
        self.diagram = dict(concepts=["Revisar","Entregar"], conceptRelation="sequence", totalDuration=4)
        self.chart = dict(intent="compare-categories",unit="min",colorset="auto",totalDuration=2.2,
                          rows=[dict(category="A",value=-2),dict(category="B",value=0)])
        self.spec = dict(shots=[self.clip,self.diagram,self.chart,dict(self.clip,audio="mute")],
                         width=360,height=640,fps=25)
        studio.write_json(self.manifest,self.spec)
        subprocess.run(["ffmpeg","-v","error","-f","lavfi","-i","testsrc2=d=1.25:r=24:size=352x198",
                        "-f","lavfi","-i","sine=duration=1.25:sample_rate=48000","-c:v","libx264",
                        "-pix_fmt","yuv420p","-c:a","aac",str(self.movie)],check=True)

    def film(self,**kwargs):
        return studio.film(self.manifest,self.project,**kwargs)

    def test_pausing_locks_the_frame_and_localizes_controls(self):
        studio.write_json(self.manifest,dict(self.spec,locale="en-US"))
        path=Path(self.film(preview=True)["preview"])
        with sync_playwright() as pw:
            browser=pw.chromium.launch(executable_path=browser_path())
            try:
                page=browser.new_page(offline=True,viewport={"width":375,"height":680})
                page.set_default_timeout(7000)
                page.goto(path.as_uri())
                page.wait_for_selector('#stage[data-frame="0"]')
                self.assertEqual(page.locator("html").get_attribute("lang"),"en")
                self.assertIn("Video clip",page.locator("#shots button").first.text_content())
                self.assertIn("4 shots",page.locator("#heading").text_content())
                # Simulate decoder drift without relying on wall-clock speed.
                page.evaluate("""() => {
                    const video=document.querySelector("video"), play=document.querySelector("#play");
                    play.click();
                    video.currentTime=.34;
                    play.click();
                }""")
                page.wait_for_function("""() => {
                    const video=document.querySelector("video");
                    return video.paused && !video.seeking && Math.abs(video.currentTime*25-.25)<.001;
                }""")
                self.assertEqual(page.locator("#play").get_attribute("aria-label"),"Play")
                self.assertTrue(page.locator("#error").is_hidden())
            finally:
                browser.close()

    def test_invalid_late_clip_prevents_any_render(self):
        self.spec["shots"] += [dict(self.clip,start=2),{"clip":"https://example.invalid/file.mp4"}]
        studio.write_json(self.manifest,self.spec)
        with patch.object(studio,"export_media",side_effect=AssertionError("Unexpected render")):
            with self.assertRaises(ValueError) as error:
                self.film()
        for i in (5,6):
            self.assertIn(f"Shot {i}",str(error.exception))
        self.assertFalse(self.project.exists())

    def test_single_clip_uses_the_same_path_in_from_brief(self):
        request=self.dir/"intro.json"
        studio.write_json(request,dict(self.clip,width=360,height=640,fps=25))
        result=line_world.from_brief(request,self.project)
        self.assertEqual(result["delivery"],"rendered")
        self.assertEqual(studio.digest(Path(result["movie"])),result["output_sha256"])
        self.assertEqual(studio.read(Path(result["receipt"]))["frames"],19)
        with self.assertRaisesRegex(ValueError,"unused"):
            line_world.from_brief(request,self.project)

    def test_matching_plan_preview_and_delivery(self):
        original = studio.digest(self.movie)
        plan = self.film(plan_only=True)
        self.assertFalse(self.project.exists())
        self.assertEqual([s["audio"] for s in plan["shots"]],[True,False,False,False])
        self.assertEqual(plan["frames"],19+100+55+19)
        preview = self.film(preview=True)
        path = Path(preview["preview"])
        self.assertNotIn(self.movie.name,path.read_text(encoding="utf-8"))
        media = list(path.parent.rglob("*.mp4"))
        self.assertEqual(len(media),1)
        probe = json.loads(subprocess.check_output(["ffprobe","-v","error","-show_streams","-of","json",str(media[0])]))
        self.assertEqual([x["codec_type"] for x in probe["streams"]],["video"])
        self.assertEqual(int(probe["streams"][0]["nb_frames"]),19)
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=browser_path())
            try:
                page=browser.new_page(offline=True,viewport={"width":375,"height":680})
                page.set_default_timeout(6500)
                errors=[]
                page.on("pageerror",lambda exc:errors.append(str(exc)))
                page.goto(path.as_uri())
                page.wait_for_selector('#stage[data-frame="0"]')
                for index in [2,1,3,0]:
                    page.locator(f'#shots button[data-shot="{index}"]').click()
                    page.wait_for_selector(f'#stage[data-shot="{index}"][data-local-frame="0"]')
                    self.assertEqual(page.locator("#stage video").is_visible(),index in (0,3))
                page.keyboard.press("ArrowRight")
                page.wait_for_selector('#stage[data-frame="1"]')
                self.assertAlmostEqual(page.locator("#stage video").evaluate("v=>v.currentTime"),.05,places=3)
                self.assertTrue(page.locator("#error").is_hidden())
                self.assertEqual(errors,[])
            finally:
                browser.close()
        result=self.film()
        self.assertEqual(result["frames"],plan["frames"])
        self.assertTrue(studio.read(Path(result["receipt"]))["movie"]["audio"])
        self.assertTrue(self.film()["reused_film"])
        self.assertEqual(studio.digest(self.movie),original)
        self.spec["shots"][0]["start"]=.125
        studio.write_json(self.manifest,self.spec)
        self.assertEqual(self.film(plan_only=True)["renders"],1)


if __name__=="__main__":
    unittest.main()
