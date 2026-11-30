"""Extracción de las habilidades de ciencias de la BNCC de Brasil (Bloque 9; D56, D60).

Un solo PDF con texto digital sirve a dos documentos del inventario:
- BR-BNCC-EF-2018 (anos finais, CINE 2), págs. 346-353: dos páginas enfrentadas por
  año; a la izquierda la unidad temática y los objetos de conocimiento, a la derecha
  las habilidades, alineadas por fila. Contexto además: las 8 competencias de área.
- BR-BNCC-EM-2018 (Ensino Médio, CINE 3), págs. 556-562: las habilidades de cada
  competencia específica. Contexto: el enunciado de la competencia.

Cada habilidade con código es una unidad. El texto queda en portugués, sin el código;
texto_es se deja vacío (la traducción va aparte). Los textos van a
data/processed/curriculo/ (fuera de git); a outputs/tablas/ va solo el resumen.

    PYTHONPATH=src .venv/bin/python -m rs_pipeline.extraccion_br_09
"""

from __future__ import annotations

import json
import re
from collections import Counter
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
SALIDA_DATOS = CURRICULO / "enunciados_09_br_v1.jsonl"
SALIDA_RESUMEN = RAIZ_REPO / "outputs" / "tablas" / "extraccion_09_br_v1.json"
ID_EF, ID_EM = "BR-BNCC-EF-2018", "BR-BNCC-EM-2018"
NIVEL_CINE = {ID_EF: [2], ID_EM: [3]}

# Medidas del piloto (pt)
Y_PIE = 790.0  # debajo solo está el número impreso (y = 802)
BAJO_CABECERA = 15.0  # bajo el borde superior del rótulo; el cuerpo empieza a 30
SALTO_OBJETOS = 15.0  # dentro de un objeto hay 12 pt; entre dos, 18 o más
SALTO_ENUNCIADO = 20.0  # el enunciado de una competencia va a 15 pt; luego 29
TOLERANCIA_LINEA = 3.0
TOLERANCIA_FILA = 3.0  # unidad temática y su primera habilidade, a la misma altura
DESFASE_IMPRESO = 2  # página impresa = página del PDF - 2

# Ensino Fundamental: (página izquierda, año); la derecha es la siguiente
PAGINAS_EF = {6: 346, 7: 348, 8: 350, 9: 352}
UNIDADES_TEMATICAS = ("Matéria e energia", "Vida e evolução", "Terra e Universo")
# habilidades por año y unidad temática (piloto aprobado)
ESPERADO_EF = {6: (4, 6, 4), 7: (6, 5, 5), 8: (6, 5, 5), 9: (7, 6, 4)}
PAGINA_COMPETENCIAS_EF = 326
COMPETENCIAS_EF = 8
TITULO_COMPETENCIAS_EF = "PARA O ENSINO FUNDAMENTAL"

# Ensino Médio
PAGINA_LISTA_EM = 555
PAGINAS_ENUNCIADO_EM = {1: 556, 2: 558, 3: 560}
PAGINAS_EM = {557: 1, 559: 2, 561: 3, 562: 3}
ESPERADO_EM = {1: 7, 2: 9, 3: 10}

# Cortes de sílaba de las competencias, verificados; otro corte detiene la extracción
CORTES_DE_SILABA = {
    ("compreenden-", "do-se"),
    ("científico-tec-", "nológicas"),
    ("aper-", "feiçoem"),
    ("lingua-", "gens"),
    ("conclu-", "sões"),
}
CORTES_BARRA = ("EM13CNT105", "EM13CNT307")  # «e/» al final de línea

RE_CODIGO = re.compile(r"^\((EF0[6-9]CI\d\d|EM13CNT\d{3})\)$")
RE_CODIGO_SUELTO = re.compile(r"EF0[6-9]CI\d\d|EM13CNT\d{3}")
# Si algo de esto aparece en una unidad, se coló un encabezado, un pie o un rótulo
RESTOS = (
    "HABILIDADES",
    "COMPETÊNCIA",
    "BASE NACIONAL",
    "COMUM CURRICULAR",
    "ENSINO MÉDIO",
    "ENSINO FUNDAMENTAL",
    "UNIDADES TEMÁTICAS",
)


