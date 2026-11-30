"""Extracción de los referentes de ciencias de México (Bloque 9; D56, D60).

Dos documentos con texto digital:
- MX-PSINT-F6 (secundaria, CINE 2), págs. 63-72: una unidad por proceso de desarrollo
  de aprendizaje (PDA) de Biología 1.º, Física 2.º y Química 3.º. Contexto: su
  contenido (columna izquierda) y las finalidades del campo (págs. 55-56).
- MX-MCCEMS-CNEYT-2025 (bachillerato, CINE 3), págs. 14-25: una unidad por propósito
  formativo, ocho por semestre. Contexto: sus contenidos formativos, la meta del
  semestre y la tabla de prácticas y conceptos transversales (pág. 30).

Con pdftotext -bbox se lee cada tabla por columnas; un salto vertical separa párrafos y
filas. Los cortes de sílaba al final de línea se unen, salvo los compuestos aprobados.
El texto no se corrige. Los textos van a data/processed/curriculo/ (fuera de git); a
outputs/tablas/ va solo el resumen.

    PYTHONPATH=src .venv/bin/python -m rs_pipeline.extraccion_mx_09
"""

from __future__ import annotations

import json
import re
from datetime import date
from pathlib import Path
from typing import NamedTuple

from rs_pipeline.extraccion_09 import (
    INVENTARIO,
    documento_del_inventario,
    pdf_verificado,
    procedencia,
    relativa,
    resumen_documento,
    version_pdftotext,
)
from rs_pipeline.ocr_pe_09 import ejecutar, sha256_de
from rs_pipeline.recortes_dba_09 import Palabra, paginas_con_cajas
from rs_pipeline.semantico_texto import fallar

RAIZ_REPO = Path(__file__).resolve().parents[2]
CURRICULO = RAIZ_REPO / "data" / "processed" / "curriculo"
SALIDA_DATOS = CURRICULO / "enunciados_09_mx_v1.jsonl"
SALIDA_RESUMEN = RAIZ_REPO / "outputs" / "tablas" / "extraccion_09_mx_v1.json"
ID_PS, ID_MC = "MX-PSINT-F6", "MX-MCCEMS-CNEYT-2025"
NIVEL_CINE = {ID_PS: [2], ID_MC: [3]}

# Compuestos que el original parte en su guion (aprobado por Luis Fer, D60)
COMPUESTOS = {("volumen-", "volumen")}
LIGADURA = ("científ ico", "científico")  # una vez, en las finalidades del campo
TOLERANCIA_LINEA = 3.0  # pt
RE_CORTE = re.compile(r"\w-$")

# --- Programa sintético (PSINT): medidas del piloto --------------------------
PAGINAS_PS = range(63, 73)
GRADOS_PS = {"Biología": (1, "Primer"), "Física": (2, "Segundo"),
             "Química": (3, "Tercer")}  # fmt: skip
ALTO_CABECERA_PS = 13.3
ALTO_TEXTO_PS = 11.7
Y_PIE_PS = 700.0
X_PDA = 190.0  # el contenido llega a x = 182 y el PDA empieza en x = 193
SALTO_PS = 18.0  # entre líneas hay 12 pt; entre párrafos, 24 o más
# PDA de cada contenido, en orden (piloto aprobado)
ESTRUCTURA_PS = {
    1: (2, 3, 2, 2, 2, 2, 3, 3, 2),
    2: (2, 3, 3, 2, 3, 2, 4, 4, 3, 5),
    3: (3, 2, 3, 2, 3, 2, 4, 3, 4, 4, 4, 3),
}
PAGINAS_FINALIDADES = (55, 56)
FINALIDADES = 6
FIN_FINALIDADES = "En el caso particular"

