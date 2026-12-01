"""Textos únicos y muestra del piloto de la codificación curricular (Bloque 9; D61).

Lee las 820 unidades extraídas (siete JSONL), comprueba que cada archivo sea el que
registró su extracción (sha256 y conteo) y arma:

- la tabla de textos únicos: un registro por texto distinto (normalizando solo espacios
  y comillas), con la lista de id_unidad que lo comparten. Cada texto se codifica una
  vez y su código se replica a sus unidades; el denominador sigue siendo 820.
- la muestra del piloto: 5 unidades por estrato (DBA, EBC + ICFES, PISA, PE, AR, MX,
  BR), al azar con semilla fija y sin repetir texto. Lleva solo identificadores, idioma
  y texto: nada del contexto (competencia declarada, columna, estándar), para codificar
  a ciegas. Una unidad se puede retirar con su motivo (RETIRADAS): entra la siguiente
  de la misma baraja y el reemplazo queda en el resumen.

La tabla de textos marca además los que tienen su código a la vista en el libro (sus
ejemplos y las unidades de sus casos límite): quedan fuera de la muestra de verificación
humana. El script falla si un ejemplo no tiene el texto exacto de su unidad, si una
unidad de un caso límite no existe o si alguna de ellas está en el piloto.

Las dos tablas traen texto y van a data/processed/curriculo/ (fuera de git); a
outputs/tablas/ van los resúmenes, sin texto.

    PYTHONPATH=src .venv/bin/python -m rs_pipeline.textos_09
"""

from __future__ import annotations

import hashlib
import json
import random
from collections import Counter
from datetime import date
from pathlib import Path

import yaml

from rs_pipeline.extraccion_09 import relativa
from rs_pipeline.ocr_pe_09 import sha256_de
from rs_pipeline.semantico_texto import fallar

RAIZ_REPO = Path(__file__).resolve().parents[2]
CURRICULO = RAIZ_REPO / "data" / "processed" / "curriculo"
TABLAS = RAIZ_REPO / "outputs" / "tablas"
LIBRO = RAIZ_REPO / "config" / "libro_codigos_09.yaml"
# Sufijo de cada extracción vigente (la v1 de ICFES y PISA no se usa; D60)
EXTRACCIONES = ("v2", "dba_v1", "ebc_v1", "pe_v1", "ar_v1", "mx_v1", "br_v1")
TOTAL_UNIDADES = 820
SEMILLA = 20261129
POR_ESTRATO = 5
# Unidades retiradas del piloto, en el orden en que se retiran (D61, segunda adenda)
RETIRADAS = {
    "CO-DBA-CN:G9.D3.E3": "su texto se vio al escribir el libro de códigos",
    "CO-DBA-CN:G9.D3.E2": "era la siguiente del sorteo, pero es un ejemplo del libro",
}
# «pais» de la unidad -> sus estratos del piloto, en orden de sorteo (D61)
PAISES = {
    "Colombia": ("CO-DBA", "CO-EBC-ICFES"),
    "OCDE": ("PISA",),
    "Perú": ("PE",),
    "Argentina": ("AR",),
    "México": ("MX",),
    "Brasil": ("BR",),
}
# Colombia tiene dos estratos: se decide por el documento
ESTRATO_CO = {
    "CO-DBA-CN": "CO-DBA",
    "CO-EBC-2004": "CO-EBC-ICFES",
    "CO-ICFES-MR-CN-S11": "CO-EBC-ICFES",
}
ESTRATOS = tuple(e for suyos in PAISES.values() for e in suyos)
COMILLAS = str.maketrans(
    {"«": '"', "»": '"', "“": '"', "”": '"', "„": '"', "‘": "'", "’": "'", "‚": "'"}
)


def normalizar(texto: str) -> str:
    """Solo comillas y espacios (D61): no toca mayúsculas, tildes ni puntuación."""
    return " ".join(texto.translate(COMILLAS).split())


