"""Tests de los textos únicos, la muestra del piloto y el libro de códigos 09 (D61).

Primero con unidades armadas a mano. Al final, si las extracciones están en el disco,
contra ellas: 820 unidades, 772 textos, 35 en el piloto, y cada ejemplo del libro con el
texto exacto de su unidad, fuera del piloto y marcado. Las citas de las competencias se
buscan en los PDF.
"""

import hashlib
import json
import math
from collections import Counter

import pytest
import yaml

from rs_pipeline import textos_09 as X
from rs_pipeline.ocr_pe_09 import ejecutar
from rs_pipeline.semantico_texto import ErrorPipeline


def unidad(i: str, texto: str, pais: str = "Colombia", idioma: str = "es") -> dict:
    return {
        "id_unidad": i,
        "texto": texto,
        "idioma": idioma,
        "pais": pais,
        "documento": "DOC",
        "archivo": "data/raw/x.pdf",
        "sha256_archivo": "abc",
    }


def todos_los_estratos(n: int = 8) -> list[dict]:
    documentos = ["CO-DBA-CN", "CO-EBC-2004"]
    return [
        unidad(f"{doc}:{k}", f"Texto {doc} {k}.") | {"documento": doc}
        for doc in documentos
        for k in range(n)
    ] + [
        unidad(f"{pais}:{k}", f"Texto {pais} {k}.", pais)
        for pais in X.PAISES
        if pais != "Colombia"
        for k in range(n)
    ]


# --- Normalización y agrupación ----------------------------------------------


def test_normaliza_solo_comillas_y_espacios():
    assert X.normalizar("  Explica  «la  célula» \n ‘viva’ ") == (
        "Explica \"la célula\" 'viva'"
    )
    assert X.normalizar("“a”") == X.normalizar('"a"')
    # mayúsculas, tildes y punto final sí distinguen
    assert len({X.normalizar(t) for t in ("Mide.", "mide.", "Mide", "Mídé.")}) == 4


def test_agrupa_textos_iguales_y_conserva_el_denominador():
    textos = X.agrupar(
        [
            unidad("A:1", "Observo «todo»."),
            unidad("A:2", 'Observo  "todo".'),
            unidad("A:3", "Mido."),
        ]
    )
    assert [t["n_unidades"] for t in textos] == [2, 1]
    assert textos[0]["id_unidad"] == ["A:1", "A:2"]
    assert textos[0]["texto"] == "Observo «todo»."
    assert sum(t["n_unidades"] for t in textos) == 3
    assert len(textos[0]["origen"]) == 1


@pytest.mark.parametrize(
    ("unidades", "mensaje"),
    [
        ([unidad("A:1", "Mido."), unidad("A:1", "Observo.")], "repetido"),
        ([unidad("A:1", "   ")], "texto vacío"),
        (
            [unidad("A:1", "Mido."), unidad("A:2", "Mido.", idioma="pt")],
            "idiomas distintos",
        ),
    ],
)
def test_agrupar_falla(unidades, mensaje):
    with pytest.raises(ErrorPipeline, match=mensaje):
        X.agrupar(unidades)


# --- Lectura ------------------------------------------------------------------


def escribir(tmp_path, n_resumen: int = 1, sha: str | None = None):
    datos, resumen = tmp_path / "u.jsonl", tmp_path / "r.json"
    datos.write_text(json.dumps(unidad("A:1", "Mido.")) + "\n", encoding="utf-8")
    real = hashlib.sha256(datos.read_bytes()).hexdigest()
    resumen.write_text(
        json.dumps({"salida_datos_sha256": sha or real, "unidades": n_resumen}),
        encoding="utf-8",
    )
    return datos, resumen


def test_lee_una_extraccion_que_coincide(tmp_path):
    assert len(X.leer_extraccion(*escribir(tmp_path))) == 1


@pytest.mark.parametrize(
    ("cambio", "mensaje"),
    [({"sha": "0" * 64}, "sha256"), ({"n_resumen": 2}, "el resumen dice")],
)
def test_falla_si_el_archivo_no_es_el_del_resumen(tmp_path, cambio, mensaje):
    with pytest.raises(ErrorPipeline, match=mensaje):
        X.leer_extraccion(*escribir(tmp_path, **cambio))


# --- Muestra ------------------------------------------------------------------


