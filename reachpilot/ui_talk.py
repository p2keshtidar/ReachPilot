"""The conversation: what the assistant answers, and what it does on the page or starts in the background."""

import re
from urllib.parse import urlencode

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlmodel import Session, select

from reachpilot import talk
from reachpilot.api import draft_in_background, fill_at_once, get_second_opinion, run_in_background
from reachpilot.api_desk import CallIn, TrackIn, call, track
from reachpilot.concepts import BY_ID, get
from reachpilot.db import get_session
from reachpilot.desk import desk, set_due, workday
from reachpilot.firm import sender_of
from reachpilot.geo import at_postcode, is_known_place
from reachpilot.i18n import translator
from reachpilot.instant import demands, places_in
from reachpilot.intent import find_goals, micro_goal, notice
from reachpilot.models import Campaign, Feedback, Organisation
from reachpilot.pipeline import rescore_campaign, write_up
from reachpilot.profile import TargetProfile, missing_fields
from reachpilot.projects import begin, kinds, recognise
from reachpilot.quotes import group_size, quotes_for
from reachpilot.said import speaker
from reachpilot.spots import TRADES
from reachpilot.ui_projects import _run as run_project
from reachpilot.views import campaign_view
from reachpilot.ways import done as ways_gone
from reachpilot.ways import for_match, ways

router = APIRouter(prefix="/api")


class Turn(BaseModel):
    """The browser keeps the thread of the conversation, the server forgets it after every answer."""

    text: str = Field("", max_length=600)
    lang: str = "de"
    page: int = 0  # search on the screen
    org: int = 0  # match on the screen, or the one the talk was about
    asking: str = Field("", max_length=20)  # what the last question was about: goal, place, must
    wish: str = Field("", max_length=600)
    concept: str = Field("", max_length=120)
    queue: list[int] = Field(default_factory=list, max_length=20)  # matches still to come
    arrived: bool = False  # the search the assistant started has just finished


class Option(BaseModel):
    text: str
    say: str = ""


class Answer(BaseModel):
    say: str
    options: list[Option] = []
    go: str = ""
    act: list[dict] = []  # for the page: filter, light, city ...
    html: str = ""  # only from our own texts: helplines with links
    asking: str = ""
    wish: str = ""
    concept: str = ""
    org: int = 0
    queue: list[int] = []


def _choices(*texts: str) -> list[Option]:
    return [Option(text=t) for t in texts if t]


@router.post("/talk")
def answer(turn: Turn, request: Request, tasks: BackgroundTasks, session: Session = Depends(get_session)) -> Answer:
    en = turn.lang == "en"
    t = _Talk(request.app, session, tasks, turn, lambda german, english: english if en else german)
    return t.arrived() if turn.arrived else t.answer()


