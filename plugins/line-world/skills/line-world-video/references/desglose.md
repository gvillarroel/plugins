# Descomponer una idea y cambiar el foco

Convierte la pregunta y el material del usuario en un árbol breve antes de dibujar. Hazlo tú, incluso cuando el usuario solo pida «explícame cómo funciona». El generador local selecciona y anima las partes del árbol. La interpretación del guion corresponde al agente.

1. Escribe en `brief` la pregunta concreta. Elige una raíz y desglósala en `parts`. Cada parte debe aportar una respuesta, un mecanismo o una condición que el espectador necesite entender. Reúne los sinónimos bajo un mismo identificador. Mantén el orden del relato.
2. Marca con `required: true` las condiciones, excepciones y conceptos que el usuario pidió conservar. Usa `focus` para destacar un identificador imprescindible. Si quitar una salvedad cambia el significado, inclúyela en la misma frase que la afirmación.
3. Puntúa `relevance` según cuánto aporta cada parte a la pregunta. Usa 1 para una respuesta directa, 0.5 para contexto útil y 0 para una digresión. No uses la frecuencia de palabras como medida de importancia. Guarda los detalles secundarios en el original para otra toma.
4. Comprueba `direction.json`. En `direction.selection` verás qué quedó dentro y por qué. En `direction.beats` verás cuándo llega cada idea al centro. Revisa especialmente el primer cambio, los retornos y la lectura sin sonido.

En el [ejemplo de la caché](../assets/examples/briefs/desglose.json), la vigencia de la copia cambia la respuesta. El registro de aciertos se puede omitir. Si la pregunta pasa a ser cómo medir el rendimiento, hay que reevaluar esas prioridades.

```sh
python scripts/line_world.py from-brief assets/examples/briefs/desglose.json --project /path/to/work/cache
```

## Cómo preparar cada plano

- Usa `conceptRelation: "breakdown"` y un único elemento raíz en `concepts`. Cada parte tiene un `id` único, un `label` breve de hasta 30 caracteres y, opcionalmente, un `detail` de hasta 72 caracteres. Usa una sola frase. Anida `parts` cuando haya una relación real de pertenencia. Para una secuencia causal o una serie medida usa su representación específica.
- Elige un `symbol` reconocible entre `layers`, `document`, `search`, `clock`, `check`, `circle`, `square`, `diamond`, `star`, `triangle`, `fan` y `spiral`. La figura conserva su identidad al cambiar de escala. El rojo de colorset1 señala el foco. El tamaño indica atención, nunca cantidad.
- `maxConcepts` cuenta ideas distintas, incluida la raíz. Admite de 2 a 8 y usa 4 por defecto. El selector reserva primero las obligatorias y sus antecesores. Luego intenta añadir cada rama por relevancia decreciente, con prioridad al orden original en empates. La presentación respeta el orden del guion. Usa `recap: true` solo si volver a la raíz aclara la conclusión.
- Si hay un límite, usa `totalDuration` en segundos. Sin límite, el tiempo se calcula según las palabras y los desplazamientos. Si las partes obligatorias no caben, divide el relato en planos o acorta las frases sin perder condiciones esenciales.
- Con locución, usa `narration.duration_s` y una entrada de `narration.cues` por llegada al centro. Usa el `id` como `target` y `mention_s` o `word_index` como marca. La raíz comienza en cero. Incluye las menciones de los padres antes de las partes y repite su identificador cuando recuperen el foco. El movimiento termina en la marca de lectura. Conserva el tiempo de las palabras y elimina el detalle no narrado.

Durante la lectura se ven el concepto activo y, cuando corresponde, su padre en el margen. Al cambiar entre partes del mismo nivel, el padre permanece fijo. Cuando cambia el nivel, retira el contexto anterior. En vistas con escalas, conserva los valores y las posiciones de los datos y aplica el énfasis a la anotación o al contenedor.