def id_texto(normalizado: str) -> str:
    return "T-" + hashlib.sha256(normalizado.encode("utf-8")).hexdigest()[:12]


def leer_extraccion(ruta_datos: Path, ruta_resumen: Path) -> list[dict]:
    """Unidades de un archivo, si coincide con lo que registró su extracción."""
    for ruta in (ruta_datos, ruta_resumen):
        if not ruta.is_file():
            fallar(f"falta {ruta}")
    resumen = json.loads(ruta_resumen.read_text(encoding="utf-8"))
    if sha256_de(ruta_datos) != resumen["salida_datos_sha256"]:
        fallar(f"el sha256 de {ruta_datos.name} no es el de {ruta_resumen.name}")
    lineas = ruta_datos.read_text(encoding="utf-8").splitlines()
    unidades = [json.loads(x) for x in lineas]
    if len(unidades) != resumen["unidades"]:
        fallar(
            f"{ruta_datos.name}: {len(unidades)} unidades; el resumen dice "
            f"{resumen['unidades']}"
        )
    return unidades


def agrupar(unidades: list[dict]) -> list[dict]:
    """Un registro por texto normalizado, en el orden en que aparece por primera vez."""
    vistos: set[str] = set()
    grupos: dict[str, dict] = {}
    for u in unidades:
        if u["id_unidad"] in vistos:
            fallar(f"id_unidad repetido: {u['id_unidad']}")
        vistos.add(u["id_unidad"])
        norm = normalizar(u["texto"])
        if not norm:
            fallar(f"{u['id_unidad']}: texto vacío")
        clave = id_texto(norm)
        grupo = grupos.setdefault(
            clave,
            {
                "id_texto": clave,
                "texto": u["texto"],
                "texto_normalizado": norm,
                "idioma": u["idioma"],
                "n_unidades": 0,
                "id_unidad": [],
                "origen": [],
            },
        )
        if (grupo["texto_normalizado"], grupo["idioma"]) != (norm, u["idioma"]):
            fallar(f"{u['id_unidad']}: dos textos o idiomas distintos con id {clave}")
        grupo["n_unidades"] += 1
        grupo["id_unidad"].append(u["id_unidad"])
        origen = {k: u[k] for k in ("documento", "archivo", "sha256_archivo")}
        if origen not in grupo["origen"]:
            grupo["origen"].append(origen)
    return list(grupos.values())


def estrato_de(u: dict) -> str:
    if u["pais"] not in PAISES:
        fallar(f"país sin estrato: {u['pais']}")
    if u["pais"] != "Colombia":
        return PAISES[u["pais"]][0]
    if u["documento"] not in ESTRATO_CO:
        fallar(f"documento de Colombia sin estrato: {u['documento']}")
    return ESTRATO_CO[u["documento"]]


def muestrear(
    unidades: list[dict],
    semilla: int,
    por_estrato: int,
    retiradas: frozenset[str] = frozenset(),
) -> list[dict]:
    """Al azar dentro de cada estrato, sin dos unidades con el mismo texto.

    Se baraja una vez cada país y cada estrato toma sus primeras unidades de esa
    baraja. Así Colombia se parte en dos sin cambiar la semilla ni el sorteo de los
    demás países. Los textos de las unidades retiradas se saltan: entra la siguiente.
    """
    estratos = {u["id_unidad"]: estrato_de(u) for u in unidades}
    desconocidas = retiradas - set(estratos)
    if desconocidas:
        fallar(f"unidades retiradas que no existen: {sorted(desconocidas)}")
    fuera = {
        id_texto(normalizar(u["texto"]))
        for u in unidades
        if u["id_unidad"] in retiradas
    }
    azar = random.Random(semilla)  # noqa: S311 (muestreo reproducible, no secretos)
    muestra: list[dict] = []
    for pais, suyos in PAISES.items():
        bolsa = sorted(
            (u for u in unidades if u["pais"] == pais), key=lambda u: u["id_unidad"]
        )
        azar.shuffle(bolsa)
        for estrato in suyos:
            candidatas = [u for u in bolsa if estratos[u["id_unidad"]] == estrato]
            candidatas = [
                u for u in candidatas if id_texto(normalizar(u["texto"])) not in fuera
            ]
            muestra += _primeras(candidatas, estrato, por_estrato, len(muestra))
    return muestra


