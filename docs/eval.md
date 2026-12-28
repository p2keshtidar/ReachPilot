# Measurements

Everything here can be repeated with the scripts in `scripts/`. Numbers that turned out worse than hoped are left in on purpose.

## Which local language model?

Five models on the same laptop (RTX 4070 with 8 GB, on mains power but charging), 25 December 2026, `scripts/evaluate_models.py`. Choosing: 47
sentences, pick the goal out of 157. Reading: 30 short texts of invented businesses, does the criterion hold, yes, no or unknown
(`eval/reading.tsv`). Titles: 127 real job titles, does it fit the search (`eval/titles.tsv`).

| Model | Size | Goal first / among three | Reading right | Quotes word for word | Titles, ROC-AUC | Time per post | Tokens per second |
|---|---|---|---|---|---|---|---|
| Llama 3.1 8B (until now) | 4.9 GB | 53 % / 72 % | 67 % | 73 % | 0.88 | 3.3 s | 29 |
| Ministral 3 8B | 6.0 GB | 55 % / 77 % | 70 % | 72 % | | 2.9 s | 40 |
| Qwen 3.5 4B | 3.3 GB | 70 % / 89 % | 87 % | 95 % | | 1.4 s | 60 |
| Qwen 3.5 9B | 6.6 GB | 72 % / 87 % | **90 %** | **100 %** | | 2.7 s | 36 |
| **Gemma 4 E4B** | 6.6 GB | **81 % / 94 %** | 80 % | 95 % | **0.97** | **1.0 s** | **78** |

Gemma 4 E4B is the new default: the most natural German, more than twice as fast as Llama 3.1, and best at choosing. Qwen 3.5 9B reads a little
more carefully, but 30 texts are too few to be sure of that difference. Gemma's weakness was numbers: "about half an hour" for 40 minutes.
Since then numbers written as words are checked like figures. Models with thinking are asked to answer without it.

## Which goal does a sentence mean?

The start page has to know that "Unser Wasserhahn tropft" means *Find a tradesperson: plumber*. There were 78 goals. Compared are plain
word search over the catalog, a small linear model over words and groups of letters (`reachpilot/intent.py`, learns from about 1,000
example sentences and 3,100 words in half a second), Llama 3.1 8B on a laptop GPU, which reads the list of all goals and can only
answer with goals that exist, and both together (`reachpilot/agent/goals.py`).

186 sentences nobody had looked at before the model was finished (`eval/goals_unseen.tsv`):

| Method | First answer right | Right one among three | Time per sentence |
|---|---|---|---|
| Word search | 28 % | 39 % | 2 ms |
| Small model | 69 % | 87 % | 1 ms |
| Llama 3.1 8B | 69 % | 81 % | 2.1 s |
| **Small model, Llama only if it is unsure** | **80 %** | **94 %** | 1 ms, 2 s for the unsure half |

The sentences were written by Llama 3.1 in two styles (complaining like a tired person, typing hastily) and labelled by hand without
knowing any answer. The small model calls itself sure for about half of them and is right nine times out of ten there.

On 24 December 2026 twelve goals for companies were added. More goals are easier to confuse: on the sentences above the small model now has
68 % and 85 %. On 44 new sentences for the new goals, written before the examples it learns from (`eval/goals_company.tsv`), it reaches
84 % and 98 %. They are from the same author as the examples, so the true value is lower.

In the evening 22 goals for everyday life followed, from cleaning and lost cats to pilot customers. Again the 66 test sentences
(`eval/goals_everyday.tsv`) were written before the examples. First measurement: 76 % and 94 %. The new goals pulled some older sentences
towards them ("buy a house" went to shops), so both sides got more examples, and a few of the unseen sentences were read for that. Now it is
92 % and 100 % on the 66 sentences and 68 % and 83 % on the unseen ones. Neither set is untouched any more.

What I learned on the way:

