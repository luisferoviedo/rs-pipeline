"""Tests de la extracción de México (extraccion_mx_09; D60).

Primero con palabras armadas a mano, para fijar cada regla. Al final, si los PDF están
en el disco, contra los documentos: 89 PDA (21/31/37) y 48 propósitos (8 por
semestre), y la conservación del texto frente a recortes de pdftotext.
"""

import json
import re
from collections import Counter

import pytest

from rs_pipeline import extraccion_mx_09 as X
from rs_pipeline.semantico_texto import ErrorPipeline


def P(texto: str, x: float, y: float, alto: float = 11.7, ancho: float = 30.0):
    return X.Palabra(texto, x, y, x + ancho, y + alto)


# --- Unión de líneas ---------------------------------------------------------


def test_une_el_corte_de_silaba_y_conserva_el_compuesto_aprobado():
    compuestos: list[str] = []
    textos = ["la diver-", "sidad: masa-volumen, volumen-", "volumen y más"]
    assert X.unir(textos, compuestos) == (
        "la diversidad: masa-volumen, volumen-volumen y más"
    )
    assert compuestos == ["volumen-volumen"]


def test_un_guion_suelto_al_final_no_se_toca():
    assert X.unir(["entre 1 -", "2"]) == "entre 1 - 2"
    assert X.unir(["al final-"]) == "al final-"


def test_quita_el_espacio_de_ancho_cero():
    assert X.unir(["materia.​"]) == "materia."


def test_parrafos_por_salto_vertical():
    filas = [X.Linea(1, y, "x") for y in (100, 112, 136, 148)]
    assert [len(g) for g in X.parrafos(filas, X.SALTO_PS)] == [2, 2]


# --- PSINT -------------------------------------------------------------------


def cabecera(texto: str = "Biología. Primer grado") -> list:
    return [P(w, 200 + 50 * i, 86, alto=13.3) for i, w in enumerate(texto.split())]


def pagina_ps(*palabras) -> dict:
    vacia = cabecera() + [P("C.", 80, 110), P("Uno.", 200, 110)]
    paginas = dict.fromkeys(X.PAGINAS_PS, vacia)
    paginas[63] = cabecera() + list(palabras)
    return paginas


def test_cada_pda_toma_el_contenido_de_su_altura():
    unidades = X.leer_ps(
        pagina_ps(
            P("Cuerpo.", 80, 110),
            P("Explica", 200, 110),
            P("Reconoce", 200, 146),
            P("Vacunas.", 80, 180),
            P("Describe", 200, 180),
        )
    )
    assert [(u["texto"], u["contenido"]["texto"]) for u in unidades[:3]] == [
        ("Explica", "Cuerpo."),
        ("Reconoce", "Cuerpo."),
        ("Describe", "Vacunas."),
    ]


def test_falla_si_un_pda_no_tiene_contenido():
    with pytest.raises(ErrorPipeline, match="no tiene contenido"):
        X.leer_ps(pagina_ps(P("Explica", 200, 110)))


def test_falla_si_un_contenido_no_tiene_pda():
    paginas = pagina_ps(
        P("Cuerpo.", 80, 110), P("Explica", 200, 110), P("Sobra.", 80, 200)
    )
    with pytest.raises(ErrorPipeline, match="sin ningún PDA"):
        X.leer_ps(paginas)


def test_falla_con_una_cabecera_desconocida():
    with pytest.raises(ErrorPipeline, match="cabecera"):
        X.disciplina_de_pagina(cabecera("Matemáticas. Primer grado"), 63)


def test_falla_si_una_palabra_cruza_las_columnas():
    palabras = cabecera() + [P("ancha", 175, 110, ancho=40)]
    with pytest.raises(ErrorPipeline, match="entre columnas"):
        X.tabla_ps(palabras, 63)


def test_controlar_ps_exige_la_estructura_del_piloto():
    unidad = {"grado": 1, "contenido": {"pda": 1, "texto": "C."}}
    with pytest.raises(ErrorPipeline, match="distintos de los del piloto"):
        X.controlar_ps([unidad])


def test_la_estructura_aprobada_suma_21_31_37():
    assert [sum(v) for v in X.ESTRUCTURA_PS.values()] == [21, 31, 37]
    assert [len(v) for v in X.ESTRUCTURA_PS.values()] == [9, 10, 12]


