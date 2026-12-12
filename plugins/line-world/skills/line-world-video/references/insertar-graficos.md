# Insertar gráficos en un video

![Ejemplos de rótulos, llamadas y gráficos](../assets/inserts/preview.jpg)

Ejecuta los comandos desde la carpeta `line-world-video`. Usa una carpeta de trabajo externa y nombres nuevos para las salidas. El catálogo incluye datos ficticios. Sustituye los textos, las cifras y las fuentes antes de usarlos en una explicación real.

## Elegir y ajustar una plantilla

```sh
python scripts/inserts.py gallery --output ../mi-proyecto/galeria.html
python scripts/inserts.py init cambio --output ../mi-proyecto/tiempos.json
```

La galería se genera solo con Python 3.11 o posterior. Ábrela en el navegador. **Archivo** permite comprobar la posición sobre una imagen o un fotograma de video local compatible. Si aparecen bandas, usa el JSON editado con `--match-video` para calcular la placa en el encuadre final. Comprueba las caras, las cifras y los subtítulos durante toda la aparición. Si usas una llamada, vuelve a comprobar el punto de destino con el recorte definitivo.

Cambia la esquina del gráfico o haz clic en el detalle exacto para situar la llamada. **Editar datos** ajusta la copia de la plantilla. **Descargar JSON** guarda tus cambios para volver a renderizar. **PNG transparente** guarda el instante visible a 1920 × 1080 o 1080 × 1920 sin el fondo de prueba. El editor trabaja en memoria y pierde los cambios al cerrar la pestaña.

Puedes abrir tus propios datos con `python scripts/inserts.py gallery --input ../mi-proyecto/tiempos.json --output ../mi-proyecto/revision.html`. Para revisar varias capas, usa en `--input` una carpeta que contenga solo sus archivos JSON.

Para comparar la tipografía de las [14 plantillas](../assets/inserts/catalogo.png) con tus propios datos, genera una lámina de revisión. Cada paquete creado con `pack` también incluye `catalogo.png`. La lámina muestra los rótulos recortados en su posición de lectura. Comprueba la ubicación real en la galería.

```sh
uv run --script scripts/inserts.py sheet --input ../mi-proyecto/datos --output ../mi-proyecto/revision.png
```

Con un rótulo inferior, marca **Reservar el 24 % inferior para subtítulos** o añade `"captionSafe": true` al JSON. La opción se conserva al exportar. No modifica los rótulos superiores y no se admite en `llamada`, que depende del punto señalado.

## Elegir por la pregunta que responde

| ID | Uso | Campos editables |
|---|---|---|
| `nombre` | Quién habla | `name`, `role`, `team` |
| `cifra` | Cuánto se midió y en qué condiciones | `icon`, `label`, `value` como texto, `unit`, `detail` |
| `cambio` | Qué cambió entre dos medidas | `label`, `before` y `after` no negativos en la misma `unit` |
| `proporcion` | Cuántos casos cumplen la condición | `label`, `part`, `total`, `unit`. Recuentos enteros y total positivo |
| `tendencia` | Cómo evoluciona el indicador | `label`, `unit`, `axis`, de 2 a 36 `points` como pares de tiempo y valor |
| `etapa` | Qué toca hacer ahora | `index` desde 1, `count` de 2 a 12, `title`, `detail` |
| `recorrido` | Por dónde pasa algo | `label`, de 2 a 4 `nodes` con `icon` y `label` |
| `llamada` | Dónde mirar | `target` como [x, y] desde la esquina superior izquierda, entre 0.03 y 0.97, `label`, `detail` |
| `concepto` | Qué significa el término | `term`, `meaning` |
| `fuente` | De dónde sale la cifra | `source`, `detail` con periodo o alcance |
| `meta` | Cuánto se ha conseguido | `label`, `current` no negativo, `goal` positivo y `unit`. Si se supera la meta, la barra continúa más allá de la marca |
| `categorias` | Cómo se comparan varios grupos | `label`, `unit` y de 2 a 4 `rows` con `label` y `value` no negativo. Mantiene el orden y destaca los máximos positivos |
| `lista` | Qué tareas están completas | `label`, de 2 a 4 textos en `tasks` y `done` con el número de tareas completadas desde el principio |
| `cita` | Qué dijo alguien | `quote` sin comillas, `author` y `role`. Verifica las palabras y la atribución en la fuente original |

