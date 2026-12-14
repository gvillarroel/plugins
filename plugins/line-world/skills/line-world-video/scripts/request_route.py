#!/usr/bin/env python3
"""Suggest local video workflows. No IO, rendering, command execution or model calls in route()."""
import argparse
import json
import re
import unicodedata
from ocean_grid import cell_size
from video_examples import example_kind, named_example


VIDEO = "line-world-video"
D3 = "line-world-d3"
THREE = "line-world-threejs"
CHART = "../line-world-d3/scripts/video_chart.py"
SHOT = "../line-world-threejs/scripts/three_shot.py"
PROJECT = ("--project", "{project}")
RATES = (24, 25, 30, 50, 60)
INTRO = "intro|introduccion|opening|apertura|primera diapositiva|first slide|escena inicial|opening scene"
CLIP = r"\bfile(?:mp4|mov|m4v|webm|mkv)\b"
PHOTO = "filepng|filejpg|filejpeg|filewebp"
EXTENSIONS = "pdf|mp4|mov|m4v|webm|mkv|png|jpg|jpeg|webp|svg|srt|wav|mp3|csv|xlsx|json"
NUMBER = r"-?\d+(?:[.,]\d+)?"
PAIR = re.compile(rf"\b{NUMBER}\s*(?:%|kg|ms|litros?|euros?)?\s*(?:a|to|vs\.?|y|and|frente a|→|->)\s*({NUMBER})\b")
VALUE = re.compile(rf"\b[a-z]\w*(?:\s*[:=]\s*|\s+){NUMBER}\s*%?(?=[,.;]|$)")

# A missing item is a prompt to check the conversation and attachments first.
QUESTIONS = {
    "placement": ("¿La gráfica va sobre el vídeo o en otro plano?", "Should the graphic overlay the video or appear in a separate shot?"),
    "subject": ("¿Qué quieres que muestre el plano?", "What should the shot show?"),
    "image": ("¿Qué imagen o elemento debo convertir a una tinta?", "Which image or element should I convert to one ink?"),
    "photos": ("¿Qué fotos JPEG, PNG o WebP debo usar y en qué orden?", "Which JPEG, PNG or WebP photos should I use, and in what order?"),
    "data": ("¿Qué datos y unidades debo representar?", "Which records and units should I plot?"),
    "technique": ("¿Quieres comparar valores en D3 o mostrar el mecanismo en 3D?", "Should I compare values in D3 or show the mechanism in 3D?"),
    "links": ("¿Qué elementos se conectan y en qué orden?", "Which elements connect, and in what order?"),
    "project": ("¿Cuál es el proyecto editable que debo actualizar?", "Which editable project should I update?"),
    "video": ("¿Cuál es el video base?", "Which video is the source?"),
    "insert": ("¿Qué texto o datos debe mostrar el inserto?", "Which text or data should the overlay show?"),
    "start": ("¿En qué segundo o fotograma entra el inserto?", "At which second or frame should the overlay appear?"),
    "end": ("¿Hasta qué segundo o fotograma se ve la imagen?", "At which second or frame does the image leave?"),
    "pdf": ("¿Qué PDF original debo usar?", "Which original PDF should I use?"),
    "site": ("¿Qué URL o captura debo recorrer?", "Which URL or screenshot should I walk through?"),
    "voice": ("¿Qué grabación o guion debo usar para la voz?", "Which recording or script should I use for the voiceover?"),
    "captions": ("¿Hay un SRT sincronizado o debo partir del audio?", "Is there a synced SRT or should I use the audio?"),
    "title": ("¿Qué texto debe llevar el título?", "What should the title say?"),
}


def _phrases(text):
    """Index short phrases, keeping simple negations local to their clause."""
    yes, no = set(), set()
    target, words = yes, []
    for token in re.findall(r"\w+|[.,;!?\n]", text):
        if token in ("no", "sin", "ni", "without", "not", "neither", "nor", "avoid", "evita"):
            target, words = no, []
        elif (token in ("con", "with", "pero", "but", "sino", "then", "luego")
              or token in ".,;!?\n" or words and token in ("usa", "use")):
            target, words = yes, []
        else:
            words = words[-3:] + [token]
            target.update(" ".join(words[i:]) for i in range(len(words)))
    return yes, no


def _output_formats(text):
    # Only a coordinated list signals several deliveries. A source and its
    # target ("de 16:9 a 9:16") must never turn into two exports.
    aliases = {"horizontal":"16:9","landscape":"16:9","vertical":"9:16",
               "cuadrado":"1:1","cuadrada":"1:1","square":"1:1"}
    token = r"(?:16:9|9:16|4:5|1:1|horizontal|vertical|landscape|cuadrad[oa]|square)"
    match = re.search(rf"\b{token}(?:(?:\s*,\s*(?:(?:y|and)\s+)?|\s+(?:y|and)\s+){token})+\b",text)
    if not match or re.search(r"\b(?:no|sin|ni|without|not|from|desde|de)\s*$",text[:match.start()]):
        return []
    values = list(dict.fromkeys(aliases.get(s,s) for s in re.findall(token,match.group())))
    return values if len(values)>1 else []


