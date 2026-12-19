#!/usr/bin/env python3
"""Demo con el caso real de Unblock.

Corre el MCP contra los 26 nombres del relevamiento del 19/12/2026 y contra dos
perfiles, y escribe:
    demo/salida-unblock.md   resumen legible
    demo/mapa.html           la misma cosa, navegable

Solo usa fuentes abiertas y gratis. La primera corrida tarda unos minutos por el
límite de ritmo; después sale del caché (~/.cache/talent-mcp).

    python3 demo/demo_unblock.py
"""

from __future__ import annotations

import json
import pathlib
import sys
from datetime import datetime

RAIZ = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

from talent_mcp import herramientas  # noqa: E402

CASO = RAIZ / "demo" / "caso-unblock.json"
SALIDA_MD = RAIZ / "demo" / "salida-unblock.md"
SALIDA_HTML = RAIZ / "demo" / "mapa.html"

PERFILES = [
    ("Transmisión eléctrica", "power transformer ageing fleet reliability CIGRE"),
    ("Financiamiento de compute", "data center asset backed securities compute financing"),
]


def verificar_caso() -> list[dict]:
    caso = json.loads(CASO.read_text(encoding="utf-8"))
    filas = []
    for i, persona in enumerate(caso["personas"], start=1):
        print(f"[{i}/{len(caso['personas'])}] {persona['nombre']}", file=sys.stderr)
        chequeo = herramientas.verificar_persona(persona["nombre"], persona["organizacion"])
        filas.append(
            {
                **persona,
                "nivel": chequeo["nivel_evidencia"],
                "fuentes": [
                    {"tipo": c["fuente"], "url": c.get("url", "")}
                    for c in chequeo["coincidencias"][:6]
                    if c.get("url")
                ],
                "errores": chequeo["errores"],
            }
        )
    return filas


