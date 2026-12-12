#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["playwright>=1.51,<2", "numpy>=1.26", "Pillow>=11"]
# ///
"""Check the single-file catalogue, its accessible controls and the exact downloaded media."""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from playwright.sync_api import sync_playwright
import video_gallery as gallery
from request_route import route
from video_examples import example_request
from video_chart import browser_path


class VideoGallery(unittest.TestCase):
    def setUp(self):
        area = tempfile.TemporaryDirectory()
        self.addCleanup(area.cleanup)
        self.root = Path(area.name)
        self.project = self.root / "renders"
        self.output = self.root / "index.html"

    def test_catalogue_covers_all_film_and_kit_examples(self):
        ids = gallery.inventory()
        self.assertGreaterEqual(len(ids),18)
        self.assertEqual(ids[0],"mar")
        for key in ids:
            self.assertTrue(gallery.example(key)["shots"])

    def test_copied_requests_start_the_matching_manifest(self):
        for key in gallery.inventory():
            with self.subTest(key=key):
                request=example_request(key)
                plan=route(request)
                self.assertEqual(plan["options"]["example"],key)
                self.assertEqual(plan["steps"][0]["argv"][2:],["kit","--example",key,"--project","{project}"])
                self.assertEqual(plan["steps"][1]["workflow"],"adapt-example")
                self.assertIsNone(plan["steps"][1]["argv"])
                self.assertEqual(plan["status"],"review")
                summary=gallery.start_example(self.project/key,key)
                self.assertEqual(plan["options"]["exampleData"],summary["data"])
                self.assertEqual(gallery.read(Path(summary["manifest"])),gallery.example(key))

    def test_examples_never_overwrite_projects_or_use_user_text_as_a_path(self):
        for key in ("../mar","..","archivo.json","",None):
            with self.assertRaises(ValueError):
                gallery.start_example(self.project,key)
        self.assertFalse(self.project.exists())
        gallery.start_example(self.project,"mar")
        path=self.project/"film.json"
        path.write_text("edited",encoding="utf-8")
        with self.assertRaises(ValueError):
            gallery.start_example(self.project,"flujo")
        self.assertEqual(path.read_text(encoding="utf-8"),"edited")

    def test_named_request_keeps_modifiers_and_excludes_negations_or_titles(self):
        plan=route('Use the template "mar" in 16:9, 9:16 and 1:1 with subtitles from text.srt')
        self.assertEqual(plan["options"]["formats"],["16:9","9:16","1:1"])
        self.assertEqual(plan["steps"][-1]["workflow"],"check-captions")
        self.assertEqual(route('Usa el ejemplo «jerarquia» con mis datos')["missing"],["data"])
        self.assertEqual(route('Usa el ejemplo «RED DE SENSORES».')["options"]["example"],"jerarquia")
        for text in ('No uses el ejemplo «mar»', 'Video con título «mar»', 'Usa el ejemplo «../mar»'):
            self.assertNotIn("example",route(text)["options"])
        existing=route('Usa el ejemplo «mar» en el proyecto actual. Modifica el inicio de film.json')
        self.assertNotIn("gallery-example",[step["workflow"] for step in existing["steps"]])

    def test_no_overwrite_and_no_partial_publication(self):
        with patch.object(gallery,"build_record",side_effect=AssertionError("unexpected render")):
            for keys in ([],["mar","mar"],["../mar"]):
                with self.assertRaises(ValueError):
                    gallery.build_gallery(self.project,self.output,keys)
            self.output.write_bytes(b"existing")
            with self.assertRaises(ValueError):
                gallery.build_gallery(self.project,self.output)
            self.assertEqual(self.output.read_bytes(),b"existing")
        with patch.object(gallery,"build_record",side_effect=ValueError("failed")):
            target = self.root / "new.html"
            with self.assertRaisesRegex(ValueError,"failed"):
                gallery.build_gallery(self.project,target)
            self.assertFalse(target.exists())

    def test_downloads_in_a_fully_offline_browser(self):
        original = gallery.example
        def small(key):
            spec = original(key)
            spec.update(width=640,height=360,fps=24)
            if key=="mar":
                spec["shots"][0]["totalDuration"]=1
            return spec
        with patch.object(gallery,"example",side_effect=small):
            summary = gallery.build_gallery(self.project,self.output,["mar","flujo"])
        self.assertEqual(hashlib.sha256(self.output.read_bytes()).hexdigest(),summary["sha256"])
        self.assertNotIn(str(self.root),self.output.read_text(encoding="utf-8"))
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=browser_path())
            try:
                page = browser.new_page(offline=True,reduced_motion="reduce",viewport=dict(width=360,height=730))
                page.set_default_timeout(8500)
                errors = []
                page.on("pageerror",lambda error:errors.append(str(error)))
                page.goto(self.output.as_uri())
                page.locator("video").evaluate("""v=>v.readyState>=2 || new Promise((ok,fail)=>{
                    v.addEventListener("loadeddata",ok,{once:true})
                    v.addEventListener("error",()=>fail(new Error("No preview")),{once:true})
                })""")
                self.assertTrue(page.locator("video").evaluate("v=>v.paused"))
                self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth"))
                self.assertEqual(page.locator(".choice").count(),2)
                page.locator("#how summary").click()
                self.assertEqual(page.locator("#prompt").inner_text(),example_request("mar"))
                page.evaluate("""() => Object.defineProperty(navigator,'clipboard',{value:{
                    writeText:async text=>{window.copied=text}
                }})""")
                page.locator("#copyPrompt").click()
                self.assertEqual(page.evaluate("window.copied"),example_request("mar"))
                page.locator("#query").fill("sin coincidencia")
                self.assertTrue(page.locator("#empty").is_visible())
                page.locator("#clear").click()
                page.locator("#filters button",has_text="Diagramas").click()
                self.assertEqual(page.locator(".choice").count(),1)
                self.assertEqual(page.locator("#prompt").inner_text(),example_request("flujo"))
                self.assertEqual(page.locator("#promptFeedback").inner_text(),"")
                page.evaluate("()=>{navigator.clipboard.writeText=async()=>{throw Error('unavailable')}}")
                page.locator("#copyPrompt").click()
                self.assertEqual(page.evaluate("window.getSelection().toString()"),example_request("flujo"))
                page.locator("video").evaluate("""v=>v.readyState>=1 || new Promise((ok,fail)=>{
                    v.addEventListener("loadedmetadata",ok,{once:true})
                    v.addEventListener("error",()=>fail(new Error("No metadata")),{once:true})
                })""")
                self.assertGreater(page.locator("video").evaluate("v=>v.duration"),1)
                with page.expect_download() as ticket:
                    page.locator("#movie").click()
                movie = next((self.project/"flujo"/"edits").glob("*/film.mp4"))
                self.assertEqual(ticket.value.path().read_bytes(),movie.read_bytes())
                page.locator("#open").click()
                with page.expect_download() as data:
                    page.locator("#source").click()
                self.assertEqual(json.loads(data.value.path().read_bytes()),small("flujo"))
                page.keyboard.press("Escape")
                self.assertFalse(page.locator("dialog").is_visible())
                self.assertFalse(errors)
            finally:
                browser.close()


if __name__=="__main__":
    unittest.main()