def test_muestra_cinco_por_estrato_y_reproducible():
    unidades = todos_los_estratos()
    una = X.muestrear(unidades, 1, 5)
    assert Counter(m["estrato"] for m in una) == dict.fromkeys(X.ESTRATOS, 5)
    assert len(una) == 35
    assert una == X.muestrear(list(reversed(unidades)), 1, 5)
    assert una != X.muestrear(unidades, 2, 5)
    assert [m["id_muestra"] for m in una][:2] == ["P01", "P02"]
    assert set(una[0]) == {
        "id_muestra",
        "estrato",
        "id_unidad",
        "id_texto",
        "idioma",
        "texto",
    }


def test_muestra_sin_textos_repetidos():
    unidades = todos_los_estratos(5) + [
        unidad(f"CO-DBA-CN:rep{k}", "Texto CO-DBA-CN 0.") | {"documento": "CO-DBA-CN"}
        for k in range(20)
    ]
    muestra = X.muestrear(unidades, 3, 5)
    assert len({m["id_texto"] for m in muestra}) == 35


@pytest.mark.parametrize(
    ("unidades", "mensaje"),
    [
        (todos_los_estratos(4), "solo 4 textos"),
        (todos_los_estratos() + [unidad("CL:1", "Mido.", "Chile")], "sin estrato"),
        (todos_los_estratos() + [unidad("X:1", "Mido.")], "Colombia sin estrato"),
    ],
)
def test_muestrear_falla(unidades, mensaje):
    with pytest.raises(ErrorPipeline, match=mensaje):
        X.muestrear(unidades, 1, 5)


def test_reemplazar_toma_la_siguiente_y_deja_constancia():
    unidades = todos_los_estratos()
    base = X.muestrear(unidades, 1, 5)
    primera = base[4]["id_unidad"]
    una, _ = X.reemplazar(unidades, 1, 5, {primera: "vista"})
    segunda = una[4]["id_unidad"]
    final, constancia = X.reemplazar(
        unidades, 1, 5, {primera: "vista", segunda: "es ejemplo"}
    )
    assert [c["retirada"] for c in constancia] == [primera, segunda]
    assert [c["entra"] for c in constancia] == [segunda, final[4]["id_unidad"]]
    assert {c["id_muestra"] for c in constancia} == {"P05"}
    assert final[:4] + final[5:] == base[:4] + base[5:]
    assert not {primera, segunda} & {m["id_unidad"] for m in final}


def test_reemplazar_salta_el_texto_repetido_de_la_retirada():
    unidades = todos_los_estratos()
    elegida = X.muestrear(unidades, 1, 5)[0]
    gemelas = [
        unidad(f"CO-DBA-CN:gemela{k}", elegida["texto"]) | {"documento": "CO-DBA-CN"}
        for k in range(20)
    ]
    muestra, _ = X.reemplazar(
        unidades + gemelas,
        1,
        5,
        {X.muestrear(unidades + gemelas, 1, 5)[0]["id_unidad"]: "vista"},
    )
    textos = [m["texto"] for m in muestra]
    assert len(textos) == len(set(textos))


@pytest.mark.parametrize(
    ("retirada", "mensaje"),
    [("NO:1", "no está en la muestra")],
)
def test_reemplazar_falla(retirada, mensaje):
    with pytest.raises(ErrorPipeline, match=mensaje):
        X.reemplazar(todos_los_estratos(), 1, 5, {retirada: "x"})


def test_muestrear_falla_si_la_retirada_no_existe():
    with pytest.raises(ErrorPipeline, match="no existen"):
        X.muestrear(todos_los_estratos(), 1, 5, frozenset({"NO:1"}))


# --- Ejemplos del libro -------------------------------------------------------


def libro_con(i: str, texto: str) -> dict:
    return {"criterios": [{"ejemplos": {1: [{"id_unidad": i, "texto": texto}]}}]}


def test_marca_los_textos_de_los_ejemplos():
    unidades = [unidad("A:1", "Mido."), unidad("A:2", "Mido."), unidad("A:3", "Veo.")]
    ejemplos = X.ejemplos_del_libro(libro_con("A:2", "Mido."), unidades, [])
    marcados = X.marcar_ejemplos(X.agrupar(unidades), ejemplos)
    assert [t["ejemplo_en_libro"] for t in marcados] == [["A:2"], []]
    # el texto repetido sale entero de la verificación
    assert [t["fuera_de_verificacion"] for t in marcados] == [True, False]


