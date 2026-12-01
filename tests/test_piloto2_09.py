"""Tests de la muestra del segundo piloto del Bloque 9 (D61, séptima adenda).

Primero con unidades armadas a mano. Al final, si están en el disco, contra las
extracciones: la selección se repite y debe dar los 40 textos aprobados y el mismo
archivo a ciegas que registra el resumen de git.
"""

import hashlib
import json
from collections import Counter

import pytest

from rs_pipeline import piloto2_09 as P
from rs_pipeline.semantico_texto import ErrorPipeline

FRASES = (
    "Observo los volcanes.",
    "Clasifica rocas sedimentarias.",
    "Describe el sistema digestivo humano.",
    "Reconoce planetas lejanos.",
    "Nombra huesos del cráneo.",
    "Dibuja el ciclo del agua en la montaña.",
    "Lista aves migratorias del trópico.",
    "Ubica minerales en un mapa regional antiguo.",
)


def unidad(i: str, texto: str, documento: str = "A") -> dict:
    return {"id_unidad": i, "texto": texto, "documento": documento, "idioma": "es"}


def varias(documento: str, desde: int, cuantas: int) -> list[dict]:
    return [
        unidad(f"{documento}:{k}", FRASES[k], documento)
        for k in range(desde, desde + cuantas)
    ]


# --- Palabras clave ------------------------------------------------------------


@pytest.mark.parametrize(
    ("palabra", "texto", "esperado"),
    [
        ("mide", "Realizo mediciones con instrumentos.", True),
        ("mide", "Realizar medições com sensores.", True),
        ("mide", "Considera las medidas de seguridad.", False),
        ("datos", "Analisar dados de consumo.", True),
        ("datos", "Interpret data.", True),
        ("grafica", "Describe el relieve geográfico.", False),
        ("grafica", "Representa datos en gráficas.", True),
        ("contrasta", "La contrastación entre modelos.", True),
        ("verifica", "Comprueba el funcionamiento.", True),
        ("variables", "Identificar as variáveis envolvidas.", True),
        ("prototipo", "Construye circuitos eléctricos.", True),
    ],
)
def test_patrones(palabra, texto, esperado):
    halladas = P.candidatas([unidad("A:1", texto)], set())
    assert bool(halladas[palabra]) is esperado


def test_candidatas_salta_los_textos_excluidos():
    unidades = [unidad("A:1", "Mido datos."), unidad("A:2", "Mido  datos.")]
    fuera = {P.clave(unidades[0])}
    assert P.candidatas(unidades, fuera)["datos"] == []


# --- Selección -----------------------------------------------------------------


def test_llena_las_cuotas_y_es_reproducible():
    halladas = {"x": varias("A", 0, 4), "y": varias("B", 4, 4)}
    una = P.seleccionar(halladas, {"x": 3, "y": 2}, 1)
    assert Counter(p for p, _ in una) == {"x": 3, "y": 2}
    assert una == P.seleccionar(halladas, {"x": 3, "y": 2}, 1)
    assert len({u["id_unidad"] for _, u in una}) == 5


def test_prefiere_el_documento_menos_usado():
    halladas = {"x": varias("A", 0, 6) + varias("B", 6, 2)}
    una = P.seleccionar(halladas, {"x": 4}, 3)
    assert Counter(u["documento"] for _, u in una) == {"A": 2, "B": 2}


def test_no_toma_dos_textos_parecidos():
    iguales = [
        unidad("A:1", "Registro mis resultados en forma ordenada."),
        unidad("A:2", "Registro mis resultados en forma ordenado."),
        unidad("A:3", FRASES[0]),
    ]
    una = P.seleccionar({"x": iguales}, {"x": 2}, 5)
    assert "A:3" in {u["id_unidad"] for _, u in una}


@pytest.mark.parametrize(
    "bolsa",
    [
        varias("A", 0, 2),  # menos candidatas que la cuota
        varias("A", 0, 8),  # alcanza en número, pero no con el tope por documento
    ],
)
def test_falla_si_una_cuota_no_se_llena(bolsa):
    with pytest.raises(ErrorPipeline, match="no alcanzan"):
        P.seleccionar({"x": bolsa}, {"x": P.TOPE_POR_DOCUMENTO + 1}, 1)


