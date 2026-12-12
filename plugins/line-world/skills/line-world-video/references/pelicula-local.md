# Montar clips, diagramas, gráficos y escenas 3D

Empieza por la pregunta que el público debe poder contestar. En la [galería](../assets/kit-gallery.jpg) se ve el fotograma final de cada plantilla. Si dos vistas permiten responder la pregunta, basta con dos planos. Mantén el mismo nombre, posición relativa y unidad para cada entidad. Introduce cada movimiento cuando ayude a entender un cambio.

## Elegir un ejemplo editable

Para revisar todos los ejemplos en movimiento, genera la galería sin conexión. Incluye los 14 planos individuales y las cuatro películas de esta sección. Cada entrada permite descargar el MP4 verificado o el manifiesto que lo generó. Solo se usa material de los ejemplos del plugin. Cambia el nombre del HTML si ya existe y conserva la carpeta de trabajo para volver a usar los planos verificados.

```sh
python scripts/video_gallery.py --list
python scripts/video_gallery.py --project /ruta/a/galeria --output /ruta/a/Galeria.html
python scripts/video_gallery.py --project /ruta/a/galeria --only mar monitor-cuadrado flujo --output /ruta/a/Seleccion.html
```

Abre el HTML en el navegador. Filtra por técnica o busca el término que describe la escena. Usa las flechas para avanzar o retroceder un fotograma con la vista de reproducción activa. Para adaptar la película, guarda la plantilla como `film.json` en una carpeta propia.

En **Cómo pedir un video parecido** puedes copiar una solicitud que identifica la plantilla por su nombre. Adjunta tus datos si la escena requiere mediciones o relaciones. También puedes empezar directamente con el identificador de `--list`. Por ejemplo, el proyecto siguiente contiene el mismo montaje que la descarga de «Del procesador a los datos».

```sh
python scripts/line_world.py kit --example monitor-cuadrado --project /ruta/a/temperaturas
python scripts/line_world.py film --project /ruta/a/temperaturas --plan
```

El comando `kit --example` crea un único `film.json` en una carpeta nueva o vacía. En este ejemplo, cambia la lista `rows`, el campo `unit` y la referencia `threshold` del segundo plano. Quita la referencia si no existe una meta. Conserva los tiempos sin lectura como `null`. Verifica la duración y el formato antes de exportar.

Desde la carpeta `line-world-video`, ejecuta estos comandos con Python 3.11 o posterior. Usa una carpeta de salida fuera del plugin. Para editar el ejemplo, copia el JSON a esa carpeta como `film.json` y omite la ruta del manifiesto en los tres comandos.

```sh
python scripts/line_world.py film assets/examples/films/cinta-vertical.json --project /ruta/a/prueba-cinta --plan
python scripts/line_world.py film assets/examples/films/cinta-vertical.json --project /ruta/a/prueba-cinta --preview
python scripts/line_world.py film assets/examples/films/cinta-vertical.json --project /ruta/a/prueba-cinta
```

| Encargo | Archivo | Decisión de montaje |
| --- | --- | --- |
| Fondo de mar con pocos puntos | [mar.json](../assets/examples/films/mar.json) | 12 s en bucle, 1920 × 1080. El cielo queda libre para el contenido de la presentación. |
| Mostrar cuánta tinta usa cada versión | [tinta.json](../assets/examples/films/tinta.json) | Tres ciclos de 4 s y una comparación de 6 s. Las cifras proceden de los dibujos originales. |
| Explicar una cinta en un video vertical | [cinta-vertical.json](../assets/examples/films/cinta-vertical.json) | 16 s. El modelo 3D, el flujo y las barras conservan los nombres de las tres etapas. Los tiempos son ilustrativos. |
| Pasar del procesador a sus mediciones | [monitor-cuadrado.json](../assets/examples/films/monitor-cuadrado.json) | 14 s. Una lectura ausente separa los dos tramos. Las temperaturas y la referencia son ficticias. |