class Linea(NamedTuple):
    y: float
    texto: str


# --- Utilidades ----------------------------------------------------------------


def lineas(palabras: list[Palabra]) -> list[Linea]:
    """Líneas de arriba abajo, con sus palabras por x."""
    grupos: list[list[Palabra]] = []
    for p in sorted(palabras, key=lambda p: (p.y0, p.x0)):
        if grupos and p.y0 - grupos[-1][0].y0 <= TOLERANCIA_LINEA:
            grupos[-1].append(p)
        else:
            grupos.append([p])
    return [
        Linea(g[0].y0, " ".join(p.texto for p in sorted(g, key=lambda p: p.x0)))
        for g in grupos
    ]


def parrafos(filas: list[Linea], salto: float) -> list[list[Linea]]:
    """Líneas seguidas; un salto vertical mayor abre otro grupo."""
    grupos: list[list[Linea]] = []
    for f in filas:
        if grupos and f.y - grupos[-1][-1].y <= salto:
            grupos[-1].append(f)
        else:
            grupos.append([f])
    return grupos


def numero_impreso(palabras: list[Palabra], n: int) -> None:
    """Bajo el corte inferior solo puede estar el número de la página."""
    abajo = [p.texto for p in palabras if p.y0 >= Y_PIE]
    if abajo not in ([], [str(n - DESFASE_IMPRESO)]):
        fallar(f"p{n}: hay texto bajo el corte inferior: {abajo}")


def bajo_rotulo(palabras: list[Palabra], rotulo: str, n: int) -> tuple[Palabra, list]:
    """El rótulo de una columna y las palabras de la tabla que quedan debajo."""
    hallados = [p for p in palabras if p.texto == rotulo]
    if len(hallados) != 1:
        fallar(f"p{n}: no hay un rótulo «{rotulo}»")
    cab = hallados[0]
    desde = cab.y0 + BAJO_CABECERA
    sueltas = [p.texto for p in palabras if cab.y0 + 3 < p.y0 <= desde]
    if sueltas:
        fallar(f"p{n}: palabras pegadas al rótulo «{rotulo}»: {sueltas}")
    numero_impreso(palabras, n)
    return cab, [p for p in palabras if desde < p.y0 < Y_PIE]


def unir_enunciado(textos: list[str], cortes: list[tuple[str, str]]) -> str:
    """Une las líneas de una competencia; solo quita guiones de la lista verificada."""
    salida = ""
    pegar = False
    for k, texto in enumerate(textos):
        salida += texto if pegar or not salida else f" {texto}"
        pegar = salida.endswith("-") and k + 1 < len(textos)
        if pegar:
            par = (salida.split()[-1], textos[k + 1].split()[0].rstrip(",.;"))
            if par not in CORTES_DE_SILABA:
                fallar(f"corte con guion sin verificar en una competencia: {par}")
            cortes.append(par)
            salida = salida[:-1]
    return salida


# --- Habilidades ----------------------------------------------------------------


def habilidades(palabras: list[Palabra], n: int) -> list[dict]:
    """Cada habilidade empieza con su código entre paréntesis."""
    _, cuerpo = bajo_rotulo(palabras, "HABILIDADES", n)
    unidades: list[dict] = []
    for f in lineas(cuerpo):
        primera = f.texto.split()[0]
        codigo = RE_CODIGO.match(primera)
        if codigo:
            resto = f.texto[len(primera) :].strip()
            unidades.append(
                {"codigo": codigo.group(1), "pagina": n, "y": f.y, "lineas": [resto]}
            )
        elif unidades:
            unidades[-1]["lineas"].append(f.texto)
        else:
            fallar(f"p{n}: texto antes del primer código: {f.texto[:60]!r}")
    for u in unidades:
        u["texto"] = unir_habilidade(u.pop("lineas"), u)
    return unidades