- **My first test was too kind.** On 60 sentences written by the same author as the training sentences (`eval/goals.tsv`) the small model got
  93 %. A first set of 308 sentences by Llama brought that down to 41 %. Part of it was the test: often several goals are right, but every
  sentence had only one label. With labels corrected by hand it was 68 %.
- **Then it got better for real.** Ignoring words that stand in every request ("I am looking for", "near me", names of cities) and adding
  general wordings ("become better known", "work more efficiently") helped. Made-up sentence frames in the training data did not.
- **Two weak judges with different mistakes are better than one.** Alone, both models are equally good. Together they win eleven points,
  because goals that both name come first.

On 25 December 2026, 44 goals came on top, 157 in all. Their 44 test sentences (`eval/goals_reach.tsv`) were written before the first run and avoid the
words of the goal on purpose ("Mein Vater kommt nicht mehr über den Wannenrand"). First measurement: 34 % and 59 %. After more everyday wordings in
`phrases.txt`, written with these misses in mind, it is 82 % and 93 %, so that set is no longer an unseen one. The older sets moved by three points at
most: 93 / 97, 89 / 98, 66 / 84 (never used for tuning), 84 / 98 and 94 / 100. In two old sentences a new goal was added as a right answer.

### By meaning, not by letters

Since 25 December 2026 a second small model helps: EmbeddingGemma turns the sentence into a vector, and one line of learned weights per goal
(`reachpilot/goals.npz`, 221 KB) turns that into points, which are added to those of the word model. It takes about 0.1 seconds.

| Sentences | Word model alone | With meaning |
|---|---|---|
| 186 by Llama 3.1, labels checked (`goals_unseen.tsv`) | 65 % / 80 % | **84 % / 90 %** |
| 940 new ones by Llama 3.1 for all 157 goals, labels not checked | 31 % / 42 % | **42 % / 50 %** |
| 44 of my own that avoid the words of the goal (`goals_reach.tsv`) | 80 % / 91 % | 98 % / 98 % |

The first set was used to choose the threshold from which an answer counts as sure, so it is not untouched. The second one is: many of its
sentences fit several goals or none ("Vereinsmitglieder gesucht"), so its low numbers say little on their own, but the gain is real. The app
calls itself sure for two sentences out of three. The second opinion of Llama 3.1, which used to help, adds nothing any more (41 % / 50 %
alone, 41 % / 49 % with it, 250 sentences) and is only asked when the meaning model is missing. That saves up to 2.5 seconds of waiting.

### Which audience fits an offer?

44 offers with the audiences that make sense, written before the first run (`eval/audiences.tsv`): the first suggestion was right for 80 %, one
of the first three for 95 %. Without the embedding model it is 66 % and 84 %. The sentences and the catalogue have the same author.

## What does a reply mean?

The reply reader (`reachpilot/replies.py`) is the same kind of small model plus rules, without a language model. 46 replies written by
Llama 3.1, labels checked by hand (`eval/replies_unseen.tsv`, `scripts/evaluate_replies.py`):

| | Right |
|---|---|
| **Before I had seen these replies** | **39 of 46 (85 %)** |
| After fixing the mistakes they showed | 45 of 46 |

Only the first line says something about strangers' replies: the second was measured on the same texts it was improved with. The mistakes
came from thanks and greetings, which stand in every no, and from a single "leider". Nobody in the set asks not to be contacted again,
because Llama did not manage to write that, so this kind is tested with my own examples only.

## How fast is a search, and what does the speed cost?

Until 24 December 2026 the language model read every match. Real search for a wedding restaurant in Freiburg, eight matches: 153 seconds.
Now code and a small embedding model (EmbeddingGemma, 600 MB) decide, and Llama 3.1 improves the first texts afterwards in the background.
Real searches through the app on the same laptop, 15 matches each, from pressing "Start search" to the finished list:

| Search | Seconds |
|---|---|
| Meeting room in Münster, form checked for 15 seconds | 4.6 |
| Cafés and hotels in Leipzig, started at once, map server slow | 13.1 |
| Electrician jobs in Leipzig | 1.3 |

