#!/usr/bin/env python3
"""Run the three reference searches and write the evidence to examples/.

    python3 bench/run_benchmarks.py

Every number printed here comes from a real run against the public sources;
nothing is typed by hand. Re-running is safe: responses are cached, so a second
pass is fast and produces the same numbers.
"""

from __future__ import annotations

import json
import statistics
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from talent_mcp import tools  # noqa: E402
from talent_mcp.query import normalize  # noqa: E402

EXAMPLES = ROOT / "examples"

QUERIES = [
    {
        "slug": "01-data-center-debt",
        "profile": "gente que estructura deuda para data centers",
        "terms": "data center asset backed securities securitization",
        "country": None,
        "core": ["center", "data"],
    },
    {
        "slug": "02-transformer-experts-brazil",
        "profile": "expertos en transformadores de potencia en Brasil",
        "terms": "power transformer ageing Brazil",
        "country": "BR",
        "core": ["transformer", "power"],
    },
    {
        "slug": "03-ai-engineers-argentina",
        "profile": "ingenieros de IA en fintech argentina",
        "terms": "machine learning fintech Argentina",
        "country": "AR",
        "core": ["fintech", "machine", "learning"],
    },
]


def metrics(result: dict, core: list[str]) -> dict:
    people = result["people"]
    organizations = [p["organization"] for p in people if p["organization"]]
    counts: dict[str, int] = {}
    for organization in organizations:
        counts[organization] = counts.get(organization, 0) + 1
    names = [normalize(p["name"]) for p in people]
    filings = {normalize(name) for name in result["organizations"]}
    on_topic = 0
    for person in people:
        text = normalize(" ".join([person["why"], person["title"], person["organization"]]))
        if any(word in text.split() for word in core):
            on_topic += 1
        elif normalize(person["organization"]) in filings:
            # Someone who runs a company the filings leg pointed at answers the
            # query even when their own record never repeats the subject.
            on_topic += 1
    return {
        "total": len(people),
        "distinct_organizations": len(counts),
        "largest_org_share": round(max(counts.values()) / len(people), 3) if people else 0.0,
        "duplicate_names": len(names) - len(set(names)),
        "with_public_profile": sum(1 for p in people if p["profile"]),
        "on_topic_share": round(on_topic / len(people), 3) if people else 0.0,
        "median_score": round(statistics.median([p["score"] for p in people]), 3) if people else 0.0,
    }


def render_markdown(entry: dict) -> str:
    result = entry["result"]
    lines = [
        f"# {result['query']}",
        "",
        f"Terms sent to the sources: `{result['terms']}`"
        + (f" · country: `{result['country']}`" if result["country"] else ""),
        "",
        f"Run on {entry['ran_at']} with talent-mcp {entry['version']}. "
        f"Legs: {', '.join(result['legs'])}.",
        "",
        f"**{result['summary']}**",
        "",
    ]
    if result.get("warning"):
        lines += [f"> {result['warning']}", ""]
    for index, person in enumerate(result["people"], start=1):
        head = f"{index}. **{person['name']}**"
        if person["title"]:
            head += f" — {person['title']}"
        if person["organization"]:
            head += f" at {person['organization']}"
        if person["country"]:
            head += f" ({person['country']})"
        lines.append(head)
        if person["profile"]:
            lines.append(f"   Profile: {person['profile']}")
        lines.append(f"   Why: {person['why']}")
        sources = " ".join(f"[{i}]({s['url']})" for i, s in enumerate(person["sources"][:3], start=1))
        lines.append(f"   Evidence: {person['evidence']} · score {person['score']} · {sources}")
        lines.append("")
    if result["organizations"]:
        lines += [
            "Organizations that appear in the filings: " + ", ".join(result["organizations"][:8]),
            "",
        ]
    if result["errors"]:
        lines += [
            "Sources that did not answer: "
            + ", ".join(f"{e['source']} ({e['reason'][:90]})" for e in result["errors"]),
            "",
        ]
    lines += ["## Metrics", "", "```json", json.dumps(entry["metrics"], indent=2), "```", ""]
    return "\n".join(lines)


def main() -> int:
    EXAMPLES.mkdir(exist_ok=True)
    summary = []
    for query in QUERIES:
        started = time.time()
        print(f"[search] {query['profile']}", file=sys.stderr)
        result = tools.search_people(
            query["profile"],
            limit=10,
            terms=query["terms"],
            country=query["country"],
        )
        elapsed = round(time.time() - started, 1)
        entry = {
            "query": query["profile"],
            "ran_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
            "version": __import__("talent_mcp").__version__,
            "seconds": elapsed,
            "metrics": metrics(result, query["core"]),
            "result": result,
        }
        (EXAMPLES / f"{query['slug']}.json").write_text(
            json.dumps(entry, ensure_ascii=False, indent=1), encoding="utf-8"
        )
        (EXAMPLES / f"{query['slug']}.md").write_text(render_markdown(entry), encoding="utf-8")
        summary.append({"slug": query["slug"], **entry["metrics"], "seconds": elapsed})
        print(f"  -> {entry['metrics']}", file=sys.stderr)
    (EXAMPLES / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    print(json.dumps(summary, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