def _settings(text, has, title, warnings):
    options = {}
    if title and has("title|titulo|titulado|titled"):
        options["title"] = title
    spanish, english = has("espanol|castellano|spanish"), has("ingles|english")
    if spanish and english:
        language = r"\b[^.,;]{0,32}?\b(espanol|castellano|spanish|ingles|english)\b"
        source = re.search(r"\b(?:datos|fuente|source|data|original)" + language, text)
        source = source or re.search(r"\b(?:csv|filecsv)" + language, text)
        if source:
            es_source = source[1] in ("espanol", "castellano", "spanish")
            options.update(sourceLocale="es-ES" if es_source else "en-US", locale="en-US" if es_source else "es-ES")
        else:
            warnings.append("check-locale")
    elif spanish or english:
        options["locale"] = "es-ES" if spanish else "en-US"
    ratios = set(re.findall(r"(?<![\d:])(16:9|9:16|4:5|1:1)(?![\d:])", text))
    portrait = has("vertical|portrait format|reel|reels|shorts|tiktok") or "9:16" in ratios
    formats = _output_formats(text)
    if formats and not has("4k|720p") and not ratios.difference(formats):
        options["formats"] = formats
    elif formats or len(ratios) > 1 or portrait and (has("horizontal|landscape") or "16:9" in ratios):
        warnings.append("check-aspect")
    dimensions = re.search(r"\b(\d{2,5})\s*[x×]\s*(\d{2,5})\b", text)
    if dimensions:
        options["width"], options["height"] = map(int, dimensions.groups())
        if options.pop("formats",None):
            warnings.append("check-aspect")
    elif formats and "formats" in options:
        pass
    elif has("square|cuadrado|cuadrada") or "1:1" in ratios:
        options.update(width=1080, height=1080)
    elif "4:5" in ratios:
        options.update(width=1080, height=1350)
    elif portrait or has("horizontal|landscape|4k|1080p|720p") or "16:9" in ratios:
        size = (3840, 2160) if has("4k") else (1280, 720) if has("720p") else (1920, 1080)
        options["width"], options["height"] = size[::-1] if portrait else size
    observations = {m.start(1) for m in PAIR.finditer(text)}
    for key, units in (("fps", "fps|cuadros por segundo|fotogramas por segundo"), ("totalDuration", "s|segundos?|seconds?|secs?|minutos?|minutes?|min")):
        values = set()
        pattern = rf"(?<![\w.:-])(\d{{1,5}}(?:[.,]\d{{1,4}})?)\s*-?\s*({units})\b"
        for match in re.finditer(pattern, text):
            if key == "totalDuration":
                before = text[max(0, match.start() - 20):match.start()]
                if match.start() in observations or re.search(r"\b(at|after|a los|desde|tras|until|hasta|from|a partir de)\s*$", before):
                    continue
            number, unit = match.groups()
            value = float(number.replace(",", ".")) * (60 if unit.startswith("min") else 1)
            values.add(int(value) if value.is_integer() else value)
        if len(values) == 1 and min(values) > 0:
            options[key] = values.pop()
        elif values:
            warnings.append("check-" + key)
    return options


class _Plan:
    def __init__(self, text):
        self.steps, self.missing, self.warnings = [], [], []
        # Keep filenames, URLs and quoted copy out of intent matching.
        title = re.search(r"""(?:t[ií]tulo|title|titulado|titled)\s*:?\s*["“«']([^"”»'\n]+)""", text, re.I)
        if title:
            text = text[:title.start(1)] + "quoted" + text[title.end(1):]
        text = "".join(c for c in unicodedata.normalize("NFKD", text.casefold()) if not unicodedata.combining(c))
        # A quoted path with spaces is one input. Quoted titles stay display copy.
        quoted_file = rf"""["“«']([^"”»'\n]+\.({EXTENSIONS}))["”»']"""
        text = re.sub(quoted_file, lambda m: re.sub(r"\s+", "_", m[1]), text)
        text = re.sub(r"(?:https?://|www\.)\S+\.pdf\b\S*", " filepdf ", text)
        text = re.sub(r"https?://\S+|www\.\S+", " weburl ", text)
        text = re.sub(r"\b(story|theme|cues|film)\.json\b", r" \1json filejson ", text)
        # "Export clip.mp4 in square and landscape" names an input. In
        # "export as final.mp4" the filename is a destination instead.
        text = re.sub(r"^\s*(?:exporta|export)\s+(\S+\.(?:mp4|mov|m4v|webm|mkv))(?=\s+(?:in|en|to|a)\s+)",
                      r" \1 ", text)
        # An explicitly named destination is not another source clip.
        destination = r"\b(?:guarda(?:lo)?|exporta(?:lo)?|salida|output|save|export)\s*:?\s*(?:como |as |en |to |a )?"
        text = re.sub(destination + r"\S+\.(?:mp4|mov|m4v|webm|mkv)\b", " outputfile ", text)
        text = re.sub(rf"(?<!\S)\S+\.({EXTENSIONS})\b", r" file\1 ", text)
        text = re.sub(r"""["“«'][^"”»'\n]*["”»']""", " quoted ", text)
        self.text = text.replace("three.js", "threejs").replace("d3.js", "d3").replace("nada de ", "sin ")
        self.yes, self.no = _phrases(self.text)
        self.options = _settings(self.text, self.has, title.group(1).strip() if title else "", self.warnings)
        self.english = self.has("the|my|make|create|show|add|only|from|for|over|animated|chart|website|footage|voiceover|captions|subtitles|diagram|render a")

    def has(self, phrases):
        return not self.yes.isdisjoint(phrases.split("|"))

    def excludes(self, phrases):
        return not self.no.isdisjoint(phrases.split("|"))

    def need(self, key):
        if key not in self.missing:
            self.missing.append(key)

    def add(self, workflow, *args, producer=VIDEO, scope="film"):
        self.steps.append(dict(producer=producer, workflow=workflow, scope=scope,
                               argv=["python", *args] if args else None))

    def visual_scope(self):
        if not self.steps and self.has(INTRO):
            return "intro"
        return "film"

    def result(self):
        first = self.steps[0]
        if "formats" in self.options and not any("--formats" in (s["argv"] or []) for s in self.steps):
            self.warnings.append("check-multiple-outputs")
        return dict(status="needs-input" if self.missing else "review" if self.warnings else "ready",
                    producer=first["producer"], workflow=first["workflow"], scope=first["scope"],
                    options=self.options, steps=self.steps, missing=self.missing, warnings=self.warnings,
                    question=QUESTIONS[self.missing[0]][int(self.english)] if self.missing else None)


