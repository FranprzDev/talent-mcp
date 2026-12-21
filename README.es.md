# talent-mcp

Le das lo que buscás: «gente que estructuraba deuda para data centers», «expertos en transformadores de potencia en Brasil» o «ingenieros de IA en fintechs argentinas». Te devuelve **nombres**: personas concretas con cargo, organización, país, por qué encajan y el link al registro público que las respalda.

Es un servidor MCP. Se conecta a Claude, ChatGPT o Cursor y se usa desde ahí, en tus palabras. Sin claves pagas, sin dependencias, sin scraping detrás de un login.

```
$ python3 -m talent_mcp
```

## Instalación en un comando

```bash
git clone https://github.com/FranprzDev/talent-mcp && cd talent-mcp && python3 -m talent_mcp
```

Python 3.10+ y nada más. Para tenerlo como comando: `pip install . && talent-mcp`.

Configurá un contacto antes de usarlo (la SEC lo exige en el User-Agent):

```bash
export TALENT_MCP_UA='talent-mcp/0.2 (tu@correo.com)'
```

## Conectarlo

**Claude Desktop / Claude Code / Cursor**, agregalo a la config MCP:

```json
{
  "mcpServers": {
    "talent": {
      "command": "python3",
      "args": ["-m", "talent_mcp"],
      "cwd": "/ruta/a/talent-mcp",
      "env": { "TALENT_MCP_UA": "talent-mcp/0.2 (tu@correo.com)" }
    }
  }
}
```

Claude Desktop lee `claude_desktop_config.json`; Cursor lee `~/.cursor/mcp.json`; Claude Code toma el mismo bloque en `.mcp.json`.

**ChatGPT**, necesita un endpoint remoto, así que hay que correr el servidor detrás de un wrapper HTTP chico (o usar un conector que hable stdio). Las herramientas son las mismas: nada en el servidor asume un cliente local.

## Las herramientas

| herramienta | qué devuelve |
| --- | --- |
| **`search_people(profile, limit, terms, country, max_per_org)`** | **la lista de nombres.** Es la que se usa. |
| `search_authors(query, limit, since)` | quién publica sobre un tema, con institución y país |
| `search_deals(query, forms, limit)` | quién presenta operaciones de deuda en SEC EDGAR |
| `search_registries(query, limit)` | qué padrón o comité conviene consultar y cómo |
| `verify_person(name, organization)` | qué fuentes respaldan el cargo de una persona |
| `search_profiles(query, limit)` | solo los perfiles públicos indexados por un buscador |

Ejemplo de llamada:

```json
{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{
  "name":"search_people",
  "arguments":{"profile":"expertos en transformadores de potencia en Brasil",
               "terms":"power transformer ageing Brazil",
               "limit":10}}}
```

Salida real, de la corrida guardada en [`examples/02-transformer-experts-brazil.md`](examples/02-transformer-experts-brazil.md):

```
1. **Humberto de Alencar Pizza da Silva** at Universidade de São Paulo (BR)
   Why: Publishes on «Noninvasive ageing assessment by means of polarization and depolarization currents analysis and its correlation with moisture content for power transformer life management» at Universidade de São Paulo.
   Evidence: medium · score 0.6 · [1](https://doi.org/10.1109/tdc.2004.1432449) [2](https://doi.org/10.12988/jite.2016.6717)
2. **Welson Bassi** at Universidade de São Paulo (BR)
   Why: Publishes on «Noninvasive ageing assessment by means of polarization and depolarization currents analysis and its correlation with moisture content for power transformer life management» at Universidade de São Paulo.
   Evidence: medium · score 0.6 · [1](https://doi.org/10.1109/tdc.2004.1432449)
3. **Leonardo Hautrive Medeiros** at Universidade Federal de Santa Maria (BR)
   Why: Publishes on «Electromagnetic–Structural Finite Element Analysis of Copper and Aluminum Windings in Power Transformers under Short-Circuit Conditions» at Universidade Federal de Santa Maria.
   Evidence: high · score 0.568 · [1](https://doi.org/10.3390/en17163994) [2](https://doi.org/10.1109/sepoc58810.2023.10322624) [3](https://doi.org/10.1109/sepoc63090.2024.10747442)
... 7 more, all in Brazil
```

Y una consulta sobre plata, donde los nombres salen de filings de la SEC y no de papers:

