"""Select a dependency-closed explanation and schedule readable focus changes."""
import re

from narration_poses import cue_list, finite, require
from systems_recipe import SYMBOLS

ICONS = (*SYMBOLS, "layers", "search", "check", "clock", "document")


def visible_text(item):
    for key, limit in (("label", 30), ("detail", 72)):
        if key == "detail" and key not in item:
            continue
        value = item.get(key)
        require(isinstance(value, str) and 0 < len(value) <= limit and value.isprintable()
                and value == value.strip(), f"{key} necesita una línea de 1 a {limit} caracteres.")
    require(item.get("symbol", "circle") in ICONS, "Elige un símbolo de " + ", ".join(ICONS))
    require(isinstance(item.get("id"), str) and re.fullmatch(r"[a-zA-Z0-9_-]+", item["id"]),
            "Cada concepto necesita un id estable.")


def reading(item):
    words = len((item["label"] + " " + item.get("detail", "")).split())
    return max(5, words) / 3


def validate_path(props):
    """Check edited recipes as well as plans built by the director."""
    path = props["conceptPath"]
    require(set(props) == {"conceptPath", "duration"} and isinstance(path, dict)
            and set(path) == {"items", "beats", "move"}, "conceptPath usa su propio reloj y geometría.")
    items, beats, move = path["items"], path["beats"], path["move"]
    require(isinstance(items, list) and 2 <= len(items) <= 8 and isinstance(beats, list)
            and 2 <= len(beats) <= 32 and finite(move) and .6 <= move <= 1.5, "Recorrido no válido.")
    nodes = {}
    for item in items:
        require(isinstance(item, dict) and set(item) <= {"id", "label", "detail", "symbol", "parent"},
                "Campos de concepto desconocidos.")
        visible_text(item)
        parent = item.get("parent")
        valid_parent = (isinstance(parent, str) and parent in nodes) if nodes else parent is None
        require(item["id"] not in nodes and valid_parent, "Cada concepto necesita identidad única y su padre anterior.")
        nodes[item["id"]] = item
    visited = set()
    previous = None
    for beat in beats:
        require(isinstance(beat, dict) and set(beat) == {"id", "at"} and finite(beat["at"])
                and isinstance(beat["id"], str) and beat["id"] in nodes, "Foco o tiempo desconocido.")
        key = beat["id"]
        require(nodes[key].get("parent") in visited | {None}, "Muestra el concepto antes de sus partes.")
        if previous:
            gap = beat["at"] - previous["at"]
            require(previous["id"] != key and gap + 1e-8 >= move + reading(nodes[previous["id"]]),
                    "Falta una pausa legible antes de cambiar el foco.")
        else:
            require(beat["at"] == 0, "El concepto inicial debe estar visible desde el principio.")
        previous = beat
        visited.add(key)
    require(visited == nodes.keys() and beats[-1]["at"] == props["duration"],
            "El recorrido debe cubrir las partes seleccionadas y terminar en la última llegada.")


