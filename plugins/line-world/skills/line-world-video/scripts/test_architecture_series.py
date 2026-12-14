"""Checks for self-contained episode packaging, timestamps and project integrity."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import architecture as director
import architecture_film as film
import architecture_series as series
from caption_tracks import parse_srt


def playlist():
    return director.load(director.EXAMPLES / "serie.json")


class SeriesTest(unittest.TestCase):
    def test_list_uses_all_bundled_questions_and_views(self):
        rows = director.catalog()
        self.assertEqual(tuple(row["id"] for row in rows), director.EXAMPLE_IDS)
        self.assertEqual({view for row in rows for view in row["views"]}, set(director.LAYOUTS))

    def test_new_series_prefers_authored_drafts_and_keeps_verified_movies(self):
        with TemporaryDirectory() as directory, patch.object(series, "explain") as render, \
                patch.object(series, "verified") as verified:
            root = Path(directory)
            (root/"requisitos").mkdir()
            (root/"requisitos/video.mp4").touch()
            director.explain(root/"componentes",example="componentes",draft=True)
            entries = playlist()["episodes"][:3]
            series.render_missing(root, entries)
            verified.assert_called_once_with(root, "requisitos")
            self.assertEqual(render.call_count, 2)
            render.assert_any_call(root/"componentes", example=None)
            render.assert_any_call(root/"reintentos", example="reintentos")
            render.reset_mock()
            self.assertRaises(ValueError,series.render_missing,root,[*entries,{"id":"custom"}])
            render.assert_not_called()

    def test_quiz_answers_and_named_scenes_exist_in_each_story(self):
        data = playlist()
        keys = tuple(series.validate_entry(e) for e in data["episodes"])
        self.assertEqual(keys, director.EXAMPLE_IDS)
        for entry in data["episodes"]:
            story = director.validate(director.load(director.EXAMPLES / (entry["id"] + ".json")))
            ids = {s["id"] for s in story["scenes"]}
            self.assertIn(entry["review"], ids)
            self.assertIn(entry["poster"], ids)
            if "referenceLabel" in entry:
                self.assertTrue(story["references"])
        subsets = [director.load(director.EXAMPLES / (name + ".json")) for name in ("cine", "tienda")]
        self.assertEqual(keys, tuple(series.episode_id(e) for sub in subsets for e in sub["episodes"]))

    def test_bad_answer_local_paths_and_duplicate_options_are_rejected(self):
        entry = playlist()["episodes"][0]
        for bad in (dict(id="../requisitos"), dict(id="/tmp"), dict(answer=True), dict(answer=3), dict(answer=-1),
                    dict(poster=""), dict(quiz=None), dict(why=" "), dict(options=["A","A"]), dict(options=[3,"b"])):
            with self.subTest(bad=bad):
                self.assertRaises(ValueError, series.validate_entry, {**entry, **bad})

    def test_output_is_separate_from_episode_sources(self):
        root = Path.cwd()
        data = playlist()
        self.assertRaises(ValueError, series.build, root, data, root / "requisitos/index.html")
        self.assertRaises(ValueError, series.build, root, data, root / "file.mp4")
        self.assertRaises(ValueError, series.build, root, dict(title="a",episodes=[]), root/"file.html")
        data["episodes"].append(data["episodes"][-1])
        self.assertRaises(ValueError, series.build, root, data, root/"file.html")

    def test_arbitrary_user_copy_cannot_close_a_script_element(self):
        value = {"title":"Cierre </script><script>1</script> Á & ©", "text":"\u2028a\u2029"}
        encoded = series.script_data(value)
        self.assertEqual(json.loads(encoded), value)
        self.assertNotIn("<", encoded)
        self.assertTrue(encoded.isascii())
        with TemporaryDirectory() as directory, patch.object(series, "episode", return_value={"duration":2,"story":value}):
            root = Path(directory)
            target = root / "test.html"
            data = playlist()
            data["title"] = value["title"]
            result = series.build(root, data, target)
            delivered = target.read_text(encoding="utf-8")
            self.assertNotIn("<script>1", delivered)
            self.assertNotIn("@@SERIES@@", delivered)
            self.assertEqual(director.digest(target), result["sha256"])

    def test_checked_movie_and_its_source_must_still_match(self):
        with TemporaryDirectory() as directory:
            base = Path(directory).resolve()
            project = base / "requisitos"
            project.mkdir()
            src = director.load(director.EXAMPLES / "requisitos.json")
            director.write(project / "story.json", src)
            movie = project / "video.mp4"
            movie.write_bytes(b"unverified")
            review = dict(ok=True,published=True,candidateSha256="stale",inputs={})
            director.write(project/"review.json", review)
            self.assertRaisesRegex(ValueError, "verified", series.verified, base, project.name)
            review.update(candidateSha256=director.digest(movie))
            director.write(project/"review.json", review)
            clock = project/"timeline.js"
            clock.write_text('window.production={"story":{}};', encoding="utf-8")
            self.assertRaisesRegex(ValueError, "rebuild", series.verified, base, project.name)
            content = dict(story=dict(src, width=1920, height=1080))
            clock.write_text("window.production="+json.dumps(content)+";", encoding="utf-8")
            self.assertRaisesRegex(ValueError, "stale render", series.verified, base, project.name)

    def test_film_subtitle_conversion_rounds_only_the_start_of_each_episode(self):
        rows = [dict(startMs=190, endMs=1506, text="Una\nfrase."),dict(startMs=1682, endMs=2028, text="Más.")]
        blocks = list(film.shift(rows, 1352, 30, 13))
        self.assertTrue(blocks[0].startswith("13\n00:00:45,257 --> 00:00:46,573\n"))
        self.assertEqual(parse_srt("".join(blocks))[1],dict(startMs=46749,endMs=47095,text="Más."))
        self.assertEqual(film.stamp(3600013),"01:00:00,013")
        self.assertEqual(film.escape("R1 = #23;"),r"R1 \= \#23\;")


if __name__ == "__main__":
    unittest.main()
