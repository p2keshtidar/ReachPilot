"""One goal, several audiences and channels: every text is written for one group of people at one place, not copied from the next.

First code puts together a complete version from the user's own statements, so the campaign stands within seconds. Then the language model
writes its version of each text. It is only taken if nothing in it is invented (the checks of social.py) and it keeps to the form."""

import logging
import re
from collections.abc import Callable
from datetime import date, timedelta

from pydantic import BaseModel, Field
from sqlmodel import Session, select

from reachpilot.audience import Audience, audiences
from reachpilot.embed import fold
from reachpilot.llm.base import LLMError, LLMProvider
from reachpilot.models import Campaign, Post
from reachpilot.social import _SENTENCE, PLATFORMS, Brief, assemble, bad_sentences, clumsy_sentences, find_date, in_the_users_words, told

log = logging.getLogger(__name__)
PHASES = (  # kind of post, days before the date, what it has to do
    ("Frage", 21, "make people curious: start with a moment from their everyday life, then say in one sentence what this is about"),
    ("Einblick", 7, "show ONE detail from the facts and why it matters to these people. Do not list everything"),
    ("Angebot", 1, "invite: what, when and where as in the facts, and what to do now"),
)
FORM = {
    "Instagram": "Caption, 35 to 70 words. First line alone stands out. Then short lines with a blank line in between.",
    "Facebook": "40 to 80 words, like somebody from the town talking to neighbours. End with an easy question.",
    "LinkedIn": "70 to 120 words, short paragraphs, sober. The first sentence names a problem or an observation.",
    "X": "One or two sentences, at most 230 characters.",
    "TikTok": "Text to be spoken in a video of 25 seconds, short spoken sentences, 45 to 65 words.",
    "Newsletter": "A letter to one reader, 80 to 130 words, two or three paragraphs. Begin with 'Hallo!' or 'Guten Tag!'.",
    "Nachbarschaft": "40 to 70 words, personal, begins with 'Hallo zusammen!'. No advertising tone.",
    "Kleinanzeige": "40 to 80 words, clear and complete.",
    "Aushang": "At most 40 words for a notice on a wall. Line 1: at most 6 words, big. Then two to four short lines, each a fact.",
}
SYSTEM = """Du schreibst Texte für echte Menschen, kein Werbedeutsch. Schreibe EINEN Text auf Deutsch.

Leser: {who}. Das ist ihnen im Allgemeinen wichtig (Hintergrund für dich, kein Versprechen): {moves}. Das mögen sie nicht: {avoid}.
Kanal: {channel}. Form: {form}
Aufgabe: {task}
Der Text spricht aus der Sicht von "{voice}" und redet die Leser mit "{address}" an, durchgehend.

Regeln:
- Über das Angebot darf NUR stehen, was in den Fakten steht. Keine neuen Leistungen, Zahlen, Preise, Zeiten, Orte oder Versprechen.
- Keine Superlative, keine Floskeln wie "herzlich willkommen", "Entdecke" oder "in gemütlicher Atmosphäre".
- Zahlen, Tage und Uhrzeiten genau so schreiben wie in den Fakten, als Ziffern.
- Sag klar, was es ist, und bei einem Ort auch wo.
- Einfache, kurze Sätze. Konkrete Dinge statt großer Worte.
- Keine Hashtags, keine Links, keine Klammern zum Ausfüllen."""


class Written(BaseModel):
    text: str = Field(description="Der fertige Text auf Deutsch, mit Zeilenumbrüchen.")


def _sentences(facts: str) -> list[str]:
    lines = [x.strip(" -•*") for x in facts.splitlines() if len(x.split()) > 1]
    return [x if x[-1] in ".!?" else f"{x}." for x in lines]


def _timely(sentence: str) -> bool:
    """Says when or where: this belongs into the invitation."""
    days = r"(?:mon|diens|donners|frei|sams|sonn)tags?|mittwochs?"
    return bool(re.search(rf"\b(?:uhr|{days}|täglich|geöffnet|straße|platz)\b|\d+\. ", sentence, re.I))


def dates(brief: Brief, today: date | None = None) -> list[date]:
    """Three weeks, one week and one day before the date in the facts. Without one: one text a week, from next Tuesday."""
    today = today or date.today()
    when = brief.event_date or find_date(f"{brief.goal} {brief.facts}", today)
    if when:
        event = date.fromisoformat(when)
        found = [max(event - timedelta(days=n), today) for _, n, _ in PHASES]
        if len(set(found)) == len(found):
            return found
    first = today + timedelta(days=(1 - today.weekday()) % 7 or 7)
    return [first + timedelta(weeks=i) for i in range(len(PHASES))]


