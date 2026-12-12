# Sin plugin vs. Con plugin

<span style="color:#9e1b32">Evaluación de componentes / plugin</span>

**DATOS SINTÉTICOS**

Desarrollo · 12 casos · 12 familias · 3 intentos por caso · Modelo demo-model-v1

**Hipótesis**  Activar el plugin reduce errores de herramienta sin romper las consultas que ya funcionan.

## Recomendación orientativa

**Simulación · Pasar a validación**

- B alcanzó la mejora mínima de 5 pp y cumplió todos los controles.

## Éxito en todos los intentos

| Variante | Casos con éxito sostenido |
| --- | ---: |
| <span style="color:#333e48">A · Sin plugin</span> | 41,7 % |
| <span style="color:#9e1b32">B · Con plugin</span> | 91,7 % |

**Cambio de B respecto de A**  +50,0 pp

B mejora en 6 casos, empeora en 0 y empata en 6.

McNemar exacto, p = 0,031

## Resultados y recursos

| Indicador | A · Base | B · Variante | B - A |
| --- | ---: | ---: | ---: |
| Éxito en al menos un intento | 50,0 % | 100,0 % | +50,0 pp |
| Intentos exitosos | 44,4 % | 94,4 % | +50,0 pp |
| Intentos con fallo crítico | 0 | 0 | 0 |
| Costo medio por intento | 0,0167 USD | 0,0186 USD | +0,0020 USD |
| Latencia p95 | 10,2 s | 9,2 s | -1,0 s |
| Tokens medios por intento | 1 315,0 | 1 395,0 | +80,0 |

## Éxito por criterio e intento

| Indicador | A · Base | B · Variante | B - A |
| --- | ---: | ---: | ---: |
| Herramienta y argumentos | 61,1 % | 94,4 % | +33,3 pp |
| Respuesta con evidencia | 80,6 % | 97,2 % | +16,7 pp |

pp = puntos porcentuales. Los cambios se calculan antes de redondear.

## Siguiente paso

Medir ambas variantes con datos reales antes de elegir una. El ejemplo solo ilustra el procedimiento.

---

Estudio plugin-consultas / SHA-256 del protocolo abfb606d3b36
