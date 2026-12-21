# Benchmarks: three real searches, before and after

The point of this file is that the numbers come from runs, not from opinion. Both
sets were produced against the live public sources on 2026-12-21, with the same
three queries, and the raw output of the "after" runs is in [`examples/`](examples).

- **Before**: version 0.1.0, the code that shipped the first version of the repo.
- **After**: version 0.2.0, this code.

Queries, exactly as run:

| # | profile | terms sent to the sources |
| --- | --- | --- |
| 1 | gente que estructura deuda para data centers | data center asset backed securities securitization |
| 2 | expertos en transformadores de potencia en Brasil | power transformer ageing Brazil |
| 3 | ingenieros de IA en fintech argentina | machine learning fintech Argentina |

## Results

| query | people | in the country asked for | with a title or role | with a public profile | largest share from one organization | duplicates | off-topic |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1 before | 1 | n/a | 0 | 0 | 100% | 0 | 1 of 1 (a paper on Islamic finance securitization) |
| 1 after | 6 | n/a | 3 | 0 | 33% | 0 | 1 of 6 (an executive with no recorded role) |
| 2 before | 10 | **0 of 10** | 0 | 0 | 30% | 0 | 0 (all about transformers, none in Brazil) |
| 2 after | 10 | **10 of 10** | 0 | 0 | 20% | 0 | 0 |
| 3 before | 10 | **0 of 10** | 0 | 0 | 20% | 0 | 10 of 10 (business-school papers from Tunisia, Bulgaria, Egypt) |
| 3 after | 10 | **10 of 10** | 0 | 4 | 20% | 0 | 0 |

"Off-topic" is a manual count on the saved output, not a formula: a person counts
as off-topic when neither their work nor their organization is about what was
asked.

What the tables do not show, and matters more than the counts:

- **Query 1** went from one wrong name to six people who are named, titled and
  tied to a document: the officer who signed the SEC filing of a data-center
  company. `Rachel Stack` (CFO, Cologix), `Hari Ravichandran` (CEO, Endurance),
  `Huapeng Wu` (CEO, Chindata).
- **Query 2** before returned transformer researchers in Glasgow, Kolkata,
  Manitoba and Queensland while the query said Brazil. After, the list is seven
  Brazilian organizations: USP, UFSM, UERJ, UFPR, CEPEL, CTEEP, Faculdades Dom Bosco.
- **Query 3** before returned no one in Argentina and no engineer at all. After,
  four of the ten have a GitHub profile with their company and what they work on,
  and the three ML engineers whose profile says so rank above the researchers.

## What changed

1. **Country is a filter, not a word.** The query parser reads the country
   (`Brasil` → `BR`) and OpenAlex is asked with `institutions.country_code:BR`.
   Crossref is asked with `query.affiliation=Brazil` and rows whose affiliation
   does not name the country are dropped.
2. **Literature is searched by work, not by author name.** Searching authors by a
   sentence matches names loosely and returned business-school professors for an
   engineering query. Searching *works* keeps the subject, and the subject gate
   ("the work must touch the first two words of the query") removes the rest.
3. **Two new legs.** SEC EDGAR signature blocks give a named officer with a title
   for the exact issuer, and GitHub gives engineers with a company. Neither
   existed before.
4. **A subject gate instead of a keyword count.** The old rule asked for two
   shared words, so "securitization" alone was enough to answer a question about
   data centers.
5. **Diversity.** At most two people per organization, so one lab cannot fill the
   list. The largest single-organization share fell from 30% to 20% on query 2
   and from 20% to 10% on query 3.
6. **Merging by name with an abbreviated byline.** "H. Schau" and "Hermann Schau"
   at the same company are one person; two "J. Silva" at different companies stay
   two.
7. **No padding.** A query with nothing good returns an empty list, a `warning`
   and the reason, and the count of what was dropped is in the result
   (`dropped.off_topic`, `dropped.same_organization`).

## Cost

Each query is a handful of requests against free endpoints. Cold, query 1 takes
about 19 s (ten filings, each read for its signature block); queries 2 and 3 take
7–15 s. With the disk cache warm, a repeat run is about a second. Nothing here
needs a key or a paid service.

## Reproduce it

```bash
export TALENT_MCP_UA='talent-mcp/0.2 (you@example.com)'
python3 bench/run_benchmarks.py
```

The script rewrites `examples/*.json`, `examples/*.md` and `examples/summary.json`
with whatever the sources answer that day. If a source is down, the run says so in
`errors` instead of guessing.

## Second pass: four kinds of noise, removed

The three reference queries above were already clean, so a wider set was run
after the first release: seven profiles, including queries where the answer was
thin or the sources were noisy. Every number below is from a live run of this
code against OpenAlex, Crossref, SEC EDGAR, Wikidata and GitHub on 2026-12-21.

| query | before | after |
| --- | --- | --- |
| product managers at fintechs in Mexico | 2 people, **0 in Mexico** (both at a US laboratory in New Mexico) | 0 people, with the warning that nothing cleared the bar |
| expertos en litio en Chile | 10 people, **2 duplicate names** (the same person from OpenAlex and Crossref) | 10 people, 0 duplicates, still 10 of 10 in Chile |
| climate risk analysts in Spain | 10 people, **9 with no country shown** | 10 people, 10 of 10 in Spain |
| blockchain developers in Argentina | 8 people, **2 of them GitHub logins** ("sergei-blockchain") | 7 people, one display name that happens to be a single word ("Alejo") |

What changed:

1. **The country is read as whole words.** The affiliation test was a substring
   test, so "New Mexico" counted as Mexico and a US national laboratory answered
   a query about Mexico. The same test now runs on word boundaries, and a source
   that publishes no country code gets the country its affiliation names
   ("Universidad de Chile" is Chile), which is also what the result shows.
2. **One person, one entry.** The same full name on the same document is the same
   person even when the two sources write the affiliation in different words
   (OpenAlex: "Universidad de Antofagasta; Centre for Biotechnology"; Crossref:
   "Laboratorio de Complejidad Microbiana ... Universidad de Antofagasta").
   Namesakes at different companies still stay apart.
3. **The role the query asks for counts.** "Ingenieros" in the query and "Machine
   Learning Engineer" in the profile are the same job, in different languages. A
   query that names a role now ranks the people whose record names it above a
   researcher who only shares the country: on query 3, the three engineers whose
   profile says "engineer" now come first.
4. **A login is not a name.** GitHub returns a display name only when the user set
   one; without it the entry is a handle, and this tool returns names.
