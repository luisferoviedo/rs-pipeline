"""Libro de códigos 09_v7: competencias en 0/1, casos y exclusiones (D61)."""

import json

import pytest
import yaml

from rs_pipeline import textos_09 as X
from rs_pipeline.ocr_pe_09 import ejecutar


def libro() -> dict:
    return yaml.safe_load(X.LIBRO.read_text(encoding="utf-8"))


def bloques(nodo):
    """Todos los diccionarios del libro."""
    if isinstance(nodo, dict):
        yield nodo
        nodo = list(nodo.values())
    if isinstance(nodo, list):
        for hijo in nodo:
            yield from bloques(hijo)


def cadenas(nodo):
    if isinstance(nodo, str):
        yield nodo
    elif isinstance(nodo, dict):
        yield from cadenas(list(nodo.values()))
    elif isinstance(nodo, list):
        for hijo in nodo:
            yield from cadenas(hijo)


def test_nueve_codigos_en_0_y_1():
    v7 = libro()
    assert v7["version"] == "09_v7"
    assert v7["campos_registro"] == [
        f"{marco}_{valor}"
        for marco in ("icfes", "pisa")
        for valor in v7["competencias"][marco]["valores"]
    ] + [c["id"] for c in v7["criterios"]]
    assert len(v7["campos_registro"]) == 9
    assert set(v7["escala"]) == {0, 1}


def test_sin_competencia_principal_ni_codigo_ninguna():
    competencias = libro()["competencias"]
    assert "regla_principal" not in competencias
    for marco in ("icfes", "pisa"):
        bloque = competencias[marco]
        assert "ninguna" not in bloque["valores"]
        # sus ejemplos se conservan: son enunciados con las tres en 0
        assert bloque["ninguna"]["ejemplos"]["si"]
    texto = " ".join(cadenas(libro()))
    for derogada in ("En empate", "gana la que reúna", "pesen más"):
        assert derogada not in texto


def test_los_tres_ajustes_y_las_reglas_nuevas():
    v7 = libro()
    competencias = v7["competencias"]
    assert "revisarlo" in competencias["control_ninguna"]
    assert list(competencias["casos"]) == [
        "verbos_fuera_de_las_listas",
        "comunicar",
        "objeto_no_fenomeno",
        "solucion_tecnologica",
    ]
    razon = competencias["casos"]["solucion_tecnologica"]["razon"]
    assert "no responde una pregunta científica" in " ".join(razon.split())
    reparto = " ".join(competencias["casos"]["verbos_fuera_de_las_listas"]["reparto"])
    assert "Apreciar o dar importancia: ninguna" in reparto
    assert "Valorar datos, evidencias o el alcance" in " ".join(reparto.split())
    c03, c05, _ = v7["criterios"]
    assert "cerrada" in c03["lista_cerrada"]["regla"]
    assert c05["dato"]["definicion"]
    assert v7["registro"]["archivo"] == "logs/codificacion_curriculo_09.jsonl"


def test_los_ejemplos_marcan_campos_que_existen():
    v7 = libro()
    marcados = [b for b in bloques(v7) if "marca" in b]
    assert len(marcados) == 8
    for b in marcados:
        assert set(b["marca"]) <= set(v7["campos_registro"])


CITAS = [b for b in bloques(libro()) if {"marco", "pagina_pdf", "texto"} <= set(b)] + [
    {"marco": m, **c} for m, c in libro()["competencias"]["prediccion"]["cita"].items()
]


@pytest.mark.parametrize(
    "cita", CITAS, ids=[f"{c['marco']}-{c['pagina_pdf']}" for c in CITAS]
)
def test_citas_de_las_reglas_en_el_pdf(cita):
    fuente = libro()["fuentes_competencias"][cita["marco"]]
    pdf = X.RAIZ_REPO / fuente["archivo"]
    if not pdf.is_file():
        pytest.skip(f"falta {pdf.name}")
    assert fuente["sha256"] == X.sha256_de(pdf)
    assert cita["pagina_pdf"] in fuente["paginas_pdf"]
    pagina = str(cita["pagina_pdf"])
    orden = ["pdftotext", "-f", pagina, "-l", pagina, str(pdf), "-"]
    assert " ".join(cita["texto"].split()) in " ".join(ejecutar(orden).stdout.split())


RUTAS = [X.CURRICULO / f"enunciados_09_{s}.jsonl" for s in X.EXTRACCIONES]


@pytest.mark.skipif(
    not all(r.is_file() for r in RUTAS), reason="faltan las extracciones del Bloque 9"
)
def test_toda_unidad_nombrada_en_el_libro_sale_de_la_verificacion():
    """Regla general: una unidad no puede aparecer en el libro sin quedar excluida."""
    unidades = [
        json.loads(x) for r in RUTAS for x in r.read_text(encoding="utf-8").splitlines()
    ]
    ids = {u["id_unidad"] for u in unidades}
    v7 = libro()
    excluidas = set(X.ejemplos_del_libro(v7, unidades, [])) | set(
        X.casos_limite_del_libro(v7, unidades, [])
    )
    nombradas = {i for texto in cadenas(v7) for i in ids if texto == i}
    assert nombradas == excluidas
    assert len(excluidas) == 48