def tabla_md(filas: list[dict]) -> str:
    lineas = [
        "| # | Nombre | Organización | Búsqueda | Evidencia | Fuentes |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for i, f in enumerate(filas, start=1):
        fuentes = " ".join(f"[{j}]({u['url']})" for j, u in enumerate(f["fuentes"], start=1)) or "—"
        lineas.append(
            f"| {i} | {f['nombre']} | {f['organizacion']} | {f['busqueda']} | {f['nivel']} | {fuentes} |"
        )
    return "\n".join(lineas)


def escribir_md(filas: list[dict], mapas: list[tuple[str, dict]]) -> None:
    total = len(filas)
    encontrados = sum(1 for f in filas if f["nivel"] != "sin-verificar")
    altos = sum(1 for f in filas if f["nivel"] == "alta")
    por_busqueda = {}
    for f in filas:
        d = por_busqueda.setdefault(f["busqueda"], {"total": 0, "encontrados": 0})
        d["total"] += 1
        d["encontrados"] += f["nivel"] != "sin-verificar"

    partes = [
        "# talent-mcp — caso Unblock",
        "",
        f"Corrida del {datetime.now().strftime('%d/%m/%Y %H:%M')} sobre los {total} nombres del "
        "relevamiento del 19/12/2026, usando solo fuentes abiertas.",
        "",
        "## Cobertura",
        "",
        f"- **{encontrados} de {total}** nombres reencontrados con al menos una fuente.",
        f"- **{altos}** con evidencia alta (dos fuentes independientes con organización).",
    ]
    for busqueda, d in por_busqueda.items():
        partes.append(f"- {busqueda}: {d['encontrados']} de {d['total']}.")
    partes += [
        "",
        "Un nombre sin reencontrar no es un nombre falso: es alguien que no publica, no tiene ORCID "
        "y no firma filings. Para esa gente la vía sigue siendo el padrón del comité o la nota de prensa.",
        "",
        "## Los 26 nombres",
        "",
        tabla_md(filas),
        "",
    ]
    for titulo, mapa in mapas:
        partes += [
            f"## Mapa generado: {titulo}",
            "",
            f"Perfil: _{mapa['perfil']}_",
            "",
            f"- Personas: {mapa['resumen']['personas']} (evidencia alta: {mapa['resumen']['con_evidencia_alta']})",
            f"- Organizaciones detectadas: {len(mapa['organizaciones'])}",
            f"- Fuentes que fallaron: {', '.join(e['fuente'] for e in mapa['errores']) or 'ninguna'}",
            "",
            "| Nombre | Organización | Evidencia | Fuentes |",
            "| --- | --- | --- | --- |",
        ]
        for p in mapa["personas"]:
            fuentes = " ".join(f"[{j}]({f['url']})" for j, f in enumerate(p["fuentes"], start=1))
            partes.append(f"| {p['nombre']} | {p['organizacion'] or '—'} | {p['nivel_evidencia']} | {fuentes} |")
        partes += ["", f"Padrones sugeridos: " + ", ".join(f"**{c['nombre']}**" for c in mapa["comites"][:3]), ""]
    SALIDA_MD.write_text("\n".join(partes), encoding="utf-8")


PLANTILLA = """<!doctype html>
<html lang="es"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>talent-mcp — caso Unblock</title>
<style>
:root{--tinta:#16181d;--gris:#5b6270;--linea:#e3e6ec;--fondo:#fbfbfc;--acento:#1f5f4a;--suave:#f2f5f4}
*{box-sizing:border-box}
body{margin:0;background:var(--fondo);color:var(--tinta);font:16px/1.55 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Helvetica,Arial,sans-serif}
main{max-width:1040px;margin:0 auto;padding:40px 20px 64px}
h1{font-size:clamp(26px,3.6vw,38px);margin:0 0 8px;letter-spacing:-.02em}
h2{font-size:20px;margin:36px 0 10px}
p.entrada{color:var(--gris);max-width:66ch;margin:0 0 24px}
.kpis{display:flex;gap:14px;flex-wrap:wrap;margin:0 0 8px}
.kpi{background:#fff;border:1px solid var(--linea);border-radius:10px;padding:14px 18px;min-width:150px}
.kpi b{display:block;font-size:26px;line-height:1.1}
.kpi span{color:var(--gris);font-size:13px}
table{width:100%;border-collapse:collapse;background:#fff;border:1px solid var(--linea);border-radius:10px;overflow:hidden}
th,td{text-align:left;vertical-align:top;padding:10px 12px;border-bottom:1px solid var(--linea);font-size:14px}
th{background:#f7f8fa;font-size:12px;text-transform:uppercase;letter-spacing:.04em;color:var(--gris)}
tr:last-child td{border-bottom:0}
td a{color:var(--acento);text-decoration:none;border-bottom:1px solid rgba(31,95,74,.25);margin-right:4px}
.tag{display:inline-block;padding:2px 8px;border-radius:999px;font-size:12px}
.alta{background:#e6f2ec;color:#1f5f4a}.media{background:#e8eefc;color:#24457f}
.baja{background:#fdf1e3;color:#8a5a12}.sin-verificar{background:#f3f4f6;color:#6b7280}
.mut{color:var(--gris);font-size:13px}
footer{margin-top:36px;color:var(--gris);font-size:13px;border-top:1px solid var(--linea);padding-top:14px}
</style></head><body><main>
<h1>talent-mcp — caso Unblock</h1>
<p class="entrada">Los 26 nombres del relevamiento del 19/12/2026 pasados por el MCP: qué puede reencontrar
desde fuentes abiertas y qué queda marcado como no verificado. Nada se rellenó a mano.</p>
<div class="kpis">__KPIS__</div>
<h2>Los 26 nombres</h2>
<table><thead><tr><th>#</th><th>Nombre</th><th>Organización</th><th>Búsqueda</th><th>Evidencia</th><th>Fuentes</th></tr></thead>
<tbody>__FILAS__</tbody></table>
__MAPAS__
<footer>Generado por <code>demo/demo_unblock.py</code> el __FECHA__. Fuentes abiertas: Crossref, OpenAlex,
Semantic Scholar, SEC EDGAR, ORCID, Wikidata y el catálogo de comités.</footer>
</main></body></html>
"""


def _links(fuentes: list[dict]) -> str:
    return " ".join(f'<a href="{u["url"]}">{j}</a>' for j, u in enumerate(fuentes, start=1)) or "—"


def escribir_html(filas: list[dict], mapas: list[tuple[str, dict]]) -> None:
    total = len(filas)
    encontrados = sum(1 for f in filas if f["nivel"] != "sin-verificar")
    altos = sum(1 for f in filas if f["nivel"] == "alta")
    kpis = "".join(
        f'<div class="kpi"><b>{v}</b><span>{k}</span></div>'
        for k, v in [
            ("nombres en el caso", total),
            ("reencontrados con fuente", encontrados),
            ("con evidencia alta", altos),
        ]
    )
    filas_html = []
    for i, f in enumerate(filas, start=1):
        fuentes = _links(f["fuentes"])
        filas_html.append(
            f"<tr><td>{i}</td><td>{f['nombre']}</td><td>{f['organizacion']}</td>"
            f"<td class='mut'>{f['busqueda']}</td>"
            f"<td><span class='tag {f['nivel']}'>{f['nivel']}</span></td><td>{fuentes}</td></tr>"
        )
    bloques = []
    for titulo, mapa in mapas:
        filas_mapa = "".join(
            f"<tr><td>{p['nombre']}</td><td>{p['organizacion'] or '—'}</td>"
            f"<td><span class='tag {p['nivel_evidencia']}'>{p['nivel_evidencia']}</span></td>"
            f"<td>{_links(p['fuentes'])}</td></tr>"
            for p in mapa["personas"]
        )
        comites = "".join(f"<li><a href='{c['url']}'>{c['nombre']}</a></li>" for c in mapa["comites"][:4])
        bloques.append(
            f"<h2>Mapa generado: {titulo}</h2>"
            f"<p class='mut'>Perfil: <em>{mapa['perfil']}</em> · {mapa['resumen']['personas']} personas · "
            f"evidencia alta: {mapa['resumen']['con_evidencia_alta']}</p>"
            "<table><thead><tr><th>Nombre</th><th>Organización</th><th>Evidencia</th><th>Fuentes</th></tr></thead>"
            f"<tbody>{filas_mapa}</tbody></table>"
            f"<p class='mut'>Dónde seguir: </p><ul>{comites}</ul>"
        )
    html = (
        PLANTILLA.replace("__KPIS__", kpis)
        .replace("__FILAS__", "".join(filas_html))
        .replace("__MAPAS__", "".join(bloques))
        .replace("__FECHA__", datetime.now().strftime("%d/%m/%Y %H:%M"))
    )
    SALIDA_HTML.write_text(html, encoding="utf-8")


def main() -> int:
    filas = verificar_caso()
    mapas = []
    for titulo, perfil in PERFILES:
        print(f"[mapa] {titulo}", file=sys.stderr)
        mapas.append((titulo, herramientas.construir_mapa(perfil, limite=8)))
    escribir_md(filas, mapas)
    escribir_html(filas, mapas)

    encontrados = sum(1 for f in filas if f["nivel"] != "sin-verificar")
    print(f"Cobertura: {encontrados}/{len(filas)} reencontrados.")
    print(f"Escrito {SALIDA_MD.relative_to(RAIZ)} y {SALIDA_HTML.relative_to(RAIZ)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