def breakdown(req, fmt):
    from motion_recipe import clock_frames
    fps = fmt["fps"]
    move = round(.875 * fps)
    allowed = {"brief", "conceptRelation", "concepts", "maxConcepts", "focus", "duration", "narration",
               "recap", "width", "height", "fps", "locale", "sourceLocale", "totalDuration"}
    require(set(req) <= allowed, "Campos incompatibles con breakdown: " + ", ".join(sorted(set(req) - allowed)))
    require(isinstance(req.get("brief"), str) and req["brief"].strip(), "Indica la pregunta en brief.")
    roots = req.get("concepts")
    require(isinstance(roots, list) and len(roots) == 1, "Usa un concepto raíz con sus parts.")
    limit, recap = req.get("maxConcepts", 4), req.get("recap", False)
    require(type(limit) is int and 2 <= limit <= 8 and type(recap) is bool, "Revisa maxConcepts (2–8) y recap.")
    nodes, paths, scores, mandatory = {}, {}, {}, set()

    def visit(item, ancestors):
        require(isinstance(item, dict) and len(ancestors) < 16 and set(item) <= {
            "id", "label", "detail", "symbol", "parts", "required", "relevance"}, "Revisa las partes del concepto.")
        visible_text(item)
        key, weight = item["id"], item.get("relevance", .5)
        require(key not in nodes, f"Identificador repetido: {key}")
        require(finite(weight) and 0 <= weight <= 1 and type(item.get("required", False)) is bool,
                f"{key} necesita relevance de 0 a 1 y required booleano.")
        nodes[key] = {k: item[k] for k in ("id", "label", "detail", "symbol") if k in item}
        if ancestors:
            nodes[key]["parent"] = ancestors[-1]
        paths[key], scores[key] = ancestors + [key], weight
        if item.get("required") or not ancestors:
            mandatory.add(key)
        parts = item.get("parts", [])
        require(isinstance(parts, list), "parts debe ser una lista.")
        for part in parts:
            visit(part, paths[key])

    visit(roots[0], [])
    root = next(iter(nodes))
    if "focus" in req:
        require(isinstance(req["focus"], str) and req["focus"] in nodes, "focus requiere el id de un concepto.")
        mandatory.add(req["focus"])
    duration = req.get("totalDuration")
    if "duration" in req:
        require(duration is None and finite(req["duration"]) and req["duration"] > 0,
                "Usa una única duración positiva para el recorrido.")
        duration = req["duration"]
    voice = None
    if "narration" in req:
        seconds, cues = cue_list(req["narration"])
        require(duration in (None, seconds), "Usa la misma duración para el plano y la voz.")
        duration = seconds
        order, arrivals = [root], [0]
        for index, cue in enumerate(cues):
            key = cue["target"]
            require(key in nodes and cue.get("role") in (None, "readable", "emphasis")
                    and not {"pose", "hold_s"} & cue.keys(), "Cada mención debe identificar una llegada por id.")
            mandatory.add(key)
            frame = clock_frames(cue["visual_s"], fps)
            if index == 0 and key == root:
                require(frame == 0, "La raíz ya está visible al inicio. Omite su marca o usa 0.")
            else:
                order.append(key)
                arrivals.append(frame)
            cue["frame"] = frame
        require(not recap or order[-1] == root, "Indica la vuelta a la raíz en la locución.")
        voice = dict(status="bound", fps=fps, duration_s=duration, cues=cues,
                     timing_source=req["narration"].get("timing_source", "Marcas del guion"))

    # A high-ranked descendant pays for its entire path. Keep the source's
    # narrative order, independent of the order used to allocate space.
    chosen = {ancestor for key in mandatory for ancestor in paths[key]}
    require(len(chosen) <= limit, "Las partes obligatorias y sus padres superan maxConcepts. Divide el plano.")
    budget = clock_frames(duration, fps) if duration is not None else None

    def sequence(keys):
        return [key for key in nodes if key in keys] + ([root] if recap else [])

    def spans(keys):
        return [clock_frames(reading(nodes[k]), fps) + move for k in keys[:-1]] + [
            clock_frames(max(2.5, reading(nodes[keys[-1]])), fps)]

    reasons = {key: "required" if key in mandatory else "parent" for key in chosen}
    for key in sorted(nodes, key=scores.get, reverse=True):
        if key in chosen:
            continue
        candidate = chosen.union(paths[key])
        if voice:
            reasons[key] = "no-cue"
        elif not scores[key]:
            reasons[key] = "irrelevant"
        elif len(candidate) > limit:
            reasons[key] = "maxConcepts"
        elif budget is not None and sum(spans(sequence(candidate))) > budget:
            reasons[key] = "reading-time"
        else:
            for added in candidate - chosen:
                reasons[added] = "relevance" if key == added else "parent"
            chosen = candidate
    require(len(chosen) >= 2, "Falta una parte relevante con tiempo para leerla. Revisa la duración y las prioridades.")
    if voice:
        require(set(order) == chosen, "Faltan menciones de padres o partes obligatorias en la locución.")
    else:
        order = sequence(chosen)
        intervals = spans(order)
        if budget is None:
            budget = sum(intervals)
        extra = budget - sum(intervals)
        require(extra >= 0, "Falta tiempo para los conceptos obligatorios. Alarga o divide el plano.")
        arrivals = [0]
        elapsed = 0
        for i, span in enumerate(intervals[:-1], 1):
            elapsed += span
            arrivals.append(elapsed + extra * i // len(order))

    hold = budget - arrivals[-1]
    require(hold >= spans(order)[-1], "Falta tiempo para leer la última idea.")
    beats = [dict(id=k, at=f / fps) for k, f in zip(order, arrivals)]
    items = [item for k, item in nodes.items() if k in chosen]
    props = dict(duration=beats[-1]["at"], conceptPath=dict(items=items, beats=beats, move=move/fps))
    validate_path(props)
    scene = dict(id="conceptos", artifact="staged-network", props=props, hold=hold/fps)
    direction = dict(anchor=root, motion="Reducir la idea principal al margen y ampliar la parte explicada.",
                     hold=scene["hold"], question=req["brief"], beats=beats,
                     selection=[dict(id=k, relevance=scores[k], reason=reasons[k], selected=k in chosen)
                                for k in nodes])
    report = dict(status="recipe", producer="reference-motion", relation="breakdown", format=fmt,
                  artifact=scene["artifact"], direction=direction, question=None, references=[], reference=None)
    if voice:
        report["narration"] = voice
    return dict(version=1, **fmt, scenes=[scene]), report
