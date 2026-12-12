#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["playwright>=1.51,<2"]
# ///
"""Contract and browser regressions for the offline video-chart producer."""
import json
from argparse import Namespace
import math
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import Mock

from playwright.sync_api import sync_playwright
import video_chart as producer


def comparison(values):
    return {"unit":"variación (%)","locale":"es-ES","signed":True,
            "records":[{"id":f"r{i}","label":f"Mercado {i}","value":v} for i,v in enumerate(values)]}


def timeline(values):
    dates = ["2024-02-01","2024-02-02","2024-02-07","2024-02-08","2024-03-01"]
    return {"kind":"time-series","unit":"grados","id":"temperatura","locale":"es-ES",
            "observations":[{"date":k,"value":v} for k,v in zip(dates,values)]}


class ExportSourceTest(unittest.TestCase):
    def test_frame_count_uses_exact_decimal_duration_and_includes_a_partial_final_tick(self):
        for duration,fps,expected in ((2.2,24,53),(2.2,25,55),(8.3,30,249),(4.15,60,249),(2.2001,25,56)):
            with self.subTest(duration=duration,fps=fps):
                self.assertEqual(producer.frame_count(duration,fps),expected)
        for fps in (0,61,29.97,True):
            with self.assertRaises(ValueError):
                producer.frame_count(2.2,fps)

    def test_still_receipt_preserves_source_rows_and_clock_without_visible_credits(self):
        with tempfile.TemporaryDirectory() as folder:
            project=Path(folder)
            spec=dict(unit="USD",locale="en-US",duration=2.2,signed=True,
                      source={"name":"Synthetic ledger","sheet":"Totals"},sources=["Q1","Q2"],
                      records=[dict(id="east",label="East",value=-843018543.45,sourceRow=8,source="Q1"),
                               dict(id="south",label="South",value=None,sourceRow=11,source="Q2"),
                               dict(id="west",label="West",value=520000000.22,sourceRow=6,source="Q2")])
            data=producer.check_data(spec)
            producer.build_project(project,data)
            self.assertEqual(json.loads((project/"data.json").read_text(encoding="utf-8")),spec)
            args=Namespace(width=320,height=568,at=1,mp4=None,fps=25,
                           svg=project/"chart.svg",screenshot=project/"chart.png",receipt=project/"receipt.json")
            self.assertEqual(producer.export(args,project,data),0)
            report=json.loads(args.receipt.read_text(encoding="utf-8"))
            self.assertEqual([report[k] for k in ("fps","frameCount","duration","seconds")],[25,55,2.2,1])
            for key in ("source","sources","locale"):
                self.assertEqual(report[key],spec[key])
            self.assertEqual(report["sourceValues"],spec["records"])
            svg=args.svg.read_text(encoding="utf-8")
            self.assertNotIn("Synthetic ledger",svg)
            self.assertNotIn("sourceRow",svg)
            self.assertIn('lang="en-US"',svg)
            self.assertIn("No data",svg)
            self.assertIn("−843,018,543.45",svg)

    def test_auto_palette_uses_connected_marks_and_preserves_overrides(self):
        target = {"label":"Meta", "value":5}
        for values,selected in (([1,2,3,4,4],"colorset1"), ([1,None,9,8,7],"colorset1"),
                                ([1,9,None,6,7],"colorset2"), ([1,5,4,2,1],"colorset2")):
            data = producer.check_data(dict(timeline(values),threshold=target))
            choice = producer.palette_decision(data)
            self.assertEqual(choice["selected"],selected)
            self.assertEqual(choice,producer.palette_decision(dict(data,colorset="auto")))
            for pin in ("colorset1","colorset2"):
                self.assertEqual(producer.palette_decision(dict(data,colorset=pin))["selected"],pin)
        self.assertEqual(producer.palette_decision(comparison(list(range(8))))["selected"],"colorset1")

    def test_palette_build_and_export_contract(self):
        with tempfile.TemporaryDirectory() as folder:
            project=Path(folder)
            data=producer.check_data(dict(timeline([1,None,3,4,9]), colorset="colorset2",
                                          threshold={"label":"Meta", "value":8}))
            producer.build_project(project,data)
            args=Namespace(width=720,height=1280,at=None,mp4=None,fps=24,
                           svg=project/"chart.svg",screenshot=project/"chart.png",receipt=project/"receipt.json")
            self.assertEqual(producer.export(args,project,data),0)
            receipt=json.loads(args.receipt.read_text(encoding="utf-8"))
            self.assertEqual(receipt["palette"],"colorset2")
            self.assertTrue(receipt["checks"]["thresholdMatchesScale"])
            self.assertIn('data-colorset="colorset2"',args.svg.read_text(encoding="utf-8"))
            self.assertIn('viewBox="0 0 720 1280"',args.svg.read_text(encoding="utf-8"))

    def test_threshold_is_a_numeric_reference_in_a_time_series_only(self):
        data=timeline([1,2,None,4,5])
        for threshold in (False,None,{},{"label":"Goal","value":None},{"label":"Goal","value":True},
                          {"label":"Goal","value":math.inf},{"label":"Goal","value":"3"},{"label":"","value":3}):
            with self.subTest(threshold=threshold), self.assertRaises(ValueError):
                producer.check_data(dict(data,threshold=threshold))
        with self.assertRaises(ValueError):
            producer.check_data(dict(comparison([1,2]),threshold={"label":"Goal","value":1}))
        for invalid in (None,[],False,"cs2","colorset3"):
            with self.assertRaises(ValueError):
                producer.check_data(dict(data,colorset=invalid))

    def test_simple_cues_require_known_ids_and_non_overlapping_intervals(self):
        cue=dict(target="r0",start=1,end=2)
        for cues in ([],[dict(cue,target="wrong")],[dict(cue,target=[])],[dict(cue,start=True)],
                     [dict(cue,start=-1)],[dict(cue,end=9)],[cue,dict(cue,start=1.5)],
                     [cue,dict(cue,start=0,end=.7)]):
            with self.subTest(cues=cues), self.assertRaises(ValueError):
                producer.check_data(dict(comparison([1,2]),focusCues=cues))
        with self.assertRaises(ValueError):
            producer.check_data(dict(timeline([1,None,3]),focusCues=[cue]))

    def test_oversized_plans_and_long_filter_expressions_fall_back_to_a_lazy_clock(self):
        page=Mock()
        self.assertEqual(producer.capture_plan(page,1000000,60),(range(1000000),[]))
        page.evaluate.assert_not_called()
        page.evaluate.return_value=list(range(0,400,2))
        self.assertEqual(producer.capture_plan(page,400,24),(range(400),[]))

    def test_local_edits_disable_the_hold_shortcut(self):
        with tempfile.TemporaryDirectory() as folder:
            project=Path(folder)
            data=producer.check_data(comparison([0,2]))
            producer.build_project(project,data)
            self.assertTrue(producer.standard_project(project,data))
            for name in ("scene.html","d3.min.js"):
                source=project/name
                original=source.read_bytes()
                source.write_bytes(original+b"\n")
                self.assertFalse(producer.standard_project(project,data))
                source.write_bytes(original)

    def test_update_recomputes_the_palette_and_preserves_the_source_and_previous_export(self):
        with tempfile.TemporaryDirectory() as folder:
            project=Path(folder)
            data=producer.check_data(dict(timeline([1,None,8,6,7]),title="Antes",threshold={"label":"Meta","value":5}))
            producer.build_project(project,data)
            self.assertEqual(producer.palette_decision(data)["selected"],"colorset1")
            movie=project/"previous.mp4"
            movie.write_bytes(b"previous export")
            del data["title"]
            data["observations"][1]["value"]=2
            data["observations"][0]["date"]="2024-01-30"
            data["unit"]="Temperatura en °C"
            source=json.dumps(data,ensure_ascii=False).encode("utf-8-sig")
            (project/"data.json").write_bytes(source)
            updated,changed=producer.update_project(project)
            self.assertTrue(changed)
            self.assertTrue(producer.standard_project(project,updated))
            self.assertEqual(producer.palette_decision(updated)["selected"],"colorset2")
            self.assertEqual((project/"data.json").read_bytes(),source)
            self.assertEqual(movie.read_bytes(),b"previous export")
            self.assertEqual(producer.update_project(project),(updated,False))

    def test_update_leaves_custom_scenes_and_invalid_edits_untouched(self):
        with tempfile.TemporaryDirectory() as folder:
            project=Path(folder)
            data=producer.check_data(comparison([1,2]))
            producer.build_project(project,data)
            data["records"][1]["value"]=-4
            (project/"data.json").write_text(json.dumps(data),encoding="utf-8")
            for name in ("scene.html","d3.min.js"):
                source=project/name
                old=source.read_bytes()
                source.write_bytes(old+b"\n")
                previous=(project/"scene.html").read_bytes()
                with self.assertRaisesRegex(ValueError,"customized"):
                    producer.update_project(project)
                self.assertEqual((project/"scene.html").read_bytes(),previous)
                source.write_bytes(old)
            previous=(project/"scene.html").read_bytes()
            (project/"data.json").write_text("{}",encoding="utf-8")
            with self.assertRaisesRegex(ValueError,"unit"):
                producer.update_project(project)
            self.assertEqual((project/"scene.html").read_bytes(),previous)

    @unittest.skipUnless(shutil.which("ffmpeg"),"requires FFmpeg")
    def test_custom_motion_outside_content_is_captured_on_every_tick(self):
        with tempfile.TemporaryDirectory() as folder:
            project=Path(folder)
            data=producer.check_data({**comparison([0,2]),"duration":2.1})
            producer.build_project(project,data)
            source=project/"scene.html"
            custom="""<script>
                const paintChart=renderAt;
                const badge=d3.select('#stage').append('circle').attr('cy',12).attr('r',5).attr('fill','#9e1b32');
                window.renderAt=t=>{ badge.attr('cx',15+t*100); return paintChart(t); };
                </script>"""
            source.write_text(source.read_text(encoding="utf-8").replace("</body>",custom+"</body>"),encoding="utf-8")
            args=Namespace(width=960,height=540,at=None,mp4=project/"chart.mp4",fps=5,
                           svg=project/"chart.svg",screenshot=project/"chart.png",receipt=project/"receipt.json")
            self.assertEqual(producer.export(args,project,data),0)
            movie=json.loads(args.receipt.read_text(encoding="utf-8"))["movie"]
            self.assertEqual(movie,{"frames":11,"fps":5,"captures":11,"heldFrames":0})

    def test_stale_scene_fails_even_when_all_observed_values_match(self):
        with tempfile.TemporaryDirectory() as folder:
            project=Path(folder)
            data=producer.check_data(timeline([1,2,None,3,4]))
            producer.build_project(project,data)
            data["unit"]="kg"
            data["observations"][0]["date"]="2024-01-01"
            (project/"data.json").write_text(json.dumps(data),encoding="utf-8")
            args=Namespace(width=390,height=844,at=None,mp4=project/"chart.mp4",fps=24,
                           svg=project/"chart.svg",screenshot=project/"chart.png",receipt=project/"receipt.json")
            self.assertEqual(producer.export(args,project,data),2)
            report=json.loads(args.receipt.read_text(encoding="utf-8"))
            self.assertTrue(report["checks"]["sourceValues"])
            self.assertFalse(report["checks"]["sourceMatchesScene"])
            self.assertIn("data.json",report["sourceMismatch"])
            self.assertFalse(args.mp4.exists())


class VideoChartTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.runtime = sync_playwright().start()
        cls.browser = cls.runtime.chromium.launch(executable_path=producer.browser_path())

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.runtime.stop()

    def render(self, spec, width=390, height=844):
        folder=tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path=Path(folder.name)
        producer.build_project(path,producer.check_data(spec))
        page=self.browser.new_page(viewport={"width":width,"height":height})
        self.addCleanup(page.close)
        page.goto((path/"scene.html").as_uri())
        page.evaluate("document.fonts.ready")
        page.evaluate("new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)))")
        return page

    def audit(self,page):
        here=Path(__file__).parent
        layout=page.evaluate((here/"video_chart_audit.js").read_text(encoding="utf-8"))
        motion=page.evaluate((here/"video_chart_motion_audit.js").read_text(encoding="utf-8"),page.evaluate("VIDEO_DATA.duration"))
        self.assertFalse(layout["outside"])
        self.assertFalse(layout["overlaps"],layout["overlaps"])
        self.assertFalse(layout["markOverlaps"],layout["markOverlaps"])
        self.assertTrue(layout["titleMatchesSource"])
        self.assertTrue(layout["localizedLabels"])
        self.assertTrue(all(layout[k] for k in ("scale","validMarks","calendarSpacing","solidPaint","visibleNumbers","unitsVisible","sourceLabels")))
        self.assertGreaterEqual(layout["minFontPx"],12)
        self.assertTrue(motion["ok"],motion["issues"])
        return layout,motion

    def test_held_ticks_are_identical_to_exact_seeks_including_cuts_and_cue_gaps(self):
        pool=dict(encoding="pooled-rate",unit="%",records=[
            dict(id="a",label="A",value=10,numerator=1,denominator=10),
            dict(id="b",label="B",value=50,numerator=2,denominator=4)])
        paired=dict(unit="g",encoding="paired-change",duration=4.21,records=[
            dict(id="a",label="A",value=3,before=3,after=3),
            dict(id="b",label="B",value=None,before=0,after=None)],
            focusCues=[dict(target="a",start=.12,end=1.33),dict(target="b",start=2.02,end=3.6)])
        simple=dict(comparison([0,None,-3]),focusCues=[
            dict(target="r1",start=.32,end=2.5),dict(target="r0",start=2.5,end=5),
            dict(target="r2",start=5.25,end=8)])
        for spec in (pool,paired,simple,comparison([0,None,-3]),{**timeline([0,None,1,8,None]),"revealObservations":True}):
            with self.subTest(kind=spec.get("encoding",spec.get("kind"))):
                page=self.render(spec)
                fps=23
                frames=math.ceil(spec["duration"]*fps)
                keep,filters=producer.capture_plan(page,frames,fps)
                self.assertEqual(keep[0],0)
                self.assertLess(len(keep),frames)
                self.assertTrue(filters)
                changed=page.evaluate("""([frames,fps,keep])=>{
                    const starts=new Set(keep), content=document.querySelector('#stage .content');
                    let last;
                    for(let i=0;i<frames;i++){
                        renderAt(i/fps);
                        if(starts.has(i)) last=content.innerHTML;
                        if(content.innerHTML!==last) return i;
                    }
                    return null;
                }""",[frames,fps,keep])
                self.assertIsNone(changed)

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"),"requires FFmpeg and ffprobe")
    def test_ffmpeg_restores_the_exact_clock_across_a_focus_cut_and_final_hold(self):
        data={**comparison([2,-4]),"duration":5.17}
        page=self.render(data)
        with tempfile.TemporaryDirectory() as folder:
            target=Path(folder)/"chart.mp4"
            receipt=producer.export_movie(page,target,data["duration"],7,standard=True)
            self.assertEqual(receipt["frames"],37)
            self.assertGreater(receipt["heldFrames"],0)
            self.assertEqual(receipt["captures"]+receipt["heldFrames"],37)
            decoded=json.loads(subprocess.check_output([
                "ffprobe","-v","error","-count_frames","-select_streams","v:0","-show_entries",
                "stream=nb_read_frames,avg_frame_rate","-of","json",str(target)]))["streams"][0]
            self.assertEqual(decoded,{"nb_read_frames":"37","avg_frame_rate":"7/1"})

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"),"requires FFmpeg and ffprobe")
    def test_standard_frame_rates_survive_encoding(self):
        page=self.render(dict(comparison([2,-4]),duration=2.2),320,568)
        with tempfile.TemporaryDirectory() as folder:
            target=Path(folder)/"chart.mp4"
            for fps,frames in ((24,53),(25,55),(30,66),(60,132)):
                with self.subTest(fps=fps):
                    movie=producer.export_movie(page,target,2.2,fps,standard=True)
                    decoded=json.loads(subprocess.check_output([
                        "ffprobe","-v","error","-count_frames","-select_streams","v:0","-show_entries",
                        "stream=nb_read_frames,avg_frame_rate","-of","json",str(target)]))["streams"][0]
                    self.assertEqual(decoded,{"nb_read_frames":str(frames),"avg_frame_rate":f"{fps}/1"})
                    self.assertEqual((movie["fps"],movie["frames"]),(fps,frames))

    def test_eight_rows_mobile_mixed_missing_zero_and_focus(self):
        data=comparison([-12,-3,0,None,2.61,4,1,0.25])
        data["records"][2]["label"]="Serie de valores relativamente largos"
        page=self.render(data)
        layout,motion=self.audit(page)
        self.assertEqual(layout["values"],[-12,-3,0,None,2.61,4,1,0.25])
        self.assertEqual(motion["peak"],2)
        self.assertEqual(len(motion["perSecond"]),9)
        self.assertEqual(page.locator('[data-entity-id="r3"].record .source-value').text_content(),"Sin dato")
        self.assertEqual(page.locator('[data-entity-id="r3"].mark > *').count(),0)
        self.assertEqual(page.locator(".zero-dot").count(),1)
        color=page.locator(".record").last.locator("text").first.evaluate("e=>getComputedStyle(e).fill")
        self.assertEqual(color,"rgb(158, 27, 50)")
        self.assertEqual(page.locator(".record").last.locator(".source-value").text_content(),"+0,25")

    def test_simple_focus_cues_follow_ids_across_cuts_gaps_and_reverse_seeks(self):
        cues=[dict(target="r2",start=.25,end=1),dict(target="r0",start=1,end=2.35),
              dict(target="r1",start=2.5,end=3.5),dict(target="r3",start=3.5,end=4)]
        spec=dict(comparison([-400000000,0,None,43000000]),duration=4,focusCues=cues)
        spec["records"].reverse()
        page=self.render(spec,320,568)
        self.audit(page)
        for at,target in [(0,None),(.25,"r2"),(.99,"r2"),(1,"r0"),(2.35,None),(2.5,"r1"),
                          (3.5,"r3"),(4,"r3"),(.6,"r2"),(.24,None)]:
            with self.subTest(at=at):
                state=page.evaluate("t=>renderAt(t)",at)
                self.assertEqual(state["selectedId"],target)
                self.assertEqual(page.locator('[data-motion-track="end-marker"]:visible').count(),int(target is not None))
                if target:
                    expected=next(row["value"] for row in spec["records"] if row["id"]==target)
                    self.assertEqual(state["value"],expected)
                    self.assertEqual([track["target"] for track in state["tracks"]],[target,target])
                else:
                    self.assertIsNone(state["focusPoint"])
        self.assertEqual(page.locator(".mark[data-entity-id='r2'] > *").count(),0)
        self.assertEqual(page.locator(".mark[data-entity-id='r1'] .zero-dot").count(),1)

    def test_legacy_positive_shape_and_reverse_seek(self):
        data={"unit":"units","records":[{"id":"a","label":"Alpha","value":12},{"id":"b","label":"Beta","value":24}]}
        page=self.render(data,1920,1080)
        self.audit(page)
        self.assertEqual(page.evaluate("renderAt(7).selectedId"),"b")
        original=page.locator("#stage").inner_html()
        for t in (0,5,2,7):
            page.evaluate("t=>renderAt(t)",t)
        self.assertEqual(page.locator("#stage").inner_html(),original)

    def test_signed_millions_retain_the_zero_and_full_values_in_short_paired_charts(self):
        spec=dict(encoding="paired-change",locale="es-CL",unit="Saldo en pesos",records=[
            dict(id="bank",label="Tesorería",before=-240000000,after=285000000,value=285000000),
            dict(id="work",label="Proyectos",before=None,after=None,value=None)])
        for size in ((320,568),(640,360),(1080,1920),(1920,1080)):
            with self.subTest(size=size):
                page=self.render(spec,*size)
                layout,_=self.audit(page)
                self.assertEqual(layout["values"],[285000000,None])
                ticks=page.locator(".axis-tick").all_text_contents()
                self.assertIn("0",ticks)
                self.assertGreaterEqual(len(ticks),2)
                self.assertEqual(page.locator(".chart-title").count(),0)
                self.assertEqual(page.locator(".endpoint").count(),2)
                self.assertEqual(page.locator(".source-value").first.text_content(),"−240.000.000 → 285.000.000")

    def test_dense_labels_and_equations_clear_their_marks_on_small_screens(self):
        groups=[("Cierre de facturas de tarjeta de crédito",12819232,212345678),
                ("Revisión de incidencias pendientes",32,50000),
                ("Clientes del centro de atención telefónica",4299999,14300000),
                ("Charleston, zona residencial y suburbana",25,743),
                ("Recuperación en las estaciones del Norte",35,85),
                ("Transferencias internacionales",48561,263133),
                ("Recuperación del canal indirecto",512,512),
                ("Cobertura en dependencias regionales",1219891,3444444)]
        rows=[dict(id=f"r{i}",label=name,numerator=a,denominator=b,value=producer.display_rate(producer.percentage(a,b)))
              for i,(name,a,b) in enumerate(groups)]
        title="Evolución de la diferencia de precios entre el inicio y el cierre de la campaña"
        for kind,size in (("pooled-rate",(320,568)),("pooled-rate",(640,360)),("rate-comparison",(320,568))):
            with self.subTest(kind=kind,size=size):
                page=self.render(dict(encoding=kind,unit="%",locale="es-CL",title=title,records=rows),*size)
                self.audit(page)
                self.assertEqual(page.locator(".source-label").count(),len(groups))
                if kind=="pooled-rate":
                    page.locator(".denominator").first.evaluate("""bar=>{
                        const label=bar.closest(".record").querySelector(".source-label");
                        bar.setAttribute('y',label.getBoundingClientRect().top+2);
                    }""")
                    audit=(producer.SKILL/"scripts/video_chart_audit.js").read_text(encoding="utf-8")
                    self.assertTrue(page.evaluate(audit)["markOverlaps"])

    def test_long_paired_amounts_leave_the_full_name_above_the_reading(self):
        spec=dict(encoding="paired-change",locale="es-CL",unit="millones USD",records=[
            dict(id="income",label="Ingresos de proveedores internacionales",
                 before=-240000000.245,after=285000000.25,value=285000000.25),
            dict(id="cost",label="Distribución de producto base a usuarios",before=None,after=None,value=None)])
        page=self.render(spec,320,568)
        self.audit(page)
        row=page.locator(".record").first
        name=row.locator(".source-label").bounding_box()
        amount=row.locator(".source-value").bounding_box()
        self.assertLess(name["y"]+name["height"],amount["y"])

    def test_english_and_spanish_charts_preserve_generated_keys_numbers_and_untitled_headings(self):
        for locale,es in (("en-US",False),("es-ES",True)):
            missing="Sin dato" if es else "No data"
            rate="12,5 %" if es else "12.5 %"
            target="Tope de gasto" if es else "Spending cap"
            rows=[dict(id="a",label="A",value=12.5,numerator=15000000,denominator=120000000),
                  dict(id="b",label="B",value=None,numerator=0,denominator=0)]
            pairs=[dict(id="a",label="A",value=275000000.25,before=-800000000.55,after=275000000.25),
                   dict(id="b",label="B",value=None,before=0,after=None)]
            cases=[
                (dict(unit="USD",records=[dict(id="a",label="A",value=1.23e-10),dict(id="b",label="B",value=None)]),
                 [missing,"1,23E-10" if es else "1.23E-10"]),
                (dict(unit="%",encoding="rate-comparison",records=rows),
                 [missing,rate,"Casos / total observado" if es else "Cases / observed total"]),
                (dict(unit="%",encoding="pooled-rate",records=rows),
                 [missing,rate,"Porcentaje conjunto" if es else "Overall percentage"]),
                (dict(unit="USD",encoding="paired-change",records=pairs),
                 ["0 → "+missing,"−800.000.000,55 → 275.000.000,25" if es else "−800,000,000.55 → 275,000,000.25"]),
                (dict(kind="time-series",unit="USD",threshold=dict(label=target,value=5260468.75),
                      observations=[dict(date="2024-01-02",value=-800000000.5),dict(date="2024-02-29",value=275000000.25),
                                    dict(date="2025-01-15",value=None)]),
                 [missing,"×  "+missing,target+" · "+("5.260.468,75" if es else "5,260,468.75"),
                  "15 ene 2025" if es else "Jan 15, 2025"])]
            for spec,expected in cases:
                with self.subTest(locale=locale,chart=spec.get("encoding",spec.get("kind","comparison"))):
                    page=self.render(dict(spec,locale=locale),320,568)
                    layout,_=self.audit(page)
                    self.assertEqual(page.locator("#stage").get_attribute("lang"),locale)
                    self.assertEqual(page.locator("#asset-title").text_content(),spec["unit"])
                    self.assertEqual(page.locator(".chart-title").count(),0)
                    labels=page.locator("svg text").evaluate_all("els=>els.map(e=>e.getAttribute('aria-label')||e.textContent)")
                    for label in expected:
                        self.assertIn(label,labels)
                    if "threshold" in spec:
                        self.assertTrue(layout["thresholdMatchesScale"])
                        page.locator(".missing-label").evaluate("el=>el.textContent='×  ?'")
                        script=(producer.SKILL/"scripts/video_chart_audit.js").read_text(encoding="utf-8")
                        self.assertFalse(page.evaluate(script)["localizedLabels"])

    def test_all_null_and_negative_only(self):
        for values in ([None,None],[-7,-2]):
            with self.subTest(values=values):
                page=self.render(comparison(values))
                layout,_=self.audit(page)
                self.assertEqual(layout["values"],values)

    def test_pool_weights_group_sizes_and_shows_both_sums(self):
        data={"kind":"comparison","encoding":"pooled-rate","unit":"%","locale":"es-ES","duration":8,
              "records":[dict(id="small",label="Sur",numerator=2,denominator=5,value=40),
                         dict(id="large",label="Norte",numerator=1,denominator=15,value=6.67)]}
        for width,height in [(1280,720),(390,844)]:
            with self.subTest(width=width):
                page=self.render(data,width,height)
                self.audit(page)
                page.evaluate("renderAt(0)")
                self.assertFalse(page.locator(".pooled-mean").is_visible())
                page.evaluate("renderAt(2)")
                self.assertTrue(page.locator(".pooled-mean").is_visible())
                self.assertFalse(page.locator(".pooled-result").is_visible())
                page.evaluate("renderAt(6)")
                self.assertTrue(page.locator(".pooled-result").is_visible())
                self.assertEqual(page.locator(".pooled-result .expression").text_content(),"3 / 20 = 15 %")
                self.assertEqual(page.locator(".pooled-numerator .expression").text_content(),"2 + 1 = 3")
                self.assertEqual(page.locator(".pooled-denominator .expression").text_content(),"5 + 15 = 20")
                self.assertIn("23,33 %",page.locator(".pooled-mean .expression").text_content())
                widths=page.locator(".denominator").evaluate_all("els=>els.map(e=>e.getBBox().width)")
                self.assertAlmostEqual(widths[1]/widths[0],3,places=5)

    def test_pool_eight_large_groups_and_undefined_rates(self):
        for empty_groups in (0,1,8):
            rows=[]
            for i in range(8):
                total=0 if i<empty_groups else 1_000_000_000-i
                part=total//3
                rows.append(dict(id=f"r{i}",label=f"Grupo con un nombre relativamente largo {i}",
                                 numerator=part,denominator=total,value=33.33 if total else None))
            data=dict(encoding="pooled-rate",unit="%",records=rows,title="Evolución del recuento por grupo")
            with self.subTest(empty_groups=empty_groups):
                page=self.render(data)
                self.audit(page)
                self.assertEqual(page.locator(".pooled-mean").count(),int(empty_groups==0))
                self.assertEqual(page.evaluate("renderAt(8).value"),None if empty_groups==8 else 33.33)

    def test_sparse_widescreen_pools_use_readable_type_and_describe_the_weighted_result(self):
        data = dict(encoding="pooled-rate", unit="%", title="Inspección", locale="es-ES", records=[
            dict(id="a", label="Turno 1", numerator=8, denominator=10, value=80),
            dict(id="b", label="Turno 2", numerator=4, denominator=20, value=20)])
        page = self.render(data, 1280, 720)
        self.audit(page)
        page.evaluate("renderAt(8)")
        result = page.locator(".pooled-result .expression")
        self.assertGreaterEqual(float(result.get_attribute("font-size")), 30)
        self.assertGreater(result.bounding_box()["y"], 720 * .65)
        self.assertIn("12 sobre 30", page.locator("#asset-desc").text_content())
        self.assertIn("40 %", page.locator("#asset-desc").text_content())

    def test_pool_and_group_rates_round_exact_fractions_once_with_ties_to_even(self):
        for part,base,expected in ((1,32,3.12),(3,32,9.38),(1,20000,0),(3,20000,.02)):
            with self.subTest(part=part,base=base):
                rows=[dict(id=k,label=k,numerator=part,denominator=base,value=expected) for k in ("a","b")]
                page=self.render(dict(encoding="pooled-rate",unit="%",records=rows))
                self.audit(page)
                self.assertEqual(page.evaluate("renderAt(8).value"),expected)
                rate=f"{expected} %"
                for selector in (".pooled-mean .expression",".pooled-result .expression"):
                    self.assertTrue(page.locator(selector).text_content().endswith("≈ "+rate))

    def test_reading_pose_checks_displayed_identity_signs_and_dates(self):
        audit=(producer.SKILL/"scripts/video_chart_audit.js").read_text(encoding="utf-8")
        page=self.render(comparison([2,-3]))
        page.locator(".source-label").first.evaluate("el=>el.textContent='Other'")
        page.locator(".source-value").first.evaluate("el=>el.textContent='2'")
        layout=page.evaluate(audit)
        self.assertFalse(layout["sourceLabels"])
        self.assertFalse(layout["visibleNumbers"])
        page=self.render({**timeline([3,None,8,5,4]),"revealObservations":True})
        page.evaluate("renderAt(1)")
        self.assertTrue(page.evaluate(audit)["visibleNumbers"])
        page.locator(".last-date").evaluate("el=>el.textContent='1 ene 2020'")
        page.locator(".last-value").evaluate("el=>el.textContent='0'")
        layout=page.evaluate(audit)
        self.assertFalse(layout["sourceLabels"])
        self.assertFalse(layout["visibleNumbers"])

    def test_auto_resolution_stays_fixed_across_seeks(self):
        for values, expected in (([1,2,3,4,5],"colorset1"),([1,9,8,7,5],"colorset2")):
            page = self.render(dict(timeline(values), threshold={"label":"Meta","value":6}))
            self.audit(page)
            self.assertEqual(page.evaluate("() => [8,0,2].map(t=>renderAt(t).palette)"), [expected]*3)
            if expected=="colorset2":
                selected = page.evaluate("() => window.VIDEO_SELECTION")
                strokes = page.evaluate("""() => ['.trend','.threshold-line','[data-motion-track=date-progress]']
                    .map(s=>document.querySelector(s).getAttribute('stroke'))""")
                self.assertEqual(strokes,selected["colors"])

    def test_threshold_shares_the_scale_and_stays_visible_across_seeks(self):
        audit=(producer.SKILL/"scripts/video_chart_audit.js").read_text(encoding="utf-8")
        example=json.loads((producer.SKILL/"assets/examples/video-threshold.json").read_text(encoding="utf-8"))
        for colorset,stroke in (("colorset1","#1c1c1c"),("colorset2","#007298")):
            for width,height in ((390,844),(1280,720),(1080,1920)):
                with self.subTest(colorset=colorset,width=width):
                    page=self.render(dict(example,colorset=colorset),width,height)
                    layout,_=self.audit(page)
                    self.assertTrue(layout["paletteMatchesScene"] and layout["thresholdMatchesScale"])
                    self.assertEqual(page.locator(".threshold-line").get_attribute("stroke"),stroke)
                    rail = page.locator("[data-motion-track=date-progress]")
                    self.assertEqual(page.locator(".rail-backing").count(), int(colorset=="colorset1"))
                    if colorset=="colorset1":
                        self.assertEqual(rail.get_attribute("stroke"),"#e7e7e7")
                        self.assertEqual(rail.get_attribute("x2"),page.locator(".rail-backing").get_attribute("x2"))
                    self.assertEqual(page.locator(".trend").get_attribute("stroke"),"#9e1b32")
                    if width==1080:
                        self.assertGreater(layout["minFontPx"],30)
                        self.assertGreater(page.evaluate("renderAt(6).focusPoint[0]"),900)
                    pose=page.locator(".threshold-line").evaluate("el=>el.outerHTML")
                    for at in (1.5,5,0):
                        self.assertEqual(page.evaluate("t=>renderAt(t).palette",at),colorset)
                        self.assertEqual(page.locator(".threshold-line").evaluate("el=>el.outerHTML"),pose)
                    page.locator(".threshold-line").evaluate("el=>el.setAttribute('y2',0)")
                    self.assertFalse(page.evaluate(audit)["thresholdMatchesScale"])
                    page.locator(".trend").evaluate("el=>el.setAttribute('stroke','#123456')")
                    self.assertFalse(page.evaluate(audit)["solidPaint"])

    def test_reference_beyond_observed_extent_and_selected_colorset_bars(self):
        for level in (-12,25):
            spec=dict(timeline([1,None,4,2,3]),threshold={"label":"Objetivo de la jornada","value":level})
            page=self.render(spec)
            self.assertTrue(self.audit(page)[0]["thresholdMatchesScale"])
            line=page.locator(".threshold-line").bounding_box()
            dots=page.locator(".observation").evaluate_all("els=>els.map(e=>e.getBoundingClientRect().y)")
            self.assertTrue(line["y"]>max(dots) if level<0 else line["y"]<min(dots))
        page=self.render(dict(comparison([1,-2,0]),colorset="colorset2"),1080,1920)
        self.audit(page)
        self.assertEqual(page.locator(".value-mark").first.get_attribute("stroke"),"#007298")

    def test_short_numeric_timeline_keeps_room_for_ticks_and_gaps(self):
        spec=dict(kind="time-series",title="Pedidos en espera",unit="pedidos",timeUnit="min",
                  locale="es-ES",duration=7,revealObservations=True,
                  observations=[dict(t=t,value=v) for t,v in [(0,0),(10,8),(15,12),(20,None),(30,6),(45,2),(60,0)]])
        for width,height in ((640,360),(320,320),(1280,720),(360,640)):
            with self.subTest(width=width,height=height):
                page=self.render(spec,width,height)
                layout,_=self.audit(page)
                self.assertFalse(layout["overlaps"] or layout["outside"])
                self.assertEqual(page.locator(".trend").get_attribute("d").count("M"),2)
                if width>=640:
                    self.assertGreater(page.locator(".trend").bounding_box()["height"],height*.4)

    def test_irregular_utc_spacing_gaps_and_solid_holds(self):
        spec=timeline([-3,1,None,2,1])
        page=self.render(spec)
        layout,motion=self.audit(page)
        self.assertEqual(motion["peak"],3)
        self.assertEqual(motion["perSecond"][-1]["phase"],"reading")
        self.assertEqual(page.locator(".trend").get_attribute("d").count("M"),2)
        marks=page.locator(".observation").evaluate_all("nodes=>nodes.map(n=>+n.getAttribute('cx'))")
        self.assertAlmostEqual((marks[2]-marks[0])/(marks[1]-marks[0]),7,places=6)
        self.assertEqual(layout["values"],[-3,1,None,2,1])
        for t in (3,6):
            state=page.evaluate("t=>renderAt(t)",t)
            self.assertFalse(any(a["active"] for a in state["tracks"]))

    def test_missing_ends_and_long_threshold_on_an_irregular_cross_year_calendar(self):
        observations=[dict(date=t,value=v) for t,v in [
            ("2022-11-01",None),("2024-02-29",0),("2024-10-12",-550000000),
            ("2026-08-10",125000000),("2027-01-12",None)]]
        spec=dict(kind="time-series",observations=observations,unit="Variación de presupuesto entre regiones en CLP",
                  locale="es-ES",threshold=dict(label="Valor recomendado de referencia",value=-845678349))
        for size in ((320,568),(390,844),(1080,1920)):
            with self.subTest(size=size):
                page=self.render(spec,*size)
                layout,_=self.audit(page)
                self.assertTrue(layout["thresholdMatchesScale"])
                self.assertEqual(page.locator(".missing").count(),2)
                self.assertEqual(page.locator(".last-value").text_content(),"Sin dato")
                self.assertEqual(page.evaluate("snapshot().lastObservedDate"),"2026-08-10")
                self.assertEqual(page.locator(".chart-title").count(),0)

    def test_numeric_time_units_wrap_without_moving_axes_or_leaving_stale_text(self):
        times=[(-2700000.1256,None),(-600000,-20000000),(23000,0),(35000,2504000),(350001.123,None)]
        spec=dict(kind="time-series",unit="Temperatura en grados centígrados",locale="es-ES",
                  timeUnit="Minutos desde apertura del centro comunal",revealObservations=True,
                  observations=[dict(t=t,value=v) for t,v in times],
                  threshold=dict(label="Tiempo máximo de respuesta",value=41.42))
        page=self.render(spec,320,568)
        audit=(producer.SKILL/"scripts/video_chart_audit.js").read_text(encoding="utf-8")
        self.audit(page)
        geometry=page.locator(".threshold-line").evaluate("e=>e.outerHTML")
        for at in (8,0,3,5,1,8):
            page.evaluate("t=>renderAt(t)",at)
            layout=page.evaluate(audit)
            self.assertTrue(layout["numericTimeSpacing"] and layout["timeUnitVisible"])
            self.assertFalse(layout["outside"] or layout["overlaps"])
            self.assertEqual(page.locator(".threshold-line").evaluate("e=>e.outerHTML"),geometry)

    def test_single_value_and_missing_endpoints(self):
        page=self.render(timeline([None,0,None,None,None]))
        layout,motion=self.audit(page)
        self.assertEqual(motion["peak"],2)
        self.assertEqual(layout["values"],[None,0,None,None,None])
        self.assertEqual(page.evaluate("snapshot().value"),None)

    def test_progressive_dates_keep_the_peak_and_missing_mark_on_their_own_dates(self):
        data=timeline([3, None, 8, 5, 4])
        data["revealObservations"]=True
        page=self.render(data)
        first_date="2024-02-01"
        visible=lambda: page.locator("#timeline [data-date]:visible").evaluate_all(
            "nodes=>nodes.map(n=>n.dataset.date).sort()")
        self.assertEqual(page.evaluate("renderAt(0).value"),3)
        self.assertEqual(visible(),[first_date])
        self.assertEqual(page.evaluate("renderAt(1).value"),None)
        self.assertEqual(visible(),[first_date,"2024-02-02"])
        self.assertEqual(page.locator(".last-value").text_content(),"Sin dato")
        self.assertEqual(page.evaluate("renderAt(8).value"),4)
        self.assertEqual(visible(),[row["date"] for row in data["observations"]])
        self.assertEqual(page.evaluate("renderAt(0).value"),3)
        self.assertEqual(visible(),[first_date])

    def test_observed_value_and_date_keep_six_pixels_between_their_actual_boxes(self):
        for width,height in ((390,844),(1280,720)):
            page=self.render(timeline([-2.5,-1.2,None,4.8,3.4]),width,height)
            measure="""()=>document.querySelector('.last-date').getBoundingClientRect().top-
                        document.querySelector('.last-value').getBoundingClientRect().bottom"""
            if (producer.SKILL.parent/"line-world-video/assets/fonts/space-grotesk.ttf").is_file():
                self.assertTrue(page.evaluate("""()=>Array.from(document.fonts).some(f=>f.family==='ChartSpace' && f.status==='loaded')"""))
                self.assertIn("SIL OPEN FONT LICENSE",page.locator("#chart-font-license").text_content())
            self.assertGreaterEqual(page.evaluate(measure),5.95)
            page.add_style_tag(content="#stage text{font-family:monospace!important}")
            page.set_viewport_size({"width":width+1,"height":height})
            page.evaluate("new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)))")
            self.assertGreaterEqual(page.evaluate(measure),5.95)

    def test_does_not_coerce_bad_input(self):
        cases=[comparison([2,True]),comparison([2,float("nan")]),timeline([None]*5),
               {**timeline([1]*5),"encoding":"pooled-rate"},
               {**timeline([1]*5),"revealObservations":"true"}]
        same=timeline([1]*5);same["observations"][1]["date"]="2024-02-01";cases.append(same)
        absent=timeline([1]*5);del absent["observations"][0]["value"];cases.append(absent)
        for spec in cases:
            with self.subTest(spec=json.dumps(spec)):
                with self.assertRaises(ValueError):
                    producer.check_data(spec)


if __name__=="__main__":
    unittest.main()