```
1. **Hari Ravichandran**, President and Chief Executive Officer at Endurance International
   Why: Signed the DRS filing of Endurance International as President and Chief Executive Officer: the person accountable for that document.
   Evidence: medium · score 0.45 · [1](https://www.sec.gov/Archives/edgar/data/1237746/000095012313004107/0000950123-13-004107.txt)
2. **Rachel Stack**, Chief Financial Officer at Cologix US
   Why: Signed the ABS-15G filing of Cologix US as Chief Financial Officer: the person accountable for that document.
   Evidence: medium · score 0.45 · [1](https://www.sec.gov/Archives/edgar/data/1896619/000119312521345340/0001193125-21-345340.txt)
```

## De dónde salen los nombres

Cuatro patas, cada una con su evidencia, todas abiertas y sin claves:

- **Literatura**, OpenAlex y Crossref. Buscar *trabajos* (no nombres de autor) es lo que mantiene el resultado en tema, y `institutions.country_code` es lo que hace que «en Brasil» signifique Brasil.
- **Filings y ejecutivos**, búsqueda full-text de SEC EDGAR, el bloque de firma del filing (quien lo firma aparece con su cargo) y Wikidata para quién figura en esas empresas. Esta pata corre solo cuando la consulta es sobre plata u organizaciones: en un tema técnico arrastraría a quien firmó un documento que mencionaba las mismas palabras.
- **Ingenieros**, búsqueda de usuarios de GitHub. Es la única fuente gratuita donde un ingeniero aparece con la empresa en la que trabaja y lo que hace.
- **Perfiles públicos**, lo que un buscador ya indexó (`site:linkedin.com/in`). Necesita un buscador que responda a servidores; ver abajo.

## Cómo decide qué mostrar

- **El tema tiene que estar.** Quien viene de literatura tiene que coincidir con las dos primeras palabras del sujeto («power transformer», «data center»). Un paper sobre titulización no es un paper sobre data centers.
- **O la organización tiene que ser la que la consulta apunta.** Quien firmó el filing ABS de una empresa de data centers responde «quién estructura deuda de data centers» aunque su propio registro no repita las palabras.
- **El orden** es la proporción de palabras de la consulta que cubre el registro de la persona, más si su organización es una de las que salieron de los filings, más el país cuando la consulta lo nombra, más si su propio registro nombra el rol que la consulta pide («ingenieros», «founders»), más si una segunda fuente la confirma.
- **Diversidad**: como máximo `max_per_org` personas de la misma organización (2 por defecto), así un laboratorio o una empresa no llenan la lista.
- **El país se lee como palabra completa.** «New Mexico» es un estado de EE. UU., no México; cuando la fuente no da código de país se lee la afiliación («Universidad de Chile» es Chile).
- **Deduplicación** une a la misma persona entre fuentes, incluso con firma abreviada («H. Schau» y «Hermann Schau» son la misma persona si la empresa coincide) y con el mismo nombre completo en el mismo documento (dos fuentes escriben la misma afiliación con otras palabras), y conserva todas las fuentes que la respaldan.
- **Sin relleno.** Si nada pasa el filtro, la herramienta devuelve una lista vacía con un `warning` y el motivo, en vez de ocupar el lugar.

Niveles de evidencia: `high` (dos fuentes independientes confirman la organización), `medium` (una), `low` (solo identidad, puede ser un homónimo), `unverified` (ninguna).

## Benchmarks

Tres consultas de referencia, corridas contra las fuentes reales, con la salida cruda en [`examples/`](examples) y el antes/después en [`BENCHMARKS.md`](BENCHMARKS.md):

| consulta | antes | después |
| --- | --- | --- |
| deuda para data centers | 1 persona, fuera de tema | 6 personas, 3 con cargo, de los filings de empresas de data centers |
| expertos en transformadores en Brasil | 10 personas, **0 en Brasil** | 10 personas, **10 en Brasil**, 7 organizaciones |
| ingenieros de IA en fintech argentina | 10 personas, **0 en Argentina** | 10 personas, **10 en Argentina**, 4 con perfil público |

Para reproducirlas:

```bash
export TALENT_MCP_UA='talent-mcp/0.2 (tu@correo.com)'
python3 bench/run_benchmarks.py
```

## LinkedIn: qué se puede y qué no

Esto es importante y está en el código, no solo acá:

