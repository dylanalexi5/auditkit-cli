# ADR 0010: AuditKit como GitHub Action

## Contexto

Hasta acá AuditKit era una herramienta que alguien corre a mano contra una
URL. Para que sirva en el día a día de otro proyecto tiene que correr sola en
cada PR y decir *dónde* está el problema, no solo que lo hay. Tres cosas lo
impedían:

1. Solo aceptaba URLs y clonaba la rama por defecto. En un PR lo que hay que
   auditar es el checkout del PR, que todavía no está en esa rama.
2. Siempre salía con código 0, así que un paso de CI no podía fallar.
3. Auditado sobre sí mismo daba `NO_SOSTENIBLE`: `secrets` marcaba hashes de
   commit (en los sets de preguntas y en el ADR 0003) y la clave PEM falsa de
   `tests/test_secrets.py`. Una Action que tumba el CI de su propio repo con
   falsos positivos no la adopta nadie.

## Decisión

- **Carpeta local.** El argumento posicional acepta una carpeta que exista y la
  audita en su lugar, sin clonar. Una URL sigue pasando por la misma validación
  de siempre (solo `https://github.com/<owner>/<repo>`).
- **`--fail-on`** (`nunca` por defecto en la CLI, `no-sostenible` en la
  Action): sale con **2** cuando el veredicto final llega al nivel. El 1 queda
  para los errores de uso, así un paso distingue "el repo no pasa" de
  "AuditKit no pudo correr".
- **`--github`** (`auditor/github.py`, solo presentación): una anotación
  `::error`/`::warning` por hallazgo en su `archivo:línea`, el reporte de
  `report.py` en `$GITHUB_STEP_SUMMARY` y `veredicto=` en `$GITHUB_OUTPUT`. Un
  `file` que no es un archivo del repo (`pip-audit`, `(sin verificar)`) sale
  sin ubicación, y `line=0` no se manda: la regla de CLAUDE.md de no inventar
  ubicaciones vale también acá.
- **`action.yml` compuesta** en la raíz: `setup-python`, un venv propio en
  `$RUNNER_TEMP` (no mezcla dependencias con el proyecto auditado) y la CLI con
  `--github`. Las entradas pasan por variables de entorno, nunca interpoladas
  en el script, para que un valor no pueda inyectar comandos.
- **Baseline.** Los falsos positivos de este repo se registran en
  `.secrets.baseline` (se revisaron uno por uno: hashes de commit, salida de
  tests de otros repos citada en el ADR 0003, la clave PEM de un test). Lo
  registrado sigue en el reporte y en el resumen, pero no se anota ni frena el
  paso: es el flujo de `detect-secrets`, donde lo conocido se registra y solo
  lo nuevo falla. Sobre sí mismo AuditKit pasa a `APROBADO_CON_OBSERVACIONES`.

## Cómo se prueba

- `tests/test_github.py`: anotaciones exactas (archivo, línea, prefijo de
  subcarpeta, escapes de `%`, `,`, `:` y saltos de línea, nada inventado sin
  archivo o sin línea), resumen y output, y en la CLI: carpeta local sin
  clonar, `--fail-on` en sus tres niveles y una ruta inexistente que falla con 1.
- Workflow `accion`: corre la Action con `uses: ./` como lo haría otro repo.
  Sobre este repo tiene que pasar; sobre un repo armado en el mismo job, cuyo
  README promete "100% coverage" sin tests y cita una función que no existe,
  tiene que fallar con `NO_SOSTENIBLE` y anotar las dos líneas del README.

## Lo que encontró la primera corrida

La primera vez que el workflow corrió la Action sobre este repo falló, y por
dos razones reales: `secrets` escaneaba `.git/` (el checkout deja
`.git/FETCH_HEAD` con el sha del commit) y la instalación dejaba un `build/`
dentro del repo auditado, cuyo código entraba al reporte como si fuera del
repo. Se arreglaron las dos (`.git` excluido como los demás directorios
generados; la Action instala desde una copia en `$RUNNER_TEMP`) y hay un test
que falla sin el primer arreglo. Ninguna de las dos aparecía auditando por URL,
porque el clon `--depth 1` no trae esos archivos.

## Límites conocidos

- El nivel de la anotación es el veredicto del **verificador**, no el de cada
  hallazgo: `Evidence` no trae severidad propia. En un `readme_check`
  `NO_SOSTENIBLE` por coverage, un identificador ausente (que solo llegaría a
  observación) también sale como error. Arreglarlo pide agregar severidad a
  `Evidence`, que toca todos los verificadores; queda anotado.
- GitHub muestra hasta 10 anotaciones por tipo y paso. El resumen del job trae
  siempre el reporte completo.
- `--ask` no corre en la Action: necesita el extra `rag` (torch, ~2 GB) y no da
  veredicto.
- La Action no comenta en el PR: necesitaría permiso de escritura y las
  anotaciones ya caen sobre el diff.
