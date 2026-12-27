"""Mide cuántas preguntas con respuesta conocida acierta `--ask`.

Uso (necesita el extra `rag`):

    pip install -e ".[rag]"
    python benchmarks/medir_ask.py                      # clona psf/requests en el commit fijado
    python benchmarks/medir_ask.py --repo ruta/local    # usa un clon que ya tengas
    python benchmarks/medir_ask.py --preguntas benchmarks/preguntas_flask.json

Criterio, fijado antes de correr: una pregunta cuenta como acierto si el
archivo esperado aparece entre los 5 fragmentos que devuelve `--ask`. Se
reportan además dos números más estrictos: el archivo en el primer lugar, y
el símbolo exacto (función o clase) entre los 5.

Llama a `ask.buscar`, la misma función que usa `python -m auditor --ask`, así
que mide el comando real y no una copia.
"""

import argparse
import json
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from auditor import ask

_PREGUNTAS = Path(__file__).with_name("preguntas_requests.json")


def _clonar(url: str, commit: str, destino: Path) -> None:
    subprocess.run(["git", "init", "-q", str(destino)], check=True)
    subprocess.run(
        ["git", "-C", str(destino), "fetch", "-q", "--depth", "1", url, commit], check=True
    )
    subprocess.run(["git", "-C", str(destino), "checkout", "-q", "FETCH_HEAD"], check=True)


def _define(firma: str, simbolo: str) -> bool:
    return re.match(rf"(async\s+)?(def|class)\s+{re.escape(simbolo)}\b", firma) is not None


def _evaluar(repo: Path, datos: dict, idioma: str) -> list[dict]:
    filas = []
    for p in datos["preguntas"]:
        respuesta = ask.buscar(repo, p[idioma])
        archivos = [f.file for f, _ in respuesta.fragmentos]
        filas.append(
            {
                "id": p["id"],
                "origen": p["origen"],
                "pregunta": p[idioma],
                "esperado": f'{p["archivo"]} ({p["simbolo"]})',
                "archivo_top5": p["archivo"] in archivos,
                "archivo_top1": bool(archivos) and archivos[0] == p["archivo"],
                "simbolo_top5": any(
                    f.file == p["archivo"] and _define(f.firma, p["simbolo"])
                    for f, _ in respuesta.fragmentos
                ),
                "devuelto": [f"{f.file}:{f.line}" for f, _ in respuesta.fragmentos],
            }
        )
    return filas


def _resumen(filas: list[dict]) -> dict:
    def contar(clave: str, origen: str | None = None) -> str:
        sub = [f for f in filas if origen is None or f["origen"] == origen]
        return f"{sum(f[clave] for f in sub)}/{len(sub)}"

    return {
        "archivo_top5": contar("archivo_top5"),
        "archivo_top5_nuevas": contar("archivo_top5", "nueva"),
        "archivo_top1": contar("archivo_top1"),
        "simbolo_top5": contar("simbolo_top5"),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--repo", type=Path, help="clon local del repo de las preguntas")
    parser.add_argument(
        "--preguntas",
        type=Path,
        default=_PREGUNTAS,
        help="JSON de preguntas (por defecto, las de psf/requests)",
    )
    parser.add_argument("--salida", type=Path, help="guardar el detalle en JSON")
    args = parser.parse_args()

    datos = json.loads(args.preguntas.read_text(encoding="utf-8"))

    with tempfile.TemporaryDirectory() as tmp:
        repo = args.repo
        if repo is None:
            repo = Path(tmp) / "repo"
            _clonar(datos["repo"], datos["commit"], repo)

        inicio = time.perf_counter()
        resultados = {idioma: _evaluar(repo, datos, idioma) for idioma in ("es", "en")}
        segundos = time.perf_counter() - inicio

    for idioma, filas in resultados.items():
        print(f"\n== {idioma} ==")
        for f in filas:
            marca = "ok " if f["archivo_top5"] else "NO "
            print(f'{marca}{f["id"]:>2}  {f["pregunta"]}')
            if not f["archivo_top5"]:
                print(f'      esperado {f["esperado"]}; devolvió {", ".join(f["devuelto"])}')
        print(json.dumps(_resumen(filas), ensure_ascii=False))
    print(f"\n{segundos:.1f}s para {2 * len(datos['preguntas'])} preguntas")

    if args.salida:
        args.salida.write_text(
            json.dumps(
                {
                    "repo": datos["repo"],
                    "commit": datos["commit"],
                    "criterio": datos["criterio"],
                    "resumen": {i: _resumen(f) for i, f in resultados.items()},
                    "detalle": resultados,
                },
                indent=2,
                ensure_ascii=False,
            )
            + "\n",
            encoding="utf-8",
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