- **No se scrapea LinkedIn.** Nada de sesión, nada de leer perfiles detrás del login, nada de automatizar invitaciones. Eso viola sus términos y te puede costar la cuenta.
- Lo que sí se hace es buscar **perfiles públicos que los buscadores ya tienen indexados** (`site:linkedin.com/in`) y leer el título que devuelve el resultado: de ahí salen nombre, cargo y empresa.
- Esa pata depende de un buscador, y **los buscadores gratuitos bloquean a los servidores** (DuckDuckGo responde 403 desde una IP de datacenter). Desde una conexión normal funciona. Cuando está bloqueado, la herramienta lo dice en `errores` y sigue con las otras patas: no inventa perfiles.
- Para que ande en cualquier lado, apuntá `TALENT_MCP_SEARCH_CMD` a tu proveedor (Brave, Serper, Google CSE) o a un script propio que imprima `[{"title","url","snippet"}]` con `{q}`. `TALENT_MCP_BRAVE_KEY` también funciona directo.

## Variables de entorno

| variable | para qué | default |
| --- | --- | --- |
| `TALENT_MCP_UA` | User-Agent; la SEC exige un correo | sin correo (EDGAR deshabilitado) |
| `TALENT_MCP_MAILTO` | contacto para el pool de cortesía de OpenAlex | se toma del UA |
| `TALENT_MCP_ENGINE` | `duckduckgo`, `bing`, `brave` o `cmd` | `duckduckgo` |
| `TALENT_MCP_SEARCH_CMD` | tu propio backend de búsqueda, con `{q}` |, |
| `TALENT_MCP_BRAVE_KEY` | clave de Brave Search |, |
| `TALENT_MCP_GITHUB_TOKEN` | sube el límite de GitHub (10 búsquedas/min y 60 lecturas de perfil/hora) |, |
| `TALENT_MCP_CACHE` | carpeta de caché | `~/.cache/talent-mcp` |
| `TALENT_MCP_MIN_INTERVAL` | segundos entre llamadas al mismo host | `1.0` |

## Límites, sin vueltas

- OpenAlex sin clave comparte un presupuesto diario por IP; con `mailto=` (o `TALENT_MCP_MAILTO`) entrás al pool de cortesía. Semantic Scholar devuelve 429 seguido.
- Crossref no siempre trae afiliación, así que un filtro por país puede perder a alguien cuyo paper no la declara. OpenAlex cubre casi todo eso.
- Los cargos de Wikidata pueden estar viejos o mal; cada nombre linkea al registro para que lo puedas chequear. Un cargo es lo que dice una fuente hoy, no una promesa.
- Los bancos que estructuran una operación aparecen dentro del documento del filing, no en el índice: EDGAR te da el emisor y el oficial que firma. Para ir más profundo hay que leer el documento.
- Sin buscador no hay perfiles públicos: quedan nombres por paper, por filing o por registro, y el aviso correspondiente.

## Tests

```bash
python3 -m unittest discover -s tests -v
```

31 tests, sin red: interpretación de la consulta, país, unión de nombres abreviados, tope por organización, filtro de tema, lectura de bloques de firma y el handshake de MCP.

## Estructura

```
talent_mcp/query.py     qué pide la consulta: palabras del sujeto, país, qué patas correr
talent_mcp/sources.py   los clientes: OpenAlex, Crossref, Semantic Scholar, EDGAR, Wikidata, GitHub, buscadores
talent_mcp/scoring.py   unión, relevancia, evidencia, diversidad
talent_mcp/tools.py     las seis herramientas
talent_mcp/server.py    MCP por stdio (JSON-RPC 2.0), sin SDK
talent_mcp/catalog.json dónde más mirar: comités, padrones, calificadoras
bench/run_benchmarks.py tres búsquedas reales, escritas en examples/
examples/               la salida cruda de esas corridas
```

## Registrarlo en el registro MCP

`server.json` es el manifiesto para el [registro oficial de MCP](https://registry.modelcontextprotocol.io), con el nombre `io.github.franprzdev/talent-mcp`. Faltan dos pasos y los dos los tiene que hacer el dueño de la cuenta, porque los dos prueban propiedad:

1. Publicar el paquete: `python3 -m build && twine upload dist/*`. El nombre `talent-mcp` estaba libre en PyPI al escribir esto (chequeado el 21/12/2026); el registro verifica que el paquete exista antes de aceptar la entrada.
2. Desde la raíz del repositorio: `mcp-publisher login github` (como FranprzDev, que es dueño del namespace) y después `mcp-publisher publish`.

No hay que tocar nada del servidor: el manifiesto ya trae el transporte, el runtime y las variables de entorno opcionales.

## Licencia

MIT. Ver `LICENSE`.