def composed(brief: Brief, who: Audience, channel: str, phase: int) -> str:
    """The version made of the user's own sentences. Nothing in it can be wrong."""
    hook, goal, facts = who.hooks[phase % len(who.hooks)], told(brief.goal), _sentences(brief.facts)
    when, what = [x for x in facts if _timely(x)], [x for x in facts if not _timely(x)]
    you = who.you == "du"
    ask = brief.next_step.strip() or ("Kennst du jemanden, der das wissen sollte?" if you else "Kennen Sie jemanden, für den das wichtig ist?")
    shown = [goal, *what[:2]] if phase == 0 else [*(what[phase - 1 :] or what)[:1], goal] if phase == 1 else [goal, *(when or what)[:3]]
    step = [brief.next_step.strip()] if brief.next_step.strip() else []
    if channel == "Aushang":
        return "\n".join([hook if phase == 0 else goal, "", *[x for x in dict.fromkeys([*shown, *when]) if phase == 0 or x != goal][:5], *step])
    if channel == "X":
        return f"{hook} {shown[0]}" if phase < 2 else " ".join([*shown[:2], *step])
    if channel == "TikTok":
        return "\n".join([hook, *shown, ask])
    if channel in ("Newsletter", "Nachbarschaft"):
        start = "Hallo zusammen!" if channel == "Nachbarschaft" else "Hallo!" if you else "Guten Tag!"
        rest = [x for x in (*what, *when) if x not in shown] if channel == "Newsletter" else []
        return "\n\n".join(x for x in (start, hook, " ".join(shown), " ".join(rest), ask) if x)
    if channel == "Kleinanzeige":  # everything somebody has to know, nothing else
        return "\n".join([goal, *what, *when, *step])
    if channel == "LinkedIn" and phase < 2:
        return "\n\n".join([shown[0], " ".join(shown[1:]), hook, ask])
    if phase == 2:
        return "\n\n".join([shown[0], "\n".join(shown[1:]), ask])
    return "\n\n".join([hook, " ".join(shown), *([ask] if channel == "Facebook" or phase == 1 else [])])


def _tidy(text: str) -> str:
    text = re.sub(r"(?<!\w)#\w+", "", text.replace("\\n", "\n")).strip(' "„“')
    return re.sub(r"\n{3,}", "\n\n", re.sub(r"[ \t]{2,}", " ", text)).strip()


_COUNTED = {
    "zwei": 2, "drei": 3, "vier": 4, "fünf": 5, "sechs": 6, "sieben": 7, "acht": 8, "neun": 9, "zehn": 10, "elf": 11, "zwölf": 12, "zwanzig": 20,
    "dreißig": 30, "vierzig": 40, "fünfzig": 50, "hundert": 100, "tausend": 1000,
}  # fmt: skip


def _miscounted(text: str, known: str) -> list[str]:
    """'Etwa eine halbe Stunde' for 40 minutes: a number written as a word is checked like one in figures."""
    out, digits = [], set(re.findall(r"\d+", known))
    for sentence in _SENTENCE.split(text):
        low = sentence.lower()
        words = [w for w, n in _COUNTED.items() if re.search(rf"\b{w}\b", low) and str(n) not in digits and w not in known.lower()]
        half = re.search(r"\b(?:halbe|viertel|dreiviertel)\s?stunde", low)
        if words or (half and half[0] not in known.lower()):
            out.append(sentence.strip())
    return out


def _promised(text: str, who: Audience, known: str) -> list[str]:
    """What counts for these people is no fact about the offer: 'ein Festpreis' must not be promised because owners like one."""
    stems = {fold(w)[:7] for w in re.findall(r"\b[A-ZÄÖÜ][\wäöüß-]{5,}", f"{who.moves[0]}")} - {fold(w)[:7] for w in re.findall(r"\w{6,}", known)}
    usual = {"beispie", "menschen"[:7], "gruppe"[:7]}
    return [x.strip() for x in _SENTENCE.split(text) if any(re.search(rf"\b{re.escape(w)}", fold(x)) for w in stems - usual)]


def rejected(text: str, brief: Brief, who: Audience, channel: str) -> list[str]:
    """What speaks against a text of the language model. Its first line, the hook, is a question or a picture and claims nothing."""
    known = f"{brief.goal}\n{brief.facts}\n{brief.next_step}\n" + "\n".join(who.hooks)
    wrong = bad_sentences(text, known) + clumsy_sentences(text, who.you) + _miscounted(text, known) + _promised(text, who, known)
    if len(text) > PLATFORMS[channel].limit or len(text.split()) < 6:
        wrong.append("(falsche Länge)")
    wrong += [f"({x})" for x in ("herzlich willkommen", "entdecke", "gemütliche", "lassen Sie sich", "lass dich") if fold(x) in fold(text)]
    goal = {w[:6] for w in re.findall(r"[a-z]{5,}", fold(told(brief.goal)))}
    if goal and not any(w in fold(text) for w in goal):
        wrong.append("(sagt nicht, worum es geht)")
    return wrong