def _primeras(bolsa: list[dict], estrato: str, cuantas: int, antes: int) -> list[dict]:
    """Las primeras unidades de la baraja con textos distintos."""
    elegidas: list[dict] = []
    textos: set[str] = set()
    for u in bolsa:
        clave = id_texto(normalizar(u["texto"]))
        if clave in textos or len(textos) == cuantas:
            continue
        textos.add(clave)
        elegidas.append(
            {
                "id_muestra": f"P{antes + len(elegidas) + 1:02d}",
                "estrato": estrato,
                "id_unidad": u["id_unidad"],
                "id_texto": clave,
                "idioma": u["idioma"],
                "texto": u["texto"],
            }
        )
    if len(textos) != cuantas:
        fallar(f"estrato {estrato}: solo {len(textos)} textos distintos")
    return elegidas


def reemplazar(
    unidades: list[dict], semilla: int, por_estrato: int, retiradas: dict[str, str]
) -> tuple[list[dict], list[dict]]:
    """La muestra tras retirar unidades una por una, y la constancia de cada cambio."""
    fuera: frozenset[str] = frozenset()
    muestra = muestrear(unidades, semilla, por_estrato)
    constancia = []
    for retirada, motivo in retiradas.items():
        antes = {m["id_unidad"]: m for m in muestra}
        if retirada not in antes:
            fallar(f"se retira una unidad que no está en la muestra: {retirada}")
        fuera |= {retirada}
        muestra = muestrear(unidades, semilla, por_estrato, fuera)
        entran = [m["id_unidad"] for m in muestra if m["id_unidad"] not in antes]
        if len(entran) != 1:
            fallar(f"al retirar {retirada} deben entrar 1 y entran {len(entran)}")
        constancia.append(
            {
                "id_muestra": antes[retirada]["id_muestra"],
                "estrato": antes[retirada]["estrato"],
                "retirada": retirada,
                "motivo": motivo,
                "entra": entran[0],
            }
        )
    return muestra, constancia


def _con_ejemplo(nodo: object) -> list[dict]:
    """Todo bloque del libro que cite una unidad (tiene id_unidad y texto)."""
    if isinstance(nodo, dict):
        if "id_unidad" in nodo and "texto" in nodo:
            return [nodo]
        nodo = list(nodo.values())
    if isinstance(nodo, list):
        return [e for hijo in nodo for e in _con_ejemplo(hijo)]
    return []


def ejemplos_del_libro(
    libro: dict, unidades: list[dict], muestra: list[dict]
) -> dict[str, str]:
    """id_unidad -> id_texto de cada ejemplo; falla si no es real o va en el piloto."""
    por_id = {u["id_unidad"]: u for u in unidades}
    piloto = {m["id_texto"] for m in muestra}
    salida: dict[str, str] = {}
    for e in _con_ejemplo(libro):
        i = e["id_unidad"]
        if i not in por_id or por_id[i]["texto"] != e["texto"]:
            fallar(f"ejemplo del libro que no es el texto de su unidad: {i}")
        clave = id_texto(normalizar(e["texto"]))
        if clave in piloto:
            fallar(f"ejemplo del libro en el piloto: {i}")
        salida[i] = clave
    if not salida:
        fallar("el libro no trae ejemplos")
    return salida


def marcar_ejemplos(textos: list[dict], ejemplos: dict[str, str]) -> list[dict]:
    """Agrega a cada texto qué ejemplos del libro tiene y si sale de la verificación."""
    marcados = []
    for t in textos:
        suyos = sorted(i for i, clave in ejemplos.items() if clave == t["id_texto"])
        marcados.append(
            t | {"ejemplo_en_libro": suyos, "fuera_de_verificacion": bool(suyos)}
        )
    return marcados


