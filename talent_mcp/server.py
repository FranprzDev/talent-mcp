"""MCP server over stdio: JSON-RPC 2.0, one line per message.

No dependencies: the protocol is spoken by hand so the repo runs with
`python3 -m talent_mcp` on any machine with Python 3.10+.
"""

from __future__ import annotations

import json
import sys
import traceback

from . import tools

VERSION = "0.2.0"
PROTOCOL = "2024-11-05"

TOOLS = [
    {
        "name": "search_people",
        "description": (
            "THE MAIN TOOL. Takes what you are looking for in plain words («people who "
            "structured debt for data centers», «power transformer experts in Brazil») and "
            "returns a short list of people: name, title, organization, country, why they fit "
            "and the link to their public profile. It combines authors of papers on the "
            "subject, executives of the companies the subject points at, engineers with a "
            "GitHub profile and public profiles indexed by a search engine. If nothing is "
            "good enough it says so instead of padding the list."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "profile": {
                    "type": "string",
                    "description": "The role or profile you are looking for, in your own words.",
                },
                "limit": {"type": "integer", "minimum": 1, "maximum": 30, "default": 10},
                "terms": {
                    "type": "string",
                    "description": (
                        "Optional: the same subject in English, which is the language of most "
                        "sources. Example: profile='expertos en transformadores en Brasil', "
                        "terms='power transformer ageing Brazil'."
                    ),
                },
                "profiles": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Optional: profile URLs you already have, to skip the search.",
                },
                "country": {
                    "type": "string",
                    "description": "Optional ISO alpha-2 code (AR, BR, US). Overrides a country named in the text.",
                },
                "max_per_org": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 10,
                    "default": 2,
                    "description": "How many people to return from the same organization.",
                },
            },
            "required": ["profile"],
        },
    },
    {
        "name": "search_authors",
        "description": (
            "Who publishes on a subject. Queries OpenAlex, Crossref and Semantic Scholar and "
            "returns people with their organization, country and the URL of the work. "
            "Example: 'power transformer ageing'."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Subject to search."},
                "limit": {"type": "integer", "minimum": 1, "maximum": 50, "default": 10},
                "since": {"type": "integer", "description": "Earliest publication year (optional)."},
            },
            "required": ["query"],
        },
    },
    {
        "name": "search_deals",
        "description": (
            "Who files debt deals in SEC EDGAR (full-text search, no key). Returns the filer, "
            "the form, the date and the link to the filing. "
            "Example: 'data center' with forms ['ABS-15G']."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string"},
                "forms": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Forms to filter, e.g. ['ABS-15G','8-K']. Empty means all.",
                },
                "limit": {"type": "integer", "minimum": 1, "maximum": 40, "default": 10},
            },
            "required": ["query"],
        },
    },
    {
        "name": "search_registries",
        "description": (
            "Which public rosters and committees are worth checking for a subject (IEC, CIGRE, "
            "IEEE, rating agencies, SEC, ORCID, Wikidata), what each one publishes and how to "
            "query it. A catalog of sources, not a scrape."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string"},
                "limit": {"type": "integer", "minimum": 1, "maximum": 20, "default": 8},
            },
            "required": ["query"],
        },
    },
    {
        "name": "verify_person",
        "description": (
            "Given a name (and optionally an organization), returns the sources that back the "
            "role: Wikidata, ORCID, publications and SEC filings. Marks 'unverified' when it "
            "finds nothing, without filling the gap."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "name": {"type": "string"},
                "organization": {"type": "string", "description": "Optional, to disambiguate."},
            },
            "required": ["name"],
        },
    },
    {
        "name": "search_profiles",
        "description": (
            "Only the profile leg: the public LinkedIn profiles a search engine has indexed "
            "for a query, with the title exactly as returned (name, role and company come from "
            "it). No LinkedIn session, nothing behind the login."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string"},
                "limit": {"type": "integer", "minimum": 1, "maximum": 30, "default": 10},
            },
            "required": ["query"],
        },
    },
]

DISPATCH = {
    "search_people": tools.search_people,
    "search_authors": tools.search_authors,
    "search_deals": tools.search_deals,
    "search_registries": tools.search_registries,
    "verify_person": tools.verify_person,
    "search_profiles": tools.search_profiles,
}


def _reply(message: dict) -> None:
    sys.stdout.write(json.dumps(message, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def _error(id_, code: int, message: str) -> dict:
    return {"jsonrpc": "2.0", "id": id_, "error": {"code": code, "message": message}}


def _call(name: str, arguments: dict) -> dict:
    function = DISPATCH.get(name)
    if function is None:
        raise KeyError(f"unknown tool: {name}")
    return function(**arguments)


def handle(request: dict) -> dict | None:
    method = request.get("method")
    id_ = request.get("id")

    if method == "initialize":
        asked = (request.get("params") or {}).get("protocolVersion") or PROTOCOL
        return {
            "jsonrpc": "2.0",
            "id": id_,
            "result": {
                "protocolVersion": asked,
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {"name": "talent-mcp", "version": VERSION},
                "instructions": (
                    "People search over open sources. Start with search_people(profile): it "
                    "returns a short list with name, title, organization and profile. Then "
                    "verify_person(name, organization) for whoever matters."
                ),
            },
        }
    if method in ("notifications/initialized", "notifications/cancelled"):
        return None
    if method == "ping":
        return {"jsonrpc": "2.0", "id": id_, "result": {}}
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": id_, "result": {"tools": TOOLS}}
    if method == "tools/call":
        params = request.get("params") or {}
        name = params.get("name", "")
        arguments = params.get("arguments") or {}
        try:
            result = _call(name, arguments)
        except KeyError as e:
            return _error(id_, -32602, str(e))
        except TypeError as e:
            return _error(id_, -32602, f"invalid arguments for {name}: {e}")
        except Exception as e:  # noqa: BLE001 - the client must see the failure
            traceback.print_exc(file=sys.stderr)
            return {
                "jsonrpc": "2.0",
                "id": id_,
                "result": {
                    "content": [
                        {"type": "text", "text": f"Unexpected error: {type(e).__name__}: {e}"}
                    ],
                    "isError": True,
                },
            }
        return {
            "jsonrpc": "2.0",
            "id": id_,
            "result": {
                "content": [
                    {"type": "text", "text": json.dumps(result, ensure_ascii=False, indent=2)}
                ],
                "isError": False,
            },
        }
    if method in ("resources/list", "prompts/list"):
        key = "resources" if method.startswith("resources") else "prompts"
        return {"jsonrpc": "2.0", "id": id_, "result": {key: []}}
    return _error(id_, -32601, f"unsupported method: {method}")


def main() -> int:
    print(f"talent-mcp {VERSION} listening on stdio", file=sys.stderr)
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            request = json.loads(line)
        except json.JSONDecodeError:
            _reply(_error(None, -32700, "invalid JSON"))
            continue
        try:
            response = handle(request)
        except Exception as e:  # noqa: BLE001
            traceback.print_exc(file=sys.stderr)
            response = _error(request.get("id"), -32603, f"internal error: {e}")
        if response is not None:
            _reply(response)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
