# Elegir el flujo desde una solicitud

Desde la carpeta de vídeo, pasa una solicitud completa entre comillas.

```sh
python scripts/line_world.py route "Toma del segundo 3 al 9 de entrevista.mp4, vertical, con la voz original"
python scripts/line_world.py route "Empieza con apertura.mov y después muestra una gráfica de mediciones.csv"
python scripts/line_world.py route "Exporta film.json en 16:9, 9:16 y 1:1"
python scripts/line_world.py route "Usa el ejemplo «Red de sensores» de la galería. Agrupa los equipos según la tabla adjunta."
python scripts/line_world.py route "Vídeo con portada.png y visita.jpg, 4 segundos por foto, luego paseo.mp4 con sonido original"
python scripts/line_world.py route "Mar animado a una tinta, con pocos puntos, 9:16, 6 segundos a 30 fps. Sin sol ni aves"
python scripts/line_world.py route "La Gioconda solo en la intro. Después, gráfica D3 de ventas.csv con narración de voz.wav y subtítulos quemados de voz.srt"
python scripts/line_world.py route "Superpón una gráfica de cifras.csv sobre clip.mp4 en el segundo 3. Respeta los subtítulos del Reel"
```

También se puede llamar a `route(text)` desde [request_route.py](../scripts/request_route.py). El asesor identifica expresiones en español e inglés. Produce JSON en memoria. No abre archivos, descarga enlaces, crea proyectos ni ejecuta las sugerencias. Detecta menciones de adjuntos, pero no puede comprobar que existan. Antes de preguntar, revisa el material disponible y el contexto de la conversación.

## Leer la respuesta

| Campo | Cómo usarlo |
| --- | --- |
| `status` | `ready` indica que se identificó una ruta. `needs-input` señala material o una decisión pendiente. `review` señala un paso manual o un formato que requiere revisión. |
| `producer`, `workflow`, `scope` | Identifican el primer paso. En una solicitud compuesta, cada paso conserva su propio alcance. |
| `options` | Preferencias detectadas. Transfiere solo campos admitidos por el productor. Las dimensiones se expresan en píxeles. `totalDuration` está en segundos. |
| `steps` | Cada paso incluye `argv`, una plantilla de argumentos o `null` para una intervención manual. Respeta los pasos intermedios de edición, sincronización y control. |
| `missing`, `question` | Identificadores de entradas por resolver y una sola pregunta para la primera. Si ya tienes la respuesta, úsala. |
| `warnings` | Revisa estas advertencias incluso si también falta material. No lances una cadena de comandos a ciegas. |

Los argumentos entre llaves representan archivos, directorios o tiempos por resolver. Asigna un directorio distinto por productor fuera del plugin. Usa el proyecto original para una revisión parcial. Sustituye los marcadores como argumentos individuales, sin intérprete de comandos. Conserva los textos del usuario en datos editables, incluso si contienen comillas o caracteres especiales. No uses un título como nombre de archivo.

## Requerimientos y componentes

La ruta `technical-explainer` propone un guion de arquitectura en español. `adapt-architecture` pide al autor sustituir el ejemplo, sus cifras y sus supuestos por el caso solicitado. En una demostración del propio ejemplo se puede conservar el caso ficticio. `recompose-architecture` marca un formato que necesita otro encuadre. Las plantillas de `explain` se componen en 16:9 a 720p o 1080p. Revisa la [guía de arquitectura](arquitectura-de-software.md) antes de producir la voz. Para una aplicación existente, conserva los nombres, dependencias y reglas que indique la fuente.

Si se combinan requisitos y componentes, revisa también `options.relatedExamples`. Por ejemplo, el primer guion puede plantear el criterio y el segundo mostrar el mapa del servicio o la secuencia de mensajes que lo hace posible.

## Partir de un ejemplo de la galería

