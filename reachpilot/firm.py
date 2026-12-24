"""A company the user works for: contact details, what it offers, and facts that may stand in a message.

One web address is enough to begin with. The company's own website fills the profile in code, word for word, and the user corrects it.
Nothing leaves this computer, and nothing company-specific is part of ReachPilot itself."""

import re
from collections import Counter
from urllib.parse import urlsplit

from pydantic import BaseModel, Field
from sqlmodel import Session, select

from reachpilot.addresses import find_address, lines
from reachpilot.agent.research import Reading, contacts_in
from reachpilot.articles import SENTENCE
from reachpilot.concepts import BY_ID, TREE, Concept
from reachpilot.dedupe import registrable_domain
from reachpilot.embed import fold
from reachpilot.homepage import imprint_link, like
from reachpilot.me import Me, load_me
from reachpilot.models import Campaign, Sender
from reachpilot.web.fetcher import Fetcher, PageResult, open_site

SELLING = ("clients", "customers", "resellers", "tenders")  # goals an offer can lead to
_LEGAL_NAME = re.compile(
    r"([A-ZÄÖÜ0-9][\w&.+'’\-]*(?:[ \t]+(?:[A-ZÄÖÜ0-9&][\w&.+'’\-]*|und|für|der|die|von|zur|&|\+)){0,6}[ \t]+"
    r"(?:g?GmbH(?:[ \t]*&[ \t]*Co\.?[ \t]*KG(?:aA)?)?|UG(?:[ \t]*\(haftungsbeschränkt\))?|AG|KG|OHG|SE|eG|e\.[ \t]?V\.|e\.[ \t]?K\.|GbR|mbH))(?![\w])"
)
_OFFER = re.compile(r"leistung|angebot|service|loesung|solution|produkt|product|kompetenz|beratung|foerder|finanzierung|vorhaben|themen|schwerpunkt")
_NO_OFFER = re.compile(
    r"impressum|datenschutz|agb|kontakt|contact|karriere|jobs|journal|blog|news|aktuell|presse|login|warenkorb|sitemap|cookie|ueber|about|team"
    r"|referenz|download|faq|termin|newsletter|wp-|\.(?:pdf|jpe?g|png|zip|xml)$"
)
MOST_OFFERS, MOST_PAGES = 40, 8  # a website is read politely: one page per second


class Offer(BaseModel):
    name: str = Field(max_length=120)
    pitch: str = Field("", max_length=600)  # one or two sentences, as they may stand in a letter
    concept: str = ""  # the goal in the tree it leads to
    link: str = Field("", max_length=300)  # its own page
    on: bool = True  # shown on the page of the company


class Firm(Me):
    about: str = Field("", max_length=600)
    facts: list[str] = Field(default_factory=list, max_length=40)  # proven statements, one per line
    offers: list[Offer] = Field(default_factory=list, max_length=60)

    def proof(self, offer: str, most: int = 2) -> list[str]:
        """The facts for a message: those that have to do with the offer, and the first of the list, which the user can choose."""
        want = {w[:6] for w in re.findall(r"[a-z0-9]{5,}", fold(offer))}
        near = [bool(want & {w[:6] for w in re.findall(r"[a-z0-9]{5,}", fold(f))}) for f in self.facts]
        chosen = [f for f, fits in zip(self.facts, near, strict=True) if fits][:most]
        return chosen + [f for f in self.facts[:1] if f not in chosen and len(chosen) < most]

    @property
    def short(self) -> str:
        """'Kompass Förderberatung GmbH' is called Kompass Förderberatung in conversation."""
        return re.sub(r"\s+(?:g?GmbH|UG|AG|KG|OHG|SE|eG|e\.\s?V\.|e\.\s?K\.|GbR|mbH)\b.*$", "", self.firm).strip() or self.firm


def goals_that_sell() -> list[Concept]:
    return [c for c in TREE if c.who == "company" and c.door == "firms" and c.plan in SELLING]


