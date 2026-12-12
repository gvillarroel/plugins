"""Shared, read-only gallery metadata. Selecting an example never opens a file."""
import re
import unicodedata


# Each entry is a complete manifest, including single-shot templates.
ENTRIES = {
    "mar": ("Una tinta", "Mar de puntos", "Un fondo de mar en rojo, con pocos puntos y espacio para texto. Un ciclo completo de doce segundos.", "Fondo · Bucle"),
    "monitor-cuadrado": ("3D", "Del procesador a los datos", "Separa las piezas del procesador y muestra sus lecturas de temperatura. Deja un hueco donde falta una medición.", "Three.js · D3"),
    "cinta-vertical": ("3D", "Recorrido de un paquete", "Sigue el paquete por la cinta y compara el tiempo que pasa en cada etapa.", "Three.js · Diagrama · D3"),
    "tinta": ("Una tinta", "Tres densidades de tinta", "Compara el mismo mar con tres densidades y mide la superficie en rojo antes de comprimir el video.", "Fondo · D3"),
    "flujo": ("Diagramas", "Pasos de un pedido", "Muestra las etapas en el orden en que ocurre cada entrega.", "Proceso"),
    "entradas": ("Diagramas", "Señales de entrada", "Reúne las lecturas de tres sensores en un panel de control.", "Varios orígenes"),
    "evento": ("Diagramas", "Aviso de pago", "Sigue un mismo aviso hasta cada servicio que lo recibe.", "Varios destinos"),
    "jerarquia": ("Diagramas", "Red de sensores", "Relaciona cada dispositivo con su punto de acceso y con el equipo central.", "Jerarquía"),
    "grupos": ("Diagramas", "Equipos y tareas", "Agrupa las tareas por equipo para mostrar quién hace cada parte del trabajo.", "Grupos"),
    "mensajes": ("Diagramas", "Confirmar una reserva", "Sigue el intercambio de mensajes entre un cliente y un hotel.", "Conversación"),
    "estados": ("Diagramas", "Estado de los servicios", "Compara el inicio y el cierre del turno. Mantén cada servicio en su propia fila.", "Antes y después"),
    "carga": ("Datos", "Tiempo por etapa", "Destaca la etapa que consume más minutos por pedido.", "Barras"),
    "mejora": ("Datos", "Cambio por etapa", "Compara cada tiempo antes y después de una reorganización del almacén.", "D3 · Pares"),
    "tasas": ("Datos", "Entregas por ruta", "Compara dos porcentajes sin perder de vista el número de entregas de cada ruta.", "D3 · Proporciones"),
    "conjunto": ("Datos", "Porcentaje conjunto", "Suma los casos y sus bases para explicar por qué el porcentaje conjunto puede diferir del promedio simple.", "D3 · Recuentos"),
    "tendencia": ("Datos", "Pedidos en espera", "Muestra cómo cambia la cola. Distingue los momentos sin pedidos de los momentos sin medición.", "D3 · Serie temporal"),
    "rango": ("Datos", "Ventana de entrega", "Acota el intervalo de entrega con cada nueva estimación.", "Intervalos"),
    "trayectoria": ("Datos", "Movimiento de una grúa", "Relaciona el recorrido del gancho con su altura en cada instante.", "Trayectoria"),
}


def example_kind(key):
    return {"mar":"artwork", "tinta":"measured"}.get(key,"illustrative")


def example_request(key):
    _,title,note,_ = ENTRIES[key]
    if key=="mar":
        note="Crea un fondo de mar animado con pocos puntos en el rojo de colorset1. Deja espacio para texto y haz que el ciclo dure 12 segundos."
    elif key=="monitor-cuadrado":
        note="Haz un video cuadrado de 14 segundos. Empieza con el despiece 3D y después muestra las temperaturas en D3. Deja un hueco donde falte una medición."
    elif key=="cinta-vertical":
        note="Sigue el paquete en 3D, muestra el recorrido en un diagrama y compara el tiempo por etapa. Quiero un video vertical de 16 segundos."
    if example_kind(key)=="illustrative":
        note+=" Usa los datos adjuntos en lugar de los del ejemplo."
    return f"Usa el ejemplo «{title}» de la galería. {note}"


def _fold(text):
    return " ".join("".join(c for c in unicodedata.normalize("NFD",text.casefold())
                           if not unicodedata.combining(c)).split())


# Require an explicit leading instruction. A title, file, negation or unquoted
# mention of a theme must never select a template or supply an argument.
_NAMED = re.compile(
    r"""^\s*(?:usa(?:r)? (?:el )?(?:ejemplo|modelo)|usa(?:r)? (?:la )?plantilla|"""
    r"""use (?:the )?(?:gallery )?(?:example|template))\s+["“«']([^"”»'\n]{1,96})["”»']"""
    r"""(?:\s+de la galer[ií]a)?(?=$|[.,:!\s])[,.:!\s]*""",re.I)


def named_example(text):
    match=_NAMED.match(text)
    if match:
        label=_fold(match[1])
        for key,(_,title,_,_) in ENTRIES.items():
            if label in (key,_fold(title)):
                return key,text[match.end():]
    return None,text
