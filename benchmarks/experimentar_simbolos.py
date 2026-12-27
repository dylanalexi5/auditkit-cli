"""Segunda ronda: la función o clase exacta, sobre el set de VALIDACIÓN.

La primera ronda (`experimentar.py`, ADR 0007) eligió el orden actual
mirando solo si el archivo correcto salía. En `psf/requests` el archivo
quedó bien, pero el símbolo exacto entre los 5 se quedó en 13/20 en español.
Esta ronda mide símbolos en click y httpx y compara variantes del orden
actual, sin tocar requests.

Criterio, fijado antes de correr:

- gana la variante con más **símbolo exacto en el top 5** (español + inglés);
- empate: más archivo en el primer lugar;
- no vale una variante que pierda más de 2 de archivo en el primer lugar
  (sumando los dos idiomas) contra la actual.

Símbolo exacto = un fragmento de un archivo aceptable cuya firma define el
símbolo esperado (`def simbolo` / `class simbolo`), el mismo criterio que
`medir_ask.py`.

Ronda 2 (`--ronda 2`): la ronda 1 no dio ninguna variante válida (la fusión
RRF subía el símbolo 1-2 pero bajaba el primer lugar 5; el fragmento de
módulo no cambiaba nada). La ronda 2 prueba el primer paso con
`multilingual-e5-small` en lugar de MiniLM, con el mismo reranker. Mismo
criterio. Además se reporta, solo como diagnóstico, "dentro del símbolo": el
símbolo o un método suyo (`GZipDecoder.decode` cuenta para `GZipDecoder`).

Variantes de la ronda 1, todas con el mismo embedding (MiniLM) y el mismo
reranker que hoy:

- fragmento de módulo: incluido (hoy), detrás de los demás como los tests,
  o fuera del índice;
- cuántos reordena el reranker: 30 (hoy) o 60;
- puntaje final: solo el reranker (hoy) o fusión de su orden con el del
  embedding (RRF), que suaviza un puntaje errático del reranker.

Uso (necesita el extra `rag`):

    python benchmarks/experimentar_simbolos.py --salida simbolos.json
"""

import argparse
import json
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from auditor.core import code_chunks, embedding_index
from auditor.core.repo_context import is_test_code_path

_VALIDACION = Path(__file__).with_name("validacion.json")
_TOP = 5
_NS = (30, 60)


def _define(firma: str, simbolo: str) -> bool:
    return re.match(rf"(async\s+)?(def|class)\s+{re.escape(simbolo)}\b", firma) is not None


def _clonar(url: str, commit: str, destino: Path) -> None:
    subprocess.run(["git", "init", "-q", str(destino)], check=True)
    subprocess.run(
        ["git", "-C", str(destino), "fetch", "-q", "--depth", "1", url, commit], check=True
    )
    subprocess.run(["git", "-C", str(destino), "checkout", "-q", "FETCH_HEAD"], check=True)


def _es_test(f) -> bool:
    return is_test_code_path(tuple(f.file.split("/")))


def _es_modulo(f) -> bool:
    return f.nombre == "" and f.firma.startswith("(módulo)")


def _al_final(orden: list[int], frags, *predicados) -> list[int]:
    """Estable: primero lo que no cumple ningún predicado, después lo que
    cumple el primero, y así."""
    grupos: list[list[int]] = [[] for _ in range(len(predicados) + 1)]
    for i in orden:
        for k, pred in enumerate(predicados):
            if pred(frags[i]):
                grupos[k + 1].append(i)
                break
        else:
            grupos[0].append(i)
    return [i for g in grupos for i in g]


