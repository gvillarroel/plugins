"""Request-level regressions, including clocks, language, scope and revisions."""
import copy
from fractions import Fraction
import json
import math
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import brief_film as studio


class FilmRequests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)
        self.manifest=self.root/"film.json"
        self.dest=self.root/"render"
        self.flow=dict(concepts=["Toma","Control","Entrega"],conceptRelation="sequence")
        self.bars=dict(intent="compare-categories",unit="kg",rows=[
            dict(category="Norte",value=0),dict(category="Sur",value=None),dict(category="Este",value=-3)])
        self.measured=studio.read(studio.KITS/"mejora.json")

    def plan(self,shots,**kwargs):
        studio.write_json(self.manifest,dict(shots=shots,**kwargs))
        return studio.film(self.manifest,self.dest,plan_only=True)

    def test_time_is_exact_across_engines_and_fixed_poses(self):
        for fps in (12,23,24,25,29,30,48,50,59,60):
            for seconds in (12.25,19,24.01):
                with self.subTest(fps=fps,seconds=seconds):
                    r=self.plan([self.flow,dict(self.bars,totalDuration=2.2),self.measured],
                                width=540,height=960,fps=fps,totalDuration=seconds)
                    self.assertEqual(r["frames"],math.ceil(Fraction(str(seconds))*fps))
                    self.assertEqual([r["width"],r["height"],r["fps"]],[540,960,fps])
                    a,b,c=r["shots"]
                    self.assertEqual(b["start_frame"],a["end_frame"])
                    self.assertEqual(c["start_frame"],b["end_frame"])
                    self.assertEqual(b["end_frame"]-b["start_frame"],math.ceil(Fraction("2.2")*fps))
                    self.assertEqual(c["end_frame"],r["frames"])
        self.assertFalse(self.dest.exists())

    def test_fixed_shots_and_minimum_reading_are_respected(self):
        voice=dict(duration_s=3,cues=[dict(target="Norte",role="emphasis",mention_s=1.04)])
        shot=dict(self.bars,narration=voice)
        for seconds in (9,20):
            r=self.plan([shot,self.flow],fps=25,totalDuration=seconds)
            self.assertEqual(r["shots"][0]["end_frame"],75)
        with self.assertRaisesRegex(ValueError,"fixed timing"):
            self.plan([shot],totalDuration=4)
        with self.assertRaisesRegex(ValueError,"at least"):
            self.plan([self.flow,self.measured],totalDuration=2)
        with self.assertRaisesRegex(ValueError,"totalDuration"):
            self.plan([self.flow],totalDuration=None)
        self.assertFalse(self.dest.exists())

    def test_invalid_formats_do_not_start_the_producer(self):
        bad=[dict(width=640),dict(width=321,height=360),dict(fps=True),
             dict(fps=60.1),dict(fps=11),dict(locale="not-a-language")]
        with patch.object(studio,"from_brief",side_effect=AssertionError("Unexpected render")):
            for fields in bad:
                with self.subTest(fields=fields),self.assertRaises(ValueError):
                    self.plan([self.flow],**fields)
            with self.assertRaisesRegex(ValueError,"Shot 2"):
                self.plan([self.flow,dict(self.bars,fps=24)],fps=30)
            with self.assertRaisesRegex(ValueError,"Shot 2"):
                self.plan([self.flow,dict(self.bars,fps=30)])
        self.assertFalse(self.dest.exists())

    def test_local_data_conventions_do_not_leak_unrelated_cells_to_html(self):
        source=self.root/"cifras.csv"
        source.write_text('category,value,unused\nA,"1,234.50",DO_NOT_DISPLAY\nB,,hidden\nC,0,internal\n',encoding="utf-8")
        req=dict(intent="compare-categories",unit="kWh",data=source.name,locale="es-ES",
                 sourceLocale="en-US",totalDuration=3.2,focus="C",fps=30)
        original=copy.deepcopy(req)
        shot=studio.prepare(self.manifest,{},req)
        self.assertEqual(req,original)
        chart=shot["data"]
        self.assertEqual([r["value"] for r in chart["records"]],[1234.5,None,0])
        self.assertEqual(chart["records"][0]["sourceRow"],{"category":"A","value":"1,234.50"})
        self.assertEqual(chart["focus"],"r3")
        self.assertNotIn("title",chart)
        self.assertNotIn("DO_NOT_DISPLAY",studio.chart_html(chart))
        self.assertEqual(shot["frames"],96)

    def test_empty_title_does_not_substitute_a_column_or_a_sample(self):
        for sequence in ("process","rates"):
            project=self.root/sequence
            studio.create_kit(project,sequence=sequence)
            spec=studio.read(project/"film.json")
            spec.pop("titles")
            for brief in studio.expand(spec,project/"film.json"):
                self.assertNotIn("title",brief)
                shot=studio.prepare(self.manifest,{},brief)
                if shot["chart"]: self.assertNotIn("title",shot["data"])
                else:
                    props=shot["recipe"]["scenes"][0]["props"]
                    self.assertFalse(props.get("title"))
                    self.assertNotIn("sequence-title",[node["id"] for node in props.get("nodes",[])])

    def test_preview_reuse_does_not_reencode_the_ocean(self):
        spec=dict(width=320,height=568,fps=25,totalDuration=8,
                  shots=[dict(ocean={},totalDuration=1.2),self.flow,dict(self.bars,totalDuration=2.2)])
        studio.write_json(self.manifest,spec)
        preview=studio.film(self.manifest,self.dest,preview=True)
        self.assertFalse(preview["audio"])
        with patch("film_ocean.render_ocean",side_effect=AssertionError("Duplicate ocean")):
            final=studio.film(self.manifest,self.dest)
        self.assertEqual(final["frames"],200)
        self.assertEqual(final["shots"][0]["pattern"],"ocean")
        self.assertEqual(final["shots"][0]["end_frame"],30)
        self.assertEqual(final["shots"][1]["end_frame"],145)
        self.assertEqual(final["output_sha256"],studio.digest(Path(final["movie"])))
        self.assertTrue(studio.film(self.manifest,self.dest)["reused_film"])
        spec["shots"][0]["ocean"]["horizon"]=.58
        studio.write_json(self.manifest,spec)
        self.assertEqual(studio.film(self.manifest,self.dest,plan_only=True)["renders"],1)

    def test_cli_never_ignores_a_manifest_or_revision(self):
        command=[sys.executable,str(studio.SKILL/"scripts/line_world.py"),"film"]
        studio.write_json(self.manifest,dict(shots=[dict(ocean={},totalDuration=1)]))
        selected=self.root/"selected.json"
        studio.write_json(selected,dict(shots=[dict(ocean={},totalDuration=3)]))
        options=["--project",str(self.root),"--plan"]
        for option,value in (("--story",str(selected)),("--patch",str(selected)),("--layout","linked")):
            with self.subTest(option=option):
                result=subprocess.run([*command,*options,option,value],capture_output=True)
                self.assertEqual(result.returncode,2)
                self.assertIn(option,json.loads(result.stderr)["error"])
        self.assertEqual(json.loads(subprocess.check_output([*command,str(selected),*options]))["frames"],72)
        self.assertEqual(set(self.root.iterdir()),{self.manifest,selected})

    def test_cli_route_and_plan_do_not_write_a_project(self):
        command=[sys.executable,str(studio.SKILL/"scripts/line_world.py")]
        route=json.loads(subprocess.check_output([*command,"route","Mar animado en one pixel style con pocos puntos"],cwd=self.root))
        self.assertEqual(route["workflow"],"one-bit-sea")
        self.assertFalse(list(self.root.iterdir()))
        studio.write_json(self.manifest,dict(self.flow,totalDuration=7.1,fps=30,width=360,height=640))
        r=json.loads(subprocess.check_output([*command,"from-brief",str(self.manifest),"--plan"],cwd=self.root))
        self.assertEqual((r["delivery"],r["width"],r["height"],r["frames"]),("plan",360,640,213))
        self.assertEqual(list(self.root.iterdir()),[self.manifest])


if __name__=="__main__":
    unittest.main()
