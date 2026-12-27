# ADR 0008: la función exacta en español, un set de prueba limpio y un resultado negativo

## Contexto

Después del ADR 0007, sobre `psf/requests` el archivo correcto salía primero
en 17/20 preguntas en los dos idiomas, pero la **función o clase exacta**
entre los 5 se quedaba en 13/20 en español (19/20 en inglés). El objetivo era
subirla con el mismo método: elegir sobre validación y medir una vez al final.

Dos problemas de método aparecieron antes de empezar:

1. La validación (click y httpx) solo medía archivos. Había que medir
   símbolos ahí antes de comparar nada.
2. Las 20 preguntas de requests ya se habían mirado dos veces, fallas
   incluidas. Ya no sirven como prueba limpia.

## Decisión de método

- `benchmarks/experimentar_simbolos.py` mide sobre validación el símbolo
  exacto (la firma define `def simbolo` / `class simbolo`, el mismo criterio
  que `medir_ask.py`). El criterio para elegir quedó escrito en el script
  antes de correr: gana más símbolo en el top 5; no vale una variante que
  pierda más de 2 de archivo en el primer lugar.
- Un **set de prueba nuevo**, `benchmarks/preguntas_flask.json`: 20 preguntas
  sobre `pallets/flask` en un commit fijo, con la respuesta fijada leyendo el
  código, que no se corrió hasta tener la variante elegida.

## Lo que se probó (validación, 30 preguntas por idioma)

Lo de hoy en validación ya era mejor que en requests: símbolo en el top 5
24/30 en español y 26/30 en inglés.

| variante | símbolo top 5 es/en | archivo 1.º es/en | ¿válida? |
|---|---|---|---|
| hoy: MiniLM + reranker sobre 30 | 24/30 · 26/30 | 26/30 · 28/30 | — |
| fragmento de módulo detrás, o fuera del índice | 24 · 26 | 26 · 28 | igual a hoy |
| reranker sobre 60 en vez de 30 | 24 · 26 | 26 · 27 | no mejora |
| fusión RRF del reranker con el embedding | 25 · 28 | 23 · 26 | no: pierde 5 de 1.º |
| **e5-small como primer paso** | **25 · 26** | **27 · 28** | **sí, por una pregunta** |

e5-small era la única que pasaba el criterio, por una pregunta en español en
cada métrica. Se implementó y se midió en la prueba limpia.

## Resultado en flask (prueba limpia), mismo script y mismas preguntas

| | MiniLM (hoy) es | e5-small es | MiniLM (hoy) en | e5-small en |
|---|---|---|---|---|
| Archivo en el primer lugar | **16/20** | 15/20 | 17/20 | 17/20 |
| Archivo en el top 5 | **19/20** | 18/20 | **20/20** | 19/20 |
| Símbolo exacto en el top 5 | **17/20** | 16/20 | **20/20** | 19/20 |
| Tiempo de las 40 preguntas (CI) | **2.099 s** | 4.329 s | | |

**e5-small sale una pregunta peor en casi todo y tarda el doble.** La
mejora de validación era del tamaño del ruido de 30 preguntas y no se
sostuvo. Se descarta y queda MiniLM.

## Consecuencias

- El orden de `--ask` no cambia respecto del ADR 0007.
- La cifra limpia del orden actual es la de flask: en español, archivo
  primero en 16/20 y símbolo exacto entre los 5 en 17/20; en inglés, 17/20 y
  20/20. El 13/20 de símbolo en español sobre requests no se repite en flask:
  era más de ese set que del método.
- El demo del README (reintentos en requests) sigue mostrando el archivo
  correcto primero pero sin `HTTPAdapter`. No se cambió la pregunta del demo
  para que se vea mejor.
- Queda en el repo lo que permite repetir todo: los dos experimentos (a mano,
  workflows `bench-ask-experimento` y `bench-ask-simbolos`), el set de flask
  en `bench-ask`, y el "antes" de flask contra master como corrida a mano.
