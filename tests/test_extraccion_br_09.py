"""Tests de la extracción de la BNCC de Brasil (extraccion_br_09; D60).

Primero con palabras armadas a mano, para fijar cada regla. Al final, si el PDF está
en el disco, contra el documento: 63 habilidades del Fundamental (14/16/16/17), 26 del
Médio (7/9/10) y la conservación del texto frente a recortes de pdftotext.
"""

import json
import re
from collections import Counter

import pytest

from rs_pipeline import extraccion_br_09 as X
from rs_pipeline.semantico_texto import ErrorPipeline


def P(texto: str, x: float, y: float, ancho: float = 30.0):
    return X.Palabra(texto, x, y, x + ancho, y + 11.0)


def frase(texto: str, x: float, y: float) -> list:
    return [P(w, x + 35 * i, y) for i, w in enumerate(texto.split())]


# --- Uniones -----------------------------------------------------------------


def test_une_la_barra_de_final_de_linea_sin_espacio():
    u = {"codigo": "EM13CNT105"}
    assert X.unir_habilidade(["ações e/", "ou coletivas."], u) == (
        "ações e/ou coletivas."
    )
    assert u["barra"]


def test_falla_con_un_corte_de_guion_en_una_habilidade():
    with pytest.raises(ErrorPipeline, match="corte con guion"):
        X.unir_habilidade(["uso cons-", "ciente."], {"codigo": "EF06CI01"})


def test_une_solo_los_cortes_verificados_de_las_competencias():
    cortes: list = []
    assert X.unir_enunciado(["e lingua-", "gens próprios"], cortes) == (
        "e linguagens próprios"
    )
    assert cortes == [("lingua-", "gens")]
    with pytest.raises(ErrorPipeline, match="sin verificar"):
        X.unir_enunciado(["situações-", "problema"], [])


def test_parrafos_separa_objetos_por_el_salto_vertical():
    filas = [X.Linea(y, "x") for y in (216, 228, 246)]
    assert [len(g) for g in X.parrafos(filas, X.SALTO_OBJETOS)] == [2, 1]


# --- Cortes de la página ------------------------------------------------------


def test_falla_si_hay_texto_bajo_el_corte_inferior():
    with pytest.raises(ErrorPipeline, match="bajo el corte inferior"):
        X.numero_impreso([P("processo", 80, 795)], 353)
    X.numero_impreso([P("351", 520, 802)], 353)


def test_falla_si_una_palabra_queda_pegada_al_rotulo():
    palabras = [P("HABILIDADES", 51, 130), P("pegada", 51, 140)]
    with pytest.raises(ErrorPipeline, match="pegadas al rótulo"):
        X.bajo_rotulo(palabras, "HABILIDADES", 347)


def test_cada_habilidade_empieza_con_su_codigo():
    palabras = [
        P("HABILIDADES", 51, 130),
        *frase("(EF06CI01) Classificar a", 51, 161),
        *frase("mistura.", 51, 174),
        *frase("(EF06CI02) Identificar.", 51, 192),
    ]
    unidades = X.habilidades(palabras, 347)
    assert [(u["codigo"], u["texto"]) for u in unidades] == [
        ("EF06CI01", "Classificar a mistura."),
        ("EF06CI02", "Identificar."),
    ]


def test_falla_con_texto_antes_del_primer_codigo():
    palabras = [P("HABILIDADES", 51, 130), P("suelto", 51, 161)]
    with pytest.raises(ErrorPipeline, match="antes del primer código"):
        X.habilidades(palabras, 347)


# --- Filas del Fundamental ----------------------------------------------------


def izquierda(ano: int = 6, temas=X.UNIDADES_TEMATICAS) -> list:
    palabras = frase(f"CIÊNCIAS – {ano}º ANO", 71, 89)
    palabras += [P("UNIDADES", 71, 130), P("OBJETOS", 300, 130)]
    for i, tema in enumerate(temas):
        y = 161 + 170 * i
        palabras += [P(tema, 71, y, ancho=88), P(f"Objeto{i}", 300, y)]
    return palabras


def test_filas_con_sus_objetos():
    palabras = izquierda() + [P("partido", 300, 173)]
    filas = X.filas_ef(palabras, 6, 346)
    assert [f["unidad_tematica"] for f in filas] == list(X.UNIDADES_TEMATICAS)
    assert filas[0]["objetos"] == ["Objeto0 partido"]


def test_falla_si_la_pagina_es_de_otro_ano():
    with pytest.raises(ErrorPipeline, match="no dice"):
        X.filas_ef(izquierda(7), 6, 346)


def test_falla_si_cambian_las_unidades_tematicas():
    palabras = izquierda(temas=X.UNIDADES_TEMATICAS[:2])
    with pytest.raises(ErrorPipeline, match="unidades temáticas leídas"):
        X.filas_ef(palabras, 6, 346)


