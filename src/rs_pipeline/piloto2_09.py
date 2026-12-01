"""Muestra del segundo piloto de la codificación curricular (D61, séptima adenda).

Es una muestra intencional, no aleatoria: 40 textos escogidos por palabras clave para
poner a prueba C03, C05 y C08. Sirve para afinar las reglas; no estima frecuencias ni
acuerdo del corpus.

Cómo escoge:

- Quedan fuera los textos del primer piloto y los que tienen su código escrito en el
  libro (ejemplos y casos límite).
- Va de la palabra con menos candidatas a la que tiene más. En cada paso toma, de la
  baraja con semilla fija, la unidad del documento menos usado, sin pasar de 6 por
  documento ni repetir un texto parecido (similitud de 0,85 o más).
- El resultado debe ser el aprobado (outputs/tablas/propuesta_piloto2_09_v1.json); si
  difiere, falla.

Escribe el archivo para codificar a ciegas (solo id_texto, idioma y texto, barajado),
que va a data/processed/curriculo/ (fuera de git), y un resumen sin textos en
outputs/tablas/. El resumen guarda las unidades que el libro dejaba fuera al escoger,
para repetir la selección aunque el libro fije después ejemplos nuevos.

    PYTHONPATH=src .venv/bin/python -m rs_pipeline.piloto2_09
"""

from __future__ import annotations

import difflib
import json
import random
import re
from collections import Counter
from datetime import date
from pathlib import Path

import yaml

from rs_pipeline import textos_09 as X
from rs_pipeline.extraccion_09 import relativa
from rs_pipeline.ocr_pe_09 import sha256_de
from rs_pipeline.semantico_texto import fallar

SEMILLA = 20261130
TOPE_POR_DOCUMENTO = 6
SIMILITUD_MAXIMA = 0.85
APROBADA = X.TABLAS / "propuesta_piloto2_09_v1.json"
NOMBRE = "muestra_piloto2_09_v1"
CAMPOS_A_CIEGAS = ("id_texto", "idioma", "texto")
# Textos por palabra clave; suman 40. «registra» solo tenía 3 disponibles.
CUOTAS = {
    "experimenta": 5,
    "mide": 5,
    "registra": 3,
    "datos": 5,
    "grafica": 4,
    "contrasta": 5,
    "verifica": 5,
    "variables": 4,
    "prototipo": 4,
}
# En español, inglés y portugués. «prototipo» se amplió a los objetos que nombra C03.
PATRONES = {
    "experimenta": r"\b(experiment\w*|experiência\w*)",
    "mide": (
        r"\b(mide|miden|mido|midiendo|medir|medici[oó]n|mediciones|medi[çc][ãa]o"
        r"|medi[çc][õo]es|measur\w+)\b"
    ),
    "registra": r"\b(registr\w+|record(s|ed|ing)?)\b",
    "datos": r"\b(datos|dados|data)\b",
    "grafica": r"\b(gr[aá]fic\w+|graphs?|charts?)\b",
    "contrasta": r"\b(contrast\w+|confront\w+|refut\w+)",
    "verifica": (
        r"\b(verific\w+|comprueb\w+|comprobar|comprobaci\w+|comprovar|verif[iy]\w*)"
    ),
    "variables": r"\b(variables?|vari[aá]ve(l|is))\b",
    "prototipo": (
        r"\b(prototip\w+|prot[óo]tip\w+|prototype\w*|montajes?|circuitos?"
        r"|dispositivos?|soluci[oó]n tecnol[oó]gica)\b"
    ),
}


def clave(unidad: dict) -> str:
    return X.id_texto(X.normalizar(unidad["texto"]))


def candidatas(unidades: list[dict], fuera: set[str]) -> dict[str, list[dict]]:
    """Por palabra clave, las unidades que la traen y cuyo texto no está excluido."""
    libres = sorted(
        (u for u in unidades if clave(u) not in fuera), key=lambda u: u["id_unidad"]
    )
    return {
        palabra: [u for u in libres if re.search(patron, u["texto"], re.IGNORECASE)]
        for palabra, patron in PATRONES.items()
    }


