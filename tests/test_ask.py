"""Tests del comando --ask (ADR 0005).

Ninguno carga el modelo real: el encoder viene inyectado, mismo patron que
`client=` en triage_agent.py y `encoder=` en embedding_index.py.
"""

import dataclasses
import json
from pathlib import Path

import numpy as np
import pytest

from auditor import ask
from auditor.core import embedding_index


@pytest.fixture(autouse=True)
def _reranker_identidad(monkeypatch: pytest.MonkeyPatch):
    """Ningún test de este archivo carga el reranker real: por defecto deja el
    orden del embedding tal cual. Los que prueban el reranker pasan el suyo."""
    monkeypatch.setattr(
        embedding_index, "_cargar_reranker", lambda: lambda _q, textos: [-i for i in range(len(textos))]
    )
    monkeypatch.setattr(embedding_index, "_reranker_cacheado", None)


def _encoder_falso(mapa: dict[str, list[float]]):
    """Vector por texto. Lo que se embebe de un fragmento es encabezado +
    docstring + código (`Fragmento.indexado`), así que el mapa se arma con el
    código y acá se busca la clave más larga contenida en el texto."""

    def vector(texto: str):
        if texto in mapa:
            return mapa[texto]
        clave = max((k for k in mapa if k in texto), key=len)
        return mapa[clave]

    def encode(textos: list[str]):
        return np.vstack([np.array(vector(t), dtype="float32") for t in textos])

    return encode


def test_buscar_devuelve_los_fragmentos_ordenados_por_similitud(
    tmp_path: Path,
) -> None:
    (tmp_path / "mod.py").write_text(
        "def reintentar(req):\n    pass\n\n\ndef formatear(x):\n    pass\n",
        encoding="utf-8",
    )
    encoder = _encoder_falso(
        {
            "reintentos": [1.0, 0.0],
            "def reintentar(req):\n    pass": [1.0, 0.0],
            "def formatear(x):\n    pass": [0.0, 1.0],
        }
    )

    respuesta = ask.buscar(tmp_path, "reintentos", top_n=5, encoder=encoder)

    assert [f.firma for f, _ in respuesta.fragmentos] == [
        "def reintentar(req):",
        "def formatear(x):",
    ]
    assert respuesta.fragmentos[0][1] == pytest.approx(1.0, abs=1e-6)