# --- Bachillerato (MCCEMS) ----------------------------------------------------
PAGINAS_MC = range(14, 26)  # dos por semestre
X_CONTENIDOS = 300.0
ALTO_NUMERO = 17.0  # pt; el número de un propósito mide 15,7 y el texto 19,2
SALTO_FILA = 17.0  # dentro de una fila hay hasta 14,4 pt; entre filas, 20,7 o más
BAJO_CABECERA_MC = 10.0  # pt bajo el borde superior de «Propósitos formativos»
PROPOSITOS_POR_SEMESTRE = 8
ASIGNATURAS = {
    1: ("Primer", "Invitación a la ciencia. Naturaleza de la materia"),
    2: ("Segundo", "El poder de la energía"),
    3: ("Tercer", "Nuestro hogar. El sistema terrestre"),
    4: ("Cuarto", "El poder de la química"),
    5: ("Quinto", "Del átomo al universo. Fuerza y Energía"),
    6: ("Sexto", "¿Qué es la vida? Evolución y diversidad biológica"),
}
VERBOS_META = ("Comprenda", "Construya", "Cuestione")
PAGINA_TABLA_8 = 30
COLUMNAS_PRACTICAS = {
    "Indagación": (0.0, 250.0),
    "Razonamiento científico": (250.0, 420.0),
    "Sistematización": (420.0, 612.0),
}
PRACTICAS_POR_COLUMNA = 6
CONCEPTOS_TRANSVERSALES = 7

# Si algo de esto aparece en una unidad, se coló un encabezado, un pie o un rótulo
RESTOS = (
    "■",
    "Contenido",
    "Procesos de desarrollo",
    "Primer grado",
    "Programa de Estudio",
    "Propósitos formativos",
    "formativos Contenidos",
    "Meta educativa",
    "Fuente:",
    "COSFAC",
    "Matemáticas",
    "Tecnología I",
)


class Linea(NamedTuple):
    pagina: int
    y: float
    texto: str


# --- Utilidades ----------------------------------------------------------------


def alto(p: Palabra) -> float:
    return p.y1 - p.y0


def lineas(palabras: list[Palabra], pagina: int) -> list[Linea]:
    """Líneas de arriba abajo, con sus palabras por x."""
    grupos: list[list[Palabra]] = []
    for p in sorted(palabras, key=lambda p: (p.y0, p.x0)):
        if grupos and p.y0 - grupos[-1][0].y0 <= TOLERANCIA_LINEA:
            grupos[-1].append(p)
        else:
            grupos.append([p])
    return [
        Linea(
            pagina,
            g[0].y0,
            " ".join(p.texto for p in sorted(g, key=lambda p: p.x0)),
        )
        for g in grupos
    ]


def parrafos(filas: list[Linea], salto: float) -> list[list[Linea]]:
    """Líneas seguidas; un salto vertical mayor abre otro párrafo."""
    grupos: list[list[Linea]] = []
    for f in filas:
        if grupos and f.y - grupos[-1][-1].y <= salto:
            grupos[-1].append(f)
        else:
            grupos.append([f])
    return grupos


def unir(textos: list[str], compuestos: list[str] | None = None) -> str:
    """Une líneas; quita el guion de corte salvo en los compuestos aprobados."""
    salida = ""
    pegar = False
    for k, texto in enumerate(textos):
        siguiente = textos[k + 1] if k + 1 < len(textos) else ""
        salida += texto if pegar or not salida else f" {texto}"
        pegar = bool(siguiente) and bool(RE_CORTE.search(salida))
        if not pegar:
            continue
        par = (salida.split()[-1], siguiente.split()[0])
        if par in COMPUESTOS:
            if compuestos is not None:
                compuestos.append(par[0] + par[1])
        else:
            salida = salida[:-1]
    return " ".join(salida.replace("​", "").split())


def texto_de(filas: list[Linea], compuestos: list[str] | None = None) -> str:
    return unir([f.texto for f in filas], compuestos)


# --- PSINT ----------------------------------------------------------------------


def disciplina_de_pagina(palabras: list[Palabra], n: int) -> tuple[str, int, float]:
    """Disciplina, grado y altura bajo la cabecera «Biología. Primer grado»."""
    cabecera = [p for p in palabras if abs(alto(p) - ALTO_CABECERA_PS) < 0.05]
    textos = [x.texto for x in lineas(cabecera, n)]
    for disciplina, (grado, ordinal) in GRADOS_PS.items():
        if f"{disciplina}. {ordinal} grado" in textos:
            return disciplina, grado, max(p.y1 for p in cabecera)
    fallar(f"{ID_PS} p{n}: no se reconoce la cabecera de la tabla: {textos}")


