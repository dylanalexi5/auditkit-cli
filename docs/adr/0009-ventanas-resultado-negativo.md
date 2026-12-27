# ADR 0009: ventanas sobre el fragmento, un segundo resultado negativo

## Contexto

Tras el ADR 0008 el símbolo exacto en español seguía flojo en requests
(13/20). El caso típico es `HTTPAdapter` para "¿cómo se configuran los
reintentos?": el modelo de embeddings (`paraphrase-multilingual-MiniLM-L12-v2`)
lee 128 tokens, y de la clase solo ve la ruta, el nombre y las dos primeras
líneas del docstring. `:param max_retries:` queda unos 600 caracteres más
abajo y nunca entra al primer paso; el reranker solo mira los 30 primeros que
deja ese paso, así que tampoco lo rescata.

## Qué se probó

`benchmarks/experimentar_ventanas.py` (ronda 3, workflow `bench-ask-ventanas`,
solo a mano). Cada fragmento se parte en ventanas que repiten el encabezado
(ruta y `Clase.metodo`) y recorren el cuerpo; el puntaje del fragmento es el
de su mejor ventana. Lo demás queda igual: tests al final, reranker sobre los
30 primeros con el fragmento entero, tests al final otra vez.

- `hoy`: el orden actual.
- `v350`: ventanas de 350 caracteres, paso 250.
- `v250`: ventanas de 250 caracteres, paso 180.

Criterio fijado antes de correr (el mismo del ADR 0008): gana la variante con
más símbolo exacto en el top 5 (español + inglés) en validación (click + httpx,
30 preguntas); no vale si pierde más de 2 de archivo en el primer lugar.
Requests ya está visto y corre solo como diagnóstico.

## Resultado (corrida 52059960149, 27 de diciembre de 2026)

| Validación (30 preg.) | hoy | v350 | v250 |
|---|---|---|---|
| Símbolo top 5 es | 24 | 23 | 23 |
| Símbolo top 5 en | 26 | 25 | 25 |
| Archivo top 1 es | 26 | 26 | 25 |
| Archivo top 1 en | 28 | 27 | 26 |
| Textos a embeber (click) | 2156 | 4233 | 5416 |
| Tiempo de embeber | 61 s | 129 s | 167 s |

Ninguna variante gana: las dos pierden símbolo y archivo, y cuestan el doble
o el triple de cómputo.

En requests (diagnóstico, no cuenta para elegir) `v350` sí sube el símbolo en
español de 13/20 a 15/20 y en inglés de 19/20 a 20/20, y el diagnóstico
muestra que `HTTPAdapter` pasa del puesto 32 al 1 en el primer paso. Es
exactamente el caso que motivó la idea, y por eso no se puede usar para
decidir: adoptarla por requests sería ajustar el método al set que ya se miró,
mientras que en preguntas que no se miraron empeora.

## Decisión

El orden de `--ask` no cambia. El script y el workflow quedan para repetir la
prueba. Con tres rondas (módulo al final, reranker más profundo, fusión de
puntajes, otro modelo, ventanas) y ninguna mejora que se sostenga fuera de
requests, el límite parece estar en el modelo de embeddings pequeño y
multilingüe, no en cómo se arman los fragmentos. Subir de ahí probablemente
pide un modelo de código más grande o traducir la pregunta, y las dos cosas
rompen el requisito de correr en CPU en segundos.
