"""Clients for the open sources. No keys, no dependencies.

Every function returns normalized rows. When a source fails it raises
SourceError with the reason, and the caller decides whether to continue with
the rest: a missing source never turns into a made-up name.
"""

from __future__ import annotations

import html as html_module
import json
import os
import pathlib
import re
import time
import urllib.error
import urllib.parse
import urllib.request

# SEC asks for a User-Agent with a contact address; the other sources only want
# to know who is calling. Set it once:  export TALENT_MCP_UA='talent-mcp/0.2 (you@example.com)'
UA = os.environ.get(
    "TALENT_MCP_UA", "talent-mcp/0.2 (+https://github.com/FranprzDev/talent-mcp)"
)
UA_HAS_EMAIL = "@" in UA
# OpenAlex gives a bigger daily budget to callers that identify themselves.
MAILTO = os.environ.get("TALENT_MCP_MAILTO") or (
    UA.split("(")[-1].rstrip(")").strip() if UA_HAS_EMAIL else ""
)
GITHUB_TOKEN = os.environ.get("TALENT_MCP_GITHUB_TOKEN", "")

CACHE_DIR = pathlib.Path(
    os.environ.get("TALENT_MCP_CACHE", pathlib.Path.home() / ".cache" / "talent-mcp")
)
CACHE_SECONDS = int(os.environ.get("TALENT_MCP_CACHE_SECONDS", "86400"))
NO_CACHE = os.environ.get("TALENT_MCP_NO_CACHE") == "1"
MIN_INTERVAL = float(os.environ.get("TALENT_MCP_MIN_INTERVAL", "1.0"))

_last_call: dict[str, float] = {}


class SourceError(Exception):
    """The source did not answer, or answered that it cannot serve this call."""

    def __init__(self, source: str, reason: str, url: str = ""):
        super().__init__(f"{source}: {reason}")
        self.source = source
        self.reason = reason
        self.url = url


def _wait_turn(host: str) -> None:
    """One call per second per host: no aggressive scraping."""
    now = time.monotonic()
    previous = _last_call.get(host, 0.0)
    missing = MIN_INTERVAL - (now - previous)
    if missing > 0:
        time.sleep(missing)
    _last_call[host] = time.monotonic()


def _cache_path(url: str) -> pathlib.Path:
    import hashlib

    return CACHE_DIR / (hashlib.sha256(url.encode()).hexdigest()[:32] + ".json")


