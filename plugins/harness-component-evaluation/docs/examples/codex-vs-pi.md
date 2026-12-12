# Codex vs. Pi

<span style="color:#9e1b32">Evaluación de componentes / harness</span>

**DATOS SINTÉTICOS**

Desarrollo · 12 casos · 12 familias · 3 intentos por caso · Modelo demo-model-v1

**Hipótesis**  Cambiar el harness mejora la ejecución fiable sin aumentar los errores críticos.

## Recomendación orientativa

**Simulación · Conservar la base**

- B falló en una prueba de regresión obligatoria.
- B perdió 1 de los casos que A resolvió. El máximo era 0.
- La diferencia no alcanza el umbral estadístico de 0,05.

## Éxito en todos los intentos

| Variante | Casos con éxito sostenido |
| --- | ---: |
| <span style="color:#333e48">A · Codex</span> | 58,3 % |
| <span style="color:#9e1b32">B · Pi</span> | 66,7 % |

**Cambio de B respecto de A**  +8,3 pp

B mejora en 2 casos, empeora en 1 y empata en 9.

McNemar exacto, p = 1,000

## Resultados y recursos

| Indicador | A · Base | B · Variante | B - A |
| --- | ---: | ---: | ---: |
| Éxito en al menos un intento | 66,7 % | 75,0 % | +8,3 pp |
| Intentos exitosos | 61,1 % | 69,4 % | +8,3 pp |
| Intentos con fallo crítico | 0 | 0 | 0 |
| Costo medio por intento | 0,0167 USD | 0,0186 USD | +0,0020 USD |
| Latencia p95 | 10,2 s | 9,2 s | -1,0 s |
| Tokens medios por intento | 1 315,0 | 1 395,0 | +80,0 |

## Éxito por criterio e intento

| Indicador | A · Base | B · Variante | B - A |
| --- | ---: | ---: | ---: |
| Herramienta y argumentos | 72,2 % | 77,8 % | +5,6 pp |
| Respuesta con evidencia | 86,1 % | 88,9 % | +2,8 pp |

pp = puntos porcentuales. Los cambios se calculan antes de redondear.

## Siguiente paso

En una prueba real, revisar por qué B perdió la tarea y añadir ese fallo a las pruebas de desarrollo.

---

Estudio codex-pi / SHA-256 del protocolo 4f3796a65c4b