@pytest.mark.parametrize(
    ("libro", "muestra", "mensaje"),
    [
        (libro_con("A:9", "Mido."), [], "no es el texto"),
        (libro_con("A:1", "Mido"), [], "no es el texto"),
        (libro_con("A:1", "Mido."), [{"id_texto": X.id_texto("Mido.")}], "piloto"),
        ({"criterios": []}, [], "no trae ejemplos"),
    ],
)
def test_ejemplos_del_libro_falla(libro, muestra, mensaje):
    with pytest.raises(ErrorPipeline, match=mensaje):
        X.ejemplos_del_libro(libro, [unidad("A:1", "Mido.")], muestra)


def test_no_sobrescribe(tmp_path):
    previa = tmp_path / "textos_unicos_09_v5.jsonl"
    previa.write_text("x", encoding="utf-8")
    with pytest.raises(ErrorPipeline, match="no se sobrescribe"):
        X.correr(tmp_path, tmp_path)
    assert previa.read_text(encoding="utf-8") == "x"


# --- Contra las extracciones y el libro ---------------------------------------

RUTAS = [X.CURRICULO / f"enunciados_09_{s}.jsonl" for s in X.EXTRACCIONES]
con_datos = pytest.mark.skipif(
    not all(r.is_file() for r in RUTAS), reason="faltan las extracciones del Bloque 9"
)


def jsonl(ruta) -> list[dict]:
    return [json.loads(x) for x in ruta.read_text(encoding="utf-8").splitlines()]


@pytest.fixture(scope="module")
def real(tmp_path_factory):
    d = tmp_path_factory.mktemp("textos")
    X.correr(d, d)
    return d, [u for r in RUTAS for u in jsonl(r)]


@con_datos
def test_real_conteos(real):
    d, unidades = real
    textos = jsonl(d / "textos_unicos_09_v5.jsonl")
    assert (len(unidades), len(textos)) == (820, 772)
    assert Counter(t["n_unidades"] for t in textos) == {1: 739, 2: 18, 3: 15}
    ids = [i for t in textos for i in t["id_unidad"]]
    assert sorted(ids) == sorted(u["id_unidad"] for u in unidades)
    por_id = {u["id_unidad"]: u for u in unidades}
    for t in textos:
        suyos = {X.normalizar(por_id[i]["texto"]) for i in t["id_unidad"]}
        assert suyos == {t["texto_normalizado"]}


@con_datos
def test_real_salidas_registradas(real):
    """Una corrida nueva da las mismas tablas que registran los resúmenes de git."""
    d, _ = real
    for nombre in ("textos_unicos_09_v5", "muestra_piloto_09_v5"):
        resumen = json.loads((X.TABLAS / f"{nombre}.json").read_text("utf-8"))
        nueva = hashlib.sha256((d / f"{nombre}.jsonl").read_bytes()).hexdigest()
        assert resumen["salida_datos_sha256"] == nueva
        assert '"texto":' not in json.dumps(resumen, ensure_ascii=False)


@con_datos
def test_real_muestra(real):
    d, unidades = real
    muestra = jsonl(d / "muestra_piloto_09_v5.jsonl")
    por_id = {u["id_unidad"]: u for u in unidades}
    assert Counter(m["estrato"] for m in muestra) == dict.fromkeys(X.ESTRATOS, 5)
    assert len({m["id_texto"] for m in muestra}) == 35
    for m in muestra:
        assert m["texto"] == por_id[m["id_unidad"]]["texto"]
        assert X.estrato_de(por_id[m["id_unidad"]]) == m["estrato"]
    # las 30 del primer sorteo se conservan; lo que se suma es de los DBA
    antes = json.loads((X.TABLAS / "muestra_piloto_09_v1.json").read_text("utf-8"))
    viejas = {m["id_unidad"] for m in antes["muestra"]}
    nuevas = {m["id_unidad"] for m in muestra}
    assert viejas <= nuevas
    assert {por_id[i]["documento"] for i in nuevas - viejas} == {"CO-DBA-CN"}


