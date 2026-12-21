"""Ranking: turn raw rows from every source into a short, honest list.

Three jobs, in order:

1. merge the same person found twice (different sources, or a paper that writes
   "H. Schau" where the profile says "Hermann Schau");
2. score how well each person answers the query, weighing words by how rare
   they are across the candidate pool, so "transformer" moves the ranking and
   "expert" does not;
3. pick the final list without letting one company or one paper fill it.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .query import ENGINEERING_HINTS, FINANCE_HINTS, Query, normalize, singular, words

EVIDENCE_ORDER = {"high": 0, "medium": 1, "low": 2, "unverified": 3}


@dataclass
class Candidate:
    """One person, before and after merging."""

    name: str
    title: str = ""
    organization: str = ""
    country: str = ""
    profile: str = ""
    bio: str = ""
    topics: list[str] = field(default_factory=list)
    sources: list[dict] = field(default_factory=list)
    via: str = ""
    score: float = 0.0
    relevance: float = 0.0

    def text_topical(self) -> str:
        return " ".join([self.title, self.bio, *self.topics])

    def text_all(self) -> str:
        return " ".join([self.text_topical(), self.organization])

    @property
    def evidence(self) -> str:
        """How well the role is backed: two independent sources beat one."""
        kinds = {s.get("kind", "") for s in self.sources if s.get("kind")}
        if len(kinds) >= 2 and self.organization:
            return "high"
        if len(kinds) >= 1 and self.organization:
            return "medium"
        if len(kinds) >= 1:
            return "low"
        return "unverified"


def _name_key(name: str) -> tuple[str, str]:
    """(surname, first initial), the part that survives an abbreviated paper byline."""
    parts = [part for part in normalize(name).split() if part]
    if not parts:
        return ("", "")
    return (parts[-1], parts[0][:1])


def _source_key(url: str) -> str:
    """A URL reduced to the part that identifies the record (a DOI, a page)."""
    flat = (url or "").strip().lower()
    flat = flat.split("://", 1)[-1]
    for prefix in ("doi.org/", "dx.doi.org/", "www.", "doi:"):
        if flat.startswith(prefix):
            flat = flat[len(prefix):]
    return flat.rstrip("/")


def _shared_source(left: Candidate, right: Candidate) -> bool:
    left_urls = {_source_key(s.get("url", "")) for s in left.sources} - {""}
    right_urls = {_source_key(s.get("url", "")) for s in right.sources} - {""}
    return bool(left_urls & right_urls)


def same_person(left: Candidate, right: Candidate) -> bool:
    """Same name, and nothing that proves otherwise.

    A shared surname and first initial is not enough on its own: two different
    "J. Silva" at different companies are kept apart unless one of them has no
    company to disagree with. The same document naming the same full name is
    the exception: two sources describe one affiliation in different words, and
    the person is the same one.
    """
    left_key, right_key = _name_key(left.name), _name_key(right.name)
    if not left_key[0] or left_key != right_key:
        return False
    if left.organization and right.organization:
        if _same_org(left.organization, right.organization):
            return True
        return normalize(left.name) == normalize(right.name) and _shared_source(left, right)
    return True


def _org_tokens(organization: str) -> set[str]:
    return {singular(w) for w in words(organization) if len(w) > 2}


def _same_org(left: str, right: str) -> bool:
    left_tokens, right_tokens = _org_tokens(left), _org_tokens(right)
    if not left_tokens or not right_tokens:
        return False
    shared = left_tokens & right_tokens
    return bool(shared) and len(shared) >= min(len(left_tokens), len(right_tokens)) * 0.5


def merge(candidates: list[Candidate]) -> list[Candidate]:
    """Fold duplicates together, keeping every source that backs the person."""
    merged: list[Candidate] = []
    for candidate in candidates:
        if not candidate.name:
            continue
        target = None
        for existing in merged:
            if same_person(existing, candidate):
                target = existing
                break
        if target is None:
            merged.append(candidate)
            continue
        if len(candidate.name) > len(target.name):
            target.name = candidate.name
        target.title = target.title or candidate.title
        target.organization = target.organization or candidate.organization
        target.country = target.country or candidate.country
        target.profile = target.profile or candidate.profile
        target.bio = target.bio or candidate.bio
        for topic in candidate.topics:
            if topic and topic not in target.topics:
                target.topics.append(topic)
        seen = {(s.get("kind"), s.get("url")) for s in target.sources}
        for source in candidate.sources:
            if (source.get("kind"), source.get("url")) not in seen:
                target.sources.append(source)
                seen.add((source.get("kind"), source.get("url")))
    return merged


def relevance_of(candidate: Candidate, query: Query) -> float:
    """Share of the query's words the person's own record covers, from 0 to 1.

    Unweighted on purpose: a rare word is not more on-topic than a common one,
    and in a pool where every candidate says "transformer" a frequency weight
    would push the subject itself to the bottom. What keeps a result honest is
    the subject gate in `is_worth_showing`, not a rarity score.
    """
    if not query.keywords:
        return 0.0
    present = set(words(candidate.text_all()))
    matched = sum(1 for word in query.keywords if word in present)
    score = matched / len(query.keywords)
    flat = normalize(candidate.text_all())
    if query.phrases and any(phrase in flat for phrase in query.phrases):
        score = min(1.0, score + 0.15)
    return score


def _text_words(text: str) -> set[str]:
    """Every form of the text's words: folded plurals and the words as written."""
    return set(words(text)) | set(normalize(text).split())


