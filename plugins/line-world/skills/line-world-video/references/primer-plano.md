# Del encargo al primer MP4

Copia el JSON que encaje con la pregunta a tu carpeta de trabajo. Guárdalo como `solicitud.json`, sustituye las filas por los hechos del guion y conserva la solicitud junto al vídeo.

- **Porcentaje conjunto.** Pon una fila por grupo disjunto con `category`, `numerator` y `denominator`. Con `intent: "pooled-rate"`, el productor muestra los dos sumandos o más, calcula el porcentaje conjunto y, cuando todas las bases son positivas, lo compara con la media simple de los porcentajes. [Ejemplo de proporción](../assets/examples/briefs/proporcion.json)
- **Traslado entre dos lugares.** Pon una fila por pieza con `item`, `shape`, `before` y `after`. Repite el lugar en las dos últimas columnas cuando la pieza se queda. Caben de una a cuatro piezas. Las siluetas disponibles son `circle`, `square`, `triangle`, `diamond`, `star`, `fan` y `spiral`. Si el encargo depende de otra forma, dibuja su contorno con el especialista. [Ejemplo de traslado](../assets/examples/briefs/traslado.json)
- **Dos relojes de inicio.** Pon una fila por lectura con `series`, `origin`, `clock` y `value`. Indica las horas del mismo día como `HH:MM`, da la unidad de la medida en `unit` y conserva los recuentos ausentes con `null`. El productor calcula los minutos desde el inicio de cada serie. [Ejemplo de relojes](../assets/examples/briefs/relojes.json)

Desde la carpeta de la skill `line-world-video`, ejecuta el comando con las rutas de tu solicitud y tu proyecto. Si ya tienes un CSV, puedes usar `data` con su ruta relativa al JSON y `fields` para asignar los nombres de sus columnas.

Para una serie de porcentajes, indica `"unit": "%"`. Tanto `"11,5 %"` como `11.5` representan 11,5 puntos en esa escala. Conserva un cero observado como `0` y un dato ausente como `null`. Si la pregunta pide una proporción conjunta, comprueba primero que los grupos sean disjuntos y que cuenten lo mismo. El cálculo usa los recuentos originales y redondea una sola vez al mostrar el resultado.

Para decidir cómo empezar, consulta las [rutas de solicitud](rutas-de-solicitud.md). En el JSON de un solo plano puedes indicar `"width":1080,"height":1920,"fps":30` y `"totalDuration":8` para obtener ocho segundos verticales con la pausa de lectura incluida. Define `sourceLocale` para interpretar los separadores de la fuente y `locale` para la rotulación generada.

```sh
python scripts/line_world.py from-brief solicitud.json --plan
python scripts/line_world.py from-brief solicitud.json --preview --project plano
python scripts/line_world.py from-brief solicitud.json --project plano
```

El plan comprueba los datos y el tiempo sin escribir archivos. La vista previa es silenciosa. Para encadenar varios planos, añadir metraje, mezclar 3D y D3 o reservar la apertura para el mar, usa [un montaje editable](pelicula-local.md).

Con `delivery: "rendered"`, abre `plano/scene.mp4`. En el primer fotograma, localiza los grupos, los lugares o los dos relojes. Durante el cambio, sigue una suma, una pieza o una pareja de medidas. En la pausa final, comprueba que puedas responder la pregunta con lo que ves. Para cambiar el resultado, edita la solicitud y elige una carpeta nueva de salida.

Para varios encargos en una máquina con poca memoria, termina una exportación antes de iniciar la siguiente. En Windows, el productor de diagramas puede usar un Chromium headless ya instalado por Playwright. Si tienes un ejecutable de Chromium en otra ubicación, puedes indicar su ruta con la variable de entorno `LINE_WORLD_BROWSER`.

Si la salida incluye `next_step`, sigue esa indicación. El director guarda los datos y la dirección en `direction.json` para que puedas completar el encargo con el productor indicado.

Conserva `scene.qa.json` junto al MP4. El campo `output_sha256` identifica el archivo comprobado. Si cambias el audio, el gráfico o el montaje, vuelve a exportar y revisa la nueva versión.