Conserva el campo `kind` de cada [ejemplo](../assets/inserts/catalog.json). `duration` admite de 3,5 a 60 segundos. Todas las plantillas salvo la llamada admiten `position` con `top-left`, `top-right`, `bottom-left` o `bottom-right`.

Usa tiempos numéricos crecientes. El gráfico respeta los intervalos desiguales. Un valor `null` deja un hueco marcado con una cruz y el cero se dibuja como dato. Las barras parten de cero y comparten escala. La proporción se calcula a partir de los recuentos. Si el texto excede el espacio disponible, acórtalo o divídelo en dos apariciones.

Los iconos disponibles son `person`, `group`, `package`, `cart`, `search`, `check`, `clock`, `document`, `server`, `database`, `cloud`, `lock`, `bell`, `chart`, `gear`, `book`, `route` y `delivery`.

## Exportar una sola capa

```sh
uv run --script scripts/inserts.py render ../mi-proyecto/tiempos.json --match-video ../mi-proyecto/original.mp4 --caption-safe --duration 4.5 --output ../mi-proyecto/tiempos.mov --report ../mi-proyecto/verificacion.json
python scripts/compose_insert.py --video ../mi-proyecto/original.mp4 --insert ../mi-proyecto/tiempos.mov --at 2.5 --output ../mi-proyecto/final.mp4
```

Con `--match-video` el lienzo y la frecuencia salen del video local. Esto permite trabajar en 1:1, 4:5 o 9:16, incluso a 30000/1001 fps. Omite `--portrait`, `--size` y `--fps` al usar esta opción. Sin archivo de referencia, `render` usa 1920 × 1080 a 24 fps.

Si el móvil guarda la orientación en los metadatos, la placa usa el encuadre de reproducción. Por ejemplo, un original de 1920 × 1080 con rotación de 90° se monta en 1080 × 1920. Con píxeles no cuadrados, el montaje corrige el ancho del original al número par más próximo antes de intercambiar los ejes. Conserva todo el encuadre. Si haces un recorte posterior, vuelve a generar la placa con el archivo recortado.

Elige la esquina con `--position bottom-left` o `--position top-right`, por ejemplo. Los cambios de la línea de comandos conservan el JSON original.

| Si el plano incluye | En la galería | Al exportar | En el JSON |
| --- | --- | --- | --- |
| Subtítulos debajo del rótulo | Subtítulos · 24 % inferior | `--caption-safe` | `"captionSafe": true` |
| Botones de Reels a la derecha | Controles de Reels · 15 % a la derecha | `--reel-safe` | `"reelSafe": true` |

Ambas reservas son opcionales e independientes. Para un Reel con subtítulos, combina `--reel-safe --caption-safe` en `render`. La franja derecha de la galería sirve de guía y queda fuera del PNG. La placa conserva su tamaño siempre que quepa entre los márgenes. Comprueba el encuadre final porque los controles pueden variar entre aplicaciones. Las llamadas siguen el punto indicado en `target` y no admiten estas reservas. Sitúalo sobre el objeto y revisa tanto el recuadro como la línea.

Con `--duration 4.5`, el MOV conserva la animación de entrada y salida y ajusta el tiempo de lectura. Esta animación admite de 3,5 a 60 segundos. Para alinear la entrada con un subtítulo puedes usar su marca SRT directamente, por ejemplo `--at 00:00:02,500`.

Para un borrador de un segundo, elige un rótulo breve. Con `--duration` por debajo de 3,5 segundos, `render` usa la figura completa con fundidos cortos y deja transparentes el primer y el último fotograma. El informe indica `short_fade`. Conserva la duración habitual en el JSON. Para menos de tres fotogramas, usa un PNG.

```sh
uv run --script scripts/inserts.py render nombre --match-video ../mi-proyecto/movil.mov --duration 1 --reel-safe --caption-safe --output ../mi-proyecto/nombre.mov
python scripts/compose_insert.py --video ../mi-proyecto/movil.mov --insert ../mi-proyecto/nombre.mov --at 0f --output ../mi-proyecto/borrador.mp4 --report ../mi-proyecto/borrador.json
```

Para una placa fija o tinta de un color usa un PNG transparente. `--until` indica el primer fotograma sin el gráfico. En este ejemplo la capa aparece desde el fotograma 45 hasta el 89 inclusive.

```sh
uv run --script scripts/inserts.py render ../mi-proyecto/tiempos.json --match-video ../mi-proyecto/original.mp4 --output ../mi-proyecto/tiempos.png
python scripts/compose_insert.py --video ../mi-proyecto/original.mp4 --insert ../mi-proyecto/tiempos.png --at 45f --until 90f --output ../mi-proyecto/placa.mp4
```