def parecidos(uno: str, otro: str) -> bool:
    a, b = X.normalizar(uno).lower(), X.normalizar(otro).lower()
    razon = difflib.SequenceMatcher(None, a, b, autojunk=False).ratio()
    return razon >= SIMILITUD_MAXIMA


def _admisible(u: dict, elegidas: list, por_documento: Counter) -> bool:
    if por_documento[u["documento"]] >= TOPE_POR_DOCUMENTO:
        return False
    return all(
        clave(u) != clave(e) and not parecidos(u["texto"], e["texto"])
        for _, e in elegidas
    )


def seleccionar(
    halladas: dict[str, list[dict]], cuotas: dict[str, int], semilla: int
) -> list[tuple[str, dict]]:
    """(palabra, unidad) de la muestra; falla si una cuota no se puede llenar."""
    azar = random.Random(semilla)  # noqa: S311 (muestreo reproducible, no secretos)
    elegidas: list[tuple[str, dict]] = []
    por_documento: Counter = Counter()
    for palabra in sorted(cuotas, key=lambda p: (len(halladas[p]), p)):
        bolsa = list(halladas[palabra])
        azar.shuffle(bolsa)
        en_esta: Counter = Counter()
        for _ in range(cuotas[palabra]):
            libres = [u for u in bolsa if _admisible(u, elegidas, por_documento)]
            if not libres:
                fallar(f"{palabra}: no alcanzan las candidatas para {cuotas[palabra]}")
            u = min(
                libres,
                key=lambda u: (en_esta[u["documento"]], por_documento[u["documento"]]),
            )
            elegidas.append((palabra, u))
            en_esta[u["documento"]] += 1
            por_documento[u["documento"]] += 1
    return elegidas


def textos_del_piloto_1(unidades: list[dict]) -> set[str]:
    muestra, _ = X.reemplazar(unidades, X.SEMILLA, X.POR_ESTRATO, X.RETIRADAS)
    return {m["id_texto"] for m in muestra}


def visibles_en_el_libro(libro: dict, unidades: list[dict]) -> list[str]:
    """Unidades cuyo código está escrito en el libro (ejemplos y casos límite)."""
    muestra, _ = X.reemplazar(unidades, X.SEMILLA, X.POR_ESTRATO, X.RETIRADAS)
    ejemplos = X.ejemplos_del_libro(libro, unidades, muestra)
    casos = X.casos_limite_del_libro(libro, unidades, muestra)
    return sorted(set(ejemplos) | set(casos))


def elegir(unidades: list[dict], excluidas: list[str]) -> list[tuple[str, dict]]:
    """La selección, dadas las unidades que el libro dejaba fuera al escoger."""
    por_id = {u["id_unidad"]: u for u in unidades}
    desconocidas = set(excluidas) - set(por_id)
    if desconocidas:
        fallar(f"unidades excluidas que no existen: {sorted(desconocidas)}")
    fuera = {clave(por_id[i]) for i in excluidas} | textos_del_piloto_1(unidades)
    return seleccionar(candidatas(unidades, fuera), CUOTAS, SEMILLA)


def cotejar_aprobada(elegidas: list[tuple[str, dict]], aprobada: list[dict]) -> None:
    nueva = {(p, u["id_unidad"], clave(u)) for p, u in elegidas}
    esperada = {(m["palabra"], m["id_unidad"], m["id_texto"]) for m in aprobada}
    if nueva != esperada or len(elegidas) != len(aprobada):
        fallar(
            "la selección no es la aprobada: sobran "
            f"{sorted(i for _, i, _ in nueva - esperada)} y faltan "
            f"{sorted(i for _, i, _ in esperada - nueva)}"
        )


def a_ciegas(elegidas: list[tuple[str, dict]], semilla: int) -> list[dict]:
    """Solo id_texto, idioma y texto, en un orden que no revela la palabra clave."""
    filas = sorted(
        (
            {"id_texto": clave(u), "idioma": u["idioma"], "texto": u["texto"]}
            for _, u in elegidas
        ),
        key=lambda f: f["id_texto"],
    )
    random.Random(semilla).shuffle(filas)  # noqa: S311 (orden reproducible)
    return filas