def tabla_ps(palabras: list[Palabra], n: int) -> tuple[str, int, list, list]:
    """Las líneas de las dos columnas de la tabla de una página."""
    disciplina, grado, y_cabecera = disciplina_de_pagina(palabras, n)
    cuerpo = [p for p in palabras if y_cabecera < p.y0 < Y_PIE_PS]
    otras = [p.texto for p in cuerpo if abs(alto(p) - ALTO_TEXTO_PS) >= 0.3]
    cruzan = [p.texto for p in cuerpo if p.x0 < X_PDA < p.x1]
    if otras or cruzan:
        fallar(
            f"{ID_PS} p{n}: palabras de otro tamaño {otras} o entre columnas {cruzan}"
        )
    izquierda = lineas([p for p in cuerpo if p.x0 < X_PDA], n)
    derecha = lineas([p for p in cuerpo if p.x0 >= X_PDA], n)
    return disciplina, grado, izquierda, derecha


def leer_ps(paginas: dict[int, list[Palabra]]) -> list[dict]:
    """Los PDA con su contenido, que puede venir de la página anterior."""
    unidades: list[dict] = []
    contenido: dict | None = None
    for n in PAGINAS_PS:
        disciplina, grado, izquierda, derecha = tabla_ps(paginas[n], n)
        contenidos = [
            {"y": g[0].y, "texto": texto_de(g)} for g in parrafos(izquierda, SALTO_PS)
        ]
        for grupo in parrafos(derecha, SALTO_PS):
            while contenidos and contenidos[0]["y"] <= grupo[0].y + TOLERANCIA_LINEA:
                contenido = contenidos.pop(0) | {"grado": grado, "pda": 0}
            if contenido is None or contenido["grado"] != grado:
                fallar(f"{ID_PS} p{n}: un PDA no tiene contenido de su grado")
            contenido["pda"] += 1
            unidades.append(
                {
                    "documento": ID_PS,
                    "grado": grado,
                    "disciplina": disciplina,
                    "texto": texto_de(grupo),
                    "contenido": contenido,
                    "paginas": [n],
                }
            )
        if contenidos:
            fallar(f"{ID_PS} p{n}: hay un contenido sin ningún PDA a su altura")
    return unidades


def controlar_ps(unidades: list[dict]) -> None:
    """Contenidos completos y los PDA de cada uno como en el piloto."""
    vistos: dict[int, list[dict]] = {}
    for u in unidades:
        lista = vistos.setdefault(u["grado"], [])
        if not lista or lista[-1] is not u["contenido"]:
            lista.append(u["contenido"])
    leida = {g: tuple(c["pda"] for c in lista) for g, lista in vistos.items()}
    if leida != ESTRUCTURA_PS:
        fallar(
            f"{ID_PS}: PDA por contenido distintos de los del piloto. Leído: {leida}. "
            f"Esperado: {ESTRUCTURA_PS}"
        )
    cortados = [
        c["texto"][-40:]
        for lista in vistos.values()
        for c in lista
        if not c["texto"].endswith(".")
    ]
    if cortados:
        fallar(f"{ID_PS}: contenidos sin punto final: {cortados}")


def finalidades_del_campo(paginas: dict[int, list[Palabra]]) -> list[str]:
    """Las viñetas «■» de «Finalidades del Campo», que siguen en la pág. 56."""
    primera, segunda = PAGINAS_FINALIDADES
    filas = [
        f
        for n in PAGINAS_FINALIDADES
        for f in lineas(
            [p for p in paginas[n] if p.y0 < Y_PIE_PS and 12.9 < alto(p) < 13.15], n
        )
    ]
    inicio = next((i for i, f in enumerate(filas) if f.texto.startswith("■")), None)
    fin = next(
        (i for i, f in enumerate(filas) if f.texto.startswith(FIN_FINALIDADES)), None
    )
    if inicio is None or fin is None or filas[fin].pagina != segunda:
        fallar(f"{ID_PS} págs. {primera}-{segunda}: no se hallan las finalidades")
    grupos: list[list[str]] = []
    for f in filas[inicio:fin]:
        if f.texto.startswith("■"):
            grupos.append([f.texto.removeprefix("■").strip()])
        else:
            grupos[-1].append(f.texto)
    textos = [unir(g) for g in grupos]
    if sum(t.count(LIGADURA[0]) for t in textos) != 1:
        fallar(f"{ID_PS}: se esperaba una vez la ligadura «{LIGADURA[0]}»")
    textos = [t.replace(*LIGADURA) for t in textos]
    if len(textos) != FINALIDADES or not all(t.endswith(".") for t in textos):
        fallar(f"{ID_PS}: se leyeron {len(textos)} finalidades o alguna sin punto")
    return textos


