"""Ready-made questions for posts that do not advertise.

A small model wrote questions such as "How do you attend a concert if you are not a member of the choir?". These frames are written
by hand; only the subject is filled in, and always after "Stichwort" or "Thema", where German grammar cannot go wrong."""

Pair = tuple[str, str]  # with "Sie", with "du"

GENERAL: list[Pair] = [
    (
        "Stichwort {t}: Was wäre Ihnen dabei am wichtigsten? Schreiben Sie es gern in die Kommentare.",
        "Stichwort {t}: Was wäre dir dabei am wichtigsten? Schreib es gern in die Kommentare.",
    ),
    (
        "Eine ehrliche Frage zum Thema {t}: Was hat Sie bisher davon abgehalten? Zeit, Geld oder etwas ganz anderes?",
        "Eine ehrliche Frage zum Thema {t}: Was hat dich bisher davon abgehalten? Zeit, Geld oder etwas ganz anderes?",
    ),
    (
        "Beim Thema {t} hat jeder seine eigenen Erfahrungen. Welche war Ihre beste, und welche würden Sie lieber vergessen?",
        "Beim Thema {t} hat jeder seine eigenen Erfahrungen. Welche war deine beste, und welche würdest du lieber vergessen?",
    ),
    (
        "Wen fragen Sie zuerst, wenn es um das Thema {t} geht: Familie, Freunde oder das Internet?",
        "Wen fragst du zuerst, wenn es um das Thema {t} geht: Familie, Freunde oder das Internet?",
    ),
    (
        "Stellen Sie sich vor, Sie dürften beim Thema {t} eine einzige Sache sofort verbessern. Welche wäre das?",
        "Stell dir vor, du dürftest beim Thema {t} eine einzige Sache sofort verbessern. Welche wäre das?",
    ),
    (
        "Welche Frage zum Thema {t} wollten Sie schon immer einmal stellen? Hier ist der richtige Ort dafür.",
        "Welche Frage zum Thema {t} wolltest du schon immer einmal stellen? Hier ist der richtige Ort dafür.",
    ),
]
QUESTIONS: dict[str, list[Pair]] = {
    "event": [
        (
            "Mit wem würden Sie am liebsten hingehen? Stichwort {t}: Markieren Sie die Person gern in den Kommentaren.",
            "Mit wem würdest du am liebsten hingehen? Stichwort {t}: Markiere die Person gern in den Kommentaren.",
        ),
        (
            "Stichwort {t}: Wann waren Sie zuletzt bei so einer Veranstaltung, und was ist Ihnen in Erinnerung geblieben?",
            "Stichwort {t}: Wann warst du zuletzt bei so einer Veranstaltung, und was ist dir in Erinnerung geblieben?",
        ),
        (
            "Was macht für Sie einen gelungenen Abend aus: das Programm, die Menschen oder das Gespräch danach?",
            "Was macht für dich einen gelungenen Abend aus: das Programm, die Menschen oder das Gespräch danach?",
        ),
    ],
    "hire": [
        (
            "Was ist Ihnen bei der Arbeit am wichtigsten: feste Zeiten, ein gutes Team oder Aufgaben, die Freude machen?",
            "Was ist dir bei der Arbeit am wichtigsten: feste Zeiten, ein gutes Team oder Aufgaben, die Freude machen?",
        ),
        (
            "Woran haben Sie am ersten Tag gemerkt, dass Sie in einem Betrieb richtig sind?",
            "Woran hast du am ersten Tag gemerkt, dass du in einem Betrieb richtig bist?",
        ),
        (
            "Kennen Sie jemanden, der gerade eine neue Arbeit sucht? Dann leiten Sie diesen Beitrag gern weiter.",
            "Kennst du jemanden, der gerade eine neue Arbeit sucht? Dann leite diesen Beitrag gern weiter.",
        ),
    ],
    "visible": [
        (
            "Eine Frage an alle, die einstellen: Woran erkennen Sie in einer Bewerbung zuerst, dass jemand gut ins Team passt?",
            "Eine Frage an alle, die einstellen: Woran erkennst du in einer Bewerbung zuerst, dass jemand gut ins Team passt?",
        ),
        (
            "Was möchten Sie von Bewerbern sehen: einen lückenlosen Lebenslauf oder drei gute Arbeitsproben?",
            "Was möchtest du von Bewerbern sehen: einen lückenlosen Lebenslauf oder drei gute Arbeitsproben?",
        ),
        (
            "Welche Fähigkeit fehlt in Ihrem Team gerade am meisten? Mich interessiert, was in der Praxis wirklich gebraucht wird.",
            "Welche Fähigkeit fehlt in deinem Team gerade am meisten? Mich interessiert, was in der Praxis wirklich gebraucht wird.",
        ),
        (
            "Was hat Sie bei einem neuen Teammitglied zuletzt positiv überrascht?",
            "Was hat dich bei einem neuen Teammitglied zuletzt positiv überrascht?",
        ),
    ],
    "members": [
        (
            "Stichwort {t}: Was müsste passen, damit Sie einfach einmal vorbeikommen? Der Tag, die Uhrzeit oder eine nette Begleitung?",
            "Stichwort {t}: Was müsste passen, damit du einfach einmal vorbeikommst? Der Tag, die Uhrzeit oder eine nette Begleitung?",
        ),
        (
            "Wann haben Sie zuletzt etwas zum ersten Mal ausprobiert? Erzählen Sie uns davon.",
            "Wann hast du zuletzt etwas zum ersten Mal ausprobiert? Erzähl uns davon.",
        ),
        (
            "Wofür würden Sie sich gern eine Stunde pro Woche Zeit nehmen, wenn jemand mitmacht?",
            "Wofür würdest du dir gern eine Stunde pro Woche Zeit nehmen, wenn jemand mitmacht?",
        ),
    ],
}

