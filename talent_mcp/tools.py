"""The six tools.

Every tool returns a dict ready for JSON. None of them invents a name: if a
source does not answer, the reason travels in `errors` and the person is simply
not there.
"""

from __future__ import annotations

import json
import pathlib
import re

from . import query as query_module
from . import scoring, sources
from .query import Query, normalize, words
from .scoring import Candidate
from .sources import SourceError

CATALOG = pathlib.Path(__file__).with_name("catalog.json")

# Words that say nothing about the subject, so they are not worth a request on
# their own (a GitHub search for "engineer" returns noise).
GENERIC = {
    "engineer", "engineers", "engineering", "developer", "developers", "software",
    "expert", "experts", "people", "specialist", "specialists", "professional",
}


def _catalog() -> list[dict]:
    return json.loads(CATALOG.read_text(encoding="utf-8"))["sources"]


def _error(source: str, reason: str) -> dict:
    return {"source": source, "reason": reason}


def _in_country(row: dict, q: Query) -> bool:
    """Keep a literature row only if it belongs to the country the query names.

    The affiliation is the fallback when the source gives no country code, and
    it is read as whole words: "New Mexico" is a US state, not Mexico.
    """
    if not q.country:
        return True
    if row.get("country"):
        return row["country"] == q.country
    return query_module.country_from_text(row.get("organization", "")) == q.country


def _row_country(row: dict) -> str:
    """The country a source gave, or the one its affiliation names."""
    return row.get("country") or query_module.country_from_text(row.get("organization", ""))


def _is_a_person_name(row: dict) -> bool:
    """GitHub returns a display name only when the user set one.

    Without it there is nothing to return but the login, and a login
    ("sergei-blockchain", "alejo") is not the name of a person, which is what
    this tool promises.
    """
    name = (row.get("name") or "").strip()
    if not name:
        return False
    return name.lower() != (row.get("login") or "").strip().lower()


def _filing_term(q: Query) -> str:
    """The shortest phrase from the query that is worth sending to EDGAR."""
    text = q.source_text
    for code, (english, aliases) in query_module.COUNTRIES.items():
        for alias in aliases:
            text = re.sub(alias, " ", text, flags=re.I)
        text = re.sub(english, " ", text, flags=re.I)
    parts = [p for p in normalize(text).split() if p not in query_module.STOPWORDS]
    if not parts:
        return ""
    return " ".join(parts[:2])


def _engineer_term(q: Query) -> str:
    """The keywords worth sending to GitHub: the subject, not the job title."""
    english = query_module.words(q.terms) if q.terms else []
    parts = [k for k in (english or q.keywords) if k not in GENERIC]
    if not parts:
        parts = english or q.keywords
    # GitHub matches a profile, not a paper: two subject words is the sweet spot.
    return " ".join(parts[:2])


def _why(candidate: Candidate, q: Query) -> str:
    """One sentence a person can check: where the name comes from and why it fits."""
    if candidate.via == "filings":
        role = candidate.title or "an officer"
        form = candidate.topics[0].split()[0] if candidate.topics else "SEC"
        return (
            f"Signed the {form} filing of {candidate.organization} as {role}: the person "
            "accountable for that document."
        )
    if candidate.via == "executives":
        if not candidate.title:
            return f"Wikidata lists them at {candidate.organization}, with no role recorded."
        position = candidate.title
        text = f"Wikidata lists them as {position} at {candidate.organization}."
        if candidate.topics:
            extra = [t for t in candidate.topics if t and t != candidate.title]
            if extra:
                text += f" Also listed: {', '.join(extra[:3])}."
        return text
    if candidate.via == "engineers":
        detail = candidate.bio or candidate.title
        org = f" at {candidate.organization}" if candidate.organization else ""
        place = f" ({candidate.country})" if candidate.country else ""
        if detail:
            return f"GitHub profile says: «{detail}»{org}{place}."
        return f"GitHub profile{org}{place}."
    if candidate.via == "profiles":
        title = candidate.title or candidate.bio
        return f"Public profile title: «{title}»." if title else "Public profile from the search engine."
    topic = candidate.topics[0] if candidate.topics else ""
    org = f" at {candidate.organization}" if candidate.organization else ""
    if topic:
        return f"Publishes on «{topic}»{org}."
    return f"Appears in an open source{org}."


