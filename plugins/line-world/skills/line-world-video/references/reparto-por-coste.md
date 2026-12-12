# Elegir modelo y repartir planos por coste

Para diagramas e infografías, empieza por la [galería](../assets/kit-gallery.jpg). Si una plantilla explica la relación, usa una tabla, comprueba el [plan y la vista previa local](pelicula-local.md) y exporta la película en la misma carpeta después de cada cambio. El render y la reutilización de planos funcionan sin llamadas al modelo. Antes de repartir trabajo, identifica qué decisión editorial sigue abierta.

Para los planos breves que requieren redacción o interpretación, **GPT‑6 Luna a velocidad Standard** con razonamiento bajo puede transcribir los hechos a las [solicitudes editables](primer-plano.md). Luna con razonamiento medio también completó seis vídeos de principio a fin. Reserva **GPT‑6.1 Terra con razonamiento bajo** para una duda visual concreta o para un plano que necesite corregirse después de ver el MP4.

Si ya tienes una solicitud JSON comprobada y sólo necesitas exportarla de nuevo, ejecuta directamente el productor local. Esa etapa utiliza CPU y navegador y requiere cero tokens de modelo.

## Elegir el acabado

| Acabado solicitado | Condición para entregar |
|---|---|
| Decente, para un borrador utilizable | El MP4 reproduce, tiene una fuente editable, conserva los hechos, y el espectador puede leer la relación principal. Una tasa incorrecta, un cero inventado o una pieza que llega al destino equivocado requieren corrección. |
| Bueno, para enseñar el vídeo | Además, se distinguen inicio, cambio y resultado. Hay una referencia estable, cada rótulo acompaña a lo que nombra y el desenlace se puede leer durante al menos dos segundos. Compruébalo en la película exportada. |

## Repartir un lote

1. **Asigna planos completos por ID.** Pon en paralelo dos trabajadores Luna cuando haya dos grupos de encargos independientes. Cada uno recibe el guion, los datos imprescindibles, la ruta del ejemplo pertinente y su propia carpeta de salida. Un trabajador puede agrupar varios planos con la misma plantilla en una sesión corta.
2. **Comparte un productor local.** Para las plantillas, el entregable de Luna puede ser simplemente el JSON. Ejecuta `from-brief` una vez por solicitud. En equipos con poca memoria, deja una sola exportación de navegador en marcha mientras los trabajadores preparan los siguientes planos.
3. **Verifica cada entrega.** Antes del render, convierte las condiciones literales del encargo en comprobaciones. En el ejemplo de las dos piezas, compara el diámetro, el relleno y el trazo de sus contornos y comprueba cuál tiene agujero. En una serie, distingue el cero medido de la lectura ausente. Después del render, comprueba `delivery`, el MP4, la fuente y el recibo del productor. Mira el inicio, el cambio y el final. Si una etiqueta se desplaza, comprueba toda su trayectoria.
4. **Pasa a Terra sólo el plano dudoso.** Envíale el guion, la fuente y los tres fotogramas con sus tiempos. Pide el fallo observable y una corrección localizada. Mientras Terra revisa ese plano, Luna puede preparar los siguientes. Para aplicar la corrección, vuelve al trabajador que ya tiene la composición y conserva el primer montaje para comparar.

En cuanto el fallo sea medible, añádelo a la comprobación local. Por ejemplo, para un rótulo que sigue a una pieza, comprueba en cada fotograma que existe una sola instancia, que permanece cerca de la pieza y que su caja de texto mantiene distancia respecto a las demás piezas y los títulos. En el ensayo de la arandela, comprobar sólo el número de rótulos y la coordenada horizontal dejó pasar 80 fotogramas de solapamiento. En la película exportada, tapa los nombres un momento para confirmar que el público puede distinguir la arandela del disco por el agujero.

Un pequeño lote puede asignarse así.

| Trabajo | Responsable | Entregable |
|---|---|---|
| Porcentaje conjunto y dos series con horas de inicio | Luna A, bajo | Dos solicitudes JSON, una por plano |
| Traslado con una silueta propia | Luna B, bajo, en paralelo con A | Una composición editable con la forma correcta |
| Exportar y comprobar cifras, formato y duración | Productor local | MP4 y recibo por ID |
| Resolver una duda visual sobre un traslado ya exportado | Terra, bajo, si los controles locales dejan la duda abierta | Veredicto, segundo exacto y una corrección si procede |

**Encargo de autoría.** «Prepara los planos [ID] a partir de [guion y datos]. Para cada uno, conserva los nombres, unidades y ausencias. Usa [ejemplo] y escribe [archivos propios]. El productor local exportará los JSON. Si dibujas una pieza especial, enumera los rasgos que exige el encargo y verifica cada uno en la fuente y en el MP4. Para acabado bueno, usa un solo rótulo por pieza, comprueba que no toca otras piezas ni títulos durante el movimiento y mantén el resultado visible al menos dos segundos».

**Encargo de revisión.** «Revisa sólo [ID]. El espectador debe poder comprobar [hecho]. En [MP4 y poses], identifica qué se ve antes, durante y después. Indica si alcanza [acabado] y, cuando falle, da el segundo y el elemento concreto que necesita corrección».

## Comprobar el ahorro

Mide **créditos por plano aceptado**. Suma la preparación, las revisiones y los reintentos de todos los trabajadores del lote y divide entre sus entregas aceptadas. Registra por separado el modelo coordinador si también se factura. La concurrencia reduce la espera. El ahorro de créditos viene de dar cada plano a un solo autor, aprovechar el render local y concentrar la revisión adicional donde afecta al resultado.

En la comparación de seis encargos por director, los dos alcanzaron el acabado bueno en los seis. A tarifa Standard de Codex del 26 de noviembre de 2026, los tokens del productor equivalieron a **0,138 créditos por vídeo con Luna** y **0,346 con Terra**. Esta medición incluye los reintentos de cada autor. El ahorro dejó un margen de aproximadamente **1,25 créditos en ese lote de seis** para revisiones y correcciones antes de igualar el coste de emplear Terra como autor de los seis.

Para actualizar la estimación, multiplica por separado la entrada nueva, la entrada en caché y la salida por sus respectivas tarifas por millón. El contador de entrada de Codex incluye la caché y el de salida incluye el razonamiento. El plan de la cuenta determina cómo se aplica el consumo. [Tarifas oficiales de Codex](https://learn.chatgpt.com/docs/pricing#token-rates)
