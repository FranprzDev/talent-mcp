"""Tests without network: every source is replaced by a stub.

    python3 -m unittest discover -s tests -v
"""

from __future__ import annotations

import json
import pathlib
import subprocess
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from talent_mcp import query, scoring, server, sources, tools  # noqa: E402
from talent_mcp.scoring import Candidate  # noqa: E402
from talent_mcp.sources import SourceError  # noqa: E402


class Base(unittest.TestCase):
    """Restores every patched source after each test."""

    def setUp(self):
        self._original = {
            "openalex_work_authors": sources.openalex_work_authors,
            "crossref_authors": sources.crossref_authors,
            "semanticscholar_authors": sources.semanticscholar_authors,
            "edgar_search": sources.edgar_search,
            "edgar_signatories": sources.edgar_signatories,
            "wikidata_search": sources.wikidata_search,
            "wikidata_company_ids": sources.wikidata_company_ids,
            "wikidata_people_at_companies": sources.wikidata_people_at_companies,
            "orcid_search": sources.orcid_search,
            "github_users": sources.github_users,
            "linkedin_profiles": sources.linkedin_profiles,
        }

    def tearDown(self):
        for name, function in self._original.items():
            setattr(sources, name, function)


class TestQuery(Base):
    def test_country_from_spanish_name(self):
        self.assertEqual(query.parse("expertos en transformadores en Brasil").country, "BR")
        self.assertEqual(query.parse("ingenieros de IA en fintech argentina").country, "AR")
        self.assertIsNone(query.parse("people who structured data center debt").country)

    def test_explicit_country_wins(self):
        self.assertEqual(query.parse("transformadores en Brasil", country="UY").country, "UY")

    def test_keywords_come_from_english_terms(self):
        q = query.parse("expertos en transformadores en Brasil", "power transformer ageing Brazil")
        # The country name is a filter, not a keyword, and the Spanish wording is
        # only used to understand the request.
        self.assertEqual(q.keywords, ["power", "transformer", "ageing"])
        self.assertEqual(q.core_phrase, ["power", "transformer"])

    def test_leg_switches(self):
        engineers = query.parse("ingenieros de IA en fintech argentina", "machine learning fintech Argentina")
        self.assertTrue(engineers.wants_engineers)
        self.assertFalse(engineers.wants_organizations)
        money = query.parse("gente que estructura deuda para data centers", "data center securitization")
        self.assertTrue(money.wants_organizations)
        self.assertFalse(money.wants_engineers)

    def test_country_is_read_as_whole_words(self):
        self.assertIsNone(query.country_from_text("Sandia National Laboratories Albuquerque, New Mexico"))
        self.assertIsNone(query.country_from_text("New Mexico State University"))
        self.assertEqual(query.country_from_text("Banco de Mexico, Mexico City"), "MX")
        self.assertEqual(query.country_from_text("Universidad de Chile, Santiago"), "CL")
        self.assertEqual(query.detect_country("power transformer ageing Brazil"), "BR")

    def test_normalize_and_singular(self):
        self.assertEqual(query.normalize("José  P. Núñez"), "jose p nunez")
        self.assertEqual(query.singular("transformers"), "transformer")
        self.assertEqual(query.singular("companies"), "company")