@con_datos
def test_real_reemplazo(real):
    d, unidades = real
    muestra = jsonl(d / "muestra_piloto_09_v5.jsonl")
    sorteo = X.muestrear(unidades, X.SEMILLA, 5)
    cambios = [
        (a["id_muestra"], a["id_unidad"], b["id_unidad"])
        for a, b in zip(sorteo, muestra, strict=True)
        if a != b
    ]
    assert cambios == [("P05", "CO-DBA-CN:G9.D3.E3", "CO-DBA-CN:G9.D5.E3")]
    resumen = json.loads((d / "muestra_piloto_09_v5.json").read_text("utf-8"))
    assert [(c["retirada"], c["entra"]) for c in resumen["reemplazos"]] == [
        ("CO-DBA-CN:G9.D3.E3", "CO-DBA-CN:G9.D3.E2"),
        ("CO-DBA-CN:G9.D3.E2", "CO-DBA-CN:G9.D5.E3"),
    ]
    # el motivo del segundo retiro es cierto: es un ejemplo del libro
    libro = yaml.safe_load(X.LIBRO.read_text(encoding="utf-8"))
    assert "CO-DBA-CN:G9.D3.E2" in {e["id_unidad"] for e in ejemplos(libro)}


def ejemplos(nodo):
    if isinstance(nodo, dict):
        if "id_unidad" in nodo and "texto" in nodo:
            yield nodo
        nodo = list(nodo.values())
    if isinstance(nodo, list):
        for hijo in nodo:
            yield from ejemplos(hijo)


def test_libro_estructura_y_fuentes():
    libro = yaml.safe_load(X.LIBRO.read_text(encoding="utf-8"))
    assert libro["campos_registro"] == [
        "icfes_uso_comprensivo",
        "icfes_explicacion_fenomenos",
        "icfes_indagacion",
        "pisa_1",
        "pisa_2",
        "pisa_3",
        "C03",
        "C05",
        "C08",
    ]
    fuente = X.RAIZ_REPO / libro["fuente_criterios"]["archivo"]
    assert libro["fuente_criterios"]["sha256"] == X.sha256_de(fuente)
    v1 = yaml.safe_load(fuente.read_text(encoding="utf-8"))["criterios"]
    textos = {c["id"]: c["enunciado"] for c in v1}
    assert [c["id"] for c in libro["criterios"]] == ["C03", "C05", "C08"]
    for c in libro["criterios"]:
        assert c["enunciado"] == textos[c["id"]]
        assert c["cuenta"] and c["no_cuenta"]
        assert c["ejemplos"][0] and c["ejemplos"][1]
    for marco in ("icfes", "pisa"):
        bloque = libro["competencias"][marco]
        for valor in bloque["valores"]:
            assert bloque[valor]["ejemplos"]["si"] and bloque[valor]["ejemplos"]["no"]
            for contra in bloque[valor]["ejemplos"]["no"]:
                assert contra["corresponde"] in [*bloque["valores"], "ninguna"]
                assert contra["corresponde"] != valor


@con_datos
def test_libro_ejemplos_reales_marcados_y_fuera_del_piloto(real):
    d, unidades = real
    por_id = {u["id_unidad"]: u for u in unidades}
    piloto = {m["id_texto"] for m in jsonl(d / "muestra_piloto_09_v5.jsonl")}
    hallados = list(ejemplos(yaml.safe_load(X.LIBRO.read_text(encoding="utf-8"))))
    ids = {e["id_unidad"] for e in hallados}
    assert len(ids) == 44
    for e in hallados:
        assert e["texto"] == por_id[e["id_unidad"]]["texto"]
        assert X.id_texto(X.normalizar(e["texto"])) not in piloto
        # ICFES y PISA quedan sin usar, para poder cotejar su competencia declarada;
        # la excepción es la viñeta de predicciones (D61, séptima adenda)
        assert e["id_unidad"] == "OCDE-PISA2025-MARCO:C1.3" or por_id[e["id_unidad"]][
            "documento"
        ] not in (
            "CO-ICFES-MR-CN-S11",
            "OCDE-PISA2025-MARCO",
        )
    textos = jsonl(d / "textos_unicos_09_v5.jsonl")
    fuera = [t for t in textos if t["fuera_de_verificacion"]]
    assert {i for t in fuera for i in t["ejemplo_en_libro"]} == ids
    # D61, séptima adenda: a los 44 ejemplos se suman 4 unidades de disena.4
    casos = {i for t in fuera for i in t["caso_limite_en_libro"]}
    assert casos == {f"PE-PCS-2016:S{g}.disena.4" for g in range(2, 6)}
    assert len(ids | casos) == 48
    # 38 textos: 4.º y 5.º comparten el suyo
    assert (len(fuera), sum(t["n_unidades"] for t in fuera)) == (47, 58)
    assert len(textos) - len(fuera) == 725


def plano(texto: str) -> str:
    return " ".join(texto.split())