def _artwork(plan, sea, portrait, alpha, inline=False):
    has, excludes, opt = plan.has, plan.excludes, plan.options
    scope = ("intro" if has(INTRO) else
             "element" if has("elemento|objeto|object|element|logo") else
             "deck" if has("deck|diapositivas|slides|presentacion") else "scene")
    still = has("fijo|fija|estatico|estatica|static|still|png|svg") or excludes("animar|animacion|movimiento|animation|motion")
    moving = has("animado|animada|animar|anima|animated|animate|motion|moving|movimiento|loop|looping|bucle|mp4|mov|video")
    source = "still" not in opt and (has(PHOTO) or has("filesvg|imagen adjunta|attached image|foto adjunta"))
    if source and scope == "scene" and not has("fondo|background|scene|escena"):
        scope = "element"
    size = [f"{opt['width']}x{opt['height']}"] if "width" in opt else []
    args = ["--size", *size] if size else []
    if has("rojo|red|9e1b32"):
        opt["ink"] = "#9e1b32"
        args += ["--ink", opt["ink"]]
    elif has("colorset2|colorset 2") or excludes("rojo|red|9e1b32"):
        plan.warnings.append("confirm-ink")
    if sea and (moving or "totalDuration" in opt) and not still and not source:
        density = "rich" if has("rich|denso|muchos puntos") else "medium" if has("medium density|densidad media") else "sparse"
        birds = "pajaros|aves|gaviotas|birds|seagulls"
        left_sun = has("sol a la izquierda|sol al lado izquierdo|sun on the left|sun at left")
        if inline:
            ocean = {"density": density}
            if "ink" in opt:
                ocean["ink"] = opt.pop("ink")
            if has("faro|lighthouse"):
                ocean["lighthouse"] = True
            if excludes("sol|sun"):
                ocean["sun"] = "none"
            elif left_sun:
                ocean["sun"] = "left"
            if excludes(birds):
                ocean["birds"] = False
            elif has(birds):
                ocean["birds"] = True
            opt["ocean"] = ocean
            return
        if size:
            w, h = opt["width"], opt["height"]
            try:
                cell = cell_size(w, h)
            except ValueError:
                cell = None
            if not cell or not alpha and (w % 2 or h % 2):
                plan.warnings.append("check-grid")
            else:
                args += ["--cell", str(cell)]
        if has("faro|lighthouse"):
            args.append("--lighthouse")
        if excludes("sol|sun"):
            args += ["--sun", "none"]
        elif left_sun:
            args += ["--sun", "left"]
        if excludes(birds):
            args.append("--no-birds")
        elif has(birds):
            args.append("--birds")
        if "totalDuration" in opt:
            args += ["--seconds", str(opt["totalDuration"])]
        if "fps" in opt:
            if isinstance(opt["fps"], int):
                args += ["--fps", str(opt["fps"])]
            else:
                plan.warnings.append("check-fps")
        args += ["--density", density, "--output", "{sea.mov}" if alpha else "{sea.mp4}"]
        cmd = [] if plan.warnings else ["scripts/one_bit_sea.py", *args]
        plan.add("one-bit-sea", *cmd, scope=scope)
    else:
        if size and any(not 16 <= opt[key] <= 4096 for key in ("width", "height")):
            plan.warnings.append("check-layer-size")
        if source or not (sea or portrait):
            args += ["--source", "{image}"]
            if not source:
                plan.need("image")
        else:
            args += ["--scene", "sea" if sea else "gioconda"]
        if has("pocos puntos|sparse dots"):
            args += ["--density", "0.65"]
        if alpha:
            args += ["--paper", "transparent"]
        if moving and not still and has("animate|animar|anima|animated|animado|animada") and not has("d3|threejs|3d"):
            plan.warnings.append("animate-layer-separately")
        cmd = ["scripts/one_bit_layer.py", *args, "--scope", scope, "--output", "{layer-dir}"]
        plan.add("one-bit-layer", *([] if "check-layer-size" in plan.warnings or "confirm-ink" in plan.warnings else cmd), scope=scope)


def _chart(plan, revise, supplied):
    opt, scope = plan.options, plan.visual_scope()
    if not supplied and not revise:
        plan.need("data")
    if revise:
        plan.add("chart-update", CHART, "update", *PROJECT, producer=D3, scope=scope)
    else:
        plan.add("chart-build", CHART, "build", "--data", "{data}", *PROJECT,
                 "--colorset", opt["colorset"], producer=D3, scope=scope)
    if any(opt.get(key, 2) % 2 or opt.get(key, 2) < 2 for key in ("width", "height")):
        plan.warnings.append("check-chart-size")
        return
    if "fps" in opt and opt["fps"] not in range(1, 61):
        plan.warnings.append("check-fps")
        return
    args = [part for key in ("width", "height", "fps") if key in opt for part in ("--" + key, str(opt[key]))]
    if not plan.has("static|still|estatico|estatica") and not plan.excludes("video|animacion|animation|mp4"):
        args += ["--mp4", "{chart.mp4}"]
    plan.add("chart-export", CHART, "export", *PROJECT, "--svg", "{chart.svg}", "--screenshot", "{chart.png}",
             "--receipt", "{receipt}", *args, producer=D3, scope=scope)