def casos_limite_del_libro(
    libro: dict, unidades: list[dict], muestra: list[dict]
) -> dict[str, str]:
    """id_unidad -> id_texto de las unidades que un caso límite deja a la vista."""
    por_id = {u["id_unidad"]: u for u in unidades}
    piloto = {m["id_texto"] for m in muestra}
    salida: dict[str, str] = {}
    for criterio in libro["criterios"]:
        casos = (
            criterio["casos_limite_resueltos"]
            if "casos_limite_resueltos" in criterio
            else []
        )
        for caso in casos:
            if not caso.get("unidades_fuera_de_verificacion"):
                fallar(f"caso límite sin unidades: {caso.get('alcance')}")
            for i in caso["unidades_fuera_de_verificacion"]:
                if i not in por_id:
                    fallar(f"unidad de un caso límite que no existe: {i}")
                clave = id_texto(normalizar(por_id[i]["texto"]))
                if clave in piloto:
                    fallar(f"unidad de un caso límite en el piloto: {i}")
                salida[i] = clave
    return salida


def marcar_casos_limite(textos: list[dict], casos: dict[str, str]) -> list[dict]:
    """Agrega las unidades de casos límite y saca sus textos de la verificación."""
    marcados = []
    for t in textos:
        suyos = sorted(i for i, clave in casos.items() if clave == t["id_texto"])
        marcados.append(
            t
            | {
                "caso_limite_en_libro": suyos,
                "fuera_de_verificacion": t["fuera_de_verificacion"] or bool(suyos),
            }
        )
    return marcados


def resumen_verificacion(textos: list[dict]) -> dict:
    """Qué queda fuera de la muestra de verificación y cuántos textos son elegibles."""
    fuera = [t for t in textos if t["fuera_de_verificacion"]]
    visibles = {
        i for t in fuera for i in t["ejemplo_en_libro"] + t["caso_limite_en_libro"]
    }
    return {
        "unidades_con_codigo_a_la_vista": len(visibles),
        "textos": len(fuera),
        "unidades_con_esos_textos": sum(t["n_unidades"] for t in fuera),
        "textos_elegibles": len(textos) - len(fuera),
    }


def conteos_textos(unidades: list[dict], textos: list[dict]) -> dict:
    por_estrato = {}
    for estrato in ESTRATOS:
        suyas = [u for u in unidades if estrato_de(u) == estrato]
        por_estrato[estrato] = {
            "unidades": len(suyas),
            "textos_unicos": len({normalizar(u["texto"]) for u in suyas}),
        }
    documentos = {t["id_texto"]: {o["documento"] for o in t["origen"]} for t in textos}
    return {
        "unidades": len(unidades),
        "textos_unicos": len(textos),
        "textos_en_mas_de_una_unidad": sum(t["n_unidades"] > 1 for t in textos),
        "unidades_por_texto": dict(
            sorted(Counter(str(t["n_unidades"]) for t in textos).items())
        ),
        "textos_compartidos_entre_documentos": sum(
            len(d) > 1 for d in documentos.values()
        ),
        "por_estrato": por_estrato,
    }


def _escribir_jsonl(ruta: Path, filas: list[dict]) -> None:
    ruta.parent.mkdir(parents=True, exist_ok=True)
    with ruta.open("w", encoding="utf-8") as f:
        for fila in filas:
            f.write(json.dumps(fila, ensure_ascii=False) + "\n")


