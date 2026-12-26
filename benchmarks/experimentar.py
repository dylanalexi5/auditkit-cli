"""Compara variantes de ordenamiento de `--ask` sobre el set de VALIDACIÓN.

No toca `psf/requests`: ese es el set de prueba y se corre una sola vez, al
final, con `medir_ask.py` y la variante que gane acá. Elegir mirando la prueba
sería ajustar la respuesta al examen.

Variantes que cruza:

- texto del fragmento: el código crudo (como hoy) o con un encabezado de
  ruta + nombre calificado + docstring, más un fragmento por módulo;
- modelo de embeddings;
- tests: mezclados con el resto, o detrás del código del proyecto;
- BM25 combinado con los embeddings por fusión de rankings (RRF);
- reranker cross-encoder sobre los primeros 30.

Uso (necesita el extra `rag`):

    python benchmarks/experimentar.py --salida experimento.json
"""

import argparse
import ast
import json
import math
import re
import subprocess
import sys
import tempfile
import time
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from auditor.core.repo_context import is_test_fixture_path

_VALIDACION = Path(__file__).with_name("validacion.json")
_MAX_CARACTERES = 1500
_TOP = 5
_RERANK_N = 30


@dataclass(frozen=True)
class Frag:
    file: str
    line: int
    nombre: str
    crudo: str
    enriquecido: str
    es_modulo: bool


def _palabras(identificador: str) -> str:
    """`raise_for_status` -> `raise for status`; `HTTPAdapter` -> `HTTP Adapter`."""
    s = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", identificador)
    s = re.sub(r"([A-Z]+)([A-Z][a-z])", r"\1 \2", s)
    return " ".join(p for p in re.split(r"[_\W]+", s) if p)


def _encabezado(rel: str, nombre: str, doc: str | None) -> str:
    ruta = rel.removesuffix(".py")
    partes = [f"{rel} :: {nombre}", f"{_palabras(ruta)} {_palabras(nombre)}"]
    if doc:
        partes.append(doc.strip())
    return "\n".join(partes)