def goal_for(name: str, pitch: str) -> str:
    """Which goal an offer leads to: 'Bürgschaften und Garantien' to loans and guarantees. Empty if the words fit several or none."""
    from reachpilot.intent import micro_goal, model

    goals = {c.id for c in goals_that_sell() if not c.micro[0]}
    frame = dict(model().rank("Wir bieten für Firmen an."))  # what the sentence around it already suggests
    ranked = [(g, value) for g, value in model().rank(f"Wir bieten {name} für Firmen an. {pitch}") if g in goals]
    best, value = ranked[0]
    if value < -0.82 or value - ranked[1][1] < 0.03 or value - frame[best] < 0.03:  # "Oracle" alone says nothing about who needs it
        return ""
    return micro_goal(f"{name} {pitch}", best)


def _usual_goal(offers: list[Offer]) -> str:
    """Offers nobody can place go along with most of the others of the same company."""
    goals = Counter(o.concept.split("--")[0] for o in offers if o.concept)
    best, times = goals.most_common(1)[0] if goals else ("", 0)
    return best if times >= 3 and times >= 0.4 * goals.total() else "firms-company-kunden-gewinnen"


_MORE = re.compile(r"^(?:mehr|weiter|details?|zum? |zur |jetzt|hier|lesen|ansehen|entdecken|learn|read|more)\b|^[\W\d]*$", re.I)
_NOT_ONE = re.compile(  # pages about the company, not something a customer can buy
    r"\(?\b[mwfdx] ?[/|] ?[mwfdx]\b|\bstellen(?:angebote?|anzeigen?|markt)\b|^uebersicht\b|updates?$|^standorte?\b|"
    r"\b(?:vereinbaren|anfragen|buchen|kontaktieren|bewerben)$|"
    r"^(?:karriere|jobs?|stellen|ausbildung|(?:unsere )?leistungen|angebote?|produkte|services?|loesungen|themen|branchen|kunden|partner|"
    r"referenzen|zertifikate|downloads?|suche|menue?|startseite|home)$"
)


def _card(label: str) -> tuple[str, str]:
    """Title and description of a link: many overview pages show their offers as cards."""
    parts = [" ".join(x.split()) for x in label.splitlines()]
    parts = [x for x in parts if x and not _MORE.search(x) and "{" not in x]
    if len(parts) > 1 and re.search(r"(?:-|\b(?:und|für|mit|&))$", parts[0]):  # a title over two lines
        parts[:2] = [f"{parts[0]} {parts[1]}"]
    title = parts[0] if parts and len(parts[0]) <= 90 and re.match(r"[\wÄÖÜäöü]", parts[0]) else ""
    return title, " ".join(x for x in parts[1:] if len(x.split()) >= 4)[:600]


_ADJECTIVE = re.compile(r"^([A-ZÄÖÜ])(?=[a-zäöüß]+(?:lich|isch|ig|al|iv|ell|är|ant|ent|iert|at)e[nrsm]?\b)")


def in_a_sentence(offer: Offer) -> str:
    """'Forschungszulage' and 'Steuerliche Förderung für ...' become a sentence that can stand in a letter."""
    pitch = " ".join(offer.pitch.split())
    if re.search(r"\b(wir|unser\w*)\b", pitch, re.I):
        return pitch
    rest = _ADJECTIVE.sub(lambda m: m[1].lower(), pitch).rstrip(" .")
    return f"Wir unterstützen Unternehmen beim Thema {offer.name}{': ' + rest if rest else ''}."


_ABOUT_US = re.compile(r"\b(?:wir|uns|unser\w*|Projekte|Kund(?:en|innen)|Mitarbeit\w*|Standorte?)\b|Jahren? (?:Erfahrung|am Markt)", re.I)
_STORY = re.compile(r"\b(?:lernten|erhielt\w*|begleiteten|übernahm\w*|konnten?|wurden?|waren?|mussten?|begann\w*)\b")  # a part of a longer story
_LOOSE = re.compile(r"^(?:Der|Die|Das|Den|Dem|Dies\w*|Dabei|Damit|Dadurch|Mit dies\w*|Bis zum|Über „|Er|Sie|Es|Nach|Falls|Doch|Aber|Und)\b")