def _model(plan):
    has, opt = plan.has, plan.options
    processor = has("processor|procesador|chip|cpu")
    conveyor = has("conveyor|cinta transportadora|banda transportadora")
    scene = None if processor == conveyor else "processor" if processor else "conveyor"
    w, h = opt.get("width", 1920), opt.get("height", 1080)
    size = min(w, h)
    compatible = (size in (360, 720, 1080, 2160) and (w == h or size * 16 == max(w, h) * 9)
                  and opt.get("fps", 24) in RATES and 2 <= opt.get("totalDuration", 6) <= 60
                  and "4:5" not in opt.get("formats",())
                  and not any(warning in plan.warnings for warning in ("check-aspect", "check-fps")))
    return scene, compatible


def _model_labels(plan, text):
    if not plan.has("rotulos|labels|etiquetas"):
        return
    # Only explicitly quoted labels are data. Never transfer arbitrary copy to argv.
    tail = re.split(r"\b(?:r[oó]tulos|etiquetas|labels)\b", text, maxsplit=1, flags=re.I)[-1]
    clause = re.split(r"[;\n]|\b(?:luego|then|después|next)\b", tail, maxsplit=1, flags=re.I)[0]
    labels = re.findall(r"""["“«']([^"”»'\n]+)["”»']""", clause)
    if len(labels) == 3 and all(label.strip() and label.isprintable() and len(label) <= 60 for label in labels):
        plan.options["three"]["labels"] = labels
    else:
        plan.warnings.append("check-three-labels")


def _mechanism(plan, alpha):
    has, opt, scope = plan.has, plan.options, plan.visual_scope()
    scene, compatible = _model(plan)
    if not scene:
        plan.warnings.append("custom-3d-scene")
        plan.add("custom-3d", producer=THREE, scope=scope)
        return
    w, h = opt.get("width", 1920), opt.get("height", 1080)
    size, fps = min(w, h), opt.get("fps", 24)
    if not compatible:
        plan.warnings.append("check-3d-format")
        plan.add(scene, producer=THREE, scope=scope)
        return
    args = ["--data", "{scene.json}"] if has("filejson") else ["--scene", scene]
    if "totalDuration" in opt:
        args += ["--duration", str(opt["totalDuration"])]
    if plan.excludes("rotulos|labels|etiquetas|text|texto"):
        args.append("--no-labels")
    elif opt.get("locale") == "en-US" and not has("filejson"):
        args += ["--labels", "{label1}", "{label2}", "{label3}"]
    if w == h:
        args.append("--square")
    elif w < h:
        args.append("--portrait")
    plan.add(scene, SHOT, *args, *PROJECT, "--colorset", opt["colorset"], "--size", str(size),
             "--fps", str(fps), "--render", "mov" if alpha else "mp4", producer=THREE, scope=scope)


def _insert(plan, base, captions, supplied, existing, overlay):
    has = plan.has
    still = has("png|filepng") or any(step["workflow"] in ("one-bit-layer", "prepare-png") for step in plan.steps)
    asset = "{insert.png}" if still else "{insert.mov}"
    if overlay and not base:
        plan.need("video")
    if not existing:
        if not supplied and not has("quoted|adjunto|attached"):
            plan.need("insert")
        protect = plan.excludes("tapar|tape|tapes|ocultar|oculte|ocultes|cover|obscure") and plan.excludes("captions|subtitulos|subtitles")
        args = ["--caption-safe"] if captions or has("caption safe") or protect else []
        if has("reel|reels"):
            args.append("--reel-safe")
        if not still and "totalDuration" in plan.options:
            if plan.options["totalDuration"] > 60:
                plan.warnings.append("check-insert-duration")
                plan.add("insert", scope="element")
                return
            args += ["--duration", str(plan.options["totalDuration"])]
        if overlay:
            args += ["--match-video", "{video}"]
        else:
            w, h = plan.options.get("width", 1920), plan.options.get("height", 1080)
            fps = plan.options.get("fps", 24)
            if min(w, h) not in (720, 1080, 2160) or min(w, h) * 16 != 9 * max(w, h) or fps not in RATES:
                plan.warnings.append("check-insert-format")
                plan.add("insert", scope="element")
                return
            args += ["--size", str(min(w, h)), "--fps", str(fps)]
            if h > w:
                args.append("--portrait")
        plan.add("insert", "scripts/inserts.py", "render", "{insert.json}", *args, "--output", asset, scope="element")
    if not overlay:
        return
    timestamp = r"\b(?:\d+:\d+|\d+f|(?:segundo|second|frame|fotograma|at|en|a los|desde)\s+\d+s?)\b"
    if not re.search(timestamp, plan.text) and not has("inicio|start"):
        plan.need("start")
    if still and not has("hasta|until") and "totalDuration" not in plan.options:
        plan.need("end")
    end = ["--until", "{end}"] if still else []
    plan.add("compose-insert", "scripts/compose_insert.py", "--video", "{video}", "--insert", asset,
             "--at", "{start}", *end, "--output", "{result.mp4}", scope="element")


def _source(plan, paper):
    if paper:
        if not plan.has("filepdf|pdf adjunto|paper adjunto|articulo adjunto|attached pdf|attached paper|weburl"):
            plan.need("pdf")
        script = "scripts/paper_video.py"
        plan.add("paper-prepare", script, "prepare", *PROJECT, "--pdf", "{pdf}", "--pages", "{pages}")
    else:
        if not plan.has("weburl|filepng|filejpeg|filejpg|captura adjunta|attached screenshot"):
            plan.need("site")
        script = "scripts/website_video.py"
    kind = "paper" if paper else "website"
    plan.add(kind + "-build", script, "build", *PROJECT, "--story", "{story}")
    plan.add(kind + "-render", script, "render", *PROJECT, "--output", "{clips}" if paper else "{site.mp4}", "--report", "{report}")


