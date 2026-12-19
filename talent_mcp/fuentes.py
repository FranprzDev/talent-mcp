"""Clientes de fuentes abiertas. Sin claves, sin dependencias.

Cada función devuelve datos ya normalizados y, cuando algo falla, levanta
FuenteError con el motivo: el llamador decide si sigue con las demás fuentes.
"""

from __future__ import annotations

import json
import os
import pathlib
import time
import urllib.error
import urllib.parse
import urllib.request

# SEC exige un User-Agent con un correo de contacto; el resto de las fuentes no.
# Configuralo una vez:  export TALENT_MCP_UA='talent-mcp/0.1 (tu@correo.com)'
UA = os.environ.get("TALENT_MCP_UA", "talent-mcp/0.1 (+https://github.com/FranprzDev/talent-mcp)")
UA_TIENE_CORREO = "@" in UA
CACHE_DIR = pathlib.Path(
    os.environ.get("TALENT_MCP_CACHE", pathlib.Path.home() / ".cache" / "talent-mcp")
)
CACHE_SEGUNDOS = int(os.environ.get("TALENT_MCP_CACHE_SEGUNDOS", "86400"))
SIN_CACHE = os.environ.get("TALENT_MCP_SIN_CACHE") == "1"
MIN_INTERVALO = float(os.environ.get("TALENT_MCP_MIN_INTERVALO", "1.0"))

_ultimo_llamado: dict[str, float] = {}


class FuenteError(Exception):
    """La fuente no respondió, o respondió que no puede atender el pedido."""

    def __init__(self, fuente: str, motivo: str, url: str = ""):
        super().__init__(f"{fuente}: {motivo}")
        self.fuente = fuente
        self.motivo = motivo
        self.url = url


def _esperar_turno(host: str) -> None:
    """Una llamada por segundo por host: sin scraping agresivo."""
    ahora = time.monotonic()
    anterior = _ultimo_llamado.get(host, 0.0)
    falta = MIN_INTERVALO - (ahora - anterior)
    if falta > 0:
        time.sleep(falta)
    _ultimo_llamado[host] = time.monotonic()


def _cache_path(url: str) -> pathlib.Path:
    import hashlib

    return CACHE_DIR / (hashlib.sha256(url.encode()).hexdigest()[:32] + ".json")