Para exportar usa Chromium local, Playwright y Pillow. `uv` resuelve los paquetes del script. Puedes usar Python directamente si ya están instalados. Si hace falta, define `LINE_WORLD_BROWSER` con la ruta del ejecutable. Para MOV y composición instala FFmpeg y FFprobe en el PATH. El MOV usa QuickTime Animation con alfa recto y compresión sin pérdida. El PNG usa la pose estable. Ambos son silenciosos.

## Preparar muchas capas y montar una vez

```sh
uv run --script scripts/inserts.py pack --project ../mi-proyecto/capas --both --size 1080 --fps 24
python scripts/compose_insert.py --video ../mi-proyecto/original.mp4 --timeline ../mi-proyecto/capas/plan-horizontal.json --output ../mi-proyecto/montaje.mp4 --report ../mi-proyecto/montaje.json
```

`pack` prepara todas las plantillas o solo los datos de `--input`. Usa un navegador para todo el lote. Puedes elegir `--size` de 720, 1080 o 2160 y `--fps` de 24, 25, 30, 50 o 60. La opción `--both` genera las dos orientaciones. La galería HTML conserva su salida PNG Full HD. El archivo `manifest.json` registra tamaños, tiempos, hashes y verificaciones de píxeles. Para cambiar un solo gráfico, exporta su JSON editado con `render` a un nombre nuevo y ajusta la ruta del plan.

Si el original es cuadrado, vertical o tiene una frecuencia fraccionaria, usa `pack --project ../mi-proyecto/capas-nativas --match-video ../mi-proyecto/original.mp4`. El lote queda en `original/` y `plan-original.json` usa fotogramas de ese video. Ajusta el plan a la duración y la narración del original.

Las rutas parten de la carpeta del plan. Usa segundos (`2.5`), fracciones (`"5/2"`), reloj (`"00:02.500"`) o fotogramas del original desde cero (`"60f"`). Cada extremo se redondea al siguiente fotograma si cae entre dos. El MOV conserva su duración. Para cada PNG indica el instante absoluto de salida en `until`.

En un original de 15 segundos, esta secuencia intercala un PNG entre dos MOV de cinco y seis segundos.

```json
[
  {"insert": "horizontal/nombre.mov", "at": 0},
  {"insert": "horizontal/fuente.png", "at": "00:05.500", "until": "00:08.000"},
  {"insert": "horizontal/cambio.mov", "at": 8}
]
```

El compositor recibe un MP4 o MOV de frecuencia constante desde el instante cero. Admite rotaciones de 90°, 180° o 270° y produce un cuadro de dimensiones pares con píxeles cuadrados. El informe distingue los datos de origen en `source_picture` de las dimensiones finales en `width` y `height`. Usa una capa cada vez, en orden, sin solapamientos y dentro del video. La relación de aspecto debe coincidir con el encuadre de reproducción o el lienzo final. Admite PNG estático con alfa, incluso indexado, y MOV QuickTime Animation con alfa recto sin audio y orientación ya aplicada.

La salida es MP4 H.264. Se copian las pistas de audio compatibles y se convierten las demás a AAC. Los subtítulos seleccionables `mov_text` de originales MOV o MP4 mantienen sus paquetes, tiempos, idioma y selección predeterminada. Si el MP4 no admite alguna pista de subtítulos, la composición se detiene. El informe registra `start_frame` y `end_frame_exclusive` para comprobar cada corte. Conserva el máster para cualquier revisión posterior.

## Integrar en una escena con JavaScript

Carga la fuente local Space Grotesk y los archivos [insert-icons.js](../assets/runtime/insert-icons.js) y [video-inserts.js](../assets/runtime/video-inserts.js) en ese orden. Reserva un canvas transparente del tamaño del video encima de la escena. Crea el reproductor una vez, después de cargar la fuente. Dibuja en el reloj de la escena.

```js
await document.fonts.load('600 40px "Space Grotesk"');
const player = LineWorldInserts.create(overlayCanvas, spec);
const start = 2.5;
function renderOverlay(seconds) {
  player.draw(seconds - start);
}
```

El canvas se limpia antes y después del intervalo. Puedes saltar directamente a cualquier instante. `player.bounds` expresa [x, y, ancho, alto] de la placa como fracciones del cuadro. La línea de la llamada puede extenderse fuera de la placa. `player.hold` identifica el intervalo estable que se puede reutilizar.
