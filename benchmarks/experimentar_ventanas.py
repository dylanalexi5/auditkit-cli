"""Tercera ronda: que el primer paso vea el fragmento entero (ventanas).

Diagnóstico que la motiva (ADR 0009). El modelo de embeddings lee 128 tokens
y trunca el resto. Lo que se embebe de una clase es encabezado + docstring +
código, así que de `HTTPAdapter` (requests) el primer paso ve el encabezado y
las dos primeras líneas del docstring ("The built-in HTTP Adapter for
urllib3..."), y no llega a `max_retries`, ~600 caracteres después. El
reranker sí lo leería, pero solo reordena los 30 primeros del embedding, y si
la clase no entra ahí, no hay nada que reordenar.

Variante: partir el texto de cada fragmento en ventanas que quepan en lo que
el modelo lee, cada una con el encabezado (ruta y nombre) delante, y darle al
fragmento la similitud de su mejor ventana. El reranker no cambia.

Criterio, fijado antes de correr (el mismo de la ronda anterior): sobre
validación gana más símbolo exacto en el top 5 (español + inglés); no vale
una variante que pierda más de 2 de archivo en el primer lugar. La ganadora
se confirma una vez sobre flask (`--set flask`).

Uso (necesita el extra `rag`):

    python benchmarks/experimentar_ventanas.py                  # validación
    python benchmarks/experimentar_ventanas.py --set flask --variantes hoy,v350
    python benchmarks/experimentar_ventanas.py --set requests --diagnostico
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

_AQUI = Path(__file__).parent
_SETS = {
    "validacion": _AQUI / "validacion.json",
    "flask": _AQUI / "preguntas_flask.json",
    "requests": _AQUI / "preguntas_requests.json",
}
_TOP = 5
_RERANK_N = 30

# Ventana = caracteres del cuerpo (sin contar el encabezado) y paso. ~350
# caracteres de código o docstring más un encabezado de ~100 caben en los 128
# tokens de MiniLM.
_VARIANTES = {
    "hoy": None,
    "v350": (350, 250),
    "v250": (250, 180),
}


def _define(firma: str, simbolo: str) -> bool:
    return re.match(rf"(async\s+)?(def|class)\s+{re.escape(simbolo)}\b", firma) is not None


def _clonar(url: str, commit: str, destino: Path) -> None:
    subprocess.run(["git", "init", "-q", str(destino)], check=True)
    subprocess.run(
        ["git", "-C", str(destino), "fetch", "-q", "--depth", "1", url, commit], check=True
    )
    subprocess.run(["git", "-C", str(destino), "checkout", "-q", "FETCH_HEAD"], check=True)


def _cargar(nombre: str) -> tuple[dict, list[dict]]:
    """Normaliza los dos formatos: validación (varios repos, `archivos`) y
    prueba (un repo, `archivo`)."""
    datos = json.loads(_SETS[nombre].read_text(encoding="utf-8"))
    if "repos" in datos:
        return datos["repos"], datos["preguntas"]
    repos = {nombre: {"url": datos["repo"], "commit": datos["commit"]}}
    preguntas = [
        {**p, "id": str(p["id"]), "repo": nombre, "archivos": [p["archivo"]]}
        for p in datos["preguntas"]
    ]
    return repos, preguntas


def _ventanas(texto: str, ancho: int, paso: int) -> list[str]:
    lineas = texto.split("\n")
    encabezado, cuerpo = "\n".join(lineas[:2]), "\n".join(lineas[2:])
    if len(cuerpo) <= ancho:
        return [texto]
    salida = []
    inicio = 0
    while True:
        salida.append(encabezado + "\n" + cuerpo[inicio : inicio + ancho])
        if inicio + ancho >= len(cuerpo):
            break
        inicio += paso
    return salida


def _al_final(orden: list[int], frags) -> list[int]:
    es_test = [is_test_code_path(tuple(f.file.split("/"))) for f in frags]
    return [i for i in orden if not es_test[i]] + [i for i in orden if es_test[i]]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--set", default="validacion", choices=sorted(_SETS))
    ap.add_argument("--variantes", default=",".join(_VARIANTES))
    ap.add_argument("--diagnostico", action="store_true")
    ap.add_argument("--salida", type=Path)
    args = ap.parse_args()

    from sentence_transformers import CrossEncoder, SentenceTransformer

    repos, preguntas = _cargar(args.set)
    variantes = args.variantes.split(",")
    modelo = SentenceTransformer(embedding_index._MODELO)
    ce = CrossEncoder(embedding_index._RERANKER, max_length=512)

    filas: dict[str, list[dict]] = {v: [] for v in variantes}
    costos: dict[str, float] = {}
    with tempfile.TemporaryDirectory() as tmp:
        corpus = {}
        for clave, r in repos.items():
            destino = Path(tmp) / clave
            _clonar(r["url"], r["commit"], destino)
            corpus[clave] = code_chunks.extraer(destino).fragmentos
            print(f"{clave}: {len(corpus[clave])} fragmentos", flush=True)

        emb: dict[tuple[str, str], tuple[np.ndarray, np.ndarray]] = {}
        for v in variantes:
            t0 = time.perf_counter()
            for clave, frags in corpus.items():
                if _VARIANTES[v] is None:
                    textos = [f.indexado for f in frags]
                    dueno = np.arange(len(frags))
                else:
                    textos, duenos = [], []
                    for i, f in enumerate(frags):
                        for w in _ventanas(f.indexado, *_VARIANTES[v]):
                            textos.append(w)
                            duenos.append(i)
                    dueno = np.array(duenos)
                m = np.asarray(modelo.encode(textos, batch_size=64), dtype="float32")
                m = m / (np.linalg.norm(m, axis=1, keepdims=True) + 1e-12)
                emb[(v, clave)] = (m, dueno)
                print(f"{v}/{clave}: {len(textos)} textos embebidos", flush=True)
            costos[v] = time.perf_counter() - t0

        cache_rr: dict[tuple[str, str, int], float] = {}
        for p in preguntas:
            frags = corpus[p["repo"]]
            for idioma in ("es", "en"):
                q = np.asarray(modelo.encode([p[idioma]]), dtype="float32").ravel()
                q = q / (np.linalg.norm(q) + 1e-12)
                for v in variantes:
                    m, dueno = emb[(v, p["repo"])]
                    sim_textos = m @ q
                    sim = np.full(len(frags), -9.0, dtype="float32")
                    np.maximum.at(sim, dueno, sim_textos)
                    primera = _al_final([int(i) for i in np.argsort(-sim)], frags)
                    cabeza = primera[:_RERANK_N]
                    faltan = [i for i in cabeza if (p["id"], idioma, i) not in cache_rr]
                    if faltan:
                        s = ce.predict([(p[idioma], frags[i].indexado) for i in faltan], batch_size=16)
                        for i, x in zip(faltan, s, strict=True):
                            cache_rr[(p["id"], idioma, i)] = float(x)
                    reord = sorted(cabeza, key=lambda i: -cache_rr[(p["id"], idioma, i)])
                    final = _al_final(reord + primera[_RERANK_N:], frags)
                    top = final[:_TOP]

                    def es_simbolo(i: int, frags=frags, p=p) -> bool:
                        return frags[i].file in p["archivos"] and _define(
                            frags[i].firma, p["simbolo"]
                        )

                    pos_simbolo = next((k for k, i in enumerate(primera) if es_simbolo(i)), None)
                    filas[v].append(
                        {
                            "id": p["id"],
                            "idioma": idioma,
                            "top1": frags[top[0]].file in p["archivos"],
                            "top5": any(frags[i].file in p["archivos"] for i in top),
                            "simbolo_top5": any(es_simbolo(i) for i in top),
                            "simbolo_en_primer_paso": pos_simbolo,
                            "devuelto": [
                                f"{frags[i].file}:{frags[i].line} {frags[i].nombre or '(módulo)'}"
                                for i in top
                            ],
                        }
                    )

    def resumen(fs: list[dict]) -> dict:
        def c(k, idioma=None):
            return sum(bool(f[k]) for f in fs if idioma is None or f["idioma"] == idioma)

        n = len(fs) // 2
        return {
            "simbolo_top5": c("simbolo_top5"),
            "top1": c("top1"),
            **{
                f"{k}_{i}": f"{c(k, i)}/{n}"
                for k in ("simbolo_top5", "top1", "top5")
                for i in ("es", "en")
            },
        }

    print(f"\n== {args.set}: variantes ==")
    for v in variantes:
        print(f"{v:6s} {resumen(filas[v])}  embeber: {costos[v]:.0f}s")

    if args.diagnostico:
        print("\n== diagnóstico: dónde queda el símbolo esperado en el primer paso (antes del reranker) ==")
        for k, f in enumerate(filas[variantes[0]]):
            fila = f"{f['id']:>4} {f['idioma']}"
            for v in variantes:
                g = filas[v][k]
                pos = g["simbolo_en_primer_paso"]
                marca = "ok" if g["simbolo_top5"] else "NO"
                fila += f"  {v}: {marca} (puesto {pos + 1 if pos is not None else '-'})"
            print(fila)

    if args.salida:
        args.salida.write_text(
            json.dumps({"costos": costos, "detalle": filas}, indent=1, ensure_ascii=False),
            encoding="utf-8",
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