def unir_habilidade(textos: list[str], u: dict) -> str:
    """Une líneas; «e/» se pega a la siguiente. No se esperan cortes con guion."""
    salida = ""
    u["barra"] = False
    for k, texto in enumerate(textos):
        pegar = salida.endswith("/")
        u["barra"] = u["barra"] or pegar
        salida += texto if pegar or not salida else f" {texto}"
        if k + 1 < len(textos) and re.search(r"\w-$", texto):
            fallar(f"{u['codigo']}: corte con guion al final de línea: {texto[-30:]!r}")
    return salida


# --- Ensino Fundamental -----------------------------------------------------------


def filas_ef(palabras: list[Palabra], ano: int, n: int) -> list[dict]:
    """Las filas de la página izquierda: unidad temática y sus objetos."""
    titulo = f"CIÊNCIAS – {ano}º ANO"
    if titulo not in [f.texto for f in lineas(palabras)]:
        fallar(f"p{n}: la página no dice «{titulo}»")
    _, cuerpo = bajo_rotulo(palabras, "UNIDADES", n)
    cab_objetos, _ = bajo_rotulo(palabras, "OBJETOS", n)
    corte = cab_objetos.x0 - 3
    cruzan = [p.texto for p in cuerpo if p.x0 < corte < p.x1]
    if cruzan:
        fallar(f"p{n}: palabras entre las dos columnas: {cruzan}")
    temas = lineas([p for p in cuerpo if p.x0 < corte])
    if tuple(t.texto for t in temas) != UNIDADES_TEMATICAS:
        fallar(f"p{n}: unidades temáticas leídas: {[t.texto for t in temas]}")
    objetos = parrafos(lineas([p for p in cuerpo if p.x0 >= corte]), SALTO_OBJETOS)
    filas = [{"unidad_tematica": t.texto, "y": t.y, "objetos": []} for t in temas]
    for grupo in objetos:
        arriba = [f for f in filas if f["y"] <= grupo[0].y + TOLERANCIA_FILA]
        if not arriba:
            fallar(f"p{n}: un objeto queda sobre la primera fila: {grupo[0].texto}")
        texto = " ".join(f.texto for f in grupo)
        if re.search(r"\w-( |$)", texto):
            fallar(f"p{n}: objeto de conocimiento con corte de guion: {texto}")
        arriba[-1]["objetos"].append(texto)
    if not all(f["objetos"] for f in filas):
        fallar(f"p{n}: una fila quedó sin objetos de conocimiento")
    return filas


def asignar_filas(unidades: list[dict], filas: list[dict], n: int) -> None:
    """Cada habilidade va con la fila de su altura; cada fila empieza alineada."""
    for u in unidades:
        arriba = [f for f in filas if f["y"] <= u["y"] + TOLERANCIA_FILA]
        if not arriba:
            fallar(f"p{n}: {u['codigo']} queda sobre la primera fila")
        u["fila"] = arriba[-1]
    for f in filas:
        suyas = [u["y"] for u in unidades if u["fila"] is f]
        if not suyas or abs(min(suyas) - f["y"]) > TOLERANCIA_FILA:
            fallar(
                f"p{n}: la fila «{f['unidad_tematica']}» no empieza a la altura de "
                "su primera habilidade"
            )


def leer_ef(paginas: dict[int, list[Palabra]]) -> list[dict]:
    salida = []
    for ano, izquierda in PAGINAS_EF.items():
        derecha = izquierda + 1
        filas = filas_ef(paginas[izquierda], ano, izquierda)
        unidades = habilidades(paginas[derecha], derecha)
        asignar_filas(unidades, filas, derecha)
        for u in unidades:
            fila = u.pop("fila")
            u |= {
                "grado": ano,
                "unidad_tematica": fila["unidad_tematica"],
                "objetos": fila["objetos"],
            }
        salida += unidades
    return salida