En el ejemplo de la tinta, cada ciclo tiene 120 máscaras de 640 × 360 celdas. Se cuentan las celdas activas antes de comprimir y se divide entre 27 648 000. Los recuentos son 1 015 128, 1 525 341 y 2 486 524. Si cambias el dibujo, el tamaño de celda o el reloj, vuelve a calcular los porcentajes. En los ejemplos técnicos, reemplaza las mediciones por las de la fuente.

## Formato, tiempo y composición

Cuando importe el formato, indica `width` y `height` juntos y un único `fps` en la raíz. Las dimensiones admiten enteros pares de 320 a 4096 y la frecuencia, enteros de 12 a 60. La opción predeterminada es 1280 × 720 a 24 fps. Para un móvil empieza en 1080 × 1920 a 30 fps. Si incluyes un plano 3D, usa las combinaciones de la tabla siguiente.

Un `totalDuration` en la raíz fija la duración de toda la película en segundos, redondeada hacia arriba al fotograma siguiente si hace falta. En un plano incluye su animación y la pausa de lectura. El campo `duration` conserva el significado propio del productor. La película reserva los tiempos de los clips, las locuciones, los planos de duración fija, las escenas 3D y el mar. Reparte el resto entre los planos ajustables. Si el material no cabe, revisa el mínimo que indica `--plan`, divide el encargo o reduce el contenido.

| Plano en `shots` | Opciones |
| --- | --- |
| `{"clip":"entrevista.mov","start":3,"totalDuration":6}` | Del segundo 3 al 9. Admite MP4, MOV, M4V, WebM o MKV local con un video y como máximo una pista de audio, sin otras pistas. `fit` usa `contain` para conservar todo el encuadre o `cover` para llenarlo con recorte central. `audio` admite `keep` o `mute`. Se conserva el sonido de forma predeterminada. |
| `{"still":{"source":"portada.png"},"totalDuration":4}` | Fotografía o diapositiva local JPG, PNG o WebP estático. Conserva su color y encuadre sobre fondo blanco. Usa `fit: "cover"` dentro de `still` para recortar o `style: "one-bit"` solo si se pidió el tratamiento a una tinta. |
| `{"still":{"scene":"gioconda"},"totalDuration":3}` | Interpretación de la Gioconda generada con IA, incluida para uso local. Se muestra a una tinta durante ese plano. Para el mar ilustrado fijo existe `scene: "sea"`. |
| `{"ocean":{},"totalDuration":8}` | Mar de pocos puntos en rojo `#9e1b32` sobre blanco. En `ocean` admite `density` con `sparse`, `medium` o `rich`, `sun` con `left`, `right` o `none`, y opciones como `birds`, `lighthouse`, `seed`, `cell` y `horizon`. Un ciclo por plano. |
| `{"three":{"scene":"processor"},"totalDuration":6}` | Admite `processor` o `conveyor`, de 2 a 60 s, en 16:9, 9:16 o 1:1. Lado corto de 360, 720, 1080 o 2160 px. Frecuencias de 24, 25, 30, 50 o 60 fps. Omite `labels` para dejarlo limpio o proporciona tres rótulos en `three`. |
| `{"concepts":["Entrada","Lector","Salida"],"conceptRelation":"sequence"}` | Diagrama editable. Conserva la secuencia y el nombre de cada entidad. |
| `"mediciones.json"` | Solicitud externa relativa al manifiesto. Sus archivos de datos y voz se resuelven desde la carpeta de la propia solicitud. |

Mezcla objetos y nombres de archivo en la misma lista. Cada entrada representa un corte. Para limitar el mar a la introducción y mantener el audio del clip siguiente, guarda esto como `film.json` al lado de `entrevista.mov`.

```json
{
  "width": 1080, "height": 1920, "fps": 30,
  "shots": [
    {"ocean": {"sun": "none"}, "totalDuration": 4},
    {"clip": "entrevista.mov", "start": 3, "totalDuration": 6, "fit": "contain"}
  ]
}
```

## Gráficos y planos 3D

