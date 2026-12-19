# talent-mcp

Le das lo que buscás —«gente que estructuraba deuda para data centers», «experto en transformadores en Brasil»— y te devuelve **nombres**: personas concretas con cargo, organización, país, por qué encajan y el link a su perfil público.

Es un servidor MCP. Se conecta a Claude, ChatGPT o Cursor y se usa desde ahí, en tus palabras. Sin claves pagas, sin dependencias, sin scraping autenticado.

```
$ python3 -m talent_mcp
```

## Instalación en un comando

```bash
git clone https://github.com/FranprzDev/talent-mcp && cd talent-mcp && python3 -m talent_mcp
```

Python 3.10+ y nada más. Para tenerlo como comando: `pip install . && talent-mcp`.

Configurá un contacto antes de usarlo (la SEC lo exige para su API):

```bash
export TALENT_MCP_UA='talent-mcp/0.1 (tu@correo.com)'
```

## Conectarlo

```json
{
  "mcpServers": {
    "talent": {
      "command": "python3",
      "args": ["-m", "talent_mcp"],
      "cwd": "/ruta/a/talent-mcp",
      "env": { "TALENT_MCP_UA": "talent-mcp/0.1 (tu@correo.com)" }
    }
  }
}
```

## Las herramientas

| herramienta | qué devuelve |
| --- | --- |
| **`buscar_personas(perfil, limite, terminos, perfiles)`** | **la lista de nombres**. Es la que se usa. |
| `buscar_perfiles(consulta, limite)` | solo los perfiles públicos indexados por el buscador, con nombre, cargo y empresa |
| `buscar_autores(consulta, limite, desde)` | quién publica sobre el tema, con institución y país |
| `buscar_deals(consulta, formularios, limite)` | quién presenta operaciones de deuda en SEC EDGAR |
| `buscar_comites(consulta)` | qué padrón o comité conviene consultar y cómo |
| `verificar_persona(nombre, organizacion)` | qué fuentes respaldan el cargo de una persona |

Ejemplo:

```json
{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{
  "name":"buscar_personas",
  "arguments":{"perfil":"gente que estructuraba deuda para data centers",
               "terminos":"data center asset backed securities",
               "limite":10}}}
```

Devuelve:

```json
{"perfil": "gente que estructuraba deuda para data centers",
 "total": 6,
 "personas": [
   {"nombre": "…", "cargo": "Head of Capital Markets", "organizacion": "…",
    "pais": "US", "por_que": "Su perfil público dice «…». Salió buscando: …",
    "perfil": "https://www.linkedin.com/in/…", "nivel_evidencia": "media",
    "fuentes": [{"tipo": "Perfil público (buscador)", "url": "…"}]}],
 "errores": [], "resumen": "6 personas. 6 con perfil público."}
```

## LinkedIn: qué se puede y qué no

Esto es importante y está en el código, no solo acá:

- **No se scrapea LinkedIn.** Nada de sesión, nada de leer perfiles detrás del login, nada de automatizar invitaciones. Eso viola sus términos y te puede costar la cuenta.
- **Lo que sí se hace** es buscar perfiles **públicos que los buscadores ya tienen indexados** (`site:linkedin.com/in …`) y leer el título que devuelve el resultado: de ahí salen nombre, cargo y empresa.
- Esa búsqueda depende de un buscador. **Desde un servidor, los buscadores gratuitos bloquean** (DuckDuckGo devuelve 403). Desde una conexión normal funciona. Si está bloqueado, la herramienta lo dice en `errores` y sigue con las otras fuentes: no inventa perfiles.
- Para que ande en cualquier lado, apuntá `TALENT_MCP_BUSCADOR_CMD` a tu proveedor (Brave, Serper, Google CSE) o a un script propio que imprima `[{"title","url","snippet"}]` con `{q}` como consulta.

Si buscás en español, pasá también los términos en inglés en `terminos`: las fuentes (papers, filings) están casi todas en inglés.

## Cómo decide qué es evidencia

- **alta**: dos fuentes independientes que confirman la organización.
- **media**: una fuente que la confirma.
- **baja**: solo identidad, que puede ser un homónimo.
- **sin-verificar**: ninguna.

Con organización, una fuente solo cuenta si la nombra. Los homónimos van a `descartadas` con el motivo. Lo que no responde queda en `errores` y nunca se rellena.

## Demo

```bash
export TALENT_MCP_UA='talent-mcp/0.1 (tu@correo.com)'
python3 demo/demo_unblock.py
```

Corre dos búsquedas reales y escribe `demo/salida-busqueda.md`. Resultado de la corrida del 19/12/2026:

- «experto en transformadores de potencia y envejecimiento de flota»: 8 personas con nombre, empresa y el paper que las respalda —Alexei Babizki y Philipp Birgmeier (Maschinenfabrik Reinhausen), Thomas Brock (Netze Duisburg), entre otros.
- «gente que estructura deuda ABS para data centers»: 1 persona desde literatura; los nombres de banca no están en papers ni en filings, están en LinkedIn, y esa pata necesita un buscador que no esté bloqueado desde el servidor. Es el límite real, dicho sin vueltas.

## Tests

```bash
python3 -m unittest discover -s tests -v
```

Doce tests, sin red: agrupado de autores, caída de una fuente, filtro de relevancia por título, deduplicación de emisores, catálogo, niveles de evidencia y handshake MCP completo.

## Variables de entorno

| variable | para qué | default |
| --- | --- | --- |
| `TALENT_MCP_UA` | User-Agent; la SEC exige un correo | sin correo (EDGAR deshabilitado) |
| `TALENT_MCP_BUSCADOR` | `duckduckgo`, `bing` o `cmd` | `duckduckgo` |
| `TALENT_MCP_BUSCADOR_CMD` | comando propio, con `{q}` | — |
| `TALENT_MCP_CACHE` | carpeta de caché | `~/.cache/talent-mcp` |
| `TALENT_MCP_MIN_INTERVALO` | segundos entre llamadas al mismo host | `1.0` |

## Estructura

```
talent_mcp/fuentes.py        APIs (Crossref, OpenAlex, Semantic Scholar, EDGAR, ORCID, Wikidata) y buscador
talent_mcp/herramientas.py   las herramientas y la lógica de evidencia
talent_mcp/servidor.py       MCP por stdio (JSON-RPC 2.0), sin SDK
talent_mcp/catalogo.json     catálogo de padrones y comités
demo/demo_unblock.py         dos búsquedas reales
tests/test_herramientas.py   12 tests sin red
```

## Límites

- OpenAlex sin clave comparte un presupuesto diario por IP; Semantic Scholar devuelve 429 seguido. Con clave gratuita se arregla.
- Crossref no siempre trae afiliación.
- Los cargos cambian sin aviso: el MCP confirma que el nombre aparece en una fuente, no que el cargo siga vigente hoy.
- Sin un buscador disponible no hay perfiles: hay nombres por paper o por filing, y el aviso correspondiente.

## Licencia

MIT. Ver `LICENSE`.