Later the same day the needless waits went, the form is filled by code, and matches appear one by one. Measured in the browser, restaurant
for a wedding, 15 matches, laptop on battery or charging:

| Search | Form there | First match on screen | Done |
|---|---|---|---|
| Passau, started at once, map never asked before | 0.2 s | 6.0 s | 8.8 s |
| Trier, form checked for four seconds | 0.1 s | 3.0 s | 8.0 s |

If the map server does not answer within 2.5 seconds, ReachPilot takes up to 40 places per kind from the faster address search and says so.
A rare trade without such a selection still has to wait for the map.

Sorting job titles, 115 real titles for five professions, labelled by hand before any score was seen (`eval/titles.tsv`,
`scripts/evaluate_titles.py`):

| Way | Right (fits or not) | Time |
|---|---|---|
| Llama 3.1 | 90 % | 116 s |
| Words only | 98 % | under 0.1 s |
| Words and meaning | 98 % | 1.6 s |

The limits between "fits" and "does not fit" were chosen on these titles, for Llama as well, so new titles will do somewhat worse. The job
board had already searched by the same words, which helps the word comparison. The embedding model earns its place with other words for the
same work, such as "Pflegefachkraft" for "Krankenschwester". What is lost: a quick search judges a criterion of several words only by
sentences that contain or resemble it. For that there is the switch "Check thoroughly" in the form, which works as before.

## Several people at once

28 December 2026, laptop with 32 threads and the place file of Germany. Every account starts a different search in a different town within the same
second. First the way there, each arrangement measured once with twelve accounts:

| Version | Searches side by side | Last list after | Wrongly empty |
|---|---|---|---|
| Before | 12 | 11 s | 12 of 12 |
| Before | 6 | 29 s | 10 of 12 |
| Before | 3 | 33 s | 3 of 12 |
| Map read in one piece | 12 | 31 s | 0 |
| Map read in one piece | 6 | 32 s | 0 |

The map file was read row by row, and Python hands over to another thread at every row: 0.2 seconds became more than nine, and the search went on
without the map. Then all searches fetched websites through one connection pool, which looks through all its connections for every page. Now there
are 32. Every page also loaded all matches of the account only to count the open ones. The result, six searches side by side, three rounds each:

| People at once | First list after | Last list after |
|---|---|---|
| 6 | 9 s | 11 s |
| 8 | 10 to 12 s | 15 to 16 s |
| 12 | 15 s | 23 to 24 s |

So the limit of 20 seconds holds for eight searches started in the same second, not for twelve. What is left is Python itself, which uses little more
than one of the 32 threads. The language model improves the texts one after the other in the background, which takes minutes with many users.

## Is the website of a company found, and is it the right one?

The open data name companies with their town, but a website only for every fourth. `reachpilot/homepage.py` builds likely addresses from the
name and accepts one only if the site proves it. For 120 small and medium-sized companies with a known website, that answer was hidden from
the finder and compared afterwards (`scripts/evaluate_homepages.py`):

| Proof asked for | Same as in the open data | Other address | Nothing found |
|---|---|---|---|
| Full name with its legal form | 63 | 8 | 49 |
| **Name and town** | **65** | **4** | **51** |

I looked at the four other addresses by hand: two entries in the open data are mistyped, and two lead to a company of the same name in another
town, while the finder names the one from the right town. So 69 of 120 were found and none was wrong. With the weaker proof, a Müller
GmbH was taken for another one. The median was 5 seconds per company, 15 companies are looked up side by side.

## Filling the profile of a company from its website

`scripts/evaluate_firms.py` reads the websites of 100 small and medium winners of public contracts, chosen at random, and compares the result
with the official notice (24 December 2026):