En D3 y Three.js, omite `colorset` o usa `"colorset": "auto"`. El productor elige `colorset1` y pasa a `colorset2` si permite separar mejor las marcas. Para fijar una paleta escribe su nombre en el JSON. La elección queda registrada en `paletteDecision` y se mantiene durante todo el plano.

En una serie temporal como [tendencia](../assets/kits/tendencia.json), añade `"threshold": {"label": "Meta", "value": 8}` solo si existe una meta en la misma unidad. Si la serie toca o cruza la meta, se distinguen la curva, la referencia y el avance. Un hueco entre mediciones no crea un cruce.

Para superponer un mecanismo al metraje, exporta un MOV transparente desde [Three.js](../../line-world-threejs/SKILL.md) y colócalo con [el compositor de insertos](insertar-graficos.md). En un corte de tipo `clip`, `still`, `ocean` o `three`, el campo `title` sirve para la navegación de la vista previa. Para títulos visibles en los gráficos, usa `title` solo cuando se soliciten.

En los planos de datos, `sourceLocale` describe los números de la fuente, mientras que `locale` elige la presentación de los números y los textos generados. Por ejemplo, una fuente `es-ES` con `"1.234,5"` puede mostrarse en `en-US`. Conserva las etiquetas y unidades originales. Cuando falte una medición, registra `null`. Un cero se guarda como `0`.

## Entregar el mismo montaje en varios formatos

Usa `--formats` cuando se pidan varias copias del mismo montaje. Indica el tamaño en el manifiesto principal y deja que los planos hereden las dimensiones. El comando respeta los archivos originales y vuelve a componer cada escena desde sus fuentes con el mismo reloj, los mismos cortes y el mismo audio de entrada.

```sh
python scripts/line_world.py film --project /ruta/a/pedidos --formats 16:9 9:16 1:1 --plan
python scripts/line_world.py film --project /ruta/a/pedidos --formats 16:9 9:16 1:1 --preview
python scripts/line_world.py film --project /ruta/a/pedidos --formats 16:9 9:16 1:1
```

Las abreviaturas `16:9`, `9:16`, `1:1` y `4:5` corresponden a 1920 × 1080, 1080 × 1920, 1080 × 1080 y 1080 × 1350. También puedes escribir `--formats 1280x720 720x1280 720x720`. Cada resultado de `formats` conserva su propia vista previa, recibo y caché en la subcarpeta de su tamaño. Comprueba la composición de cada encuadre.

El comando valida los formatos antes de exportar. Una escena Three.js requiere una de las tres proporciones compatibles. Si un plano individual lleva dimensiones explícitas incompatibles, mueve la configuración de tamaño al manifiesto principal. Las tablas se conservan al cambiar el formato. Si una cifra mide el propio dibujo y cambia con el encuadre, como en `tinta.json`, vuelve a medirla y usa un manifiesto propio para ese tamaño.

## Una tabla para toda la explicación

Desde `line-world-video`, usa Python 3.11 o superior. Sustituye `/ruta/a/pedidos` por una carpeta nueva fuera del plugin. Solo se necesita crear el proyecto una vez.

```sh
python scripts/line_world.py kit --sequence process --project /ruta/a/pedidos
python scripts/line_world.py film --project /ruta/a/pedidos --plan
python scripts/line_world.py film --project /ruta/a/pedidos --preview
python scripts/line_world.py film --project /ruta/a/pedidos
```

El ejemplo usa datos ficticios. Antes de producir el video del usuario, sustituye los títulos, las filas, la unidad y la entidad destacada en `pedidos/film.json`. Elimina `focus` si no hace falta destacar un caso. Si ya tienes una tabla local, reemplaza `rows` por `"data": "medidas.csv"` o la ruta de un JSON de registros. Las rutas se resuelven desde el archivo que las contiene.