# --- MCCEMS ------------------------------------------------------------------


def test_un_proposito_puede_seguir_en_la_pagina_siguiente():
    abierto = {"semestre": 3, "numero": 3, "lineas": [], "contenidos": []}
    palabras = [
        P("para", 140, 180, alto=19.2),
        P("4", 119, 260, alto=15.7, ancho=6),
        P("Analiza", 140, 262, alto=19.2),
    ]
    nuevos, continua = X.propositos_de_pagina(palabras, 19, 3, abierto)
    assert continua
    assert [x.texto for x in abierto["lineas"]] == ["para"]
    assert [(u["numero"], u["lineas"][0].texto) for u in nuevos] == [(4, "Analiza")]


def test_un_numero_del_tamano_del_texto_no_abre_proposito():
    palabras = [
        P("1", 119, 200, alto=15.7, ancho=6),
        P("Comprende", 140, 200, alto=19.2),
        P("4", 119, 214, alto=19.2, ancho=6),  # «4 horas», no es un número
    ]
    nuevos, _ = X.propositos_de_pagina(palabras, 14, 1, None)
    assert [u["numero"] for u in nuevos] == [1]


def test_falla_con_texto_antes_del_primer_proposito():
    with pytest.raises(ErrorPipeline, match="antes del primer propósito"):
        X.propositos_de_pagina([P("suelto", 140, 100)], 14, 1, None)


def test_falla_si_filas_y_propositos_no_cuadran():
    filas = [{"lineas": [X.Linea(15, 200, "x")], "contenidos": []}]
    derecha = [P("Uno", 320, 200), P("Dos", 320, 300)]
    with pytest.raises(ErrorPipeline, match="2 grupos de contenidos para 1"):
        X.repartir_contenidos(derecha, filas, 15)


def test_falla_si_una_palabra_queda_pegada_al_rotulo():
    palabras = [P("Propósitos", 110, 130), P("pegada", 320, 136)]
    with pytest.raises(ErrorPipeline, match="pegadas al rótulo"):
        X.cuerpo_mc(palabras, 15)


def test_la_primera_linea_de_contenidos_puede_solaparse_con_el_rotulo():
    palabras = [
        P("Propósitos", 110, 130.2, alto=20.9),  # caja hasta 151,1
        P("Biomasa", 320, 151.3, alto=19.2),
    ]
    _, cuerpo = X.cuerpo_mc(palabras, 19)
    assert [p.texto for p in cuerpo] == ["Biomasa"]


def test_controlar_mc_exige_ocho_por_semestre():
    unidades = [{"semestre": s, "numero": n} for s in range(1, 7) for n in range(1, 9)]
    X.controlar_mc(unidades)
    with pytest.raises(ErrorPipeline, match="distintos de los esperados"):
        X.controlar_mc(unidades[:-1])


# --- Controles de texto y salida ---------------------------------------------


@pytest.mark.parametrize(
    "texto",
    [
        "explica la célula humana.",
        "Explica la célula humana",
        "Explica la célu- la humana.",
        "Explica la célula Meta educativa humana.",
    ],
)
def test_controla_textos_cortados_o_con_restos(texto):
    with pytest.raises(ErrorPipeline):
        X.controlar_textos([{"documento": "D", "paginas": [1], "texto": texto}])


def test_no_sobrescribe_una_salida(tmp_path):
    previa = tmp_path / "u.jsonl"
    previa.write_text("x", encoding="utf-8")
    with pytest.raises(ErrorPipeline, match="no se sobrescribe"):
        X.correr(previa, tmp_path / "r.json")
    assert previa.read_text(encoding="utf-8") == "x"


# --- Contra los documentos ---------------------------------------------------

CURRICULO = X.RAIZ_REPO / "data" / "raw" / "curriculo"
con_pdf = pytest.mark.skipif(
    not all((CURRICULO / f"{i}.pdf").is_file() for i in (X.ID_PS, X.ID_MC)),
    reason="faltan los PDF de México",
)