def _preserve(plan, subjects):
    # A request to retain sound must not suppress a new caption request.
    return bool(re.search(r"\b(?:conserv\w*|manten\w*|mantien\w*|respeta\w*|keep|preserve|sin (?:tocar|quitar|perder|cambiar|alterar))"
                          rf"\s+(?:(?:el|la|los|las|su|sus|the|my)\s+)?(?:{subjects})\b", plan.text))


def _brief(plan, workflow="from-brief", scope="film"):
    if "formats" in plan.options:
        return _film(plan,scope=scope)
    for args in (("--plan",), PROJECT):
        plan.add(workflow, "scripts/line_world.py", "from-brief", "{brief}", *args, scope=scope)


def _film(plan, workflow="film", scope="film"):
    sizes = ["--formats",*plan.options["formats"]] if "formats" in plan.options else []
    for args in (("--plan",), ("--preview",), ()):
        plan.add(workflow, "scripts/line_world.py", "film", *PROJECT, *sizes, *args, scope=scope)


def _still(plan, art, sea, portrait, joined):
    """Describe one full-frame still and report whether several photos were requested."""
    has, opt = plan.has, plan.options
    if plan.excludes("video|pelicula|movie|film") or has("deck|diapositivas|slides|thumbnail|miniatura|imagen suelta|foto suelta|filesvg"):
        return False
    count = len(re.findall(rf"\b(?:{PHOTO})\b", plan.text)) if has(PHOTO) else 0
    attached = re.search(r"\b(?:fotos?|fotografias?|imagen(?:es)?) (?:\w+ ){0,2}adjuntas?\b"
                         r"|\battached (?:\w+ ){0,2}(?:photos?|images?|pictures?)\b", plan.text)
    several = count > 1 or has("fotos|fotografias|imagenes|photos|images|pictures|slideshow")
    photo = count or attached or several or has("foto|fotografia|imagen|photo|picture|image|jpeg|jpg|webp")
    fixed = has("estatico|estatica|fijo|fija|inmovil|static|still") or plan.excludes("animacion|movimiento|animation|motion")
    # A layer for the intro of an existing video is not a request to export a new shot.
    movie = has("un video|un reel|una pelicula|montaje|mp4|outputfile|a video|a movie|slideshow|plano|shot|clip")
    if not (joined or movie or "totalDuration" in opt or photo and has("video|reel|film|pelicula|movie")):
        return False
    if (portrait or sea and fixed) and not (count or attached):
        opt["still"] = {"scene": "gioconda" if portrait else "sea"}
        return False
    if not photo:
        return False
    if not (count or attached):
        plan.need("photos")
    cover = has("llena el cuadro|llena la pantalla|cubre todo|a sangre|fill the frame|fill the screen") or plan.excludes("bandas|bars")
    opt["still"] = {"source": "{image}", "style": "one-bit" if art else "original", "fit": "cover" if cover else "contain"}
    if several and "totalDuration" in opt and has("cada una|cada foto|cada imagen|por foto|por imagen|each|per photo|per image"):
        opt["perStillDuration"] = opt.pop("totalDuration")
    return several


def _seconds(clock):
    value = 0
    for part in clock.replace(",", ".").split(":"):
        value = value * 60 + float(part)
    return int(value) if value.is_integer() else value


def _clip(plan, base, multiple, has_graphic):
    if not base:
        plan.need("video")
    has, opt = plan.has, plan.options
    keep = _preserve(plan, "voz|audio|sonido|sound|voice")
    mute = has("mudo|muda|silencia|silenciar|mute|muted|silent|silencioso|quita el audio|elimina el sonido|elimina el audio|quita el sonido") or plan.excludes("audio|sonido|sound")
    cover = has("cover|llena el cuadro|cubre todo|a sangre|fill the frame") or plan.excludes("bandas|bordes|bars")
    opt.update(audio="mute" if mute and not keep else "keep", fit="cover" if cover else "contain")
    if cover and (plan.excludes("recortar|cortar|cropping") or has("encuadre completo|contain")):
        plan.warnings.append("check-fit")
    # A timestamp can be a start or endpoint. Never treat it as the film's running time.
    clock = r"(?:\d{1,2}:){0,2}\d{1,5}(?:[.,]\d+)?"
    # A comparison in a separate graphic may also contain "de N a M".
    prefix = "desde|a partir de|del segundo|starting at" if has_graphic else "desde|a partir de|del?|entre|from|starting at|between"
    span = re.search(rf"\b(?:{prefix})(?:l| el)?\s+(?:segundo\s+)?({clock})\s*(?:s|segundos?)?\s+"
                     rf"(?:al|a|hasta|to|until|y|and)\s+(?:(?:el )?segundo\s+)?({clock})(?:s\b|\b)", plan.text)
    point = re.search(rf"\b(?:desde|a partir de|starting at|from)(?:l| el)?\s+(?:segundo\s+)?({clock})(?:s\b|\b)", plan.text)
    if span or point:
        opt["start"] = _seconds((span or point)[1])
        if span:
            duration = round(_seconds(span[2]) - opt["start"], 6)
            if duration <= 0:
                plan.warnings.append("check-clip-range")
            else:
                opt["totalDuration"] = duration
    elif not has_graphic:
        end = re.search(rf"\b(?:hasta|until)\s+(?:el segundo\s+)?({clock})(?:s\b|\b)", plan.text)
        if end:
            opt["totalDuration"] = _seconds(end[1])
            if not opt["totalDuration"]:
                plan.warnings.append("check-clip-range")
    if multiple or has_graphic:
        _film(plan)
    else:
        _brief(plan, "clip")