| Secuencia | Datos en orden de lectura | Qué se muestra |
| --- | --- | --- |
| `process` | De dos a cinco etapas distintas con `item`, `before` y `after` y una `unit` común | El recorrido en orden de filas, las medidas iniciales y después los pares sobre un eje común. Al cambiar solo `after`, se conserva la imagen de los dos primeros planos. |
| `rates` | De dos a ocho grupos con `category` y dos recuentos enteros, `numerator` y `denominator` | Las proporciones individuales y el cálculo conjunto con los recuentos originales. Combina únicamente grupos disjuntos con la misma definición de éxito. |

Omite `titles` para una película sin encabezados. Si quieres títulos, asigna una lista en orden de plano con tres entradas para `process` o dos para `rates`. Usa `null` para dejar un plano sin título.

Para explicar dónde se ahorró tiempo, recorre las etapas, localiza la espera más larga y mantén su nombre durante la comparación. Para explicar una proporción, muestra las bases. En el ejemplo, 48 de 60 y 36 de 40 suman 84 de 100. Promediar los porcentajes de las dos rutas daría 85 %. Deja que se lean las dos operaciones.

## Elegir y ordenar planos individuales

```sh
python scripts/line_world.py kit --kits evento mensajes --project /ruta/a/reserva
```

Usa los [identificadores de la galería](../assets/kits/README.md). El comando prepara copias numeradas de solicitudes independientes. Adáptalas al mismo tema y edita la lista `shots` en `film.json`. Si ya tienes solicitudes compatibles con `from-brief`, puedes escribir directamente un archivo como este.

```json
{"shots": ["mecanismo.json", "mediciones.json", "resultado.json"]}
```

Cada solicitud puede tener una tabla propia o una [grabación local con menciones medidas](../../reference-motion/references/poses-y-menciones.md). Mide las menciones sobre el audio real. Si cambian las palabras o sus tiempos, corrige las marcas. Usa los planos individuales para añadir voz o ajustar la duración de una escena. Cuando se necesita una composición personalizada, resuelve la indicación del director antes de exportar. Una derivación pendiente no se sustituye por un plano vacío.

## Revisar y exportar con el menor trabajo posible

| Modo de `film` | Qué comprobar |
| --- | --- |
| `--plan` | Valida los datos y el reloj antes de abrir el navegador. `frames` indica la duración total en fotogramas. `renders` y `render_frames` cuentan los planos distintos que faltan y su duración, incluidas las pausas. Revisa `paletteDecision` para D3 y Three.js, y `ink` para el mar. La duración real de las locuciones se comprueba al exportar. |
| `--preview` | Abre la ruta `preview` en el navegador local. Espacio pausa y las flechas recorren fotogramas. Los diagramas, D3 y Three.js se dibujan en el HTML. Los clips, las imágenes fijas y el mar generan fragmentos sin audio en `previews/media`. Conserva esa carpeta junto al HTML. Comprueba el sonido en el MP4 final. |
| Sin opción adicional | Exporta en H.264. Según el plano, se usan uv, Chromium, FFmpeg y FFprobe. La primera instalación de dependencias puede necesitar conexión. Se comprueban el orden, los tiempos y los fotogramas decodificados. En un montaje con sonido, el audio se alinea a 48 kHz y se codifica en AAC. La imagen se copia durante el montaje. |

Repite el comando en la misma carpeta. Los archivos de autoría son el manifiesto, las solicitudes numeradas y sus fuentes. En `shots` se guardan los planos verificados y en `edits` cada montaje. Si cambias una grabación conservando los mismos tiempos, se reutiliza la imagen. Si mueves un plano, se rehace solo el montaje. Una pausa durante el trabajo conserva los planos ya terminados. Los archivos modificados o incompletos se conservan y quedan fuera de la reutilización.

Comprueba `delivery` antes de entregar. Para `rendered`, abre `movie` y conserva `receipt` junto a las fuentes. En el recibo, cada plano ocupa desde `start_frame` hasta el fotograma anterior a `end_frame`. Los identificadores `picture` y `clip` corresponden a subcarpetas de `shots`. Compara el resultado con los datos originales, escucha los cortes y mira la pausa final a tamaño de reproducción. Comprueba que se distinguen un cero medido y una observación ausente.
