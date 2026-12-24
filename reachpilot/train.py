"""Practise a phone call or an interview before it counts. The language model plays the other side; what was good is counted by rules.

Praise and criticism from a small model would be made up. So every point of the review is something that can be found in the conversation,
with the sentence next to it."""

import re
from dataclasses import dataclass, field
from typing import Literal

from pydantic import BaseModel, Field

from reachpilot.embed import fold
from reachpilot.llm.base import LLMError, LLMProvider

Text = tuple[str, str]
Mood = Literal["friendly", "busy", "critical"]
MOODS: dict[str, Text] = {"friendly": ("freundlich", "friendly"), "busy": ("in Eile", "in a hurry"), "critical": ("kritisch", "critical")}
PACE = {"friendly": 1.05, "busy": 0.84, "critical": 0.97}
LONG = 7  # answers after which the other side comes to an end


@dataclass(frozen=True)
class Aim:
    key: str
    said: Text  # what is checked, as the user reads it
    tip: Text  # what to do next time
    words: str  # found in one of the user's sentences
    first: int = 0  # only within the first so many sentences


HELLO = Aim("hello", ("Mit Namen gemeldet", "Gave your name"), ("Sag gleich, wer du bist: „Guten Tag, hier ist …“", "Say who you are right away: “Hello, this is …”"),
    r"\b(hier (?:ist|spricht)|mein name|ich heisse|ich bin (?!nicht|gerade|mir|noch|sehr|auch|der meinung)[a-z]+|this is|my name)\b", 2)  # fmt: skip
WHY = Aim("why", ("Anliegen früh genannt", "Said early what it is about"), ("Nenn dein Anliegen in den ersten zwei Sätzen.", "Say what you want within the first two sentences."),
    r"\b(ich (?:suche|moechte|wollte|rufe|brauche|haette|habe eine frage)|wir (?:suchen|moechten|brauchen|planen)|es geht um|weil|wegen|looking for|i would like|calling because)\b", 2)  # fmt: skip
ASK = Aim("ask", ("Offene Frage gestellt", "Asked an open question"), ("Frag etwas, worauf man nicht nur Ja oder Nein sagen kann, zum Beispiel „Wie läuft das bei Ihnen ab?“", "Ask something that cannot be answered with yes or no."),
    r"\b(wie|was|wann|welche\w*|wer|wo|warum|wieviel|wie viel|how|what|when|which|who|where|why)\b[^.!]*\?")  # fmt: skip
STEP = Aim("step", ("Nächsten Schritt vereinbart", "Agreed on a next step"), ("Beende das Gespräch mit etwas Konkretem: ein Termin, ein Rückruf, ein Angebot.", "End with something concrete: a date, a call, an offer."),
    r"\b(termin|vorbeikommen|zurueckruf\w*|rufe .* an|melde mich|melden sie sich|schicke\w*|schicken sie|angebot|treffen|am (?:montag|dienstag|mittwoch|donnerstag|freitag|samstag)|naechste woche|morgen|appointment|call back|send)\b")  # fmt: skip
THANKS = Aim("thanks", ("Freundlich verabschiedet", "Said a friendly goodbye"), ("Bedanke dich und verabschiede dich, auch nach einem Nein.", "Say thank you and goodbye, even after a no."),
    r"\b(danke|dank|wiederhoeren|wiedersehen|schoenen (?:tag|abend)|tschuess|thank|goodbye|have a nice)\b")  # fmt: skip
PROOF = Aim("proof", ("Ein echtes Beispiel erzählt", "Told a real example"), ("Erzähl etwas, das du wirklich gemacht hast: Was war die Aufgabe, was hast du getan, was kam heraus?", "Tell something you really did: the task, what you did, the result."),
    r"\b(zum beispiel|habe ich|hatte ich|wir haben|gebaut|entwickelt|geleitet|organisiert|gelernt|umgesetzt|for example|i built|i led|i have)\b|\b\d{2,}\b")  # fmt: skip
REASON = Aim("reason", ("Gesagt, warum du dort arbeiten willst", "Said why you want to work there"), ("Sag, was dich an genau dieser Stelle reizt.", "Say what attracts you to this very job."),
    r"\b(reizt|interessiert|gefaellt mir|weil|begeistert|spannend|passt zu mir|i like|because|interested)\b")  # fmt: skip
NUMBER = Aim("number", ("Eine Zahl genannt", "Named a number"), ("Nenn zuerst eine klare Zahl. Wer nur „weniger“ sagt, überlässt sie dem anderen.", "Name a clear number first."),
    r"\b\d[\d.,]*\s*(?:euro|€|prozent|%)|\b(?:\w+hundert|\w+tausend|zehn|zwanzig|fuenfzehn) (?:euro|prozent)\b")  # fmt: skip