class TestScoring(Base):
    def test_evidence_levels(self):
        high = Candidate(name="A B", organization="X", sources=[{"kind": "a"}, {"kind": "b"}])
        medium = Candidate(name="A B", organization="X", sources=[{"kind": "a"}])
        low = Candidate(name="A B", sources=[{"kind": "a"}])
        none = Candidate(name="A B")
        self.assertEqual(high.evidence, "high")
        self.assertEqual(medium.evidence, "medium")
        self.assertEqual(low.evidence, "low")
        self.assertEqual(none.evidence, "unverified")

    def test_merges_abbreviated_byline(self):
        rows = [
            Candidate(name="Hermann Schau", organization="TU Ilmenau", sources=[{"kind": "OpenAlex", "url": "u1"}]),
            Candidate(name="H. Schau", organization="TU Ilmenau", sources=[{"kind": "Crossref", "url": "u2"}]),
        ]
        merged = scoring.merge(rows)
        self.assertEqual(len(merged), 1)
        self.assertEqual(merged[0].name, "Hermann Schau")
        self.assertEqual(len(merged[0].sources), 2)
        self.assertEqual(merged[0].evidence, "high")

    def test_merges_the_same_person_described_by_two_sources(self):
        openalex = Candidate(
            name="Carolina F. Cubillos",
            organization="Universidad de Antofagasta; Centre for Biotechnology and Bioengineering",
            topics=["Lithium extraction from brine"],
            sources=[{"kind": "OpenAlex", "url": "https://doi.org/10.1/abc"}],
        )
        crossref = Candidate(
            name="Carolina F. Cubillos",
            organization="Laboratorio de Complejidad Microbiana, Universidad de Antofagasta, Chile",
            topics=["Lithium extraction from brine"],
            sources=[{"kind": "Crossref", "url": "https://doi.org/10.1/abc"}],
        )
        merged = scoring.merge([openalex, crossref])
        self.assertEqual(len(merged), 1)
        self.assertEqual(len(merged[0].sources), 2)

    def test_does_not_merge_namesakes_at_different_companies(self):
        rows = [
            Candidate(name="J. Silva", organization="Universidade de São Paulo"),
            Candidate(name="Joao Silva", organization="Siemens Energy"),
        ]
        self.assertEqual(len(scoring.merge(rows)), 2)

    def test_diversify_caps_one_organization(self):
        ranked = [
            Candidate(name=f"Person {i}", organization="Maschinenfabrik Reinhausen", score=1.0 - i / 10)
            for i in range(5)
        ] + [Candidate(name="Other Person", organization="Netze Duisburg", score=0.5)]
        chosen, dropped = scoring.diversify(ranked, limit=4, max_per_org=2)
        self.assertEqual(sum(1 for c in chosen if c.organization == "Maschinenfabrik Reinhausen"), 2)
        self.assertEqual(len(dropped), 3)

    def test_literature_must_touch_the_subject(self):
        q = query.parse("gente que estructura deuda para data centers", "data center asset backed securities")
        off_topic = Candidate(
            name="Andreas Jobst",
            organization="International Monetary Fund",
            topics=["The Economics of Islamic Finance and Securitization"],
            via="literature",
        )
        on_topic = Candidate(
            name="Rachel Stack",
            organization="Cologix",
            topics=["Data center securitization: a survey"],
            via="literature",
        )
        scoring.score_candidate(off_topic, q, set())
        scoring.score_candidate(on_topic, q, set())
        self.assertFalse(scoring.is_worth_showing(off_topic, q, set()))
        self.assertTrue(scoring.is_worth_showing(on_topic, q, set()))

    def test_anchor_keeps_an_executive_who_never_says_the_subject(self):
        q = query.parse("gente que estructura deuda para data centers", "data center asset backed securities")
        executive = Candidate(
            name="Rachel Stack",
            title="Chief Financial Officer",
            organization="Cologix",
            via="filings",
        )
        scoring.score_candidate(executive, q, scoring._org_tokens("Cologix US"))
        self.assertTrue(scoring.is_worth_showing(executive, q, scoring._org_tokens("Cologix US")))