def get_json(url: str, fuente: str, cabeceras: dict | None = None, timeout: int = 25) -> dict:
    """GET con caché en disco, límite de ritmo y un reintento ante 429/5xx."""
    if not SIN_CACHE:
        ruta = _cache_path(url)
        if ruta.exists() and time.time() - ruta.stat().st_mtime < CACHE_SEGUNDOS:
            try:
                return json.loads(ruta.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                pass

    host = urllib.parse.urlparse(url).netloc
    pedido = urllib.request.Request(
        url,
        headers={
            "User-Agent": UA,
            "Accept": "application/json",
            **(cabeceras or {}),
        },
    )

    ultimo_error = ""
    for intento in range(2):
        _esperar_turno(host)
        try:
            with urllib.request.urlopen(pedido, timeout=timeout) as r:
                datos = json.loads(r.read().decode("utf-8", "replace"))
            if not SIN_CACHE:
                CACHE_DIR.mkdir(parents=True, exist_ok=True)
                _cache_path(url).write_text(json.dumps(datos), encoding="utf-8")
            return datos
        except urllib.error.HTTPError as e:
            cuerpo = e.read().decode("utf-8", "replace")[:300]
            ultimo_error = f"HTTP {e.code}: {cuerpo}"
            if e.code in (429, 500, 502, 503, 504) and intento == 0:
                time.sleep(3)
                continue
            raise FuenteError(fuente, ultimo_error, url) from e
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as e:
            ultimo_error = f"{type(e).__name__}: {e}"
            if intento == 0:
                time.sleep(2)
                continue
            raise FuenteError(fuente, ultimo_error, url) from e
    raise FuenteError(fuente, ultimo_error or "sin respuesta", url)


# --------------------------------------------------------------------------
# Literatura: Crossref, OpenAlex, Semantic Scholar
# --------------------------------------------------------------------------


def crossref_autores(
    consulta: str, limite: int = 10, desde: int | None = None, campo: str = "bibliographic"
) -> list[dict]:
    """Autores de trabajos que responden a la consulta, con su afiliación declarada.

    campo="author" busca por nombre de autor en vez de por tema.
    """
    params = {
        "query.author" if campo == "author" else "query.bibliographic": consulta,
        "rows": str(max(1, min(limite, 40))),
        "select": "DOI,title,author,container-title,issued,type",
    }
    if desde:
        params["filter"] = f"from-pub-date:{int(desde)}-01-01"
    url = "https://api.crossref.org/works?" + urllib.parse.urlencode(params)
    datos = get_json(url, "Crossref")
    salida = []
    for trabajo in datos.get("message", {}).get("items", []):
        titulo = (trabajo.get("title") or [""])[0]
        doi = trabajo.get("DOI", "")
        anio = (trabajo.get("issued", {}).get("date-parts") or [[None]])[0][0]
        revista = (trabajo.get("container-title") or [""])[0]
        for autor in trabajo.get("author") or []:
            nombre = " ".join(x for x in [autor.get("given"), autor.get("family")] if x).strip()
            if not nombre:
                continue
            salida.append(
                {
                    "nombre": nombre,
                    "organizacion": ((autor.get("affiliation") or [{}])[0].get("name") or "").strip(),
                    "orcid": (autor.get("ORCID") or "").replace("https://orcid.org/", ""),
                    "trabajo": titulo,
                    "revista": revista,
                    "anio": anio,
                    "url": f"https://doi.org/{doi}" if doi else "",
                    "fuente": "Crossref",
                }
            )
    return salida


def openalex_autores(consulta: str, limite: int = 10) -> list[dict]:
    """Autores de OpenAlex con su última institución conocida."""
    url = "https://api.openalex.org/authors?" + urllib.parse.urlencode(
        {"search": consulta, "per-page": str(max(1, min(limite, 25)))}
    )
    datos = get_json(url, "OpenAlex")
    aviso = (datos.get("meta") or {}).get("notice", "")
    if not datos.get("results"):
        raise FuenteError("OpenAlex", aviso or "sin resultados para la consulta", url)
    salida = []
    for autor in datos["results"]:
        inst = (autor.get("last_known_institutions") or [{}])[0]
        salida.append(
            {
                "nombre": autor.get("display_name", ""),
                "organizacion": inst.get("display_name", "") or "",
                "pais": inst.get("country_code", "") or "",
                "trabajos": autor.get("works_count", 0),
                "citado_por": autor.get("cited_by_count", 0),
                "orcid": (autor.get("orcid") or "").replace("https://orcid.org/", ""),
                "url": autor.get("id", ""),
                "fuente": "OpenAlex",
            }
        )
    return salida


def semanticscholar_autores(consulta: str, limite: int = 10) -> list[dict]:
    """Autores de los papers que devuelve Semantic Scholar."""
    url = "https://api.semanticscholar.org/graph/v1/paper/search?" + urllib.parse.urlencode(
        {
            "query": consulta,
            "limit": str(max(1, min(limite, 20))),
            "fields": "title,authors,year,venue,externalIds",
        }
    )
    datos = get_json(url, "Semantic Scholar")
    salida = []
    for paper in datos.get("data", []):
        doi = (paper.get("externalIds") or {}).get("DOI", "")
        for autor in paper.get("authors") or []:
            salida.append(
                {
                    "nombre": autor.get("name", ""),
                    "organizacion": "",
                    "trabajo": paper.get("title", ""),
                    "revista": paper.get("venue", ""),
                    "anio": paper.get("year"),
                    "url": f"https://doi.org/{doi}" if doi else f"https://www.semanticscholar.org/paper/{paper.get('paperId', '')}",
                    "fuente": "Semantic Scholar",
                }
            )
    return salida


# --------------------------------------------------------------------------
# SEC EDGAR: quién aparece en los filings
# --------------------------------------------------------------------------


def edgar_buscar(consulta: str, formularios: list[str] | None = None, limite: int = 10) -> list[dict]:
    """Full-text search de EDGAR: devuelve los filings y quién los presenta."""
    if not UA_TIENE_CORREO:
        raise FuenteError(
            "SEC EDGAR",
            "la SEC exige un User-Agent con un correo de contacto. Configurá "
            "TALENT_MCP_UA='talent-mcp/0.1 (tu@correo.com)' y volvé a intentar.",
        )
    params = {"q": f'"{consulta}"' if " " in consulta else consulta}
    if formularios:
        params["forms"] = ",".join(formularios)
    url = "https://efts.sec.gov/LATEST/search-index?" + urllib.parse.urlencode(params)
    datos = get_json(url, "SEC EDGAR", cabeceras={"Accept": "application/json"})
    salida = []
    for hit in (datos.get("hits", {}).get("hits") or [])[: max(1, limite)]:
        fuente = hit.get("_source", {})
        adsh, _, archivo = (hit.get("_id", "") + "::").partition(":")
        cik = (fuente.get("ciks") or ["0"])[0].lstrip("0") or "0"
        nombre_archivo = archivo or ""
        enlace = (
            f"https://www.sec.gov/Archives/edgar/data/{cik}/{adsh.replace('-', '')}/{nombre_archivo}"
            if adsh and nombre_archivo
            else "https://efts.sec.gov/LATEST/search-index?" + urllib.parse.urlencode({"q": consulta})
        )
        salida.append(
            {
                "presenta": "; ".join(fuente.get("display_names") or []),
                "formulario": fuente.get("form", ""),
                "fecha": fuente.get("file_date", ""),
                "estado": ", ".join(fuente.get("biz_locations") or []),
                "url": enlace,
                "fuente": "SEC EDGAR",
            }
        )
    return salida


# --------------------------------------------------------------------------
# Identidad: ORCID y Wikidata
# --------------------------------------------------------------------------


def orcid_buscar(nombre: str, limite: int = 5) -> list[dict]:
    partes = [p for p in nombre.replace(",", " ").split() if p]
    if not partes:
        return []
    consulta = " AND ".join(
        [f"given-names:{partes[0]}"] + ([f"family-name:{partes[-1]}"] if len(partes) > 1 else [])
    )
    url = "https://pub.orcid.org/v3.0/expanded-search/?" + urllib.parse.urlencode(
        {"q": consulta, "rows": str(max(1, limite))}
    )
    datos = get_json(url, "ORCID", cabeceras={"Accept": "application/json"})
    salida = []
    for fila in datos.get("expanded-result") or []:
        nombre_completo = " ".join(
            x for x in [fila.get("given-names"), fila.get("family-names")] if x
        )
        salida.append(
            {
                "nombre": fila.get("credit-name") or nombre_completo,
                "organizacion": ", ".join(fila.get("institution-name") or []),
                "url": f"https://orcid.org/{fila.get('orcid-id')}",
                "fuente": "ORCID",
            }
        )
    return salida


def wikidata_buscar(nombre: str, limite: int = 5) -> list[dict]:
    url = "https://www.wikidata.org/w/api.php?" + urllib.parse.urlencode(
        {
            "action": "wbsearchentities",
            "search": nombre,
            "language": "es",
            "uselang": "es",
            "format": "json",
            "limit": str(max(1, limite)),
            "type": "item",
        }
    )
    datos = get_json(url, "Wikidata")
    salida = []
    for fila in datos.get("search") or []:
        salida.append(
            {
                "nombre": fila.get("label", ""),
                "descripcion": fila.get("description", ""),
                "url": f"https://www.wikidata.org/wiki/{fila.get('id')}",
                "fuente": "Wikidata",
            }
        )
    return salida


# --------------------------------------------------------------------------
# Buscadores: perfiles públicos indexados (site:linkedin.com/in)
# --------------------------------------------------------------------------

MOTOR = os.environ.get("TALENT_MCP_BUSCADOR", "duckduckgo")


def _limpiar_html(t: str) -> str:
    import re

    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", t or "")).strip()


def _resultados_ddg(consulta: str, limite: int) -> list[dict]:
    import re

    url = "https://html.duckduckgo.com/html/?" + urllib.parse.urlencode({"q": consulta})
    datos = get_json(url, "DuckDuckGo") if False else None  # DDG devuelve HTML, no JSON
    host = urllib.parse.urlparse(url).netloc
    _esperar_turno(host)
    pedido = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "text/html"})
    try:
        with urllib.request.urlopen(pedido, timeout=25) as r:
            html = r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        raise FuenteError(
            "DuckDuckGo",
            f"HTTP {e.code}: el buscador bloquea pedidos desde servidores. Corré el MCP desde una "
            "conexión normal o configurá TALENT_MCP_BUSCADOR_CMD con tu proveedor.",
            url,
        ) from e
    salida = []
    for bloque in re.findall(r'<a rel="nofollow" class="result__a" href="([^"]+)"[^>]*>(.*?)</a>', html)[:limite]:
        enlace, titulo = bloque
        salida.append({"titulo": _limpiar_html(titulo), "url": enlace, "snippet": ""})
    if not salida:
        for m in re.finditer(r'class="result__a"[^>]*href="([^"]+)"[^>]*>(.*?)</a>', html):
            salida.append({"titulo": _limpiar_html(m.group(2)), "url": m.group(1), "snippet": ""})
    return salida[:limite]


