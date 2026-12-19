#!/usr/bin/env python3
"""Demo: dos búsquedas reales, de punta a punta, y la lista de nombres.

    python3 demo/demo_unblock.py

Usa solo fuentes abiertas. La primera corrida tarda; después sale del caché.
"""

from __future__ import annotations

import sys
from datetime import datetime
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

from talent_mcp import herramientas  # noqa: E402

SALIDA = RAIZ / "demo" / "salida-busqueda.md"

BUSQUEDAS = [
    ("experto en transformadores de potencia y envejecimiento de flota",
     "power transformer ageing fleet reliability"),
    ("gente que estructura deuda ABS para data centers",
     "data center asset backed securities securitization"),
]


def linea(i: int, p: dict) -> str:
    partes = [f"{i}. **{p['nombre']}**"]
    if p["cargo"]:
        partes.append(f"— {p['cargo']}")
    if p["organizacion"]:
        partes.append(f"en {p['organizacion']}")
    if p["pais"]:
        partes.append(f"({p['pais']})")
    texto = " ".join(partes)
    if p["perfil"]:
        texto += f"\n   Perfil: {p['perfil']}"
    texto += f"\n   Por qué: {p['por_que']}"
    texto += f"\n   Evidencia: {p['nivel_evidencia']} · " + " ".join(
        f"[{j}]({f['url']})" for j, f in enumerate(p["fuentes"][:4], start=1)
    )
    return texto


def main() -> int:
    bloques = [
        "# talent-mcp — dos búsquedas reales",
        "",
        f"Corrida del {datetime.now().strftime('%d/%m/%Y %H:%M')}, solo con fuentes abiertas.",
        "",
    ]
    for consulta, terminos in BUSQUEDAS:
        print(f"[buscar] {consulta}", file=sys.stderr)
        resultado = herramientas.buscar_personas(consulta, limite=8, terminos=terminos)
        bloques += [f"## «{consulta}»", "", f"_{resultado['resumen']}_", ""]
        if resultado["personas"]:
            for i, p in enumerate(resultado["personas"], start=1):
                bloques.append(linea(i, p))
                bloques.append("")
        else:
            bloques += ["Sin nombres esta vez.", ""]
        if resultado["errores"]:
            bloques.append("Fuentes que no respondieron: " + ", ".join(
                f"{e['fuente']} ({e['motivo'][:90]})" for e in resultado["errores"]
            ))
            bloques.append("")
        if resultado["emisores"]:
            bloques.append("Organizaciones que aparecen en filings: " + ", ".join(resultado["emisores"][:6]))
            bloques.append("")
        print(f"  -> {resultado['total']} personas", file=sys.stderr)
        for i, p in enumerate(resultado["personas"], start=1):
            print(f"  {i}. {p['nombre']} | {p['cargo']} | {p['organizacion']} | {p['perfil'] or 'sin perfil'}")

    SALIDA.write_text("\n".join(bloques), encoding="utf-8")
    print(f"\nEscrito {SALIDA.relative_to(RAIZ)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
