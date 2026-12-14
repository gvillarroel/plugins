# Explicar arquitectura de software en español

Usa `explain` para convertir una pregunta técnica en un MP4 narrado con diagramas editables, capítulos y subtítulos seleccionables. Los ejemplos muestran un cine, una imprenta y una tienda ficticios. Si trabajas con un sistema real, conserva su vocabulario, la regla aprobada y los límites observados. Anota los supuestos pendientes de validar en `source`.

## Pedir un video en lenguaje natural

> Usa $line-world-video para explicar a producto y desarrollo qué pasa si una solicitud de devolución llega dos veces. Empieza con el fallo visible para la persona. Sigue la solicitud desde el teléfono hasta el servicio y el registro de devoluciones. Muestra quién toma la decisión y cierra con un criterio de aceptación que pueda probar. Usa un minuto aproximadamente, voz en español y subtítulos opcionales. Entrega el MP4 y el guion editable.

Si ya existe una historia de usuario, un diagrama o un contrato de API, adjúntalo. Antes de animar, identifica la fuente de cada condición, el horizonte de tiempo y el punto de observación. Marca los datos inventados como simulación. Si se pide una técnica concreta, una grabación o un formato vertical, conserva ese material y usa la [ruta apropiada](rutas-de-solicitud.md).

## Diseñar la explicación

1. **Haz una pregunta que alguien pueda contestar mal.** Dos personas quieren la misma butaca. Una aplicación acepta una devolución y el mostrador la rechaza. Deja un momento para predecir qué ocurrirá.
2. **Muestra el coste de la ambigüedad.** Haz visible una reserva duplicada o un vencimiento calculado de dos maneras. Presenta una decisión por frase.
3. **Formula una regla observable.** Nombra quién pide, qué se pide, en qué condiciones, qué debe cambiar y qué debe conservarse. Para un requisito de calidad define además unidad, población, ventana, exclusiones y punto de medida.
4. **Sigue una solicitud realista.** Dibuja emisor, receptor, mensaje y respuesta. Delimita la responsabilidad del servicio y del almacenamiento. Conserva el identificador y los colores a lo largo del recorrido. Distingue un mensaje perdido de una operación que nunca ocurrió.
5. **Termina con una comprobación.** Para producto, muestra el resultado visible. Para ingeniería, explica además cómo observarlo en el sistema. Para un umbral prueba el valor anterior, el exacto y el siguiente. En la pregunta de repaso cambia un dato para exigir razonamiento.

Para una historia de 45 a 75 segundos, empieza con 10 a 16 frases breves. La duración final depende de la voz. Si una sola escena necesita dos mecanismos o diez componentes, divídela alrededor de la llamada que conecta ambas partes.

## Elegir un ejemplo de partida

| Identificador | Qué se aprende | En qué fijarse |
| --- | --- | --- |
| [requisitos](../assets/examples/architecture/requisitos.json) | De una petición ambigua a un criterio de aceptación | Dado, cuando, entonces y estado persistente |
| [componentes](../assets/examples/architecture/componentes.json) | Responsabilidades de aplicación, servicio y base | La condición de escritura y las filas afectadas |
| [reintentos](../assets/examples/architecture/reintentos.json) | Repetir una operación con seguridad | Clave, intención, vigencia y resultado anterior |
| [eventos](../assets/examples/architecture/eventos.json) | Guardar un evento junto a un cambio | Transacción, publicación, reintento y duplicados |
| [rendimiento](../assets/examples/architecture/rendimiento.json) | Convertir «rápido» en una promesa medible | Dos muestras con resultados a ambos lados de la meta |
| [capacidad](../assets/examples/architecture/capacidad.json) | Crecimiento y recuperación de una cola | La diferencia entre dejar de acumular y vaciar el atraso |
| [frontera](../assets/examples/architecture/frontera.json) | Acordar el último día permitido | Fecha de referencia y comparación inclusiva |
| [canales](../assets/examples/architecture/canales.json) | Evitar dos versiones de una regla de negocio | Dos canales, un coordinador y dos dependencias |

