# talent-mcp

Un servidor MCP para encontrar **personas muy específicas** en fuentes abiertas: quién estructura deuda ABS contra contratos de compute, quién investiga el envejecimiento de transformadores de potencia en Sudamérica, quién firma las emisiones de un data center.

Le das un perfil y devuelve gente concreta: nombre, cargo, organización, país, por qué encaja, la URL exacta donde aparece y el canal para llegar. Si no puede verificar algo, lo marca. No inventa nombres.

Sin claves pagas. Sin dependencias. Sin scraping detrás de logins.

```
$ python3 -m talent_mcp          # habla MCP por stdio
```

## Instalación en un comando

```bash
git clone https://github.com/FranprzDev/talent-mcp && cd talent-mcp && python3 -m talent_mcp
```

No hay nada que instalar: Python 3.10+ y la biblioteca estándar. Si preferís tenerlo como comando:

```bash
pip install .
talent-mcp
```

**Antes de usarlo**, configurá un contacto para la SEC (es obligatorio para su API):

```bash
export TALENT_MCP_UA='talent-mcp/0.1 (tu@correo.com)'
```

Sin eso, `buscar_deals` devuelve un error explicando esto y el resto de las herramientas funcionan igual.

## Conectarlo a un cliente MCP

Claude Desktop (`~/Library/Application Support/Claude/claude_desktop_config.json`) o Cursor:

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

## Las cinco herramientas

| herramienta | qué hace | fuentes |
| --- | --- | --- |
| `buscar_autores(consulta, limite, desde)` | quién publica sobre un tema, con institución y país | Crossref, OpenAlex, Semantic Scholar |
| `buscar_deals(consulta, formularios, limite)` | quién presenta operaciones de deuda y en qué formulario | SEC EDGAR full-text |
| `buscar_comites(consulta)` | qué padrón o comité público conviene consultar y cómo | catálogo de 15 fuentes (IEC, CIGRE, IEEE, rating agencies, ORCID…) |
| `verificar_persona(nombre, organizacion)` | qué fuentes respaldan el cargo y el rol de una persona | Wikidata, ORCID, Crossref, SEC EDGAR |
| `construir_mapa(perfil, limite, verificar)` | combina todo y devuelve el mapa con evidencia por nombre | todas |

Ejemplo de llamada:

```json
{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{
  "name":"construir_mapa",
  "arguments":{"perfil":"alguien que estructura deuda ABS contra contratos de compute","limite":10,"verificar":3}}}
```

Y la respuesta, recortada:

```json
{
  "perfil": "alguien que estructura deuda ABS contra contratos de compute",
  "personas": [
    {"nombre": "…", "organizacion": "…", "nivel_evidencia": "alta",
     "fuentes": [{"tipo": "Crossref", "url": "https://doi.org/…"},
                 {"tipo": "SEC EDGAR", "url": "https://www.sec.gov/Archives/…"}]}
  ],
  "organizaciones": ["Aligned Data Centers Issuer LLC", "…"],
  "comites": [{"nombre": "SEC EDGAR — búsqueda full-text", "url": "…"}],
  "errores": [{"fuente": "OpenAlex", "motivo": "sin clave comparte presupuesto diario"}]
}
```

## Cómo decide qué es evidencia

- **alta**: dos fuentes independientes que confirman la organización.
- **media**: una fuente que la confirma.
- **baja**: solo identidad (nombre + ORCID o Wikidata), que puede ser un homónimo.
- **sin-verificar**: ninguna. No significa que la persona no exista.

Con organización, una fuente solo cuenta si la nombra. Un paper de otro "M. Intrator" no prueba nada sobre el CEO de CoreWeave: esos casos van a `descartadas` con el motivo, no se borran.

Cuando una fuente no responde (OpenAlex sin clave comparte un presupuesto diario; Semantic Scholar devuelve 429 seguido), el error viaja en `errores` y el resto sigue. Nunca se rellena el hueco.

## Demo: el caso Unblock

`demo/demo_unblock.py` corre el MCP contra los 26 nombres de un relevamiento real del 19/12/2026 (11 de financiamiento de compute y 15 de transmisión eléctrica) y escribe `demo/salida-unblock.md` y `demo/mapa.html`.

```bash
export TALENT_MCP_UA='talent-mcp/0.1 (tu@correo.com)'
python3 demo/demo_unblock.py
```

Resultado de la corrida del 19/12/2026, solo con fuentes abiertas:

- **19 de 26** nombres reencontrados con al menos una fuente.
- **8** con evidencia alta, **18** media, **9** baja, **7** sin verificar.
- financiamiento: 8 de 11 · transmisión: 11 de 15.

Y los mapas generados desde cero por tema, sin conocer la lista de antemano, devuelven gente real del rubro: por ejemplo, ingenieros de transformadores de Essential Energy y de Maschinenfabrik Reinhausen, con el DOI de su paper.

Lo que la demo también muestra: los ejecutivos que no publican ni firman filings quedan en `sin-verificar`. Para esa gente la vía sigue siendo el padrón del comité, la nota de prensa o la página de la empresa — y el MCP te dice cuál mirar en vez de inventar el cargo.

## Tests

```bash
python3 -m unittest discover -s tests -v
```

Once tests, sin red: cada fuente se reemplaza por un stub. Cubren el agrupado de autores, la caída de una fuente, la deduplicación de emisores, el catálogo, los niveles de evidencia y el handshake MCP completo (`initialize`, `tools/list`).

## Variables de entorno

| variable | para qué | default |
| --- | --- | --- |
| `TALENT_MCP_UA` | User-Agent; la SEC exige un correo | sin correo (EDGAR queda deshabilitado) |
| `TALENT_MCP_CACHE` | carpeta de caché | `~/.cache/talent-mcp` |
| `TALENT_MCP_CACHE_SEGUNDOS` | vigencia del caché | `86400` |
| `TALENT_MCP_MIN_INTERVALO` | segundos mínimos entre llamadas al mismo host | `1.0` |
| `TALENT_MCP_SIN_CACHE` | `1` para no usar caché | — |

## Estructura

```
talent_mcp/fuentes.py        clientes de cada API (caché, límite de ritmo, errores)
talent_mcp/herramientas.py   las cinco herramientas y la lógica de evidencia
talent_mcp/servidor.py       MCP por stdio (JSON-RPC 2.0), sin SDK
talent_mcp/catalogo.json     el catálogo de padrones y comités
demo/demo_unblock.py         la demo con el caso real
tests/test_herramientas.py   11 tests sin red
```

## Límites conocidos

- **OpenAlex** sin clave comparte un presupuesto diario por IP y puede devolver cero resultados con un aviso. Con clave gratuita (pidiéndola con un correo) el límite es propio.
- **Semantic Scholar** devuelve 429 con frecuencia desde IPs compartidas; la clave gratuita amplía el límite.
- **Crossref** no siempre trae afiliación; sin afiliación, un paper confirma que la persona publica, no dónde trabaja.
- **Cargos**: cambian sin aviso. El MCP confirma que el nombre aparece en una fuente, no que el cargo siga vigente hoy.
- **Homónimos**: `baja` es una advertencia, no una condena. `verificar_persona` devuelve también las descartadas para que se vea qué quedó afuera y por qué.

## Licencia

MIT. Ver `LICENSE`.