CHECK_GENERAL: list[Pair] = [
    (
        "Vier Fragen, die vor einer Entscheidung zum Thema {t} helfen:\n• Was brauche ich wirklich, und was wäre nur nett?\n"
        "• Wen kenne ich, der damit schon Erfahrung hat?\n• Was passiert, wenn ich noch ein Jahr warte?\n"
        "• Welche Frage habe ich noch niemandem gestellt?",
        "",
    ),
    (
        "Thema {t}, kurz zum Abhaken vor dem ersten Gespräch:\n• Was soll danach besser sein als heute?\n• Was darf es kosten, an Geld und an Zeit?\n"
        "• Wer entscheidet mit?\n• Woran merke ich, dass es sich gelohnt hat?",
        "",
    ),
    (
        "Drei Fragen, mit denen sich Angebote zum Thema {t} leichter vergleichen lassen:\n• Was ist im Preis enthalten, und was kommt dazu?\n"
        "• Wer ist Ansprechpartner, wenn etwas nicht klappt?\n• Wie komme ich wieder heraus, wenn es nicht passt?",
        "",
    ),
]
CHECKLISTS: dict[str, list[Pair]] = {
    "hire": [
        (
            "Neue Stelle? Vier Fragen, die im Vorstellungsgespräch erlaubt sind und viel verraten:\n• Wie sieht ein ganz normaler Tag aus?\n"
            "• Wer arbeitet mich ein, und wie lange?\n• Was machen die Leute hier gern?\n• Warum ist die Stelle frei?",
            "",
        ),
        (
            "Passt die Arbeit zu mir? Vier Fragen für zu Hause:\n• Passen die Zeiten zu meinem Alltag?\n• Wie komme ich hin und zurück?\n"
            "• Welche Aufgaben machen mir Freude?\n• Was möchte ich in einem Jahr können?",
            "",
        ),
    ],
    "members": [
        (
            "Zum ersten Mal dabei? Diese Fragen helfen beim Start:\n• Brauche ich eigene Ausrüstung?\n• Kann ich erst einmal zuschauen?\n"
            "• Wer ist am Anfang für mich da?\n• Passt die Zeit in meine Woche?",
            "",
        ),
    ],
}


def frames(concept: str, kind: str, subject: str, address: str) -> list[str]:
    """All finished texts for this kind of post, the ones made for the concept first."""
    special, general = (CHECKLISTS, CHECK_GENERAL) if kind == "Checkliste" else (QUESTIONS, GENERAL)
    own = special.get(concept, [])
    # the general ones are about buying and deciding, which does not suit job adverts or a personal profile
    pairs = own + (general if concept not in ("hire", "visible") else [])
    texts = [(du or sie) if address == "du" else sie for sie, du in pairs]
    return [x.replace("{t}", subject) for x in texts if subject or "{t}" not in x]


# One idea for a picture or a film per kind of post. No model: "a happy team" would be the answer to everything.
PICTURES: dict[str, list[str]] = {
    "Einblick": [
        "Hände bei der Arbeit, ganz nah. Gesichter braucht es dafür nicht.",
        "Vorher und nachher nebeneinander, vom selben Platz aus fotografiert.",
        "Der Arbeitsplatz, wie er wirklich aussieht, am Morgen bevor es losgeht.",
        "Ein Werkzeug oder Material, das kaum jemand kennt, auf einfachem Hintergrund.",
    ],
    "Angebot": [
        "Das Angebot im Gebrauch, nicht im Regal und nicht als Logo.",
        "Ein einziges Stück groß im Bild, bei Tageslicht am Fenster.",
        "Der Moment, in dem jemand es zum ersten Mal in der Hand hält. Vorher um Erlaubnis fragen.",
    ],
    "Frage": [
        "Die Frage groß und gut lesbar auf einfarbigem Grund.",
        "Ein handgeschriebener Zettel mit der Frage, schräg von oben fotografiert.",
    ],
    "Checkliste": [
        "Die Fragen als Liste zum Speichern, je eine pro Bild.",
        "Ein Notizblock mit den Fragen und einem Stift daneben.",
    ],
    "Termin": [
        "Der Ort der Veranstaltung, dazu Datum und Uhrzeit groß im Bild.",
        "Ein Foto vom letzten Mal, wenn alle darauf einverstanden sind.",
        "Der Aufbau oder die Probe, kurz bevor es losgeht.",
    ],
    "Stelle": [
        "Der künftige Arbeitsplatz, so wie er ist.",
        "Das Team bei einer normalen Pause, wenn alle einverstanden sind.",
        "Eine typische Aufgabe in drei Bildern.",
    ],
    "Aufruf": [
        "Wofür die Hilfe gebraucht wird, zum Beispiel der leere Platz oder die volle Liste.",
        "Die Menschen, die schon dabei sind, wenn sie einverstanden sind.",
    ],
}
FILMED = ("TikTok",)
WITH_PICTURE = ("Instagram", "Facebook", "LinkedIn", *FILMED)