## Producir un episodio

Ejecuta los comandos desde `skills/line-world-video`. Reemplaza `/ruta/mi-caso` por una carpeta de trabajo externa al plugin. También puedes invocar el script con la ruta completa desde otro directorio.

```sh
python scripts/line_world.py explain --list
python scripts/line_world.py explain --example canales --project /ruta/mi-caso --draft
```

Edita `/ruta/mi-caso/story.json`. Al retomar un proyecto, omite `--example` para mantener las ediciones. Para importar un guion propio por primera vez usa `python scripts/line_world.py explain /ruta/guion.json --project /ruta/mi-caso --draft`.

```sh
python scripts/line_world.py explain --project /ruta/mi-caso --plan
python scripts/line_world.py explain --project /ruta/mi-caso --preview
python scripts/line_world.py explain --project /ruta/mi-caso
```

- `--list`, `--draft` y `--plan` usan Python 3.11 o posterior. El plan revisa la estructura, los cálculos y la paleta.
- Para la voz y la imagen necesitas `uv`, FFmpeg y FFprobe en PATH y Chromium de Playwright. Si hace falta, instala el navegador con `uv run --with playwright python -m playwright install chromium`. En Windows también puedes definir `LINE_WORLD_BROWSER` con la ruta completa a Chrome o Edge. La primera ejecución puede descargar Python 3.13, dependencias y el modelo de voz. El guion se sintetiza localmente.
- `--preview` mide las frases, genera la voz, revisa cada fotograma y crea `index.html` para ensayar con sonido. Lee `script-review.json` y comprueba las frases y las cifras. Si falla una comprobación de geometría, abre `geometry.json` para localizar la escena y el fotograma. Acorta los rótulos antes de reducir la tipografía.
- La ejecución completa produce `video.mp4`. El informe `review.json` debe indicar `ok` y `published` verdaderos y el SHA-256 del MP4 debe coincidir con `candidateSha256`. Revisa el archivo decodificado con sonido, incluyendo el inicio, cada transición y la conclusión. La comprobación técnica no determina si una política es la correcta para tu negocio.
- El proyecto conserva `story.json`, `audio/master.wav`, `audio/captions.srt`, `timing.json` y `attention.json`. Si editas el guion vuelve a renderizar antes de compartir. Una vista previa puede coexistir con el MP4 aprobado anterior.

## Un guion mínimo para otro dominio

Una biblioteca permite renovar un préstamo una vez. Este fragmento completo se puede guardar como `guion.json`. Añade una escena `sequence` para explicar la interacción entre el quiosco y el servicio, o una escena `boundary` para mostrar qué cambia si se agrega una aplicación.

```json
{
  "title": "Una renovación por préstamo",
  "question": "¿Puede un préstamo renovarse por segunda vez?",
  "source": "Política ficticia de biblioteca. El préstamo está vigente y cumple las demás condiciones.",
  "actors": {
    "loan": {"icon":"document","label":"Préstamo","code":"P8"}
  },
  "scenes": [
    {
      "id":"limite","title":"Segunda solicitud","view":"proof","nodes":["loan"],
      "steps":[
        {"say":"Este préstamo ya se renovó una vez.","label":"Dado","value":"Una renovación usada"},
        {"say":"La lectora intenta renovarlo otra vez.","label":"Cuando","value":"Nueva solicitud","sound":"tap"},
        {"say":"La biblioteca rechaza la petición y conserva la fecha de devolución.","label":"Entonces","value":"La fecha sigue igual","sound":"lock","soundAt":0.7}
      ]
    }
  ]
}
```


## Componer otras escenas

Cada actor tiene un identificador estable, `icon` y `label`. Usa `code` solo en ilustraciones con un distintivo, por ejemplo `K7` en una llave. Los identificadores empiezan con una letra minúscula sin acento o un dígito. Admiten también guion y guion bajo. Cada escena tiene `id` único, `title` para el capítulo, `view`, `nodes` en orden visual y `steps`. Cada paso contiene una frase completa en `say`. Las etiquetas son breves y la explicación va en la voz. Los títulos de capítulo se guardan como metadatos.