@pytest.fixture(scope="module")
def real(tmp_path_factory):
    d = tmp_path_factory.mktemp("mx")
    resumen = X.correr(d / "u.jsonl", d / "r.json")
    lineas = (d / "u.jsonl").read_text(encoding="utf-8").splitlines()
    return resumen, [json.loads(x) for x in lineas], (d / "r.json").read_text("utf-8")


def de(registros, tipo):
    return [r for r in registros if r["tipo_unidad"] == tipo]


def uno(registros, id_unidad):
    return next(r for r in registros if r["id_unidad"] == id_unidad)


def letras(texto: str) -> Counter:
    return Counter(c for c in texto if c.isalnum())


def recorte(doc: str, pagina: int, x: int, y: int, ancho: int, alto: int) -> str:
    return X.ejecutar(
        [
            "pdftotext",
            "-r",
            "72",
            "-f",
            str(pagina),
            "-l",
            str(pagina),
            "-x",
            str(x),
            "-y",
            str(y),
            "-W",
            str(ancho),
            "-H",
            str(alto),
            "-raw",
            str(CURRICULO / f"{doc}.pdf"),
            "-",
        ]  # fmt: skip
    ).stdout


def plano(texto: str) -> str:
    """Sin espacios ni guiones, para comparar con otra lectura del PDF."""
    return re.sub(r"[\s\-​]", "", texto)


@con_pdf
def test_real_conteos(real):
    resumen, registros, _ = real
    pda, propositos = de(registros, "pda_mx"), de(registros, "proposito_mx")
    assert (len(pda), len(propositos), resumen["unidades"]) == (89, 48, 137)
    assert Counter((r["grado"], r["disciplina"]) for r in pda) == {
        (1, "Biología"): 21,
        (2, "Física"): 31,
        (3, "Química"): 37,
    }
    assert len({r["contenido"] for r in pda}) == 31
    assert Counter(r["semestre"] for r in propositos) == dict.fromkeys(range(1, 7), 8)
    assert Counter(r["grado"] for r in propositos) == {1: 16, 2: 16, 3: 16}
    assert len({r["id_unidad"] for r in registros}) == 137
    assert len({r["texto"] for r in registros}) == 137


@con_pdf
def test_real_cine_contexto_y_procedencia(real):
    resumen, registros, texto_resumen = real
    for r in registros:
        es_ps = r["tipo_unidad"] == "pda_mx"
        assert r["nivel_cine"] == ([2] if es_ps else [3])
        assert r["sha256_archivo"] == resumen["documentos"][r["documento"]]["sha256"]
        assert r["texto"] == r["texto_es"]
    pda = de(registros, "pda_mx")[0]
    assert len(pda["finalidades_campo"]) == 6
    assert "pensamiento científico" in pda["finalidades_campo"][0]
    proposito = de(registros, "proposito_mx")[0]
    practicas = proposito["practicas_ciencia_ingenieria"]
    assert [len(v) for v in practicas.values()] == [6, 6, 6]
    assert "Experimentar" in practicas["Indagación"]
    assert len(proposito["conceptos_transversales"]) == 7
    # el resumen que va a git no lleva texto de las unidades
    assert all(r["texto"] not in texto_resumen for r in registros)


@con_pdf
def test_real_textos_conocidos(real):
    _, registros, _ = real
    primero = uno(registros, "MX-PSINT-F6:G1.1")
    assert primero["texto"].startswith("Explica la participación de los sistemas")
    assert primero["contenido"].startswith("Funcionamiento del cuerpo humano")
    tercero = uno(registros, "MX-MCCEMS-CNEYT-2025:S3.3")
    assert tercero["paginas"] == [18, 19]
    assert "para compreder la importancia" in tercero["texto"]  # errata original
    assert "Biomasa y concepto de productividad" in tercero["contenidos_formativos"]
    cuarto = uno(registros, "MX-MCCEMS-CNEYT-2025:S1.4")
    assert cuarto["contenidos_formativos"].startswith("Clasificación de la materia ")
    assert "volumen-volumen" in cuarto["contenidos_formativos"]
    assert cuarto["contenidos_formativos"].endswith("de los elementos")
    assert "Teoría Atómica" not in cuarto["contenidos_formativos"]


