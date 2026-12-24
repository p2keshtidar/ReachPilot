# ReachPilot

**Say in one sentence whom you want to reach. ReachPilot finds the right firms, checks them against your needs, writes to them and
reminds you to ask again. Or it plans posts and notices that reach many people at once.**

For applicants, sales people, clubs, founders, people who need a plumber or want to make friends. Everything runs on your own computer.

[![CI](https://github.com/p2keshtidar/ReachPilot/actions/workflows/ci.yml/badge.svg)](https://github.com/p2keshtidar/ReachPilot/actions/workflows/ci.yml)

![One sentence, the right goal, checked matches on a map, a letter, and an answer to the reply](docs/demo.gif)

*The demo uses invented businesses. With real sources, ReachPilot searches the German federal job board and OpenStreetMap.*

## What you can do with it

| | |
|---|---|
| **Say what you need** in everyday words. "Our tap is dripping" leads to *Find a tradesperson: plumber*. 79 goals and 203 micro goals for private persons, companies and clubs, or step by step through a tree. | ![Start page](docs/screenshot-goal.png) |
| **See who fits, and why.** Up to 90 websites are skimmed, the promising ones are read and checked against your criteria, each with a quote. A map without a map service shows where they are. | ![Results](docs/screenshot-results.png) |
| **Get in touch the right way.** Letter ready to print or as a Word file, call list with one organisation at a time, email, form text. The app says what German law allows for your case. | ![One match](docs/screenshot-organisation.png) |
| **Paste the answer you got.** ReachPilot sees whether it is a yes, a no, an offer or a question, finds dates and prices, and drafts your reply. | ![Reading a reply](docs/screenshot-reply.png) |
| **Forget nothing.** "Today" collects who has not answered yet, with a text to ask again, which posts are planned, and what your standing searches found since yesterday. | ![Today](docs/screenshot-today.png) |

For reaching many people it plans posts for social media, notices with tear-off strips, classified ads and profile texts: with a
calendar, ideas for pictures, and buttons to make a text shorter, friendlier or more formal.

## What makes it interesting

- **Two models, each for what it does well.** Finding the goal behind a sentence looks like work for a language model. A linear model that
  learns in half a second is just as good (69 % on unseen sentences, like Llama 3.1 8B) and 2,000 times faster. Only when it is unsure, Llama
  is asked too, and both together reach 80 % ([how this was measured](docs/eval.md), including the test that was too kind at first).
  Shrunk to 150 KB, the small model runs in the browser of the online demo.
- **Evidence or it does not count.** The language model (Llama 3.1 8B, local) judges each match against your criteria. Every verdict needs
  a quote that literally appears in the source, and code checks that. Unproven stays "unclear".
- **Skim first, then read.** There are 200 lawyers around Bonn. Reading the eight nearest found none who names tenancy law. Skimming the
  start pages in parallel first brought five of eight, each with a quote, for half a minute more.
- **Rules where rules are better.** Booking tools, capacities, dates, prices, addresses and single skills are found in code, because the
  model overlooked or miscalculated them too often.
- **Compare, don't judge alone.** Asked about one posting at a time, the model called a cashier job a match for "AI or software". Now it
  sorts titles side by side, in batches of ten, and only the right field is read in full.
- **The model may only rephrase.** Whatever a rewritten text, a post or a message says beyond your facts is cut or refused in code: numbers,
  links, weekdays, promises, superlatives, invented quotes.
- **Legal by design.** Advertising by email, and also by LinkedIn message, needs consent in Germany (§ 7 UWG). The block is in the code, not in
  a hint. Letters are the default, objections go on a list that every later search respects.
- **Closed to strangers.** There is no login, so other websites are kept out: cross-site requests and unknown hosts are refused, and the
  crawler cannot be led into the home network.

## How a search works

![The radar while a real search runs: every dot is a place, lit up as soon as its website names what is needed](docs/live.gif)

*A real search in real time, names hidden. While it runs, every dot is a real place and every change something the search has just done.
Map data © OpenStreetMap contributors.*

A search takes seconds, not minutes: in real searches 1 to 13 seconds for 15 matches on a laptop ([measurements](docs/eval.md)), and the
first matches appear before that. Most descriptions fill the form at once, without a language model. Code and a
small embedding model decide, the language model improves the texts afterwards while you already read the results. While you check the form,
ReachPilot asks the map for the place and kind of business and loads start pages. If you want the language model to read every match itself,
tick "Check thoroughly".

1. **Describe.** The sentence leads to a goal, the goal brings its own questions, places and criteria. A language model turns your description
   into a form, you check it. The search does not start while a necessary detail such as the place is missing.
2. **Find.** Public sources only: job board of the Bundesagentur für Arbeit (titles, and full texts for your must-haves), OpenStreetMap, your own CSV. Duplicates are merged.
3. **Skim.** Start pages of up to 90 organisations are loaded side by side, respecting `robots.txt`. Code moves those to the front that name
   what you need, and those to the end that show what you do not want.
4. **Read and check.** Homepage, pages about your criteria, contact and imprint. Each must-have criterion gets a verdict, with a quote where
   one was found.
5. **Rank.** Criteria check plus a transparent rule score, plus a logistic regression that learns from your 👍/👎.
6. **Write.** Code pairs passages of the posting with passages of your documents and quotes them, so a first text is there at once. The
   model then writes what is in between, unless you have edited the text already.
7. **Follow up.** Print, call or send, file what happened, get reminded, paste the answer. A search can also repeat itself once a day and
   tell only what is new.

## Online demo

`python scripts/build_demo.py` builds a static demo in `dist/`: invented businesses, real answers of Llama 3.1 that were recorded once
(`--record`), and the goal finder running live in the browser. No server, nothing stored, nothing loaded from third parties.
`.github/workflows/demo.yml` publishes it on GitHub Pages once Pages is switched on and the repository variable `DEMO` is `on`.

## Quick start (demo, no API key, no internet)

```bash
git clone https://github.com/p2keshtidar/ReachPilot.git && cd ReachPilot
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
REACHPILOT_DEMO=1 uvicorn reachpilot.main:app
# open http://localhost:8000
```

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
docker compose exec ollama ollama pull embeddinggemma
```

A step-by-step guide in German is in [docs/setup-local.md](docs/setup-local.md), the design with its decisions in
[docs/design.md](docs/design.md) (German).

## Architecture

```mermaid
flowchart LR
  Q[One sentence] --> I[Goal finder<br/>small model, asks the<br/>language model if unsure]
  I --> P[Profile<br/>language model + form]
  P --> S{Sources}
  S --> BA[Job board API]
  S --> OSM[OpenStreetMap]
  S --> CSV[Own CSV]
  BA & OSM & CSV --> D[Merge]
  D --> K[Skim up to 90 pages<br/>code only]
  K --> C[Criteria check<br/>language model, quotes verified]
  C --> R[Ranking<br/>rules + learned model]
  R --> W[Writer<br/>grounded in your documents]
  W --> G[Send policy<br/>§ 7 UWG]
  G --> L[Letter / call / email / form]
  L --> T[Today: reminders]
  L --> A[Reply reader<br/>small linear model + rules]
  A --> T
```

| Module | Responsibility |
|---|---|
| `catalog.txt`, `concepts.py` | The tree of goals. New goals need no programming. |
| `phrases.txt`, `intent.py`, `textmodel.py`, `agent/goals.py` | Finding the goal behind a sentence: small model and second opinion. |
| `llm/` | One interface, four providers (Anthropic, OpenAI, Ollama, fake). JSON schema output, one repair attempt, cost meter. |
| `sources/`, `dedupe.py`, `addresses.py` | Job board, OpenStreetMap, CSV; same organisation or not; postal addresses. |
| `web/fetcher.py`, `agent/skim.py`, `agent/research.py` | Polite fetching, skimming many pages, reading few. |
| `agent/fit.py`, `agent/triage.py`, `ranking.py` | Verdicts with verified quotes, sorting titles, score and learning. |
| `writer.py`, `rag.py`, `agent/rewrite.py` | Grounded messages, your documents, changing tone and length. |
| `social.py`, `frames.py` | Posting plans, claim checks, hand-written question posts, picture ideas. |
| `desk.py`, `replies.py`, `letters.py`, `watch.py` | Reminders and history, reading replies, letters for a window envelope, standing searches. |
| `send/` | Which channel is allowed, and sending email. |
| `security.py` | Keeps other websites and private network addresses out. |
| `pipeline.py`, `api*.py`, `ui*.py`, `views.py` | Orchestration, JSON API, server-rendered pages. |

## Tests and numbers

```bash
pytest -q        # 598 tests, fully offline (HTTP mocked with respx, fake language model)
ruff check .
python scripts/evaluate_goals.py
python scripts/evaluate_replies.py
python scripts/evaluate_titles.py
```

Measurements of the goal finder, the reply reader, the skimming and the ranking are in [docs/eval.md](docs/eval.md).

## Known limits

- ReachPilot does not look up private individuals, publish posts or send messages on social networks. You copy the text and read it first.
- One user, no login: made for your own computer, not for a public server.
- Messages from an 8B model need editing. Larger models write better.
- OpenStreetMap knows many restaurants and few investors. What is not on the map is not found; your own CSV helps.
- "No online booking" means that none was found on the pages read. A tool that is not known yet can be missed.
- Many postings on the job board have no employer website. ReachPilot then links you to the posting instead of guessing an address.
- Texts and sources are German. The interface is also in English.

## Responsible use

- Only public business contact data, each with its source. No scraping of LinkedIn, Xing or other platforms that forbid it.
- `robots.txt` is respected, at least 2 seconds between requests to the same site, a User-Agent with your contact address.
- No advertising email without consent (§ 7 UWG), enforced in `send/policy.py` and covered by tests. Letters name the source of the
  address and the right to object.
- Messages only state facts from your own words and documents. Read each one before it goes out.

This is not legal advice. Check the rules that apply to you before contacting people.

## License

MIT