def get_json(
    url: str,
    source: str,
    headers: dict | None = None,
    timeout: int = 25,
    accept: str = "application/json",
    ttl: int | None = None,
) -> dict:
    """GET with a disk cache, per-host rate limit and one retry on 429/5xx."""
    ttl = CACHE_SECONDS if ttl is None else ttl
    if not NO_CACHE:
        path = _cache_path(url)
        if path.exists() and time.time() - path.stat().st_mtime < ttl:
            try:
                return json.loads(path.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                pass

    host = urllib.parse.urlparse(url).netloc
    request = urllib.request.Request(
        url, headers={"User-Agent": UA, "Accept": accept, **(headers or {})}
    )

    last_error = ""
    for attempt in range(2):
        _wait_turn(host)
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                body = response.read().decode("utf-8", "replace")
            data = json.loads(body)
            if not NO_CACHE:
                CACHE_DIR.mkdir(parents=True, exist_ok=True)
                _cache_path(url).write_text(json.dumps(data), encoding="utf-8")
            return data
        except urllib.error.HTTPError as e:
            detail = e.read().decode("utf-8", "replace")[:300]
            last_error = f"HTTP {e.code}: {detail}"
            if e.code in (429, 500, 502, 503, 504) and attempt == 0:
                time.sleep(3)
                continue
            raise SourceError(source, last_error, url) from e
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as e:
            last_error = f"{type(e).__name__}: {e}"
            if attempt == 0:
                time.sleep(2)
                continue
            raise SourceError(source, last_error, url) from e
    raise SourceError(source, last_error or "no response", url)


def get_text(url: str, source: str, headers: dict | None = None, timeout: int = 25) -> str:
    """GET raw text (search engines return HTML, not JSON)."""
    host = urllib.parse.urlparse(url).netloc
    _wait_turn(host)
    request = urllib.request.Request(
        url, headers={"User-Agent": UA, "Accept": "text/html", **(headers or {})}
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        raise SourceError(source, f"HTTP {e.code}", url) from e
    except (urllib.error.URLError, TimeoutError) as e:
        raise SourceError(source, f"{type(e).__name__}: {e}", url) from e


def _clean_html(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", text or "")).strip()


# ---------------------------------------------------------------------------
# Literature: OpenAlex, Crossref, Semantic Scholar
# ---------------------------------------------------------------------------


def openalex_work_authors(
    query: str, country: str | None = None, limit: int = 20, per_page: int = 25
) -> list[dict]:
    """Authors of the works that answer the query, with the institution they list.

    Searching works (not author names) is what keeps the result on topic: a
    business professor whose name is a fuzzy match for the query does not show
    up, because their papers are not about the subject.
    """
    params = {
        "search": query,
        "per-page": str(max(1, min(per_page, 50))),
        "select": "id,doi,title,publication_year,authorships",
    }
    if country:
        params["filter"] = f"institutions.country_code:{country}"
    if MAILTO:
        params["mailto"] = MAILTO
    url = "https://api.openalex.org/works?" + urllib.parse.urlencode(params)
    data = get_json(url, "OpenAlex")
    notice = (data.get("meta") or {}).get("notice", "")
    if not data.get("results"):
        raise SourceError("OpenAlex", notice or "no results for this query", url)
    rows: list[dict] = []
    for work in data["results"]:
        title = work.get("title") or ""
        doi = (work.get("doi") or "").replace("https://doi.org/", "")
        link = f"https://doi.org/{doi}" if doi else work.get("id", "")
        for authorship in work.get("authorships") or []:
            author = authorship.get("author") or {}
            institutions = authorship.get("institutions") or []
            org = "; ".join(i.get("display_name", "") for i in institutions if i.get("display_name"))
            if not org:
                raw = (authorship.get("raw_affiliation_strings") or [""])[0]
                org = raw.strip()
            codes = authorship.get("countries") or []
            rows.append(
                {
                    "name": author.get("display_name", ""),
                    "organization": org,
                    "country": (codes[0] if codes else ""),
                    "orcid": (author.get("orcid") or "").replace("https://orcid.org/", ""),
                    "work": title,
                    "year": work.get("publication_year"),
                    "url": link,
                    "source": "OpenAlex",
                }
            )
            if len(rows) >= limit:
                return rows
    return rows


def crossref_authors(
    query: str,
    limit: int = 20,
    since: int | None = None,
    affiliation: str = "",
    author_mode: bool = False,
) -> list[dict]:
    """Authors of matching works, with the affiliation they declared."""
    params = {
        "query.author" if author_mode else "query.bibliographic": query,
        "rows": str(max(1, min(limit, 40))),
        "select": "DOI,title,author,container-title,issued,type",
    }
    if since:
        params["filter"] = f"from-pub-date:{int(since)}-01-01"
    if affiliation:
        params["query.affiliation"] = affiliation
    url = "https://api.crossref.org/works?" + urllib.parse.urlencode(params)
    data = get_json(url, "Crossref")
    rows = []
    for work in data.get("message", {}).get("items", []):
        title = (work.get("title") or [""])[0]
        doi = work.get("DOI", "")
        year = (work.get("issued", {}).get("date-parts") or [[None]])[0][0]
        journal = (work.get("container-title") or [""])[0]
        for author in work.get("author") or []:
            name = " ".join(x for x in [author.get("given"), author.get("family")] if x).strip()
            if not name:
                continue
            affiliation_rows = author.get("affiliation") or [{}]
            rows.append(
                {
                    "name": name,
                    "organization": ((affiliation_rows[0] or {}).get("name") or "").strip(),
                    "country": "",
                    "orcid": (author.get("ORCID") or "").replace("https://orcid.org/", ""),
                    "work": title,
                    "journal": journal,
                    "year": year,
                    "url": f"https://doi.org/{doi}" if doi else "",
                    "source": "Crossref",
                }
            )
    return rows


def semanticscholar_authors(query: str, limit: int = 10) -> list[dict]:
    """Authors of the papers Semantic Scholar returns for the query."""
    url = "https://api.semanticscholar.org/graph/v1/paper/search?" + urllib.parse.urlencode(
        {
            "query": query,
            "limit": str(max(1, min(limit, 20))),
            "fields": "title,authors,year,venue,externalIds",
        }
    )
    data = get_json(url, "Semantic Scholar", timeout=20)
    rows = []
    for paper in data.get("data", []):
        doi = (paper.get("externalIds") or {}).get("DOI", "")
        for author in paper.get("authors") or []:
            rows.append(
                {
                    "name": author.get("name", ""),
                    "organization": "",
                    "country": "",
                    "work": paper.get("title", ""),
                    "journal": paper.get("venue", ""),
                    "year": paper.get("year"),
                    "url": (
                        f"https://doi.org/{doi}"
                        if doi
                        else f"https://www.semanticscholar.org/paper/{paper.get('paperId', '')}"
                    ),
                    "source": "Semantic Scholar",
                }
            )
    return rows


# ---------------------------------------------------------------------------
# SEC EDGAR: who files, and about what
# ---------------------------------------------------------------------------


_LEGAL_SUFFIX = re.compile(
    r"[,\s]+(llc|l\.l\.c\.?|inc\.?|incorporated|corp\.?|corporation|co\.?|company|lp|l\.p\.?|llp|ltd\.?|limited|plc|s\.a\.?|n\.v\.?|b\.v\.?|ag|se|trust|reit|holdings?|group)$",
    re.I,
)
_TICKERS = re.compile(r"\s*\([A-Z0-9,.\-\s]+\)\s*$")


def clean_company_name(name: str) -> str:
    """'EQUINIX INC  (EQIX)  (CIK 0001101239)' -> 'EQUINIX'.

    EDGAR appends tickers and the CIK, and the legal suffix is noise when the
    name has to be matched against Wikidata: all of it comes off, in a loop,
    because a name can carry several of them.
    """
    name = re.sub(r"\s*\(CIK.*?\)\s*$", "", name or "", flags=re.I).strip()
    previous = None
    while previous != name:
        previous = name
        name = _TICKERS.sub("", name).strip()
        name = _LEGAL_SUFFIX.sub("", name).strip(" ,.")
    return name


def edgar_search(
    query: str, forms: list[str] | None = None, limit: int = 10
) -> list[dict]:
    """EDGAR full-text search: the filings that mention the query, and who filed them."""
    if not UA_HAS_EMAIL:
        raise SourceError(
            "SEC EDGAR",
            "the SEC requires a User-Agent with a contact email. Set "
            "TALENT_MCP_UA='talent-mcp/0.2 (you@example.com)' and try again.",
        )
    params = {"q": f'"{query}"' if " " in query else query}
    if forms:
        params["forms"] = ",".join(forms)
    url = "https://efts.sec.gov/LATEST/search-index?" + urllib.parse.urlencode(params)
    data = get_json(url, "SEC EDGAR", headers={"Accept": "application/json"})
    rows = []
    for hit in (data.get("hits", {}).get("hits") or [])[: max(1, limit)]:
        source = hit.get("_source", {})
        parts = (hit.get("_id", "") or "").split(":")
        adsh = parts[0] if parts else ""
        filename = parts[1] if len(parts) > 1 else ""
        cik = (source.get("ciks") or ["0"])[0].lstrip("0") or "0"
        link = (
            f"https://www.sec.gov/Archives/edgar/data/{cik}/{adsh.replace('-', '')}/{filename}"
            if adsh and filename
            else "https://efts.sec.gov/LATEST/search-index?" + urllib.parse.urlencode({"q": query})
        )
        filers = [clean_company_name(n) for n in (source.get("display_names") or [])]
        rows.append(
            {
                "filers": [n for n in filers if n],
                "raw_filers": source.get("display_names") or [],
                "form": source.get("form", ""),
                "date": source.get("file_date", ""),
                "location": ", ".join(source.get("biz_locations") or []),
                "url": link,
                "source": "SEC EDGAR",
            }
        )
    return rows


# A signature block reads: "By: /s/ Rachel Stack   Name: Rachel Stack   Title: Chief
# Financial Officer". The person who signs a filing is the officer accountable for
# the deal, and the SEC publishes the name and title in plain text. Two signers can
# interleave their columns, so names and titles are paired by order, not by distance.
_NAME_STOP = {"By", "Name", "Title", "Date", "Signature", "Its", "And", "Attest"}


def _person_name(raw: str) -> str:
    """Keep the capitalized run that is a person's name, drop trailing labels."""
    tokens = []
    for token in raw.split():
        if token in _NAME_STOP or not token[:1].isupper():
            break
        tokens.append(token)
        if len(tokens) == 4:
            break
    return " ".join(tokens)


_COMPANY_TOKENS = {
    "LLP", "LLC", "L", "INC", "INCORPORATED", "CORP", "CORPORATION", "LTD", "LIMITED",
    "PLC", "GMBH", "PC", "PA", "SA", "AG", "NV", "BV", "LP",
}
_TITLE_WORDS = {
    "Chief", "Director", "President", "Vice", "Senior", "Officer", "Secretary",
    "Treasurer", "SVP", "EVP", "VP", "General", "Head", "Manager", "Partner",
    "Founder", "Chairman", "Chair", "Counsel", "Controller", "Principal",
    "Financial", "Operating", "Executive", "Technology", "Technical", "Legal",
    "Accounting", "Revenue", "Marketing", "Administrative", "Strategy",
    "Information", "Compliance", "Risk", "Development", "Officer,",
}
_TITLE_CUT = re.compile(
    r"\s(?:POWER OF ATTORNEY|EX-?\d|EXHIBIT|We\b|The\b|Pursuant|Dated|Date\s*:)"
)


def _looks_like_person(name: str) -> bool:
    """An auditor signs too ("/s/ Deloitte & Touche LLP"): that is not a person."""
    if not name or "&" in name or any(char.isdigit() for char in name):
        return False
    tokens = name.replace(".", "").split()
    if not 2 <= len(tokens) <= 4:
        return False
    # Letter-spaced names ("J OSHUA A. M") are an artifact of the source HTML.
    if any(len(token) == 1 for token in tokens if token.isalpha()):
        return False
    return not any(token.upper() in _COMPANY_TOKENS for token in tokens)


def _clean_name(name: str) -> str:
    """Trim a name that swallowed the next column, and undo duplicated halves."""
    tokens = name.split()
    while tokens and tokens[-1] in _TITLE_WORDS:
        tokens.pop()
    tokens = tokens[:4]
    half = len(tokens) // 2
    if half and tokens[:half] == tokens[half:]:
        tokens = tokens[:half]
    return " ".join(tokens)


def _clean_title(title: str) -> str:
    return _TITLE_CUT.split(title)[0].strip(" ,.;")


def _signature_pairs(text: str) -> list[tuple[str, str]]:
    """Pair each signed name with the title printed for it.

    Signature blocks in a filing are tables flattened into one line, and two
    signers can interleave their columns ("By: /s/ A  By: /s/ B  Name: A  Name:
    B  Title: COO  Title: CEO"). Names and titles are therefore read as two
    ordered lists and paired by position; empty cells are skipped.
    """
    anchor = max(
        text.rfind("IN WITNESS WHEREOF"),
        text.rfind("SIGNATURES"),
        text.rfind("undersigned"),
    )
    if anchor < 0:
        anchor = text.find("/s/")
    if anchor < 0:
        return []
    block = text[anchor : anchor + 8000]
    names = [
        _clean_name(_person_name(match.group(1)))
        for match in re.finditer(r"/s/\s*([A-Z][\w.'\- ]{2,60})", block)
    ]
    names = [name for name in names if _looks_like_person(name)]
    titles = []
    for match in re.finditer(
        r"Title:\s*((?:(?!\s(?:Title|Name|Date)\s*:)[A-Za-z0-9 ,/&.'\-]){2,60})", block
    ):
        title = _clean_title(match.group(1).replace("&nbsp", " "))
        if title and title != "nbsp":
            titles.append(title)
    return [
        (name, titles[index] if index < len(titles) else "")
        for index, name in enumerate(names)
    ]


def _filing_documents(filing_url: str) -> list[str]:
    """The primary document of a filing first, then the document the search matched.

    EDGAR full-text search often points at an exhibit; the signature block lives
    in the main document.
    """
    base = filing_url.rsplit("/", 1)[0]
    try:
        index = get_json(base + "/index.json", "SEC EDGAR")
    except SourceError:
        return [filing_url]
    names = [
        item.get("name", "")
        for item in (index.get("directory") or {}).get("item") or []
        if item.get("name", "").lower().endswith((".htm", ".txt"))
    ]
    primary = [n for n in names if not re.search(r"ex[-_]?\d|exhibit", n, re.I)]
    ordered = [f"{base}/{n}" for n in primary[:1]]
    if filing_url not in ordered:
        ordered.append(filing_url)
    return ordered


def edgar_signatories(filing: dict, timeout: int = 30) -> list[dict]:
    """The people who signed one filing, with the title printed next to the name.

    Both the main document and the document the search matched are read: an 8-K
    cover carries the signature, an exhibit carries the officer's own report.
    """
    if not filing.get("url", "").startswith("https://www.sec.gov/Archives/"):
        return []
    organization = (filing.get("filers") or [""])[0]
    rows: list[dict] = []
    seen: set[str] = set()
    for document in _filing_documents(filing["url"]):
        try:
            raw = get_text(document, "SEC EDGAR", timeout=timeout)
        except SourceError:
            continue
        text = html_module.unescape(re.sub(r"<[^>]+>", " ", raw))
        text = re.sub(r"\s+", " ", text)
        # A contract exhibit is signed by every party in it, and the filer is not
        # the party: only a filing's own signature block ("the registrant has
        # caused this report to be signed ... by the undersigned") names its
        # officers.
        lowered = text.lower()
        if "undersigned" not in lowered and "registrant" not in lowered:
            continue
        for name, title in _signature_pairs(text):
            key = name.lower()
            if key in seen or any(key.startswith(other + " ") for other in seen):
                continue
            seen.add(key)
            rows.append(
                {
                    "name": name,
                    "title": title,
                    "organization": organization,
                    "country": "",
                    "form": filing.get("form", ""),
                    "date": filing.get("date", ""),
                    "url": document,
                    "source": "SEC EDGAR",
                }
            )
    return rows


# ---------------------------------------------------------------------------
# Wikidata: executives, and identity checks
# ---------------------------------------------------------------------------


def wikidata_search(name: str, limit: int = 5, language: str = "en") -> list[dict]:
    url = "https://www.wikidata.org/w/api.php?" + urllib.parse.urlencode(
        {
            "action": "wbsearchentities",
            "search": name,
            "language": language,
            "uselang": language,
            "format": "json",
            "limit": str(max(1, limit)),
            "type": "item",
        }
    )
    data = get_json(url, "Wikidata")
    return [
        {
            "name": row.get("label", ""),
            "description": row.get("description", ""),
            "id": row.get("id", ""),
            "url": f"https://www.wikidata.org/wiki/{row.get('id', '')}",
            "source": "Wikidata",
        }
        for row in data.get("search") or []
    ]


_COMPANY_WORDS = (
    "company", "business", "enterprise", "corporation", "reit", "investment",
    "firm", "real estate", "bank", "fund", "provider", "operator", "holding",
    "empresa", "compania", "sociedad", "fondo",
)


def wikidata_company_ids(names: list[str], limit_each: int = 3) -> dict[str, str]:
    """Resolve company names to Wikidata ids, keeping only company-like entities.

    Matching on the label alone is not enough ('Vantage' is also a car brand),
    so the entity description has to look like an organization.
    """
    resolved: dict[str, str] = {}
    for name in names:
        if not name:
            continue
        try:
            rows = wikidata_search(name, limit_each)
        except SourceError:
            continue
        for row in rows:
            description = (row.get("description") or "").lower()
            if any(word in description for word in _COMPANY_WORDS):
                resolved[name] = row["id"]
                break
    return resolved


def _sparql(query: str) -> list[dict]:
    url = "https://query.wikidata.org/sparql?" + urllib.parse.urlencode(
        {"query": query, "format": "json"}
    )
    data = get_json(
        url,
        "Wikidata",
        headers={"Accept": "application/sparql-results+json"},
        timeout=60,
    )
    return (data.get("results") or {}).get("bindings") or []


def wikidata_people_at_companies(qids: dict[str, str], limit: int = 40) -> list[dict]:
    """People Wikidata lists as employed by those companies, with their role there.

    The role has to be qualified by the same company: a person's positions are
    otherwise taken out of context, and a CFO of one company shows up as the CFO
    of the next one they worked for.
    """
    if not qids:
        return []
    values = " ".join(f"wd:{qid}" for qid in dict.fromkeys(qids.values()) if qid)
    query = f"""
SELECT ?companyLabel ?person ?personLabel ?positionLabel WHERE {{
  VALUES ?company {{ {values} }}
  ?person wdt:P108 ?company .
  OPTIONAL {{
    ?person p:P39 ?statement .
    ?statement ps:P39 ?position .
    ?statement pq:P108 ?company .
  }}
  SERVICE wikibase:label {{ bd:serviceParam wikibase:language "en,es". }}
}} LIMIT {max(1, min(limit, 200))}
"""
    rows = _sparql(query)
    by_person: dict[tuple[str, str], dict] = {}
    for row in rows:
        name = row.get("personLabel", {}).get("value", "")
        company = row.get("companyLabel", {}).get("value", "")
        position = row.get("positionLabel", {}).get("value", "")
        person_url = row.get("person", {}).get("value", "")
        if not name or not company:
            continue
        key = (name, company)
        entry = by_person.setdefault(
            key,
            {
                "name": name,
                "organization": company,
                "positions": [],
                "country": "",
                "url": person_url,
                "source": "Wikidata",
            },
        )
        if position and position not in entry["positions"]:
            entry["positions"].append(position)
    return list(by_person.values())


def orcid_search(name: str, limit: int = 5) -> list[dict]:
    parts = [p for p in name.replace(",", " ").split() if p]
    if not parts:
        return []
    query = " AND ".join(
        [f"given-names:{parts[0]}"] + ([f"family-name:{parts[-1]}"] if len(parts) > 1 else [])
    )
    url = "https://pub.orcid.org/v3.0/expanded-search/?" + urllib.parse.urlencode(
        {"q": query, "rows": str(max(1, limit))}
    )
    data = get_json(url, "ORCID", headers={"Accept": "application/json"})
    rows = []
    for row in data.get("expanded-result") or []:
        full = " ".join(x for x in [row.get("given-names"), row.get("family-names")] if x)
        rows.append(
            {
                "name": row.get("credit-name") or full,
                "organization": ", ".join(row.get("institution-name") or []),
                "url": f"https://orcid.org/{row.get('orcid-id')}",
                "source": "ORCID",
            }
        )
    return rows


# ---------------------------------------------------------------------------
# GitHub: engineers with a public profile
# ---------------------------------------------------------------------------


def github_users(
    keywords: str, location: str = "", limit: int = 8, fetch_details: bool = True
) -> list[dict]:
    """GitHub users whose profile matches the keywords and the location.

    GitHub is the only free source here where an engineer shows up with the
    company they work for and what they work on, so it carries the engineering
    side of a search.
    """
    terms = " ".join(w for w in keywords.split() if w)
    query = terms
    if location:
        query = f"{query} location:{location}".strip()
    url = "https://api.github.com/search/users?" + urllib.parse.urlencode(
        {"q": query, "per_page": str(max(1, min(limit, 20)))}
    )
    headers = {"Accept": "application/vnd.github+json"}
    if GITHUB_TOKEN:
        headers["Authorization"] = f"Bearer {GITHUB_TOKEN}"
    data = get_json(url, "GitHub", headers=headers, timeout=20)
    rows = []
    for item in data.get("items") or []:
        login = item.get("login", "")
        if not login:
            continue
        row = {
            "name": login,
            "login": login,
            "organization": "",
            "country": "",
            "bio": "",
            "location": "",
            "url": item.get("html_url", ""),
            "source": "GitHub",
        }
        if fetch_details:
            try:
                detail = github_user(login)
            except SourceError:
                detail = {}
            row.update(
                {
                    "name": detail.get("name") or login,
                    "organization": clean_company_name(detail.get("company") or ""),
                    "location": detail.get("location") or "",
                    "bio": " ".join((detail.get("bio") or "").split()),
                    "url": detail.get("html_url") or row["url"],
                    "blog": detail.get("blog") or "",
                }
            )
        rows.append(row)
    return rows


def github_user(login: str) -> dict:
    headers = {"Accept": "application/vnd.github+json"}
    if GITHUB_TOKEN:
        headers["Authorization"] = f"Bearer {GITHUB_TOKEN}"
    return get_json(
        f"https://api.github.com/users/{urllib.parse.quote(login)}",
        "GitHub",
        headers=headers,
        timeout=20,
        ttl=7 * 86400,
    )


# ---------------------------------------------------------------------------
# Search engines: public profiles that search engines already indexed
# ---------------------------------------------------------------------------

ENGINE = os.environ.get("TALENT_MCP_ENGINE", "duckduckgo")


def _ddg_results(query: str, limit: int) -> list[dict]:
    url = "https://html.duckduckgo.com/html/?" + urllib.parse.urlencode({"q": query})
    html = get_text(url, "DuckDuckGo")
    rows = []
    for block in re.findall(
        r'<a rel="nofollow" class="result__a" href="([^"]+)"[^>]*>(.*?)</a>', html
    )[:limit]:
        link, title = block
        rows.append({"title": _clean_html(title), "url": link, "snippet": ""})
    if not rows:
        for match in re.finditer(r'class="result__a"[^>]*href="([^"]+)"[^>]*>(.*?)</a>', html):
            rows.append({"title": _clean_html(match.group(2)), "url": match.group(1), "snippet": ""})
    if not rows:
        raise SourceError(
            "DuckDuckGo",
            "no results in the page. Search engines usually block requests from servers; "
            "run the MCP from a normal connection or set TALENT_MCP_SEARCH_CMD.",
            url,
        )
    return rows[:limit]


def _bing_results(query: str, limit: int) -> list[dict]:
    url = "https://www.bing.com/search?" + urllib.parse.urlencode({"q": query, "count": limit})
    html = get_text(url, "Bing", headers={"Accept-Language": "en-US,en;q=0.9"})
    rows = []
    for block in re.findall(r'<li class="b_algo".*?</li>', html, re.S)[:limit]:
        match = re.search(r'<h2>.*?<a[^>]*href="([^"]+)"[^>]*>(.*?)</a>', block, re.S)
        if not match:
            continue
        rows.append({"title": _clean_html(match.group(2)), "url": match.group(1), "snippet": ""})
    if not rows:
        raise SourceError("Bing", "no results in the page", url)
    return rows[:limit]


def _brave_results(query: str, limit: int) -> list[dict]:
    key = os.environ.get("TALENT_MCP_BRAVE_KEY", "")
    if not key:
        raise SourceError("Brave", "TALENT_MCP_BRAVE_KEY is not set")
    url = "https://api.search.brave.com/res/v1/web/search?" + urllib.parse.urlencode(
        {"q": query, "count": str(limit)}
    )
    data = get_json(url, "Brave", headers={"X-Subscription-Token": key})
    return [
        {
            "title": row.get("title", ""),
            "url": row.get("url", ""),
            "snippet": row.get("description", ""),
        }
        for row in (data.get("web", {}) or {}).get("results", [])[:limit]
    ]


def _cmd_results(query: str, limit: int) -> list[dict]:
    """Custom backend: TALENT_MCP_SEARCH_CMD='my-command {q}' printing JSON."""
    import subprocess

    template = os.environ.get("TALENT_MCP_SEARCH_CMD", "")
    if not template:
        raise SourceError("custom search", "TALENT_MCP_SEARCH_CMD is not set")
    command = template.replace("{q}", query)
    process = subprocess.run(command, shell=True, capture_output=True, text=True, timeout=60)
    if process.returncode != 0:
        raise SourceError("custom search", process.stderr.strip()[:200] or "exited with an error")
    data = json.loads(process.stdout or "[]")
    return [
        {"title": d.get("title", ""), "url": d.get("url", ""), "snippet": d.get("snippet", "")}
        for d in data[:limit]
    ]


_ENGINES = {
    "duckduckgo": _ddg_results,
    "bing": _bing_results,
    "brave": _brave_results,
    "cmd": _cmd_results,
}


def web_search(query: str, limit: int = 10, engine: str | None = None) -> list[dict]:
    """Search results for a query. Never invents: if it fails, raises SourceError."""
    engine = (engine or ENGINE).lower()
    function = _ENGINES.get(engine)
    if function is None:
        raise SourceError("search", f"unknown engine '{engine}'. Use duckduckgo, bing, brave or cmd.")
    return function(query, limit)


def linkedin_profiles(query: str, limit: int = 10, engine: str | None = None) -> list[dict]:
    """Public LinkedIn profiles the search engine has indexed.

    Only indexed and public: no LinkedIn session, nothing behind the login, no
    automation of invitations. Each row keeps the title exactly as the engine
    returned it, which is where name, role and company come from.
    """
    results = web_search(f"{query} site:linkedin.com/in", limit, engine)
    rows = []
    for result in results:
        url = result.get("url", "")
        if "linkedin.com/in/" not in url:
            continue
        title = re.sub(r"\s*[-|]\s*LinkedIn\s*$", "", result.get("title", ""), flags=re.I)
        parts = [p.strip() for p in re.split(r"\s+[-–]\s+", title) if p.strip()]
        rows.append(
            {
                "name": parts[0] if parts else "",
                "title": parts[1] if len(parts) > 1 else "",
                "organization": " - ".join(parts[2:]) if len(parts) > 2 else "",
                "raw_title": title,
                "url": url.split("?")[0],
                "snippet": result.get("snippet", ""),
                "source": "Search engine (public profile)",
            }
        )
    return rows
