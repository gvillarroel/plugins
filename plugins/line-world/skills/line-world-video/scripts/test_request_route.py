"""Offline request-routing regressions. No producer is executed."""
import json
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

from request_route import route


ROOT = Path(__file__).resolve().parents[1]


def workflows(result):
    return [step["workflow"] for step in result["steps"]]


def argument(argv, flag):
    return argv[argv.index(flag) + 1]


class RequestRouteTests(unittest.TestCase):
    def test_multiple_copies_keep_a_single_manifest_and_all_requested_sizes(self):
        for prompt, formats in [
            ("Exporta film.json en 16:9, 9:16 y 1:1", ["16:9","9:16","1:1"]),
            ("Montaje con portada.png y después paseo.mp4, en 1:1 y 4:5", ["1:1","4:5"]),
            ("Mar animado en versiones horizontal y vertical", ["16:9","9:16"]),
            ("Muestra el procesador en 3D seguido de D3 con datos.csv. Horizontal y vertical", ["16:9","9:16"]),
            ("Export travel.mp4 in square and landscape", ["1:1","16:9"]),
        ]:
            with self.subTest(prompt=prompt):
                result = route(prompt)
                self.assertEqual((result["workflow"],result["status"]),("film","ready"))
                self.assertEqual(result["options"]["formats"],formats)
                self.assertFalse({"width","height"} & result["options"].keys())
                for step in result["steps"]:
                    argv = step["argv"]
                    offset = argv.index("--formats")+1
                    self.assertEqual(argv[offset:offset+len(formats)],formats)

    def test_source_and_target_are_not_two_delivery_formats(self):
        for prompt in ("Convierte toma.mp4 de 16:9 a 9:16", "Mar animado sin versiones 4:5 o 1:1",
                       "Transform clip.mp4 from landscape to square"):
            self.assertNotIn("formats",route(prompt)["options"])
        self.assertIn("check-aspect",route("Mar en 4K horizontal y vertical")["warnings"])
        model = route("Procesador 3D y después D3 con x.csv en 1:1 y 4:5")
        self.assertNotEqual(model["status"],"ready")

    def test_silent_sparse_ocean(self):
        result = route("Fondo animado de un mar en one pixel style con pocos puntos en el rojo de colorset 1. "
                       "Solo en la intro, 9:16 a 30 fps, 6,5 segundos. Sin sol ni aves, con faro.")
        self.assertEqual((result["status"], result["scope"], result["workflow"]), ("ready", "intro", "one-bit-sea"))
        argv = result["steps"][0]["argv"]
        for flag, value in (("--size", "1080x1920"), ("--cell", "3"), ("--seconds", "6.5"), ("--fps", "30"),
                            ("--ink", "#9e1b32"), ("--sun", "none"), ("--density", "sparse")):
            self.assertEqual(argument(argv, flag), value)
        self.assertIn("--lighthouse", argv)
        self.assertIn("--no-birds", argv)
        self.assertNotIn("title", result["options"])

    def test_animated_alpha_and_opaque_formats(self):
        for size, cell in (("720p", "2"), ("1920×1080", "3"), ("4K", "6")):
            result = route(f"Looping one-bit sea in {size}, transparent MOV, no lighthouse")
            argv = result["steps"][0]["argv"]
            self.assertEqual(argument(argv, "--cell"), cell)
            self.assertEqual(argument(argv, "--output"), "{sea.mov}")
            self.assertNotIn("--lighthouse", argv)
            self.assertNotIn("--ink", argv)  # Preserve automatic contrast.
        result = route("Obra Gran Dim, mar animado sin faro ni aves")
        self.assertEqual(argument(result["steps"][0]["argv"], "--output"), "{sea.mp4}")

    def test_static_art_scope_and_source(self):
        for request, scope, scene in (
            ("Mar a una tinta como fondo del deck, sin animación", "deck", "sea"),
            ("Static one-ink sea in the opening of my video", "intro", "sea"),
            ("Solo La Gioconda en la intro en estilo Obra Dinn", "intro", "gioconda"),
            ("Solo este objeto a una tinta en el deck. Usa logo.svg", "element", None),
        ):
            with self.subTest(request=request):
                result = route(request)
                self.assertEqual((result["status"], result["workflow"]), ("ready", "one-bit-layer"))
                argv = result["steps"][0]["argv"]
                self.assertEqual(argument(argv, "--scope"), scope)
                if scene:
                    self.assertEqual(argument(argv, "--scene"), scene)
                else:
                    self.assertEqual(argument(argv, "--source"), "{image}")
        self.assertEqual(route("Un objeto estilo one pixel")["missing"], ["image"])
        self.assertNotIn("one-bit-layer", workflows(route("Fondo de mar fotográfico realista")))

    def test_chart_and_three_are_distinct(self):
        chart = route('D3 con datos.csv, título “Ventas”, vertical a 25fps en inglés, 7 s. Sin narración ni subtítulos.')
        self.assertEqual(chart["producer"], "line-world-d3")
        self.assertEqual(chart["options"], dict(title="Ventas", locale="en-US", width=1080,
                                               height=1920, fps=25, totalDuration=7, colorset="auto"))
        self.assertEqual(workflows(chart), ["chart-build", "chart-export"])
        self.assertEqual(argument(chart["steps"][1]["argv"], "--fps"), "25")
        spatial = route("No D3, usa Three.js para mostrar un despiece de un procesador en 3D transparente")
        self.assertEqual(spatial["producer"], "line-world-threejs")
        self.assertEqual(spatial["options"]["colorset"], "auto")
        argv = spatial["steps"][0]["argv"]
        self.assertEqual(argument(argv, "--scene"), "processor")
        self.assertEqual(argument(argv, "--render"), "mov")
        self.assertEqual(route("Three.js conveyor, colorset 2")["options"]["colorset"], "colorset2")
        self.assertEqual(route("Three.js conveyor, no colorset 2")["options"]["colorset"], "colorset1")
        self.assertEqual(route("D3 de 2 a 4, colorset1 salvo que haga falta colorset2")["options"]["colorset"], "auto")

    def test_threejs_square_and_portrait(self):
        for format_hint, width, height, flag in (("1:1", 1080, 1080, "--square"), ("9:16", 1080, 1920, "--portrait")):
            result = route(f"Three.js conveyor, {format_hint} at 30fps")
            self.assertEqual(result["status"], "ready")
            self.assertEqual(result["options"], dict(width=width, height=height, fps=30, colorset="auto"))
            self.assertIn(flag, result["steps"][0]["argv"])

    def test_threejs_intro_defaults_can_be_overridden_without_a_file(self):
        result = route("Solo en la intro, procesador Three.js 1:1 30 fps 4 s sin rótulos")
        self.assertEqual(result["scope"], "intro")
        argv = result["steps"][0]["argv"]
        self.assertEqual(argument(argv, "--scene"), "processor")
        self.assertEqual(argument(argv, "--duration"), "4")
        self.assertIn("--no-labels", argv)
        self.assertIn("--square", argv)
        self.assertNotIn("--data", argv)

    def test_rejected_and_ambiguous_producers(self):
        self.assertEqual(route("D3 o Three.js para el siguiente plano")["missing"], ["technique"])
        self.assertNotIn("chart-build", workflows(route("Una gráfica sin D3")))
        self.assertEqual(route("3D animation of a coffee machine")["status"], "review")
        result = route("D3 con valores de 50 a 83 sin 3D, ni título ni voz")
        self.assertEqual(workflows(result), ["chart-build", "chart-export"])
        self.assertNotIn("title", result["options"])

    def test_mixed_request_preserves_intro_scope(self):
        result = route("Solo en la intro, La Gioconda en una tinta. Luego, gráfico en D3 desde datos.csv "
                       "con narración de voz.wav y subtítulos quemados desde voz.srt.")
        self.assertEqual(result["status"], "ready")
        self.assertEqual(workflows(result), ["one-bit-layer", "chart-build", "chart-export",
                                             "narrated", "narrated", "open-captions"])
        self.assertEqual([step["scope"] for step in result["steps"]], ["intro"] + ["film"] * 5)
        self.assertIn("--preflight", result["steps"][3]["argv"])

    def test_diagram_uses_actual_links_or_records(self):
        result = route("Diagrama de flujo A -> B -> C, 8 segundos, 24 fps, sin título")
        self.assertEqual(result["workflow"], "from-brief")
        self.assertEqual(result["options"], dict(totalDuration=8, fps=24))
        self.assertEqual(route("Diagrama de flujo")["missing"], ["links"])
        self.assertEqual(route("Infografía con gastos.csv")["missing"], [])
        self.assertEqual(route("Compara tasas")["missing"], ["data"])

    def test_overlay_is_not_a_full_frame_chart(self):
        result = route("Superpón una gráfica de cifras.csv sobre video.mp4 en el segundo 3. Respeta los subtítulos.")
        self.assertEqual(workflows(result), ["insert", "compose-insert"])
        self.assertEqual(result["status"], "ready")
        self.assertIn("--match-video", result["steps"][0]["argv"])
        self.assertIn("--caption-safe", result["steps"][0]["argv"])
        result = route("Add a lower third 'Name' over footage at 3 seconds, leave space for subtitles")
        self.assertEqual(result["missing"], ["video"])
        self.assertNotIn("totalDuration", result["options"])
        self.assertEqual(result["question"], "Which video is the source?")
        asset = route("Rótulo transparente 'Ventas' en vertical para insertar, sin subtítulos")
        self.assertEqual(workflows(asset), ["insert"])
        self.assertIn("--portrait", asset["steps"][0]["argv"])
        self.assertNotIn("--match-video", asset["steps"][0]["argv"])

    def test_reel_with_captions_and_short_hold(self):
        result = route('Rótulo "Temperatura" sobre clip.mp4 para Reel a los 4s durante 1 segundo. Conserva subtítulos.')
        self.assertEqual(result["status"], "ready")
        self.assertEqual(workflows(result), ["insert", "compose-insert"])
        argv = result["steps"][0]["argv"]
        for flag in ("--reel-safe", "--caption-safe", "--match-video"):
            self.assertIn(flag, argv)
        self.assertNotIn("--portrait", argv)
        self.assertEqual(argument(argv, "--duration"), "1")

    def test_prepared_png_needs_exclusive_end(self):
        result = route("Overlay logo.png over film.mp4 at 3s")
        self.assertEqual(result["missing"], ["end"])
        result = route("Overlay logo.png over film.mp4 at 3s until 7s")
        self.assertEqual(result["status"], "ready")
        self.assertNotIn("totalDuration", result["options"])
        self.assertEqual(workflows(result), ["compose-insert"])
        self.assertIn("--until", result["steps"][0]["argv"])

    def test_photo_over_footage_is_an_insert(self):
        for image in ("foto.png", "foto.jpeg", "foto.webp"):
            with self.subTest(image=image):
                result = route(f"Pon {image} sobre paseo.mp4 desde el inicio hasta el segundo 4")
                self.assertNotIn("still", result["options"])
                self.assertEqual(result["missing"], [])
                expected = [] if image.endswith(".png") else ["prepare-png"]
                self.assertEqual(workflows(result), expected + ["compose-insert"])
                argv = result["steps"][-1]["argv"]
                self.assertEqual(argument(argv, "--insert"), "{insert.png}")
                self.assertIn("--until", argv)

    def test_voice_only_respects_excluded_captions(self):
        result = route("Narra el diagrama A -> B con voz.wav sin subtítulos")
        self.assertEqual(result["workflow"], "narrated-brief")
        self.assertNotIn("narrated", workflows(result))
        result = route("Narra la toma clip.mp4 con voz.wav sin subtítulos")
        self.assertEqual(result["status"], "review")
        self.assertNotIn("narrated", workflows(result))

    def test_d3_overlay_requires_a_transparent_asset(self):
        result = route("D3 con datos.csv sobre clip.mp4 en el segundo 4")
        self.assertEqual(result["status"], "review")
        self.assertIn("chart-needs-alpha", result["warnings"])
        self.assertIn("prepare-alpha", workflows(result))
        self.assertNotIn("{chart.mp4}", result["steps"][-1]["argv"])

    def test_partial_edit_and_review_avoid_new_projects(self):
        result = route("Corrige solo la tercera escena en film.json")
        self.assertEqual(result["status"], "ready")
        self.assertIn("--plan", result["steps"][0]["argv"])
        self.assertIn("--preview", result["steps"][1]["argv"])
        self.assertNotIn("init", result["steps"][-1]["argv"])
        self.assertEqual(route("Cambia solo la intro")["missing"], ["project"])
        self.assertEqual(route("Actualiza la gráfica D3 del proyecto actual")["workflow"], "chart-update")
        self.assertEqual(route("Please review the edit of export.mp4")["workflow"], "frame-notes")

    def test_d3_recolor_keeps_existing_data(self):
        result = route("Cambia solo el color del gráfico D3 al rojo de colorset1")
        self.assertEqual(workflows(result), ["chart-update", "chart-export"])
        self.assertEqual(result["missing"], ["project"])
        self.assertEqual(result["options"]["colorset"], "colorset1")

    def test_existing_editor_uses_read_only_inspection_and_patch_preview(self):
        result = route("Corrige solo el subtítulo de la escena 3 en story.json")
        self.assertEqual(result["status"], "ready")
        self.assertEqual(workflows(result), ["edit-inspect", "edit-plan"])
        self.assertNotIn("apply", str(result["steps"]))

    def test_sources_are_kept_separate(self):
        result = route("Resume https://example.org/123.pdf?x=4")
        self.assertEqual(result["workflow"], "paper-prepare")
        result = route("Explica paper.pdf y recorre la web https://example.org/")
        self.assertIn("paper-prepare", workflows(result))
        self.assertIn("website-build", workflows(result))

    def test_protected_captions_are_not_regenerated(self):
        result = route("Añade una gráfica de tasas.csv al video clip.mp4 en el segundo 4 sin tapar subtítulos")
        self.assertIn("--caption-safe", result["steps"][0]["argv"])
        self.assertEqual(workflows(result), ["insert", "compose-insert"])

    def test_inputs_and_questions(self):
        for text, expected in (("Narra el vídeo", "voice"), ("Subtitula corte.mp4", "captions"),
                               ("Recorre nuestro sitio web", "site"), ("Explica este paper", "pdf"),
                               ("Superpón una gráfica", "video"), ("Make a chart", "data"),
                               ("Un vídeo, por favor", "subject")):
            with self.subTest(text=text):
                result = route(text)
                self.assertEqual(result["status"], "needs-input")
                self.assertEqual(result["missing"][0], expected)
                self.assertEqual(result["question"].count("?"), 1)
        self.assertEqual(route("Burn subtitles from intro.srt on video.mp4")["status"], "ready")
        self.assertEqual(route("Recorre https://example.org/")["workflow"], "website-build")
        self.assertEqual(route("Explica el PDF de articulo.pdf")["workflow"], "paper-prepare")

    def test_clip_can_reframe_without_dubbing_or_adding_a_title(self):
        result = route("Convierte entrevista.mp4 a 9:16 manteniendo la voz original y el encuadre completo. Sin títulos.")
        self.assertEqual(result["status"], "ready")
        self.assertEqual(workflows(result), ["clip", "clip"])
        self.assertEqual(result["options"], dict(width=1080, height=1920, audio="keep", fit="contain"))
        self.assertIn("from-brief", result["steps"][0]["argv"])
        self.assertIn("--plan", result["steps"][0]["argv"])
        self.assertNotIn("entrevista.mp4", json.dumps(result))

    def test_clip_times_and_sound(self):
        for prompt, start, length, fit, mode in (
            ("Corta del 00:03 al 00:09 en demo.mp4, sin tocar la voz.", 3, 6, "contain", "keep"),
            ("Recorta inicio.webm del segundo 6 al 10, cubre todo el cuadro sin bandas.", 6, 4, "cover", "keep"),
            ("De corte.mov toma 4,5 segundos a partir del segundo 2 y conserva su sonido.", 2, 4.5, "contain", "keep"),
            ("Quita el audio de toma.mkv entre 00:04 y 00:11.", 4, 7, "contain", "mute"),
        ):
            with self.subTest(prompt=prompt):
                result = route(prompt)
                self.assertEqual(result["options"], dict(start=start, totalDuration=length, fit=fit, audio=mode))
        self.assertIn("check-clip-range", route("Corta del segundo 18 al 7 en charla.mp4")["warnings"])
        muted = route("Haz un video mudo de demo.mp4, cuadrado y a 30 fotogramas por segundo.")
        self.assertEqual(muted["options"], dict(audio="mute", fit="contain", fps=30, width=1080, height=1080))

    def test_single_photo_becomes_a_timed_shot_only_for_video(self):
        still = route('Genera un vídeo de 4 s con "mi portada.webp" a una tinta en 1:1.')
        self.assertEqual(workflows(still), ["still", "still"])
        self.assertEqual(still["status"], "ready")
        self.assertIn("from-brief", still["steps"][0]["argv"])
        self.assertIn("--plan", still["steps"][0]["argv"])
        self.assertEqual(still["options"]["totalDuration"], 4)
        self.assertEqual(still["options"]["still"], dict(source="{image}", style="one-bit", fit="contain"))
        original = route("Create a 4-second video with photo.jpg and fill the screen.")
        self.assertEqual(original["options"]["still"], dict(source="{image}", style="original", fit="cover"))
        self.assertEqual(route("Solo una imagen de playa.webp en one pixel para el deck.")["workflow"], "one-bit-layer")
        self.assertNotIn("still", route("A static image of photo.jpeg, no video.")["options"])

    def test_photo_sequence_duration_is_per_image(self):
        for request, missing in (
            ("Quiero un video con mis tres fotos JPG, 4 segundos cada una, 9:16", ["photos"]),
            ("Make a 9:16 slideshow with 3 JPG photos, 4 seconds each.", ["photos"]),
            ("Haz un montaje de mis fotos adjuntas, a 4 s por imagen, 9:16.", []),
            ("Vídeo con foto.png, otra.webp y final.jpeg, 9:16. Usa 4 s por foto.", []),
        ):
            with self.subTest(request=request):
                result = route(request)
                self.assertEqual(result["workflow"], "film")
                self.assertEqual(result["missing"], missing)
                self.assertEqual(result["options"]["perStillDuration"], 4)
                self.assertNotIn("totalDuration", result["options"])
                self.assertEqual((result["options"]["width"], result["options"]["height"]), (1080, 1920))
        total = route("Un vídeo de 12 s con inicio.png y fin.jpeg")
        self.assertEqual(total["options"]["totalDuration"], 12)
        self.assertNotIn("perStillDuration", total["options"])

    def test_photo_can_share_a_film_with_footage_a_chart_or_an_ocean(self):
        result = route("Arma un video cuadrado con portada.png luego mi grabación paseo.mp4, con audio original")
        self.assertEqual(workflows(result), ["film"] * 3)
        self.assertEqual(result["options"]["still"], dict(source="{image}", style="original", fit="contain"))
        self.assertEqual(result["options"]["audio"], "keep")
        self.assertEqual((result["options"]["width"], result["options"]["height"]), (1080, 1080))
        chart = route("Primero portada.webp y después una gráfica D3 de ventas.csv")
        self.assertEqual(chart["workflow"], "film")
        self.assertIn("still", chart["options"])
        sea = route("Usa intro.png y después un mar animado con gaviotas")
        self.assertEqual(sea["workflow"], "film")
        self.assertEqual(sea["options"]["ocean"], dict(density="sparse", birds=True))
        self.assertIn("still", sea["options"])

    def test_local_illustration_can_be_a_shot(self):
        film = route("Haz una intro con la Gioconda en one pixel, luego muestra la cinta transportadora en 3D")
        self.assertEqual(workflows(film), ["film"] * 3)
        self.assertEqual(film["options"]["still"], {"scene": "gioconda"})
        self.assertEqual(film["options"]["three"], {"scene": "conveyor"})
        sea = route("Un video con fondo de mar estático en Obra Dinn, 4 segundos.")
        self.assertEqual(sea["workflow"], "still")
        self.assertEqual(sea["options"]["still"], {"scene": "sea"})
        photo = route("Un video de 6 s con la foto del mar adjunta, en una tinta.")
        self.assertEqual(photo["missing"], [])
        self.assertEqual(photo["options"]["still"]["source"], "{image}")

    def test_mixed_film_is_planned_once_in_the_existing_compositor(self):
        for prompt in (
            "Enlaza inicio.mp4 y cierre.mov sin perder el sonido de los clips.",
            "Empieza con puerto.mp4 y después añade un gráfico de ventas.csv, sin título.",
            "Primero la gráfica D3 de tasas.csv y después el vídeo adjunto, conserva su audio.",
            "Intercala un diagrama Compra → Pago entre intro.mov y salida.mp4.",
        ):
            with self.subTest(prompt=prompt):
                result = route(prompt)
                self.assertEqual(result["status"], "ready")
                self.assertEqual(workflows(result), ["film", "film", "film"])
                self.assertIn("--plan", result["steps"][0]["argv"])
                self.assertIn("--preview", result["steps"][1]["argv"])
                self.assertEqual(result["options"]["audio"], "keep")
        self.assertEqual(route("Una gráfica de ventas.csv y corte.mov")["missing"], ["placement"])
        self.assertEqual(route("El vídeo original y luego la gráfica de datos.csv")["missing"], ["video"])

    def test_native_ocean_is_an_independent_shot_in_a_film(self):
        result = route("Primero un mar animado rojo con faro, sin aves ni sol. Después, gráfica D3 de tasas.csv.")
        self.assertEqual(result["workflow"], "film")
        self.assertEqual(result["options"]["ocean"], dict(density="sparse", ink="#9e1b32",
                                                           lighthouse=True, birds=False, sun="none"))
        self.assertNotIn("one-bit-sea", workflows(result))
        self.assertNotIn("chart-build", workflows(result))
        self.assertEqual(route("Mar a una tinta solo en la primera diapositiva")["scope"], "intro")

    def test_native_three_intro_and_chart_share_one_clock(self):
        request = ("Procesador 3D en la intro de 4 s. Después, ventas en D3 desde ventas.csv,"
                   " 1:1 a 25 fps en colorset2.")
        result = route(request)
        self.assertEqual(result["status"], "ready")
        self.assertEqual(workflows(result), ["film", "film", "film"])
        self.assertEqual(result["options"], dict(three={"scene": "processor"}, totalDuration=4,
                                                 width=1080, height=1080, fps=25, colorset="colorset2"))
        self.assertEqual(route("Abre con un CPU 3D y luego una gráfica D3.")["missing"], ["data"])

    def test_three_intro_before_ocean_or_clip(self):
        result = route("Intro de CPU Three.js para entrevista.mp4 conservando el sonido.")
        self.assertEqual(result["workflow"], "film")
        self.assertEqual(result["options"]["audio"], "keep")
        self.assertEqual(result["options"]["three"], {"scene": "processor"})
        request = ("Apertura de cinta transportadora 3D con rótulos «Entrada», «Lectura» y «Salida»."
                   " Luego un mar animado con pocos puntos.")
        result = route(request)
        self.assertEqual(result["workflow"], "film")
        self.assertEqual(result["options"]["three"], dict(scene="conveyor", labels=["Entrada", "Lectura", "Salida"]))
        self.assertEqual(result["options"]["ocean"], {"density": "sparse"})
        self.assertNotIn("Entrada", str(result["steps"]))

    def test_three_requires_a_compatible_scene_and_format_to_join_a_film(self):
        for text in ("Primero un robot en 3D y después tasas.csv en D3.",
                     "Despiece de procesador y luego una gráfica D3 con tasas.csv en 4:5.",
                     "Intro Three.js de cinta transportadora y luego clip.mp4 a 12 fps.",
                     "Una cinta transportadora en 3D de 1 segundo, luego entrevista.mp4."):
            with self.subTest(text=text):
                result = route(text)
                self.assertNotIn("film", workflows(result))
                self.assertNotIn("three", result["options"])
                self.assertEqual(result["status"], "review")
        standalone = route("Solo una intro con despiece de procesador en Three.js.")
        self.assertEqual(standalone["producer"], "line-world-threejs")
        self.assertIn("--scene", standalone["steps"][0]["argv"])

    def test_mp4_destination_does_not_become_an_input_clip(self):
        self.assertEqual(route("D3 de ventas.csv. Expórtalo como final.mp4")["workflow"], "chart-build")
        result = route("Convierte entrevista.mp4 y guarda como corte.mp4 sin sonido.")
        self.assertEqual(result["workflow"], "clip")
        self.assertEqual(result["options"]["audio"], "mute")

    def test_quoted_paths_are_separate_from_display_copy(self):
        result = route('Recorta "Mi primer video.mp4" del segundo 1 al 5 y mantén su sonido.')
        self.assertEqual(result["workflow"], "clip")
        self.assertEqual(result["options"]["totalDuration"], 4)
        result = route(r'Corta "C:\Mis Videos\Mi cumpleaños.mov" hasta el segundo 8.')
        self.assertEqual(result["options"]["totalDuration"], 8)
        self.assertNotIn("cumpleaños", str(result))
        result = route('Gráfico de "mis datos.csv" con título "Viaje.mp4". Guarda como "Informe nuevo.mp4".')
        self.assertEqual(result["workflow"], "chart-build")
        self.assertEqual(result["options"]["title"], "Viaje.mp4")
        self.assertEqual(result["missing"], [])

    def test_observations_are_distinct_from_running_time(self):
        result = route("Muestra cómo bajó la espera de 22 a 8 minutos en un video de 6 segundos.")
        self.assertEqual(result["workflow"], "from-brief")
        self.assertEqual(result["options"], {"totalDuration": 6})
        for text in ("Gráfica. Norte 28, Sur 16, Centro 34.", "Gráfico de barras, A=21, B=39.",
                     "Compara 14 kg frente a 21 kg.", "Animación del recorrido Consulta → Validación → Respuesta."):
            self.assertEqual(route(text)["missing"], [], text)
        self.assertEqual(route("Gráfico D3 de 2019 a 2025 sin cifras todavía.")["missing"], ["data"])

    def test_input_language_and_palette_are_independent(self):
        prompt = "Que se lea en inglés aunque el CSV esté en español. Gráfica con lotes.csv y tonos colorset1."
        self.assertEqual(route(prompt)["options"], dict(locale="en-US", sourceLocale="es-ES", colorset="colorset1"))
        prompt = "D3 en castellano, los datos vienen en inglés y están en el CSV adjunto."
        self.assertEqual(route(prompt)["options"], dict(locale="es-ES", sourceLocale="en-US", colorset="auto"))

    def test_keep_audio_does_not_prevent_burning_subtitles(self):
        request = "Quiero conservar el audio de mi vídeo adjunto y quemar subtítulos de voz.srt."
        self.assertEqual(workflows(route(request)), ["open-captions"])
        request = "Del archivo demo.mp4 saca del segundo 8 al 12, quita el audio y quema los subtítulos de demo.srt."
        result = route(request)
        self.assertEqual(workflows(result), ["clip", "clip", "open-captions"])
        self.assertEqual(result["options"], dict(audio="mute", fit="contain", start=8, totalDuration=4))

    def test_original_documentary_sources_are_respected(self):
        self.assertEqual(route("Un documental con fotografías reales y narración.")["workflow"], "source-image")
        result = route("Mini documental sobre el artículo adjunto en PDF sin voz ni encabezados.")
        self.assertEqual(result["workflow"], "paper-prepare")
        self.assertEqual(result["missing"], [])
        self.assertNotIn("narrated", workflows(result))

    def test_invalid_formats_are_not_silently_replaced(self):
        for text in ("Despiece 3D del procesador en 4:5", "D3 con x.csv a 120 fps",
                     "Mar animado a 29.97fps", "Mar animado en 123x77", "Fondo fijo de mar en 9000x4500"):
            with self.subTest(text=text):
                result = route(text)
                self.assertEqual(result["status"], "review")
                self.assertTrue(result["warnings"])

    def test_safe_and_deterministic(self):
        attack = 'D3 con ../PRIVATE.csv y título "3D ocean && echo PRIVATE", --project PRIVATE'
        with patch("builtins.open", side_effect=AssertionError), patch("subprocess.run", side_effect=AssertionError):
            result = route(attack)
            self.assertEqual(result, route(attack))
        self.assertEqual(workflows(result), ["chart-build", "chart-export"])
        self.assertNotIn("PRIVATE", json.dumps(result["steps"]))
        self.assertEqual(result["options"]["title"], "3D ocean && echo PRIVATE")
        self.assertRaises(ValueError, route, "  ")

    def test_argv_refers_to_current_scripts(self):
        for request in ("Three.js conveyor", "Narra un paper", "Explícame la web", "Gráfico D3", "Diagrama",
                        "Mar animado", "La Gioconda", "Add overlay over footage", "Burn subtitles", "Review video"):
            for step in route(request)["steps"]:
                if step["argv"]:
                    python, script, *args = step["argv"]
                    self.assertEqual(python, "python")
                    self.assertTrue((ROOT / script).is_file(), script)
                    self.assertTrue(all(isinstance(a, str) for a in args))

    def test_cli_matches_pure_function(self):
        text = "Diagrama con datos.csv, 25 fps"
        raw = subprocess.check_output([sys.executable, "-B", "scripts/request_route.py", text], cwd=ROOT)
        self.assertEqual(json.loads(raw), route(text))


if __name__ == "__main__":
    unittest.main()