def _fragmentos(root: Path) -> list[Frag]:
    salida: list[Frag] = []
    for py in sorted(root.rglob("*.py")):
        if not py.is_file():
            continue
        partes = py.relative_to(root).parts
        if is_test_fixture_path(partes):
            continue
        try:
            fuente = py.read_text(encoding="utf-8", errors="ignore")
            arbol = ast.parse(fuente)
        except (SyntaxError, ValueError, OSError):
            continue
        rel = "/".join(partes)
        lineas = fuente.splitlines()

        # Fragmento de módulo: docstring + nombres asignados a nivel superior.
        # Lo que vive fuera de funciones (un dict de códigos, constantes) hoy
        # no es buscable.
        doc_mod = ast.get_docstring(arbol)
        asignados = []
        for n in arbol.body:
            if isinstance(n, ast.Assign):
                asignados += [t.id for t in n.targets if isinstance(t, ast.Name)]
            elif isinstance(n, ast.AnnAssign) and isinstance(n.target, ast.Name):
                asignados.append(n.target.id)
        if doc_mod or asignados:
            cuerpo = (doc_mod or "") + "\n" + " ".join(asignados)
            salida.append(
                Frag(rel, 1, "<módulo>", "", _encabezado(rel, "módulo", cuerpo)[:_MAX_CARACTERES], True)
            )

        def visitar(nodo, prefijo: str, rel=rel, lineas=lineas) -> None:
            for hijo in ast.iter_child_nodes(nodo):
                if isinstance(hijo, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
                    nombre = f"{prefijo}{hijo.name}"
                    fin = getattr(hijo, "end_lineno", None) or hijo.lineno
                    crudo = "\n".join(lineas[hijo.lineno - 1 : fin])[:_MAX_CARACTERES]
                    doc = ast.get_docstring(hijo)
                    enr = (_encabezado(rel, nombre, doc) + "\n" + crudo)[:_MAX_CARACTERES]
                    salida.append(Frag(rel, hijo.lineno, nombre, crudo, enr, False))
                    visitar(hijo, nombre + ".", rel, lineas)
                else:
                    visitar(hijo, prefijo, rel, lineas)

        visitar(arbol, "")
    return salida


_TEST_NOMBRE = re.compile(r"(^test_.*|.*_test|^conftest)\.py$")


def _es_test(rel: str) -> bool:
    partes = rel.split("/")
    return any(p in ("tests", "test") for p in partes[:-1]) or bool(_TEST_NOMBRE.match(partes[-1]))


_VACIAS = frozenset(
    ["dónde", "donde", "se", "lo", "la", "el", "los", "las", "de", "del", "un", "una", "que", "en", "y", "o", "a", "al", "por", "para", "con", "como", "where", "does", "it", "is", "the", "an", "of", "to", "in", "and", "or", "for", "with", "how", "which", "what", "are", "do"]
)


def _tokens(texto: str) -> list[str]:
    return [
        t.lower()
        for t in re.findall(r"[A-Za-zÀ-ÿ0-9]+", _palabras(texto))
        if t.lower() not in _VACIAS and len(t) > 1
    ]


class BM25:
    def __init__(self, docs: list[str], k1: float = 1.5, b: float = 0.75):
        self.docs = [Counter(_tokens(d)) for d in docs]
        self.largo = np.array([sum(c.values()) for c in self.docs], dtype=float)
        self.prom = float(self.largo.mean()) if len(self.docs) else 0.0
        df = Counter(t for c in self.docs for t in c)
        n = len(self.docs)
        self.idf = {t: math.log(1 + (n - f + 0.5) / (f + 0.5)) for t, f in df.items()}
        self.k1, self.b = k1, b

    def puntajes(self, consulta: str) -> np.ndarray:
        q = _tokens(consulta)
        out = np.zeros(len(self.docs))
        for i, c in enumerate(self.docs):
            s = 0.0
            for t in q:
                f = c.get(t)
                if f:
                    norm = f + self.k1 * (1 - self.b + self.b * self.largo[i] / self.prom)
                    s += self.idf[t] * f * (self.k1 + 1) / norm
            out[i] = s
        return out


_MODELOS = {
    "minilm": ("paraphrase-multilingual-MiniLM-L12-v2", "", ""),
    "e5-small": ("intfloat/multilingual-e5-small", "query: ", "passage: "),
    "e5-base": ("intfloat/multilingual-e5-base", "query: ", "passage: "),
    "bge-m3": ("BAAI/bge-m3", "", ""),
}
_RERANKERS = {
    "mmarco": "cross-encoder/mmarco-mMiniLMv2-L12-H384-v1",
    "bge-rr": "BAAI/bge-reranker-v2-m3",
}


def _norm(v):
    return v / (np.linalg.norm(v, axis=1, keepdims=True) + 1e-12)


def _rrf(*rankings_y_pesos, k: int = 60) -> np.ndarray:
    n = len(rankings_y_pesos[0][0])
    s = np.zeros(n)
    for orden, peso in rankings_y_pesos:
        rango = np.empty(n)
        rango[orden] = np.arange(n)
        s += peso / (k + rango + 1)
    return np.argsort(-s)


def _tests_al_final(orden: np.ndarray, frags: list[Frag]) -> np.ndarray:
    prod = [i for i in orden if not _es_test(frags[i].file)]
    tst = [i for i in orden if _es_test(frags[i].file)]
    return np.array(prod + tst)


def _clonar(url: str, commit: str, destino: Path) -> None:
    subprocess.run(["git", "init", "-q", str(destino)], check=True)
    subprocess.run(["git", "-C", str(destino), "fetch", "-q", "--depth", "1", url, commit], check=True)
    subprocess.run(["git", "-C", str(destino), "checkout", "-q", "FETCH_HEAD"], check=True)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--salida", type=Path)
    ap.add_argument("--modelos", default="minilm,e5-small,e5-base,bge-m3")
    ap.add_argument("--rerankers", default="mmarco,bge-rr")
    # `modelo@N` fija max_seq_length en N tokens (p. ej. `bge-m3@256`).
    ap.add_argument("--textos", default="crudo,enriquecido")
    ap.add_argument(
        "--rerank-sobre", default="", help="primeras etapas a rerankear; vacío = las 2 mejores"
    )
    args = ap.parse_args()

    from sentence_transformers import CrossEncoder, SentenceTransformer

    datos = json.loads(_VALIDACION.read_text(encoding="utf-8"))
    preguntas = datos["preguntas"]
    repo_de = {p["id"]: p["repo"] for p in preguntas}
    resultados: dict[str, list[dict]] = {}
    costos: dict[str, float] = {}

    def registrar(nombre: str, filas: list[dict]) -> None:
        resultados.setdefault(nombre, []).extend(filas)

    with tempfile.TemporaryDirectory() as tmp:
        corpus = {}
        for clave, r in datos["repos"].items():
            destino = Path(tmp) / clave
            _clonar(r["url"], r["commit"], destino)
            frags = _fragmentos(destino)
            corpus[clave] = frags
            print(f"{clave}: {len(frags)} fragmentos", flush=True)

        bm25 = {
            (c, t): BM25([getattr(f, t) or f.enriquecido for f in fr])
            for c, fr in corpus.items()
            for t in ("crudo", "enriquecido")
        }

        def evaluar(orden_por_pregunta: dict[tuple[str, str], np.ndarray], nombre: str) -> None:
            filas = []
            for p in preguntas:
                frags = corpus[p["repo"]]
                for idioma in ("es", "en"):
                    orden = orden_por_pregunta[(p["id"], idioma)][:_TOP]
                    archivos = [frags[i].file for i in orden]
                    filas.append(
                        {
                            "id": p["id"],
                            "idioma": idioma,
                            "top1": archivos[0] in p["archivos"],
                            "top5": any(a in p["archivos"] for a in archivos),
                            "devuelto": [f"{frags[i].file}:{frags[i].line} {frags[i].nombre}" for i in orden],
                        }
                    )
            registrar(nombre, filas)
            r = _resumen(filas)
            print(f"{nombre:55s} {r}", flush=True)

        primeras: dict[str, dict] = {}
        for clave_m in args.modelos.split(","):
            base_m, _, seq = clave_m.partition("@")
            nombre_m, pre_q, pre_d = _MODELOS[base_m]
            t0 = time.perf_counter()
            modelo = SentenceTransformer(nombre_m)
            if seq:
                modelo.max_seq_length = int(seq)
            elif base_m == "bge-m3":
                modelo.max_seq_length = 512
            print(f"\n{clave_m}: max_seq_length={modelo.max_seq_length}", flush=True)
            for texto in args.textos.split(","):
                if base_m == "bge-m3" and texto == "crudo":
                    continue
                t1 = time.perf_counter()
                emb = {}
                for c, fr in corpus.items():
                    docs = [pre_d + (getattr(f, texto) or f.enriquecido) for f in fr]
                    if texto == "crudo":
                        # Igual que hoy: sin fragmentos de módulo.
                        docs = [pre_d + f.crudo if not f.es_modulo else "" for f in fr]
                    emb[c] = _norm(np.asarray(modelo.encode(docs, batch_size=32), dtype="float32"))
                costos[f"{clave_m}/{texto}/embeber"] = time.perf_counter() - t1
                ordenes_emb, ordenes_hib, ordenes_hib_half = {}, {}, {}
                for p in preguntas:
                    fr = corpus[p["repo"]]
                    for idioma in ("es", "en"):
                        q = _norm(np.asarray(modelo.encode([pre_q + p[idioma]]), dtype="float32"))
                        sim = (emb[p["repo"]] @ q.T).ravel()
                        if texto == "crudo":
                            sim = np.where([f.es_modulo for f in fr], -9.0, sim)
                        o_emb = np.argsort(-sim)
                        bm = bm25[(p["repo"], texto)].puntajes(p[idioma])
                        if texto == "crudo":
                            bm = np.where([f.es_modulo for f in fr], -1.0, bm)
                        o_bm = np.argsort(-bm)
                        ordenes_emb[(p["id"], idioma)] = o_emb
                        ordenes_hib[(p["id"], idioma)] = _rrf((o_emb, 1.0), (o_bm, 1.0))
                        ordenes_hib_half[(p["id"], idioma)] = _rrf((o_emb, 1.0), (o_bm, 0.5))
                for etiqueta, ords in (
                    ("emb", ordenes_emb),
                    ("hib1", ordenes_hib),
                    ("hib.5", ordenes_hib_half),
                ):
                    base = f"{clave_m}/{texto}/{etiqueta}"
                    evaluar(ords, base)
                    tf = {k: _tests_al_final(v, corpus[repo_de[k[0]]]) for k, v in ords.items()}
                    evaluar(tf, base + "/tests-al-final")
                    primeras[base + "/tests-al-final"] = tf
                    primeras[base] = ords
            costos[f"{clave_m}/total"] = time.perf_counter() - t0
            del modelo

        # Reranker sobre las dos mejores primeras etapas por top1.
        def puntaje(nombre: str) -> tuple[int, int]:
            f = resultados[nombre]
            return (sum(x["top1"] for x in f), sum(x["top5"] for x in f))

        candidatas = (
            args.rerank_sobre.split(",")
            if args.rerank_sobre
            else sorted(primeras, key=puntaje, reverse=True)[:2]
        )
        print(f"\nprimeras etapas para rerankear: {candidatas}", flush=True)
        textos_por = {"crudo": "crudo", "enriquecido": "enriquecido"}
        for clave_r in args.rerankers.split(","):
            t0 = time.perf_counter()
            ce = CrossEncoder(_RERANKERS[clave_r], max_length=512)
            for cand in candidatas:
                texto = textos_por[cand.split("/")[1]]
                ords = primeras[cand]
                nuevas = {}
                for p in preguntas:
                    fr = corpus[p["repo"]]
                    for idioma in ("es", "en"):
                        top = list(ords[(p["id"], idioma)][:_RERANK_N])
                        pares = [(p[idioma], getattr(fr[i], texto) or fr[i].enriquecido) for i in top]
                        s = ce.predict(pares, batch_size=16)
                        rer = [top[j] for j in np.argsort(-np.asarray(s))]
                        resto = list(ords[(p["id"], idioma)][_RERANK_N:])
                        orden = np.array(rer + resto)
                        if "tests-al-final" in cand:
                            orden = _tests_al_final(orden, fr)
                        nuevas[(p["id"], idioma)] = orden
                evaluar(nuevas, f"{cand}/rerank-{clave_r}")
            costos[f"rerank-{clave_r}/total"] = time.perf_counter() - t0

    tabla = sorted(
        ((n, _resumen(f)) for n, f in resultados.items()),
        key=lambda x: (x[1]["top1"], x[1]["top5"]),
        reverse=True,
    )
    print("\n== ranking de variantes (validación) ==")
    for n, r in tabla:
        print(f"{n:60s} {r}")
    print("\n== costos (s) ==")
    for k, v in costos.items():
        print(f"{k}: {v:.1f}")

    if args.salida:
        args.salida.write_text(
            json.dumps({"tabla": tabla, "costos": costos, "detalle": resultados}, indent=1, ensure_ascii=False),
            encoding="utf-8",
        )
    return 0


def _resumen(filas: list[dict]) -> dict:
    def c(clave, idioma=None):
        sub = [f for f in filas if idioma is None or f["idioma"] == idioma]
        return sum(f[clave] for f in sub)

    n = len(filas) // 2
    return {
        "top1": c("top1"),
        "top5": c("top5"),
        "top1_es": f"{c('top1', 'es')}/{n}",
        "top1_en": f"{c('top1', 'en')}/{n}",
        "top5_es": f"{c('top5', 'es')}/{n}",
        "top5_en": f"{c('top5', 'en')}/{n}",
    }


if __name__ == "__main__":
    raise SystemExit(main())