class TestSourceParsing(Base):
    def test_clean_company_name(self):
        self.assertEqual(sources.clean_company_name("EQUINIX INC  (EQIX)  (CIK 0001101239)"), "EQUINIX")
        self.assertEqual(sources.clean_company_name("Digital Realty Trust, Inc.  (DLR)"), "Digital Realty")

    def test_signature_block_with_interleaved_columns(self):
        text = (
            "IN WITNESS WHEREOF the parties have executed this Agreement. "
            "By: /s/ David Dunn By: /s/ Ankur Chatterjee "
            "Name: David Dunn Name: Ankur Chatterjee Title: COO Title: Chief Operating Officer "
            "Date: 12/9/2024"
        )
        self.assertEqual(
            sources._signature_pairs(text),
            [("David Dunn", "COO"), ("Ankur Chatterjee", "Chief Operating Officer")],
        )

    def test_signature_block_ignores_the_auditor(self):
        text = (
            "SIGNATURES Pursuant to the requirements of the Securities Exchange Act of 1934, "
            "the reporting entity has duly caused this report to be signed on its behalf by the "
            "undersigned hereunto duly authorized. Cologix US, Inc. By: /s/ Deloitte & Touche LLP "
            "By: /s/ Rachel Stack Name: Rachel Stack Title: Chief Financial Officer EX-99.1 2 d1.htm"
        )
        pairs = sources._signature_pairs(text)
        self.assertIn(("Rachel Stack", "Chief Financial Officer"), pairs)
        self.assertFalse(any("Deloitte" in name for name, _ in pairs))

    def test_public_profile_title_is_split(self):
        sources.web_search = lambda query_text, limit, engine=None: [
            {
                "title": "Ana Gómez - Head of Capital Markets - Stonepeak | LinkedIn",
                "url": "https://www.linkedin.com/in/ana-gomez-123?trk=x",
                "snippet": "",
            }
        ]
        try:
            rows = sources.linkedin_profiles("capital markets data center", 5)
        finally:
            del sources.web_search
        self.assertEqual(rows[0]["name"], "Ana Gómez")
        self.assertEqual(rows[0]["title"], "Head of Capital Markets")
        self.assertEqual(rows[0]["organization"], "Stonepeak")
        self.assertEqual(rows[0]["url"], "https://www.linkedin.com/in/ana-gomez-123")

    def test_search_engine_failure_is_an_error_not_an_empty_name(self):
        def blocked(query_text, limit, engine=None):
            raise SourceError("DuckDuckGo", "HTTP 403")

        sources.web_search = blocked
        try:
            result = tools.search_profiles("data center debt", 5)
        finally:
            del sources.web_search
        self.assertEqual(result["total"], 0)
        self.assertEqual(result["errors"][0]["source"], "DuckDuckGo")