GROUND = Aim("ground", ("Begründet, warum", "Gave a reason"), ("Begründe deinen Vorschlag: ein Vergleich, eine Menge, ein längerer Auftrag.", "Give a reason: a comparison, a quantity, a longer contract."),
    r"\b(weil|denn|da ich|da wir|dafuer|vergleich\w*|anderer? anbieter|mitbewerber|stammkunde|laenger|mehrere|because|in return|other offer)\b")  # fmt: skip
SWAP = Aim("swap", ("Etwas dafür angeboten", "Offered something in return"), ("Biete etwas an: schnelle Zahlung, flexible Termine, eine Empfehlung.", "Offer something: quick payment, flexible dates, a recommendation."),
    r"\b(dafuer|wenn sie|im gegenzug|sofort zahl\w*|bar\b|flexibel|empfehl\w*|weiterempfehl\w*|in return|if you)\b")  # fmt: skip
FACT = Aim("fact", ("Genau gesagt, was passiert ist", "Said exactly what happened"), ("Sag genau, was wann passiert ist. Ein Datum oder eine Nummer hilft.", "Say exactly what happened and when."),
    r"\b(am \d|seit|letzte\w*|gestern|vor \w+ (?:tagen|wochen)|bestellt|geliefert|rechnung|nummer|defekt|kaputt|funktioniert nicht|ordered|broken|since)\b")  # fmt: skip
WISH = Aim("wish", ("Klar gesagt, was du willst", "Said clearly what you want"), ("Sag, was du dir als Lösung wünschst: Geld zurück, Ersatz oder Reparatur.", "Say what you want: money back, a replacement, a repair."),
    r"\b(geld zurueck|erstatt\w*|ersatz|umtausch\w*|reparier\w*|nachlass|ich moechte|ich haette gern|refund|replace\w*|repair)\b")  # fmt: skip
CALM = Aim("calm", ("Höflich geblieben", "Stayed polite"), ("Ein „bitte“ öffnet mehr Türen als ein Vorwurf.", "A “please” opens more doors than a reproach."),
    r"\b(bitte|verstehe|danke|koennten sie|waere es moeglich|please|could you)\b")  # fmt: skip


@dataclass(frozen=True)
class Scene:
    id: str
    title: Text
    hint: Text
    role: str  # for the model
    openings: dict[str, Text]
    aims: list[Aim]
    face: int = 0


SCENES: dict[str, Scene] = {
    s.id: s
    for s in (
        Scene(
            "call", ("Bei einem Betrieb anrufen", "Call a business"), ("Du fragst an, sie haben wenig Zeit.", "You ask, they have little time."),
            "You answer the phone in a small business. You do not know the caller. You want to know who calls and what for, whether it suits you and when.",
            {"friendly": ("{firm}, guten Tag! Was kann ich für Sie tun?", "{firm}, hello! What can I do for you?"),
             "busy": ("{firm}, ja bitte? Es ist gerade viel los.", "{firm}, yes? It is rather busy here."),
             "critical": ("{firm}. Worum geht es denn?", "{firm}. What is it about?")},
            [HELLO, WHY, ASK, STEP, THANKS], 0,
        ),
        Scene(
            "interview", ("Vorstellungsgespräch", "Job interview"), ("Erzähl von dir, und stell auch selbst Fragen.", "Talk about yourself, and ask questions too."),
            "You lead a job interview. You ask one question after the other: about the person, about an example from their work, about their reasons, and at the "
            "end whether they have questions. If an answer stays vague, you ask what exactly they did.",
            {"friendly": ("Schön, dass Sie da sind! Erzählen Sie doch einmal: Wer sind Sie, und was hat Sie zu uns geführt?", "Nice to have you here! Tell me about yourself and what brought you to us."),
             "busy": ("Guten Tag. Wir haben zwanzig Minuten. Stellen Sie sich bitte kurz vor.", "Hello. We have twenty minutes. Please introduce yourself briefly."),
             "critical": ("Guten Tag. Ich habe Ihre Unterlagen gelesen und noch ein paar Zweifel. Warum sollten wir gerade Sie nehmen?", "Hello. I have read your papers and have some doubts. Why should we choose you?")},
            [HELLO, PROOF, REASON, ASK, THANKS], 1,
        ),
        Scene(
            "price", ("Über den Preis verhandeln", "Negotiate a price"), ("Das Angebot ist dir zu teuer.", "The offer is too expensive for you."),
            "You have made the caller an offer for a job, 2 400 euros. You think the price is fair. You go down by ten percent at most, and only if you get a reason or "
            "something in return.",
            {"friendly": ("Guten Tag! Haben Sie unser Angebot über 2.400 Euro schon angesehen?", "Hello! Have you looked at our offer of 2,400 euros?"),
             "busy": ("Ja, hallo. Es geht um das Angebot über 2.400 Euro, richtig?", "Yes, hello. This is about the offer of 2,400 euros, right?"),
             "critical": ("Guten Tag. Ich sage es gleich: An den 2.400 Euro ist nicht viel zu machen.", "Hello. Let me say it right away: there is not much to be done about the 2,400 euros.")},
            [HELLO, NUMBER, GROUND, SWAP, STEP], 2,
        ),
        Scene(
            "complaint", ("Etwas reklamieren", "Make a complaint"), ("Bleib freundlich, aber bleib dran.", "Stay friendly, but do not give up."),
            "You work at the customer service of a shop. You need the date and what exactly is wrong before you can help. You first offer a voucher, and money back only if "
            "the customer insists politely.",
            {"friendly": ("Kundenservice, guten Tag! Wie kann ich Ihnen helfen?", "Customer service, hello! How can I help you?"),
             "busy": ("Kundenservice. Bitte fassen Sie sich kurz, die Leitung ist voll.", "Customer service. Please be brief, the line is busy."),
             "critical": ("Kundenservice. Haben Sie den Kassenbon zur Hand?", "Customer service. Do you have the receipt at hand?")},
            [HELLO, FACT, WISH, CALM, STEP], 3,
        ),
    )
}  # fmt: skip


