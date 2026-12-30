# ReachPilot

**Say in one sentence whom you want to reach. ReachPilot finds the right firms, checks them against your needs, writes to them and
reminds you to ask again. For people it names the sites where they really are and opens the search there, already filled in.**

For people who need a plumber, a flat or a job, who want to make friends or find singers for their choir, for clubs, founders and companies. Everything runs on your
own computer.

[![CI](https://github.com/p2keshtidar/ReachPilot/actions/workflows/ci.yml/badge.svg)](https://github.com/p2keshtidar/ReachPilot/actions/workflows/ci.yml)

![The film: one sentence, checked matches in a 3D town, a quote as proof, a letter, the reply, and a flight from match to match](docs/reachpilot.webp)

*One minute, without sound, also [in full size to download](https://github.com/p2keshtidar/ReachPilot/raw/main/docs/reachpilot.mp4). It shows the real app with invented businesses. With real sources, ReachPilot searches OpenStreetMap, the German federal job board and official open
data about public contracts and research projects.*

## What you can do with it

| | |
|---|---|
| **Say what you need** in everyday words. "Our tap is dripping" leads to *Find a tradesperson: plumber*. 157 goals and 402 micro goals for private persons, companies and clubs, or step by step through a tree. | ![Start page](docs/screenshot-goal.png) |
| **See who fits, and why.** Every word of your request counts: "Zahnarzt für Angstpatienten samstags geöffnet" looks for dentists who treat anxious patients *and* open on Saturdays. Up to 160 websites are skimmed, the 40 most promising ones are read and checked against your criteria. Matches that show what you asked for come first, with the place where it stands; if none does, the app says so. Ask all of them one question, such as "Do they open on Saturdays?", and the sentence that answers it stands at every match. A map without a map service shows where they are, and a circle on it sets the distance. Or swipe through the matches like cards: every answer teaches the ranking. | ![Results](docs/screenshot-results.png) |
| **Get in touch the right way.** Letter ready to print or as a Word file, call list with one organisation at a time, email, form text. The app says what German law allows for your case. | ![One match](docs/screenshot-organisation.png) |
| **Paste the answer you got.** ReachPilot sees whether it is a yes, a no, an offer or a question, finds dates and prices, and drafts your reply. | ![Reading a reply](docs/screenshot-reply.png) |
| **Compare what came back.** Several restaurants have answered? Prices per person are multiplied by your group, with the sum shown, the cheapest first. What is not certain is not added up. | ![Replies compared](docs/screenshot-answers.png) |
| **Go there yourself.** The app reads opening hours from the open map, shows who is open right now and puts open doors first when you make calls. A round of visits gets an order that saves distance and avoids closed doors, on foot, by bicycle or by car, and a file for the phone. | ![A round of visits](docs/screenshot-tour.png) |
| **Forget nothing.** "Today" collects who has not answered yet, with a text to ask again, and what your standing searches found since yesterday. A page with numbers shows which way brings answers. | ![Today](docs/screenshot-today.png) |

**Just talk to it.** Say "Unser Wasserhahn tropft" into the microphone. The assistant asks for the town, starts the search, reports what it found and
goes on listening: "only those within five kilometres", "what about parking?", "write to the first three", "fly to the second". It hears and
speaks on your own computer (Whisper and Piper, optional), and it never invents an answer: rules and a small model understand the sentence, the
local language model is asked only when both are unsure, and everything said about a match is taken from what was found.

**Every search asks its own questions, in its own picture.** A table asks for the kitchen, the hour and the number of guests, a lawyer for the field of law and
the language, a hobby for the sport. What you have typed is chosen already, and a number beside many answers says how many places nearby have it. No answer is
decoration: it says where to look, what a match has to show, what comes first, or it stands in the message ("Budget: 8.000 €"). A restaurant is chosen at a
laid table, a roofer sits on the roof of a house, a move is loaded into a truck. Tap into the picture or on the answers: guests take their seats, the sun moves
with the hour, the radius grows around the town sign.

**Your matches in the real town.** The list and the town belong together: rest on a match and the camera flies there. The ground and the roofs
are aerial photos, twenty centimetres to a pixel, which the survey offices of all sixteen German states, Austria and Switzerland give away. Houses
and heights come from OpenStreetMap, and everything is drawn with WebGL and without a library. One click shows the photo from straight above,
north at the top, with street names and house numbers. The houses of your matches glow, and a planned round of visits can be flown from the air.
Another click turns the photo into a drawing with the light of the hour: drag the sun down and the whole app turns to night. Where OpenStreetMap does
not know a height, it is guessed from the neighbours. The fronts of the houses are made up, with as many storeys as fit.

![Frankfurt in 3D under its aerial photo, with invented matches](docs/screenshot-city.jpg)

![The same place from straight above](docs/screenshot-map.jpg)

**Stand in front of the door.** At every match a button leads down to the street, into a real photo: turn around, walk on with the arrows, zoom
in on a sign. The all-round photos are those of Panoramax, otherwise what people have filmed from cars and bicycles for KartaView, both under free
licences. A camera on a helmet leans, so the page looks for the upright walls in the picture and levels it; what is shaken or dark is left out.
About every fourth place in German towns has such a photo ([measured at 200](docs/eval.md)). Everywhere else you see the house from above, and one
click opens Google Street View at the same spot. With a key from your own Google account it appears inside the app.

**Where is a café missing?** Choose a trade and a town, and the real town is coloured by where it suits and where there is still room. A small
model has learned from 16 German towns what such businesses lie next to; on five towns it had never seen it tells real sites from any other house
in 84 % of comparisons, 76 % with the number of people alone. The Huff model from retail research adds how people spread over the competitors.
Click on any house and read the reasons in numbers. What the map cannot know (rents, permits, empty shops) stands next to it.

![Frankfurt coloured for a new café](docs/screenshot-spot.png)

**Practise before it counts.** The local model plays the business, the interviewer, the customer service: friendly, in a hurry or critical, with
a voice and a face that moves. The review is not an opinion of the model. Rules look for what matters in such a talk and show the sentence where
it happened, with fillers, share of speech and words per minute.

![A practice call with a face that listens](docs/screenshot-train.png)

**Whom can you reach with it?** Describe an offer or a concern in one sentence. The app names the audiences that fit out of 51, people as well as businesses, and says why, where they are (with a count from the map), when they listen, what convinces them and what puts them off. One click makes a campaign: a text of its own for every audience and channel, dated back from the day of your event, and a search for the places where your notice can hang.

![Audiences for a new café](docs/screenshot-audience.png)

**49 ways to get through to somebody.** A letter is only one of them. Drop in for two minutes, enclose a reply card, send a one-minute video, get introduced, or congratulate on a contract just won. For every match the app picks the ways that fit what it knows, fills in the text, marks what is left for you and says what German law allows. Whatever you tried shows up in the history and in the numbers. The ideas stand in a plain text file.

![Ways that fit one match, with the text filled in](docs/screenshot-ways.png)

**Big undertakings.** "We are getting married in Potsdam" starts five searches at once: venue, catering, photos, flowers, hair. Place, date and
number of guests are entered once, and one page shows what is found and what is done. Weddings, moving house, starting a company, renovating,
parties, holidays, a new baby or dog and a death in the family are built in, and a text file (`projects.txt`) takes more.

**The right source for each search.** Singles are on dating sites, flatmates on WG-Gesucht, owners of companies on LinkedIn. Every goal names the
sites that fit and says why. ReachPilot does not read those sites: a click opens the search in your own browser, filled in where the site allows
it, and a first message with gaps lies ready. Nothing is posted.

**Your own accounts.** Tick the sites where you have an account, and they come first in every search they fit. Whoever you find there is entered
with a link and a name, and gets a first message, a state and a reminder like any other match. Read in the contact list LinkedIn gives you, and
every company found shows whom you already know there. No passwords, no reading along, and all of it stays on your computer.

### If you do it for a company

All of this is optional. ReachPilot works for private persons, clubs and companies of any trade.

| | |
|---|---|
| **Write when there is a reason.** Who has just won a public contract, who works in an EU research project, who asks for offers right now: official open data give every message a true first sentence instead of a cold one. | ![Companies with an occasion](docs/screenshot-occasions.png) |
| **Set it up for a company in seconds.** Enter a web address. ReachPilot takes over address, offers and facts from there. Every offer becomes a search, on the map or on LinkedIn. | ![A company and its offers](docs/screenshot-company.png) |
| **From a stranger to a conversation on LinkedIn**, one step at a time, two people a day: whom to look for, what to write, what is allowed at this point. An offer only after a documented yes. | ![The way over LinkedIn](docs/screenshot-linkedin.png) |

## What makes it interesting

- **Two models, each for what it does well.** Finding the goal behind a sentence looks like work for a language model. A linear model that
  learns in half a second is just as good (68 % on unseen sentences, Llama 3.1 8B 69 %) and 2,000 times faster. Only when it is unsure, Llama
  is asked too, and both together reach 80 % ([how this was measured](docs/eval.md), including the test that was too kind at first).
- **Every word counts.** A real user typed "persiches Resturant" and got the forty nearest restaurants. So each word of a request is now used up:
  the town, the kind of place (almost 500 exact ones, from orthodontist to bowling alley), and what is left over has to be shown by a match. Facts that
  mappers note (terrace, dogs, stars, opening hours) count as proof, and so do other words for the same thing: a violin teacher answers "Geige".
  Among equals the nearer one comes first, and "gern Homeoffice" is a bonus, not a condition. Tested with 263
  real searches: 50 % of the matches shown first used to fit, now 93 % ([measurement](docs/eval.md)).
- **Read what the test calls right.** The first version of that test said 95 %. Reading all 1,961 matches by eye found about a hundred wrong ones it
  had let pass: a shop named "Autohaus Wollertz" for wool, a job in Düsseldorf for a book-keeper in Kassel. Now the test is stricter than before.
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
- **A website found by its proof.** Open data know companies by name and town. ReachPilot builds likely addresses, asks which exist and
  accepts one only if the site names the company and its town. In a test with 120 companies it found 69 websites and no wrong one. In four
  cases it even corrected the official entry ([measurement](docs/eval.md)).
- **Archives instead of queries.** Contracts and research projects are downloaded as whole archives and searched on your computer in
  milliseconds. Nobody learns which region or trade you are interested in, and the form counts matches while you type.
- **Legal by design.** Advertising by email, and also by LinkedIn message, needs consent in Germany (§ 7 UWG). The block is in the code, not in
  a hint. Letters are the default, objections go on a list that every later search respects. Calls to sole traders carry a warning since the European
  Court of Justice decided in November 2026 that they, too, must have agreed beforehand (C-528/25).
- **A room for everybody.** People register and log in, and each account has a database file of its own. No query has to remember whose data it
  may show, because the data of others are not in the file it asks. Passwords are kept as scrypt hashes, guessing is stopped after five tries, and
  connected accounts never hand over a password. Other websites, other computers and the home network stay out as well.
- **Fast for several people.** Eight searches started in the same second are all done within 17 seconds on a laptop, twelve within 24
  ([measurement](docs/eval.md#several-people-at-once)).

## How a search works

![While a search runs, the plane looks for matches, windows light up for every website read, and the radar shows where they are](docs/live.gif)

*A real search in real time, names hidden. While it runs, every dot is a real place and every change something the search has just done.
Map data © OpenStreetMap contributors.*

A search takes seconds, not minutes: in real searches 1 to 13 seconds for 15 matches on a laptop ([measurements](docs/eval.md)), and the
first matches appear before that. Most descriptions fill the form at once, without a language model. Code and a
small embedding model decide, the language model improves the texts afterwards while you already read the results. While you check the form,
ReachPilot asks the map for the place and kind of business and loads start pages. If you want the language model to read every match itself,
tick "Check thoroughly".

1. **Describe.** The sentence leads to a goal, the goal brings its own questions, places and criteria. A language model turns your description
   into a form, you check it. The search does not start while a necessary detail such as the place is missing.
2. **Find.** The words of the request decide which kinds of places are asked for, and which facts on the map. Public sources only: OpenStreetMap, public contracts and calls for offers, EU research projects, the job board of the
   Bundesagentur für Arbeit (titles, and full texts for your must-haves), your own CSV. Duplicates are merged. The app knows almost 700
   kinds of places by name, from butcher to winery. The public map server is often busy, so the places are read from the map tiles
   meanwhile: with the server switched off, 162 dentists around Mainz stood there after 4.4 seconds, with it there are 166. For students every student job nearby is looked at and sorted by field of work,
   because no word of "DevOps" says "computer science".
3. **Skim.** Start pages of up to 160 organisations are loaded side by side, respecting `robots.txt`. Code moves those to the front that name
   what you need, and those to the end that show what you do not want. If fewer than eight name it, pages about team and services are read too,
   and if the map knows nobody nearby who has it, the nearest ones within 50 km are added, and up to three of a rare kind within 100 km. For an application it is the page about jobs. Does nobody show it in the
   end, the app says so and opens the directory where you can look for exactly this.
4. **Read and check.** Homepage, pages about your criteria, contact and imprint. Each must-have criterion gets a verdict, with a quote where
   one was found.
5. **Rank.** Criteria check plus a transparent rule score, plus a logistic regression that learns from your 👍/👎.
6. **Write.** Code pairs passages of the posting with passages of your documents and quotes them, so a first text is there at once. The
   model then writes what is in between, unless you have edited the text already.
7. **Follow up.** Print, call or send, file what happened, get reminded, paste the answer. A search can also repeat itself once a day and
   tell only what is new.

## Quick start (demo, no API key, no internet)

```bash
git clone https://github.com/p2keshtidar/ReachPilot.git && cd ReachPilot
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
REACHPILOT_DEMO=1 uvicorn reachpilot.main:app
# open http://localhost:8000
```

The demo has no accounts. Otherwise the first account, made at the computer itself, takes over everything that was searched before.

### With a real model

```bash
cp .env.example .env        # choose REACHPILOT_LLM=ollama | anthropic | openai
./start.sh                  # starts the app and opens the browser; ./start.sh --icon puts it into the menu (Linux)
```

or with Docker (optionally with a local Ollama model):

```bash
cp .env.example .env
docker compose --profile ollama up --build
docker compose exec ollama ollama pull gemma4:e4b
docker compose exec ollama ollama pull embeddinggemma
docker compose exec app python -m reachpilot.users add you@example.org Your Name   # the first account
```

All places of Germany fit into one file on your computer. With it the app no longer waits for the public map server and finds craftsmen too:
`python scripts/build_places.py germany-latest.osm.pbf`. Work for customers uses only sources whose terms allow it: `./start.sh --business`,
see [docs/business.md](docs/business.md).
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
  S --> OD[Open data archives<br/>contracts, calls, research]
  OD --> H[Find website<br/>proof: name and town]
  BA & OSM & CSV & H --> D[Merge]
  D --> K[Skim up to 160 pages<br/>code only]
  K --> C[Criteria check<br/>language model, quotes verified]
  C --> R[Ranking<br/>rules + learned model]
  R --> W[Writer<br/>grounded in your documents]
  W --> G[Send policy<br/>§ 7 UWG]
  G --> L[Letter / call / email / form]
  G --> X[LinkedIn: six steps,<br/>offer only with consent]
  X --> T
  L --> T[Today: reminders]
  L --> A[Reply reader<br/>small linear model + rules]
  A --> T
```

| Module | Responsibility |
|---|---|
| `catalog.txt`, `concepts.py` | The tree of goals. New goals need no programming. |
| `phrases.txt`, `intent.py`, `textmodel.py`, `agent/goals.py` | Finding the goal behind a sentence: small model and second opinion. |
| `llm/` | One interface, four providers (Anthropic, OpenAI, Ollama, fake). JSON schema output, one repair attempt, cost meter. |
| `named.py`, `kinds.txt`, `spelling.py` | What a request asks for, word by word: the kind of place, the town, and details that a match has to show. A new kind is one line of text. |
| `told.py`, `same.txt`, `unlike.txt`, `facts.txt`, `times.py`, `food.py` | Whether a website or the map shows it: other words for the same thing, words that only look like it, 180 facts mappers note, opening hours, kitchens. |
| `fields.txt`, `choices.py`, `intake.py` | The questions of each search and what an answer does. A new question is one line of text. |
| `again.py` | An older search read with today's eyes: matches nobody has touched make way for those that fit. |
| `sources/`, `dedupe.py`, `addresses.py` | Job boards, OpenStreetMap (`kinds.py`: words for places, `tiles.py`: places from map tiles), open data, CSV; same organisation or not; postal addresses. |
| `ask_all.py` | One question to every match. The model only points at a line of the website, so no quote can be invented. |
| `opendata.py`, `occasions.py`, `geo.py` | Archives of public contracts and research projects as a local index, the occasion in plain words, distances without a server. |
| `homepage.py`, `people.py`, `employers.py` | The website of a company from its name, who runs it according to its imprint, size and kind of organisation. |
| `firm.py`, `path.py`, `numbers.py` | Profile of a company from its website, the steps over LinkedIn, which way brings answers. |
| `web/fetcher.py`, `agent/skim.py`, `agent/research.py` | Polite fetching, skimming many pages, reading few. |
| `agent/fit.py`, `agent/triage.py`, `ranking.py` | Verdicts with verified quotes, sorting titles, score and learning. |
| `writer.py`, `rag.py`, `agent/rewrite.py` | Grounded messages, your documents, changing tone and length. |
| `static/scene.js`, `static/travel.js` | The town above every page, without a library: seven layers with a camera, the light of the hour, the weather of the season, and the drive from one page to the next. |
| `static/play.js`, `static/deck.js` | What can be touched: houses that stand for matches, the plane, the sun, the distance on the radar, and the matches as a pile of cards. |
| `city.py`, `static/city.js`, `static/city-worker.js` | Reads vector tiles without a library; triangles, shaders, camera and flight over the real town. |
| `air.py`, `static/city-air.js` | Aerial photos of 17 survey offices: which one is in charge, borders between two of them, three carpets of different fineness. |
| `street.py`, `ui_street.py`, `static/street.js`, `static/street-worker.js` | Photos of the street from two free sources, turning and walking in them, levelling a leaning camera, Google Street View. |
| `talk.py`, `orders.txt`, `ui_talk.py`, `voice.py`, `static/talk.js` | The assistant: what a sentence means, the conversation, hearing and speaking on this computer. |
| `meaning.py`, `goals.npz`, `scripts/train_goals.py` | The goal of a sentence by its meaning: learned weights on top of a small embedding model. |
| `audience.py`, `audiences.txt`, `campaign.py`, `ui_audience.py` | Who an offer fits, and a search for each audience. `campaign.py`: texts of campaigns made before. |
| `where.py`, `where.txt` | The sites that fit each goal, the finished search links and the first message. |
| `accounts.py`, `finds.py`, `ui_accounts.py` | Own accounts, the LinkedIn contact list, and people found on other sites. |
| `ways.py`, `ways.txt` | 49 ways to approach somebody, chosen by what is known about a match. |
| `spots.py`, `spots.json`, `scripts/train_spots.py` | Where a trade is missing: features from the map, learned weights, the Huff model, reasons. |
| `train.py`, `static/train.js`, `static/voice.js` | Practising a conversation, the review by rules, hearing and speaking. |
| `static/route.js` | The form as four stops. |
| `pictures.py`, `pictures.txt`, `worlds.txt`, `ready.txt`, `static/world.js` | The picture above the questions, the little pictures on the answers and ready answers. Another word, place or world is one more line. |
| `social.py`, `frames.py` | Posting plans made before (new ones are not offered), claim checks, hand-written question posts, picture ideas. |
| `articles.py` | Finds the sender's own articles about a topic and picks paragraphs that can be understood on their own. |
| `projects.txt`, `projects.py` | Undertakings with several searches. |
| `quotes.py` | Prices from replies side by side, for the whole group. |
| `hours.py`, `tour.py` | Opening hours from the map with public holidays, and the order of a round of visits. |
| `desk.py`, `replies.py`, `letters.py`, `watch.py` | Reminders and history, reading replies, letters for a window envelope, standing searches. |
| `send/` | Which channel is allowed, and sending email. |
| `users.py`, `gate.py`, `space.py`, `ui_users.py` | Accounts, passwords and sessions; the door in front of all pages; a database and services for each user. |
| `linkedin.py` | Connecting LinkedIn by its official login. |
| `turns.py` | Whose search is next when many are waiting. |
| `security.py` | Keeps other websites and private network addresses out. |
| `pipeline.py`, `api*.py`, `ui*.py`, `views.py` | Orchestration, JSON API, server-rendered pages. |

## Tests and numbers

```bash
pytest -q        # 3900 tests, fully offline (HTTP mocked with respx, fake language model)
ruff check .
python scripts/evaluate_searches.py             # do the matches fit? 263 requests as real searches, needs the map file and the internet
python scripts/evaluate_choices.py               # does every answer in the form act on the search?
python scripts/evaluate_goals.py
python scripts/evaluate_models.py gemma4:e4b     # which local language model suits this computer
python scripts/evaluate_replies.py
python scripts/evaluate_titles.py
python scripts/evaluate_homepages.py
python scripts/evaluate_firms.py
```

Measurements of the goal finder, the reply reader, the skimming and the ranking are in [docs/eval.md](docs/eval.md).

## Known limits

- ReachPilot does not look up private individuals, publish posts, read social networks or send messages there. It opens the search, you look and write with your own account.
- Accounts are ready for several people, but the app has only been run on one computer. A public server also needs https in front of it, a privacy
  policy, and permission from the job boards, whose terms allow only searches of one's own (`REACHPILOT_BUSINESS=1` leaves them out).
- Connecting LinkedIn tells the app a name and nothing else: LinkedIn opens neither its search nor contacts to such apps. Meetup asks for a paid
  subscription before an app may connect. Searches open on these sites in your own browser, where you are logged in.
- Messages from an 8B model need editing. Larger models write better.
- Open data show who won a contract or joined a project, not who needs your offer. The occasion opens the conversation, no more.
- For every second or third company from the open data no website is found. Then the letter goes to the official address.
- OpenStreetMap knows many restaurants and few investors. What is not on the map is not found; your own CSV helps.
- "No online booking" means that none was found on the pages read. A tool that is not known yet can be missed.
- A place is called proven if the map or its website says so. Both can be out of date, and many small places have no website: those stay
  "not shown", even if they would fit.
- Three of four places have no free photo of the street yet, and some photos are years old: the date stands below. The photo service learns which
  corner of a town you look at, about two hundred metres wide, the survey office which square of the map. Neither learns what for.
- Many postings on the job board have no employer website. ReachPilot then links you to the posting instead of guessing an address.
- Texts and sources are German. The interface is also in English.

## Responsible use

- Only public business contact data, each with its source. From an imprint, the names of the management and nothing else about them.
- LinkedIn, Xing and other platforms that forbid it are never opened or read. ReachPilot suggests what to type, you do it.
- `robots.txt` is respected, at least one second between requests to the same site (half a second for the large sites of towns and chains, which
  hold the pages of many places), a User-Agent with your contact address.
- The interface of the job board is not an official product. Since 10 November 2026 the terms of the Bundesagentur für Arbeit forbid using
  interfaces without permission to collect data. ReachPilot asks it a few questions for your own job search and never for sales. Whoever
  wants to offer that to others needs the permission of the agency.
- No advertising email without consent (§ 7 UWG), enforced in `send/policy.py` and covered by tests. Letters name the source of the
  address and the right to object.
- Messages only state facts from your own words and documents. Read each one before it goes out.

This is not legal advice. Check the rules that apply to you before contacting people.

## Data sources

| Source | What for | Licence |
|---|---|---|
| [OpenStreetMap](https://www.openstreetmap.org/copyright) | Businesses near a place | ODbL, © OpenStreetMap contributors |
| [Bekanntmachungsservice](https://oeffentlichevergabe.de) of the federal government | Public contracts awarded, open calls | CC0 |
| [Fluent Emoji](https://github.com/microsoft/fluentui-emoji) | The little pictures on the answers | MIT, © Microsoft |
| [OpenFreeMap](https://openfreemap.org), [OpenMapTiles](https://openmaptiles.org) | Houses, streets and names for the 3D town, and the places when the map server is busy | ODbL, © OpenStreetMap contributors |
| Survey offices of the German states, [basemap.at](https://basemap.at), [swisstopo](https://www.swisstopo.admin.ch) | Aerial photos for the ground and the roofs of the 3D town | Open data: dl-de/by-2-0, dl-de/zero-2-0 or CC BY 4.0, the page names the office and its licence |
| [Panoramax](https://panoramax.fr) | All-round photos of streets | CC BY-SA 4.0, the page names who took the photo |
| [KartaView](https://kartaview.org) | Photos of streets, filmed from cars and bicycles | CC BY-SA 4.0, © Grab and KartaView Contributors |
| [Google Street View](https://developers.google.com/maps/documentation/embed/get-started) | Opened with a link, or inside the app with a key of your own | Terms of Google, nothing is stored |
| [Arbeitnow](https://www.arbeitnow.com/blog/job-board-api) | A second job board, searched on your computer | Free public interface, every match links back; ask the makers before commercial use |
| [Bricolage Grotesque](https://github.com/ateliertriay/bricolage) | The typeface of the headlines | SIL Open Font License 1.1 |
| [CORDIS](https://cordis.europa.eu) of the European Union | EU research projects and who works in them | CC BY 4.0, © European Union |
| [GeoNames](https://www.geonames.org) | Positions of postal codes in `reachpilot/postcodes.txt.gz` | CC BY 4.0 |

## License

MIT