| | Found |
|---|---|
| Website could be read | 98 of 100, median 5.4 s |
| Same postal code as in the notice | 80 of 98 |
| Same name, or one contained in the other | 70 of 98 |
| Phone number and email address | 82 of 98 each |
| At least one offer | 81 of 98, 5.6 on average |

I read all 28 differing names. Most are the parent company or another spelling ("AWO" for "Arbeiterwohlfahrt"). In a dozen cases the imprint
names no legal form, then the web address stands in for the name. The first run also took "Tätigkeit der AG" and "GmbH & Co. KG" for names, which
is fixed. Austrian and Swiss postal codes are not read yet. So the form asks the user to check everything once.

## Skimming before reading

Real search on 24 December 2026: lawyers for tenancy law within 25 km of Bonn, 205 on the map, eight read in full.

| | Matches that name tenancy law on their website |
|---|---|
| Reading the eight best by distance and contact data | 0 of 8 |
| Skimming 51 start pages first (27 s more) | 5 of 8 |

One search is an example, not a benchmark.

## Searching the job board by must-have

Job titles seldom name a required skill, but the job board also searches the full text of its postings. ReachPilot therefore
asks once more for every one-word must-have ("Werkstudent Python"). Real search on 24 December 2026, student job in AI, data
or backend near Frankfurt, Python required, ten postings read in full:

| Search | Postings that ask for Python |
|---|---|
| By job title only | 0 of 10 |
| By job title and must-have | 2 of 10 |

The job board had only these two. One search is an example, not a benchmark, and the model worded the job titles slightly
differently in the two runs.

## Ranking

Invented demo data set: 110 job postings, 33 labeled as fitting (generated by `scripts/make_demo_data.py`, measured with
`scripts/evaluate.py`). Learned = 5-fold cross-validation.

| Method | Precision@10 | ROC-AUC |
|---|---|---|
| Random | 0.30 | 0.50 |
| Rule score (keywords, region, similarity) | 0.70 | 0.85 |
| Rule + learned from feedback | 0.60 | 0.90 |

The learned model sees the text embedding as well, so it picks up preferences the rules cannot express
(here: the user dislikes support and sales roles even when they mention Python).
Precision@10 looks at only ten items and the labels contain 6 % deliberate noise, so ROC-AUC (ranking
quality over the whole list) is the more reliable number.

**Real results:** open a finished search, click "Treffer bewerten" and rate the matches in random order with the score hidden.
`python scripts/evaluate_real.py <search id>` then compares ReachPilot with the order of the job board itself and writes
totals only, no names or texts.

## The assistant

`scripts/evaluate_talk.py` checks what the assistant does with a sentence about the matches on the screen. On the first 27 sentences
(`eval/orders.tsv`) rules and language model got 12 right. The rules answered too eagerly, and the 8 billion model often chose a neighbouring order.
After the rules were tuned on these sentences, a second set of 21 (`eval/orders_unseen.tsv`) was written: rules and language model got 11.
Then a small model learned from about 150 examples (`reachpilot/orders.txt`). With it, 20 of the 21 are right, without asking the language model.
The examples were written by somebody who had seen the 21 sentences, so the true value is lower.

## Where is something missing?

`scripts/train_spots.py` learns from 16 German towns where 22 trades are, and is tested on five others (Freiburg, Kassel, Erfurt, Münster,
Karlsruhe). The number is the area under the ROC curve: how often a real site gets a higher value than a random house of the same town. 50 % would
be guessing. "People alone" uses only how many people live or work around.