class Line(BaseModel):
    me: bool
    text: str = Field(max_length=700)
    seconds: float = 0  # how long it took to say it, if it was spoken


class Reply(BaseModel):
    say: str = Field(description="What you say now: one or two short spoken German sentences.")
    over: bool = Field(False, description="true only if you have said goodbye.")


HOW = {
    "friendly": "You are friendly and patient, but you do not agree to everything at once.",
    "busy": "You are short of time. You speak in very short sentences and want to get to the point.",
    "critical": "You are sceptical. You raise one concrete objection at a time, but a good answer convinces you.",
}
BYE = r"\b(?:wiederhoeren|wiedersehen|tschuess|schoenen (?:tag|abend)|danke fuer das gespraech|vielen dank fuer das gespraech|goodbye|bye)\b"
GOODBYE = {
    "friendly": "Gern geschehen. Auf Wiederhören, und einen schönen Tag noch!",
    "busy": "Alles klar. Auf Wiederhören!",
    "critical": "Danke für das Gespräch. Wir überlegen es uns. Auf Wiederhören.",
}
GOODBYE_EN = {
    "friendly": "You are welcome. Goodbye, and have a nice day!",
    "busy": "All right. Goodbye!",
    "critical": "Thank you for the talk. We will think about it. Goodbye.",
}
SPARE = {
    "friendly": [
        "Das klingt interessant. Können Sie mir etwas mehr dazu sagen?",
        "Verstehe. Wann bräuchten Sie das denn?",
        "Gut. Wie wollen wir verbleiben?",
    ],
    "busy": ["Was genau brauchen Sie?", "Bis wann?", "Gut. Wie verbleiben wir?"],
    "critical": [
        "Das überzeugt mich noch nicht. Was spricht denn dafür?",
        "Das höre ich öfter. Was ist bei Ihnen anders?",
        "Hm. Und wie geht es dann weiter?",
    ],
}
SPARE_EN = {
    "friendly": ["That sounds interesting. Can you tell me a little more?", "I see. When would you need it?", "Good. How shall we leave it?"],
    "busy": ["What exactly do you need?", "By when?", "Good. What is next?"],
    "critical": ["I am not convinced yet. What speaks for it?", "I hear that a lot. What is different with you?", "Hm. And what happens then?"],
}


def reply(scene: Scene, mood: str, lines: list[Line], about: str, llm: LLMProvider, lang: str = "de") -> Reply:
    """The next sentence of the other side. If the model fails or repeats itself, a prepared one goes on."""
    turns = sum(x.me for x in lines)
    if turns > 1 and re.search(BYE, fold(lines[-1].text)):
        return Reply(say=(GOODBYE if lang == "de" else GOODBYE_EN)[mood], over=True)
    before = {fold(x.text) for x in lines if not x.me}
    end = " It is time to end the conversation: agree on what happens next or decline politely, and say goodbye." if turns >= LONG else ""
    tongue = "Speak German and use Sie." if lang == "de" else "Speak English."
    system = (
        f"You play the other side in a conversation somebody practises. {scene.role} {HOW[mood]} {tongue}\n"
        f"Answer only what was said last, in one or two short sentences as people speak on the phone. At most one question. Never speak for the "
        f"other person, never explain, never praise the exercise.{end}"
    )
    if about:
        system += f"\nWhat is known: {about}"
    talk = "\n".join(f"{'Caller' if x.me else 'You'}: {x.text}" for x in lines[-12:])
    try:
        r = llm.complete(system, f"{talk}\nYou:", Reply)
    except LLMError:
        r = Reply(say="")
    said = re.sub(r"^\s*(?:you|caller|sie|ich)\s*:\s*", "", r.say.strip().strip('"„“'), flags=re.I)
    said = " ".join(re.split(r"(?<=[.!?])\s+(?=[A-ZÄÖÜ])", said)[:3])[:320]
    if len(said) < 3 or fold(said) in before:
        spare = (SPARE if lang == "de" else SPARE_EN)[mood]
        said = next((s for s in spare if fold(s) not in before), spare[-1])
        r.over = False
    return Reply(say=said, over=(r.over and turns >= 3) or turns >= LONG + 3)