def _audio(plan, base, voice, captions, sourced):
    has = plan.has
    if voice:
        if not has("filewav|filemp3|guion adjunto|attached script|audio adjunto|attached audio|guion quoted|script quoted") and not sourced:
            plan.need("voice")
        if not captions and plan.steps and plan.steps[0]["workflow"] == "from-brief":
            for step in plan.steps:
                step["workflow"] = "narrated-brief"
        elif plan.excludes("subtitulos|subtitles|captions|srt"):
            plan.add("voice-only")
            plan.warnings.append("avoid-caption-track")
        else:
            plan.add("narrated", "scripts/compose_narrated.py", "{narrated.json}", "--report", "{preflight}", "--preflight")
            plan.add("narrated", "scripts/compose_narrated.py", "{narrated.json}", "--report", "{review}", "--output", "{movie}")
    if captions and not has("caption safe|reserva espacio|deja espacio|leave space|reserve space") and not _preserve(plan, "subtitulos|subtitles|captions"):
        if not base and not plan.steps:
            plan.need("video")
        if not has("filesrt|srt adjunto|attached srt|pista de texto|subtitle track") and not voice:
            plan.need("captions")
        if has("quemados|quemar|quema|pega|incrusta|incrustados|burn|burned|open captions|siempre visibles"):
            args = [] if has("pista de texto|subtitle track") else ["--srt", "{captions.srt}"]
            plan.add("open-captions", "scripts/open_captions.py", "{movie}", "{captioned.mp4}", *args, "--paginate")
        else:
            if not voice and not has("pista de texto|subtitle track"):
                plan.add("caption-track")
                plan.warnings.append("check-caption-track")
            plan.add("check-captions", "scripts/caption_tracks.py", "{movie}", "{export.srt}")


def _architecture(plan):
    """Match the concept before the example, keeping actual brief data separate."""
    # "No funcional" is a category, whereas "sin requisitos" really is an exclusion.
    concepts, _ = _phrases(re.sub(r"\bno funcional(es)?\b", r"nofuncional\1", plan.text))
    def mentions(keys):
        return not concepts.isdisjoint(keys.split("|"))

    topics = (
        ("frontera", "pruebas de frontera|valores limite|pruebas de limites|boundary value|limite inclusivo|criterio de plazo"),
        ("canales", "mapa de componentes|responsabilidad de componentes|limites de componentes|"
                    "limites del sistema|mapa de dependencias|component boundaries|component map|system boundary|"
                    "component responsibilities|regla de negocio compartida|responsabilidad de cada componente|"
                    "responsabilidades de cada componente|responsabilidades de los componentes|limite del servicio"),
        ("eventos", "outbox|bandeja de salida|transactional outbox|eventos duplicados|duplicate events"),
        ("reintentos", "idempotencia|idempotency|idempotente|idempotent|reintentos|api retries"),
        ("capacidad", "cola de impresion|cola de trabajos|capacidad de procesamiento|job queue|print queue|queue capacity"),
        ("rendimiento", "requisito de rendimiento|requerimiento de rendimiento|requisito de latencia|requerimiento de latencia|"
                        "requisitos de rendimiento|requerimientos de rendimiento|presupuesto de latencia|objetivo de latencia|"
                        "requisito nofuncional|requerimiento nofuncional|requisitos nofuncionales|requerimientos nofuncionales|"
                        "nonfunctional requirements|non functional requirement|non functional requirements|performance requirement|"
                        "slo|objetivo de servicio|service level objective|latency target"),
        ("requisitos", "requerimiento funcional|requisito funcional|requisitos de software|requerimientos de software|"
                       "requisitos funcionales|requerimientos funcionales|reglas de negocio|requisito de negocio|"
                       "historia de usuario|historias de usuario|requisito de software|requerimiento de software|"
                       "requerimientos|criterio de aceptacion|criterios de aceptacion|software requirements|acceptance criteria"),
        ("componentes", "arquitectura de software|arquitectura del sistema|componentes de software|diagrama de componentes|"
                        "componentes del sistema|arquitectura de componentes|diseno de sistemas|diagrama de secuencia|"
                        "software architecture|system design|software components|component diagram|microservicios|microservices|"
                        "componente de software|arquitecto de software|componentes de una aplicacion|componentes de la aplicacion"),
    )
    matches = [name for name, phrases in topics if mentions(phrases)]
    if mentions("componentes|components") and mentions("aplicacion web|sistema web|web app|web application|requerimientos|requisitos|requirements"):
        if "componentes" not in matches:
            matches.append("componentes")
    if not matches:
        return False
    match = matches[0]
    if len(matches)>1:
        plan.options["relatedExamples"] = matches[1:]
    plan.options.update(example=match, exampleData="illustrative")
    script = "scripts/line_world.py"
    plan.add("technical-explainer", script, "explain", "--example", match, *PROJECT, "--draft")
    plan.add("adapt-architecture")
    plan.warnings.append("adapt-architecture")
    if ("formats" in plan.options or
            (plan.options.get("width", 1920), plan.options.get("height", 1080)) not in {(1280,720),(1920,1080)}):
        plan.warnings.append("recompose-architecture")
        return True
    for mode in (("--plan",), ("--preview",), ()):
        plan.add("technical-explainer", script, "explain", *PROJECT, *mode)
    return True


