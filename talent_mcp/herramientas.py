"""Las cinco herramientas del MCP.

Todas devuelven diccionarios listos para JSON. Ninguna inventa un nombre: si una
fuente no responde, el error viaja en 'errores' y la persona queda como está.
"""

from __future__ import annotations

import json
import pathlib
import re
import unicodedata
from datetime import date, datetime, timezone

from . import fuentes
from .fuentes import FuenteError

CATALOGO = pathlib.Path(__file__).with_name("catalogo.json")

VACIAS = {
    "de", "del", "la", "las", "el", "los", "y", "o", "en", "para", "por", "con",
    "que", "un", "una", "al", "se", "su", "sus", "como", "más", "mas", "sobre",
    "the", "of", "and", "for", "with", "who", "that",
}


def normalizar(texto: str) -> str:
    texto = unicodedata.normalize("NFKD", texto or "").encode("ascii", "ignore").decode()
    return re.sub(r"\s+", " ", re.sub(r"[^a-zA-Z0-9 ]+", " ", texto)).strip().lower()


def palabras(texto: str) -> list[str]:
    return [p for p in normalizar(texto).split() if len(p) > 2 and p not in VACIAS]


def nivel_evidencia(fuentes_distintas: int, tiene_organizacion: bool) -> str:
    """Alta: dos fuentes independientes y organización. Media: una con organización."""
    if fuentes_distintas >= 2 and tiene_organizacion:
        return "alta"
    if fuentes_distintas >= 1 and tiene_organizacion:
        return "media"
    if fuentes_distintas >= 1:
        return "baja"
    return "sin-verificar"


def _agrupar(apariciones: list[dict]) -> list[dict]:
    personas: dict[str, dict] = {}
    for a in apariciones:
        clave = normalizar(a.get("nombre", ""))
        if not clave:
            continue
        p = personas.setdefault(
            clave,
            {
                "nombre": a["nombre"],
                "organizaciones": set(),
                "orcid": "",
                "pais": "",
                "fuentes": {},
                "trabajos": [],
            },
        )
        if len(a["nombre"]) > len(p["nombre"]):
            p["nombre"] = a["nombre"]
        if a.get("organizacion"):
            p["organizaciones"].add(a["organizacion"])
        if a.get("orcid") and not p["orcid"]:
            p["orcid"] = a["orcid"]
        if a.get("pais") and not p["pais"]:
            p["pais"] = a["pais"]
        if a.get("url"):
            p["fuentes"].setdefault(a.get("fuente", "fuente"), a["url"])
        if a.get("trabajo") and len(p["trabajos"]) < 3:
            p["trabajos"].append(
                {"titulo": a["trabajo"], "anio": a.get("anio"), "url": a.get("url", "")}
            )

    salida = []
    for p in personas.values():
        organizacion = "; ".join(sorted(p["organizaciones"]))
        salida.append(
            {
                "nombre": p["nombre"],
                "organizacion": organizacion,
                "pais": p["pais"],
                "orcid": p["orcid"],
                "nivel_evidencia": nivel_evidencia(len(p["fuentes"]), bool(organizacion)),
                "fuentes": [{"tipo": k, "url": v} for k, v in p["fuentes"].items()],
                "trabajos": p["trabajos"],
            }
        )
    orden = {"alta": 0, "media": 1, "baja": 2, "sin-verificar": 3}
    salida.sort(key=lambda x: (orden[x["nivel_evidencia"]], -len(x["fuentes"]), -len(x["trabajos"])))
    return salida


# --------------------------------------------------------------------------
# 1. buscar_autores
# --------------------------------------------------------------------------


def buscar_autores(consulta: str, limite: int = 10, desde: int | None = None) -> dict:
    """Quién publica sobre un tema, según literatura abierta."""
    apariciones: list[dict] = []
    errores: list[dict] = []
    consultadas: list[str] = []

    plan = [
        ("Crossref", lambda: fuentes.crossref_autores(consulta, max(limite * 3, 10), desde)),
        ("OpenAlex", lambda: fuentes.openalex_autores(consulta, limite)),
        ("Semantic Scholar", lambda: fuentes.semanticscholar_autores(consulta, limite)),
    ]
    for nombre, llamada in plan:
        consultadas.append(nombre)
        try:
            apariciones += llamada()
        except FuenteError as e:
            errores.append({"fuente": e.fuente, "motivo": e.motivo})

    personas = _agrupar(apariciones)[: max(1, limite)]
    return {
        "consulta": consulta,
        "total": len(personas),
        "personas": personas,
        "fuentes_consultadas": consultadas,
        "errores": errores,
        "nota": "Cada persona trae la URL de la fuente que la respalda. 'sin-verificar' no existe acá: "
        "si una fuente falló, está en 'errores'.",
    }