| Vista | Actores y pasos | Datos por paso y comportamiento |
| --- | --- | --- |
| `spotlight` | 1 actor, 1 paso | `value` destaca un elemento entre muchos. |
| `race` | 3 actores, 1–4 pasos | Dos solicitantes a los lados y un recurso central. `left` y `right` expresan sus estados. `action` puede ser `in`, `out`, `hold`, `conflict` o `result`. Para `result` se necesita `winner` con `left` o `right`. Esta última acción entrega un boleto. |
| `flow` | 3 actores, 1–6 pasos | `edge` vale 0 para la primera conexión y 1 para la segunda. `label` identifica el mensaje, `value` la acción. `reverse` invierte la dirección y `lost` interrumpe el envío. |
| `sequence` | 2 actores, 1–4 pasos | `direction` vale `right` o `left`, `label` identifica el mensaje. Elige como máximo uno de `lost`, `pause` o `receipt`. |
| `proof` | 1 actor, 2–4 pasos | Una fila por pareja `label` y `value`. El `code` de un paso permite mostrar la fecha o el identificador que se prueba. |
| `bundle` | 3 actores, 3 pasos | Dos registros se guardan juntos en el tercer actor. Explica el vínculo, la unidad de trabajo y la confirmación con `label`. |
| `budget` | 0 actores, 3 pasos | Define `sample` con `label`, `total` de 1 a 200, `slow`, `errors` y `target` como porcentaje entero. Los dos recuentos de fallos deben ser disjuntos. Usa `label` para el total, las excepciones y el veredicto exacto `Cumple` o `No cumple`. |
| `queue` | 3 actores, 1–12 pasos | Origen, cola y trabajador. Cada minuto suma `arrivals` y después procesa hasta `capacity` en orden de llegada. Máximo de diez trabajos simultáneos. La escena puede comenzar con `initial` o usar `continue: true` tras otra cola con los mismos actores. |
| `threshold` | 1 actor, 1–12 pasos | En `scale` declara `metric`, `from`, `to`, `limit`, `op`, `pass` y `fail`. Usa de 2 a 13 enteros consecutivos y un operador de `<`, `<=`, `>` o `>=`. Cada paso usa `at`, `label` y un `expect` booleano opcional. El veredicto solo aparece si se especifica `expect`. |
| `boundary` | 5 actores, 1–10 pasos | `scope` nombra el servicio. Ordena dos canales, el coordinador y dos dependencias internas. `edge` 0 y 1 llegan desde los canales. 2 y 3 van hacia las dependencias. Usa `label`, `value`, `reverse` y `lost` como en `flow`. |

Los iconos disponibles son `seat`, `ticket`, `person`, `glasses`, `phone`, `server`, `database`, `clock`, `key`, `envelope`, `tray`, `document`, `browser`, `cloud`, `queue`, `box`, `printer` y `calendar`. Si la estructura real no cabe en una plantilla, usa un diagrama específico con el [flujo de película](pelicula-local.md).

### Color, tiempo y voz