# --- MCCEMS ---------------------------------------------------------------------


def cuerpo_mc(palabras: list[Palabra], n: int) -> tuple[float, list[Palabra]]:
    """La altura de «Propósitos formativos» y las palabras de la tabla debajo."""
    cabeceras = [p for p in palabras if p.texto == "Propósitos" and p.x0 < 130]
    if len(cabeceras) != 1:
        fallar(f"{ID_MC} p{n}: no hay una cabecera «Propósitos formativos»")
    cabecera = cabeceras[0]
    fin = min([p.y0 for p in palabras if p.texto == "Fuente:"] or [735.0])
    # la primera línea de contenidos queda a unos 21 pt bajo el rótulo y puede
    # solaparse con su caja: se corta por el borde superior del rótulo
    desde = cabecera.y0 + BAJO_CABECERA_MC
    sueltas = [p.texto for p in palabras if cabecera.y0 + 3 < p.y0 <= desde]
    if sueltas:
        fallar(f"{ID_MC} p{n}: palabras pegadas al rótulo de la tabla: {sueltas}")
    return cabecera.y0, [p for p in palabras if desde < p.y0 < fin - 2]


def meta_de_semestre(palabras: list[Palabra], semestre: int, n: int) -> str:
    """Comprueba el encabezado del semestre y devuelve su meta educativa."""
    y_cabecera, _ = cuerpo_mc(palabras, n)
    arriba = [p for p in palabras if p.y0 < y_cabecera]
    caja = texto_de(lineas([p for p in arriba if p.x0 < X_CONTENIDOS], n))
    ordinal, titulo = ASIGNATURAS[semestre]
    for esperado in (f"{ordinal} semestre", titulo):
        if esperado.casefold() not in caja.casefold():
            fallar(f"{ID_MC} p{n}: el encabezado no dice «{esperado}»")
    rotulo = [p for p in arriba if p.texto == "Meta" and p.x0 >= X_CONTENIDOS]
    if len(rotulo) != 1:
        fallar(f"{ID_MC} p{n}: no hay un rótulo «Meta educativa»")
    derecha = [
        p for p in arriba if p.x0 >= 360 and rotulo[0].y0 - 3 <= p.y0 < y_cabecera - 10
    ]
    meta = texto_de(lineas(derecha, n)).removeprefix("Meta educativa").strip()
    if not meta.startswith(VERBOS_META) or not meta.endswith("."):
        fallar(f"{ID_MC} p{n}: meta del semestre mal leída: {meta[:60]!r}")
    return meta


def propositos_de_pagina(
    izquierda: list[Palabra], n: int, semestre: int, abierto: dict | None
) -> tuple[list[dict], bool]:
    """Los propósitos que empiezan en la página; dice si antes sigue uno abierto."""
    numeros = {
        round(p.y0, 1): p
        for p in izquierda
        if re.fullmatch(r"\d", p.texto) and p.x0 < 130 and alto(p) < ALTO_NUMERO
    }
    nuevos: list[dict] = []
    continua = False
    for f in lineas(izquierda, n):
        numero = [p for y, p in numeros.items() if abs(y - f.y) <= TOLERANCIA_LINEA]
        if numero:
            nuevos.append(
                {
                    "semestre": semestre,
                    "numero": int(numero[0].texto),
                    "lineas": [f._replace(texto=f.texto.partition(" ")[2])],
                    "contenidos": [],
                }
            )
        elif nuevos:
            nuevos[-1]["lineas"].append(f)
        elif abierto is not None and abierto["semestre"] == semestre:
            abierto["lineas"].append(f)
            continua = True
        else:
            fallar(f"{ID_MC} p{n}: texto antes del primer propósito del semestre")
    return nuevos, continua