def test_buscar_en_un_repo_sin_codigo_no_toca_el_modelo(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Carga perezosa: un repo sin un solo fragmento indexable no paga los
    7.6s del modelo. Mismo criterio con el que el agente de triage no gasto
    una llamada de API en pallets/click."""

    def _boom():
        raise AssertionError("no deberia cargar el modelo sin fragmentos")

    monkeypatch.setattr(embedding_index, "_cargar_encoder", _boom)
    (tmp_path / "README.md").write_text("# sin codigo\n", encoding="utf-8")

    respuesta = ask.buscar(tmp_path, "lo que sea", top_n=5)

    assert respuesta.fragmentos == ()


def test_el_texto_de_salida_dice_que_no_juzga(tmp_path: Path) -> None:
    """La advertencia no es decorativa: es la diferencia entre esto y el
    Paso 2 que el ADR 0003 descarto. Si el usuario lee la lista como un
    veredicto, volvimos al error medido."""
    (tmp_path / "mod.py").write_text("def f():\n    pass\n", encoding="utf-8")
    encoder = _encoder_falso({"q": [1.0, 0.0], "def f():\n    pass": [1.0, 0.0]})

    salida = ask.to_texto(ask.buscar(tmp_path, "q", top_n=5, encoder=encoder))

    assert "no te dice si algo es cierto" in salida


def test_el_texto_de_salida_cita_archivo_y_linea(tmp_path: Path) -> None:
    (tmp_path / "mod.py").write_text("\n\ndef enviar():\n    pass\n", encoding="utf-8")
    encoder = _encoder_falso({"q": [1.0, 0.0], "def enviar():\n    pass": [1.0, 0.0]})

    salida = ask.to_texto(ask.buscar(tmp_path, "q", top_n=5, encoder=encoder))

    assert "mod.py:3" in salida
    assert "def enviar():" in salida


def test_el_texto_de_salida_no_inventa_un_porcentaje(tmp_path: Path) -> None:
    """La similitud es una distancia coseno, no una probabilidad de que la
    respuesta sea correcta. Mostrarla como porcentaje invita a leerla como lo
    segundo."""
    (tmp_path / "mod.py").write_text("def f():\n    pass\n", encoding="utf-8")
    encoder = _encoder_falso({"q": [1.0, 0.0], "def f():\n    pass": [0.0, 1.0]})

    salida = ask.to_texto(ask.buscar(tmp_path, "q", top_n=5, encoder=encoder))

    assert "%" not in salida


def test_el_texto_declara_cuando_el_corpus_quedo_truncado(tmp_path: Path) -> None:
    """Con el corpus cortado, "no aparece en los resultados" deja de
    significar "no esta en el repo"."""
    (tmp_path / "mod.py").write_text(
        "".join(f"def f{i}():\n    pass\n" for i in range(5)), encoding="utf-8"
    )
    encoder = _encoder_falso(
        {"q": [1.0, 0.0], **{f"def f{i}():\n    pass": [1.0, 0.0] for i in range(5)}}
    )

    respuesta = ask.buscar(tmp_path, "q", top_n=5, max_fragmentos=2, encoder=encoder)
    salida = ask.to_texto(respuesta)

    assert respuesta.truncado is True
    assert "truncado" in salida.lower()


def test_sin_resultados_lo_dice_en_vez_de_imprimir_una_lista_vacia(
    tmp_path: Path,
) -> None:
    (tmp_path / "README.md").write_text("# sin codigo\n", encoding="utf-8")

    salida = ask.to_texto(ask.buscar(tmp_path, "q", top_n=5))

    assert "no se encontró código indexable" in salida


def test_la_salida_json_lleva_ubicacion_y_similitud(tmp_path: Path) -> None:
    (tmp_path / "mod.py").write_text("def enviar():\n    pass\n", encoding="utf-8")
    encoder = _encoder_falso({"q": [1.0, 0.0], "def enviar():\n    pass": [1.0, 0.0]})

    datos = json.loads(ask.to_json(ask.buscar(tmp_path, "q", top_n=5, encoder=encoder)))

    assert datos["pregunta"] == "q"
    assert datos["fragmentos"][0]["file"] == "mod.py"
    assert datos["fragmentos"][0]["line"] == 1
    assert datos["fragmentos"][0]["similitud"] == pytest.approx(1.0, abs=1e-6)
    assert "no te dice si algo es cierto" in datos["advertencia"]


# ---------------------------------------------------------------------------
# Huecos que encontro el mutation testing.
# ---------------------------------------------------------------------------


def test_la_respuesta_es_inmutable(tmp_path: Path) -> None:
    (tmp_path / "mod.py").write_text("def f():\n    pass\n", encoding="utf-8")
    encoder = _encoder_falso({"q": [1.0, 0.0], "def f():\n    pass": [1.0, 0.0]})

    respuesta = ask.buscar(tmp_path, "q", top_n=1, encoder=encoder)

    with pytest.raises(dataclasses.FrozenInstanceError):
        respuesta.truncado = True  # type: ignore[misc]


def test_por_defecto_devuelve_cinco_fragmentos(tmp_path: Path) -> None:
    """`_TOP_N = 5` -> 4 / 6 sobrevivia: todos los tests pasaban `top_n`
    explicito, asi que el default no se ejercitaba nunca. Literal 5 a
    proposito, no ask._TOP_N: comparar contra la constante que el mutante
    altera es tautologico."""
    (tmp_path / "mod.py").write_text(
        "".join(f"def f{i}():\n    pass\n\n\n" for i in range(8)), encoding="utf-8"
    )
    encoder = _encoder_falso(
        {"q": [1.0, 0.0], **{f"def f{i}():\n    pass": [1.0, 0.0] for i in range(8)}}
    )

    respuesta = ask.buscar(tmp_path, "q", encoder=encoder)

    assert len(respuesta.fragmentos) == 5


def test_un_repo_con_codigo_pero_sin_definiciones_lo_dice_distinto(
    tmp_path: Path,
) -> None:
    """`archivos_leidos == 0` -> `>= 0` sobrevivia. Son dos situaciones
    distintas y el mensaje tiene que distinguirlas: "no hay codigo que
    indexar" no es lo mismo que "hay codigo pero no hay ninguna funcion"."""
    # Sin docstring ni asignaciones de nivel superior: tampoco hay fragmento
    # de módulo.
    (tmp_path / "mod.py").write_text("print(1)\n", encoding="utf-8")

    respuesta = ask.buscar(tmp_path, "q", top_n=5)
    salida = ask.to_texto(respuesta)

    assert respuesta.archivos_leidos == 1
    assert respuesta.fragmentos == ()
    assert "no se encontró código indexable" not in salida
    assert "ningún fragmento" in salida


def test_el_json_no_escapa_los_acentos(tmp_path: Path) -> None:
    r"""`ensure_ascii=False` -> `True` sobrevivia. Todo este proyecto reporta
    en español: con `True`, la advertencia y las preguntas salen como
    `\u00f3` y el JSON deja de ser legible para un humano."""
    (tmp_path / "mod.py").write_text("def f():\n    pass\n", encoding="utf-8")
    encoder = _encoder_falso(
        {"¿dónde?": [1.0, 0.0], "def f():\n    pass": [1.0, 0.0]}
    )

    crudo = ask.to_json(ask.buscar(tmp_path, "¿dónde?", top_n=1, encoder=encoder))

    assert "¿dónde?" in crudo
    assert "\\u" not in crudo


def test_la_similitud_del_json_se_redondea_a_seis_decimales(tmp_path: Path) -> None:
    """`round(similitud, 6)` -> 5 / 7 sobrevivian: los demas tests comparan
    con `pytest.approx`, que por definicion no ve la precision.

    El vector [1, 2] normalizado da 1/sqrt(5) = 0.4472135954..., que tiene
    decimales de sobra para distinguir los tres redondeos. No es fragil: sale
    de un encoder fijo, no del modelo real.
    """
    (tmp_path / "mod.py").write_text("def f():\n    pass\n", encoding="utf-8")

    encoder = _encoder_falso({"q": [1.0, 0.0], "def f():\n    pass": [1.0, 2.0]})

    datos = json.loads(ask.to_json(ask.buscar(tmp_path, "q", top_n=1, encoder=encoder)))

    assert datos["fragmentos"][0]["similitud"] == 0.447214


def test_los_tests_van_detras_del_codigo_del_proyecto(tmp_path: Path) -> None:
    """En requests los tests llenaban hasta cuatro de los cinco lugares: se
    parecen más a la pregunta porque la nombran. Van al final, sin
    esconderse."""
    (tmp_path / "pkg").mkdir()
    (tmp_path / "tests").mkdir()
    (tmp_path / "pkg" / "red.py").write_text("def reintentar():\n    pass\n", encoding="utf-8")
    (tmp_path / "tests" / "test_red.py").write_text(
        "def test_reintentar():\n    pass\n", encoding="utf-8"
    )
    encoder = _encoder_falso(
        {
            "q": [1.0, 0.0],
            "def reintentar():\n    pass": [0.5, 1.0],
            "def test_reintentar():\n    pass": [1.0, 0.0],
        }
    )

    respuesta = ask.buscar(tmp_path, "q", top_n=5, encoder=encoder)

    assert [f.file for f, _ in respuesta.fragmentos] == ["pkg/red.py", "tests/test_red.py"]
    # La similitud que se muestra sigue siendo la cruda de cada uno.
    assert respuesta.fragmentos[1][1] == pytest.approx(1.0, abs=1e-6)


def test_si_solo_hay_tests_igual_aparecen(tmp_path: Path) -> None:
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_x.py").write_text("def test_x():\n    pass\n", encoding="utf-8")
    encoder = _encoder_falso({"q": [1.0, 0.0], "def test_x():\n    pass": [1.0, 0.0]})

    respuesta = ask.buscar(tmp_path, "q", top_n=5, encoder=encoder)

    assert [f.file for f, _ in respuesta.fragmentos] == ["tests/test_x.py"]


def test_se_embebe_el_texto_indexado_y_no_solo_el_codigo(tmp_path: Path) -> None:
    """La palabra de la pregunta está en el docstring y en el nombre, no en
    el código: si se embebiera solo `texto`, el encoder no la vería."""
    (tmp_path / "mod.py").write_text(
        'def netrc_auth():\n    """Lee credenciales."""\n    return 1\n', encoding="utf-8"
    )
    vistos: list[str] = []

    def encode(textos):
        vistos.extend(textos)
        return np.ones((len(textos), 2), dtype="float32")

    ask.buscar(tmp_path, "q", top_n=1, encoder=encode)

    assert any("mod.py :: netrc_auth" in t and "Lee credenciales." in t for t in vistos)


def test_el_reranker_reordena_los_primeros_y_se_muestra_la_similitud_cruda(
    tmp_path: Path,
) -> None:
    (tmp_path / "mod.py").write_text(
        "def a():\n    pass\n\n\ndef b():\n    pass\n", encoding="utf-8"
    )
    encoder = _encoder_falso(
        {"q": [1.0, 0.0], "def a():\n    pass": [1.0, 0.0], "def b():\n    pass": [0.0, 1.0]}
    )

    def prefiere_b(_q, textos):
        return [1.0 if "def b" in t else 0.0 for t in textos]

    respuesta = ask.buscar(tmp_path, "q", top_n=5, encoder=encoder, reranker=prefiere_b)

    assert [f.firma for f, _ in respuesta.fragmentos] == ["def b():", "def a():"]
    assert respuesta.fragmentos[0][1] == pytest.approx(0.0, abs=1e-6)
    assert respuesta.fragmentos[1][1] == pytest.approx(1.0, abs=1e-6)


def test_el_reranker_ve_solo_los_primeros_treinta(tmp_path: Path) -> None:
    (tmp_path / "mod.py").write_text(
        "".join(f"def f{i}():\n    pass\n\n\n" for i in range(40)), encoding="utf-8"
    )
    encoder = _encoder_falso(
        {"q": [1.0, 0.0], **{f"def f{i}():\n    pass": [1.0, float(i)] for i in range(40)}}
    )
    vistos: list[int] = []

    def contar(_q, textos):
        vistos.append(len(textos))
        return [0.0] * len(textos)

    ask.buscar(tmp_path, "q", top_n=5, encoder=encoder, reranker=contar)

    assert vistos == [30]


def test_el_reranker_no_vuelve_a_subir_un_test(tmp_path: Path) -> None:
    (tmp_path / "tests").mkdir()
    (tmp_path / "mod.py").write_text("def f():\n    pass\n", encoding="utf-8")
    (tmp_path / "tests" / "test_f.py").write_text("def test_f():\n    pass\n", encoding="utf-8")
    encoder = _encoder_falso(
        {"q": [1.0, 0.0], "def f():\n    pass": [1.0, 0.0], "def test_f():\n    pass": [1.0, 0.0]}
    )

    def prefiere_tests(_q, textos):
        return [1.0 if "test_f" in t else 0.0 for t in textos]

    respuesta = ask.buscar(tmp_path, "q", top_n=5, encoder=encoder, reranker=prefiere_tests)

    assert [f.file for f, _ in respuesta.fragmentos] == ["mod.py", "tests/test_f.py"]


def test_la_salida_explica_de_donde_sale_el_orden(tmp_path: Path) -> None:
    """Con el reranker, una similitud más baja puede quedar arriba de una más
    alta; la salida tiene que decir por qué, en texto y en JSON."""
    (tmp_path / "mod.py").write_text("def f():\n    pass\n", encoding="utf-8")
    encoder = _encoder_falso({"q": [1.0, 0.0], "def f():\n    pass": [1.0, 0.0]})
    respuesta = ask.buscar(tmp_path, "q", top_n=1, encoder=encoder)

    assert "reordenado por un reranker" in ask.to_texto(respuesta)
    assert "reranker" in json.loads(ask.to_json(respuesta))["orden"]