def _role_hit(candidate: Candidate, query: Query) -> bool:
    """The query asks for a kind of role and the person's record says that role.

    Matched by family, not by word: a query in Spanish asking for "ingenieros"
    and a profile that says "Machine Learning Engineer" are talking about the
    same job.
    """
    if not query.roles:
        return False
    text = _text_words(candidate.text_topical())
    if query.roles & ENGINEERING_HINTS and text & ENGINEERING_HINTS:
        return True
    return bool(query.roles & FINANCE_HINTS and text & FINANCE_HINTS)


def score_candidate(candidate: Candidate, query: Query, anchors: set[str]) -> None:
    """Set `relevance` and `score` on the candidate, in place."""
    relevance = relevance_of(candidate, query)
    topical = relevance_of(
        Candidate(
            name=candidate.name,
            title=candidate.title,
            bio=candidate.bio,
            topics=candidate.topics,
        ),
        query,
    )
    # A person whose own work does not touch the subject is only worth keeping
    # when the company they run is the thing the query pointed at.
    anchor_hit = 1.0 if _org_tokens(candidate.organization) & anchors else 0.0
    country_hit = 1.0 if (query.country and candidate.country == query.country) else 0.0
    evidence = 1.0 if len({s.get("kind") for s in candidate.sources}) >= 2 else 0.0
    has_title = 1.0 if candidate.title else 0.0
    # The query asked for a role ("engineers", "founders") and the person's own
    # record says that role: that is worth more than a researcher who only
    # shares the country with them.
    role_hit = 1.0 if _role_hit(candidate, query) else 0.0

    candidate.relevance = round(max(relevance, topical), 3)
    candidate.score = round(
        min(
            1.0,
            0.45 * candidate.relevance
            + 0.30 * anchor_hit
            + 0.15 * country_hit
            + 0.05 * evidence
            + 0.05 * has_title
            + 0.10 * role_hit,
        ),
        3,
    )


def is_worth_showing(candidate: Candidate, query: Query, anchors: set[str]) -> bool:
    """Keep a person only if the subject shows up in their work or their company.

    Coverage alone is too generous: a query with ten words lets someone in by
    matching one rare one. A candidate also has to match at least two of the
    query's words (or the single word when the query is that short).
    """
    present = set(words(candidate.text_all()))
    matches = len([word for word in query.keywords if word in present])
    needed = min(2, len(query.keywords))
    # A paper about "securitization" is not a paper about data centers: whoever
    # comes from literature has to touch the subject itself, not a neighbouring
    # word.
    if candidate.via == "literature" and query.core_phrase:
        topical = set(words(" ".join(candidate.topics)))
        if not set(query.core_phrase) <= topical:
            return False
    if _org_tokens(candidate.organization) & anchors:
        return True
    if query.country and candidate.country == query.country and matches >= 1:
        return candidate.relevance >= 0.2
    return matches >= needed and candidate.relevance >= 0.35


def diversify(
    ranked: list[Candidate], limit: int, max_per_org: int = 2
) -> tuple[list[Candidate], list[Candidate]]:
    """Take the best people, at most `max_per_org` from the same organization."""
    chosen: list[Candidate] = []
    dropped: list[Candidate] = []
    per_org: dict[str, int] = {}
    for candidate in ranked:
        key = normalize(candidate.organization) or f"__no_org__{candidate.name}"
        if per_org.get(key, 0) >= max_per_org:
            dropped.append(candidate)
            continue
        chosen.append(candidate)
        per_org[key] = per_org.get(key, 0) + 1
        if len(chosen) >= limit:
            break
    return chosen, dropped


def rank(
    candidates: list[Candidate],
    query: Query,
    anchors: set[str],
    limit: int,
    max_per_org: int = 2,
) -> tuple[list[Candidate], list[Candidate], list[Candidate]]:
    """Merge, score, filter and diversify. Returns (chosen, off_topic, dropped)."""
    merged = merge(candidates)
    for candidate in merged:
        score_candidate(candidate, query, anchors)
    kept = [c for c in merged if is_worth_showing(c, query, anchors)]
    off_topic = [c for c in merged if c not in kept]
    kept.sort(
        key=lambda c: (
            -c.score,
            EVIDENCE_ORDER[c.evidence],
            0 if c.profile else 1,
            -len(c.sources),
        )
    )
    chosen, dropped = diversify(kept, limit, max_per_org)
    return chosen, off_topic, dropped
