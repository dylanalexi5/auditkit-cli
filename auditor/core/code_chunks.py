"""Trocea el código del repo en fragmentos indexables (ADR 0005, `--ask`).

Un fragmento es una función, un método o una clase, con su `archivo:línea` y
su texto fuente. Es lo que `--ask` embebe para ordenar por similitud contra
una pregunta en lenguaje natural.

**Por qué no reusa `symbol_index.py`.** Ese módulo responde "¿qué nombres
exporta este paquete?" y por eso mira solo definiciones de nivel superior:
`click.echo` significa un nombre exportado, no cualquier método enterrado en
una clase (ADR 0004). Acá la pregunta es otra —"¿dónde está el código que
habla de esto?"— y la respuesta a "¿dónde maneja reintentos de conexión?"
suele vivir justamente en un método (`HTTPAdapter.send`). Son dos preguntas
distintas sobre el mismo árbol, con criterios de inclusión opuestos, así que
son dos módulos.

Este módulo no decide nada: devuelve fragmentos. Quien pregunta es quien
juzga si la respuesta está entre ellos.
"""

import ast
import re
from dataclasses import dataclass
from pathlib import Path

from auditor.core.repo_context import is_test_fixture_path

# Tope de fragmentos. `psf/black` mide 3033 y tarda 25.5s en embeberse
# (ADR 0003); un monorepo sin tope cuelga la corrida. Cuando se corta hay que
# decirlo: con el corpus truncado, "no aparece en los resultados" deja de
# significar "no está en el repo".
_MAX_FRAGMENTOS = 3000

# El modelo trunca a 256 tokens de todas formas. Mandarle 40 KB de una sola
# función es gasto puro, y el recorte mantiene acotado lo que se muestra.
_MAX_CARACTERES = 1500


@dataclass(frozen=True)
class Fragmento:
    file: str
    line: int
    firma: str
    # El código tal cual, para mostrar. No es lo que se embebe.
    texto: str
    # `Clase.metodo`, o `""` para un fragmento de módulo.
    nombre: str = ""
    # Lo que ve el modelo: encabezado + docstring + código (ver `_indexado`).
    # Vacío solo en fragmentos armados a mano en tests; `ask` cae a `texto`.
    indexado: str = ""


@dataclass(frozen=True)
class Corpus:
    fragmentos: tuple[Fragmento, ...]
    archivos_leidos: int
    truncado: bool


def _firma(lineas: list[str], nodo: ast.AST) -> str:
    """La primera línea de la definición, sin el cuerpo.

    Va al reporte para que el lector ubique el fragmento sin leer las 40
    líneas que siguen.
    """
    return lineas[nodo.lineno - 1].strip()


def _texto(lineas: list[str], nodo: ast.AST) -> str:
    fin = getattr(nodo, "end_lineno", None) or nodo.lineno
    return "\n".join(lineas[nodo.lineno - 1 : fin])[:_MAX_CARACTERES]


def _palabras(identificador: str) -> str:
    """`raise_for_status` -> `raise for status`; `HTTPAdapter` -> `HTTP Adapter`.

    Un identificador pegado es un token raro para el modelo; partido en
    palabras se parece a como alguien lo preguntaría.
    """
    s = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", identificador)
    s = re.sub(r"([A-Z]+)([A-Z][a-z])", r"\1 \2", s)
    return " ".join(p for p in re.split(r"[_\W]+", s) if p)


def _indexado(relativo: str, nombre: str, doc: str | None, codigo: str) -> str:
    """Encabezado (ruta + nombre calificado, también partidos en palabras) +
    docstring + código, recortado al mismo tope que el texto.

    Medido sobre el set de validación (click y httpx, ver
    `benchmarks/experimentar.py`): el código crudo solo le dice al modelo
    *cómo* está escrito algo; la ruta, el nombre y el docstring le dicen *de
    qué trata*, y van primero porque el modelo trunca por el final.
    """
    ruta = relativo.removesuffix(".py")
    partes = [f"{relativo} :: {nombre}", f"{_palabras(ruta)} {_palabras(nombre)}"]
    if doc:
        partes.append(doc.strip())
    if codigo:
        partes.append(codigo)
    return "\n".join(partes)[:_MAX_CARACTERES]