def test_a_ciegas_solo_tres_campos_y_orden_propio():
    elegidas = [("x", u) for u in varias("A", 0, 8)]
    filas = P.a_ciegas(elegidas, 1)
    assert all(tuple(f) == P.CAMPOS_A_CIEGAS for f in filas)
    assert filas == P.a_ciegas(list(reversed(elegidas)), 1)
    assert [f["texto"] for f in filas] != list(FRASES)
    assert sorted(f["texto"] for f in filas) == sorted(FRASES)


def test_cotejar_aprobada():
    elegidas = [("x", unidad("A:1", FRASES[0]))]
    aprobada = [
        {"palabra": "x", "id_unidad": "A:1", "id_texto": P.clave(elegidas[0][1])}
    ]
    P.cotejar_aprobada(elegidas, aprobada)
    with pytest.raises(ErrorPipeline, match="no es la aprobada"):
        P.cotejar_aprobada([("x", unidad("A:2", FRASES[1]))], aprobada)


def test_falla_si_una_excluida_no_existe():
    with pytest.raises(ErrorPipeline, match="no existen"):
        P.elegir([unidad("A:1", "Mido.")], ["NO:1"])


def test_no_sobrescribe(tmp_path):
    previa = tmp_path / f"{P.NOMBRE}.jsonl"
    previa.write_text("x", encoding="utf-8")
    with pytest.raises(ErrorPipeline, match="no se sobrescribe"):
        P.correr(tmp_path, tmp_path)
    assert previa.read_text(encoding="utf-8") == "x"


# --- Contra las extracciones y las salidas registradas --------------------------

RUTAS = [P.X.CURRICULO / f"enunciados_09_{s}.jsonl" for s in P.X.EXTRACCIONES]
RESUMEN = P.X.TABLAS / f"{P.NOMBRE}.json"
con_datos = pytest.mark.skipif(
    not all(r.is_file() for r in RUTAS), reason="faltan las extracciones del Bloque 9"
)


@pytest.fixture(scope="module")
def real():
    unidades, _ = P.leer_unidades()
    resumen = json.loads(RESUMEN.read_text(encoding="utf-8"))
    return unidades, resumen


@con_datos
def test_real_la_seleccion_es_la_aprobada(real):
    unidades, resumen = real
    elegidas = P.elegir(unidades, resumen["unidades_excluidas_por_el_libro"])
    aprobada = json.loads(P.APROBADA.read_text(encoding="utf-8"))["muestra"]
    P.cotejar_aprobada(elegidas, aprobada)
    P.cotejar_aprobada(elegidas, resumen["muestra"])
    textos = {P.clave(u) for _, u in elegidas}
    assert (len(elegidas), len(textos)) == (40, 40)
    assert Counter(p for p, _ in elegidas) == P.CUOTAS
    assert max(Counter(u["documento"] for _, u in elegidas).values()) <= 6
    assert not textos & P.textos_del_piloto_1(unidades)
    # ningún texto de la muestra tenía su código en el libro al escogerla
    por_id = {u["id_unidad"]: u for u in unidades}
    excluidas = resumen["unidades_excluidas_por_el_libro"]
    assert len(excluidas) == 48
    assert not textos & {P.clave(por_id[i]) for i in excluidas}


@con_datos
def test_real_archivo_a_ciegas(real):
    unidades, resumen = real
    elegidas = P.elegir(unidades, resumen["unidades_excluidas_por_el_libro"])
    filas = P.a_ciegas(elegidas, P.SEMILLA)
    contenido = "".join(json.dumps(f, ensure_ascii=False) + "\n" for f in filas)
    sha = hashlib.sha256(contenido.encode("utf-8")).hexdigest()
    assert resumen["salida_datos_sha256"] == sha
    ruta = P.X.RAIZ_REPO / resumen["salida_datos"]
    if ruta.is_file():
        assert ruta.read_text(encoding="utf-8") == contenido
    assert '"texto":' not in json.dumps(resumen, ensure_ascii=False)