def picture_idea(platform: str, kind: str, number: int) -> str:
    ideas = PICTURES.get(kind) if platform in WITH_PICTURE else None
    return ideas[number % len(ideas)] if ideas else ""


# --- posts about the user's own facts ---------------------------------------
# The small model repeated one and the same invitation with "broken objects" that nobody had mentioned. With two facts
# or more, the user's sentences speak for themselves: another fact in front each time, a hook and a last line written by hand.

HOOKS: dict[str, list[Pair]] = {
    "offer": [
        ("Gut zu wissen zum Thema {t}:", "Gut zu wissen zum Thema {t}:"),
        ("Stichwort {t}: Das Wichtigste in Kürze.", "Stichwort {t}: Das Wichtigste in Kürze."),
        ("{t}, kurz erklärt:", "{t}, kurz erklärt:"),
        ("Falls Sie sich gerade mit dem Thema {t} beschäftigen:", "Falls du dich gerade mit dem Thema {t} beschäftigst:"),
    ],
    "members": [
        ("Zum ersten Mal dabei? Das ist gut zu wissen:", "Zum ersten Mal dabei? Das ist gut zu wissen:"),
        ("Lust auf etwas Neues und nette Gesellschaft?", "Lust auf etwas Neues und nette Gesellschaft?"),
        ("Noch unsicher, ob das etwas für Sie ist?", "Noch unsicher, ob das etwas für dich ist?"),
        ("Stichwort {t}: Das Wichtigste in Kürze.", "Stichwort {t}: Das Wichtigste in Kürze."),
    ],
    "event": [
        ("Stichwort {t}: Das erwartet Sie.", "Stichwort {t}: Das erwartet dich."),
        ("{t}: Das ist gut zu wissen.", "{t}: Das ist gut zu wissen."),
    ],
}
LAST: dict[str, list[Pair]] = {
    "offer": [
        ("Fragen dazu? Schreiben Sie gern.", "Fragen dazu? Schreib gern."),
        ("Kennen Sie jemanden, für den das passt? Sagen Sie es gern weiter.", "Kennst du jemanden, für den das passt? Sag es gern weiter."),
        ("Interesse? Melden Sie sich gern.", "Interesse? Melde dich gern."),
    ],
    "members": [
        ("Schauen Sie einfach einmal vorbei.", "Schau einfach einmal vorbei."),
        ("Bringen Sie gern jemanden mit.", "Bring gern jemanden mit."),
        ("Fragen vorab? Schreiben Sie uns gern.", "Fragen vorab? Schreib uns gern."),
    ],
    "event": [
        ("Wir freuen uns auf Sie.", "Wir freuen uns auf dich."),
        ("Bringen Sie gern jemanden mit.", "Bring gern jemanden mit."),
        ("Sagen Sie es gern weiter.", "Sag es gern weiter."),
    ],
}


def countdown(days: int) -> str:
    """The first line of an invitation, true on the day it is posted."""
    if days == 0:
        return "Heute ist es so weit!"
    if days == 1:
        return "Morgen ist es so weit!"
    if days < 7:
        return f"In {('', '', 'zwei', 'drei', 'vier', 'fünf', 'sechs')[days]} Tagen ist es so weit!"
    weeks = {7: "Noch eine Woche!", 14: "Noch zwei Wochen!", 21: "Noch drei Wochen!", 28: "Noch vier Wochen!"}
    return weeks.get(days, "Schon notiert?")


def composed(plan: str, subject: str, goal: str, facts: list[str], address: str, number: int, days: int | None = None, step: str = "") -> str:
    """facts: the user's own sentences. number: how many such posts came before. days: until the event. step: the user's last line."""
    i = 1 if address == "du" else 0
    if plan == "selling":  # a company about its own offer: the offer and one proven fact are enough
        plan, enough = "offer", 1
    else:
        enough = 2
    if plan not in HOOKS or len(facts) < enough or not subject:
        return ""
    at = number % len(facts)
    turned = [x if x[-1] in ".!?" else f"{x}." for x in facts[at:] + facts[:at]]
    hook = countdown(days) if days is not None else HOOKS[plan][number % len(HOOKS[plan])][i].format(t=subject)
    if days is not None:  # what and when come first, one detail after the other follows
        body = [goal, " ".join(turned[: 3 if number % 2 == 0 else 2])]
    else:
        body = [" ".join(turned[:2]), goal] if number % 2 == 0 else [goal, " ".join(turned[:2])]
    last = step or LAST[plan][number % len(LAST[plan])][i]
    return "\n\n".join(x for x in (hook, *body, last) if x)