def _fragmento_de_modulo(relativo: str, arbol: ast.Module) -> Fragmento | None:
    """Docstring del módulo + nombres asignados a nivel superior.

    Lo que vive fuera de funciones y clases —un diccionario de códigos de
    estado, una tabla de constantes— no tenía fragmento y por eso no era
    buscable. Sin docstring ni asignaciones, no hay nada que agregar.
    """
    doc = ast.get_docstring(arbol)
    nombres: list[str] = []
    for nodo in arbol.body:
        if isinstance(nodo, ast.Assign):
            nombres += [t.id for t in nodo.targets if isinstance(t, ast.Name)]
        elif isinstance(nodo, ast.AnnAssign) and isinstance(nodo.target, ast.Name):
            nombres.append(nodo.target.id)
    if not doc and not nombres:
        return None
    cuerpo = ((doc or "") + "\n" + " ".join(nombres)).strip()
    primera = (doc or "").strip().splitlines()[0] if doc else ", ".join(nombres)
    return Fragmento(
        file=relativo,
        line=1,
        firma=f"(módulo) {primera}"[:120],
        texto=cuerpo[:_MAX_CARACTERES],
        nombre="",
        indexado=_indexado(relativo, "módulo", cuerpo, ""),
    )


def extraer(root: Path, max_fragmentos: int = _MAX_FRAGMENTOS) -> Corpus:
    """Recorre el repo y devuelve los fragmentos indexables.

    Un archivo que no parsea se saltea en silencio, mismo criterio que
    `deps_check` y `symbol_index`: `psf/black` tiene `.py` inválidos a
    propósito como input de tests.
    """
    fragmentos: list[Fragmento] = []
    archivos = 0
    truncado = False

    def agregar(fragmento: Fragmento) -> bool:
        nonlocal truncado
        if len(fragmentos) >= max_fragmentos:
            truncado = True
            return False
        fragmentos.append(fragmento)
        return True

    for py_file in sorted(root.rglob("*.py")):
        # `rglob("*.py")` también devuelve DIRECTORIOS terminados en `.py`;
        # leerlos revienta con PermissionError en Windows e IsADirectoryError
        # en POSIX. Mismo bug que apareció en `symbol_index` (ADR 0004).
        if not py_file.is_file():
            continue
        partes = py_file.relative_to(root).parts
        if is_test_fixture_path(partes):
            continue

        try:
            fuente = py_file.read_text(encoding="utf-8", errors="ignore")
            tree = ast.parse(fuente)
        except (SyntaxError, ValueError, OSError):
            continue

        archivos += 1
        relativo = "/".join(partes)
        lineas = fuente.splitlines()

        modulo = _fragmento_de_modulo(relativo, tree)
        if modulo is not None and not agregar(modulo):
            break

        # En profundidad y con el nombre calificado (`Clase.metodo`): el
        # nombre entra al texto indexado, y un método suelto sin su clase
        # pierde la mitad de lo que dice.
        def recorrer(nodo: ast.AST, prefijo: str, relativo=relativo, lineas=lineas) -> bool:
            for hijo in ast.iter_child_nodes(nodo):
                if isinstance(hijo, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
                    nombre = f"{prefijo}{hijo.name}"
                    codigo = _texto(lineas, hijo)
                    frag = Fragmento(
                        file=relativo,
                        line=hijo.lineno,
                        firma=_firma(lineas, hijo),
                        texto=codigo,
                        nombre=nombre,
                        indexado=_indexado(relativo, nombre, ast.get_docstring(hijo), codigo),
                    )
                    if not agregar(frag) or not recorrer(hijo, nombre + "."):
                        return False
                elif not recorrer(hijo, prefijo):
                    return False
            return True

        recorrer(tree, "")
        if truncado:
            break

    return Corpus(
        fragmentos=tuple(fragmentos), archivos_leidos=archivos, truncado=truncado
    )