# --------------------------------------------------------------------------
# 2. buscar_deals
# --------------------------------------------------------------------------


def buscar_deals(
    consulta: str, formularios: list[str] | None = None, limite: int = 10
) -> dict:
    """Quién presenta operaciones de deuda en SEC EDGAR y en qué formulario."""
    errores: list[dict] = []
    try:
        deals = fuentes.edgar_buscar(consulta, formularios, limite)
    except FuenteError as e:
        deals = []
        errores.append({"fuente": e.fuente, "motivo": e.motivo})

    emisores = []
    vistos = set()
    for d in deals:
        for nombre in (d.get("presenta") or "").split(";"):
            nombre = nombre.strip()
            if nombre and nombre not in vistos:
                vistos.add(nombre)
                emisores.append(nombre)

    return {
        "consulta": consulta,
        "formularios": formularios or [],
        "total": len(deals),
        "deals": deals,
        "emisores": emisores,
        "errores": errores,
        "nota": "EDGAR devuelve quién presenta el filing, no quién lo estructuró: el banco aparece "
        "en el documento, no en el índice. Abrir la URL para leerlo.",
    }


# --------------------------------------------------------------------------
# 3. buscar_comites
# --------------------------------------------------------------------------


def _catalogo() -> list[dict]:
    return json.loads(CATALOGO.read_text(encoding="utf-8"))["fuentes"]


def buscar_comites(consulta: str, limite: int = 8) -> dict:
    """Qué padrón o comité público conviene consultar para un tema."""
    terminos = set(palabras(consulta))
    puntuados = []
    for entrada in _catalogo():
        cebo = set(palabras(" ".join([entrada["nombre"], entrada["que_publica"], " ".join(entrada["palabras_clave"])])))
        coincidencias = terminos & cebo
        puntaje = len(coincidencias)
        if puntaje:
            puntuados.append((puntaje, entrada, sorted(coincidencias)))
    puntuados.sort(key=lambda x: (-x[0], x[1]["nombre"]))
    resultados = [
        {**entrada, "coincide_en": coincidencias} for _, entrada, coincidencias in puntuados[:limite]
    ]
    return {
        "consulta": consulta,
        "total": len(resultados),
        "fuentes": resultados,
        "nota": "Es un catálogo de dónde mirar, no un scrapeo: cada entrada dice qué publica y cómo se "
        "consulta. Los padrones con nombre y correo se leen en el sitio de cada comité.",
    }


# --------------------------------------------------------------------------
# 4. verificar_persona
# --------------------------------------------------------------------------


def mismo_nombre(objetivo: str, candidato: str) -> bool:
    """Compara apellido y, si la fuente trae inicial, la inicial del nombre.

    Crossref devuelve "S Tenbohlen" donde el perfil dice "Stefan Tenbohlen": exigir
    el nombre completo perdería a media industria.
    """
    o = normalizar(objetivo).split()
    c = normalizar(candidato).split()
    if len(o) < 2 or not c:
        return False
    if o[-1] != c[-1]:
        return False
    if len(c) >= 2 and c[0][:1] != o[0][:1]:
        return False
    return True


def _confirma_organizacion(registro: dict, claves_org: set[str]) -> bool:
    if not claves_org:
        return False
    texto = normalizar(" ".join(str(v) for v in registro.values() if v))
    return bool(claves_org & set(palabras(texto)))