def repartir_contenidos(derecha: list[Palabra], filas: list[dict], n: int) -> None:
    """Cada grupo de la columna derecha es la fila de un propósito, en orden."""
    grupos = parrafos(lineas(derecha, n), SALTO_FILA)
    if len(grupos) != len(filas):
        fallar(
            f"{ID_MC} p{n}: {len(grupos)} grupos de contenidos para "
            f"{len(filas)} propósitos"
        )
    for grupo, u in zip(grupos, filas, strict=True):
        suyas = [f.y for f in u["lineas"] if f.pagina == n]
        if grupo[0].y > max(suyas) + 20 or grupo[-1].y < min(suyas) - 5:
            fallar(
                f"{ID_MC} p{n}: los contenidos no quedan a la altura del propósito "
                f"{u['semestre']}-{u['numero']}"
            )
        u["contenidos"] += grupo


def leer_mc(paginas: dict[int, list[Palabra]]) -> tuple[list[dict], dict, list]:
    """Propósitos con contenidos, meta de cada semestre y compuestos conservados."""
    unidades: list[dict] = []
    metas: dict[int, str] = {}
    for n in PAGINAS_MC:
        semestre = (n - PAGINAS_MC[0]) // 2 + 1
        if (n - PAGINAS_MC[0]) % 2 == 0:
            metas[semestre] = meta_de_semestre(paginas[n], semestre, n)
        _, cuerpo = cuerpo_mc(paginas[n], n)
        izquierda = [p for p in cuerpo if p.x0 < X_CONTENIDOS]
        abierto = unidades[-1] if unidades else None
        nuevos, continua = propositos_de_pagina(izquierda, n, semestre, abierto)
        filas = ([abierto] if continua else []) + nuevos
        repartir_contenidos([p for p in cuerpo if p.x0 >= X_CONTENIDOS], filas, n)
        unidades += nuevos
    compuestos: list[str] = []
    for u in unidades:
        filas = u.pop("lineas")
        u["documento"] = ID_MC
        u["paginas"] = sorted({f.pagina for f in filas})
        u["texto"] = texto_de(filas)
        u["contenidos"] = texto_de(u["contenidos"], compuestos)
    if sorted(compuestos) != sorted(a + b for a, b in COMPUESTOS):
        fallar(f"{ID_MC}: compuestos conservados {compuestos}, esperados {COMPUESTOS}")
    return unidades, metas, compuestos


def controlar_mc(unidades: list[dict]) -> None:
    numeros: dict[int, list[int]] = {}
    for u in unidades:
        numeros.setdefault(u["semestre"], []).append(u["numero"])
    esperado = list(range(1, PROPOSITOS_POR_SEMESTRE + 1))
    if numeros != {s: esperado for s in ASIGNATURAS}:
        fallar(
            f"{ID_MC}: propósitos por semestre distintos de los esperados: {numeros}"
        )


def practicas(palabras: list[Palabra]) -> dict[str, list[str]]:
    """Las tres columnas de prácticas de ciencia e ingeniería de la tabla 8."""
    titulo = [p for p in palabras if p.texto == "Razonamiento"]
    fuente = [p for p in palabras if p.texto == "Fuente:"]
    if len(titulo) != 1 or len(fuente) != 1:
        fallar(f"{ID_MC} p{PAGINA_TABLA_8}: no se reconoce la tabla 8")
    cuerpo = [p for p in palabras if titulo[0].y1 + 20 < p.y0 < fuente[0].y0 - 3]
    salida = {}
    for nombre, (a, b) in COLUMNAS_PRACTICAS.items():
        columna = [p for p in cuerpo if a <= (p.x0 + p.x1) / 2 < b]
        grupos = parrafos(lineas(columna, PAGINA_TABLA_8), SALTO_FILA)
        salida[nombre] = [texto_de(g) for g in grupos]
        if len(salida[nombre]) != PRACTICAS_POR_COLUMNA:
            fallar(
                f"{ID_MC}: {len(salida[nombre])} prácticas en «{nombre}», "
                f"esperadas {PRACTICAS_POR_COLUMNA}"
            )
    return salida


