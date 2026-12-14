"""Offline regression tests. Voices, browsers and encoders are exercised separately."""
import copy
import json
import re
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import architecture as director
from request_route import route


def example(name="requisitos"):
    return director.load(director.EXAMPLES / (name + ".json"))


def voice_clock(recipe, duration=120001):
    cursor = 0
    scenes = []
    for scene in recipe["scenes"]:
        recording = dict(id=scene["id"], start_sample=cursor, sentences=[])
        for sentence in re.split(r"(?<=[.!?])\s+", scene["text"]):
            recording["sentences"].append(dict(text=sentence, absolute_start_sample=cursor+1000,
                                                absolute_end_sample=cursor+duration-1000))
            cursor += duration
        recording["end_sample"] = cursor
        scenes.append(recording)
    return dict(sample_rate=48000, master=dict(samples=cursor), scenes=scenes)


class StoryTest(unittest.TestCase):
    def test_examples_match_the_measured_clock_including_last_fractional_frame(self):
        used = set()
        for name in director.EXAMPLE_IDS:
            with self.subTest(name=name):
                story = example(name)
                original = copy.deepcopy(story)
                director.validate(story)
                recipe = director.narration(story)
                self.assertFalse(director.inspect_script(recipe)["candidates"])
                voice = voice_clock(recipe)
                stage, score = director.direct(story, voice)
                used.update(s["view"] for s in story["scenes"])
                self.assertEqual(original, story)
                self.assertEqual(len(score["beats"]), sum(len(s["steps"]) for s in story["scenes"]))
                self.assertEqual(stage["frames"], -(-voice["master"]["samples"] * score["fps"] // 48000))
                self.assertEqual(score["beats"][0]["start"], 0)
                self.assertEqual(score["beats"][-1]["end"], stage["frames"])
                self.assertTrue(all(b["end"] == c["start"] for b, c in zip(score["beats"], score["beats"][1:])))
                self.assertTrue(all(b["cues"] and 1 <= len(b["moving"]) <= 3 for b in score["beats"]))
                for scene in recipe["scenes"]:
                    for item in scene["effects"]:
                        self.assertTrue((director.ART / item["file"]).is_file())
        self.assertEqual(used, set(director.LAYOUTS))

    def test_same_role_keeps_its_color_and_pins_override_auto(self):
        neutral = director.palette_decision(example())
        self.assertEqual(neutral["selected"], "colorset1")
        story = example("eventos")
        chosen = director.palette_decision(story)
        self.assertEqual(chosen["selected"], "colorset2")
        self.assertEqual(chosen["actors"]["db"], chosen["actors"]["queue"])
        self.assertNotEqual(chosen["actors"]["relay"], chosen["actors"]["mail"])
        self.assertEqual(director.palette_decision(dict(story,palette="colorset1"))["actors"], {})

    def test_integer_threshold_and_disjoint_counts(self):
        s = dict(label="día",total=99,slow=3,errors=2,target=95)
        self.assertEqual(director.counts(s), dict(good=94,minimum=95,met=False))
        self.assertTrue(director.counts(dict(s,total=100))["met"])
        for override in (dict(total=0),dict(total=201),dict(errors=True),dict(slow=-1),dict(errors=97),dict(target=101)):
            self.assertRaises(ValueError, director.counts, {**s,**override})

    def test_fifo_carries_work_never_processes_nonexistent_jobs(self):
        story = example("capacidad")
        batches = director.queues(story["scenes"])
        rows = [item for group in batches.values() for item in group]
        self.assertEqual([r["remaining"] for r in rows], [1,2,3,3,3,1,0])
        self.assertEqual([r["firstJob"] for r in rows], [1,3,5,7,10,13,18])
        self.assertEqual(rows[-1]["minute"], 7)
        self.assertEqual(rows[-1]["processed"],4)
        self.assertEqual(sum(r["processed"] for r in rows),21)
        story["scenes"][2]["nodes"].reverse()
        with self.assertRaisesRegex(ValueError,"same three actors"):
            director.validate(story)

    def test_queue_limits_and_idle_period(self):
        scene = example("capacidad")["scenes"][1]
        scene["steps"] = [{"arrivals":0,"capacity":4}]
        self.assertEqual(director.queues([scene])[scene["id"]][0]["processed"],0)
        scene.update(initial=10)
        scene["steps"][0]["arrivals"]=1
        self.assertRaises(ValueError, director.queues, [scene])

    def test_voice_must_match_even_when_length_matches(self):
        story=example()
        clock=voice_clock(director.narration(story))
        clock["scenes"][1]["sentences"][0]["text"]="Otra frase."
        self.assertRaisesRegex(ValueError,"transcript changed",director.direct,story,clock)

    def test_numeric_boundaries_include_equality_only_when_required(self):
        scene=example("frontera")["scenes"][2]
        for op,wanted in (("<=", [True,True,False]), ("<", [True,False,False]),
                          (">=", [False,True,True]), (">", [False,False,True])):
            scale=dict(scene["scale"],op=op)
            steps=[{"at":n,"expect":v} for n,v in zip([6,7,8],wanted)]
            self.assertEqual(director.threshold_results(scale,steps),wanted)
            steps[1]["expect"]=not wanted[1]
            self.assertRaisesRegex(ValueError,"expected outcome",director.threshold_results,scale,steps)
        for override in ({"limit":9},{"op":"="},{"to":13},{"from":7.0},{"to":True},{"fail":"En plazo"}):
            self.assertRaises(ValueError,director.threshold_results,dict(scene["scale"],**override),scene["steps"])
        story=example("frontera")
        stage,score=director.direct(story,voice_clock(director.narration(story)))
        self.assertEqual([k["accepted"] for k in stage["scenes"][2]["steps"]],[True,True,True,True,True,False])
        self.assertTrue({"contar.lower","contar.upper"}.issubset({b["focus"] for b in score["beats"]}))

    def test_component_request_and_response_focus_follow_the_receiver(self):
        story=example("canales")
        scene=story["scenes"][2]
        self.assertEqual(director.palette_decision(story)["maxRoles"],4)
        for k,target in enumerate([1,1,2,2]):
            self.assertEqual(director.focus_region("boundary",1,{"edge":k}),target)
            self.assertEqual(director.focus_region("boundary",1,{"edge":k,"reverse":True}),0 if k<2 else 1)
        for bad in (dict(edge=4),dict(edge=-1),dict(edge=False),dict(lost=1)):
            modified=copy.deepcopy(story)
            modified["scenes"][2]["steps"][0].update(bad)
            self.assertRaises(ValueError,director.validate,modified)
        del scene["scope"]
        self.assertRaises(ValueError,director.validate,story)

    def test_unknown_or_inconsistent_story_data_does_not_render(self):
        for field in ("palete","render","recording"):
            self.assertRaises(ValueError,director.validate,{**example(),field:"typo"})
        for bad in (["javascript:alert(1)"],["http://example.org/"],"https://example.org/",["https://a b"],
                    ["https://"],["https://a@b/"],["https://[x"], ["https://host:90000"],[None]):
            self.assertRaises(ValueError,director.validate,dict(example(),references=bad))
        for bad in ({"x":"  "},{"x":None},{"":"día"},"bad"):
            self.assertRaises(ValueError,director.validate,dict(example(),pronunciations=bad))
        for name,scene,field,value in (("rendimiento",2,"sample",None), ("requisitos",1,"initial",1),
                                       ("capacidad",2,"continue","false"), ("capacidad",1,"nodes",[{},0,1])):
            story=example(name)
            story["scenes"][scene][field]=value
            self.assertRaises(ValueError,director.validate,story)
        story=example("rendimiento")
        story["scenes"][2]["steps"][-1]["label"]="Cumple"
        self.assertRaisesRegex(ValueError,"No cumple",director.validate,story)

    def test_no_implicit_sentence_split_or_visual_mismatch(self):
        for invalid in ({"action":"result"},{"winner":"left"},{"soundAt":1},{"soundAt":True},{"say":"Una. Dos."},
                        {"say":"Frase sin cerrar"},{"sound":"../voice"},{"left":"a\nb"},{"right":" "},{"colour":"pink"}):
            story=example()
            story["scenes"][1]["steps"][0].update(invalid)
            with self.subTest(invalid=invalid):
                self.assertRaises(ValueError, director.validate, story)
        for update in ({"id":"estreno"}, {"nodes":["ana","ana","leo"]}, {"nodes":["ana","ghost","leo"]},
                       {"view":"other"}, {"steps":[]}):
            story=example()
            story["scenes"][1].update(update)
            self.assertRaises(ValueError, director.validate, story)

    def test_recording_marks_preserve_spoken_text_and_paths(self):
        story=example()
        scene=story["scenes"][1]
        scene.update(recording="mi-voz.wav",marks=[[0,2],[2,4]])
        line=director.narration(director.validate(story))["scenes"][1]
        self.assertEqual(line["marks"][1],dict(text=scene["steps"][1]["say"],start_s=2,end_s=4))
        for pair in ([[0,3],[2,4]],[[0,1]],[[0,2],[3,float("inf")]],[[0,2],[True,9]]):
            scene["marks"]=pair
            self.assertRaises(ValueError,director.validate,story)
        scene.update(recording="../voice.wav",marks=[[0,2],[2,4]])
        self.assertRaises(ValueError,director.validate,story)

    def test_invalid_project_and_arbitrary_example_are_rejected(self):
        with TemporaryDirectory() as temp:
            root=Path(temp)
            (root/"video.mp4").write_bytes(b"keep")
            self.assertRaises(ValueError,director.explain,root,example="requisitos")
            self.assertFalse((root/"story.json").exists())
            self.assertEqual((root/"video.mp4").read_bytes(),b"keep")
        self.assertRaises(ValueError,director.explain,None,example="../requisitos",plan_only=True)
        self.assertRaises(ValueError,director.explain,director.ART,example="requisitos",draft=True)

    def test_cli_draft_prevents_overwriting_local_edits(self):
        with TemporaryDirectory() as temp:
            dest=Path(temp)/"historia"
            cli=[sys.executable,"-B",str(director.HERE/"line_world.py"),"explain","--example","requisitos","--project",str(dest)]
            self.assertEqual(json.loads(subprocess.check_output(cli+["--plan"]))["delivery"],"plan")
            self.assertFalse(dest.exists())
            result=json.loads(subprocess.check_output(cli+["--draft"]))
            self.assertEqual(result["delivery"],"draft")
            story=director.load(dest/"story.json")
            story["title"]="Mi propio caso"
            director.write(dest/"story.json",story)
            self.assertRaises(ValueError,director.explain,dest,example="requisitos",draft=True)
            self.assertEqual(director.explain(dest,plan_only=True)["title"],story["title"])
            self.assertFalse((dest/"audio").exists())

    def test_voice_cache_requires_exact_outputs(self):
        with TemporaryDirectory() as temp:
            root=Path(temp)
            voice=director.narration(example())
            def stub(*args):
                out=root/"audio"
                out.mkdir(exist_ok=True)
                for name in ("master.wav","timeline.json","captions.srt"):
                    (out/name).write_text("{}",encoding="utf8")
            with patch.object(director,"run",side_effect=stub) as work:
                self.assertFalse(director.generate_voice(root,voice)[1])
                self.assertTrue(director.generate_voice(root,voice)[1])
                (root/"audio"/"captions.srt").write_text("edit",encoding="utf8")
                self.assertFalse(director.generate_voice(root,voice)[1])
                voice["scenes"][0]["text"]="Nueva frase."
                self.assertFalse(director.generate_voice(root,voice)[1])
                self.assertEqual(work.call_count,3)

    def test_director_routes_topics_independently_of_names_in_files(self):
        phrases = {"requisitos":"criterios de aceptación", "componentes":"software architecture",
                   "reintentos":"idempotencia", "eventos":"transactional outbox",
                   "rendimiento":"requisito de rendimiento", "capacidad":"cola de impresión",
                   "frontera":"pruebas de frontera", "canales":"mapa de componentes"}
        for key,text in phrases.items():
            with self.subTest(text=text):
                result=route("Explica "+text)
                self.assertEqual(result["workflow"],"technical-explainer")
                self.assertEqual(result["options"]["example"],key)
                self.assertIn("--draft",result["steps"][0]["argv"])
                self.assertIn("adapt-architecture",result["warnings"])
        for text in ("Recorta requisitos.mp4", "Ejemplo de arquitectura de software en D3",
                     "Revisa un vídeo adjunto sobre microservicios", "Sin voz, diagrama de componentes",
                     "Requisitos de software en sistema.pdf", "Explica mi diagrama de componentes con Mermaid",
                     "Usa ejemplo.json para un mapa de componentes", "Animar arquitectura de software en modelo.svg"):
            self.assertNotEqual(route(text)["workflow"],"technical-explainer")
        self.assertIn("recompose-architecture",route("Diagrama de componentes vertical")["warnings"])

    def test_technical_queries_preserve_web_tours_and_secondary_topics(self):
        cases = {"componentes de una aplicación web":"componentes",
                 "Límites de componentes en un sistema web":"canales",
                 "Qué valida un requerimiento no funcional":"rendimiento",
                 "Un video sobre un requisito de latencia":"rendimiento",
                 "La responsabilidad de cada componente de software":"canales"}
        for text, key in cases.items():
            with self.subTest(text=text):
                self.assertEqual(route(text)["options"]["example"],key)
        mixed = route("Soy arquitecto de software, quiero explicar requerimientos y componentes")
        self.assertEqual(mixed["options"]["example"],"requisitos")
        self.assertIn("componentes",mixed["options"]["relatedExamples"])
        for text in ("recorre la aplicación web y sus componentes", "componentes de la aplicación web https://example.org"):
            self.assertEqual(route(text)["workflow"],"website-build")
        self.assertNotEqual(route("sin requerimientos no funcionales, solo un mar a una tinta")["workflow"],"technical-explainer")
        self.assertIn("recompose-architecture",route("diagrama de componentes horizontal y vertical")["warnings"])


if __name__ == "__main__":
    unittest.main()