def _facts(pages: list[PageResult]) -> list[str]:
    """Sentences with a number that say something about the company and stand on their own: they can be checked."""
    out: list[str] = []
    for page in pages:
        for line in page.text.splitlines():
            for s in SENTENCE.split(line):
                words = s.split()
                if not 5 <= len(words) <= 30 or s[-1] not in ".!" or not re.search(r"\d", s) or re.search(r"@|\+49|HRB|\bUSt|\b\d{5}\b|§|©", s):
                    continue
                if _ABOUT_US.search(s) and not _LOOSE.search(s) and not _STORY.search(s):
                    out.append(s.strip())
    return list(dict.fromkeys(out))[:12]


_BEFORE = re.compile(  # "Tätigkeit der Falk AG", "Betreiber: Falk AG"
    r"^(?:(?:Mit|Tätigkeit\w*|Anbieter\w*|Betreiber\w*|Herausgeber\w*|Inhaber\w*|Geschäftsführ\w*|Website|Webseite|Impressum|Firma|Verantwortlich\w*|Copyright|"
    r"Angaben|Kontakt|Seite\w*|Angebot\w*|Eigentümer\w*|Diese|Unsere|Willkommen|Datenschutz\w*)\s+(?:(?:der|die|des|dem|den|von|bei|zur|ist|für)\s+)*)+",
)


_ONLY_FORM = re.compile(r"(?:g?GmbH|UG|AG|KG|OHG|SE|eG|GbR|mbH|Co\.?|e\. ?[VK]\.|[&+\s])+")  # "GmbH & Co. KG" alone is no name


def _legal_name(text: str, host: str) -> str:
    """An imprint may also name the web agency, the parent company or a partner. The one that fits the address of the website counts."""
    label = re.escape(host.split(".")[0])  # some write themselves in small letters: "zollsoft GmbH"
    small = rf"\b({label}[\w .&+-]{{0,40}}?[ \t]+(?:g?GmbH(?: & Co\.? KG)?|UG|AG|KG|SE|OHG|e\.K\.))(?!\w)"
    names = [_BEFORE.sub("", " ".join(m[1].split())) for m in (*_LEGAL_NAME.finditer(text), *re.finditer(small, text, re.I))]
    names = [n for n in dict.fromkeys(names) if not _ONLY_FORM.fullmatch(n)]
    fitting = next((n for n in names if like(host, n)), "")
    return fitting or (names[0] if len(names) == 1 or text.find(names[0]) < 400 else "") if names else ""


