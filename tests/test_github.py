from pathlib import Path

import pytest

from auditor import cli, github
from auditor.core.models import AuditReport, Evidence, Verdict, VerifierResult


def _reporte(*resultados: tuple[str, VerifierResult]) -> AuditReport:
    return AuditReport(
        final_verdict=Verdict.NO_SOSTENIBLE,
        verifier_results=dict(resultados),
    )


def test_anota_cada_hallazgo_con_archivo_y_linea(tmp_path: Path) -> None:
    (tmp_path / "README.md").write_text("# x\n")
    reporte = _reporte(
        (
            "readme_check",
            VerifierResult(
                Verdict.NO_SOSTENIBLE,
                [Evidence(file="README.md", line=6, note="cita 'demo.x' pero no existe")],
            ),
        )
    )

    assert github.anotaciones(reporte, tmp_path) == [
        ("::error file=README.md,line=6,title=AuditKit · readme_check::"
        "cita 'demo.x' pero no existe")
    ]


def test_el_prefijo_ubica_la_anotacion_desde_el_workspace(tmp_path: Path) -> None:
    (tmp_path / "README.md").write_text("# x\n")
    reporte = _reporte(
        (
            "readme_check",
            VerifierResult(
                Verdict.APROBADO_CON_OBSERVACIONES,
                [Evidence(file="README.md", line=2, note="nota")],
            ),
        )
    )

    assert github.anotaciones(reporte, tmp_path, "paquetes/demo/") == [
        "::warning file=paquetes/demo/README.md,line=2,title=AuditKit · readme_check::nota"
    ]


def test_sin_archivo_real_o_sin_linea_no_inventa_ubicacion(tmp_path: Path) -> None:
    (tmp_path / "pyproject.toml").write_text("")
    reporte = _reporte(
        (
            "deps_check",
            VerifierResult(
                Verdict.NO_SOSTENIBLE,
                [
                    Evidence(file="pip-audit", line=0, note="tiempo agotado"),
                    Evidence(file="pyproject.toml", line=0, note="sin línea"),
                ],
            ),
        )
    )

    assert github.anotaciones(reporte, tmp_path) == [
        "::error title=AuditKit · deps_check::pip-audit: tiempo agotado",
        "::error file=pyproject.toml,title=AuditKit · deps_check::sin línea",
    ]


def test_un_aprobado_no_se_anota(tmp_path: Path) -> None:
    (tmp_path / "a.py").write_text("")
    reporte = _reporte(
        ("secrets", VerifierResult(Verdict.APROBADO, [Evidence(file="a.py", line=1, note="x")]))
    )

    assert github.anotaciones(reporte, tmp_path) == []


def test_lo_registrado_en_el_baseline_no_se_anota(tmp_path: Path) -> None:
    (tmp_path / "a.py").write_text("")
    reporte = _reporte(
        (
            "secrets",
            VerifierResult(
                Verdict.NO_SOSTENIBLE,
                [
                    Evidence(
                        file="a.py",
                        line=1,
                        note="AWS Access Key - registrado en .secrets.baseline del repo",
                    ),
                    Evidence(file="a.py", line=2, note="AWS Access Key"),
                ],
            ),
        )
    )

    assert github.anotaciones(reporte, tmp_path) == [
        "::error file=a.py,line=2,title=AuditKit · secrets::AWS Access Key"
    ]


def test_un_mapeo_conocido_no_se_anota(tmp_path: Path) -> None:
    (tmp_path / "pyproject.toml").write_text("")
    reporte = _reporte(
        (
            "deps_check",
            VerifierResult(
                Verdict.APROBADO_CON_OBSERVACIONES,
                [
                    Evidence(
                        file="pyproject.toml",
                        line=1,
                        note=(
                            "'pil' se importa pero fue declarado como 'pillow' - "
                            "mapeo conocido, no es un fallo real"
                        ),
                    )
                ],
            ),
        )
    )

    assert github.anotaciones(reporte, tmp_path) == []


def test_escapa_lo_que_github_lee_como_comando(tmp_path: Path) -> None:
    (tmp_path / "a,b:c.md").write_text("")
    reporte = _reporte(
        (
            "readme_check",
            VerifierResult(
                Verdict.NO_SOSTENIBLE,
                [Evidence(file="a,b:c.md", line=1, note="100% coverage\nsegunda línea")],
            ),
        )
    )

    assert github.anotaciones(reporte, tmp_path) == [
        ("::error file=a%2Cb%3Ac.md,line=1,title=AuditKit · readme_check::"
        "100%25 coverage%0Asegunda línea")
    ]


def test_prefijo_relativo_al_workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "sub" / "demo").mkdir(parents=True)
    monkeypatch.setenv("GITHUB_WORKSPACE", str(tmp_path))

    assert github.prefijo_en_workspace(tmp_path / "sub" / "demo") == "sub/demo"
    assert github.prefijo_en_workspace(tmp_path) == ""
    monkeypatch.setenv("GITHUB_WORKSPACE", str(tmp_path / "otro"))
    assert github.prefijo_en_workspace(tmp_path / "sub") == ""