def conceptos_transversales(palabras: list[Palabra]) -> list[str]:
    """La fila «Conceptos transversales» de la tabla 8, numerada del 1 al 7."""
    inicio = [p for p in palabras if p.texto == "Patrones,"]
    fin = [p for p in palabras if p.texto == "Prácticas" and alto(p) > 22]
    if len(inicio) != 1 or len(fin) != 1:
        fallar(f"{ID_MC}: no se reconocen los conceptos transversales")
    zona = [
        p for p in palabras if inicio[0].y0 - 2 <= p.y0 < fin[0].y0 - 3 and p.x0 >= 240
    ]
    # los números «1)» van un poco más bajos que su texto: misma línea con 5 pt
    filas: list[list[Palabra]] = []
    for p in sorted(zona, key=lambda p: p.y0):
        if filas and p.y0 - filas[-1][0].y0 <= 5:
            filas[-1].append(p)
        else:
            filas.append([p])
    texto = unir(
        [" ".join(p.texto for p in sorted(f, key=lambda p: p.x0)) for f in filas]
    )
    partes = re.split(r"(\d)\) ", texto)
    numeros = [int(x) for x in partes[1::2]]
    if numeros != list(range(1, CONCEPTOS_TRANSVERSALES + 1)):
        fallar(f"{ID_MC}: conceptos transversales numerados {numeros}")
    return [x.strip().rstrip(",").removesuffix(" y") for x in partes[2::2]]


# --- Controles y salida -----------------------------------------------------------


def controlar_textos(unidades: list[dict]) -> None:
    for u in unidades:
        donde = f"{u['documento']} p{u['paginas'][0]}"
        t = u["texto"]
        if len(t.split()) < 3 or not t[:1].isupper() or not t.endswith("."):
            fallar(f"{donde}: texto vacío, cortado o sin punto: …{t[-40:]!r}")
        restos = [r for r in RESTOS if r in t]
        if restos or re.search(r"\w- |\s[,.;:]", t):
            fallar(f"{donde}: restos de la tabla o un corte sin unir: {restos}")


def leer_pdf(pdf: Path) -> dict[int, list[Palabra]]:
    salida = ejecutar(["pdftotext", "-bbox", str(pdf), "-"]).stdout
    return {n: p for n, (_, p) in enumerate(paginas_con_cajas(salida), start=1)}


def extraer(documentos: dict[str, dict]) -> tuple[list[dict], list[dict], dict]:
    """Registros de PDA y de propósitos, y el contexto común de cada documento."""
    paginas = {}
    for doc_id, doc in documentos.items():
        if doc["nivel_cine"] != NIVEL_CINE[doc_id]:
            fallar(f"{doc_id}: el inventario dice CINE {doc['nivel_cine']}")
        paginas[doc_id] = leer_pdf(pdf_verificado(doc))
    ps = leer_ps(paginas[ID_PS])
    controlar_ps(ps)
    mc, metas, compuestos = leer_mc(paginas[ID_MC])
    controlar_mc(mc)
    controlar_textos(ps + mc)
    tabla8 = paginas[ID_MC][PAGINA_TABLA_8]
    comun = {
        "finalidades": finalidades_del_campo(paginas[ID_PS]),
        "metas": metas,
        "practicas": practicas(tabla8),
        "conceptos": conceptos_transversales(tabla8),
        "compuestos": compuestos,
    }
    return ps, mc, comun


def _base(doc: dict, id_unidad: str, tipo: str, u: dict) -> dict:
    return {
        "id_unidad": id_unidad,
        **procedencia(doc),
        "tipo_unidad": tipo,
        "texto": u["texto"],
        "texto_es": u["texto"],
        "idioma": "es",
        "pagina": u["paginas"][0],
        "paginas": u["paginas"],
    }


def registros_ps(doc: dict, unidades: list[dict], comun: dict) -> list[dict]:
    veces: dict[int, int] = {}
    salida = []
    for u in unidades:
        veces[u["grado"]] = veces.get(u["grado"], 0) + 1
        id_unidad = f"{doc['id']}:G{u['grado']}.{veces[u['grado']]}"
        salida.append(
            _base(doc, id_unidad, "pda_mx", u)
            | {
                "grado": u["grado"],
                "etapa": "secundaria",
                "disciplina": u["disciplina"],
                "categoria": None,
                "contenido": u["contenido"]["texto"],
                "finalidades_campo": comun["finalidades"],
            }
        )
    return salida