def controlar_ef(unidades: list[dict]) -> None:
    """Códigos del año, consecutivos, y conteos por año y unidad temática."""
    for ano, esperado in ESPERADO_EF.items():
        suyas = [u for u in unidades if u["grado"] == ano]
        codigos = [u["codigo"] for u in suyas]
        corridos = [f"EF0{ano}CI{k:02d}" for k in range(1, sum(esperado) + 1)]
        if codigos != corridos:
            fallar(f"{ID_EF} {ano}.º: códigos no consecutivos o incompletos: {codigos}")
        leida = [u["unidad_tematica"] for u in suyas]
        debida = [
            tema
            for tema, cuantas in zip(UNIDADES_TEMATICAS, esperado, strict=True)
            for _ in range(cuantas)
        ]
        if leida != debida:
            fallar(
                f"{ID_EF} {ano}.º: habilidades por unidad temática "
                f"{dict(Counter(leida))}, esperadas {esperado}"
            )


def competencias_ef(palabras: list[Palabra]) -> tuple[list[str], list]:
    """Las 8 competencias de área, numeradas, bajo su título (pág. 326)."""
    n = PAGINA_COMPETENCIAS_EF
    numero_impreso(palabras, n)
    filas = lineas([p for p in palabras if p.y0 < Y_PIE])
    inicio = [i for i, f in enumerate(filas) if f.texto == TITULO_COMPETENCIAS_EF]
    if len(inicio) != 1:
        fallar(f"{ID_EF} p{n}: no se halla el título de las competencias")
    grupos: list[list[str]] = []
    numeros: list[int] = []
    for f in filas[inicio[0] + 1 :]:
        marca = re.match(r"(\d)\. (.+)", f.texto)
        if marca:
            numeros.append(int(marca.group(1)))
            grupos.append([marca.group(2)])
        elif grupos:
            grupos[-1].append(f.texto)
        else:
            fallar(f"{ID_EF} p{n}: texto antes de la competencia 1: {f.texto!r}")
    if numeros != list(range(1, COMPETENCIAS_EF + 1)):
        fallar(f"{ID_EF} p{n}: competencias numeradas {numeros}")
    cortes: list[tuple[str, str]] = []
    textos = [unir_enunciado(g, cortes) for g in grupos]
    if not all(t.endswith(".") for t in textos):
        fallar(f"{ID_EF} p{n}: una competencia no termina en punto")
    return textos, cortes


# --- Ensino Médio ----------------------------------------------------------------


def enunciado_em(palabras: list[Palabra], numero: int, n: int) -> list[str]:
    """Las líneas del enunciado bajo «COMPETÊNCIA ESPECÍFICA n»."""
    filas = lineas([p for p in palabras if p.y0 < Y_PIE])
    rotulo = f"COMPETÊNCIA ESPECÍFICA {numero}"
    donde = [i for i, f in enumerate(filas) if f.texto == rotulo]
    if len(donde) != 1 or donde[0] + 1 >= len(filas):
        fallar(f"{ID_EM} p{n}: no se halla «{rotulo}»")
    return [f.texto for f in parrafos(filas[donde[0] + 1 :], SALTO_ENUNCIADO)[0]]


def lista_em(palabras: list[Palabra]) -> dict[int, str]:
    """La lista numerada de las tres competencias (pág. 555), para cotejar."""
    n = PAGINA_LISTA_EM
    filas = lineas([p for p in palabras if p.y0 < Y_PIE])
    salida: dict[int, list[str]] = {}
    actual = None
    for f in filas:
        marca = re.match(r"([123])\. (.+)", f.texto)
        if marca:
            actual = int(marca.group(1))
            salida[actual] = [marca.group(2)]
        elif actual is not None:
            salida[actual].append(f.texto)
    if sorted(salida) != sorted(ESPERADO_EM):
        fallar(f"{ID_EM} p{n}: la lista trae las competencias {sorted(salida)}")
    return {k: " ".join(v) for k, v in salida.items()}


def sin_blancos(texto: str) -> str:
    return re.sub(r"[\s-]", "", texto)