def _resultados_bing(consulta: str, limite: int) -> list[dict]:
    import re

    url = "https://www.bing.com/search?" + urllib.parse.urlencode({"q": consulta, "count": limite})
    host = urllib.parse.urlparse(url).netloc
    _esperar_turno(host)
    pedido = urllib.request.Request(
        url, headers={"User-Agent": UA, "Accept": "text/html", "Accept-Language": "en-US,en;q=0.9"}
    )
    try:
        with urllib.request.urlopen(pedido, timeout=25) as r:
            html = r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        raise FuenteError("Bing", f"HTTP {e.code}", url) from e
    salida = []
    for bloque in re.findall(r'<li class="b_algo".*?</li>', html, re.S)[:limite]:
        m = re.search(r'<h2>.*?<a[^>]*href="([^"]+)"[^>]*>(.*?)</a>', bloque, re.S)
        if not m:
            continue
        salida.append({"titulo": _limpiar_html(m.group(2)), "url": m.group(1), "snippet": ""})
    return salida


def _resultados_cmd(consulta: str, limite: int) -> list[dict]:
    """Backend propio: TALENT_MCP_BUSCADOR_CMD='mi-comando {q}' que imprime JSON."""
    import subprocess

    plantilla = os.environ.get("TALENT_MCP_BUSCADOR_CMD", "")
    if not plantilla:
        raise FuenteError("buscador propio", "TALENT_MCP_BUSCADOR_CMD no está configurado")
    comando = plantilla.replace("{q}", consulta)
    proceso = subprocess.run(comando, shell=True, capture_output=True, text=True, timeout=60)
    if proceso.returncode != 0:
        raise FuenteError("buscador propio", proceso.stderr.strip()[:200] or "salió con error")
    datos = json.loads(proceso.stdout or "[]")
    return [
        {"titulo": d.get("title", ""), "url": d.get("url", ""), "snippet": d.get("snippet", "")}
        for d in datos[:limite]
    ]


