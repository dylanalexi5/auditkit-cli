"""Salida para GitHub Actions: anotaciones, resumen del job y outputs.

Solo presentación (ADR 0010): no corre verificadores ni cambia veredictos.
Toma el `AuditReport` que ya armó el orquestador y lo traduce a los tres
canales que GitHub lee:

- **Anotaciones** (`::error file=...,line=...::nota`) por stdout. GitHub las
  pinta sobre el diff del PR, en la línea exacta. Es la razón de ser de la
  Action: el `archivo:línea` de cada `Evidence` termina al lado del código.
- **Resumen** en `$GITHUB_STEP_SUMMARY`: el mismo Markdown de `report.py`.
- **Output** `veredicto=` en `$GITHUB_OUTPUT`, para que otro paso decida.
"""

import os
from pathlib import Path

from auditor.core.models import AuditReport, Evidence, Verdict
from auditor.report import to_markdown
from auditor.verifiers.deps_check import NOTA_MAPEO_CONOCIDO
from auditor.verifiers.secrets import _NOTA_FIXTURE_CERT, _NOTA_REGISTRADO

# El nivel sale del veredicto del VERIFICADOR: `Evidence` no trae severidad
# propia, así que en un readme_check NO_SOSTENIBLE por coverage, un
# identificador ausente (que solo llegaría a observación) también sale en rojo.
_NIVEL = {
    Verdict.NO_SOSTENIBLE: "error",
    Verdict.APROBADO_CON_OBSERVACIONES: "warning",
}
# Hallazgos que el propio verificador declara que no son un fallo: un secreto
# que el repo ya registró en su `.secrets.baseline`, un fixture de
# certificados, un import con mapeo conocido (PIL → pillow). Siguen en el
# resumen, pero no se anotan: serían ruido en cada PR, y GitHub solo muestra 10
# anotaciones por tipo y paso.
_NO_CUENTAN = (_NOTA_REGISTRADO, _NOTA_FIXTURE_CERT, NOTA_MAPEO_CONOCIDO)


def _escapar_dato(texto: str) -> str:
    return texto.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")


def _escapar_propiedad(texto: str) -> str:
    return _escapar_dato(texto).replace(":", "%3A").replace(",", "%2C")


def _cuenta(evidencia: Evidence) -> bool:
    return not any(marca in evidencia.note for marca in _NO_CUENTAN)


def anotaciones(report: AuditReport, raiz: Path, prefijo: str = "") -> list[str]:
    """Una línea de comando de workflow por hallazgo que cuenta.

    `raiz` es la carpeta auditada y `prefijo` su ruta relativa al workspace,
    porque GitHub ubica la anotación desde la raíz del checkout. Un `file`
    que no es un archivo del repo (`pip-audit`, `(sin verificar)`) sale sin
    ubicación en vez de con una inventada; `line=0` es "sin línea" (CLAUDE.md)
    y tampoco se manda.
    """
    lineas: list[str] = []
    for nombre, resultado in report.verifier_results.items():
        nivel = _NIVEL.get(resultado.verdict)
        if nivel is None:
            continue
        for evidencia in resultado.evidence:
            if not _cuenta(evidencia):
                continue
            propiedades = [f"title={_escapar_propiedad(f'AuditKit · {nombre}')}"]
            if (raiz / evidencia.file).is_file():
                ruta = f"{prefijo.rstrip('/')}/{evidencia.file}" if prefijo else evidencia.file
                propiedades.insert(0, f"file={_escapar_propiedad(ruta)}")
                if evidencia.line > 0:
                    propiedades.insert(1, f"line={evidencia.line}")
                nota = evidencia.note
            else:
                nota = f"{evidencia.file}: {evidencia.note}"
            lineas.append(f"::{nivel} {','.join(propiedades)}::{_escapar_dato(nota)}")
    return lineas


def prefijo_en_workspace(raiz: Path) -> str:
    """Ruta de `raiz` relativa a `$GITHUB_WORKSPACE`, o "" si está afuera."""
    workspace = os.environ.get("GITHUB_WORKSPACE")
    if not workspace:
        return ""
    try:
        relativa = raiz.resolve().relative_to(Path(workspace).resolve())
    except ValueError:
        return ""
    return "" if str(relativa) == "." else relativa.as_posix()


def publicar(report: AuditReport, raiz: Path, etiqueta: str) -> None:
    """Escribe anotaciones, resumen y output. Sin las variables de entorno de
    GitHub (corriendo fuera de Actions) solo imprime las anotaciones."""
    for linea in anotaciones(report, raiz, prefijo_en_workspace(raiz)):
        print(linea)

    resumen = os.environ.get("GITHUB_STEP_SUMMARY")
    if resumen:
        with open(resumen, "a", encoding="utf-8") as archivo:
            archivo.write(to_markdown(report, etiqueta) + "\n")

    salida = os.environ.get("GITHUB_OUTPUT")
    if salida:
        with open(salida, "a", encoding="utf-8") as archivo:
            archivo.write(f"veredicto={report.final_verdict.value}\n")
