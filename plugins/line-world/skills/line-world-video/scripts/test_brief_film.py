"""Exercise film planning, on-disk reuse, correction and recovery without a browser."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import brief_film as studio
from narration_track import digest


def fake_producer(request, stage, *, prepared):
    scene, notes = prepared
    studio.write_json(stage / "direction.json", notes)
    clock = studio.prepare(request, {})
    movie = stage / "scene.mp4"
    movie.write_bytes(request.read_bytes())
    frames = clock["frames"]
    report = {"output_sha256": digest(movie)}
    if scene:
        studio.write_json(stage / "scene.json", scene)
        report.update(fps=24, frames=frames, decoded={"frames": frames})
    else:
        studio.write_json(stage / "data.json", notes["d3_chart"])
        report.update(movie=dict(frames=frames, fps=24))
    studio.write_json(stage / "scene.qa.json", report)
    return {"delivery": "rendered"}


def fake_assembly(movies, target):
    target.write_bytes(b"".join(m.read_bytes() for m in movies))
    frames = 0
    for movie in movies:
        report = studio.read(movie.parent / "scene.qa.json")
        frames += report.get("movie", report)["frames"]
    return dict(frames=frames, fps=24, output_sha256=digest(target))


class FilmTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "prueba"
        self.manifest = self.root / "film.json"
        self.producer = self.enterContext(patch.object(studio, "from_brief", side_effect=fake_producer))
        self.join = self.enterContext(patch("film_assembly.assemble", side_effect=fake_assembly))

    def run_film(self, **options):
        return studio.film(self.manifest, self.root, **options)

    def test_series_palette_and_threshold_reach_plan_and_preview(self):
        source = studio.KITS / "tendencia.json"
        plain = studio.prepare(source, {})
        request = dict(studio.read(source), colorset="colorset2", threshold={"label":"Meta","value":8})
        shot = studio.prepare(source, {}, request)
        self.assertNotEqual(plain["picture"], shot["picture"])
        self.assertEqual(shot["data"]["colorset"], "colorset2")
        self.assertEqual(shot["notes"]["d3_chart"]["threshold"], request["threshold"])
        self.assertIn("#007298", studio.chart_html(shot["data"]))
        with self.assertRaises(ValueError):
            studio.prepare(source, {}, dict(request, colorset="invalid"))

    def test_plan_never_encodes_and_aggregates_errors_before_first_render(self):
        studio.create_kit(self.root)
        result = self.run_film(plan_only=True)
        self.assertEqual(result["renders"], 3)
        self.assertEqual(result["frames"], result["render_frames"])
        self.assertFalse((self.root / "shots").exists())
        first, *others = studio.read(self.manifest)["shots"]
        studio.write_json(self.root / others[0], {"brief": "?", "rows": []})
        studio.write_json(self.manifest, {"shots": [first, others[0], "missing.json"]})
        with self.assertRaises(ValueError) as failure:
            self.run_film()
        for index in [2, 3]:
            self.assertIn(f"Shot {index}", str(failure.exception))
        self.producer.assert_not_called()
        self.join.assert_not_called()
        with self.assertRaisesRegex(ValueError, "protect"):
            studio.create_kit(self.root)

    def test_single_source_updates_only_dependent_views(self):
        studio.create_kit(self.root, sequence="process")
        original = self.run_film()
        self.assertEqual(self.producer.call_count, 3)
        self.assertTrue(self.run_film()["reused_film"])
        self.assertEqual(self.join.call_count, 1)
        source = studio.read(self.manifest)
        source["rows"][1]["after"] = 4
        studio.write_json(self.manifest, source)
        self.assertEqual(self.run_film(plan_only=True)["renders"], 1)
        revised = self.run_film()
        self.assertEqual(revised["shots"][:2], original["shots"][:2])
        self.assertEqual(self.producer.call_count, 4)
        source["rows"][1]["before"] = 9
        studio.write_json(self.manifest, source)
        self.assertEqual(self.run_film()["renders"], 2)
        self.assertEqual(self.producer.call_count, 6)
        self.assertEqual(digest(Path(original["movie"])), original["output_sha256"])

    def test_csv_change_invalidates_both_rates_and_round_trip_restores_film(self):
        studio.create_kit(self.root, sequence="rates")
        spec = studio.read(self.manifest)
        del spec["rows"]
        studio.write_json(self.manifest, dict(spec, data="datos.csv"))
        csv = self.root / "datos.csv"
        original = "category,numerator,denominator\nNorte,48,60\nSur,36,40\n"
        csv.write_text(original)
        first = self.run_film()
        csv.write_text(original.replace("48", "47"))
        self.assertEqual(self.run_film()["renders"], 2)
        csv.write_text(original)
        self.assertEqual(first["movie"], self.run_film()["movie"])
        csv.write_text(original.replace("48", "95"))
        with self.assertRaisesRegex(ValueError, "Shot 1"):
            self.run_film()
        self.assertEqual(self.producer.call_count, 4)

    def test_damaged_outputs_are_preserved_and_repaired_once(self):
        studio.create_kit(self.root, ["flujo"])
        old = self.run_film()
        original = self.root / "shots" / old["shots"][0]["clip"] / "scene.mp4"
        original.write_bytes(b"damaged")
        repaired = self.run_film()
        self.assertEqual(original.read_bytes(), b"damaged")
        self.assertNotEqual(old["movie"], repaired["movie"])
        self.assertTrue(self.run_film()["reused_film"])
        Path(repaired["movie"]).write_bytes(b"edited")
        again = self.run_film()
        self.assertFalse(again["reused_film"])
        self.assertEqual(again["renders"], 0)
        self.assertTrue(self.run_film()["reused_film"])
        self.assertEqual(self.producer.call_count, 2)
        self.assertEqual(self.join.call_count, 3)

    def test_duplicate_shots_render_once_and_reordering_reuses_both(self):
        studio.create_kit(self.root, ["evento", "mensajes", "evento"])
        result = self.run_film()
        self.assertEqual(result["renders"], 2)
        self.assertEqual(result["shots"][0]["clip"], result["shots"][2]["clip"])
        names = studio.read(self.manifest)["shots"]
        studio.write_json(self.manifest, {"shots": names[1:]})
        self.assertEqual(self.run_film()["renders"], 0)
        self.assertEqual(self.producer.call_count, 2)
        self.assertEqual(self.join.call_count, 2)

    def test_failed_join_does_not_publish_and_keeps_good_shots(self):
        studio.create_kit(self.root, ["evento", "mejora"])
        self.join.side_effect = ValueError("bad frame")
        with self.assertRaisesRegex(ValueError, "bad frame"):
            self.run_film()
        self.assertFalse(list(self.root.rglob("film.mp4")))
        self.join.side_effect = fake_assembly
        self.assertEqual(self.run_film()["renders"], 0)
        self.assertEqual(self.producer.call_count, 2)

    def test_changed_engine_invalidates_only_its_own_shots(self):
        studio.create_kit(self.root)
        self.run_film()
        motion = studio.engine(False)
        with patch.object(studio, "engine", side_effect=lambda chart: "new" if chart else motion):
            self.assertEqual(self.run_film()["renders"], 1)

    def test_new_recording_is_checked_before_any_render_and_remuxed_separately(self):
        studio.create_kit(self.root, ["flujo", "mejora"])
        source = self.root / "02-mejora.json"
        audio = self.root / "audio.wav"
        audio.write_bytes(b"wrong")
        voice = dict(audio=audio.name, duration_s=7, cues=[dict(target="Búsqueda", role="emphasis", mention_s=3)])
        studio.write_json(source, dict(studio.read(source), narration=voice))
        with patch("narration_track.metadata", return_value={"duration": 3}):
            with self.assertRaisesRegex(ValueError, "Shot 2"):
                self.run_film()
        self.producer.assert_not_called()

        def mux(movie, receipt, narration, folder):
            recording = folder / narration["audio"]
            movie.write_bytes(movie.read_bytes() + recording.read_bytes())
            studio.write_json(receipt, dict(studio.read(receipt), output_sha256=digest(movie),
                                            narration={"audio_sha256": digest(recording)}))

        with patch("narration_track.metadata", return_value={"duration": 7}), patch.object(studio, "attach", side_effect=mux) as attach:
            first = self.run_film()
            audio.write_bytes(b"new take")
            second = self.run_film()
            self.assertEqual(second["renders"], 0)
            self.assertNotEqual(first["output_sha256"], second["output_sha256"])
            self.assertTrue(self.run_film()["reused_film"])
            self.assertEqual(attach.call_count, 2)
            self.assertEqual(self.producer.call_count, 2)


if __name__ == "__main__":
    unittest.main()