def verificar_persona(nombre: str, organizacion: str = "") -> dict:
    """Qué fuentes respaldan el cargo y el rol de una persona.

    Con organización, una fuente solo cuenta si la nombra: un paper de otro
    "M. Intrator" no prueba nada sobre el CEO de CoreWeave. Los homónimos van a
    'descartadas' con el motivo, no se borran.
    """
    claves_org = set(palabras(organizacion))
    con_org: list[dict] = []
    identidad: list[dict] = []
    descartadas: list[dict] = []
    errores: list[dict] = []
    consultadas: list[str] = []

    def sumar(fuente: str, fn):
        consultadas.append(fuente)
        try:
            return list(fn())
        except FuenteError as e:
            errores.append({"fuente": e.fuente, "motivo": e.motivo})
            return []

    for fila in sumar("Wikidata", lambda: fuentes.wikidata_buscar(nombre, 5)):
        if not mismo_nombre(nombre, fila.get("nombre", "")):
            descartadas.append({**fila, "nota": "otro nombre"})
            continue
        fila = {**fila, "confirma_organizacion": _confirma_organizacion(fila, claves_org)}
        (con_org if fila["confirma_organizacion"] else identidad).append(fila)

    for fila in sumar("ORCID", lambda: fuentes.orcid_buscar(nombre, 5)):
        if not mismo_nombre(nombre, fila.get("nombre", "")):
            descartadas.append({**fila, "nota": "otro nombre"})
            continue
        fila = {**fila, "confirma_organizacion": _confirma_organizacion(fila, claves_org)}
        (con_org if fila["confirma_organizacion"] else identidad).append(fila)

    for fila in sumar(
        "Crossref",
        lambda: fuentes.crossref_autores(f"{nombre} {organizacion}".strip(), 20, campo="author"),
    ):
        if not mismo_nombre(nombre, fila.get("nombre", "")):
            continue
        if not claves_org:
            identidad.append({**fila, "confirma_organizacion": False})
            continue
        if _confirma_organizacion(fila, claves_org):
            con_org.append({**fila, "confirma_organizacion": True})
        else:
            descartadas.append(
                {**fila, "nota": "coincide el nombre; la organización no aparece en la fuente"}
            )

    consulta_edgar = f'{nombre} "{organizacion}"' if organizacion else nombre
    for fila in sumar("SEC EDGAR", lambda: fuentes.edgar_buscar(consulta_edgar, None, 5)):
        fila = {**fila, "nombre": nombre, "confirma_organizacion": _confirma_organizacion(fila, claves_org)}
        if claves_org and not fila["confirma_organizacion"]:
            descartadas.append({**fila, "nota": "el filing no menciona la organización"})
        else:
            con_org.append(fila)

    fuentes_org = {c["fuente"] for c in con_org}
    fuentes_id = {c["fuente"] for c in identidad} - fuentes_org
    if len(fuentes_org) >= 2:
        nivel = "alta"
    elif fuentes_org:
        nivel = "media"
    elif fuentes_id:
        nivel = "baja"
    else:
        nivel = "sin-verificar"

    return {
        "nombre": nombre,
        "organizacion": organizacion,
        "nivel_evidencia": nivel,
        "coincidencias": con_org + identidad,
        "descartadas": descartadas[:10],
        "fuentes_consultadas": consultadas,
        "errores": errores,
        "nota": (
            "alta: dos fuentes independientes que confirman la organización. media: una. baja: solo "
            "identidad (nombre y ORCID o Wikidata), que puede ser un homónimo. sin-verificar: ninguna."
        ),
    }


# --------------------------------------------------------------------------
# 5. construir_mapa
# --------------------------------------------------------------------------


def construir_mapa(perfil: str, limite: int = 10, verificar: int = 0) -> dict:
    """Combina las cuatro herramientas y devuelve el mapa con evidencia por nombre."""
    autores = buscar_autores(perfil, limite=max(limite * 2, 10))
    deals = buscar_deals(perfil, None, limite=limite)
    comites = buscar_comites(perfil, limite=5)

    personas = autores["personas"][: max(1, limite)]

    if verificar > 0:
        for persona in personas[:verificar]:
            chequeo = verificar_persona(persona["nombre"], persona["organizacion"])
            tipos = {f["tipo"] for f in persona["fuentes"]} | {
                c["fuente"] for c in chequeo["coincidencias"]
            }
            for c in chequeo["coincidencias"]:
                if c.get("url") and c["fuente"] not in {f["tipo"] for f in persona["fuentes"]}:
                    persona["fuentes"].append({"tipo": c["fuente"], "url": c["url"]})
            persona["nivel_evidencia"] = nivel_evidencia(
                len(tipos), bool(persona["organizacion"])
            )
            persona["verificacion"] = {
                "nivel": chequeo["nivel_evidencia"],
                "fuentes": chequeo["fuentes_consultadas"],
            }

    organizaciones = []
    vistos = set()
    for nombre in deals["emisores"] + [p["organizacion"] for p in personas if p["organizacion"]]:
        for parte in nombre.split(";"):
            parte = parte.strip()
            if parte and parte not in vistos:
                vistos.add(parte)
                organizaciones.append(parte)

    errores = autores["errores"] + deals["errores"]
    return {
        "perfil": perfil,
        "generado_en": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "personas": personas,
        "organizaciones": organizaciones[:20],
        "comites": comites["fuentes"],
        "resumen": {
            "personas": len(personas),
            "con_evidencia_alta": sum(1 for p in personas if p["nivel_evidencia"] == "alta"),
            "organizaciones": len(organizaciones),
            "fuentes_consultadas": sorted({e["fuente"] for e in errores} | {"Crossref", "OpenAlex", "Semantic Scholar", "SEC EDGAR", "catálogo"}),
        },
        "errores": errores,
        "como_leerlo": "Cada nombre trae el nivel de evidencia y las URLs que lo respaldan. "
        "Alta: dos fuentes independientes con organización. Media: una. Baja: solo el nombre. "
        "Lo que no se pudo consultar está en 'errores' y no se rellenó.",
    }