def competencias_em(paginas: dict[int, list[Palabra]]) -> tuple[dict[int, str], list]:
    """Enunciados de las competencias, iguales a los de la lista de la pág. 555."""
    lista = lista_em(paginas[PAGINA_LISTA_EM])
    cortes: list[tuple[str, str]] = []
    salida = {}
    for numero, n in PAGINAS_ENUNCIADO_EM.items():
        salida[numero] = unir_enunciado(enunciado_em(paginas[n], numero, n), cortes)
        if sin_blancos(salida[numero]) != sin_blancos(lista[numero]):
            fallar(
                f"{ID_EM} p{n}: la competencia {numero} no coincide con la lista de "
                f"la pág. {PAGINA_LISTA_EM}"
            )
    return salida, cortes


def leer_em(paginas: dict[int, list[Palabra]]) -> list[dict]:
    salida = []
    for n, competencia in PAGINAS_EM.items():
        for u in habilidades(paginas[n], n):
            salida.append(u | {"competencia": competencia})
    return salida


def controlar_em(unidades: list[dict]) -> None:
    """El código dice la competencia de su tabla y corre sin saltos."""
    codigos = [(u["competencia"], u["codigo"]) for u in unidades]
    debidos = [
        (c, f"EM13CNT{c}{k:02d}")
        for c, cuantas in ESPERADO_EM.items()
        for k in range(1, cuantas + 1)
    ]
    if codigos != debidos:
        fallar(
            f"{ID_EM}: códigos no consecutivos, incompletos o en otra competencia: "
            f"{codigos}"
        )


# --- Controles y salida -----------------------------------------------------------


def controlar_textos(unidades: list[dict]) -> None:
    for u in unidades:
        t = u["texto"]
        if len(t.split()) < 5 or not t[:1].isupper() or not t.endswith("."):
            fallar(f"{u['codigo']}: texto vacío, cortado o sin punto: …{t[-40:]!r}")
        restos = [r for r in RESTOS if r in t]
        if restos or RE_CODIGO_SUELTO.search(t):
            fallar(f"{u['codigo']}: restos de la tabla o de otro código: {restos}")
    barra = tuple(u["codigo"] for u in unidades if u["barra"])
    if barra != CORTES_BARRA:
        fallar(f"uniones tras «/»: {barra}, esperadas {CORTES_BARRA}")


def controlar_codigos(texto_del_pdf: str, unidades: list[dict]) -> None:
    """En todo el PDF, cada código de ciencias aparece una vez y es de una unidad."""
    en_pdf = Counter(RE_CODIGO_SUELTO.findall(texto_del_pdf))
    extraidos = Counter(u["codigo"] for u in unidades)
    if max(extraidos.values()) != 1 or en_pdf != extraidos:
        fallar(
            "los códigos del PDF no cuadran con las unidades. "
            f"Solo en el PDF (o repetidos): {dict(en_pdf - extraidos)}; "
            f"solo extraídos: {dict(extraidos - en_pdf)}"
        )


def leer_paginas(pdf: Path, numeros: list[int]) -> dict[int, list[Palabra]]:
    salida = {}
    for n in numeros:
        xml = ejecutar(
            ["pdftotext", "-bbox", "-f", str(n), "-l", str(n), str(pdf), "-"]
        ).stdout
        ((_, palabras),) = paginas_con_cajas(xml)
        salida[n] = palabras
    return salida


def paginas_necesarias() -> list[int]:
    ef = [p for n in PAGINAS_EF.values() for p in (n, n + 1)]
    em = [PAGINA_LISTA_EM, *PAGINAS_ENUNCIADO_EM.values(), *PAGINAS_EM]
    return sorted([PAGINA_COMPETENCIAS_EF, *ef, *em])