Para seleccionar una plantilla, empieza por `Usa el ejemplo «nombre»` o `Use the template "ID"`. Se admiten los nombres visibles y los identificadores de `video_gallery.py --list`. El paso `gallery-example` prepara [una copia editable](pelicula-local.md#elegir-un-ejemplo-editable). En `adapt-example`, revisa el resto de la solicitud, cambia el contenido y aplica el formato antes de seguir. Si la solicitud menciona un proyecto existente, un clip o una superposición, `example-reference-only` conserva el ejemplo como referencia visual.

El campo `options.exampleData` distingue `illustrative` para las cifras y relaciones de demostración, `measured` para los recuentos de tinta de las animaciones y `artwork` para el fondo de mar.

## Distinguir un corte de una superposición

Si se piden varias copias del mismo video, usa [un manifiesto para todos los tamaños](pelicula-local.md#entregar-el-mismo-montaje-en-varios-formatos). El campo `options.formats` se traduce en argumentos `--formats` del comando `film`. En «pasa de 16:9 a 9:16» el primer tamaño describe la fuente y se entrega una sola copia vertical. Comprueba el encuadre antes de recortar.

- **Un clip local** usa `from-brief` con un JSON que contiene `clip`, la ruta local de la toma original. Añade `start` y `totalDuration` en segundos cuando se pida un corte. «Del segundo 3 al 9» se traduce en `start: 3` y `totalDuration: 6`.
- **Una foto como plano de vídeo** usa `from-brief` para un plano y [`film`](pelicula-local.md) para varios. Repite `options.still` en cada plano de foto y sustituye `{image}` por la ruta correspondiente. «4 segundos por foto» produce `perStillDuration: 4` como indicación del asesor. Transfiere ese valor a `totalDuration` de cada plano y omite `perStillDuration` del manifiesto.
- **Una foto sobre la toma** usa `compose-insert` con un PNG y tiempos de entrada y salida. Si aparece `prepare-png`, prepara primero la capa en PNG a partir del JPEG o WebP. Una imagen suelta para un deck sigue el flujo de imágenes o capas.
- **Un clip seguido de una gráfica** usa `film` y un único `film.json`. Respeta el orden solicitado en `shots`. Un plano de mar animado puede ir en el mismo manifiesto. Un gráfico compatible puede ser un objeto de datos o una referencia a su JSON.
- **Una gráfica sobre la toma** usa `insert` y `compose-insert`. Si la solicitud solo enumera el vídeo y la gráfica, resuelve la pregunta `placement` antes de decidir dónde ponerla.

Este ejemplo abre con el despiece de un procesador, muestra el mar durante un segundo, conserva una toma de seis segundos y cierra con el gráfico. Sustituye los nombres por fuentes locales reales.

```json
{
  "width": 1920, "height": 1080, "fps": 24,
  "shots": [
    {"three": {"scene": "processor"}, "totalDuration": 6, "colorset": "auto"},
    {"ocean": {"density": "sparse", "ink": "#9e1b32"}, "totalDuration": 1},
    {"clip": "entrevista.mp4", "start": 3, "totalDuration": 6, "fit": "contain", "audio": "keep"},
    "comparacion.json"
  ]
}
```

Usa `three` para `processor` o `conveyor` cuando el mecanismo sea un plano de un montaje. El modelo va sin texto por defecto. Si se piden, coloca tres rótulos breves en `three.labels` en orden de modelo. `colorset` y `totalDuration` pertenecen a ese plano. Los formatos compatibles son 16:9, 9:16 y 1:1 con lado corto de 360, 720, 1080 o 2160 píxeles, 24, 25, 30, 50 o 60 fps y duración de 2 a 60 segundos. Para un modelo aislado conserva el comando de Three.js.

Aplica `fit`, `audio` y `start` solo a la toma correspondiente. `contain` conserva el encuadre y `cover` llena el lienzo mediante recorte. Mantén `keep` para preservar la pista original o usa `mute` si se pide silencio. La vista previa local es muda. Confirma el audio en el MP4 final y ajusta el SRT al intervalo recortado. Si se solicita una duración para el montaje completo, usa el `totalDuration` del manifiesto y verifica el reparto con `--plan`.

## Resolver las solicitudes más frecuentes

| Solicitud | Qué preparar y comprobar |
| --- | --- |
| Mar animado, pocos puntos | [Océano](one-bit-sea.md) con `sparse`. El rojo de colorset1 es `#9e1b32`. La tinta automática conserva el contraste con el fondo. MOV aporta transparencia y MP4 incluye el papel. Comprueba el reinicio del bucle. |
| Mar fijo para el deck, un objeto o La Gioconda en la apertura | [Capa independiente](documentary-images.md#one-bit-artwork) con alcance `deck`, `element`, `scene` o `intro`. Para una obra concreta, utiliza el archivo de origen. La escena `gioconda` es una interpretación local. Corta la capa al salir de la intro y conserva el resto del diseño. |
| Gráfico, fechas o comparación | [D3](../../line-world-d3/SKILL.md). Convierte las filas originales a `{data}` con unidades y fechas. Distingue ceros de lecturas ausentes. Para un cambio, edita el JSON del proyecto existente antes de `update`. |
| Mecanismo en 3D | [Three.js](../../line-world-threejs/SKILL.md). Procesador y cinta transportadora disponen de escenas. Admite formato horizontal, vertical o cuadrado, `--duration` y `--no-labels`. Para una escena editada conserva `{scene.json}`. Un mecanismo distinto requiere una escena propia. |
| Diagrama desde datos | [Primer plano](primer-plano.md). Arma `{brief}` con entidades, relaciones, medidas y tiempos. Comprueba `--plan` antes de generar. En un plano narrado, incorpora la grabación y sus tiempos en `narration`. |
| Gráfica sobre metraje o rótulo reutilizable | [Insertos](insertar-graficos.md). Edita `{insert.json}`, usa `--match-video` con la toma real y verifica las zonas libres para subtítulos y controles de Reel. Para PNG establece el final exclusivo `{end}`. Si aparece `chart-needs-alpha`, prepara una capa transparente antes de componer. El MP4 de D3 es opaco. |
| Narración y subtítulos | [Montaje narrado](narrated-production.md). Prepara `{narrated.json}` con el audio, sus tiempos y el SRT. Comprueba la mezcla y la pista de texto. Quema subtítulos solo si se piden de forma visible permanente. `avoid-caption-track` indica que el encargo excluye la pista que crea ese montaje. |
| Revisión de un corte | [Película local](pelicula-local.md). Modifica solo la toma solicitada en el manifiesto original. Comprueba el plan de reutilización y la vista previa antes de exportar. Si el proyecto usa `story.json`, inspecciona el objeto y comprueba el [parche de edición](incremental-editing.md) antes de aplicarlo. Para comentarios sobre el MP4 usa [notas por fotograma](frame-notes.md). |
| Recorrido web o artículo | Prepara las [capturas del sitio](website-tours.md) o las [páginas originales del PDF](paper-tours.md) y después `{story}`. Verifica el texto, las cifras y el origen en cada recorte. |

En D3 y Three.js deja `colorset` en `auto` salvo que se pida una paleta fija. Empieza con colorset1 y recurre a colorset2 cuando mejore la legibilidad. Revisa `paletteDecision`. En categorías de colorset1 el orden es rojo, 900, 100, 800, 200, 700, 300, 600, 400, 500. Evita extender esa secuencia a una escala cuantitativa ordenada.

Solo se recoge `title` si aparece un texto explícito entre comillas junto a «título» o «title». `locale` indica el idioma solicitado para la entrega y `sourceLocale` identifica el formato de los datos de origen cuando se distingue expresamente. Revisa el alcance de cada tiempo, idioma y título en solicitudes de varias escenas. Si se piden varias duraciones, resuélvelas por escena antes de asignar una duración al montaje. Ningún estado sustituye la revisión de los archivos obtenidos.