def buscar_web(consulta: str, limite: int = 10, motor: str | None = None) -> list[dict]:
    """Resultados del buscador para una consulta. Nunca inventa: si falla, levanta FuenteError."""
    motor = (motor or MOTOR).lower()
    if motor == "cmd":
        return _resultados_cmd(consulta, limite)
    if motor == "bing":
        return _resultados_bing(consulta, limite)
    return _resultados_ddg(consulta, limite)


def perfiles(consulta: str, limite: int = 10, motor: str | None = None) -> list[dict]:
    """Perfiles públicos de LinkedIn que el buscador tiene indexados.

    Solo lo indexado y público: no se entra a LinkedIn, no se usa sesión, no se scrapea
    detrás del login. Cada resultado trae el título tal cual, que es de donde salen
    nombre, cargo y empresa.
    """
    resultados = buscar_web(f"{consulta} site:linkedin.com/in", limite, motor)
    salida = []
    for r in resultados:
        url = r.get("url", "")
        if "linkedin.com/in/" not in url:
            continue
        titulo = re.sub(r"\s*[-|]\s*LinkedIn\s*$", "", r.get("titulo", ""), flags=re.I)
        partes = [p.strip() for p in re.split(r"\s+[-–]\s+", titulo) if p.strip()]
        salida.append(
            {
                "nombre": partes[0] if partes else "",
                "cargo": partes[1] if len(partes) > 1 else "",
                "organizacion": " - ".join(partes[2:]) if len(partes) > 2 else "",
                "titulo": titulo,
                "url": url.split("?")[0],
                "snippet": r.get("snippet", ""),
                "fuente": "Buscador (perfil público)",
            }
        )
    return salida