class _Talk:
    def __init__(self, app, session: Session, tasks: BackgroundTasks, turn: Turn, say) -> None:
        self.app, self.session, self.tasks, self.turn, self.L = app, session, tasks, turn, say
        self.text = " ".join(turn.text.split())
        self.meaning = self.app.state.services.meaning
        self.own = speaker("en" if turn.lang == "en" else "de")
        self.hits: list[dict] = []
        camp = session.get(Campaign, turn.page) if turn.page else None
        if camp and camp.mode != "audience" and camp.status in ("ready", "running", "drafting"):
            view = campaign_view(session, camp.id)
            self.hits = [o for o in view["organisations"] if not (o["fit"] or {}).get("rejected")]
        self.camp = camp

    # --- the way to a search ---------------------------------------------------------------------------------------------------------------

    def answer(self) -> Answer:
        L, text, turn = self.L, self.text, self.turn
        if not text:
            return self.hello()
        if special := notice(text):
            html = translator(turn.lang)(f"notice_{special}")
            return Answer(say=re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html)).strip(), html=html)
        if scene := talk.practice(text):
            org = f"?org={turn.org}" if turn.org and scene in ("call", "interview") else ""
            return Answer(say=L("Gute Idee. Ich spiele die andere Seite.", "Good idea. I play the other side."), go=f"/train{org}")
        if trade := talk.opening(text):
            town, name = self._town(text), TRADES[trade].name[1 if turn.lang == "en" else 0]
            if not town:
                return Answer(say=L(f"{name}, spannend. In welcher Stadt?", f"{name}, interesting. In which town?"), asking="spot", concept=trade)
            return self.spot(trade, town)
        if turn.asking == "spot" and turn.concept in TRADES and (town := self._town(f"in {text.strip(' .!?')}") or self._town(text)):
            return self.spot(turn.concept, town)
        ids = [o["id"] for o in self.hits]
        order = talk.command(text, [o["name"] for o in self.hits], ids.index(turn.org) + 1 if turn.org in ids else 0)
        if order.order == "help" and not turn.asking:
            return self.hello()
        if order.order == "new":
            if goals := find_goals(rest := talk.after_new(text), meaning=self.meaning):  # "Vergiss das, ich brauche einen Zahnarzt"
                return self.goal(rest, goals[0].id)
            return Answer(say=L("Gern. Was brauchst du?", "Sure. What do you need?"), go="/")
        if order.order == "today" and not turn.asking:
            return self.today()
        if turn.asking == "place":
            return self.place(text)
        if turn.asking == "must":
            return self.must(text)
        if turn.asking == "goal" and turn.wish:
            chosen = next((c for c in BY_ID.values() if text in (self._name(c.id), c.id)), None)
            if chosen:
                return self.goal(turn.wish, chosen.id)
        if self.hits and turn.org in ids and (way := next((w for w in ways() if text in w.title), None)):
            return Answer(
                say=L(f"{way.title[0]}: {way.why[0]}", f"{way.title[1]}: {way.why[1]}"), go=f"/orgs/{turn.org}#way-{turn.org}-{way.id}", org=turn.org
            )
        if self.hits:
            if order.order != "none":
                return self.work(order)
            if done := self.unusual(text):
                return done
        return self.wish(text)

    def unusual(self, text: str) -> Answer | None:
        """An order no rule knows: first the small model, then the language model. None: it is a new wish."""
        goals = find_goals(text, meaning=self.meaning)
        if talk.is_wish(text) and goals and goals[0].sure:
            return None
        names = [o["name"] for o in self.hits]
        order, sure = talk.guess(text, names)
        if sure and order.order == "new":
            return self.goal(rest, found[0].id) if (found := find_goals(rest := talk.after_new(text), meaning=self.meaning)) else None
        if sure:
            order.place = next(iter(places_in(text)), "")
            return self.work(order)
        if goals and goals[0].sure:
            return None
        order = talk.read(text, names, self.app.state.services.llm)
        if order.order in ("none", "new"):
            return None
        if order.order in talk.CHANGES:  # the language model guesses well, but not well enough to act on its own
            meant = talk.CHANGES[order.order][1 if self.turn.lang == "en" else 0]
            if order.which:
                meant += f" ({self._names([self.hits[i - 1] for i in order.which])})"
            return Answer(
                say=self.L("Meinst du das?", "Do you mean this?"), options=_choices(meant, self.L("Nein, etwas anderes", "No, something else"))
            )
        return self.work(order)

    def spot(self, trade: str, town: str) -> Answer:
        name = TRADES[trade].name[1 if self.turn.lang == "en" else 0]
        return Answer(
            say=self.L(
                f"Ich färbe {town} für dich ein: {name}. Je heller, desto spannender.", f"I colour {town} for you: {name}. The brighter, the better."
            ),
            go=f"/spot?{urlencode({'trade': trade, 'place': town})}",
        )

    def _name(self, concept: str) -> str:
        return get(concept).title[1 if self.turn.lang == "en" else 0]

    def hello(self) -> Answer:
        L = self.L
        if self.hits:
            return Answer(
                say=L(
                    "Ich kann die Treffer filtern, erklären, vergleichen und anschreiben. Sag zum Beispiel:",
                    "I can filter, explain and compare the matches and write to them. Say for example:",
                ),
                options=_choices(
                    L("Welcher ist der beste?", "Which one is the best?"),
                    L("Nur die geöffneten", "Only those open now"),
                    L("Schreib den ersten drei", "Write to the first three"),
                    L("Zeig mir die Stadt in 3D", "Show me the town in 3D"),
                ),
            )
        return Answer(
            say=L(
                "Hallo! Sag mir einfach, was du brauchst. Ich frage nach, wenn etwas fehlt.",
                "Hello! Just tell me what you need. I ask if anything is missing.",
            ),
            options=_choices(
                L("Unser Wasserhahn tropft", "Our tap is dripping"),
                L("Wir heiraten im Juni in Potsdam mit 60 Gästen", "We are getting married in Potsdam in June"),
                L("Was steht heute an?", "What is up today?"),
            ),
        )

    def today(self) -> Answer:
        L, d = self.L, desk(self.session)
        if not d.open:
            return Answer(say=L("Heute wartet nichts auf dich.", "Nothing is waiting for you today."), go="/today")
        names = ", ".join(x.org.name for x in d.due[:3])
        many = (
            L(f"Heute stehen {d.open} Dinge an.", f"{d.open} things are up today.")
            if d.open > 1
            else L("Heute steht eine Sache an.", "One thing is up today.")
        )
        return Answer(say=many + (L(f" Zuerst: {names}.", f" First: {names}.") if names else ""), go="/today")

    def wish(self, text: str) -> Answer:
        L = self.L
        if kind := recognise(text):
            place = self._town(text)
            if not place:
                return Answer(
                    say=L(f"{kind.title[0]}, schön! In welcher Stadt?", f"{kind.title[1]}, lovely! In which town?"), asking="place", wish=text
                )
            return self.undertaking(kind, text, place)
        goals = get_second_opinion(self.app).goals(text)
        if not goals:
            return Answer(
                say=L(
                    "Das habe ich nicht verstanden. Sag es bitte in einem Satz: Wen oder was suchst du, und wo?",
                    "I did not understand that. Please say it in one sentence: whom or what are you looking for, and where?",
                ),
                options=self.hello().options,
            )
        if goals[0].sure or len(goals) == 1:
            return self.goal(text, goals[0].id)
        return Answer(
            say=L("Was davon meinst du?", "Which of these do you mean?"),
            options=[Option(text=self._name(g.id), say=g.id) for g in goals[:4]],
            asking="goal",
            wish=text,
        )

    def _town(self, text: str) -> str:
        """A town the app knows. Names on a map are asked only when nothing else is left."""
        named = places_in(text)
        if town := next((p for p in named if is_known_place(p)), ""):
            return town
        if code := re.search(r"\b\d{5}\b", text):
            if found := at_postcode(code[0]):
                return found[2]
        ask = getattr(self.app.state.services.sources.get("openstreetmap"), "is_town", None)
        return next((p for p in named if ask and ask(p)), "")

    def goal(self, text: str, concept: str) -> Answer:
        L, c = self.L, get(concept)
        if c.mode != "audience" and not self._town(text) and not re.search(r"homeoffice|remote", text, re.I):
            return Answer(
                say=L(f"{c.title[0]}, alles klar. In welcher Stadt?", f"{c.title[1]}, all right. In which town?"),
                asking="place",
                wish=text,
                concept=c.id,
            )
        if c.mode in ("inquiry", "sales") and not demands(text) and c.nice:
            return Answer(
                say=L("Worauf kommt es dir an?", "What matters to you?"),
                options=[Option(text=L("Egal, such los", "Never mind, just search"), say="egal"), *_choices(*c.nice[:3])],
                asking="must",
                wish=text,
                concept=c.id,
            )
        return self.start(text, c.id)

    def place(self, text: str) -> Answer:
        L, turn = self.L, self.turn
        clean = re.sub(r"\b(?:in|bei|um|nahe|bitte|der nähe von|please|near)\b", " ", text, flags=re.I)
        clean = re.sub(r"[^\w\s-]", " ", clean).strip()
        named = " ".join(w[:1].upper() + w[1:] if w.islower() and len(w) > 3 else w for w in clean.split())
        town = self._town(f"in {named}") or self._town(text) or (named if is_known_place(named) else "")
        if not town:
            return Answer(
                say=L(
                    f"„{named}“ kenne ich nicht. Sag mir eine Stadt oder eine Postleitzahl.",
                    f"I do not know “{named}”. Tell me a town or a postal code.",
                ),
                asking="place",
                wish=turn.wish,
                concept=turn.concept,
            )
        wish = f"{turn.wish.rstrip(' .!?')} in {town}"
        if km := talk.command(text, []).km:
            wish += f", {km:g} km"
        if not turn.concept and (kind := recognise(turn.wish)):
            return self.undertaking(kind, turn.wish, town)
        return self.goal(wish, turn.concept) if turn.concept in BY_ID else self.wish(wish)

    def must(self, text: str) -> Answer:
        never = re.fullmatch(
            r"(?i)\W*(?:egal|nein|nichts|nö|keine ahnung|weiß nicht|such.*|los.*|no|nothing|never mind.*|just search.*|start.*)\W*", text
        )
        wants = [] if never else [x.strip(" .!?") for x in re.split(r",|\bund\b|\band\b", text) if x.strip(" .!?")]
        wants = [re.sub(r"(?i)^(?:dass |das |ich will |ich möchte |es soll |mit |auf |hauptsache |with |i want )+", "", x)[:80] for x in wants]
        return self.start(self.turn.wish, self.turn.concept, [w for w in wants if w])

    def undertaking(self, kind, text: str, place: str) -> Answer:
        L = self.L
        project = begin(self.session, kinds()[kind.id], list(range(len(kind.parts))), place, 25, min(group_size(text), 5000), talk.when(text))
        self.tasks.add_task(run_project, self.app, project.id)
        parts = ", ".join(p.title[1 if self.turn.lang == "en" else 0] for p in kind.parts)
        return Answer(
            say=L(f"Ich starte {len(kind.parts)} Suchen in {place}: {parts}.", f"I am starting {len(kind.parts)} searches in {place}: {parts}."),
            go=f"/projects/{project.id}",
        )

    def start(self, text: str, concept: str, must: list[str] | None = None) -> Answer:
        L, session = self.L, self.session
        c = get(micro_goal(text, get(concept).id))
        camp = Campaign(mode=c.mode, concept=c.id, description=text[:1].upper() + text[1:], status="drafting")
        session.add(camp)
        session.commit()
        session.refresh(camp)
        if c.mode == "audience":
            self.tasks.add_task(draft_in_background, self.app, camp.id)
            return Answer(
                say=L(
                    "Dafür brauchst du einen guten Text. Ich fülle das Formular aus, bitte ergänze die Fakten.",
                    "For this you need a good text. I fill in the form, please add the facts.",
                ),
                go=f"/campaigns/{camp.id}",
            )
        if not fill_at_once(self.app, camp.id):
            draft_in_background(self.app, camp.id)
        session.refresh(camp)
        profile = TargetProfile.model_validate_json(camp.profile_json)
        if must:
            profile.must_have = list(dict.fromkeys([*profile.must_have, *must]))
        if missing_fields(profile):
            return Answer(
                say=L("Fast fertig. Ergänze bitte noch, was im Formular fehlt.", "Almost there. Please add what is missing in the form."),
                go=f"/campaigns/{camp.id}",
            )
        camp.profile_json, camp.status = profile.model_dump_json(), "running"
        session.add(camp)
        session.commit()
        self.tasks.add_task(run_in_background, self.app, camp.id)
        what = ", ".join((profile.job_titles or profile.industries)[:2]) or c.title[0]
        where = profile.regions[0] if profile.regions else ""
        extra = L(f", mit {' und '.join(must)}", f", with {' and '.join(must)}") if must else ""
        return Answer(
            say=L(f"Ich suche {what} rund um {where}{extra}.", f"I am looking for {what} around {where}{extra}.")
            if where
            else L("Ich suche los.", "I am searching."),
            go=f"/campaigns/{camp.id}",
            act=[{"do": "wait", "page": camp.id}],
        )

    # --- working with the matches -----------------------------------------------------------------------------------------------------------

    def arrived(self) -> Answer:
        L = self.L
        if not self.hits:
            return Answer(
                say=L("Leider habe ich niemanden gefunden. Soll ich weiter weg suchen?", "Sorry, I found nobody. Shall I look further away?"),
                options=_choices(L("Größerer Umkreis", "Larger area"), L("Neue Suche", "New search")),
            )
        first, many = self.hits[0], len(self.hits)
        found = L(f"{many} Treffer.", f"{many} matches.") if many > 1 else L("Ein Treffer.", "One match.")
        return Answer(
            say=f"{found} {self._praise(first)}",
            options=_choices(
                L("Erzähl mir mehr", "Tell me more"),
                L("Nur die geöffneten", "Only those open now"),
                L("Zeig mir die Stadt in 3D", "Show me the town in 3D"),
                L("Schreib den ersten drei", "Write to the first three") if many > 2 else "",
            ),
            org=first["id"],
            act=[{"do": "light", "ids": [first["id"]]}],
        )

    def _km(self, o: dict) -> str:
        km = (o["place"] or {}).get("km")
        return "" if km is None else (f"{km:g} km".replace(".", self.L(",", ".")))

    def _praise(self, o: dict) -> str:
        """Why this one stands on top, in words that were found, not made up."""
        L = self.L
        met = [k["text"] for k in (o["fit"] or {}).get("criteria", []) if k["verdict"] == "yes"]
        far = f", {self._km(o)}" if self._km(o) else ""
        why = (
            L(f" Erfüllt: {', '.join(met[:3])}.", f" Meets: {', '.join(met[:3])}.")
            if met
            else f" {self.own(o['why'][0]).rstrip('.')}."
            if o["why"]
            else ""
        )
        return L(f"Am besten passt {o['name']}{far}.", f"The best fit is {o['name']}{far}.") + why[:260]

    def _of(self, order: talk.Command, usual: int = 1) -> list[dict]:
        ids = [i for i in order.which if i <= len(self.hits)]
        if not ids and usual:
            on = next((i for i, o in enumerate(self.hits, 1) if o["id"] == self.turn.org), 0)
            ids = [on] if on and usual == 1 else list(range(1, min(usual, len(self.hits)) + 1))
        return [self.hits[i - 1] for i in ids]

    def _filter(self, kept: list[dict], say: str, options: list[Option] | None = None) -> Answer:
        ids = [o["id"] for o in kept]
        return Answer(say=say, act=[{"do": "only", "ids": ids}], options=options or [], org=ids[0] if ids else self.turn.org, queue=ids[1:20])

    def _names(self, some: list[dict]) -> str:
        names = [o["name"] for o in some]
        return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} {self.L('und', 'and')} {names[-1]}"

    def work(self, order: talk.Command) -> Answer:
        return getattr(self, f"_{order.order}", self._tell)(order)

    def _all(self, order) -> Answer:
        return Answer(
            say=self.L(f"Hier sind wieder alle {len(self.hits)}.", f"Here are all {len(self.hits)} again."), act=[{"do": "only", "ids": None}]
        )

    def _count(self, order) -> Answer:
        gone = sum(o["track"] != "open" for o in self.hits)
        return Answer(
            say=self.L(
                f"{len(self.hits)} Treffer, {gone} davon hast du schon kontaktiert.", f"{len(self.hits)} matches, you have contacted {gone} of them."
            )
        )

    def _open(self, order) -> Answer:
        from datetime import datetime

        from reachpilot.hours import is_open

        now = {o["id"]: is_open(o["hours"], datetime.now()) for o in self.hits}
        kept = [o for o in self.hits if now[o["id"]]]
        unknown = sum(v is None for v in now.values())
        L = self.L
        if kept:
            word = L("Einer hat" if len(kept) == 1 else f"{len(kept)} haben", "One is" if len(kept) == 1 else f"{len(kept)} are")
            more = L(f" Bei {unknown} kenne ich die Zeiten nicht.", f" I do not know the hours of {unknown}.") if unknown else ""
            return self._filter(kept, f"{word} {L('gerade geöffnet', 'open right now')}: {self._names(kept[:3])}.{more}")
        if unknown == len(self.hits):
            return Answer(
                say=L(
                    "Dazu kenne ich gerade keine sicheren Öffnungszeiten. Ruf am besten vorher an.",
                    "I have no reliable opening hours right now. Better call first.",
                )
            )
        return Answer(
            say=L("Gerade hat keiner sicher geöffnet.", "Right now nobody is certainly open."),
            options=_choices(L("Welcher ist der beste?", "Which one is the best?")),
        )

    def _near(self, order) -> Answer:
        L = self.L
        placed = sorted((o for o in self.hits if (o["place"] or {}).get("km") is not None), key=lambda o: o["place"]["km"])
        if not placed:
            return Answer(say=L("Bei diesen Treffern kenne ich die Entfernung nicht.", "I do not know the distance of these matches."))
        kept = [o for o in placed if o["place"]["km"] <= order.km] if order.km else placed[:5]
        if not kept:
            return Answer(
                say=L(
                    f"So nah ist niemand. Am nächsten ist {placed[0]['name']}, {self._km(placed[0])}.",
                    f"Nobody is that close. The closest is {placed[0]['name']}, {self._km(placed[0])}.",
                ),
                org=placed[0]["id"],
            )
        say = L(
            f"{len(kept)} in deiner Nähe, am nächsten {kept[0]['name']}, {self._km(kept[0])}.",
            f"{len(kept)} close to you, the closest is {kept[0]['name']}, {self._km(kept[0])}.",
        )
        return self._filter(kept, say)

    def _with(self, order) -> Answer:
        L, lang = self.L, int(self.turn.lang == "en")
        raws = {org.id: talk.raw_of(org) for org in self.session.exec(select(Organisation).where(Organisation.id.in_([o["id"] for o in self.hits])))}
        found = [(o, p) for o in self.hits if (p := talk.proof(o, raws.get(o["id"], {}), order.words, lang))]
        again = Option(text=L(f"Neu suchen, mit {order.words}", f"Search again, with {order.words}"), say=f"__again {order.words}")
        if not found:
            return Answer(
                say=L(f"Zu „{order.words}“ habe ich bei keinem Treffer etwas gelesen.", f"I have read nothing about “{order.words}” at any match."),
                options=[again],
            )
        o, p = found[0]
        say = (
            L(f"{len(found)} nennen das. Bei {o['name']} steht: „{self.own(p)}“", f"{len(found)} mention it. {o['name']} says: “{self.own(p)}”")
            if len(found) > 1
            else L(f"Nur {o['name']}: „{self.own(p)}“", f"Only {o['name']}: “{self.own(p)}”")
        )
        return self._filter([x for x, _ in found], say, [again])

    def _best(self, order) -> Answer:
        first = self.hits[0]
        second = f" {self.L('Danach kommt', 'Next comes')} {self.hits[1]['name']}." if len(self.hits) > 1 else ""
        return Answer(say=self._praise(first) + second, org=first["id"], act=[{"do": "light", "ids": [first["id"]]}], options=self._further())

    def _further(self) -> list[Option]:
        L = self.L
        return _choices(L("Schreib ihm", "Write to them"), L("Flieg hin", "Fly there"), L("Weiter", "Next"))

    def _tell(self, order) -> Answer:
        L, o = self.L, self._of(order)[0]
        parts = [", ".join(x for x in (o["name"], o["city"], self._km(o)) if x) + "."]
        if o["about"]:
            parts.append(self.own(o["about"]).rstrip(".") + ".")
        elif o["why"]:
            parts.append(self.own(o["why"][0]).rstrip(".") + ".")
        checks = (o["fit"] or {}).get("criteria", [])
        if met := [k["text"] for k in checks if k["verdict"] == "yes"]:
            parts.append(L(f"Erfüllt: {', '.join(met)}.", f"Meets: {', '.join(met)}."))
        if unclear := [k["text"] for k in checks if k["verdict"] in ("unknown", "likely")]:
            parts.append(L(f"Nachfragen solltest du: {', '.join(unclear)}.", f"Better ask about: {', '.join(unclear)}."))
        kinds_ = {c["kind"] for c in o["contacts"]}
        ways = [
            w for k, w in (("phone", L("Telefon", "phone")), ("email", L("E-Mail", "email")), ("address", L("Adresse", "address"))) if k in kinds_
        ]
        if ways:
            parts.append(L(f"Bekannt: {', '.join(ways)}.", f"Known: {', '.join(ways)}."))
        i = next(i for i, x in enumerate(self.hits) if x["id"] == o["id"])
        return Answer(
            say=" ".join(parts),
            org=o["id"],
            act=[{"do": "light", "ids": [o["id"]]}],
            options=self._further(),
            queue=[x["id"] for x in self.hits[i + 1 : i + 20]],
        )

    def _next(self, order) -> Answer:
        L, ids = self.L, [o["id"] for o in self.hits]
        after = next((i for i in self.turn.queue if i in ids), None) or next(
            (b for a, b in zip(ids, ids[1:], strict=False) if a == self.turn.org), None
        )
        if after is None:
            return Answer(say=L("Das war der letzte.", "That was the last one."))
        out = self._tell(talk.Command(which=[ids.index(after) + 1]))
        out.queue = [i for i in self.turn.queue if i != after] or out.queue
        return out

    def _write(self, order) -> Answer:
        L, some = self.L, self._of(order)[:5]
        for o in some:
            if not o["message"]:
                write_up(self.session, o["id"], self.app.state.services)
        first = some[0]
        rest = [o["id"] for o in some[1:]]
        say = (
            L(f"Der Text für {self._names(some)} ist fertig.", f"The text for {self._names(some)} is ready.")
            if len(some) == 1
            else L(
                f"Die Texte für {self._names(some)} sind fertig. Ich öffne den ersten.",
                f"The texts for {self._names(some)} are ready. I open the first one.",
            )
        )
        say += L(" Lies ihn durch, verschickt wird erst, wenn du es tust.", " Read it, nothing is sent until you do it.")
        return Answer(say=say, go=f"/orgs/{first['id']}", org=first["id"], queue=rest, options=_choices(L("Weiter", "Next")) if rest else [])

    def _ways(self, order) -> Answer:
        """Nobody answers, or a letter is not enough: up to three other ways that fit this match."""
        L, o, i = self.L, self._of(order)[0], int(self.turn.lang == "en")
        gone = ways_gone(self.session, o["id"])
        me = sender_of(self.session, self.camp, self.app.state.services.sender_name)
        fits = [w for w in for_match(self.session, self.session.get(Organisation, o["id"]), self.camp, me) if w.id not in gone][:3]
        if not fits:
            return Answer(say=L("Dafür fällt mir gerade kein anderer Weg ein.", "I cannot think of another way right now."), go="/ways")
        return Answer(
            say=L(
                f"Bei {o['name']} würde ich das versuchen: {fits[0].title[0]}. {fits[0].why[0]}",
                f"With {o['name']} I would try this: {fits[0].title[1]}. {fits[0].why[1]}",
            ),
            options=_choices(*(w.title[i] for w in fits)),
            org=o["id"],
        )

    def _call(self, order) -> Answer:
        L = self.L
        if not order.which and not self.turn.org:
            return Answer(
                say=L("Ich zeige dir einen nach dem anderen, wer gerade offen hat, kommt zuerst.", "One after the other, those open now come first."),
                go=f"/campaigns/{self.turn.page}/calls",
            )
        o = self._of(order)[0]
        phone = next((c["value"] for c in o["contacts"] if c["kind"] == "phone"), "")
        if not phone:
            return Answer(say=L(f"Von {o['name']} kenne ich keine Telefonnummer.", f"I know no phone number of {o['name']}."), org=o["id"])
        script = (o["message"] or {}).get("call_script", "")
        return Answer(
            say=L(f"{o['name']}: {phone}.", f"{o['name']}: {phone}.")
            + (L(f" Du kannst sagen: {script}", f" You can say: {script}") if script else ""),
            go=f"/orgs/{o['id']}",
            org=o["id"],
        )

    def _compare(self, order) -> Answer:
        some = self._of(order, 3)[:4]
        if len(some) < 2:
            some = self.hits[:3]
        return Answer(
            say=self.L(f"Hier stehen {self._names(some)} nebeneinander.", f"Here are {self._names(some)} side by side."),
            go="/compare?" + "&".join(f"id={o['id']}" for o in some),
        )

    def _price(self, order) -> Answer:
        L = self.L
        priced = [q for q in quotes_for(self.session, self.turn.page, group_size(self.camp.description)) if q.total or q.amounts]
        if priced:
            return Answer(
                say=L(f"{len(priced)} haben Preise genannt. Ich vergleiche sie.", f"{len(priced)} have named prices. I compare them."),
                go=f"/campaigns/{self.turn.page}/answers",
            )
        return Answer(
            say=L(
                "Preise kenne ich erst, wenn jemand geantwortet hat. Soll ich fragen?", "I know prices only when somebody has replied. Shall I ask?"
            ),
            options=_choices(L("Schreib den ersten drei", "Write to the first three")),
        )

    def _thumb(self, some: list[dict], label: int) -> None:
        for o in some:
            self.session.add(Feedback(organisation_id=o["id"], label=label))
        self.session.commit()
        rescore_campaign(self.session, self.turn.page)

    def _fits(self, order) -> Answer:
        some = self._of(order)
        self._thumb(some, 1)
        return Answer(
            say=self.L(f"Gemerkt: {self._names(some)} passt.", f"Noted: {self._names(some)} fits."),
            act=[{"do": "reload"}],
            org=some[0]["id"],
            options=self._further(),
        )

    def _misses(self, order) -> Answer:
        some = self._of(order)
        self._thumb(some, 0)
        return Answer(
            say=self.L(f"Gut, {self._names(some)} rutscht nach unten.", f"All right, {self._names(some)} moves down."), act=[{"do": "reload"}]
        )

    def _state(self, order) -> Answer:
        L, o = self.L, self._of(order)[0]
        if re.search(r"(?i)angerufen|called", self.text):
            call(o["id"], CallIn(outcome="later"), self.session)
        else:
            track(o["id"], TrackIn(state=order.state), self.session)
        word = {
            "won": L("Zusage", "a yes"),
            "lost": L("Absage", "a no"),
            "answered": L("Antwort da", "has replied"),
            "contacted": L("kontaktiert", "contacted"),
        }[order.state]
        cheer = [{"do": "cheer"}] if order.state == "won" else []
        return Answer(say=L(f"Eingetragen: {o['name']}, {word}.", f"Noted: {o['name']}, {word}."), act=[*cheer, {"do": "reload"}], org=o["id"])

    def _remind(self, order) -> Answer:
        L, o = self.L, self._of(order)[0]
        if not order.days:
            return Answer(
                say=L("Wann soll ich dich erinnern?", "When shall I remind you?"),
                options=_choices(
                    L(f"Erinnere mich morgen an {o['name']}", f"Remind me tomorrow of {o['name']}"),
                    L(f"Erinnere mich in 7 Tagen an {o['name']}", f"Remind me in 7 days of {o['name']}"),
                ),
                org=o["id"],
            )
        day = workday(talk.due_date(order.days))
        set_due(self.session, o["id"], day.isoformat())
        self.session.commit()
        return Answer(
            say=L(f"Ich erinnere dich am {day.day}.{day.month}. an {o['name']}.", f"I will remind you of {o['name']} on {day.day}/{day.month}."),
            org=o["id"],
        )

    def _city(self, order) -> Answer:
        o = self._of(order)[0]
        if not o["place"]:
            return Answer(say=self.L("Diesen Treffer kennt die Karte nicht.", "The map does not know this match."))
        return Answer(
            say=self.L(f"Wir fliegen zu {o['name']}.", f"We are flying to {o['name']}."),
            act=[{"do": "city", "id": o["id"], "page": self.turn.page}],
            org=o["id"],
        )

    def _tour(self, order) -> Answer:
        return Answer(
            say=self.L("Ich plane eine Runde mit wenig Weg und offenen Türen.", "I plan a round with short ways and open doors."),
            go=f"/campaigns/{self.turn.page}/tour",
        )

    def _cards(self, order) -> Answer:
        return Answer(
            say=self.L("Rechts heißt passt, links heißt passt nicht.", "Right means it fits, left means it does not."),
            act=[{"do": "deck", "page": self.turn.page}],
        )

    def _again(self, change: dict, say: str) -> Answer:
        """The same search with one thing changed. The old one stays."""
        old = self.camp
        profile = TargetProfile.model_validate_json(old.profile_json).model_copy(update=change)
        camp = Campaign(mode=old.mode, concept=old.concept, description=old.description, profile_json=profile.model_dump_json(), status="running")
        camp.sender_id = old.sender_id
        self.session.add(camp)
        self.session.commit()
        self.session.refresh(camp)
        self.tasks.add_task(run_in_background, self.app, camp.id)
        return Answer(say=say, go=f"/campaigns/{camp.id}", act=[{"do": "wait", "page": camp.id}])

    def _place(self, order) -> Answer:
        L, town = self.L, self._town(f"in {order.place}") if order.place else ""
        if not order.place:
            return Answer(
                say=L("Wo soll ich suchen? Sag zum Beispiel: Such lieber in Kassel.", "Where shall I look? Say for example: search in Kassel.")
            )
        if not town:
            return Answer(say=L(f"„{order.place}“ kenne ich nicht.", f"I do not know “{order.place}”."))
        return self._again({"regions": [town]}, L(f"Ich suche dasselbe in {town}.", f"I am looking for the same in {town}."))

    def _wider(self, order) -> Answer:
        now = TargetProfile.model_validate_json(self.camp.profile_json).radius_km
        km = int(min(200, order.km or now * 2))
        if order.km and km <= now:
            return self._near(order)
        return self._again({"radius_km": km}, self.L(f"Ich suche jetzt bis {km} km weit.", f"I am now looking up to {km} km away."))


