"""Servidor MCP por stdio: JSON-RPC 2.0, una línea por mensaje.

Sin dependencias: no hace falta el SDK. Habla el protocolo a mano para que el
repo se pueda correr con `python3 -m talent_mcp` en cualquier máquina.
"""

from __future__ import annotations

import json
import sys
import traceback

from . import herramientas

VERSION = "0.1.0"
PROTOCOLO = "2024-11-05"

HERRAMIENTAS = [
    {
        "name": "buscar_autores",
        "description": (
            "Quién publica sobre un tema. Consulta Crossref, OpenAlex y Semantic Scholar y "
            "devuelve personas con su organización, país y la URL de la fuente. "
            "Ejemplo: 'envejecimiento de transformadores de potencia'."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "consulta": {"type": "string", "description": "Tema o perfil a buscar."},
                "limite": {"type": "integer", "minimum": 1, "maximum": 50, "default": 10},
                "desde": {
                    "type": "integer",
                    "description": "Año mínimo de publicación (opcional).",
                },
            },
            "required": ["consulta"],
        },
    },
    {
        "name": "buscar_deals",
        "description": (
            "Quién presenta operaciones de deuda en SEC EDGAR (full-text search, sin clave). "
            "Devuelve el emisor, el formulario, la fecha y el enlace al filing. "
            "Ejemplo: 'data center ABS' con formularios ABS-15G."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "consulta": {"type": "string"},
                "formularios": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Formularios a filtrar, por ejemplo ['ABS-15G','8-K']. Vacío = todos.",
                },
                "limite": {"type": "integer", "minimum": 1, "maximum": 40, "default": 10},
            },
            "required": ["consulta"],
        },
    },
    {
        "name": "buscar_comites",
        "description": (
            "Devuelve los padrones y comités públicos que conviene consultar para un tema "
            "(IEC, CIGRE, IEEE, comités nacionales, rating agencies, SEC), con qué publica cada "
            "uno y cómo se consulta. Es un catálogo de fuentes, no un scrapeo."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "consulta": {"type": "string"},
                "limite": {"type": "integer", "minimum": 1, "maximum": 20, "default": 8},
            },
            "required": ["consulta"],
        },
    },
    {
        "name": "verificar_persona",
        "description": (
            "Dado un nombre (y opcionalmente una organización), devuelve las fuentes que "
            "respaldan su cargo y su rol: Wikidata, ORCID, publicaciones y filings de la SEC. "
            "Marca 'sin-verificar' cuando no encuentra nada, sin rellenar."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "nombre": {"type": "string"},
                "organizacion": {"type": "string", "description": "Opcional, para desambiguar."},
            },
            "required": ["nombre"],
        },
    },
    {
        "name": "buscar_personas",
        "description": (
            "LA HERRAMIENTA PRINCIPAL. Recibe lo que buscás («gente que estructuraba deuda para "
            "data centers», «experto en transformadores en Brasil») y devuelve una lista corta de "
            "personas: nombre, cargo, organización, país, por qué encaja y el link a su perfil público. "
            "Junta perfiles indexados por el buscador, autores de papers y emisores de filings."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "perfil": {"type": "string", "description": "El puesto o perfil buscado, en tus palabras."},
                "limite": {"type": "integer", "minimum": 1, "maximum": 30, "default": 10},
                "perfiles": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Opcional: URLs de perfiles ya encontradas, para saltar la búsqueda.",
                },
            },
            "required": ["perfil"],
        },
    },
    {
        "name": "buscar_perfiles",
        "description": (
            "Solo la pata de perfiles: devuelve los perfiles públicos de LinkedIn que el buscador "
            "tiene indexados para una consulta, con el título tal cual (de ahí salen nombre, cargo "
            "y empresa). No entra a LinkedIn ni usa sesión."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "consulta": {"type": "string"},
                "limite": {"type": "integer", "minimum": 1, "maximum": 30, "default": 10},
            },
            "required": ["consulta"],
        },
    },
]

DESPACHO = {
    "buscar_autores": herramientas.buscar_autores,
    "buscar_deals": herramientas.buscar_deals,
    "buscar_comites": herramientas.buscar_comites,
    "verificar_persona": herramientas.verificar_persona,
    "buscar_personas": herramientas.buscar_personas,
    "buscar_perfiles": herramientas.buscar_perfiles,
}


def _responder(mensaje: dict) -> None:
    sys.stdout.write(json.dumps(mensaje, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def _error(id_, codigo: int, mensaje: str) -> dict:
    return {"jsonrpc": "2.0", "id": id_, "error": {"code": codigo, "message": mensaje}}


def _llamar(nombre: str, argumentos: dict) -> dict:
    funcion = DESPACHO.get(nombre)
    if funcion is None:
        raise KeyError(f"herramienta desconocida: {nombre}")
    return funcion(**argumentos)


def manejar(peticion: dict) -> dict | None:
    metodo = peticion.get("method")
    id_ = peticion.get("id")

    if metodo == "initialize":
        pedido = (peticion.get("params") or {}).get("protocolVersion") or PROTOCOLO
        return {
            "jsonrpc": "2.0",
            "id": id_,
            "result": {
                "protocolVersion": pedido,
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {"name": "talent-mcp", "version": VERSION},
                "instructions": (
                    "Buscador de gente. Empezá por buscar_personas(perfil): devuelve una lista "
                    "corta con nombre, cargo, organización y perfil. Después verificar_persona(nombre) "
                    "para el que te interese."
                ),
            },
        }
    if metodo in ("notifications/initialized", "notifications/cancelled"):
        return None
    if metodo == "ping":
        return {"jsonrpc": "2.0", "id": id_, "result": {}}
    if metodo == "tools/list":
        return {"jsonrpc": "2.0", "id": id_, "result": {"tools": HERRAMIENTAS}}
    if metodo == "tools/call":
        params = peticion.get("params") or {}
        nombre = params.get("name", "")
        argumentos = params.get("arguments") or {}
        try:
            resultado = _llamar(nombre, argumentos)
        except KeyError as e:
            return _error(id_, -32602, str(e))
        except TypeError as e:
            return _error(id_, -32602, f"argumentos inválidos para {nombre}: {e}")
        except Exception as e:  # noqa: BLE001 - el cliente tiene que ver el fallo
            traceback.print_exc(file=sys.stderr)
            return {
                "jsonrpc": "2.0",
                "id": id_,
                "result": {
                    "content": [{"type": "text", "text": f"Error inesperado: {type(e).__name__}: {e}"}],
                    "isError": True,
                },
            }
        return {
            "jsonrpc": "2.0",
            "id": id_,
            "result": {
                "content": [
                    {"type": "text", "text": json.dumps(resultado, ensure_ascii=False, indent=2)}
                ],
                "isError": False,
            },
        }
    if metodo in ("resources/list", "prompts/list"):
        return {"jsonrpc": "2.0", "id": id_, "result": {"resources" if metodo.startswith("resources") else "prompts": []}}
    return _error(id_, -32601, f"método no soportado: {metodo}")


def main() -> int:
    print(f"talent-mcp {VERSION} escuchando en stdio", file=sys.stderr)
    for linea in sys.stdin:
        linea = linea.strip()
        if not linea:
            continue
        try:
            peticion = json.loads(linea)
        except json.JSONDecodeError:
            _responder(_error(None, -32700, "JSON inválido"))
            continue
        try:
            respuesta = manejar(peticion)
        except Exception as e:  # noqa: BLE001
            traceback.print_exc(file=sys.stderr)
            respuesta = _error(peticion.get("id"), -32603, f"error interno: {e}")
        if respuesta is not None:
            _responder(respuesta)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
