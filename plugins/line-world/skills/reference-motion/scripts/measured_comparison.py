"""Bind observed counts and paired measurements to marks on a common scale."""
from fractions import Fraction

from recommend_motion import MISSING, common_unit, measurement_value, number_value


def measured_chart(rows, fields, request, relation):
    pooled = relation == "pooled-rate"
    rate = pooled or relation == "rate-comparison"
    roles = ("category", "numerator", "denominator") if rate else ("item", "before", "after")
    columns = [fields[role] for role in roles]
    if len(set(columns)) != 3 or not 2 <= len(rows) <= 8:
        raise ValueError("Asigna tres columnas distintas y de dos a ocho entidades por plano.")
    units = [row.get(fields["unit"]) for row in rows] if "unit" in fields else []
    if "unit" in request:
        units.append(request["unit"])
    # Counts may omit a unit. When supplied, every row and the brief must agree.
    unit = common_unit(units, required=not rate)
    source_locale = request.get("sourceLocale")
    chart = dict(kind="comparison", encoding=relation, locale=request.get("locale", "es-ES"),
                 unit="%" if rate else unit,
                 duration=max(2, request.get("duration", 6)), records=[])
    if request.get("title"):
        chart["title"] = request["title"]
    if pooled:
        chart["duration"] = request.get("duration", 8)
        if chart["duration"] < 6:
            raise ValueError("Reserva al menos seis segundos para leer los grupos, sus sumas y el porcentaje conjunto.")
        if request.get("focus"):
            raise ValueError("La proporción conjunta utiliza todos los grupos. Omite focus para mostrar sus sumas.")
    names = set()
    for i, row in enumerate(rows, 1):
        name = row.get(columns[0])
        if not isinstance(name, str) or not name.strip() or name.strip() in names:
            raise ValueError("Cada fila necesita una identidad única.")
        names.add(name.strip())
        record = dict(id=f"r{i}", label=name.strip())
        for role, column in zip(roles[1:], columns[1:]):
            if column not in row:
                raise ValueError(f"Falta la columna {column} en la fila {i}.")
            raw = row[column]
            missing = raw is None or isinstance(raw, str) and raw.strip().casefold() in MISSING
            value = None if missing else (number_value(raw, source_locale) if rate else
                                          measurement_value(raw, chart["unit"], source_locale))
            if not missing and (value is None or abs(value) > 1e9):
                raise ValueError(f"Medida inválida en {column}, fila {i}.")
            record[role] = value
        if rate:
            part, total = record["numerator"], record["denominator"]
            if pooled and (part is None or total is None):
                raise ValueError("Para calcular la proporción conjunta hacen falta los dos recuentos de cada grupo.")
            if any(n is not None and (n < 0 or int(n) != n) for n in (part, total)) or (
                    part is not None and total is not None and part > total):
                raise ValueError("Una frecuencia de casos necesita recuentos enteros y una parte contenida en su base.")
            # Match the D3 producer: round the exact ratio once, including half-cent ties.
            record["value"] = (float(round(Fraction(100 * int(part), int(total)), 2))
                               if part is not None and total else None)
        else:
            record["value"] = record["after"]
        if record["label"] == request.get("focus"):
            chart["focus"] = record["id"]
        chart["records"].append(record)
    if "focus" in request and "focus" not in chart:
        raise ValueError("La entidad destacada debe existir en la fuente.")
    return chart