# --- the review ------------------------------------------------------------------------------------------------------------------------------------

FILLERS = {
    "de": r"\b(?:aehm?|oehm?|hm+|halt|quasi|sozusagen|irgendwie|eigentlich|im prinzip|ein bisschen|vielleicht|glaube ich|keine ahnung)\b",
    "en": r"\b(?:uh+m?|erm?|like|basically|actually|kind of|sort of|you know|maybe)\b",
}


@dataclass
class Review:
    points: list[dict] = field(default_factory=list)  # aim, met, quote, tip
    numbers: list[tuple[str, str]] = field(default_factory=list)
    better: list[tuple[str, str]] = field(default_factory=list)  # what was said, a clearer wording
    fillers: dict[str, int] = field(default_factory=dict)


def fillers(text: str, lang: str = "de") -> dict[str, int]:
    out: dict[str, int] = {}
    for m in re.findall(FILLERS[lang], fold(text)):
        out[m] = out.get(m, 0) + 1
    return out


def review(scene: Scene, lines: list[Line], lang: str = "de") -> Review:
    i, mine = int(lang == "en"), [x for x in lines if x.me and x.text.strip()]
    out = Review()
    for aim in scene.aims:
        found = next((x.text for x in (mine[: aim.first] if aim.first else mine) if re.search(aim.words, fold(x.text))), "")
        out.points.append({"key": aim.key, "met": bool(found), "said": aim.said[i], "quote": found, "tip": "" if found else aim.tip[i]})
    words = sum(len(x.text.split()) for x in mine)
    theirs = sum(len(x.text.split()) for x in lines if not x.me)
    if words:
        out.numbers.append((("Dein Redeanteil", "Your share")[i], f"{words / (words + theirs):.0%}".replace("%", " %" if lang == "de" else "%")))
        out.numbers.append((("Wörter pro Antwort", "Words per answer")[i], str(round(words / len(mine)))))
        out.numbers.append((("Eigene Fragen", "Your questions")[i], str(sum(x.text.count("?") for x in mine))))
    timed = [x for x in mine if x.seconds > 1.5]
    if timed:
        pace = round(sum(len(x.text.split()) for x in timed) / sum(x.seconds for x in timed) * 60)
        out.numbers.append((("Wörter pro Minute", "Words per minute")[i], str(pace)))
    for x in mine:
        for word, n in fillers(x.text, lang).items():
            out.fillers[word] = out.fillers.get(word, 0) + n
    return out


def weak(lines: list[Line], lang: str = "de") -> list[str]:
    """The sentences most worth another try: many fillers, or far too long."""
    mine = [x.text.strip() for x in lines if x.me and len(x.text.split()) >= 6]
    value = lambda t: 3 * sum(fillers(t, lang).values()) + max(0, len(t.split()) - 28) / 6  # noqa: E731
    return [t for t in sorted(mine, key=value, reverse=True) if value(t) >= 1][:2]


_DETOUR = {
    "de": r"\b(?:ähm?|öhm?|hm+|halt|quasi|sozusagen|irgendwie|eigentlich|im prinzip|ein bisschen|vielleicht|glaube ich|keine ahnung|mal|ehrlich gesagt|und so)\b",
    "en": r"\b(?:uh+m?|erm?|basically|actually|kind of|sort of|you know|maybe|like)\b",
}


def clearer(text: str, lang: str = "de") -> str:
    """The same sentence without fillers. Done by rules: the language model used to lose names and add wishes nobody had."""
    new = re.sub(_DETOUR[lang], " ", text, flags=re.I)
    new = re.sub(r"\s+([,.!?])", r"\1", re.sub(r"\s+", " ", new))
    new = re.sub(r"(?:,\s*)+(?=[,.!?])|^[\s,.]+", "", new)
    new = re.sub(r"^(?:ja|also|naja|nun|so|well)\b[\s,]*(?:also\b[\s,]*)?", "", new, flags=re.I).strip()
    new = new[:1].upper() + new[1:]
    return new if len(new.split()) >= 3 and fold(new) != fold(text) else ""