def write(brief: Brief, who: Audience, channel: str, phase: int, llm: LLMProvider) -> str:
    """The text of the language model, or LLMError if it stays unusable after a second try."""
    system = SYSTEM.format(
        who=who.name[0], moves=who.moves[0], avoid=who.avoid[0], channel=channel, form=FORM[channel], task=PHASES[phase][2],
        voice=brief.voice, address=who.you,
    )  # fmt: skip
    facts = "\n".join(f"- {x}" for x in [told(brief.goal), *_sentences(brief.facts)])
    user = f"Fakten:\n{facts}\n\nMögliche erste Zeile (du darfst eine bessere finden): {who.hooks[phase % len(who.hooks)]}"
    if brief.next_step.strip():
        user += f"\nDas sollen die Leser tun: {brief.next_step.strip()}"
    text = _tidy(llm.complete(system, user, Written).text)
    if wrong := rejected(text, brief, who, channel):
        again = f"{user}\n\nDein erster Versuch:\n{text}\n\nDas ist nicht belegt oder stört. Schreib den Text neu, ohne:\n- " + "\n- ".join(wrong)
        text = _tidy(llm.complete(system, again, Written).text)
        for sentence in rejected(text, brief, who, channel):  # single sentences can go, a missing topic cannot be mended
            text = text.replace(sentence, "")
        text = _tidy(re.sub(r" +\n", "\n", text))
        if rejected(text, brief, who, channel):
            raise LLMError("Der Text blieb unbelegt.")
    return in_the_users_words(text, f"{brief.goal}\n{brief.facts}")


def tags(brief: Brief, who: Audience, place: str = "") -> list[str]:
    """Only words that are in the text anyway: subject, town, and whom it is for."""
    words = [w for w in re.findall(r"\b[A-ZÄÖÜ][\wäöüß]{3,}", f"{brief.subject} {told(brief.goal)}") if w not in ("Unser", "Unsere", "Eine", "Einen")]
    return list(dict.fromkeys([*([place] if place else []), *words]))


def run(session: Session, campaign_id: int, llm: LLMProvider, wait: Callable[[], None] = lambda: None) -> None:
    camp = session.get(Campaign, campaign_id)

    def note(line: str, status: str = "") -> None:
        row = session.get(Campaign, campaign_id, populate_existing=True)
        if row:
            row.progress, row.status = f"{row.progress}\n{line}".strip()[-4000:], status or row.status
            session.add(row)
            session.commit()

    brief = Brief.model_validate_json(camp.profile_json)
    who = next(a for a in audiences() if a.id == brief.who)
    if session.exec(select(Post).where(Post.campaign_id == campaign_id)).first():
        note("Fertig", "ready")
        return
    made = []
    for phase, day in enumerate(dates(brief)):
        for channel in brief.platforms:
            text = composed(brief, who, channel, phase)
            topic = {0: who.hooks[0], 1: "Einblick", 2: told(brief.goal)}[phase]
            post = Post(campaign_id=campaign_id, platform=channel, day=day.isoformat(), kind=PHASES[phase][0], topic=topic[:90])
            post.text = assemble(text, tags(brief, who), "", channel)
            session.add(post)
            session.commit()
            made.append((post.id, channel, phase, post.text))
    if getattr(llm, "weak_writer", False):
        note(f"{len(made)} Texte stehen, aus deinen eigenen Sätzen. Dieses Sprachmodell würde sie nicht besser machen\nFertig", "ready")
        return
    note(f"{len(made)} Texte stehen. Die KI schreibt jetzt ihre Fassung", "ready")
    better = 0
    for post_id, channel, phase, before in made:
        wait()
        try:
            text = assemble(write(brief, who, channel, phase, llm), tags(brief, who), "", channel)
        except LLMError as e:
            log.info("campaign text stays as composed: %s", e)
            continue
        post = session.get(Post, post_id, populate_existing=True)
        if post and post.status == "draft" and post.text == before:  # whatever the user touched meanwhile stays
            post.text = text
            session.add(post)
            session.commit()
            better += 1
    note(f"Die KI ist fertig: {better} von {len(made)} Texten neu geschrieben")


__all__ = ["composed", "dates", "rejected", "run", "write"]
