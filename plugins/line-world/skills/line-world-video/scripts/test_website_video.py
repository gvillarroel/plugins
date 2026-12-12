#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["Pillow>=11,<13", "playwright>=1.51,<2"]
# ///
"""Test preserved screenshot pixels, clear routes, exact audio clocks and cache reuse."""
import copy
import json
import math
import struct
import subprocess
import tempfile
import unittest
import wave
from io import BytesIO
from pathlib import Path
from unittest.mock import Mock, patch
from PIL import Image, ImageDraw
from website_video import build, encode_clip, inspect_article, read, render, probe


class WebsiteVideoTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=Path.cwd()); self.root = Path(self.temp.name)
        image = Image.new('RGB', (900, 500), 'white'); draw = ImageDraw.Draw(image)
        draw.rectangle((120, 140, 380, 220), fill='#696969'); draw.rectangle((520, 140, 780, 220), fill='#cfcfcf')
        draw.text((145, 164), 'Synthetic control A', fill='white'); draw.text((545, 164), 'Synthetic control B', fill='#333e48'); image.save(self.root / 'capture.png')
        self.story = {'fps': 24, 'source': {'kind': 'synthetic-test', 'scope': 'Generated control fixture, not a real website screenshot.'}, 'scenes': [{'id': 'controls', 'capture': 'capture.png', 'duration': 3, 'scale': 1.7,
            'targets': {'a': {'box': [120, 140, 260, 80], 'port': [100, 180]}, 'b': {'box': [520, 140, 260, 80], 'port': [500, 180]}},
            'cues': [{'target': 'a', 'at': .5}, {'target': 'b', 'at': 2.3}]}]}

    def tearDown(self): self.temp.cleanup()

    def compile(self, story=None):
        path = self.root / 'request.json'; path.write_text(json.dumps(story or self.story), encoding='utf-8')
        return build(self.root, path)

    def test_saved_index_is_not_replaced_by_the_tour_player(self):
        source = self.root / "index.html"
        original = b"<article><p>Original source article</p></article>"
        source.write_bytes(original)
        self.story["source"]["articleHtml"] = "index.html"
        with self.assertRaisesRegex(ValueError, "distinct"):
            self.compile()
        self.assertEqual(source.read_bytes(), original)
        self.assertFalse((self.root / "tour.json").exists())
        self.assertFalse((self.root / "tour.js").exists())

    def test_build_does_not_compile_over_its_request(self):
        request = self.root / "tour.json"
        request.write_text(json.dumps(self.story), encoding="utf-8")
        original = request.read_bytes()
        with self.assertRaisesRegex(ValueError, "distinct"):
            build(self.root, request)
        self.assertEqual(request.read_bytes(), original)
        self.assertFalse((self.root / "index.html").exists())

    def test_render_rejects_collisions_before_cache_or_diagnostic_writes(self):
        audio = self.tone()
        self.story['scenes'][0]['audio'] = audio.name
        self.compile()
        cache = self.root / "artifacts" / "website-render"
        movie, report = self.root / "movie.mp4", self.root / "review.json"
        sources = [audio, self.root / "capture.png", self.root / "tour.json", self.root / "index.html"]
        before = {path: path.read_bytes() for path in sources}
        cases = [
            (movie, movie, None, False),
            (movie, movie, None, True),
            (movie, report, movie, False),
            (movie, report, self.root / "alias" / ".." / report.name, False),
            (movie, self.root / "capture.png", None, True),
            (movie, report, audio, False),
            (self.root / "tour.json", report, None, False),
            (movie, self.root / "index.html", None, False),
            (movie, cache / "01-controls.json", None, False),
            (movie, report, cache / "01-01-a.png", True),
        ]
        with patch("playwright.sync_api.sync_playwright", side_effect=AssertionError("unexpected launch")):
            for output, receipt, poster, audit_only in cases:
                with self.subTest(receipt=receipt, poster=poster), self.assertRaisesRegex(ValueError, "distinct"):
                    render(self.root, output, receipt, audit_only=audit_only, poster=poster)
        self.assertEqual(before, {path: path.read_bytes() for path in sources})
        for path in (movie, report, cache):
            self.assertFalse(path.exists(), path)

    def test_build_keeps_original_bytes_and_self_contained_dependencies(self):
        original = (self.root / 'capture.png').read_bytes(); result = self.compile()
        self.assertTrue(result['ok']); self.assertEqual(original, (self.root / 'capture.png').read_bytes())
        for name in ['index.html', 'preview.html', 'tour.json', 'tour.js', 'website-tour.js', 'focus.js']: self.assertTrue((self.root / name).is_file())
        self.assertEqual(read(self.root / 'tour.json')['scenes'][0]['frames'], 72)

    def test_saved_article_preserves_context_captions_and_table_cells_without_site_chrome(self):
        article=self.root/"nota.html"
        article.write_text("""<!doctype html><html lang="es-ES"><head><title>Resultados</title>
          <script>throw Error('Do not run')</script></head><body><nav>Suscríbete</nav>
          <main><article><h1>¿Qué cambió?</h1><p>Pasó del <b>8 %</b> al 12,5 % en junio.</p>
          <aside>Publicidad</aside><figure><figcaption>Solo la sede Norte.</figcaption></figure>
          <p aria-hidden="true">99 %</p><p style="display: none">Otro valor</p>
          <table><tr><th>Sede</th><th>Casos</th></tr><tr><td>Norte</td><td>12.504</td></tr></table>
          <h2>Limitaciones</h2><p>Sin datos de julio.</p></article></main><footer>Contacto</footer>
          </body></html>""", encoding="utf-8")
        info=inspect_article(article)
        self.assertEqual((info["language"],info["title"],info["scope"]),("es-ES","Resultados","main"))
        self.assertEqual([b["text"] for b in info["blocks"]],["¿Qué cambió?", "Pasó del 8 % al 12,5 % en junio.",
            "Solo la sede Norte.", "Sede | Casos", "Norte | 12.504", "Limitaciones", "Sin datos de julio."])
        self.assertEqual(info["blocks"][-1]["headingBlock"],6)
        self.assertEqual(info["blocks"][2]["kind"],"figcaption")
        first=inspect_article(article,15)
        self.assertEqual(first["nextBlock"],2)
        self.assertFalse(first["blocks"][0]["partial"])
        next_part=inspect_article(article,15,first["nextBlock"])
        self.assertTrue(next_part["blocks"][0]["partial"])
        rest=inspect_article(article,100,next_part["nextBlock"],next_part["nextOffset"])
        self.assertEqual(next_part["blocks"][0]["text"]+rest["blocks"][0]["text"],info["blocks"][1]["text"])

    def test_static_article_quotes_are_exact_and_checked_again_at_render(self):
        article=self.root/"page.html"
        article.write_text("<article><h1>Controls</h1><p>Synthetic control A: -12.5 %.</p>"
                           "<p>Synthetic control B: 7.8 %.</p></article>",encoding="utf-8")
        story=copy.deepcopy(self.story)
        story.update(width=390,height=844)
        story["source"]["articleHtml"]=article.name
        scene=story["scenes"][0]
        scene["scale"]=1.05
        first,second=scene["cues"]
        first.update(phrase="First control",sourceBlock=2,excerpt="Synthetic control A")
        second.update(sourceBlock=3,excerpt="Synthetic control B")
        self.compile(story)
        report=self.root/"article-audit.json"
        result=render(self.root,self.root/"unused.mp4",report,audit_only=True)
        self.assertTrue(result["ok"],result)
        review=read(report)
        self.assertEqual(review["source"]["articleSha256"],inspect_article(article)["articleSha256"])
        self.assertEqual(review["scenes"][0]["evidence"][0]["box"],scene["targets"]["a"]["box"])
        self.assertEqual(review["scenes"][0]["evidence"][1]["excerpt"],"Synthetic control B")
        for fragment in ("12.5 %","-12","Synthetic control B"):
            first["excerpt"]=fragment
            with self.subTest(fragment=fragment), self.assertRaisesRegex(ValueError,"article block 2"):
                self.compile(story)
        article.write_text("<article>Changed after review</article>",encoding="utf-8")
        with self.assertRaisesRegex(ValueError,"article bytes changed"):
            render(self.root,self.root/"unused.mp4",report,audit_only=True)

    def test_hidden_or_script_only_articles_do_not_supply_evidence(self):
        article=self.root/"blank.html"
        article.write_text("<script>fake body</script><article hidden>Hidden.</article>",encoding="utf-8")
        with self.assertRaisesRegex(ValueError,"No static article"):
            inspect_article(article)

    def test_canvas_size_requires_a_pair_of_even_dimensions(self):
        for dimensions in ({'width': 390}, {'width': 391, 'height': 844}, {'width': 390, 'height': 0}):
            with self.subTest(dimensions=dimensions), self.assertRaisesRegex(ValueError, 'both width and height'):
                self.compile({**self.story, **dimensions})

    def test_portrait_render_preserves_actual_canvas_and_registered_targets(self):
        story = copy.deepcopy(self.story)
        story.update(width=390, height=844)
        story['scenes'][0]['scale'] = 1.05
        self.compile(story)
        movie, report = self.root / 'vertical.mp4', self.root / 'vertical.json'
        result = render(self.root, movie, report)
        self.assertTrue(result['ok'], result)
        video = next(s for s in probe(movie)['streams'] if s['codec_type'] == 'video')
        self.assertEqual((video['width'], video['height'], int(video['nb_frames'])), (390, 844, 72))
        receipt = read(report)
        self.assertEqual((receipt['width'], receipt['height']), (390, 844))
        self.assertEqual(receipt['issues'], [])
        story["width"]=420
        self.compile(story)
        changed=render(self.root,movie,report)
        self.assertTrue(changed["ok"],changed)
        self.assertEqual(read(report)["width"],420)
        self.assertFalse(read(report)["scenes"][0]["clipReused"])

    def test_crop_and_spoken_control_must_fit_actual_source(self):
        s = copy.deepcopy(self.story); s['scenes'][0]['region'] = [0, 0, 400, 500]
        with self.assertRaisesRegex(ValueError, 'spoken control'): self.compile(s)
        s['scenes'][0]['region'] = [0, 0, 901, 500]
        with self.assertRaisesRegex(ValueError, 'actual screenshot'): self.compile(s)

    def test_blank_capture_and_escaping_paths_are_rejected(self):
        Image.new('RGB', (900, 500), 'white').save(self.root / 'capture.png')
        with self.assertRaisesRegex(ValueError, 'visible content'): self.compile()
        s = copy.deepcopy(self.story); s['scenes'][0]['capture'] = '../outside.png'
        with self.assertRaisesRegex(ValueError, 'inside the project'): self.compile(s)

    def test_negative_and_unordered_cues_are_rejected(self):
        for times in [[-.1, 2], [2, 1], [.5, .5]]:
            s = copy.deepcopy(self.story)
            for cue, at in zip(s['scenes'][0]['cues'], times): cue['at'] = at
            with self.assertRaisesRegex(ValueError, 'ordered'): self.compile(s)

    def test_short_spoken_intervals_reach_the_right_control_before_the_next_pan(self):
        scene=self.story["scenes"][0]
        scene["cues"]=[dict(target="a",at=.5),dict(target="b",at=1.1),dict(target="a",at=1.7)]
        self.compile()
        report=self.root/"cues.json"
        result=render(self.root,self.root/"unused.mp4",report,audit_only=True)
        self.assertTrue(result["ok"],result)
        states=read(report)["scenes"][0]["cueStates"]
        self.assertEqual([state["target"] for state in states],["a","b","a"])
        for cue,state in zip(scene["cues"],states):
            camera,guide=state["camera"],state["guide"]
            px,py=scene["targets"][cue["target"]]["port"]
            self.assertAlmostEqual(guide["x"],px*camera["k"]+camera["x"],places=4)
            self.assertAlmostEqual(guide["y"],py*camera["k"]+camera["y"],places=4)

    def test_spoken_cue_during_dissolve_must_reach_its_port(self):
        scene=copy.deepcopy(self.story["scenes"][0])
        scene.update(id="next",cues=[dict(target="a",at=.05)])
        self.story["scenes"].append(scene)
        self.compile()
        report=self.root/"dissolve.json"
        result=render(self.root,self.root/"unused.mp4",report,audit_only=True)
        self.assertFalse(result["ok"])
        self.assertIn("spoken-guide-off-target",str(result["issues"]))
        scene["cut"]=True
        self.compile()
        result=render(self.root,self.root/"unused.mp4",report,audit_only=True)
        self.assertTrue(result["ok"],result)

    def test_dark_ui_and_declared_dark_theme_require_real_light_recapture(self):
        s = copy.deepcopy(self.story); s['source']['theme'] = 'dark'
        with self.assertRaisesRegex(ValueError, 'native light theme'): self.compile(s)
        image = Image.new('RGB', (900, 500), '#0d1117'); draw = ImageDraw.Draw(image)
        draw.rectangle((120, 140, 380, 220), fill='#555555'); draw.text((145, 164), 'Synthetic dark UI', fill='white'); image.save(self.root / 'capture.png')
        original = (self.root / 'capture.png').read_bytes()
        with self.assertRaisesRegex(ValueError, 'Select the native light theme'): self.compile()
        self.assertEqual(original, (self.root / 'capture.png').read_bytes())

    def tone(self):
        path = self.root / 'tone.wav'
        with wave.open(str(path), 'wb') as out:
            out.setnchannels(1); out.setsampwidth(2); out.setframerate(48000)
            out.writeframes(b''.join(struct.pack('<h', round(5000 * math.sin(2 * math.pi * 220 * n / 48000))) for n in range(36000)))
        return path

    def test_measured_audio_is_preserved_and_cannot_exceed_scene(self):
        self.tone(); s = copy.deepcopy(self.story); s['scenes'][0].update(audio='tone.wav', audioLead=2.5)
        with self.assertRaisesRegex(ValueError, 'Measured speech'): self.compile(s)
        s['scenes'][0]['audioLead'] = .2; self.compile(s)
        self.assertAlmostEqual(read(self.root / 'tour.json')['scenes'][0]['observedAudioSeconds'], .75)

    def test_real_render_audio_decode_and_unchanged_cache(self):
        self.tone(); s = copy.deepcopy(self.story)
        for name in ['second', 'third']:
            item = copy.deepcopy(s['scenes'][0]); item['id'] = name; s['scenes'].append(item)
        s['scenes'][0].update(audio='tone.wav', audioLead=.2); self.compile(s)
        movie, report, poster = self.root / 'final.mp4', self.root / 'review.json', self.root / 'poster.png'
        result = render(self.root, movie, report, poster=poster); self.assertTrue(result['ok'], result)
        p = probe(movie); video = next(v for v in p['streams'] if v['codec_type'] == 'video')
        self.assertEqual(int(video['nb_frames']), 216); self.assertTrue(any(v['codec_type'] == 'audio' for v in p['streams']))
        self.assertTrue(read(report)['fullDecode']); before = movie.stat().st_mtime_ns
        self.assertTrue(render(self.root, movie, report)['reused']); self.assertEqual(before, movie.stat().st_mtime_ns)
        s['scenes'][0]['cues'][1]['at'] = 2.6; self.compile(s)
        self.assertTrue(render(self.root, movie, report)['ok'])
        self.assertEqual([r['clipReused'] for r in read(report)['scenes']], [False, False, True])
        accepted = movie.read_bytes()
        run = subprocess.run

        def reject_decode(command, **kwargs):
            if command[0] == "ffmpeg" and command[-3:] == ["-f", "null", "-"]:
                raise subprocess.CalledProcessError(1, command)
            return run(command, **kwargs)

        with patch("website_video.subprocess.run", side_effect=reject_decode):
            self.assertFalse(render(self.root, movie, self.root / "rejected.json")["ok"])
        self.assertEqual(movie.read_bytes(), accepted)
        self.assertFalse(list(movie.parent.glob(".website-export-*")))
        (self.root / 'capture.png').write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError, 'Screenshot bytes changed'): render(self.root, movie, report)

    def test_encoder_failure_keeps_prior_clip_and_cleans_staging(self):
        image = BytesIO()
        Image.new("RGB", (320, 180), "white").save(image, format="JPEG")
        page = Mock()
        page.evaluate.return_value = {"pose": 1}
        page.screenshot.return_value = image.getvalue()
        clip = self.root / "controls.mp4"
        self.assertEqual(encode_clip(page, 0, {"frames": 2}, 24, clip), 1)
        accepted = clip.read_bytes()
        self.assertEqual(int(probe(clip)["streams"][0]["nb_frames"]), 2)

        page.screenshot.return_value = b"invalid screenshot"
        with self.assertRaises(ValueError):
            encode_clip(page, 0, {"frames": 2}, 24, clip)
        self.assertEqual(clip.read_bytes(), accepted)
        self.assertFalse(list(self.root.glob(".website-clip-*")))

    def test_blocked_guide_route_fails_instead_of_covering_control(self):
        s = copy.deepcopy(self.story); s['scenes'][0]['targets']['a']['port'] = [200, 180]; self.compile(s)
        self.assertFalse(render(self.root, self.root / 'unused.mp4', self.root / 'blocked.json', audit_only=True)['ok'])
        self.assertFalse(read(self.root / 'blocked.json')['ok'])


if __name__ == '__main__': unittest.main()
