"""Compose two observation series on a common clock measured from their own starts."""
from decimal import Decimal, InvalidOperation
import re

from motion_recipe import require
from recommend_motion import MISSING
from study_layouts import _caption, _node


def _minutes(clock):
    require(isinstance(clock, str) and re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", clock),
            "Escribe las horas del mismo día en formato HH:MM.")
    return int(clock[:2]) * 60 + int(clock[3:])


def _value(raw):
    if raw is None or isinstance(raw, str) and raw.strip().casefold() in MISSING:
        return None
    try:
        value = Decimal(str(raw).strip().replace(",", "."))
    except InvalidOperation:
        raise ValueError("Indica una medida numérica o null si falta la observación.") from None
    require(value.is_finite(), "La medida debe ser finita.")
    return value


def _printed(value):
    if value.is_zero():
        return "0"
    if -4 <= value.adjusted() <= 9:
        display = format(value, "f")
        if "." in display:
            display = display.rstrip("0").rstrip(".")
    else:
        display = format(value, "E")
    return display.replace(".", ",")


def _conclusion(offsets, pairs):
    different = [minute for minute, pair in zip(offsets, pairs) if None not in pair and pair[0] != pair[1]]
    missing = any(None in pair for pair in pairs)
    start, end = pairs[0], pairs[-1]
    if None not in (*start, *end) and start[0] == start[1] and end[0] == end[1]:
        result = f"Ambas series pasan de {_printed(start[0])} a {_printed(end[0])} en {offsets[-1]} min."
        if different:
            return result, f"Las mediciones intermedias difieren a +{different[0]} min."
        if missing:
            return result, "Faltan datos para saber si coincidieron en cada medición intermedia."
        if len(offsets) == 2:
            return result, "La evolución entre ambos extremos queda sin observar."
        return result, "Coinciden en todas las mediciones registradas."
    if different:
        result = f"Las mediciones difieren a +{different[0]} min."
    else:
        result = ("Las observaciones emparejadas coinciden." if any(None not in pair for pair in pairs)
                  else "No hay dos observaciones para un mismo minuto transcurrido.")
    return result, "Hay instantes sin medidas comparables." if missing else ""


def elapsed_scene(rows, fields, request, duration):
    roles = ("series", "origin", "clock", "value")
    columns = [fields[role] for role in roles]
    require(len(set(columns)) == len(columns), "Asigna columnas distintas a serie, inicio, hora y medida.")
    units = {request["unit"]} if "unit" in request else set()
    origins, readings = {}, {}
    for row in rows:
        require(all(column in row for column in columns), "Cada fila necesita serie, inicio, hora y medida o null.")
        name, origin, clock, raw = (row[column] for column in columns)
        require(isinstance(name, str) and name.strip(), "Cada serie necesita un nombre.")
        name = name.strip()
        minutes = _minutes(clock) - _minutes(origin)
        require(minutes >= 0, "Cada hora de medición debe ser del mismo día y posterior o igual al inicio.")
        require(origins.setdefault(name, origin) == origin, f"«{name}» necesita una sola hora de inicio.")
        samples = readings.setdefault(name, {})
        require(minutes not in samples, f"Hay dos observaciones para «{name}» a +{minutes} min.")
        samples[minutes] = (clock, _value(raw))
        if "unit" in fields:
            units.add(row.get(fields["unit"]))

    require(len(units) == 1 and all(isinstance(u, str) and u.strip() for u in units),
            "Indica una unidad común para las medidas.")
    require(len(readings) == 2, "Este plano compara dos series. Selecciona las dos que pide el encargo.")
    offsets = sorted({0}.union(*readings.values()))
    require(2 <= len(offsets) <= 5, "Elige entre dos y cinco instantes desde el inicio para un plano legible.")
    require(any(value is not None for samples in readings.values() for _, value in samples.values()),
            "Se necesita al menos una medida conocida.")
    unit = units.pop().strip()
    nodes = []

    def add(role, key, text, x, y, w, h, size, **options):
        nodes.append(_node(role, key, _caption(text, w, size, 1), x, y, w, h, fontSize=size, **options))

    if request.get("title"):
        add("title", [], request["title"], .5, .08, .92, .10, 28, shape="text")
    add("axis", [], "Minutos desde el inicio", .60, .225, .70, .08, 20, shape="text")
    add("unit", [], unit, .13, .333, .23, .089, 19, shape="text")

    col_w = .71 / len(offsets)
    for index, minute in enumerate(offsets):
        x = .26 + (index + .5) * col_w
        enter = {} if index == 0 else {"enter": [.12 + .55 * (index - 1) / (len(offsets) - 1),
                                                   .21 + .55 * (index - 1) / (len(offsets) - 1)]}
        add("elapsed", [minute], f"+{minute} min", x, .333, col_w - .012, .089, 20,
            shape="text", **enter)
        for row_index, (name, samples) in enumerate(readings.items()):
            y = .46 + .198 * row_index
            if index == 0:
                add("series", [name], name, .13, y, .23, .09, 23, shape="text")
                add("origin", [name], f"Inicio {origins[name]}", .13, y + .075, .23, .069, 16, shape="text")
            actual_time, measurement = samples.get(minute, (None, None))
            add("reading", [name, minute], "Sin dato" if measurement is None else _printed(measurement),
                x, y, col_w - .014, .10, 20 if measurement is None else 25,
                shape="text" if measurement is None else "box", **enter)
            if actual_time is not None:
                add("clock", [name, minute], actual_time, x, y + .075, col_w - .014, .069, 16,
                    shape="text", **enter)

    pairs = [tuple(samples.get(minute, (None, None))[1] for samples in readings.values()) for minute in offsets]
    result, evidence = _conclusion(offsets, pairs)
    add("result", [], result, .5, .837, .93, .08, 23, shape="text", enter=[.77, .85], active=[.77, 1])
    if evidence:
        add("evidence", [], evidence, .5, .922, .94, .075, 18, shape="text", enter=[.86, .96])
    return {"nodes": nodes, "edges": [], "duration": duration}