def registros_mc(doc: dict, unidades: list[dict], comun: dict) -> list[dict]:
    return [
        _base(doc, f"{doc['id']}:S{u['semestre']}.{u['numero']}", "proposito_mx", u)
        | {
            "grado": (u["semestre"] + 1) // 2,  # año de bachillerato
            "etapa": "bachillerato",
            "semestre": u["semestre"],
            "disciplina": None,
            "categoria": ASIGNATURAS[u["semestre"]][1],
            "contenidos_formativos": u["contenidos"],
            "meta_semestre": comun["metas"][u["semestre"]],
            "practicas_ciencia_ingenieria": comun["practicas"],
            "conceptos_transversales": comun["conceptos"],
        }
        for u in unidades
    ]


def conteos_ps(registros: list[dict]) -> dict:
    por_grado = {}
    for grado in ESTRUCTURA_PS:
        suyos = [r for r in registros if r["grado"] == grado]
        por_grado[str(grado)] = {
            "disciplina": suyos[0]["disciplina"],
            "contenidos": len({r["contenido"] for r in suyos}),
            "pda": len(suyos),
        }
    return {"unidades": len(registros), "por_grado": por_grado}


def conteos_mc(registros: list[dict], comun: dict) -> dict:
    por_semestre = {
        str(s): {
            "asignatura": ASIGNATURAS[s][1],
            "propositos": sum(r["semestre"] == s for r in registros),
        }
        for s in ASIGNATURAS
    }
    return {
        "unidades": len(registros),
        "por_semestre": por_semestre,
        "compuestos_conservados": comun["compuestos"],
        "practicas_de_contexto": {k: len(v) for k, v in comun["practicas"].items()},
        "conceptos_transversales_de_contexto": len(comun["conceptos"]),
    }


def correr(salida_datos: Path, salida_resumen: Path) -> dict:
    for ruta in (salida_datos, salida_resumen):
        if ruta.exists():
            fallar(f"ya existe {ruta}; no se sobrescribe una extracción anterior")
    documentos = {i: documento_del_inventario(i) for i in (ID_PS, ID_MC)}
    ps, mc, comun = extraer(documentos)
    de_ps = registros_ps(documentos[ID_PS], ps, comun)
    de_mc = registros_mc(documentos[ID_MC], mc, comun)
    registros = de_ps + de_mc
    version = version_pdftotext()  # antes de escribir: si falla, no queda nada a medias
    salida_datos.parent.mkdir(parents=True, exist_ok=True)
    with salida_datos.open("w", encoding="utf-8") as f:
        for r in registros:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    resumen = {
        "decision": "D60",
        "fecha": date.today().isoformat(),
        "pdftotext": version,
        "inventario": {
            "archivo": relativa(INVENTARIO),
            "sha256": sha256_de(INVENTARIO),
        },
        "documentos": {
            ID_PS: resumen_documento(
                documentos[ID_PS],
                (PAGINAS_FINALIDADES[0], PAGINAS_PS[-1]),
                conteos_ps(de_ps)
                | {"finalidades_de_contexto": len(comun["finalidades"])},
            ),
            ID_MC: resumen_documento(
                documentos[ID_MC],
                (PAGINAS_MC[0], PAGINA_TABLA_8),
                conteos_mc(de_mc, comun),
            ),
        },
        "unidades": len(registros),
        "salida_datos": relativa(salida_datos),
        "salida_datos_sha256": sha256_de(salida_datos),
    }
    salida_resumen.parent.mkdir(parents=True, exist_ok=True)
    salida_resumen.write_text(
        json.dumps(resumen, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return resumen


def main() -> None:
    r = correr(SALIDA_DATOS, SALIDA_RESUMEN)
    print(json.dumps(r["documentos"], ensure_ascii=False, indent=2))
    print(f"unidades: {r['unidades']}")


if __name__ == "__main__":
    main()
