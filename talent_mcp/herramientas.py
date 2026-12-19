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


def _relevante(titulo: str, consulta: str) -> bool:
    """El título del trabajo tiene que compartir al menos dos palabras con la búsqueda."""
    claves = set(palabras(consulta))
    if len(claves) < 2:
        return True
    return len(claves & set(palabras(titulo))) >= 2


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

    apariciones = [a for a in apariciones if _relevante(a.get("trabajo", ""), consulta)]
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


def buscar_perfiles(consulta: str, limite: int = 10) -> dict:
    """Perfiles públicos de LinkedIn indexados por el buscador para una consulta."""
    errores = []
    try:
        gente = fuentes.perfiles(consulta, limite)
    except FuenteError as e:
        gente = []
        errores.append({"fuente": e.fuente, "motivo": e.motivo})
    return {
        "consulta": consulta,
        "total": len(gente),
        "personas": gente,
        "errores": errores,
        "nota": "Solo perfiles públicos indexados: no se entra a LinkedIn ni se usa una sesión. "
        "Si el buscador bloquea al servidor, la lista viene vacía y el motivo está en 'errores'.",
    }


def _persona_desde_perfil(p: dict, perfil_buscado: str) -> dict:
    titulo = p.get("titulo") or p.get("cargo") or ""
    por_que = (
        f"Su perfil público dice «{titulo}»." if titulo else "Aparece en la búsqueda de perfiles."
    )
    return {
        "nombre": p.get("nombre", ""),
        "cargo": p.get("cargo", ""),
        "organizacion": p.get("organizacion", ""),
        "pais": "",
        "por_que": f"{por_que} Salió buscando: {perfil_buscado}.",
        "perfil": p.get("url", ""),
        "nivel_evidencia": nivel_evidencia(1, bool(p.get("organizacion"))),
        "fuentes": [{"tipo": "Perfil público (buscador)", "url": p.get("url", "")}],
    }


def buscar_personas(
    perfil: str, limite: int = 10, perfiles: list[str] | None = None, terminos: str = ""
) -> dict:
    """La herramienta principal: devuelve una lista corta de personas para un perfil.

    Junta tres vías: perfiles públicos indexados por el buscador, autores de papers
    sobre el tema y emisores de filings de la SEC. Devuelve nombres, no un dataset.
    """
    errores: list[dict] = []
    personas: list[dict] = []

    if perfiles:
        # Lista de URLs ya encontradas (por el buscador o a mano): se usan tal cual.
        for url in perfiles[:limite]:
            personas.append(
                {
                    "nombre": "",
                    "cargo": "",
                    "organizacion": "",
                    "pais": "",
                    "por_que": f"Perfil aportado para la búsqueda: {perfil}.",
                    "perfil": url,
                    "nivel_evidencia": "baja",
                    "fuentes": [{"tipo": "Perfil aportado", "url": url}],
                }
            )
    else:
        try:
            gente = fuentes.perfiles(perfil, limite)
        except FuenteError as e:
            gente = []
            errores.append({"fuente": e.fuente, "motivo": e.motivo})
        for p in gente:
            if p.get("nombre"):
                personas.append(_persona_desde_perfil(p, perfil))

    consulta_fuentes = terminos or perfil
    autores = buscar_autores(consulta_fuentes, limite=limite)
    errores += autores["errores"]
    vistos = {normalizar(p["nombre"]) for p in personas if p["nombre"]}
    for a in autores["personas"]:
        if normalizar(a["nombre"]) in vistos:
            for p in personas:
                if normalizar(p["nombre"]) == normalizar(a["nombre"]):
                    p["fuentes"] += a["fuentes"]
                    p["organizacion"] = p["organizacion"] or a["organizacion"]
                    p["pais"] = p["pais"] or a["pais"]
                    p["nivel_evidencia"] = nivel_evidencia(
                        len({f["tipo"] for f in p["fuentes"]}), bool(p["organizacion"])
                    )
            continue
        vistos.add(normalizar(a["nombre"]))
        trabajo = a["trabajos"][0]["titulo"] if a["trabajos"] else ""
        personas.append(
            {
                "nombre": a["nombre"],
                "cargo": "",
                "organizacion": a["organizacion"],
                "pais": a["pais"],
                "por_que": f"Publica sobre el tema: «{trabajo}»." if trabajo else "Publica sobre el tema.",
                "perfil": "",
                "nivel_evidencia": a["nivel_evidencia"],
                "fuentes": a["fuentes"],
            }
        )

    deals = buscar_deals(consulta_fuentes, None, limite=limite)
    errores += deals["errores"]

    orden = {"alta": 0, "media": 1, "baja": 2, "sin-verificar": 3}
    personas.sort(key=lambda x: (orden[x["nivel_evidencia"]], 0 if x["perfil"] else 1))
    personas = personas[: max(1, limite)]

    return {
        "perfil": perfil,
        "total": len(personas),
        "personas": personas,
        "emisores": deals["emisores"][:10],
        "comites": buscar_comites(perfil, 3)["fuentes"],
        "errores": errores,
        "resumen": (
            f"{len(personas)} personas. "
            f"{sum(1 for p in personas if p['perfil'])} con perfil público. "
            f"{len(deals['emisores'])} organizaciones en filings."
        ),
        "como_leerlo": "Cada nombre trae por qué encaja, su perfil público cuando existe y las fuentes. "
        "Sin perfil significa que se encontró por otra vía (paper o filing), no que no tenga LinkedIn. "
        "Lo que no se pudo consultar está en 'errores' y no se rellenó.",
    }
