# talent-mcp

Give it what you are looking for — "people who structured debt for data centers", "power transformer experts in Brazil", "AI engineers at Argentine fintechs" — and it returns **names**: real people with their title, organization, country, why they fit and the link to the public record that backs them.

It is an MCP server. You connect it to Claude, ChatGPT or Cursor and use it in your own words. No paid keys, no dependencies, no scraping behind a login.

```
$ python3 -m talent_mcp
```

## Install in one command

```bash
git clone https://github.com/FranprzDev/talent-mcp && cd talent-mcp && python3 -m talent_mcp
```

Python 3.10+ and nothing else. To have it as a command: `pip install . && talent-mcp`.

Set a contact address first (the SEC requires one in the User-Agent):

```bash
export TALENT_MCP_UA='talent-mcp/0.2 (you@example.com)'
```

## Connect it

**Claude Desktop / Claude Code / Cursor** — add it to the MCP config:

```json
{
  "mcpServers": {
    "talent": {
      "command": "python3",
      "args": ["-m", "talent_mcp"],
      "cwd": "/path/to/talent-mcp",
      "env": { "TALENT_MCP_UA": "talent-mcp/0.2 (you@example.com)" }
    }
  }
}
```

Claude Desktop reads `claude_desktop_config.json`; Cursor reads `~/.cursor/mcp.json`; Claude Code takes the same block in `.mcp.json`.

**ChatGPT** — needs a remote endpoint, so run the server behind a small HTTP wrapper (or use a connector that speaks stdio). The tools are the same; nothing in the server assumes a local client.

## The tools

| tool | what it returns |
| --- | --- |
| **`search_people(profile, limit, terms, country, max_per_org)`** | **the list of names.** This is the one you use. |
| `search_authors(query, limit, since)` | who publishes on a subject, with institution and country |
| `search_deals(query, forms, limit)` | who files debt deals in SEC EDGAR |
| `search_registries(query, limit)` | which public roster or committee is worth checking, and how |
| `verify_person(name, organization)` | which sources back a person's role |
| `search_profiles(query, limit)` | only the public profiles a search engine has indexed |

Example call:

```json
{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{
  "name":"search_people",
  "arguments":{"profile":"expertos en transformadores de potencia en Brasil",
               "terms":"power transformer ageing Brazil",
               "limit":10}}}
```

Real output, from the run saved in [`examples/02-transformer-experts-brazil.md`](examples/02-transformer-experts-brazil.md):

```
1. Leonardo T. B. Santos at Research Center of Electric Energy, Rio de Janeiro, RJ Brazil (BR)
   Why: Publishes on «Sustainable maintenance of power transformers using computational intelligence» ...
   Evidence: medium · score 0.557
2. Marco Antonio Marin at Companhia Paranaense de Energia, Curitiba, Brazil
   Why: Publishes on «Thermal Experimental Evaluation of a Power Transformer Under OD/OF/ON Cooling Conditions» ...
3. Nadia Nedjah at Universidade do Estado do Rio de Janeiro (BR)
   Why: Publishes on «Sustainable maintenance of power transformers using computational intelligence» ...
...
10. Antonio M. Corvo at CTEEP, Companhia de Transmissão de Energia Elétrica Paulista, São Paulo, Brazil
```

And a query about money, where the names come from SEC filings instead of papers:

```
1. Hari Ravichandran — President and Chief Executive Officer at Endurance International
   Why: Signed the S-1 filing of Endurance International as President and Chief Executive Officer ...
2. Rachel Stack — Chief Financial Officer at Cologix US
   Why: Signed the ABS-15G filing of Cologix US as Chief Financial Officer ...
```

## Where the names come from

Four legs, each with its own evidence, all open and keyless:

- **Literature** — OpenAlex and Crossref. Searching *works* (not author names) is what keeps the result on topic, and `institutions.country_code` is what honors "in Brazil" instead of hoping for the best.
- **Filings and executives** — SEC EDGAR full-text search, the signature block of the filing (the officer who signs it is named with their title), and Wikidata for who is listed at those companies. This leg only runs when the query is about money or organizations; on a purely technical subject it would drag in whoever signed an unrelated document that mentioned the same words.
- **Engineers** — GitHub user search. The only free source where a working engineer shows up with the company they work for and what they work on.
- **Public profiles** — what a search engine has indexed (`site:linkedin.com/in`). Needs a search engine that answers servers; see below.

## How it decides what to show