def extraer(documentos: dict[str, dict]) -> tuple[list[dict], list[dict], dict]:
    """Habilidades del EF y del EM, y el contexto común."""
    pdfs = set()
    for doc_id, doc in documentos.items():
        if doc["nivel_cine"] != NIVEL_CINE[doc_id]:
            fallar(f"{doc_id}: el inventario dice CINE {doc['nivel_cine']}")
        pdfs.add(pdf_verificado(doc))
    if len(pdfs) != 1:
        fallar(f"los dos documentos de Brasil deben apuntar a un solo PDF: {pdfs}")
    pdf = pdfs.pop()
    paginas = leer_paginas(pdf, paginas_necesarias())
    ef = leer_ef(paginas)
    controlar_ef(ef)
    em = leer_em(paginas)
    controlar_em(em)
    controlar_textos(ef + em)
    controlar_codigos(ejecutar(["pdftotext", str(pdf), "-"]).stdout, ef + em)
    area, cortes_ef = competencias_ef(paginas[PAGINA_COMPETENCIAS_EF])
    del_em, cortes_em = competencias_em(paginas)
    cortes = cortes_ef + cortes_em
    if Counter(cortes) != Counter(CORTES_DE_SILABA):
        fallar(f"cortes de sílaba en las competencias: {cortes}")
    return ef, em, {"area_ef": area, "em": del_em}


def _base(doc: dict, u: dict) -> dict:
    return {
        "id_unidad": f"{doc['id']}:{u['codigo']}",
        **procedencia(doc),
        "tipo_unidad": "habilidade_br",
        "codigo": u["codigo"],
        "texto": u["texto"],
        "texto_es": None,  # la traducción se agrega aparte (D60)
        "idioma": "pt",
        "pagina": u["pagina"],
        "paginas": [u["pagina"]],
    }


def registros_ef(doc: dict, unidades: list[dict], comun: dict) -> list[dict]:
    return [
        _base(doc, u)
        | {
            "grado": u["grado"],
            "etapa": "ensino_fundamental_anos_finais",
            "unidad_tematica": u["unidad_tematica"],
            "objetos_conocimiento": u["objetos"],
            "competencias_area": comun["area_ef"],
        }
        for u in unidades
    ]


def registros_em(doc: dict, unidades: list[dict], comun: dict) -> list[dict]:
    return [
        _base(doc, u)
        | {
            "grado": None,  # el Ensino Médio no separa años
            "rango_grados": "1.º–3.º",
            "etapa": "ensino_medio",
            "competencia": u["competencia"],
            "competencia_texto": comun["em"][u["competencia"]],
        }
        for u in unidades
    ]


def conteos_ef(registros: list[dict]) -> dict:
    por_ano = {}
    for ano in ESPERADO_EF:
        suyos = [r for r in registros if r["grado"] == ano]
        por_ano[str(ano)] = {
            "habilidades": len(suyos),
            "por_unidad_tematica": dict(Counter(r["unidad_tematica"] for r in suyos)),
            "codigos": [suyos[0]["codigo"], suyos[-1]["codigo"]],
        }
    return {
        "unidades": len(registros),
        "por_ano": por_ano,
        "por_unidad_tematica": dict(Counter(r["unidad_tematica"] for r in registros)),
        "competencias_de_area_de_contexto": COMPETENCIAS_EF,
    }


def conteos_em(registros: list[dict]) -> dict:
    por_competencia = {}
    for numero in ESPERADO_EM:
        suyos = [r for r in registros if r["competencia"] == numero]
        por_competencia[str(numero)] = {
            "habilidades": len(suyos),
            "codigos": [suyos[0]["codigo"], suyos[-1]["codigo"]],
        }
    return {"unidades": len(registros), "por_competencia": por_competencia}


def correr(salida_datos: Path, salida_resumen: Path) -> dict:
    for ruta in (salida_datos, salida_resumen):
        if ruta.exists():
            fallar(f"ya existe {ruta}; no se sobrescribe una extracción anterior")
    documentos = {i: documento_del_inventario(i) for i in (ID_EF, ID_EM)}
    ef, em, comun = extraer(documentos)
    de_ef = registros_ef(documentos[ID_EF], ef, comun)
    de_em = registros_em(documentos[ID_EM], em, comun)
    registros = de_ef + de_em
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
            ID_EF: resumen_documento(
                documentos[ID_EF],
                (PAGINA_COMPETENCIAS_EF, max(PAGINAS_EF.values()) + 1),
                conteos_ef(de_ef),
            ),
            ID_EM: resumen_documento(
                documentos[ID_EM],
                (PAGINA_LISTA_EM, max(PAGINAS_EM)),
                conteos_em(de_em),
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