def read_firm(website: str, fetcher: Fetcher) -> Firm:
    """Everything a website says about its owner that a letter needs. Raises ValueError if it cannot be read."""
    home = open_site(website, fetcher)
    if not home.ok:
        raise ValueError(f"Die Website lässt sich nicht lesen: {home.reason}")
    here = registrable_domain(home.url)
    link = imprint_link(home)
    imprint = fetcher.get(link) if link else home
    text = imprint.text if imprint.ok else home.text
    company = _legal_name(f"{text}\n{home.text}", here)
    place = lines(find_address(text) or "")
    code, _, city = (place[-1] if len(place) > 1 else "").partition(" ")
    reach = contacts_in(Reading([imprint if imprint.ok else home, home]))

    offers: dict[str, Offer] = {}
    pages: list[PageResult] = []
    menu = [(u, t) for u, t in home.links if registrable_domain(u) == here and _OFFER.search(fold(f"{u} {t}")) and not _NO_OFFER.search(fold(u))]
    cards = list(menu)
    for url in list(dict.fromkeys(u.split("?")[0] for u, _ in menu))[:MOST_PAGES]:
        inside = [(u, t) for u, t in home.links if u.startswith(f"{url.rstrip('/')}/") and u.rstrip("/") != url.rstrip("/")]
        page = fetcher.get(url)
        if page.ok:
            pages.append(page)
            inside = [(u, t) for u, t in page.links if u.startswith(f"{url.rstrip('/')}/") and u.rstrip("/") != url.rstrip("/")]
        if inside:  # an overview: its parts are the offers, not the page itself
            cards = [c for c in cards if c[0].split("?")[0].rstrip("/") != url.rstrip("/")] + inside
        elif page.ok and page.about:
            cards = [(u, f"{_card(t)[0]}\n{page.about}" if u.split("?")[0] == url and not _card(t)[1] else t) for u, t in cards]
    for url, label in cards:
        name, pitch = _card(label)
        path = url.split("?")[0].rstrip("/")
        if (
            not name
            or _NOT_ONE.search(fold(name))
            or _NO_OFFER.search(fold(url))
            or path in {p.url.rstrip("/") for p in pages if not pitch and p.about == ""}
        ):
            continue
        known = offers.get(path)
        if known is None and fold(name) not in {fold(o.name) for o in offers.values()}:
            offers[path] = Offer(name=name[:120], pitch=pitch, link=path[:300])
        elif known and not known.pitch:
            known.pitch = pitch
    about_page = next((u for u, t in home.links if re.search(r"ueber|about|unternehmen", fold(u)) and registrable_domain(u) == here), "")
    more = [p for p in ([fetcher.get(about_page)] if about_page else []) if p.ok]
    listed = list(offers.values())[:MOST_OFFERS]
    if not listed and home.about:  # a site without separate offers still says in one line what it is about
        listed = [Offer(name="Unser Angebot", pitch=home.about, link=home.url.rstrip("/"))]
    for o in listed:
        o.concept = goal_for(o.name, o.pitch)
    usual = _usual_goal(listed)
    for o in listed:
        o.concept = o.concept or usual
    return Firm(
        firm=company or here,
        street=place[0] if len(place) > 1 else "",
        postcode=code,
        city=city,
        phone=reach.phones[0] if reach.phones else "",
        email=reach.emails[0] if reach.emails else "",
        website=urlsplit(home.url).hostname.removeprefix("www."),
        about=home.about,
        facts=_facts([home, *more, *pages]),
        offers=listed,
    )


def read_again(old: Firm, new: Firm) -> Firm:
    """What the website says today, added to the profile. Nothing the user has written is replaced."""
    known = {fold(o.name): o for o in old.offers}
    for o in new.offers:
        mine = known.get(fold(o.name))
        if mine is None:
            old.offers.append(o)
        else:
            mine.pitch, mine.link = mine.pitch or o.pitch, o.link
    old.offers = old.offers[:60]
    old.facts = list(dict.fromkeys([*old.facts, *new.facts]))[:40]
    for key in ("firm", "street", "postcode", "city", "phone", "email", "about"):
        if not getattr(old, key):
            setattr(old, key, getattr(new, key))
    return old


def firms(session: Session) -> list[tuple[int, Firm]]:
    return [(row.id, Firm.model_validate_json(row.data_json)) for row in session.exec(select(Sender).order_by(Sender.id))]


def load_firm(session: Session, sender_id: int) -> Firm | None:
    row = session.get(Sender, sender_id) if sender_id else None
    return Firm.model_validate_json(row.data_json) if row else None


def save_firm(session: Session, firm: Firm, sender_id: int = 0) -> int:
    row = (session.get(Sender, sender_id) if sender_id else None) or Sender()
    row.data_json = firm.model_dump_json()
    session.add(row)
    session.commit()
    session.refresh(row)
    return row.id


def sender_of(session: Session, camp: Campaign, name: str = "") -> Me:
    """Who writes for this search: the company it belongs to, or the user as a private person."""
    return load_firm(session, camp.sender_id) or load_me(session, name)


def usual_sender(session: Session, concept: str) -> int:
    """A goal of a company belongs to the company, if there is exactly one."""
    known = firms(session)
    goal = BY_ID.get(concept)
    return known[0][0] if len(known) == 1 and goal and goal.who == "company" else 0