- Usa `"palette":"auto"` para conservar un fondo blanco, tinta oscura y una guía roja `#9e1b32`. Cuando hay tres o más roles simultáneos se activa `colorset2`. Los colores de los actores se mantienen entre escenas. `client` usa azul, `service` morado, `store` granate, `delivery` verde y `rule` naranja. Las etiquetas, las siluetas, los símbolos y la posición comunican la misma distinción. Para fijar una paleta usa `colorset1` o `colorset2`.
- La geometría verifica cada fotograma, el contraste del texto contra su fondo declarado, las colisiones de los rótulos, el tamaño de las flechas y la guía. Revisa la legibilidad del MP4 a la distancia de proyección y en el móvil. El reproductor HTML coloca los subtítulos debajo del dibujo.
- La salida predeterminada es 1920 × 1080 a 30 fps. También se admiten 1280 × 720 y frecuencias enteras de 24, 25, 30, 50 o 60. Usa `width`, `height` y `fps` a nivel de historia. Para unir episodios mantén las mismas dimensiones y frecuencia.
- La voz local predeterminada usa `es_MX-claude-high` con `preset` `neutral`. Se admiten `es_AR-daniela-high`, `deliberate` y `brisk`. Usa `pronunciations` para siglas y palabras que se entiendan mal. El cambio de pronunciación afecta únicamente a la síntesis. Revisa la licencia del modelo si vas a distribuirlo.
- Para usar voz propia, agrega `"recording":"voz.wav"` y, por ejemplo, `"marks":[[0.2,2.8],[3.1,5.7]]` en una escena de dos pasos. Pon el audio junto al JSON. Indica los tiempos reales de las frases en segundos, en orden y sin solapamientos. Admite WAV, FLAC y MP3.
- Usa efectos breves en las acciones que cambian el estado. `sound` admite `tap`, `sent`, `done`, `lock`, `fault` y `punch`. `soundAt` es la fracción del paso desde 0 hasta un valor inferior a 1. Un fallo que aparece al final de una flecha puede usar 0.82. Consulta la [producción de voz y efectos](../../media-use/audio/references/scene-audio.md).

## Entregar una serie

```sh
python scripts/architecture_series.py --projects /ruta/serie --render-missing --output /ruta/serie/Arquitectura.html
uv run --script scripts/architecture_film.py --projects /ruta/serie --output /ruta/serie/Serie.mp4
```

La primera orden crea los episodios que faltan y reúne los ocho ejemplos con sus preguntas en un HTML portátil. Usa los guiones que ya existan en las subcarpetas. Si un video existente no coincide con sus fuentes, vuelve a ejecutar `explain --project` sobre esa carpeta. Omite `--render-missing` para empaquetar únicamente producciones ya verificadas.

La segunda orden une las imágenes sin volver a comprimirlas, monta los másteres originales de voz con precisión de muestra y crea un MP4 con capítulos, un SRT y un informe. Elige un nombre de salida nuevo para conservar entregas anteriores. Para obtener solo un bloque añade `--series assets/examples/architecture/cine.json` o `--series assets/examples/architecture/tienda.json` a esta orden.

Para otra serie copia [serie.json](../assets/examples/architecture/serie.json) y pasa `--series /ruta/seleccion.json` a las dos órdenes. Usa una entrada por carpeta. En el reproductor, `poster` y `review` apuntan a escenas del guion, `topic` clasifica el episodio, `quiz` pregunta, `options` contiene entre dos y cinco opciones, `answer` cuenta desde cero y `why` explica la respuesta. La versión MP4 necesita solamente el título de la colección y los identificadores de los episodios.

## Fundamento técnico de los ejemplos

El cine usa [escenarios de Cucumber](https://cucumber.io/docs/gherkin/reference/) para expresar resultados observables. El ejemplo de escritura condicional supone [PostgreSQL con Read Committed](https://www.postgresql.org/docs/current/transaction-iso.html), una fila identificada por función y butaca y una primera transacción que confirma. Conserva estos supuestos al adaptar la carrera.

El contrato de [reintentos idempotentes](https://aws.amazon.com/builders-library/making-retries-safe-with-idempotent-APIs/) identifica al solicitante y su intención durante la vigencia de la clave. La [bandeja de salida transaccional](https://docs.aws.amazon.com/prescriptive-guidance/latest/cloud-design-patterns/transactional-outbox.html) requiere distinguir la persistencia del evento y su entrega. En la muestra se contempla la entrega repetida.

Las cifras de rendimiento se inventaron para enseñar a [definir un objetivo de servicio](https://sre.google/workbook/implementing-slos/). Los valores de la imprenta y de la tienda pertenecen a sus respectivos ejercicios.