def leer_unidades() -> tuple[list[dict], list[dict]]:
    """Las 820 unidades y el registro (archivo, sha256, conteo) de cada entrada."""
    unidades: list[dict] = []
    entradas = []
    for sufijo in X.EXTRACCIONES:
        ruta = X.CURRICULO / f"enunciados_09_{sufijo}.jsonl"
        suyas = X.leer_extraccion(ruta, X.TABLAS / f"extraccion_09_{sufijo}.json")
        unidades += suyas
        entradas.append(
            {
                "archivo": relativa(ruta),
                "sha256": sha256_de(ruta),
                "unidades": len(suyas),
            }
        )
    if len(unidades) != X.TOTAL_UNIDADES:
        fallar(f"hay {len(unidades)} unidades; se esperaban {X.TOTAL_UNIDADES}")
    return unidades, entradas


def correr(carpeta_datos: Path, carpeta_resumenes: Path) -> dict:
    datos = carpeta_datos / f"{NOMBRE}.jsonl"
    resumen = carpeta_resumenes / f"{NOMBRE}.json"
    for ruta in (datos, resumen):
        if ruta.exists():
            fallar(f"ya existe {ruta}; no se sobrescribe")
    for ruta in (X.LIBRO, APROBADA):
        if not ruta.is_file():
            fallar(f"falta {ruta}")
    unidades, entradas = leer_unidades()
    libro = yaml.safe_load(X.LIBRO.read_text(encoding="utf-8"))
    excluidas = visibles_en_el_libro(libro, unidades)
    elegidas = elegir(unidades, excluidas)
    cotejar_aprobada(
        elegidas, json.loads(APROBADA.read_text(encoding="utf-8"))["muestra"]
    )
    datos.parent.mkdir(parents=True, exist_ok=True)
    with datos.open("x", encoding="utf-8") as f:
        for fila in a_ciegas(elegidas, SEMILLA):
            f.write(json.dumps(fila, ensure_ascii=False) + "\n")
    salida = {
        "decision": "D61, séptima adenda",
        "fecha": date.today().isoformat(),
        "tipo": "muestra intencional por palabras clave, no aleatoria",
        "entradas": entradas,
        "libro": {
            "archivo": relativa(X.LIBRO),
            "version": libro["version"],
            "sha256": sha256_de(X.LIBRO),
        },
        "aprobada": {"archivo": relativa(APROBADA), "sha256": sha256_de(APROBADA)},
        "regla": {
            "semilla": SEMILLA,
            "tope_por_documento": TOPE_POR_DOCUMENTO,
            "similitud_maxima": SIMILITUD_MAXIMA,
            "cuotas": CUOTAS,
            "patrones": PATRONES,
        },
        "textos_del_piloto_1_excluidos": len(textos_del_piloto_1(unidades)),
        "unidades_excluidas_por_el_libro": excluidas,
        "unidades": len(elegidas),
        "por_documento": dict(
            sorted(Counter(u["documento"] for _, u in elegidas).items())
        ),
        "muestra": [
            {
                "palabra": palabra,
                "id_unidad": u["id_unidad"],
                "documento": u["documento"],
                "idioma": u["idioma"],
                "id_texto": clave(u),
            }
            for palabra, u in elegidas
        ],
        "salida_datos": relativa(datos),
        "salida_datos_sha256": sha256_de(datos),
    }
    resumen.parent.mkdir(parents=True, exist_ok=True)
    with resumen.open("x", encoding="utf-8") as f:
        f.write(json.dumps(salida, ensure_ascii=False, indent=2) + "\n")
    return salida


def main() -> None:
    salida = correr(X.CURRICULO, X.TABLAS)
    print(
        f"{salida['unidades']} textos {salida['por_documento']}\n"
        f"a ciegas: {salida['salida_datos']} ({salida['salida_datos_sha256']})"
    )


if __name__ == "__main__":
    main()