class TestSearchPeople(Base):
    def stub_sources(self, literature=(), signatories=(), executives=(), engineers=(), profiles=()):
        sources.openalex_work_authors = lambda *a, **k: list(literature)
        sources.crossref_authors = lambda *a, **k: []
        sources.semanticscholar_authors = lambda *a, **k: []
        sources.edgar_search = lambda *a, **k: [
            {"filers": ["Cologix US"], "raw_filers": [], "form": "ABS-15G", "date": "2021-12-01", "location": "", "url": "https://www.sec.gov/Archives/edgar/data/1/2/x.htm"}
        ]
        sources.edgar_signatories = lambda filing: list(signatories)
        sources.wikidata_company_ids = lambda names: {"Cologix US": "Q1"}
        sources.wikidata_people_at_companies = lambda ids: list(executives)
        sources.github_users = lambda *a, **k: list(engineers)
        sources.linkedin_profiles = lambda *a, **k: list(profiles)

    def test_returns_people_with_evidence_and_no_duplicates(self):
        self.stub_sources(
            literature=[
                {
                    "name": "Leonardo T. B. Santos",
                    "organization": "Research Center of Electric Energy, Brazil",
                    "country": "BR",
                    "work": "Sustainable maintenance of power transformers using computational intelligence",
                    "url": "https://doi.org/10.1/x",
                    "source": "OpenAlex",
                },
                {
                    "name": "Leonardo T. B. Santos",
                    "organization": "Research Center of Electric Energy, Brazil",
                    "country": "BR",
                    "work": "Power transformer ageing",
                    "url": "https://doi.org/10.1/y",
                    "source": "OpenAlex",
                },
            ]
        )
        result = tools.search_people(
            "expertos en transformadores en Brasil", limit=5, terms="power transformer ageing Brazil"
        )
        self.assertEqual(result["total"], 1)
        self.assertEqual(result["people"][0]["name"], "Leonardo T. B. Santos")
        self.assertEqual(len(result["people"][0]["sources"]), 2)

    def test_off_topic_literature_is_dropped(self):
        self.stub_sources(
            literature=[
                {
                    "name": "Andreas A Jobst",
                    "organization": "International Monetary Fund",
                    "country": "US",
                    "work": "The Economics of Islamic Finance and Securitization",
                    "url": "https://doi.org/10.1/z",
                    "source": "OpenAlex",
                }
            ]
        )
        result = tools.search_people(
            "gente que estructura deuda para data centers",
            limit=5,
            terms="data center asset backed securities securitization",
        )
        self.assertEqual(result["total"], 0)
        self.assertIn("warning", result)

    def test_literature_outside_the_named_country_is_dropped(self):
        self.stub_sources(
            literature=[
                {
                    "name": "Chris Forsythe",
                    "organization": "Sandia National Laboratories Albuquerque, New Mexico",
                    "country": "",
                    "work": "User-Driven Product Data Manager System Design",
                    "url": "https://doi.org/10.1/nm",
                    "source": "OpenAlex",
                }
            ]
        )
        result = tools.search_people(
            "product managers at fintechs in Mexico",
            limit=5,
            terms="product manager fintech payments Mexico",
            country="MX",
        )
        self.assertEqual(result["total"], 0)
        self.assertIn("warning", result)

    def test_country_comes_from_the_affiliation_when_the_source_has_none(self):
        self.stub_sources()
        sources.crossref_authors = lambda *a, **k: [
            {
                "name": "Norman Toro",
                "organization": "Universidad de Chile, Santiago",
                "country": "",
                "work": "Lithium extraction from brine in the Salar de Atacama",
                "url": "https://doi.org/10.1/cl",
                "source": "Crossref",
            }
        ]
        result = tools.search_people(
            "expertos en litio en Chile",
            limit=5,
            terms="lithium extraction brine Chile",
            country="CL",
        )
        self.assertEqual(result["total"], 1)
        self.assertEqual(result["people"][0]["country"], "CL")

    def test_a_github_login_is_not_a_name(self):
        self.stub_sources(
            engineers=[
                {
                    "name": "Sergei Ivanov",
                    "login": "sergei-blockchain",
                    "organization": "",
                    "country": "AR",
                    "bio": "Solidity and blockchain developer",
                    "url": "https://github.com/sergei-blockchain",
                    "source": "GitHub",
                },
                {
                    "name": "sergei-blockchain",
                    "login": "sergei-blockchain",
                    "organization": "",
                    "country": "AR",
                    "bio": "Solidity and blockchain developer",
                    "url": "https://github.com/otro",
                    "source": "GitHub",
                },
            ]
        )
        result = tools.search_people(
            "blockchain developers in Argentina",
            limit=5,
            terms="blockchain solidity Argentina",
            country="AR",
        )
        names = [person["name"] for person in result["people"]]
        self.assertEqual(names, ["Sergei Ivanov"])

    def test_filings_leg_only_runs_for_money_queries(self):
        self.stub_sources()
        result = tools.search_people(
            "expertos en transformadores en Brasil", limit=5, terms="power transformer ageing Brazil"
        )
        self.assertNotIn("filings & executives", result["legs"])

    def test_signatory_is_attributed_to_the_filer(self):
        self.stub_sources(
            signatories=[
                {
                    "name": "Rachel Stack",
                    "title": "Chief Financial Officer",
                    "organization": "Cologix US",
                    "country": "",
                    "form": "ABS-15G",
                    "date": "2021-12-01",
                    "url": "https://www.sec.gov/Archives/edgar/data/1/2/x.htm",
                    "source": "SEC EDGAR",
                }
            ]
        )
        result = tools.search_people(
            "gente que estructura deuda para data centers",
            limit=5,
            terms="data center asset backed securities securitization",
        )
        person = result["people"][0]
        self.assertEqual(person["name"], "Rachel Stack")
        self.assertEqual(person["organization"], "Cologix US")
        self.assertIn("Chief Financial Officer", person["title"])

    def test_a_source_that_fails_is_reported_and_not_filled(self):
        def broken(*a, **k):
            raise SourceError("OpenAlex", "no budget left")

        self.stub_sources()
        sources.openalex_work_authors = broken
        result = tools.search_people("power transformer ageing", limit=5)
        self.assertEqual(result["total"], 0)
        self.assertTrue(any(error["source"] == "OpenAlex" for error in result["errors"]))


