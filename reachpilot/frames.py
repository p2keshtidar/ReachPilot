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
