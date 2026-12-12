# Planos editables para explicar con datos

Elige la pregunta que el espectador podrá responder. Cada archivo contiene datos ficticios, una duración y la relación que guía el movimiento. Puedes copiar solo ese JSON y cambiar sus filas. No hace falta generar imágenes ni escribir código de animación.

[Galería de los 14 planos](../kit-gallery.jpg) · [Cómo generar varios planos desde una sola tabla](../../references/pelicula-local.md)

## Dos historias listas para probar

Desde `line-world-video`, guarda el proyecto en una carpeta nueva fuera del plugin. Reemplaza `/ruta/a/pedidos` por tu ruta local.

```sh
python scripts/line_world.py kit --project /ruta/a/pedidos --kits flujo carga mejora
python scripts/line_world.py film --project /ruta/a/pedidos --plan
python scripts/line_world.py film --project /ruta/a/pedidos
```

* **¿Qué parte del pedido tarda más?** Sigue las cuatro etapas, localiza los 8 minutos de búsqueda y observa el cambio a 3 minutos tras ordenar los estantes. Conserva los mismos nombres, orden y unidad en los tres planos. El valor de cada barra debe coincidir con la columna `before` del último plano.
* **¿Cómo se combinan dos porcentajes?** En otra carpeta usa `--kits tasas conjunto`. Las rutas entregan a tiempo 48 de 60 pedidos y 36 de 40. Al reunirlas se obtienen 84 de 100. El promedio simple daría 85 % al asignar el mismo peso a rutas de tamaños distintos. Usa esta combinación solo con grupos sin solapamiento y la misma definición de éxito.

Antes de exportar, modifica las copias numeradas y el orden de `film.json`. Ejecuta `film --plan` para comprobar la duración, los planos por generar en `renders` y sus fotogramas en `render_frames`. Repite `film` en el mismo proyecto para reutilizar lo que ya esté verificado. Comprueba el archivo indicado por `movie` y las cifras en la pausa final de cada plano.

## Elige una relación

| Qué se quiere ver | Plano | Qué sustituir en `rows` |
| --- | --- | --- |
| Pasos de un proceso | [flujo](flujo.json) | Una conexión `source` → `target` por paso. El destino vuelve a ser el origen del paso siguiente. |
| Varios emisores, un destino | [entradas](entradas.json) | Una fila por origen, siempre el mismo destino. |
| Un aviso, varios receptores | [evento](evento.json) | Un origen común y un destino por fila. |
| Dependencias por nivel | [jerarquia](jerarquia.json) | Una sola raíz y un solo padre por nodo. |
| Petición y respuesta | [mensajes](mensajes.json) | Dos participantes. Especifica el emisor de cada mensaje y su `order`. |
| Pertenencia a grupos | [grupos](grupos.json) | Una pareja `group`, `item` por miembro. |
| Cambios de estado | [estados](estados.json) | Una fila por identidad. En `fields` asigna los nombres de las columnas que verás en pantalla. |
| Tiempo o cantidad por categoría | [carga](carga.json) | Una medida por categoría y una unidad común. Ajusta `focus` al nombre exacto o quítalo. |
| Cambio de una medida | [mejora](mejora.json) | Ambas lecturas `before` y `after` por entidad, incluso cuando coinciden. |
| Porcentajes por grupo | [tasas](tasas.json) | Recuentos enteros de casos y total por grupo. |
| Porcentaje combinado | [conjunto](conjunto.json) | Los mismos recuentos por grupo. Conserva al menos 6 segundos para leer las sumas. |
| Evolución en el tiempo | [tendencia](tendencia.json) | Tiempo real en `t` y medida en `value`. Usa `null` para una lectura ausente y `0` para un cero observado. |
| Un intervalo cada vez más preciso | [rango](rango.json) | Límites `low` y `high` anidados y referidos al mismo origen. |
| Trayectoria y altura en paralelo | [trayectoria](trayectoria.json) | Coordenadas `x`, `y` y tiempo `t`. El eje vertical representa altura. |

En los diagramas, `duration` controla el movimiento y el productor añade una pausa de lectura. En los gráficos D3, `duration` incluye la pausa. El plan da la duración efectiva a 24 fotogramas por segundo.