def test_falla_si_una_fila_no_empieza_con_su_primera_habilidade():
    filas = [{"unidad_tematica": "A", "y": 161}, {"unidad_tematica": "B", "y": 331}]
    unidades = [{"codigo": "EF06CI01", "y": 161}, {"codigo": "EF06CI02", "y": 360}]
    with pytest.raises(ErrorPipeline, match="no empieza a la altura"):
        X.asignar_filas(unidades, filas, 347)


# --- Controles de códigos y conteos -------------------------------------------


def ef_correctas() -> list[dict]:
    return [
        {"grado": ano, "codigo": f"EF0{ano}CI{k:02d}", "unidad_tematica": tema}
        for ano, cuantas in X.ESPERADO_EF.items()
        for k, tema in enumerate(
            [
                t
                for t, n in zip(X.UNIDADES_TEMATICAS, cuantas, strict=True)
                for _ in range(n)
            ],
            start=1,
        )
    ]


def test_los_conteos_aprobados():
    assert [sum(v) for v in X.ESPERADO_EF.values()] == [14, 16, 16, 17]
    assert list(X.ESPERADO_EM.values()) == [7, 9, 10]
    X.controlar_ef(ef_correctas())


def test_falla_si_falta_un_codigo():
    unidades = ef_correctas()
    del unidades[3]
    with pytest.raises(ErrorPipeline, match="no consecutivos"):
        X.controlar_ef(unidades)


def test_falla_si_una_habilidade_cambia_de_unidad_tematica():
    unidades = ef_correctas()
    unidades[3]["unidad_tematica"] = "Vida e evolução"
    with pytest.raises(ErrorPipeline, match="por unidad temática"):
        X.controlar_ef(unidades)


def test_falla_si_el_codigo_no_es_de_la_competencia_de_su_tabla():
    unidades = [
        {"competencia": c, "codigo": f"EM13CNT{c}{k:02d}"}
        for c, n in X.ESPERADO_EM.items()
        for k in range(1, n + 1)
    ]
    X.controlar_em(unidades)
    unidades[0]["competencia"] = 2
    with pytest.raises(ErrorPipeline, match="otra competencia"):
        X.controlar_em(unidades)


@pytest.mark.parametrize(
    "texto_del_pdf",
    [
        "EF06CI01 EF06CI01",  # repetido en el PDF
        "EF06CI01 EF06CI02",  # uno que no se extrajo
        "",
    ],
)
def test_falla_si_los_codigos_del_pdf_no_cuadran(texto_del_pdf):
    with pytest.raises(ErrorPipeline, match="no cuadran"):
        X.controlar_codigos(texto_del_pdf, [{"codigo": "EF06CI01"}])


@pytest.mark.parametrize(
    "texto",
    [
        "classificar a mistura de materiais diversos.",
        "Classificar a mistura de materiais diversos",
        "Classificar a mistura HABILIDADES de materiais.",
        "Classificar a mistura (EF06CI02) de materiais.",
    ],
)
def test_controla_textos_cortados_o_con_restos(texto):
    with pytest.raises(ErrorPipeline):
        X.controlar_textos([{"codigo": "EF06CI01", "texto": texto, "barra": False}])


def test_no_sobrescribe_una_salida(tmp_path):
    previa = tmp_path / "u.jsonl"
    previa.write_text("x", encoding="utf-8")
    with pytest.raises(ErrorPipeline, match="no se sobrescribe"):
        X.correr(previa, tmp_path / "r.json")
    assert previa.read_text(encoding="utf-8") == "x"


# --- Contra el documento -----------------------------------------------------

PDF = X.RAIZ_REPO / "data" / "raw" / "curriculo" / "BR-BNCC-2018.pdf"
con_pdf = pytest.mark.skipif(not PDF.is_file(), reason="falta el PDF de la BNCC")


@pytest.fixture(scope="module")
def real(tmp_path_factory):
    d = tmp_path_factory.mktemp("br")
    resumen = X.correr(d / "u.jsonl", d / "r.json")
    lineas = (d / "u.jsonl").read_text(encoding="utf-8").splitlines()
    return resumen, [json.loads(x) for x in lineas], (d / "r.json").read_text("utf-8")


def uno(registros, codigo):
    return next(r for r in registros if r["codigo"] == codigo)


def letras(texto: str) -> Counter:
    return Counter(c for c in texto if c.isalnum())


def pdftotext(*opciones) -> str:
    return X.ejecutar(["pdftotext", *map(str, opciones), str(PDF), "-"]).stdout