def _escribir_resumen(ruta: Path, resumen: dict) -> None:
    ruta.parent.mkdir(parents=True, exist_ok=True)
    ruta.write_text(
        json.dumps(resumen, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


def correr(carpeta_datos: Path, carpeta_resumenes: Path) -> tuple[dict, dict]:
    datos_textos = carpeta_datos / "textos_unicos_09_v5.jsonl"
    datos_muestra = carpeta_datos / "muestra_piloto_09_v5.jsonl"
    res_textos = carpeta_resumenes / "textos_unicos_09_v5.json"
    res_muestra = carpeta_resumenes / "muestra_piloto_09_v5.json"
    for ruta in (datos_textos, datos_muestra, res_textos, res_muestra):
        if ruta.exists():
            fallar(f"ya existe {ruta}; no se sobrescribe")
    unidades: list[dict] = []
    entradas = []
    for sufijo in EXTRACCIONES:
        ruta = CURRICULO / f"enunciados_09_{sufijo}.jsonl"
        suyas = leer_extraccion(ruta, TABLAS / f"extraccion_09_{sufijo}.json")
        unidades += suyas
        entradas.append(
            {
                "archivo": relativa(ruta),
                "sha256": sha256_de(ruta),
                "unidades": len(suyas),
            }
        )
    if len(unidades) != TOTAL_UNIDADES:
        fallar(f"hay {len(unidades)} unidades; se esperaban {TOTAL_UNIDADES}")
    muestra, reemplazos = reemplazar(unidades, SEMILLA, POR_ESTRATO, RETIRADAS)
    if not LIBRO.is_file():
        fallar(f"falta {LIBRO}")
    libro = yaml.safe_load(LIBRO.read_text(encoding="utf-8"))
    ejemplos = ejemplos_del_libro(libro, unidades, muestra)
    casos = casos_limite_del_libro(libro, unidades, muestra)
    textos = marcar_casos_limite(marcar_ejemplos(agrupar(unidades), ejemplos), casos)
    _escribir_jsonl(datos_textos, textos)
    _escribir_jsonl(datos_muestra, muestra)
    comun = {"decision": "D61", "fecha": date.today().isoformat(), "entradas": entradas}
    de_textos = comun | {
        "normalizacion": "comillas tipográficas a rectas y espacios colapsados",
        **conteos_textos(unidades, textos),
        "libro": {
            "archivo": relativa(LIBRO),
            "version": libro["version"],
            "sha256": sha256_de(LIBRO),
        },
        "ejemplos_del_libro": {
            "unidades": len(ejemplos),
            "textos_fuera_de_verificacion": len(set(ejemplos.values())),
            "unidades_con_esos_textos": sum(
                t["n_unidades"] for t in textos if t["ejemplo_en_libro"]
            ),
            "id_unidad": sorted(ejemplos),
        },
        "casos_limite_del_libro": {
            "unidades": len(casos),
            "id_unidad": sorted(casos),
        },
        "fuera_de_verificacion": resumen_verificacion(textos),
        "salida_datos": relativa(datos_textos),
        "salida_datos_sha256": sha256_de(datos_textos),
    }
    documento = {u["id_unidad"]: u["documento"] for u in unidades}
    de_muestra = comun | {
        "semilla": SEMILLA,
        "por_estrato": POR_ESTRATO,
        "reemplazos": reemplazos,
        "unidades": len(muestra),
        "por_documento": dict(Counter(documento[m["id_unidad"]] for m in muestra)),
        "muestra": [{k: v for k, v in m.items() if k != "texto"} for m in muestra],
        "salida_datos": relativa(datos_muestra),
        "salida_datos_sha256": sha256_de(datos_muestra),
    }
    _escribir_resumen(res_textos, de_textos)
    _escribir_resumen(res_muestra, de_muestra)
    return de_textos, de_muestra


def main() -> None:
    textos, muestra = correr(CURRICULO, TABLAS)
    print(
        json.dumps(
            {k: v for k, v in textos.items() if k != "entradas"},
            ensure_ascii=False,
            indent=2,
        )
    )
    print(f"muestra: {muestra['unidades']} unidades {muestra['por_documento']}")


if __name__ == "__main__":
    main()