@con_pdf
def test_real_psint_conserva_cada_letra_de_las_dos_columnas(real):
    _, registros, _ = real
    pda = de(registros, "pda_mx")
    paginas = X.leer_pdf(CURRICULO / f"{X.ID_PS}.pdf")
    izquierda, derecha = Counter(), Counter()
    for n in X.PAGINAS_PS:
        # bajo la cabecera de cada tabla (en tres páginas empieza a media página)
        grado = next(p for p in paginas[n] if p.texto == "grado" and X.alto(p) > 13)
        y = int(grado.y0) + 19
        izquierda += letras(recorte(X.ID_PS, n, 0, y, 190, 699 - y))
        derecha += letras(recorte(X.ID_PS, n, 190, y, 422, 699 - y))
    contenidos = dict.fromkeys(r["contenido"] for r in pda)
    assert letras(" ".join(r["texto"] for r in pda)) == derecha
    assert letras(" ".join(contenidos)) == izquierda


@con_pdf
def test_real_mccems_conserva_cada_letra_de_las_dos_columnas(real):
    _, registros, _ = real
    propositos = de(registros, "proposito_mx")
    paginas = X.leer_pdf(CURRICULO / f"{X.ID_MC}.pdf")
    izquierda, derecha = Counter(), Counter()
    for n in X.PAGINAS_MC:
        rotulo = next(p for p in paginas[n] if p.texto == "Propósitos" and p.x0 < 130)
        fin = [p.y0 for p in paginas[n] if p.texto == "Fuente:"]
        y = int(rotulo.y0) + 18
        abajo = int(fin[0]) - 1 if fin else 746  # el pie empieza en y = 748
        izquierda += letras(recorte(X.ID_MC, n, 0, y, 300, abajo - y))
        derecha += letras(recorte(X.ID_MC, n, 300, y, 312, abajo - y))
    numeros = "".join(r["id_unidad"].rsplit(".", 1)[1] for r in propositos)
    textos = " ".join(r["texto"] for r in propositos)
    assert letras(textos + numeros) == izquierda
    contenidos = " ".join(r["contenidos_formativos"] for r in propositos)
    assert letras(contenidos) == derecha


@con_pdf
def test_real_contenidos_contra_el_panorama(real):
    """29 de 31 coinciden con el «Panorama» (págs. 14-26); 2 difieren en el original."""
    _, registros, _ = real
    panorama = plano(
        X.ejecutar(
            [
                "pdftotext",
                "-raw",
                "-f",
                "14",
                "-l",
                "26",
                str(CURRICULO / f"{X.ID_PS}.pdf"),
                "-",
            ]  # fmt: skip
        ).stdout
    ).lower()
    contenidos = dict.fromkeys(r["contenido"] for r in de(registros, "pda_mx"))
    fuera = [c for c in contenidos if plano(c).lower() not in panorama]
    assert [c.split()[:3] for c in fuera] == [
        ["Composición", "del", "Universo"],
        ["Las", "reacciones", "químicas:"],
    ]


@con_pdf
def test_real_contexto_comun_visto_en_la_lectura_raw(real):
    _, registros, _ = real
    raw = {
        doc: plano(
            X.ejecutar(["pdftotext", "-raw", str(CURRICULO / f"{doc}.pdf"), "-"]).stdout
        )
        for doc in (X.ID_PS, X.ID_MC)
    }
    finalidades = de(registros, "pda_mx")[0]["finalidades_campo"]
    for texto in finalidades[1:]:  # la 1.ª cruza de página y tiene la ligadura
        assert plano(texto) in raw[X.ID_PS]
    propositos = de(registros, "proposito_mx")
    practicas = propositos[0]["practicas_ciencia_ingenieria"]
    # transcrita de la tabla 8 (pág. 30)
    assert practicas["Razonamiento científico"] == [
        "Formular preguntas y definir problemas",
        "Desarrollar y usar modelos",
        "Pensar matemáticamente y de forma lógica",
        "Analizar e interpretar datos",
        "Analizar problemas y plantear soluciones",
        "Construir explicaciones y diseñar soluciones",
    ]
    assert propositos[0]["conceptos_transversales"][2] == (
        "medición (escala, proporción, cantidad y magnitud)"
    )
    for meta in {r["meta_semestre"] for r in propositos}:
        assert plano(meta)[:30] in raw[X.ID_MC]
        assert meta.endswith(".")
