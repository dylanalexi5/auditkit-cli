# Changelog

Los cambios de este proyecto se anotan acá. El formato sigue
[Keep a Changelog](https://keepachangelog.com/es-ES/1.1.0/) y las versiones,
[Versionado Semántico](https://semver.org/lang/es/).

## [Sin publicar]

## [1.0.0] - 2026-12-27

### Agregado

- **GitHub Action** (`action.yml`): `uses: dylanalexi5/auditkit-cli@v1.0.0`
  audita el checkout del PR, anota cada hallazgo en su archivo y línea, escribe
  el reporte en el resumen del job y devuelve el output `veredicto`. Entradas
  `path`, `fail-on`, `run-tests`, `groq-api-key` y `python-version`. El
  workflow `accion` la prueba sobre este repo y sobre uno que miente
  ([ADR 0010](docs/adr/0010-github-action.md)).
- `python -m auditor <carpeta>` audita una carpeta local sin clonar.
- `--fail-on {nunca,observaciones,no-sostenible}`: sale con 2 cuando el
  veredicto llega al nivel (1 sigue siendo error de uso).
- `--github`: anotaciones, resumen del job y output para GitHub Actions.
- `docs/demo/`: el GIF del README, el guion que lo graba y `render_gif.py`
  (extra `demo`: pyte y Pillow). La primera versión importaba los dos sin
  declararlos y AuditKit, auditándose a sí mismo, lo marcó `NO_SOSTENIBLE`.
- `benchmarks/experimentar_ventanas.py` y el workflow `bench-ask-ventanas`
  (solo a mano): prueba partir cada fragmento en ventanas en el primer paso de
  `--ask`. Resultado negativo en validación, así que el orden no cambia
  ([ADR 0009](docs/adr/0009-ventanas-resultado-negativo.md)).
- Licencia MIT (`LICENSE`).
- README: sección "Cómo funciona `--ask` (RAG)", con diagrama y el recorrido
  archivo por archivo.
- `benchmarks/`: 20 preguntas con respuesta conocida sobre `psf/requests`, en
  español e inglés, y `medir_ask.py`, que las corre con la misma función del
  comando.
- Workflow `bench-ask`: corre la medición y un demo con el modelo real.
- `benchmarks/validacion.json` y `benchmarks/experimentar.py`: 30 preguntas
  sobre click y httpx para elegir cómo ordena `--ask` sin mirar las de
  requests, y el experimento que compara variantes (workflow
  `bench-ask-experimento`).
- README: sección "Cuánto acierta `--ask`" con la cifra de corridas reales y
  el demo completo. ADR 0007 con la elección del orden.
- `benchmarks/preguntas_flask.json`: set de prueba limpio, 20 preguntas sobre
  flask que no se usaron para elegir nada (archivo primero 16/20 en español y
  17/20 en inglés; símbolo exacto entre los 5, 17/20 y 20/20).
  `medir_ask.py --preguntas` corre cualquier set.
- `benchmarks/experimentar_simbolos.py` (workflow `bench-ask-simbolos`): mide
  la función o clase exacta en validación. ADR 0008 con el resultado: ninguna
  variante probada mejora de verdad; `multilingual-e5-small` mejoraba una
  pregunta en validación y salió peor y el doble de lenta en flask.

### Cambiado

- `.secrets.baseline` registra los falsos positivos que AuditKit encontraba en
  sí mismo (hashes de commit en los sets de preguntas y en el ADR 0003, la
  clave PEM falsa de un test). Auditado sobre sí mismo pasa de `NO_SOSTENIBLE`
  a `APROBADO_CON_OBSERVACIONES`.
- `--ask` ordena mejor. Sobre requests, archivo correcto en el primer lugar:
  9/20 → 17/20 en español y 12/20 → 17/20 en inglés; en el top 5, 20/20 en
  los dos. Cuatro cambios, elegidos sobre el set de validación:
  - lo que se embebe lleva ruta, `Clase.metodo` y docstring antes del código;
  - cada módulo tiene un fragmento con su docstring y sus constantes;
  - los tests van detrás del código del proyecto;
  - un reranker (`cross-encoder/mmarco-mMiniLMv2-L12-H384-v1`) reordena los
    30 primeros. Es un segundo modelo que se baja la primera vez.
- La salida de `--ask` dice de dónde sale el orden (texto y JSON).

### Corregido

- `secrets` ya no escanea `.git/`: el checkout de GitHub Actions deja
  `.git/FETCH_HEAD` con el sha del commit y salía como secreto. Lo encontró la
  primera corrida de la Action sobre este repo.
- `--ask`: un fallo de red al bajar el modelo salía como traceback de httpx;
  ahora termina con `no se pudo cargar el modelo de embeddings ...` y código
  de salida 1 (#26).

[Sin publicar]: https://github.com/dylanalexi5/auditkit-cli/compare/v1.0.0...HEAD
[1.0.0]: https://github.com/dylanalexi5/auditkit-cli/releases/tag/v1.0.0