| Trade | Sites learned from | Unseen towns | People alone |
|---|---|---|---|
| Café | 2557 | **84%** | 80% |
| Restaurant | 4855 | **81%** | 76% |
| Imbiss | 2465 | **86%** | 76% |
| Bäckerei | 1226 | **82%** | 72% |
| Bar oder Kneipe | 2072 | **86%** | 81% |
| Eisdiele | 327 | **89%** | 82% |
| Friseur | 2615 | **87%** | 80% |
| Kosmetikstudio | 1461 | **90%** | 83% |
| Apotheke | 635 | **86%** | 71% |
| Zahnarztpraxis | 946 | **83%** | 72% |
| Arztpraxis | 1803 | **83%** | 75% |
| Optiker | 487 | **95%** | 89% |
| Supermarkt | 1126 | **79%** | 67% |
| Blumenladen | 380 | **82%** | 71% |
| Buchhandlung | 316 | **94%** | 89% |
| Modegeschäft | 2104 | **94%** | 89% |
| Fahrradladen | 394 | **77%** | 70% |
| Yogastudio | 95 | **88%** | 86% |
| Kita | 1386 | **63%** | 59% |
| Tierarztpraxis | 102 | **60%** | 54% |
| Wäscherei | 336 | **88%** | 75% |
| Weinhandlung | 127 | **86%** | 79% |
| Average | | **84%** | 76% |

This shows that the model recognises places where such businesses are today. It does not show that a new one would do well there: nobody has opened
one because of it yet. Day care and vets are hardly better than guessing, and the page says so.

## Kitchens

On the evening of 25 December a real user typed "persiches Resturant" for Frankfurt three times, with the need repeated in the form, and got the
40 nearest restaurants each time, none of them Persian. The same words now lead to 18 places within 15 km and 20 within 25 km, all marked as
Persian on the map. Other real searches of that evening: Sushi in Leipzig 42 places, Indian food around Mainz 18, Ethiopian around Kassel 3 and one
more at 39 km. One in three restaurants in the German map data (38%) has no kitchen noted; those are found only if the name gives it away.

## Do the matches fit the request?

The kitchens were no exception. Of 202 short requests for all 105 goals that search, the form dropped a word in 161: "Kinderarzt" became any doctor,
"BMW Werkstatt" any garage, "Tennis" vanished. So the requests became a test. `eval/searches.tsv` holds 263 of them, written before their first run:
one or more per goal, some with typing errors, some in English, 46 about opening hours and facts on the map, 15 with several wishes at once. Every
line carries a pattern for what a good match has to show. `scripts/evaluate_searches.py` runs them as real searches, without a language model, and
looks for the pattern in the ten matches the page shows first: in the name, in the entry on the map and on the pages of the website. A match more than
50 km away from the town that was asked for counts as wrong, whatever it shows.

| | Before (f4e9012) | Now |
|---|---|---|
| Matches shown first that show what was asked for | 1,286 of 2,551 (50 %) | 1,780 of 1,914 (93 %) |
| Requests with at least eight of ten right | 92 of 259 (36 %) | 234 of 263 (89 %) |
| Matches marked as proven that are right | not marked | 909 of 935 (97 %) |
| Way to the first three matches, median | 2.6 km | 2.9 km |
| Median time of a search | 6 s | 8 s, the slowest 16 s |

"Now" is 28 December 2026: the same laptop and map file, three searches side by side. The old version was measured with the first, kinder patterns, so its
true value is lower still. Four requests it could not run, because it needed the language model to read them.