def route(text: str) -> dict:
    """Return an advisory JSON object. Only fixed tokens and validated numbers enter argv."""
    if not isinstance(text, str) or not text.strip():
        raise ValueError("Provide a non-empty video request.")
    example, instructions = named_example(text)
    plan = _Plan(instructions)
    has, opt = plan.has, plan.options
    local = re.findall(CLIP, plan.text)
    base = bool(local) or has("video adjunto|video que adjunte|attached video|attached footage|clip adjunto")
    recording = base or has("clip local|video local|video base|archivo local|grabacion local|footage|metraje|mismo video|video original")
    pair = bool(PAIR.search(plan.text))
    links = has("diagrama|diagram|flujo|flow|proceso|process") or "->" in text or "→" in text
    supplied = (has("filecsv|filexlsx|filejson|datos adjuntos|attached data|tabla adjunta|attached table|csv adjunto|attached csv") or
                pair or len(VALUE.findall(plan.text)) >= 2 or "->" in text or "→" in text)
    if re.search(r"\b(?:sin|no tengo|no hay|without)\s+(?:datos|cifras|values|data)\b", plan.text):
        supplied = False
    comparison = has("compara|comparacion|compare|comparison") or pair and has("bajo|paso|subio|cambio|cayo|aumento")
    diagram = links or comparison or has("infografia|infographic|proporcion|tasas|rates|datos|data|filecsv")
    captions = has("subtitulos|subtitles|captions|srt|filesrt|subtitula|subtitular|subtitulado|subtitulada")
    voice = has("narracion|narrado|narrada|narra|narrar|voz|narration|voiceover|voice over|narrated|narrate")
    voice = voice and not (_preserve(plan, "voz|narracion|voice|narration") or has("voz original|original voice"))
    alpha = has("transparente|transparent|transparencia|alpha|alfa|mov")
    review = has("critica|revisa|review|critique")
    revise = has("corrige|actualiza|modifica|reemplaza|edita|ajusta|update|replace|edit|revise|fix|rerender") or (
        has("cambia|change") and has("escena|scene|intro|titulo|title|project|proyecto|film|filejson")) or (
        has("d3") and has("cambia solo|cambia el color|cambia la paleta|change only|change the color|change the palette"))
    paper = has("paper|pdf|filepdf|articulo cientifico|research article")
    web = has("web|website|site|webpage|weburl|sitio")
    art = has("one pixel|one bit|1 bit|1bit|una tinta|un color|one ink|single ink|obra dinn|obra gran dim|pocos puntos|sparse dots")
    sea = has("mar|oceano|ocean|waves|olas|seascape") or has("sea") and not has("que sea")
    portrait = has("gioconda|mona lisa|monalisa")
    three = has("threejs|three js|3d|conveyor|cinta transportadora|banda transportadora|despiece")
    chart = has("d3|grafico|grafica|graficos|graficas|chart|charts|graph|series temporales|time series|barras|bar plot")
    insert = has("inserto|overlay|lower third|rotulo|placa")
    sequence = has("primero|despues|seguido|seguida|intercala|al final|antes de|a continuacion|al terminar|followed by|first|next") or bool(
        re.search(r"\b(luego|then)\b", plan.text))
    place_chart = chart and not sequence and has("add|agrega|anade|coloca|pon|inserta|insertar") and (
        base or has("al video|a mi video|a este video|to video|to my video|to the video"))
    overlay = place_chart or has("superpon|superpone|superponer|encima del video|sobre el video|over the video") or (
        (insert or has("insert|inserta|insertar|sobre|over|onto")) and (
            base or has("footage|metraje|clip|grabacion|video base|video existente|existing video|sobre mi video|over my video")))
    if review and not has("corrige|fix"):
        if not base:
            plan.need("video")
        plan.add("frame-notes", "scripts/frame_notes.py", "build", "{video}", "{notes}")
        return plan.result()
    if has("titulo|title") and "title" not in opt and not has("quoted"):
        plan.need("title")
    if example:
        opt.update(example=example,exampleData=example_kind(example))
        # An existing edit, a source tour or an overlay still uses its own workflow.
        existing = has("storyjson|cuesjson|themejson|filmjson|proyecto actual|current project|proyecto adjunto|attached project")
        if existing or paper or web or overlay or insert or alpha or recording:
            plan.warnings.append("example-reference-only")
        else:
            plan.add("gallery-example","scripts/line_world.py","kit","--example",example,*PROJECT)
            if instructions:
                if opt["exampleData"]=="illustrative" and not supplied and has("mis datos|my data|mis cifras|my numbers"):
                    plan.need("data")
                plan.warnings.append("adapt-example")
                plan.add("adapt-example")
            _film(plan)
            _audio(plan,False,voice,captions,False)
            return plan.result()
    if three and chart and has("o|or"):
        plan.need("technique")
        plan.add("clarify")
        return plan.result()
    revise = revise and (not base or has("project|proyecto|filejson|escena|scene"))
    if revise and not has("film json|filejson|proyecto adjunto|attached project|proyecto actual|current project"):
        plan.need("project")
    if revise and has("storyjson|cuesjson|themejson|editor offline|offline editor"):
        plan.add("edit-inspect", "scripts/video_edit.py", "inspect", *PROJECT)
        plan.add("edit-plan", "scripts/video_edit.py", "plan", *PROJECT, "--patch", "{changes.json}")
        return plan.result()
    if revise and not has("d3"):
        _film(plan, "film-edit", "intro" if has(INTRO) else "scene")
        return plan.result()
    if has("filmjson") and not (chart or overlay or insert or three or voice or captions or paper or web):
        _film(plan)
        return plan.result()

    # Do not replace a footage edit, an explicit producer or an existing project.
    # A web app can be the system being explained. A URL, screenshot or site tour still needs the website producer.
    app = has("aplicacion web|aplicaciones web|sistema web|servicio web|web app|web application|web service")
    website = web and (not app or has("weburl|site|website|sitio|recorre|recorrido|tour|captura|screenshot|visita|visit"))
    authored = (example or paper or website or recording or art or alpha or insert or overlay or three or chart
                 or portrait or revise or has("filmjson|storyjson|filewav|filemp3|filesrt|filecsv|filexlsx|filejson|filesvg|"
                                            "mermaid|plantuml|mudo|silencioso|silent|sin voz|" + PHOTO)
                or plan.excludes("voz|narracion|audio|narration|voiceover|subtitulos|captions"))
    if not authored and _architecture(plan):
        return plan.result()

    if paper:
        _source(plan, True)
    if web and (not paper or has("web|website|webpage|sitio")):
        _source(plan, False)
    photographic = has("realista|fotografico|photorealistic|realistic|foto real|fotografias reales|fotos reales|real footage")
    needs_chart = chart and (not (overlay or insert) or has("d3")) and not plan.excludes("d3")
    if needs_chart or three:
        first, second = "colorset1|colorset 1|color set 1", "colorset2|colorset 2|color set 2"
        use_first = has(first) or plan.excludes(second)
        use_second = has(second) or plan.excludes(first)
        opt["colorset"] = "auto" if use_first == use_second else "colorset1" if use_first else "colorset2"
    if chart and plan.excludes("d3") and not (overlay or insert):
        plan.warnings.append("manual-chart")
        plan.add("custom-chart")
    # Combine compatible shots in one film. A transparent layer still needs its own producer.
    may_join = not (plan.steps or alpha or overlay or insert or revise)
    ordered = sequence or has(INTRO)
    moving_sea = sea and has("animado|animada|animated|moving|animar|anima|animate|loop|looping|bucle")
    photo_cut = ordered and (recording or three or moving_sea or (needs_chart or diagram) and not portrait)
    several_photos = may_join and _still(plan, art, sea and not photographic, portrait, photo_cut)
    still = "still" in opt
    if three and may_join and ordered and (recording or needs_chart or sea or still):
        scene, compatible = _model(plan)
        if scene and compatible and not (portrait and not still or has("filejson|modelo propio|custom model|glb|gltf")):
            opt["three"] = {"scene": scene}
            _model_labels(plan, text)
    if art and not (sea or portrait) and (chart or three) and not has("fondo|background|elemento|object|logo"):
        art = False
    if still and ordered and moving_sea:
        _artwork(plan, True, False, False, inline=True)
    elif not still and (art or (portrait or sea and has("fondo|background|animado|animated|anima|animar|loop|looping|bucle")) and not photographic):
        inline = ("three" in opt or sequence and (recording or chart or diagram) and may_join and not three
                  or "formats" in opt and moving_sea and may_join and not (chart or three or diagram))
        _artwork(plan, sea, portrait, alpha or overlay, inline)
    joined_model = "three" in opt and (recording or needs_chart or "ocean" in opt or still)
    if not joined_model:
        opt.pop("three", None)
    if not plan.steps and may_join and (joined_model or not three and (recording or "ocean" in opt or still)):
        graphic = chart or diagram
        if chart and not (sequence or joined_model):
            plan.need("placement")
            plan.add("clarify")
            return plan.result()
        transforms = (has("recorta|corta|trim|cut|convierte|convert|silencia|mudo|mute|del segundo|desde el segundo|quita el audio")
                      or plan.excludes("audio|sonido|sound") or "width" in opt or "fps" in opt)
        if graphic or transforms or joined_model or still or "ocean" in opt or not (captions or voice):
            if graphic and not supplied:
                plan.need("links" if links else "data")
            if recording:
                _clip(plan, base, len(local) > 1 or "ocean" in opt or joined_model or still, graphic)
            elif still and not (several_photos or graphic or joined_model or "ocean" in opt):
                _brief(plan, "still", "intro" if has(INTRO) else "scene")
            else:
                _film(plan)
            _audio(plan, base, voice, captions, False)
            return plan.result()
    if still and three and not joined_model:
        plan.warnings.append("check-three-assembly")
        _brief(plan, "still", "intro" if has(INTRO) else "scene")
    if needs_chart:
        _chart(plan, revise, supplied or paper or web)
        if alpha or overlay:
            plan.warnings.append("chart-needs-alpha")
            plan.add("prepare-alpha", scope="element")
    if three:
        _mechanism(plan, alpha or overlay)
    if overlay or insert and not plan.steps:
        existing = needs_chart or three or art or portrait or has("filepng|inserto adjunto|attached overlay")
        if not existing and has("filejpg|filejpeg|filewebp"):
            plan.add("prepare-png", scope="element")
            plan.warnings.append("prepare-png")
            existing = True
        _insert(plan, base, captions, supplied, existing, overlay)
    if not plan.steps and (photographic or has(PHOTO)):
        plan.add("source-image", producer="line-world-images")
        plan.warnings.append("source-image")
    if not plan.steps and diagram:
        if not supplied:
            plan.need("links" if links else "data")
        _brief(plan)
    _audio(plan, base, voice, captions, paper or web)
    if not plan.steps:
        plan.need("subject")
        plan.add("clarify")
    return plan.result()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("request")
    args = parser.parse_args()
    try:
        print(json.dumps(route(args.request), ensure_ascii=True, indent=2))
    except ValueError as error:
        parser.error(str(error))