@con_pdf
def test_real_conteos(real):
    resumen, registros, _ = real
    ef = [r for r in registros if r["documento"] == X.ID_EF]
    em = [r for r in registros if r["documento"] == X.ID_EM]
    assert (len(ef), len(em), resumen["unidades"]) == (63, 26, 89)
    assert Counter(r["grado"] for r in ef) == {6: 14, 7: 16, 8: 16, 9: 17}
    assert Counter(r["unidad_tematica"] for r in ef) == {
        "Matéria e energia": 23,
        "Vida e evolução": 22,
        "Terra e Universo": 18,
    }
    assert Counter(r["competencia"] for r in em) == {1: 7, 2: 9, 3: 10}
    assert len({r["codigo"] for r in registros}) == 89
    assert len({r["texto"] for r in registros}) == 89


@con_pdf
def test_real_idioma_cine_grado_y_codigo(real):
    resumen, registros, texto_resumen = real
    for r in registros:
        es_ef = r["documento"] == X.ID_EF
        assert r["nivel_cine"] == ([2] if es_ef else [3])
        assert (r["idioma"], r["texto_es"]) == ("pt", None)
        assert r["sha256_archivo"] == resumen["documentos"][r["documento"]]["sha256"]
        assert r["codigo"] not in r["texto"]
        if es_ef:
            assert r["codigo"][2:4] == f"0{r['grado']}"
        else:
            assert (r["grado"], r["rango_grados"]) == (None, "1.º–3.º")
            assert r["codigo"][-3] == str(r["competencia"])
    # el resumen que va a git no lleva texto de las unidades
    assert all(r["texto"] not in texto_resumen for r in registros)


@con_pdf
def test_real_contexto(real):
    _, registros, _ = real
    primero = uno(registros, "EF06CI01")
    assert primero["objetos_conocimiento"] == [
        "Misturas homogêneas e heterogêneas",
        "Separação de materiais",
        "Materiais sintéticos",
        "Transformações químicas",
    ]
    assert len(primero["competencias_area"]) == 8
    assert "compreendendo-se" in primero["competencias_area"][6]
    assert "científico-tecnológicas" in primero["competencias_area"][7]
    # objeto partido en dos líneas
    assert uno(registros, "EF07CI01")["objetos_conocimiento"][-1] == (
        "História dos combustíveis e das máquinas térmicas"
    )
    assert uno(registros, "EF09CI17")["objetos_conocimiento"][0] == (
        "Composição, estrutura e localização do Sistema Solar no Universo"
    )
    em = uno(registros, "EM13CNT101")
    assert em["competencia_texto"].startswith("Analisar fenômenos naturais")
    assert "aperfeiçoem" in em["competencia_texto"]
    assert em["competencia_texto"].endswith("local, regional e global.")


@con_pdf
def test_real_textos_conocidos(real):
    _, registros, _ = real
    assert uno(registros, "EF09CI08")["texto"] == (
        "Associar os gametas à transmissão das características hereditárias, "
        "estabelecendo relações entre ancestrais e descendentes."
    )
    # las últimas líneas de la pág. 353 llegan casi al pie
    assert uno(registros, "EF09CI17")["texto"].endswith(
        "os efeitos desse processo no nosso planeta."
    )
    for codigo in X.CORTES_BARRA:
        assert " e/ou " in uno(registros, codigo)["texto"]


@con_pdf
@pytest.mark.parametrize(
    ("doc", "paginas"),
    [(X.ID_EF, (347, 349, 351, 353)), (X.ID_EM, (557, 559, 561, 562))],
)
def test_real_conserva_cada_letra_de_las_tablas(real, doc, paginas):
    _, registros, _ = real
    leidas = X.leer_paginas(PDF, list(paginas))
    recortes = Counter()
    for n in paginas:
        rotulo = next(p for p in leidas[n] if p.texto == "HABILIDADES")
        y = int(rotulo.y1) + 4
        recortes += letras(
            pdftotext(
                "-r",
                72,
                "-f",
                n,
                "-l",
                n,
                "-x",
                0,
                "-y",
                y,
                "-W",
                595,
                "-H",
                792 - y,
                "-raw",
            )  # fmt: skip
        )
    suyas = [r for r in registros if r["documento"] == doc]
    assert letras(" ".join(r["codigo"] + r["texto"] for r in suyas)) == recortes


@con_pdf
def test_real_contexto_visto_en_la_lectura_raw(real):
    _, registros, _ = real

    def plano(t: str) -> str:
        return re.sub(r"[\s-]", "", t)

    raw = plano(pdftotext("-raw", "-f", 326, "-l", 555))
    for competencia in uno(registros, "EF06CI01")["competencias_area"]:
        assert plano(competencia) in raw
    for r in registros:
        if r["documento"] == X.ID_EM:
            assert plano(r["competencia_texto"]) in raw  # la lista de la pág. 555
        else:
            assert all(plano(o) in raw for o in r["objetos_conocimiento"])