The run before this one had 241 requests in the second row and 98.5 % in the third. Then about 230 kinds of places were added (see
[Short names](#short-names-as-people-type-them)), and two decisions came with them that this test punishes. Of a rare kind the app now shows up to three
places between 50 and 100 km away instead of a single one, and everything beyond 50 km counts as wrong here. And where neither the map nor a website says
that a place is one, it is no longer shown: for a rehearsal room in Halle the list is empty now, before it held ten rooms of other kinds. What the numbers
do not say:

- The patterns are from the author of the app. After three runs eleven of them were widened, because they called right matches wrong ("Schildkröten"
  for reptiles). The run after that reached 95 %. Reading all of its 1,961 matches by eye found about a hundred wrong ones the patterns had let pass:
  "berat" was enough for a business consultant, "sport" for a gymnastics club, and for a book-keeper in Kassel nobody had checked whether the job
  was in Kassel. It was in Düsseldorf. So 49 patterns were rewritten, most of them stricter, the town became part of the test, and every
  kind of error found that way is a line in `tests/test_fitting.py`.
- The check looks at the app's own label too ("Karte: Hunde erlaubt"). Looked up again without it, 13 matches had no other proof. Nine were facts
  from the map under an English name, four were not, and those four are taken off.
- A word on a page is a sign, no guarantee. Whether the dentist is good with anxious patients, nobody has measured.
- For 11 requests no place nearby shows the wish, for example hot yoga in Frankfurt or a removal firm for pianos in Trier. The app says so
  instead of showing the nearest ones as if they fitted.

Most errors on the way were not missing matches but false proofs. "Lockeres Team" proved "Locken", "Montag geschlossen" a castle ("Schloss"), "vor
Hunderten von Jahren" a dog ("Hund"), "Autohaus Wollertz" sold wool, and "Folgt uns auf Instagram" made a shop an agency for social media.
Reading the quotes of a run found them, the totals did not.

The start page got better too. For the same 263 requests, typed without choosing a goal first, the first suggestion fits in 203 cases (before: 187), one of
the first three in 241 (217), and only 4 lead nowhere (29). The older test sentences stay where they were (84 % and 90 % on `goals_unseen.tsv`).

## Does every answer in the form act?

Each search asks its own questions (`reachpilot/fields.txt`), and an answer that changes nothing would be decoration. First the words themselves were
checked: how many of about 7,000 real websites of the right kind say them at all? 25 of 685 tradespeople promise a fixed price, 161 an offer without
obligation. So the first is gone and the second is there. Rare words stay where they decide everything, such as a lawyer who speaks Romanian.

Then `scripts/evaluate_choices.py` presses buttons: for each of the 554 goals that search one answer, two at once or another kind of place, chosen by
chance, in ten towns, and runs the search for real, without a language model. Counted are the ten matches the page shows first.

| Pressed, 28 December 2026 | Matches that show it, first pass | Second pass |
|---|---|---|
| Another kind of place | 1,994 of 2,079 (96 %) | 2,001 of 2,077 (96 %) |
| An answer that a match has to show | 1,148 of 3,084 (37 %) | 1,218 of 3,064 (40 %) |
| An answer that only puts matches first | 1,167 of 2,708 (43 %) | 1,358 of 2,728 (50 %) |

Both passes are 805 searches. After each of them all quotes were read, the rules became stricter, and matches the run itself had counted are left out here: 129
in the first pass, 48 in the second. The median was 10 seconds, the slowest took 16. An earlier version of this table said that every kind of place was
right. That was no check: the script asked whether the form had chosen it. Now the map or the website has to say so.

Two in five sound poor and are mostly the truth: hardly any lawyer in Kassel says on a website that Romanian is spoken. Where nobody shows it the app says so and
opens a web search with exactly these words. What an employer offers stands on the page about jobs, so that page is read now: "Bachelorarbeit" in Stuttgart
went from 1 to 6 of ten.

Again reading was worth more than counting. The quotes of the first run about people showed "Stellenausschreibung" as proof for a writing workshop, "AStA-nahe
Gruppen" for sewing, "It's all about visibility" for IT and a youth club for people over 60. And typed sentences were misread as a whole: "Unsere Bäckerei
sucht eine Verkäuferin" looked for bakeries, "wir wollen Vorbestellungen sammeln" for a wool shop ("Wolle"). For goals about the user's own matter only what
their own questions know counts now (`tests/test_people.py`).

### Short names, as people type them

Few people press buttons first. 1,088 short requests were written down, the kind "Facharzt für Orthopädie", "Laden für Angelbedarf" or "Imkerverein", and held
against the kind of place the app makes of them. About 230 kinds were missing or read as something wider. 285 of the names were then searched for real, in
14 towns, and every match was read. In 25 lists no single match showed that it was what had been asked for: museums for an alpaca farm, tailors for a
sailmaker, fitness studios for baseball. After the corrections 298 names were searched again. Two lists are left without a proof, and 16 are empty,
because the map knows no sailmaker in Nuremberg. There the app says so and opens the search elsewhere.

### Reading what counted as proof

Three checks without any request found more than the searches themselves:

- **Every word that counted.** For each of the 1,866 answers in the forms all words were listed by which 3,125 stored websites had proven it. About 56,000 of
  292,000 were wrong: "Workshops" by "maintenance work", "Tagungen" by "24 Stunden am Tag", "Kuchen" by "Küche". They are gone, and `unlike.txt` keeps the
  pairs.
- **Every name a pattern matches inside a word.** The 245 kinds of places were held against the names and values of 2.35 million places. The rule for the 886
  urologists also caught 972 neurologists, because "neurology" contains "urology". 77 brotherhoods of marksmen ("Schützenbruderschaft") were rowing clubs, 83
  district gyms ("Kreissporthalle") ice rinks, more than 700 building suppliers ("Baustoffe") fabric shops, and 1,607 public bookcases pubs.
- **Every website that several places share.** 8 of 21 swimming pools around Frankfurt had vanished, because one company runs most of them and one website
  counted as one organisation.

None of the 263 requests above asks for a urologist, a rowing club or an ice rink. A test only finds what somebody has thought of.

## Who needs what a customer sells?

`reachpilot/supplies.py` decides by contract code and title which winners of public contracts need one of 25 kinds of offers. The rules were
written while reading titles of 17,681 real awards (October to December 2026). Afterwards titles were drawn at random that had not been looked
at, and the author of the rules judged each one: would this winner plausibly need the offer?

| Sample | Titles | Plausible |
|---|---|---|
| All 25 kinds, 10 each | 250 | 220 (88%) |
| 16 kinds after the first corrections, 12 each | 192 | 166 (86%) |
| The 5 weakest after further corrections, 14 each | 70 | 60 (86%) |

Every sample led to corrections, so the last state is probably a little better than the table. Weakest is IT, where many notices buy licences
or servers. About one title in eight is wrong: somebody has to look at every report before a customer gets it.

## How often is there a photo of the street?

Ten places each, drawn at random from the shops, practices and restaurants of the map in 20 German towns, twelve large and eight smaller ones. The page
itself looked at all 200 on 28 December 2026.

| What the page shows | Places |
|---|---|
| An all-round photo (Panoramax) | 14 |
| A flat photo that shows the house (Panoramax) | 15 |
| A flat photo filmed from a car or a bicycle (KartaView) | 22 |
| No photo: the house from above, and Google one click away | 149 |

40 of the 200 have some photo of Panoramax within 60 metres, but a flat one often looks the other way. Of KartaView the app takes less than it could: with rides
from 9 km/h on, bends included, 63 places had one. Reading them showed why not: on foot and in a square nobody knows where the camera looks, and the
sign of a match hung over the wrong house. At 18 km/h and more it looks ahead. The photo stood there after 1.4 seconds (median), one in ten took longer
than four.

A camera on a helmet or a bicycle leans, and most of them do not write that down. The page finds it by the edges of walls, doors and lamp posts, which all
point to the same spot in the sky. In painted pictures the angle is right to about half a degree. Six real photos were found in which enough stands upright and
whose camera had noted its angle: four agree to about one degree, one differs by two and a half, and one, beside a wood, by almost five. The less stands
upright, the more the note of the camera counts.

## Which office has photographed a town?

Each state has its own service for aerial photos, and an office leaves white what lies beyond its border. The app goes by postal codes, in blocks written
from memory. 700 codes drawn at random were asked for at the services themselves: 694 answered with a complete photo. Of the other six, three lie at a border,
one block is shared by two states, one belongs to an insurance company whose code comes from another town, and one photo merely shows white roofs. Where a
photo has gaps, the page asks the next office and lays both on top of each other.
