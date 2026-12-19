"""Tests sin red: cada fuente se reemplaza por un stub.

    python3 -m unittest discover -s tests -v
"""

from __future__ import annotations

import json
import pathlib
import subprocess
import sys
import unittest

RAIZ = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

from talent_mcp import fuentes, herramientas  # noqa: E402
from talent_mcp.fuentes import FuenteError  # noqa: E402


def aparicion(nombre, organizacion="", fuente="Crossref", url="https://doi.org/10.1/x", trabajo="Paper"):
    return {
        "nombre": nombre,
        "organizacion": organizacion,
        "trabajo": trabajo,
        "anio": 2021,
        "url": url,
        "fuente": fuente,
        "orcid": "",
    }


class Base(unittest.TestCase):
    def setUp(self):
        self._originales = {
            "crossref_autores": fuentes.crossref_autores,
            "openalex_autores": fuentes.openalex_autores,
            "semanticscholar_autores": fuentes.semanticscholar_autores,
            "edgar_buscar": fuentes.edgar_buscar,
            "orcid_buscar": fuentes.orcid_buscar,
            "wikidata_buscar": fuentes.wikidata_buscar,
            "perfiles": fuentes.perfiles,
        }

    def tearDown(self):
        for nombre, funcion in self._originales.items():
            setattr(fuentes, nombre, funcion)


class TestScoring(Base):
    def test_niveles(self):
        self.assertEqual(herramientas.nivel_evidencia(2, True), "alta")
        self.assertEqual(herramientas.nivel_evidencia(1, True), "media")
        self.assertEqual(herramientas.nivel_evidencia(1, False), "baja")
        self.assertEqual(herramientas.nivel_evidencia(0, True), "sin-verificar")

    def test_normalizar(self):
        self.assertEqual(herramientas.normalizar("José  P. Núñez"), "jose p nunez")
        self.assertEqual(herramientas.palabras("experto en transformadores de potencia"),
                         ["experto", "transformadores", "potencia"])


class TestBuscarAutores(Base):
    def test_agrupa_y_sube_evidencia(self):
        fuentes.crossref_autores = lambda q, limite=10, desde=None, campo="bibliographic": [
            aparicion("Ana Pérez", "Universidad Nacional", "Crossref"),
            aparicion("Otro Nombre", "", "Crossref", "https://doi.org/10.1/y"),
        ]
        fuentes.openalex_autores = lambda q, limite=10: [
            {"nombre": "Ana Perez", "organizacion": "Universidad Nacional", "pais": "AR",
             "url": "https://openalex.org/A1", "fuente": "OpenAlex", "trabajos": 12}
        ]
        fuentes.semanticscholar_autores = lambda q, limite=10: []

        salida = herramientas.buscar_autores("transformadores", limite=5)
        self.assertEqual(salida["total"], 2)
        ana = [p for p in salida["personas"] if "P" in p["nombre"]][0]
        self.assertEqual(ana["nivel_evidencia"], "alta")
        self.assertEqual(len(ana["fuentes"]), 2)
        self.assertEqual(salida["errores"], [])

    def test_fuente_caida_no_rompe(self):
        fuentes.crossref_autores = lambda q, limite=10, desde=None, campo="bibliographic": [aparicion("Ana Pérez", "UN")]
        fuentes.openalex_autores = lambda q, limite=10: (_ for _ in ()).throw(
            FuenteError("OpenAlex", "presupuesto diario agotado")
        )
        fuentes.semanticscholar_autores = lambda q, limite=10: (_ for _ in ()).throw(
            FuenteError("Semantic Scholar", "HTTP 429")
        )

        salida = herramientas.buscar_autores("transformadores")
        self.assertEqual(salida["total"], 1)
        motivos = {e["fuente"] for e in salida["errores"]}
        self.assertEqual(motivos, {"OpenAlex", "Semantic Scholar"})


class TestDeals(Base):
    def test_emisores_unicos(self):
        fuentes.edgar_buscar = lambda q, formularios=None, limite=10: [
            {"presenta": "Aligned Data Centers Issuer LLC (CIK 1)", "formulario": "ABS-15G",
             "fecha": "2026-06-23", "url": "https://sec.gov/a"},
            {"presenta": "Aligned Data Centers Issuer LLC (CIK 1)", "formulario": "ABS-15G",
             "fecha": "2026-07-27", "url": "https://sec.gov/b"},
            {"presenta": "QTS Issuer ABS II LLC (CIK 2)", "formulario": "ABS-15G",
             "fecha": "2026-09-22", "url": "https://sec.gov/c"},
        ]
        salida = herramientas.buscar_deals("data center", ["ABS-15G"], 5)
        self.assertEqual(salida["total"], 3)
        self.assertEqual(len(salida["emisores"]), 2)
        self.assertTrue(all(d["url"].startswith("https://") for d in salida["deals"]))


class TestComites(Base):
    def test_encuentra_iec_para_transformadores(self):
        salida = herramientas.buscar_comites("experto en transformadores de potencia")
        ids = [f["id"] for f in salida["fuentes"]]
        self.assertIn("iec-tc14", ids)
        for fuente in salida["fuentes"]:
            self.assertTrue(fuente["url"].startswith("https://"))
            self.assertTrue(fuente["como_se_consulta"])

    def test_sin_coincidencias_devuelve_vacio(self):
        salida = herramientas.buscar_comites("astronomía de galaxias lejanas")
        self.assertEqual(salida["total"], 0)


