# ReachPilot

**Reach the people who matter to you: directly, by finding and contacting the right jobs or businesses, or widely, with a
posting plan for social media. For applicants, sales people, companies, clubs, anyone with something to say.**

[![CI](https://github.com/p2keshtidar/ReachPilot/actions/workflows/ci.yml/badge.svg)](https://github.com/p2keshtidar/ReachPilot/actions/workflows/ci.yml)

![ReachPilot demo: describe, check the details, see ranked results with evidence](docs/demo.gif)

*The demo uses invented businesses. With real sources, ReachPilot searches the German federal job board and OpenStreetMap.*

| Reach firms, one by one | Reach people, many at once |
|---|---|
| find a job | promote an offer |
| apply on your own initiative | promote an event, with a countdown to the date |
| win customers | find staff |
| find partners | get found by employers |
| find sponsors | win members or helpers |
| get quotes | become known for a topic |
| find a venue | be visible locally: places that display your flyer |
| contact the local press | |

Each of the 15 plans brings its own questions, suggested places, wording and rhythm of posts (`reachpilot/concepts.py`).

One click leads from a search to a posting plan for the same goal and back. Everything runs on your own computer; with a
local model, your documents stay there.

## What makes it interesting

- **Evidence or it does not count.** A small local model (Llama 3.1 8B) judges each match against your must-have criteria.
  Every verdict needs a quote that literally appears in the source; code checks that, not the model. Unproven stays "unclear".
- **Rules where rules are better.** Embedded booking tools, reservation forms and single skills such as "Python" are
  detected in code, because the model overlooked them too often. The model does what rules cannot: judge the main task.
- **Compare, don't judge alone.** Asked about one posting at a time, the model called a cashier job a match for "AI or software".
  Now it first sorts all titles side by side, in batches of ten, and only the right field is read in full.
- **The model suggests, code checks, you decide.** In the form it proposes search words, each with its live number of postings,
  and skills that really appear in your CV. If a search finds too little, it tries new words by itself.
- **Fast on a laptop.** Websites are read side by side while the model already judges the first ones, code decides what it can
  without the model, and long pages are shortened to what matters. On my laptop, 12 restaurants were ranked in 24 seconds.
- **Closed to strangers.** There is no login, so other websites are kept out: cross-site requests and unknown hosts are refused,
  the crawler cannot be led into the home network, and deleting a search deletes every contact found.
- **Works with small models.** Words instead of numeric scores, strict JSON schemas, one repair attempt, and the slow steps
  only for matches worth it.
- **Posts without made-up claims.** Numbers, weekdays, links, promises and superlatives that are not in your facts are cut in
  code. Part of every plan does not advertise at all. Those question posts are hand-written frames, because the 8B model
  produced questions like "How do you attend a concert if you are not in the choir?". The model writes only what it can do well.
- **Legal by design.** German law forbids cold advertising emails (§ 7 UWG). The block is in the code, not in a hint.

## What it does

1. **Describe:** in your own words ("I sell an online reservation system to restaurants in Frankfurt…").
   An LLM turns that into a target profile. You check it in a form, answer a few questions and add must-have criteria.
   The search does not start while a necessary detail such as the place is missing. The model suggests more search words
   and warns about words that currently find nothing.
2. **Find:** public sources only. Jobs come from the job board of the Bundesagentur für Arbeit, organisations from
   OpenStreetMap or your own CSV. Every job title and place is searched on its own; duplicates are merged.
3. **Read:** the full job posting, or the organisation's website (homepage, pages about your criteria, contact, imprint),
   respecting `robots.txt` and waiting between requests.
4. **Check:** each must-have criterion gets a verdict with a quote. Whoever fails one is sorted out, with the reason shown.
5. **Rank:** criteria check plus a transparent rule score (similarity, keywords, region), plus a logistic regression that
   learns from your 👍/👎. Every score comes with reasons.
6. **Write:** code pairs passages of the posting with passages of your documents and quotes them; the model only writes the
   sentences in between. Invented skills, links, numbers or experience borrowed from the posting are cut out in code.
7. **Send, legally:** applications go out by email after you approve the batch. For sales and requests you get call lists and
   texts instead; email only goes to contacts you marked as consenting or existing customers, one approval each.

| Check the details first | Every match with evidence |
|---|---|
| ![Form with must-have criteria](docs/screenshot-criteria.png) | ![Result page of one organisation](docs/screenshot-organisation.png) |

## Online demo

`python scripts/build_demo.py` builds a static demo in `dist/`: invented businesses, but real answers of Llama 3.1 that were
recorded once (`--record`). It needs no server and no model, stores nothing and loads nothing from third parties.
`.github/workflows/demo.yml` publishes it on GitHub Pages once Pages is switched on and the repository variable `DEMO` is `on`.

## Quick start (demo, no API key, no internet)

```bash
git clone https://github.com/p2keshtidar/ReachPilot.git && cd ReachPilot
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
REACHPILOT_DEMO=1 uvicorn reachpilot.main:app
# open http://localhost:8000
```

The demo uses invented organisations and websites and a rule-based stand-in for the LLM.

### With a real model

```bash
cp .env.example .env        # choose REACHPILOT_LLM=ollama | anthropic | openai
uvicorn reachpilot.main:app
```

or with Docker (optionally with a local Ollama model):

```bash
cp .env.example .env
docker compose --profile ollama up --build
docker compose exec ollama ollama pull llama3.1
```

A step-by-step guide in German is in [docs/setup-local.md](docs/setup-local.md), the design with its decisions in
[docs/design.md](docs/design.md) (German).

## Architecture

```mermaid
flowchart LR
  U[Description] --> P[Profile builder<br/>LLM → TargetProfile]
  P --> S{Sources}
  S --> BA[BA job board API]
  S --> OSM[OpenStreetMap]
  S --> CSV[Own CSV]
  BA & OSM & CSV --> D[Dedupe / merge]
  P -.-> F[Form: user checks<br/>and completes]
  F -.-> S
  D --> R[Research<br/>polite fetcher]
  R --> C[Criteria check<br/>LLM verdicts, quotes verified in code]
  C --> K[Ranker<br/>rules + learned model]
  R --> W[Writer<br/>RAG over your documents]
  K --> UI[Web UI + feedback]
  W --> UI
  UI --> G[Send policy<br/>§ 7 UWG guard]
  G --> E[SMTP / call list / copy]
```

| Module | Responsibility |
|---|---|
| `llm/` | One interface, four providers (Anthropic, OpenAI, Ollama, Fake). JSON-schema output, one repair retry, cost meter. |
| `embed.py` | Embeddings: offline hashing embedder, Ollama or OpenAI. |
| `sources/`, `dedupe.py` | Job board, OpenStreetMap, CSV; identity by registrable domain (ignoring shared ATS domains) or name and city. |
| `web/fetcher.py`, `agent/research.py` | Polite fetching (robots.txt, per-domain delay), choice of pages, facts that must appear on the page. |
| `agent/triage.py`, `agent/assist.py` | Sorting titles side by side, new search words, checked suggestions for the form. |
| `social.py` | Posting plan: topics, posts per platform, limits, claim check, dates, CSV and calendar export. |
| `agent/fit.py` | Verdict per criterion with a verified quote, sorting out, relevance. |
| `ranking.py`, `scripts/evaluate.py` | Features, rule score, learned model, evaluation. |
| `rag.py`, `writer.py` | Document store and grounded message writing. |
| `send/` | Channel choice and the send policy (the legal guard rail), SMTP, call list. |
| `concepts.py` | The 15 plans behind the two doors. |
| `security.py` | Keeps other websites and private network addresses out. |
| `pipeline.py`, `api.py`, `ui.py` | Orchestration, JSON API, server-rendered pages. |

## Evaluation

**Synthetic set** (110 invented postings, runs in CI, see [docs/eval.md](docs/eval.md)):

| Method | Precision@10 | ROC-AUC |
|---|---|---|
| Random | 0.30 | 0.50 |
| Rule score | 0.70 | 0.85 |
| Rule + learned from feedback | 0.60 | 0.90 |

Learning improves the overall ranking (AUC), because it picks up a preference the rules cannot express. The top ten alone
do not get better on this small, deliberately noisy set.

**Real results:** open a finished search, click "Treffer bewerten" and rate the matches in random order with the score hidden.
`python scripts/evaluate_real.py <search id>` then compares ReachPilot with the order of the job board itself and writes
totals only, no names or texts.

## Tests

```bash
pytest -q        # 277 tests, fully offline (HTTP mocked with respx, fake LLM)
ruff check .
```

## Known limits

- ReachPilot does not publish posts or send direct messages on social networks. You copy the text and read it first.
- One user, no login: made for your own computer, not for a public server.
- Messages from an 8B model need editing. Larger models write better.
- "No online booking" means that none was found on the pages read. A tool that is not known yet can be missed.
- Many postings on the Bundesagentur job board have no employer website. ReachPilot then links you to the posting
  (apply through the portal) instead of guessing an address. Addresses on job boards and applicant-tracking systems
  are never used as employer contacts.
- The sender-claim check is a heuristic: it catches invented skills, degrees, roles and numbers in sentences about you,
  not every possible exaggeration. Read each message before you approve it.

## Responsible use

- Only public business contact data, each with its source URL. No scraping of LinkedIn, Xing or other platforms that forbid it.
- `robots.txt` is respected, at least 2 seconds between requests to the same site, a User-Agent with your contact address.
- No automatic advertising emails without consent (§ 7 UWG). This is enforced in `send/policy.py` and covered by tests.
- Messages only state facts from your own documents.

This is not legal advice. Check the rules that apply to you before contacting people.

## License

MIT