@router.post("/talk/again")
def again(turn: Turn, request: Request, tasks: BackgroundTasks, session: Session = Depends(get_session)) -> Answer:
    """Search once more with a wish the matches so far do not mention."""
    t = _Talk(request.app, session, tasks, turn, lambda german, english: english if turn.lang == "en" else german)
    if t.camp is None or not t.camp.profile_json:
        raise HTTPException(404)
    old = TargetProfile.model_validate_json(t.camp.profile_json)
    return t._again(
        {"must_have": list(dict.fromkeys([*old.must_have, t.text]))},
        t.L(f"Ich suche noch einmal, diesmal mit {t.text}.", f"I search again, this time with {t.text}."),
    )


# --- hearing and speaking --------------------------------------------------------------------------------------------------------------------------


@router.get("/voice")
def voice(request: Request, lang: str = "de") -> dict:
    v = request.app.state.services.voice
    return (
        v.ready("en" if lang == "en" else "de") if v else {"hear": False, "speak": False, "installed": {"hear": False, "speak": False}, "state": ""}
    )


@router.post("/voice", status_code=202)
def load_voice(request: Request, tasks: BackgroundTasks) -> dict:
    v = request.app.state.services.voice
    if v is None or not any(v.installed().values()):
        raise HTTPException(409, "Die Sprachpakete sind nicht installiert.")
    user = getattr(request.app.state, "user", None)
    if user and not user.owner:  # hundreds of megabytes on somebody else's computer
        raise HTTPException(403, "Die Sprachpakete lädt nur die Person, die ReachPilot betreibt.")
    tasks.add_task(v.fetch)
    return {"state": "loading"}


@router.post("/voice/hear")
async def hear(request: Request, lang: str = "de", page: int = 0, session: Session = Depends(get_session)) -> dict:
    from starlette.concurrency import run_in_threadpool

    v = request.app.state.services.voice
    sound = await request.body()
    if v is None or not v.ready()["hear"] or len(sound) > 2 * 16000 * 40:
        raise HTTPException(409, "Die Sprachpakete sind nicht installiert.")
    names = list(session.exec(select(Organisation.name).where(Organisation.campaign_id == page).limit(12))) if page else []
    return {"text": await run_in_threadpool(v.hear, sound, "en" if lang == "en" else "de", names)}


class SpeakIn(BaseModel):
    text: str = Field(min_length=1, max_length=900)
    lang: str = "de"
    pace: float = 1.0


@router.post("/voice/speak")
def speak(data: SpeakIn, request: Request) -> Response:
    v = request.app.state.services.voice
    lang = "en" if data.lang == "en" else "de"
    if v is None or not v.ready(lang)["speak"]:
        raise HTTPException(409, "Die Sprachpakete sind nicht installiert.")
    return Response(v.speak(data.text, lang, data.pace), media_type="audio/wav")