class TestVerificar(Base):
    def test_dos_fuentes_con_organizacion_es_alta(self):
        fuentes.wikidata_buscar = lambda n, limite=5: []
        fuentes.orcid_buscar = lambda n, limite=5: [
            {"nombre": "Stefan Tenbohlen", "organizacion": "University of Stuttgart",
             "url": "https://orcid.org/0000-0001", "fuente": "ORCID"}
        ]
        fuentes.crossref_autores = lambda q, limite=10, desde=None, campo="bibliographic": [
            aparicion("Stefan Tenbohlen", "University of Stuttgart", "Crossref")
        ]
        fuentes.edgar_buscar = lambda q, formularios=None, limite=10: []

        salida = herramientas.verificar_persona("Stefan Tenbohlen", "University of Stuttgart")
        self.assertEqual(salida["nivel_evidencia"], "alta")
        self.assertEqual(len(salida["coincidencias"]), 2)

    def test_sin_fuentes_queda_sin_verificar(self):
        fuentes.wikidata_buscar = lambda n, limite=5: []
        fuentes.orcid_buscar = lambda n, limite=5: []
        fuentes.crossref_autores = lambda q, limite=10, desde=None, campo="bibliographic": []
        fuentes.edgar_buscar = lambda q, formularios=None, limite=10: []

        salida = herramientas.verificar_persona("Nombre Inventado")
        self.assertEqual(salida["nivel_evidencia"], "sin-verificar")
        self.assertEqual(salida["coincidencias"], [])


class TestBuscarPersonas(Base):
    def test_lista_corta_con_perfil(self):
        fuentes.perfiles = lambda consulta, limite=10, motor=None: [
            {"nombre": "Ana Pérez", "cargo": "Head of Capital Markets", "organizacion": "ACME",
             "titulo": "Ana Pérez - Head of Capital Markets - ACME - LinkedIn",
             "url": "https://www.linkedin.com/in/ana-perez", "snippet": "", "fuente": "Buscador"}
        ]
        fuentes.crossref_autores = lambda q, limite=10, desde=None, campo="bibliographic": []
        fuentes.openalex_autores = lambda q, limite=10: []
        fuentes.semanticscholar_autores = lambda q, limite=10: []
        fuentes.edgar_buscar = lambda q, formularios=None, limite=10: []
        try:
            salida = herramientas.buscar_personas("deuda para data centers", limite=5)
        finally:
            fuentes.perfiles = self._originales["perfiles"]
        self.assertEqual(salida["total"], 1)
        persona = salida["personas"][0]
        self.assertEqual(persona["nombre"], "Ana Pérez")
        self.assertEqual(persona["perfil"], "https://www.linkedin.com/in/ana-perez")
        self.assertIn("deuda para data centers", persona["por_que"])

    def test_si_el_buscador_bloquea_sigue_con_papers(self):
        fuentes.perfiles = lambda consulta, limite=10, motor=None: (_ for _ in ()).throw(
            FuenteError("DuckDuckGo", "HTTP 403: bloquea servidores")
        )
        fuentes.crossref_autores = lambda q, limite=10, desde=None, campo="bibliographic": [
            aparicion("Stefan Tenbohlen", "University of Stuttgart")
        ]
        fuentes.openalex_autores = lambda q, limite=10: []
        fuentes.semanticscholar_autores = lambda q, limite=10: []
        fuentes.edgar_buscar = lambda q, formularios=None, limite=10: []
        try:
            salida = herramientas.buscar_personas("transformadores", limite=5)
        finally:
            fuentes.perfiles = self._originales["perfiles"]
        self.assertEqual(salida["total"], 1)
        self.assertEqual(salida["personas"][0]["nombre"], "Stefan Tenbohlen")
        self.assertTrue(any("DuckDuckGo" in e["fuente"] for e in salida["errores"]))


class TestProtocolo(unittest.TestCase):
    def test_handshake_y_lista(self):
        entradas = [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize",
             "params": {"protocolVersion": "2024-11-05", "capabilities": {},
                        "clientInfo": {"name": "test", "version": "0"}}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
        ]
        proceso = subprocess.run(
            [sys.executable, "-m", "talent_mcp"],
            input="\n".join(json.dumps(e) for e in entradas) + "\n",
            capture_output=True, text=True, timeout=60, cwd=str(RAIZ),
        )
        lineas = [json.loads(l) for l in proceso.stdout.splitlines() if l.strip()]
        self.assertEqual(lineas[0]["result"]["serverInfo"]["name"], "talent-mcp")
        nombres = [t["name"] for t in lineas[1]["result"]["tools"]]
        self.assertEqual(
            nombres,
            ["buscar_autores", "buscar_deals", "buscar_comites", "verificar_persona",
             "buscar_personas", "buscar_perfiles"],
        )
        for herramienta in lineas[1]["result"]["tools"]:
            self.assertIn("inputSchema", herramienta)
            self.assertTrue(herramienta["description"])


if __name__ == "__main__":
    unittest.main()
