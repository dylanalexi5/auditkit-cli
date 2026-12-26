# Changelog

Los cambios de este proyecto se anotan acá. El formato sigue
[Keep a Changelog](https://keepachangelog.com/es-ES/1.1.0/) y las versiones,
[Versionado Semántico](https://semver.org/lang/es/).

## [Sin publicar]

## [1.0.0] - 2026-12-26

### Agregado

- Licencia MIT (`LICENSE`).
- README: sección "Cómo funciona `--ask` (RAG)", con diagrama y el recorrido
  archivo por archivo.
- `benchmarks/`: 20 preguntas con respuesta conocida sobre `psf/requests`, en
  español e inglés, y `medir_ask.py`, que las corre con la misma función del
  comando.
- Workflow `bench-ask`: corre la medición y un demo con el modelo real.
- README: sección "Cuánto acierta `--ask`" con la cifra de una corrida real
  (archivo correcto en el top 5: 17/20 en español, 18/20 en inglés) y el demo
  completo.

### Corregido

- `--ask`: un fallo de red al bajar el modelo salía como traceback de httpx;
  ahora termina con `no se pudo cargar el modelo de embeddings ...` y código
  de salida 1 (#26).

[Sin publicar]: https://github.com/dylanalexi5/auditkit-cli/compare/v1.0.0...HEAD
[1.0.0]: https://github.com/dylanalexi5/auditkit-cli/releases/tag/v1.0.0