- **The subject has to be there.** A person from literature has to match the first two subject words of the query ("power transformer", "data center"). A paper about securitization is not a paper about data centers.
- **Or the organization has to be the one the query points at.** Someone who signed the ABS filing of a data-center company answers "who structures data center debt" even if their own record never repeats the words.
- **Ranking** is the share of the query's words a person's record covers, plus whether their organization is an anchor from the filings, plus the country when the query names one, plus whether a second source confirms them.
- **Diversity**: at most `max_per_org` people from the same organization (2 by default), so one lab or one company cannot fill the list.
- **Deduplication** merges the same person across sources, including an abbreviated byline ("H. Schau" and "Hermann Schau" are one person when the company agrees), and keeps every source that backs them.
- **No padding.** If nothing clears the bar, the tool returns an empty list with a `warning` and the reason, instead of filling the space.

Evidence levels: `high` (two independent sources confirm the organization), `medium` (one), `low` (identity only, may be a namesake), `unverified` (nothing).

## Benchmarks

Three reference queries, run against the live sources, with the raw output kept in [`examples/`](examples) and the before/after in [`BENCHMARKS.md`](BENCHMARKS.md):

| query | before | after |
| --- | --- | --- |
| data center debt | 1 person, off-topic | 6 people, 5 with a title, from the filings of data-center companies |
| transformer experts in Brazil | 10 people, **0 in Brazil** | 10 people, **10 in Brazil**, 7 organizations |
| AI engineers in Argentine fintechs | 10 people, **0 in Argentina** | 10 people, **10 in Argentina**, 7 with a public profile |

Reproduce them:

```bash
export TALENT_MCP_UA='talent-mcp/0.2 (you@example.com)'
python3 bench/run_benchmarks.py
```

## LinkedIn: what this does and does not do

This matters, and it is in the code, not only here:

- **No LinkedIn scraping.** No session, no reading profiles behind the login, no automating invitations. That breaks their terms and can cost you the account.
- What it does is search **public profiles that search engines already indexed** (`site:linkedin.com/in`) and read the title the result returns: name, role and company come from there.
- That leg depends on a search engine, and **free engines block servers** (DuckDuckGo answers 403 to a datacenter IP). From a normal connection it works. When it is blocked, the tool says so in `errors` and keeps going with the other legs: it does not invent profiles.
- To make it work anywhere, point `TALENT_MCP_SEARCH_CMD` at your provider (Brave, Serper, Google CSE) or at your own script that prints `[{"title","url","snippet"}]` for `{q}`. `TALENT_MCP_BRAVE_KEY` also works out of the box.

## Environment

| variable | what for | default |
| --- | --- | --- |
| `TALENT_MCP_UA` | User-Agent; the SEC requires an email | no email (EDGAR disabled) |
| `TALENT_MCP_MAILTO` | contact for the OpenAlex polite pool | taken from the UA |
| `TALENT_MCP_ENGINE` | `duckduckgo`, `bing`, `brave` or `cmd` | `duckduckgo` |
| `TALENT_MCP_SEARCH_CMD` | your own search backend, with `{q}` | — |
| `TALENT_MCP_BRAVE_KEY` | Brave Search API key | — |
| `TALENT_MCP_GITHUB_TOKEN` | raises GitHub's 10 searches/min and 60 profile reads/hour | — |
| `TALENT_MCP_CACHE` | cache folder | `~/.cache/talent-mcp` |
| `TALENT_MCP_MIN_INTERVAL` | seconds between calls to the same host | `1.0` |

## Limits, honestly

- OpenAlex without a key shares one daily budget per IP; add `mailto=` (or `TALENT_MCP_MAILTO`) to get the polite pool. Semantic Scholar answers 429 often.
- Crossref does not always carry an affiliation, so a country filter can lose a person whose paper omits it. OpenAlex covers most of that.
- Wikidata's roles can be stale or wrong; every name links to the record so you can check it. A title is what a source says today, not a promise.
- The bankers who structure a deal appear inside the filing document, not in the index: EDGAR gives you the issuer and its signing officer. To go deeper you have to read the document.
- No search engine means no public profiles: you get names from papers, filings and registries, and the matching notice.

## Tests

```bash
python3 -m unittest discover -s tests -v
```

26 tests, no network: query parsing, country handling, merging of abbreviated names, the diversity cap, the subject gate, signature-block parsing, the MCP handshake.

## Structure

```
talent_mcp/query.py     what the request asks for: subject words, country, which legs to run
talent_mcp/sources.py   the clients: OpenAlex, Crossref, Semantic Scholar, EDGAR, Wikidata, GitHub, search engines
talent_mcp/scoring.py   merging, relevance, evidence, diversity
talent_mcp/tools.py     the six tools
talent_mcp/server.py    MCP over stdio (JSON-RPC 2.0), no SDK
talent_mcp/catalog.json where else to look: committees, rosters, rating agencies
bench/run_benchmarks.py three real searches, written to examples/
examples/               the raw output of those runs
```

## License

MIT. See `LICENSE`.
