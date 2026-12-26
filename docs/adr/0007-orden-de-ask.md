# ADR 0007: cómo ordena `--ask`, elegido con un set de validación aparte

## Contexto

La primera medición publicada de `--ask` (20 preguntas sobre `psf/requests`,
ver `benchmarks/`) dio el archivo correcto entre los 5 resultados en 17/20
preguntas en español y 18/20 en inglés, pero **en el primer lugar solo 9/20 y
12/20**. Mirando las fallas aparecieron tres causas:

1. **Los tests ganaban.** En "¿dónde lee las credenciales del archivo
   .netrc?" los cinco lugares eran tests: nombran lo mismo que la pregunta
   porque prueban justamente eso.
2. **El modelo veía poco y lo menos útil.** `paraphrase-multilingual-MiniLM-L12-v2`
   lee 128 tokens (`max_seq_length`); de una clase entraba la primera parte
   del código y nada que dijera de qué trata.
3. **Lo que vive fuera de funciones no era buscable.** En `status_codes.py`
   el diccionario de códigos es de nivel módulo, y no tenía fragmento.

Esas 20 preguntas ya se habían mirado, así que elegir la solución con ellas
sería ajustar la respuesta al examen.

## Decisión

Separar validación y prueba:

- **Validación**, para elegir: 30 preguntas nuevas sobre `pallets/click` y
  `encode/httpx` en commits fijos (`benchmarks/validacion.json`), en español e
  inglés, con la respuesta fijada leyendo el código antes de correr nada.
- **Prueba**, para reportar: las 20 de `psf/requests`, corridas **una vez**
  con la variante ganadora.

`benchmarks/experimentar.py` cruzó sobre validación: texto del fragmento
(crudo o con encabezado), cuatro modelos de embeddings, tests mezclados o al
final, BM25 combinado por RRF y dos rerankers. Corrió en GitHub Actions
(workflow `bench-ask-experimento`) porque el entorno donde se desarrolló no
llega a HuggingFace. Archivo correcto en el primer lugar, 30 preguntas:

| variante | español | inglés | costo de embeber (CI) |
|---|---|---|---|
| código crudo, MiniLM (antes) | 13/30 | 17/30 | 44 s |
| + encabezado y docstring + tests al final | 17/30 | 24/30 | 56 s |
| **+ reranker mMiniLM sobre los 30 primeros** | **26/30** | **28/30** | 56 s + ~4 s por pregunta |
| bge-m3 (2,2 GB) + encabezado + tests al final | 26/30 | 29/30 | 1.337 s |
| multilingual-e5-base + encabezado + tests al final | 20/30 | 25/30 | 392 s |
| MiniLM + BM25 (RRF, peso 1) + tests al final | 12/30 | 27/30 | 56 s |

Se queda el modelo de embeddings y se agregan cuatro cosas:

1. **Texto indexado con encabezado** (`code_chunks._indexado`): ruta +
   `Clase.metodo`, los dos también partidos en palabras (`raise_for_status`
   → `raise for status`), y el docstring, **antes** del código, porque el
   modelo trunca por el final. Lo que se muestra sigue siendo el código.
2. **Fragmento de módulo**: docstring del módulo + nombres asignados a nivel
   superior.
3. **Tests al final** (`repo_context.is_test_code_path`): el código del
   proyecto primero, los tests después, sin sacarlos del índice.
4. **Reranker** `cross-encoder/mmarco-mMiniLMv2-L12-H384-v1` sobre los 30
   primeros: lee pregunta y fragmento juntos, en lugar de comparar dos
   vectores calculados por separado.

bge-m3 empata en calidad, pero tardó 22 minutos en embeber los 3.426
fragmentos de validación en el runner de CI: no cabe en una pregunta. BM25
ayuda en inglés y hunde el español, porque las palabras de la pregunta no
están en el código.

## Resultado en el set de prueba

Una corrida de `benchmarks/medir_ask.py` con la variante elegida (workflow
`bench-ask`, 26 de diciembre de 2026):

| | antes es | después es | antes en | después en |
|---|---|---|---|---|
| Archivo en el primer lugar | 9/20 | **17/20** | 12/20 | **17/20** |
| Archivo en el top 5 | 17/20 | **20/20** | 18/20 | **20/20** |
| — las 15 nuevas | 12/15 | 15/15 | 13/15 | 15/15 |
| Símbolo exacto en el top 5 | 9/20 | 13/20 | 12/20 | 19/20 |

## Consecuencias

- `--ask` baja un segundo modelo, de unos cientos de MB, la primera vez, y cada pregunta
  paga unos segundos más por el reranker.
- El orden ya no es el de la similitud: la salida lo dice, y la similitud
  que se muestra sigue siendo la coseno cruda del embedding.
- Lo que queda flojo es el **símbolo** en español (13/20): el archivo
  aparece, pero no siempre la clase o función exacta. En "¿dónde maneja
  reintentos de conexión?" el primer lugar es el fragmento de módulo de
  `adapters.py` y `HTTPAdapter` queda fuera de los cinco. La validación medía
  solo archivos; el próximo paso es medir símbolos en validación antes de
  tocar nada más, no ajustar sobre las 20 de prueba.