@pytest.mark.parametrize("marco", ["icfes", "pisa"])
def test_libro_citas_en_el_pdf(marco):
    libro = yaml.safe_load(X.LIBRO.read_text(encoding="utf-8"))
    fuente = libro["fuentes_competencias"][marco]
    pdf = X.RAIZ_REPO / fuente["archivo"]
    if not pdf.is_file():
        pytest.skip(f"falta {pdf.name}")
    assert fuente["sha256"] == X.sha256_de(pdf)
    bloque = libro["competencias"][marco]
    for valor in bloque["valores"]:
        cita = bloque[valor]["cita"]
        if valor == "ninguna":
            assert cita.startswith("Sin cita: categoría propia de D61")
            continue
        for c in cita:
            n = str(c["pagina_pdf"])
            orden = ["pdftotext", "-f", n, "-l", n, str(pdf), "-"]
            assert plano(c["texto"]) in plano(ejecutar(orden).stdout), (valor, n)


@con_datos
def test_real_elegibles_y_tamano_de_la_verificacion(real):
    """D61: 725 textos elegibles y una muestra de 150 (celdas país × CINE)."""
    d, unidades = real
    por_id = {u["id_unidad"]: u for u in unidades}
    libro = yaml.safe_load(X.LIBRO.read_text(encoding="utf-8"))
    visibles = {
        i
        for c in libro["criterios"]
        for caso in c.get("casos_limite_resueltos", [])
        for i in caso["unidades_fuera_de_verificacion"]
    }
    assert visibles == {f"PE-PCS-2016:S{g}.disena.4" for g in range(2, 6)}
    elegibles = [
        t
        for t in jsonl(d / "textos_unicos_09_v5.jsonl")
        if not (t["fuera_de_verificacion"] or visibles & set(t["id_unidad"]))
    ]
    celdas = Counter()
    for t in elegibles:
        suyas = [por_id[i] for i in t["id_unidad"]]
        pais = {u["pais"] for u in suyas}
        assert len(pais) == 1
        niveles = tuple(sorted({n for u in suyas for n in u["nivel_cine"]}))
        celdas[(pais.pop(), niveles)] += 1
    muestra = {k: min(n, max(10, math.ceil(0.15 * n))) for k, n in celdas.items()}
    assert (len(elegibles), sum(muestra.values())) == (725, 150)
    assert (celdas[("Perú", (2,))], celdas[("Perú", (3,))]) == (52, 37)
    assert muestra[("Perú", (2, 3))] == 1


@con_datos
def test_real_resumen_de_la_verificacion(real):
    d, _ = real
    resumen = json.loads((d / "textos_unicos_09_v5.json").read_text("utf-8"))
    assert resumen["fuera_de_verificacion"] == {
        "unidades_con_codigo_a_la_vista": 48,
        "textos": 47,
        "unidades_con_esos_textos": 58,
        "textos_elegibles": 725,
    }
    assert resumen["ejemplos_del_libro"]["unidades"] == 44
    assert resumen["casos_limite_del_libro"]["unidades"] == 4


def libro_con_caso(unidades_fuera: list) -> dict:
    caso = {"alcance": "x", "unidades_fuera_de_verificacion": unidades_fuera}
    return {"criterios": [{"casos_limite_resueltos": [caso]}, {"id": "sin casos"}]}


def test_marca_las_unidades_de_los_casos_limite():
    unidades = [unidad("A:1", "Mido."), unidad("A:2", "Mido."), unidad("A:3", "Veo.")]
    casos = X.casos_limite_del_libro(libro_con_caso(["A:2"]), unidades, [])
    textos = X.marcar_ejemplos(X.agrupar(unidades), {})
    marcados = X.marcar_casos_limite(textos, casos)
    assert [t["caso_limite_en_libro"] for t in marcados] == [["A:2"], []]
    assert [t["fuera_de_verificacion"] for t in marcados] == [True, False]
    assert X.resumen_verificacion(marcados)["textos_elegibles"] == 1


@pytest.mark.parametrize(
    ("unidades_fuera", "muestra", "mensaje"),
    [
        ([], [], "sin unidades"),
        (["A:9"], [], "no existe"),
        (["A:1"], [{"id_texto": X.id_texto("Mido.")}], "en el piloto"),
    ],
)
def test_casos_limite_falla(unidades_fuera, muestra, mensaje):
    libro = libro_con_caso(unidades_fuera)
    with pytest.raises(ErrorPipeline, match=mensaje):
        X.casos_limite_del_libro(libro, [unidad("A:1", "Mido.")], muestra)
