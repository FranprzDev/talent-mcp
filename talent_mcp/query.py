"""Turn a plain-language request into something the sources can answer.

A query like "power transformer experts in Brazil" carries three different
things: the topic (power transformer), a constraint (Brazil) and an implied
role (experts). Each leg of the search uses a different piece, so they are
separated here once instead of being re-guessed in every source.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

# Words that carry no signal for matching: articles, prepositions, and the
# generic vocabulary of a people search ("gente", "experts", "profiles").
STOPWORDS = {
    # es
    "de", "del", "la", "las", "el", "los", "y", "o", "u", "en", "para", "por",
    "con", "sin", "que", "un", "una", "unos", "unas", "al", "se", "su", "sus",
    "como", "mas", "sobre", "entre", "desde", "hasta", "gente", "personas",
    "persona", "expertos", "expertas", "experto", "experta", "especialistas",
    "especialista", "profesionales", "profesional", "buscar", "busco", "quiero",
    "necesito", "tipo", "tipos", "alguien", "quien", "quienes", "donde",
    "trabaja", "trabajan", "trabajan", "trabajando", "gerente", "jefe",
    # en
    "the", "of", "and", "for", "with", "who", "that", "in", "on", "at", "to",
    "people", "person", "someone", "experts", "expert", "specialists",
    "specialist", "professionals", "professional", "find", "looking", "want",
    "need", "works", "working", "based", "from", "list",
    # pt
    "da", "do", "das", "dos", "e", "em", "para", "com", "sem", "que", "um",
    "uma", "pessoas", "pessoa", "especialistas", "especialista",
}

# Country names a person would actually type, per ISO-3166 alpha-2 code.
# The English name is also what Crossref wants for `query.affiliation`.
COUNTRIES: dict[str, tuple[str, tuple[str, ...]]] = {
    "AR": ("Argentina", ("argentina", "argentine", "argentino", "argentinos", "argentina.")),
    "BO": ("Bolivia", ("bolivia", "boliviano")),
    "BR": ("Brazil", ("brasil", "brazil", "brazilian", "brasileiro", "brasileira", "brasileños")),
    "CA": ("Canada", ("canada", "canadiense", "canadian")),
    "CH": ("Switzerland", ("suiza", "switzerland", "swiss", "schweiz", "suisse")),
    "CL": ("Chile", ("chile", "chileno", "chilena", "chilean")),
    "CN": ("China", ("china", "chino", "chinese")),
    "CO": ("Colombia", ("colombia", "colombiano", "colombian")),
    "DE": ("Germany", ("alemania", "germany", "german", "alemán", "aleman", "deutschland")),
    "EC": ("Ecuador", ("ecuador", "ecuatoriano")),
    "ES": ("Spain", ("espana", "españa", "spain", "spanish", "español", "espanol")),
    "FR": ("France", ("francia", "france", "french", "francés", "frances")),
    "GB": ("United Kingdom", ("reino unido", "united kingdom", "uk", "britain", "british", "inglaterra", "england")),
    "IN": ("India", ("india", "indio", "indian")),
    "IT": ("Italy", ("italia", "italy", "italian", "italiano")),
    "JP": ("Japan", ("japon", "japón", "japan", "japanese", "japonés", "japones")),
    "MX": ("Mexico", ("mexico", "méxico", "mexican", "mexicano")),
    "NL": ("Netherlands", ("paises bajos", "países bajos", "netherlands", "dutch", "holanda")),
    "PE": ("Peru", ("peru", "perú", "peruano", "peruvian")),
    "PL": ("Poland", ("polonia", "poland", "polish")),
    "PT": ("Portugal", ("portugal", "portugues", "portugués", "portuguese")),
    "PY": ("Paraguay", ("paraguay", "paraguayo")),
    "RU": ("Russia", ("rusia", "russia", "russian", "ruso")),
    "SE": ("Sweden", ("suecia", "sweden", "swedish")),
    "TR": ("Turkey", ("turquia", "turquía", "turkey", "turkish", "turco")),
    "US": ("United States", ("estados unidos", "united states", "usa", "u.s.", "eeuu", "ee.uu.", "american", "americano", "norteamerica")),
    "UY": ("Uruguay", ("uruguay", "uruguayo")),
    "VE": ("Venezuela", ("venezuela", "venezolano")),
    "ZA": ("South Africa", ("sudafrica", "sudáfrica", "south africa")),
}

# Money and company vocabulary: a query that uses it is asking about who runs
# or finances organizations, so the SEC filings leg is worth running.
FINANCE_HINTS = {
    "debt", "deuda", "capital", "markets", "market", "securitization",
    "securitisation", "securities", "abs", "rmbs", "cmbs", "fund", "funds",
    "fondo", "investment", "investor", "bank", "banking", "banco", "financing",
    "loan", "credit", "equity", "ipo", "acquisition", "merger", "deal", "deals",
    "estructura", "estructuran", "estructurador", "structured", "structuring",
    "reit", "underwriter", "underwriting", "ceo", "cfo", "founder", "executive",
    "director", "board", "leadership", "management",
}

# A query that names one of these is asking for people who build things, so the
# GitHub leg is worth spending a request on.
ENGINEERING_HINTS = {
    "engineer", "engineers", "engineering", "ingeniero", "ingenieros", "ingenieria",
    "ingeniería", "developer", "developers", "dev", "devs", "programmer",
    "programador", "programadores", "software", "backend", "frontend", "fullstack",
    "full-stack", "devops", "sre", "architect", "arquitecto",
}


def strip_accents(text: str) -> str:
    text = unicodedata.normalize("NFKD", text or "")
    return text.encode("ascii", "ignore").decode()


def normalize(text: str) -> str:
    """Lowercase, accent-free, punctuation-free, single-spaced."""
    text = strip_accents(text)
    text = re.sub(r"[^a-zA-Z0-9 ]+", " ", text)
    return re.sub(r"\s+", " ", text).strip().lower()


def singular(word: str) -> str:
    """Cheap plural folding: transformers -> transformer, companies -> company."""
    if len(word) > 4 and word.endswith("ies"):
        return word[:-3] + "y"
    if len(word) > 4 and word.endswith("es") and not word.endswith("ses"):
        return word[:-2]
    if len(word) > 3 and word.endswith("s") and not word.endswith("ss"):
        return word[:-1]
    return word


def words(text: str) -> list[str]:
    return [singular(w) for w in normalize(text).split() if len(w) > 2 and w not in STOPWORDS]


# Phrases that contain a country name without naming that country. "New
# Mexico" is the one that shows up in affiliations: a US national laboratory in
# Albuquerque is not a Mexican institution.
COUNTRY_FALSE_FRIENDS = ("new mexico",)


def _country_words(text: str) -> str:
    """Normalized text with the phrases that only look like a country removed."""
    flat = normalize(text)
    for phrase in COUNTRY_FALSE_FRIENDS:
        flat = re.sub(r"(?<![a-z])" + re.escape(phrase) + r"(?![a-z])", " ", flat)
    return f" {flat} "


def country_from_text(text: str) -> str | None:
    """The country whose name appears as whole words in the text, if any.

    Whole words matter: a substring test reads "New Mexico" as Mexico and
    "Argentine" as Argentina only by accident. The name of the country and the
    aliases a person would type are both accepted, in any of the languages the
    table carries.
    """
    padded = _country_words(text)
    for code, (english, aliases) in COUNTRIES.items():
        for alias in (english, *aliases):
            needle = normalize(alias)
            if needle and re.search(r"(?<![a-z])" + re.escape(needle) + r"(?![a-z])", padded):
                return code
    return None


def detect_country(text: str) -> str | None:
    """First country named in the text, as an ISO alpha-2 code."""
    return country_from_text(text)


def country_name(code: str | None) -> str:
    if not code:
        return ""
    return COUNTRIES.get(code, ("", ()))[0]


@dataclass
class Query:
    """What the caller asked for, split into the parts each source can use."""

    text: str
    terms: str = ""
    keywords: list[str] = field(default_factory=list)
    core_keywords: list[str] = field(default_factory=list)
    core_phrase: list[str] = field(default_factory=list)
    phrases: list[str] = field(default_factory=list)
    country: str | None = None
    roles: set[str] = field(default_factory=set)
    wants_engineers: bool = False
    wants_organizations: bool = False

    @property
    def source_text(self) -> str:
        """The text to send to English-language sources."""
        return self.terms or self.text

    @property
    def country_name(self) -> str:
        return country_name(self.country)


def parse(text: str, terms: str = "", country: str | None = None) -> Query:
    """Build a Query. An explicit `country` (ISO code) wins over a named one."""
    both = f"{text} {terms}".strip()
    found = (country or detect_country(both) or "").upper() or None
    # The sources index the English terms when they are given; the original
    # wording only decides the country and whether the query is about people who
    # build things or about organizations.
    subject = terms or text
    country_words: set[str] = set()
    for _code, (english, aliases) in COUNTRIES.items():
        country_words |= {normalize(english)} | {normalize(alias) for alias in aliases}
    keywords: list[str] = []
    for word in words(subject):
        if word in country_words or word in keywords:
            continue
        keywords.append(word)
    tokens = normalize(subject).split()
    phrases = [
        " ".join(pair)
        for pair in zip(tokens, tokens[1:])
        if len(pair[0]) > 2 and len(pair[1]) > 2 and pair[0] not in STOPWORDS and pair[1] not in STOPWORDS
    ]
    tokens_all = set(normalize(both).split())
    # The role the query asks for ("engineers", "founders", "CEOs"), folded to
    # the form the candidate text is compared in.
    roles = {
        word
        for word in tokens_all | set(words(both))
        if word in ENGINEERING_HINTS or word in FINANCE_HINTS
    }
    return Query(
        text=text,
        terms=terms,
        keywords=keywords,
        core_keywords=list(keywords),
        core_phrase=keywords[:2],
        phrases=phrases,
        country=found,
        roles=roles,
        wants_engineers=bool(ENGINEERING_HINTS & tokens_all),
        wants_organizations=bool(FINANCE_HINTS & tokens_all),
    )