def test_publicar_escribe_resumen_y_output(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
) -> None:
    resumen = tmp_path / "resumen.md"
    salida = tmp_path / "salida.txt"
    monkeypatch.delenv("GITHUB_WORKSPACE", raising=False)
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(resumen))
    monkeypatch.setenv("GITHUB_OUTPUT", str(salida))
    reporte = AuditReport(
        final_verdict=Verdict.APROBADO,
        verifier_results={"secrets": VerifierResult(Verdict.APROBADO, [])},
    )

    github.publicar(reporte, tmp_path, "demo")

    assert capsys.readouterr().out == ""
    assert resumen.read_text(encoding="utf-8").startswith("# Reporte de auditoría — demo\n")
    assert salida.read_text(encoding="utf-8") == "veredicto=APROBADO\n"


# --- CLI: carpeta local, --fail-on y --github ---------------------------------


def _repo_que_miente(raiz: Path) -> Path:
    (raiz / "saludos").mkdir(parents=True)
    (raiz / "saludos" / "__init__.py").write_text("def saludar():\n    pass\n")
    (raiz / "README.md").write_text(
        "# saludos\n\n100% coverage.\n\n```python\nfrom saludos import despedir\n```\n",
        encoding="utf-8",
    )
    return raiz


def _sin_red(monkeypatch: pytest.MonkeyPatch) -> None:
    """La carpeta local no se clona; si algo intenta clonar, el test falla."""

    def clonar(*_args: object) -> None:
        raise AssertionError("una carpeta local no se clona")

    monkeypatch.setattr(cli, "_clone", clonar)
    monkeypatch.setattr(
        cli,
        "_PASSIVE_VERIFIERS",
        {"readme_check": cli.readme_check.verify},
    )


def test_una_carpeta_local_se_audita_sin_clonar(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
) -> None:
    _sin_red(monkeypatch)
    repo = _repo_que_miente(tmp_path / "saludos-repo")

    assert cli.main([str(repo)]) == 0
    salida = capsys.readouterr().out
    assert "saludos-repo" in salida
    assert "'despedir' no está definido" in salida


@pytest.mark.parametrize(
    ("umbral", "esperado"),
    [("nunca", 0), ("observaciones", 2), ("no-sostenible", 2)],
)
def test_fail_on_sale_con_2_cuando_el_veredicto_llega(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, umbral: str, esperado: int
) -> None:
    _sin_red(monkeypatch)
    repo = _repo_que_miente(tmp_path / "r")

    assert cli.main([str(repo), "--fail-on", umbral]) == esperado


@pytest.mark.parametrize(
    ("umbral", "esperado"),
    [("nunca", 0), ("observaciones", 2), ("no-sostenible", 0)],
)
def test_fail_on_con_observaciones(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, umbral: str, esperado: int
) -> None:
    _sin_red(monkeypatch)
    monkeypatch.setattr(
        cli,
        "_PASSIVE_VERIFIERS",
        {"x": lambda ctx: VerifierResult(Verdict.APROBADO_CON_OBSERVACIONES, [])},
    )
    (tmp_path / "r").mkdir()

    assert cli.main([str(tmp_path / "r"), "--fail-on", umbral]) == esperado


def test_github_anota_sobre_la_linea_del_readme(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
) -> None:
    _sin_red(monkeypatch)
    repo = _repo_que_miente(tmp_path / "ws" / "demo")
    salida = tmp_path / "salida.txt"
    monkeypatch.setenv("GITHUB_WORKSPACE", str(tmp_path / "ws"))
    monkeypatch.setenv("GITHUB_OUTPUT", str(salida))
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)

    assert cli.main([str(repo), "--github", "--json"]) == 0

    anotaciones = [ln for ln in capsys.readouterr().out.splitlines() if ln.startswith("::")]
    # El nivel es el veredicto del verificador, no de cada hallazgo: `Evidence`
    # no trae severidad propia. Por eso el identificador, que solo no llegaría a
    # NO_SOSTENIBLE, sale como error al lado del coverage (ADR 0010).
    assert anotaciones == [
        (
            "::error file=demo/README.md,line=3,title=AuditKit · readme_check::"
            'README afirma "100%25 coverage" pero no hay funciones de test en el repo'
        ),
        (
            "::error file=demo/README.md,line=6,title=AuditKit · readme_check::"
            "el ejemplo de uso del README cita 'saludos.despedir' pero 'despedir' "
            "no está definido en el paquete 'saludos'"
        ),
    ]
    assert salida.read_text(encoding="utf-8") == "veredicto=NO_SOSTENIBLE\n"


def test_una_ruta_que_no_existe_ni_es_url_falla_con_1(
    capsys: pytest.CaptureFixture,
) -> None:
    assert cli.main(["no/existe/esta/carpeta"]) == 1
    assert "carpeta local que exista" in capsys.readouterr().err