def _rrf(*ordenes: list[int], k: int = 60) -> list[int]:
    puntaje: dict[int, float] = {}
    for orden in ordenes:
        for r, i in enumerate(orden):
            puntaje[i] = puntaje.get(i, 0.0) + 1.0 / (k + r + 1)
    return sorted(puntaje, key=lambda i: -puntaje[i])


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--salida", type=Path)
    ap.add_argument("--ronda", type=int, default=1)
    args = ap.parse_args()
    modelos = {"minilm": (embedding_index._MODELO, "", "")}
    if args.ronda == 2:
        modelos["e5-small"] = ("intfloat/multilingual-e5-small", "query: ", "passage: ")

    from sentence_transformers import CrossEncoder, SentenceTransformer

    datos = json.loads(_VALIDACION.read_text(encoding="utf-8"))
    preguntas = datos["preguntas"]

    ce = CrossEncoder(embedding_index._RERANKER, max_length=512)

    filas: dict[str, list[dict]] = {}
    t0 = time.perf_counter()
    with tempfile.TemporaryDirectory() as tmp:
        corpus = {}
        for clave, r in datos["repos"].items():
            destino = Path(tmp) / clave
            _clonar(r["url"], r["commit"], destino)
            corpus[clave] = code_chunks.extraer(destino).fragmentos
            print(f"{clave}: {len(corpus[clave])} fragmentos", flush=True)

        for clave_m, (nombre_m, pre_q, pre_d) in modelos.items():
            modelo = SentenceTransformer(nombre_m)
            emb = {}
            for clave, frags in corpus.items():
                v = np.asarray(
                    modelo.encode([pre_d + f.indexado for f in frags], batch_size=32), dtype="float32"
                )
                emb[clave] = v / (np.linalg.norm(v, axis=1, keepdims=True) + 1e-12)
            print(f"{clave_m}: embebido a los {time.perf_counter() - t0:.0f}s", flush=True)

            for p in preguntas:
                frags = corpus[p["repo"]]
                for idioma in ("es", "en"):
                    q = np.asarray(modelo.encode([pre_q + p[idioma]]), dtype="float32")
                    q = q / (np.linalg.norm(q) + 1e-12)
                    base = [int(i) for i in np.argsort(-(emb[p["repo"]] @ q.ravel()))]

                    primeras = {
                        "incluido": _al_final(base, frags, _es_test),
                        "al-final": _al_final(base, frags, _es_test, _es_modulo),
                        "fuera": [i for i in _al_final(base, frags, _es_test) if not _es_modulo(frags[i])],
                    }
                    # Puntajes del reranker una sola vez por pregunta: no dependen
                    # de la variante, solo de qué fragmentos entran.
                    candidatos = sorted({i for o in primeras.values() for i in o[: max(_NS)]})
                    s = ce.predict([(p[idioma], frags[i].indexado) for i in candidatos], batch_size=16)
                    puntaje = dict(zip(candidatos, (float(x) for x in s), strict=True))

                    for nombre_mod, orden in primeras.items():
                        for n in _NS:
                            cabeza = orden[:n]
                            por_reranker = sorted(cabeza, key=lambda i: -puntaje[i])
                            for fusion in ("solo", "rrf"):
                                if fusion == "solo":
                                    nueva = por_reranker
                                else:
                                    nueva = _rrf(por_reranker, cabeza)
                                final = _al_final(nueva + orden[n:], frags, _es_test)
                                if nombre_mod == "al-final":
                                    final = _al_final(final, frags, _es_test, _es_modulo)
                                top = final[:_TOP]
                                archivos = [frags[i].file for i in top]
                                clave_v = f"{clave_m}/modulo-{nombre_mod}/rerank{n}/{fusion}"
                                filas.setdefault(clave_v, []).append(
                                    {
                                        "id": p["id"],
                                        "idioma": idioma,
                                        "top1": archivos[0] in p["archivos"],
                                        "top5": any(a in p["archivos"] for a in archivos),
                                        "simbolo_top1": frags[top[0]].file in p["archivos"]
                                        and _define(frags[top[0]].firma, p["simbolo"]),
                                        "simbolo_top5": any(
                                            frags[i].file in p["archivos"]
                                            and _define(frags[i].firma, p["simbolo"])
                                            for i in top
                                        ),
                                        "dentro_top5": any(
                                            frags[i].file in p["archivos"]
                                            and (
                                                _define(frags[i].firma, p["simbolo"])
                                                or frags[i].nombre.startswith(p["simbolo"] + ".")
                                                or f".{p['simbolo']}." in f".{frags[i].nombre}."
                                            )
                                            for i in top
                                        ),
                                        "devuelto": [
                                            f"{frags[i].file}:{frags[i].line} {frags[i].nombre or '(módulo)'}"
                                            for i in top
                                        ],
                                    }
                                )

    def resumen(fs: list[dict]) -> dict:
        def c(k, idioma=None):
            return sum(f[k] for f in fs if idioma is None or f["idioma"] == idioma)

        n = len(fs) // 2
        return {
            "simbolo_top5": c("simbolo_top5"),
            "top1": c("top1"),
            **{f"{k}_{i}": f"{c(k, i)}/{n}" for k in ("simbolo_top5", "dentro_top5", "simbolo_top1", "top1", "top5") for i in ("es", "en")},
        }

    tabla = sorted(
        ((n, resumen(f)) for n, f in filas.items()),
        key=lambda x: (x[1]["simbolo_top5"], x[1]["top1"]),
        reverse=True,
    )
    print("\n== variantes (validación), por símbolo en el top 5 ==")
    for n, r in tabla:
        actual = "  <- la de hoy" if n == "minilm/modulo-incluido/rerank30/solo" else ""
        print(f"{n:34s} {r}{actual}")

    print("\n== símbolos que la de hoy no encuentra (validación) ==")
    for f in filas["minilm/modulo-incluido/rerank30/solo"]:
        if not f["simbolo_top5"]:
            print(f'{f["id"]:>4} {f["idioma"]}  {f["devuelto"]}')
    print(f"\n{time.perf_counter() - t0:.0f}s")

    if args.salida:
        args.salida.write_text(
            json.dumps({"tabla": tabla, "detalle": filas}, indent=1, ensure_ascii=False),
            encoding="utf-8",
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