def _person(candidate: Candidate, q: Query) -> dict:
    return {
        "name": candidate.name,
        "title": candidate.title,
        "organization": candidate.organization,
        "country": candidate.country,
        "why": _why(candidate, q),
        "profile": candidate.profile,
        "evidence": candidate.evidence,
        "score": candidate.score,
        "sources": candidate.sources,
    }


# ---------------------------------------------------------------------------
# search_people: the tool that matters
# ---------------------------------------------------------------------------


def search_people(
    profile: str,
    limit: int = 10,
    terms: str = "",
    profiles: list[str] | None = None,
    country: str | None = None,
    max_per_org: int = 2,
) -> dict:
    """Return a short list of people for a plain-language profile.

    Four legs feed it: literature (who publishes on the subject), executives
    (who runs the companies the subject points at), engineers (who builds it,
    from GitHub) and public profiles (what the search engine has indexed).
    """
    q = query_module.parse(profile, terms, country)
    errors: list[dict] = []
    candidates: list[Candidate] = []
    organizations: list[str] = []
    legs: list[str] = []

    if profiles:
        # URLs the caller already has: used as given, no search.
        for url in profiles[:limit]:
            candidates.append(
                Candidate(
                    name=url.rstrip("/").split("/")[-1],
                    profile=url,
                    via="profiles",
                    sources=[{"kind": "Provided profile", "url": url}],
                )
            )
        legs.append("provided profiles")
    else:
        # 1. Literature: authors of works on the subject, filtered by country
        #    when the query names one.
        legs.append("literature")
        try:
            for row in sources.openalex_work_authors(
                q.source_text, q.country, limit * 5, per_page=30
            ):
                if not _in_country(row, q):
                    continue
                candidates.append(
                    Candidate(
                        name=row["name"],
                        organization=row["organization"],
                        country=_row_country(row),
                        topics=[row["work"]] if row["work"] else [],
                        sources=[{"kind": "OpenAlex", "url": row["url"]}],
                        via="literature",
                    )
                )
        except SourceError as e:
            errors.append(_error(e.source, e.reason))

        try:
            for row in sources.crossref_authors(
                q.source_text, limit * 3, affiliation=q.country_name
            ):
                if not _in_country(row, q):
                    continue
                candidates.append(
                    Candidate(
                        name=row["name"],
                        organization=row["organization"],
                        country=_row_country(row),
                        topics=[row["work"]] if row["work"] else [],
                        sources=[{"kind": "Crossref", "url": row["url"]}],
                        via="literature",
                    )
                )
        except SourceError as e:
            errors.append(_error(e.source, e.reason))

        # 2. Executives: the companies the subject points at, from SEC filings,
        #    then the people Wikidata lists at those companies.
        # The filings leg answers "who runs or finances these organizations". A
        # subject with no money in it does not point at filings, and asking
        # anyway drags in whoever signed an unrelated document that mentioned
        # the same words.
        filing_term = _filing_term(q)
        if filing_term and q.wants_organizations:
            legs.append("filings & executives")
            try:
                filings = sources.edgar_search(filing_term, None, 20)
            except SourceError as e:
                filings = []
                errors.append(_error(e.source, e.reason))
            for filing in filings:
                for name in filing["filers"]:
                    if name and name.lower() not in {o.lower() for o in organizations}:
                        organizations.append(name)
            # The officer who signs a filing is the person accountable for the deal,
            # and the SEC publishes the name and title in plain text.
            for filing in filings[:10]:
                try:
                    for row in sources.edgar_signatories(filing):
                        candidates.append(
                            Candidate(
                                name=row["name"],
                                title=row["title"],
                                organization=row["organization"],
                                topics=[f"{row['form']} filing signed on {row['date']}"],
                                sources=[{"kind": "SEC EDGAR", "url": row["url"]}],
                                via="filings",
                            )
                        )
                except SourceError as e:
                    errors.append(_error(e.source, e.reason))
            if organizations:
                try:
                    ids = sources.wikidata_company_ids(organizations[:8])
                    for row in sources.wikidata_people_at_companies(ids):
                        positions = row.get("positions") or []
                        candidates.append(
                            Candidate(
                                name=row["name"],
                                title=", ".join(positions[:2]),
                                organization=row["organization"],
                                topics=positions,
                                sources=[{"kind": "Wikidata", "url": row["url"]}],
                                via="executives",
                            )
                        )
                except SourceError as e:
                    errors.append(_error(e.source, e.reason))

        # 3. Engineers: only when the query asks for people who build things.
        if q.wants_engineers:
            legs.append("engineers")
            try:
                for row in sources.github_users(
                    _engineer_term(q), q.country_name, limit=8
                ):
                    if not _is_a_person_name(row):
                        continue
                    candidates.append(
                        Candidate(
                            name=row["name"],
                            organization=row["organization"],
                            country=row["country"]
                            or query_module.detect_country(row.get("location", ""))
                            or "",
                            bio=row.get("bio", ""),
                            profile=row["url"],
                            sources=[{"kind": "GitHub", "url": row["url"]}],
                            via="engineers",
                        )
                    )
            except SourceError as e:
                errors.append(_error(e.source, e.reason))

        # 4. Public profiles: what the search engine already indexed.
        legs.append("public profiles")
        try:
            for row in sources.linkedin_profiles(profile, limit):
                candidates.append(
                    Candidate(
                        name=row["name"],
                        title=row["title"],
                        organization=row["organization"],
                        bio=row.get("raw_title", ""),
                        profile=row["url"],
                        sources=[{"kind": "Search engine (public profile)", "url": row["url"]}],
                        via="profiles",
                    )
                )
        except SourceError as e:
            errors.append(_error(e.source, e.reason))

    anchors: set[str] = set()
    for organization in organizations:
        anchors |= scoring._org_tokens(organization)
    chosen, off_topic, dropped = scoring.rank(
        candidates, q, anchors, limit, max_per_org
    )
    people = [_person(candidate, q) for candidate in chosen]

    result = {
        "query": profile,
        "terms": q.source_text,
        "country": q.country or "",
        "keywords": q.keywords,
        "total": len(people),
        "people": people,
        "organizations": organizations[:10],
        "registries": search_registries(profile, 3)["sources"],
        "legs": legs,
        "errors": errors,
        "summary": (
            f"{len(people)} people. "
            f"{sum(1 for p in people if p['profile'])} with a public profile. "
            f"{len(organizations)} organizations in filings."
        ),
        "dropped": {
            "off_topic": len(off_topic),
            "same_organization": len(dropped),
        },
        "how_to_read": (
            "Each name says where it comes from and why it fits. No profile link means the "
            "person was found through a paper, a filing or a registry, not that they lack a "
            "profile. Whatever could not be checked is in 'errors' and was not filled in."
        ),
    }
    if not people:
        result["warning"] = (
            "No person cleared the relevance bar for this query. Try adding the English terms "
            "of the subject in 'terms', naming a country, or narrowing the domain."
        )
    elif len(people) < max(3, limit // 2):
        result["warning"] = (
            f"Only {len(people)} people cleared the bar, so the list is short on purpose: "
            "the rest of the candidates did not answer the query."
        )
    return result


# ---------------------------------------------------------------------------
# search_authors
# ---------------------------------------------------------------------------


def search_authors(query: str, limit: int = 10, since: int | None = None) -> dict:
    """Who publishes on a subject, from open literature."""
    q = query_module.parse(query)
    rows: list[dict] = []
    errors: list[dict] = []
    consulted: list[str] = []

    plan = [
        ("OpenAlex", lambda: sources.openalex_work_authors(q.source_text, q.country, limit * 4)),
        ("Crossref", lambda: sources.crossref_authors(q.source_text, limit * 3, since)),
        ("Semantic Scholar", lambda: sources.semanticscholar_authors(q.source_text, limit)),
    ]
    for name, call in plan:
        consulted.append(name)
        try:
            rows += call()
        except SourceError as e:
            errors.append(_error(e.source, e.reason))

    candidates = [
        Candidate(
            name=row["name"],
            organization=row["organization"],
            country=row.get("country", ""),
            topics=[row["work"]] if row.get("work") else [],
            sources=[{"kind": row["source"], "url": row["url"]}],
            via="literature",
        )
        for row in rows
        if row.get("name")
    ]
    chosen, _off_topic, dropped = scoring.rank(candidates, q, set(), limit, max_per_org=99)
    return {
        "query": query,
        "total": len(chosen),
        "people": [_person(candidate, q) for candidate in chosen],
        "sources_consulted": consulted,
        "errors": errors,
        "note": (
            "Each person carries the URL of the work that backs them. 'unverified' does not "
            "appear here: if a source failed it is in 'errors'."
        ),
    }


# ---------------------------------------------------------------------------
# search_deals
# ---------------------------------------------------------------------------


def search_deals(
    query: str, forms: list[str] | None = None, limit: int = 10
) -> dict:
    """Who files debt deals in SEC EDGAR, and under which form."""
    errors: list[dict] = []
    try:
        deals = sources.edgar_search(query, forms, limit)
    except SourceError as e:
        deals = []
        errors.append(_error(e.source, e.reason))

    issuers: list[str] = []
    for deal in deals:
        for name in deal["filers"]:
            if name and name not in issuers:
                issuers.append(name)

    return {
        "query": query,
        "forms": forms or [],
        "total": len(deals),
        "deals": [
            {
                "filers": deal["filers"],
                "form": deal["form"],
                "date": deal["date"],
                "location": deal["location"],
                "url": deal["url"],
            }
            for deal in deals
        ],
        "issuers": issuers,
        "errors": errors,
        "note": (
            "EDGAR returns who files the document, not who structured it: the banks appear "
            "inside the document, not in the index. Open the URL to read it."
        ),
    }


# ---------------------------------------------------------------------------
# search_registries
# ---------------------------------------------------------------------------


def search_registries(query: str, limit: int = 8) -> dict:
    """Which public roster or registry is worth checking for this subject."""
    terms = set(words(query))
    scored = []
    for entry in _catalog():
        bait = set(
            words(" ".join([entry["name"], entry["publishes"], " ".join(entry["keywords"])]))
        )
        matches = terms & bait
        if matches:
            scored.append((len(matches), entry, sorted(matches)))
    scored.sort(key=lambda row: (-row[0], row[1]["name"]))
    rows = [{**entry, "matches": matches} for _, entry, matches in scored[:limit]]
    return {
        "query": query,
        "total": len(rows),
        "sources": rows,
        "note": (
            "This is a catalog of where to look, not a scrape: each entry says what it "
            "publishes and how to query it. Rosters with names and emails are read on each "
            "committee's own site."
        ),
    }


# ---------------------------------------------------------------------------
# verify_person
# ---------------------------------------------------------------------------


def same_name(target: str, candidate: str) -> bool:
    """Match surname, and the first initial when the source abbreviates.

    Crossref returns "S Tenbohlen" where the profile says "Stefan Tenbohlen":
    demanding the full name would lose half the industry.
    """
    o = normalize(target).split()
    c = normalize(candidate).split()
    if len(o) < 2 or not c:
        return False
    if o[-1] != c[-1]:
        return False
    if len(c) >= 2 and c[0][:1] != o[0][:1]:
        return False
    return True


def _confirms_organization(record: dict, org_keys: set[str]) -> bool:
    if not org_keys:
        return False
    text = normalize(" ".join(str(v) for v in record.values() if v))
    return bool(org_keys & set(words(text)))


def verify_person(name: str, organization: str = "") -> dict:
    """Which sources back a person's role at an organization.

    With an organization, a source only counts if it names it: a paper by
    another "M. Intrator" proves nothing about the CEO of CoreWeave. Homonyms
    go to 'discarded' with the reason instead of being deleted.
    """
    org_keys = set(words(organization))
    with_org: list[dict] = []
    identity: list[dict] = []
    discarded: list[dict] = []
    errors: list[dict] = []
    consulted: list[str] = []

    def add(source: str, function):
        consulted.append(source)
        try:
            return list(function())
        except SourceError as e:
            errors.append(_error(e.source, e.reason))
            return []

    for row in add("Wikidata", lambda: sources.wikidata_search(name, 5)):
        if not same_name(name, row.get("name", "")):
            discarded.append({**row, "note": "different name"})
            continue
        row = {**row, "confirms_organization": _confirms_organization(row, org_keys)}
        (with_org if row["confirms_organization"] else identity).append(row)

    for row in add("ORCID", lambda: sources.orcid_search(name, 5)):
        if not same_name(name, row.get("name", "")):
            discarded.append({**row, "note": "different name"})
            continue
        row = {**row, "confirms_organization": _confirms_organization(row, org_keys)}
        (with_org if row["confirms_organization"] else identity).append(row)

    for row in add(
        "Crossref",
        lambda: sources.crossref_authors(
            f"{name} {organization}".strip(), 20, author_mode=True
        ),
    ):
        if not same_name(name, row.get("name", "")):
            continue
        if not org_keys:
            identity.append({**row, "confirms_organization": False})
            continue
        if _confirms_organization(row, org_keys):
            with_org.append({**row, "confirms_organization": True})
        else:
            discarded.append(
                {**row, "note": "the name matches; the organization is not in the source"}
            )

    filing_query = f'{name} "{organization}"' if organization else name
    for row in add("SEC EDGAR", lambda: sources.edgar_search(filing_query, None, 5)):
        row = {
            **row,
            "name": name,
            "confirms_organization": _confirms_organization(row, org_keys),
        }
        if org_keys and not row["confirms_organization"]:
            discarded.append({**row, "note": "the filing does not mention the organization"})
        else:
            with_org.append(row)

    org_sources = {row["source"] for row in with_org}
    id_sources = {row["source"] for row in identity} - org_sources
    if len(org_sources) >= 2:
        level = "high"
    elif org_sources:
        level = "medium"
    elif id_sources:
        level = "low"
    else:
        level = "unverified"

    return {
        "name": name,
        "organization": organization,
        "evidence": level,
        "matches": with_org + identity,
        "discarded": discarded[:10],
        "sources_consulted": consulted,
        "errors": errors,
        "note": (
            "high: two independent sources that confirm the organization. medium: one. "
            "low: identity only (name and ORCID or Wikidata), which can be a homonym. "
            "unverified: none."
        ),
    }


# ---------------------------------------------------------------------------
# search_profiles
# ---------------------------------------------------------------------------


def search_profiles(query: str, limit: int = 10) -> dict:
    """Public LinkedIn profiles indexed by the search engine."""
    errors = []
    try:
        people = sources.linkedin_profiles(query, limit)
    except SourceError as e:
        people = []
        errors.append(_error(e.source, e.reason))
    return {
        "query": query,
        "total": len(people),
        "people": people,
        "errors": errors,
        "note": (
            "Public indexed profiles only: no LinkedIn session, nothing behind the login. "
            "If the engine blocks the server the list is empty and the reason is in 'errors'."
        ),
    }