class TestVerifyPerson(Base):
    def test_two_sources_confirming_the_company_is_high(self):
        sources.wikidata_search = lambda name, limit=5, language="en": [
            {
                "name": name,
                "description": "businessperson, chief executive officer at Stonepeak",
                "id": "Q1",
                "url": "https://www.wikidata.org/wiki/Q1",
                "source": "Wikidata",
            }
        ]
        sources.orcid_search = lambda name, limit=5: [
            {"name": name, "organization": "Stonepeak", "url": "https://orcid.org/1", "source": "ORCID"}
        ]
        sources.crossref_authors = lambda *a, **k: []
        sources.edgar_search = lambda *a, **k: []
        result = tools.verify_person("Michael Dorrell", "Stonepeak")
        self.assertEqual(result["evidence"], "high")

    def test_identity_alone_is_low(self):
        sources.wikidata_search = lambda name, limit=5, language="en": [
            {
                "name": name,
                "description": "businessperson",
                "id": "Q1",
                "url": "https://www.wikidata.org/wiki/Q1",
                "source": "Wikidata",
            }
        ]
        sources.orcid_search = lambda name, limit=5: []
        sources.crossref_authors = lambda *a, **k: []
        sources.edgar_search = lambda *a, **k: []
        result = tools.verify_person("Michael Dorrell", "Stonepeak")
        self.assertEqual(result["evidence"], "low")


class TestServer(unittest.TestCase):
    def run_server(self, messages: list[dict]) -> list[dict]:
        payload = "\n".join(json.dumps(message) for message in messages) + "\n"
        process = subprocess.run(
            [sys.executable, "-m", "talent_mcp"],
            input=payload,
            capture_output=True,
            text=True,
            cwd=str(ROOT),
            timeout=60,
        )
        return [json.loads(line) for line in process.stdout.splitlines() if line.strip()]

    def test_handshake_and_tool_list(self):
        replies = self.run_server(
            [
                {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05"}},
                {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
            ]
        )
        self.assertEqual(replies[0]["result"]["serverInfo"]["name"], "talent-mcp")
        names = {tool["name"] for tool in replies[1]["result"]["tools"]}
        self.assertEqual(
            names,
            {
                "search_people",
                "search_authors",
                "search_deals",
                "search_registries",
                "verify_person",
                "search_profiles",
            },
        )

    def test_unknown_tool_is_an_error(self):
        replies = self.run_server(
            [
                {
                    "jsonrpc": "2.0",
                    "id": 3,
                    "method": "tools/call",
                    "params": {"name": "does_not_exist", "arguments": {}},
                }
            ]
        )
        self.assertEqual(replies[0]["error"]["code"], -32602)

    def test_catalog_is_served_without_network(self):
        reply = server.handle(
            {
                "jsonrpc": "2.0",
                "id": 4,
                "method": "tools/call",
                "params": {"name": "search_registries", "arguments": {"query": "power transformer", "limit": 3}},
            }
        )
        payload = json.loads(reply["result"]["content"][0]["text"])
        self.assertGreater(payload["total"], 0)


if __name__ == "__main__":
    unittest.main()
