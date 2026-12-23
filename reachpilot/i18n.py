"""Tiny German/English string table for the web pages."""

STRINGS: dict[str, tuple[str, str]] = {
    "tagline": ("Finde die Richtigen. Schreib ihnen persönlich.", "Find the right people. Write to them personally."),
    "start_title": ("Was möchtest du erreichen?", "What do you want to achieve?"),
    "mode_job": ("Ich suche eine Stelle", "I'm looking for a job"),
    "mode_job_hint": ("Passende Stellen finden und Bewerbungen schreiben", "Find matching jobs and write applications"),
    "mode_sales": ("Ich verkaufe etwas", "I sell something"),
    "mode_sales_hint": ("Passende Kunden für ein Produkt oder eine Dienstleistung", "Find customers for a product or service"),
    "mode_inquiry": ("Ich habe eine Anfrage", "I have a request"),
    "mode_inquiry_hint": ("Angebote einholen, Kooperationen, Locations, Sponsoren", "Get quotes, partners, venues, sponsors"),
    "describe": ("Beschreib es in deinen Worten", "Describe it in your own words"),
    "describe_help": (
        "Was bietest oder suchst du, für wen, wo? Je genauer, desto besser die Treffer.",
        "What do you offer or need, for whom, where? The more precise, the better the matches.",
    ),
    "csv": ("Eigene Liste (CSV, optional)", "Your own list (CSV, optional)"),
    "csv_help": (
        "Spalten: name, city, website, email, phone, legal_basis (consent / existing_customer)",
        "Columns: name, city, website, email, phone, legal_basis (consent / existing_customer)",
    ),
    "start": ("Suche starten", "Start search"),
    "previous": ("Bisherige Suchen", "Previous searches"),
    "nav_new": ("Neue Suche", "New search"),
    "nav_docs": ("Meine Unterlagen", "My documents"),
    "nav_settings": ("Einstellungen", "Settings"),
    "running": ("Läuft …", "Running …"),
    "results": ("Ergebnisse", "Results"),
    "fit": ("Passung", "Fit"),
    "channel": ("Weg", "Channel"),
    "status": ("Status", "Status"),
    "approve_all": ("Alle Bewerbungen freigeben", "Approve all applications"),
    "send": ("Freigegebene senden", "Send approved"),
    "call_list": ("Anrufliste herunterladen", "Download call list"),
    "intake_title": ("Stimmt das so?", "Is this right?"),
    "intake_lead": (
        "So habe ich dich verstanden. Ergänze, was fehlt: Je genauer deine Angaben, desto genauer die Treffer.",
        "This is how I understood you. Add what is missing: the more precise your details, the better the matches.",
    ),
    "drafting": ("Ich lese deine Beschreibung …", "Reading your description …"),
    "f_goal_job": ("Was suchst du?", "What are you looking for?"),
    "f_goal": ("Was bietest oder brauchst du?", "What do you offer or need?"),
    "f_job_titles": ("Stellenbezeichnungen", "Job titles"),
    "f_job_titles_help": ("Mit Komma trennen. Nach jeder wird einzeln gesucht.", "Separate with commas. Each one is searched on its own."),
    "f_employment": ("Anstellungsart", "Employment type"),
    "f_any": ("egal", "any"),
    "f_industries": ("Branchen", "Industries"),
    "f_industries_help": ("Wen willst du erreichen? z. B. Restaurant, Hotel, Zahnarzt", "Who do you want to reach? e.g. restaurant, hotel, dentist"),
    "f_regions": ("Orte", "Places"),
    "f_radius": ("Umkreis in km", "Radius in km"),
    "f_remote": ("Homeoffice in ganz Deutschland auch", "Remote anywhere in Germany too"),
    "f_must": ("Was muss unbedingt erfüllt sein?", "What must be fulfilled?"),
    "f_must_help": (
        "Ein Kriterium pro Zeile. Jeder Treffer wird einzeln daran geprüft, mit Textbeleg. Wer eins davon nicht erfüllt, wird aussortiert.",
        "One criterion per line. Every match is checked against each, with a quote. Whoever fails one is sorted out.",
    ),
    "f_nice": ("Was wäre schön, ist aber kein Muss?", "What would be nice, but is no must?"),
    "f_exclusions": ("Was willst du auf keinen Fall?", "What do you not want at all?"),
    "f_exclusions_help": ("Wörter im Namen oder Titel, z. B. Vertrieb, Zeitarbeit", "Words in the name or title, e.g. sales, temp agency"),
    "f_keywords": ("Weitere Suchwörter", "More search words"),
    "f_details": ("Noch etwas Wichtiges?", "Anything else that matters?"),
    "f_max": ("Wie viele genau prüfen?", "How many to check in depth?"),
    "f_max_help": ("Mehr dauert länger.", "More takes longer."),
    "f_drafts": ("Für wie viele gleich eine Nachricht schreiben?", "Write a message for how many right away?"),
    "f_drafts_help": (
        "Die besten zuerst. Für alle anderen schreibt die KI per Klick auf der Seite des Treffers.",
        "Best matches first. For all others the AI writes with one click on the page of the match.",
    ),
    "f_questions": ("Rückfragen zu deiner Beschreibung", "Questions about your description"),
    "f_missing": ("Diese Angabe brauche ich für die Suche.", "I need this for the search."),
    "no_draft": (
        "Hier gibt es noch keine Nachricht. Automatisch schreibt die KI nur für die besten Treffer, das spart Zeit.",
        "No message yet. The AI only writes for the best matches on its own, that saves time.",
    ),
    "write_draft": ("Nachricht schreiben", "Write a message"),
    "no_docs": (
        "Du hast noch keine Unterlagen hochgeladen. Ohne Lebenslauf oder Produktbeschreibung bleiben die Nachrichten allgemein.",
        "You have not uploaded any documents yet. Without a CV or product sheet the messages stay generic.",
    ),
    "source_failed": ("Eine Datenquelle hat nicht geantwortet", "A data source did not answer"),
    "source_failed_help": (
        "Die Ergebnisse sind deshalb unvollständig. Klicke in ein paar Minuten auf „Weitere suchen“. Details stehen im Protokoll.",
        "The results are therefore incomplete. Click “Find more” in a few minutes. Details are in the log.",
    ),
    "label_title": ("Treffer bewerten", "Rate the matches"),
    "label_help": (
        "Würdest du dich hier melden? Die Reihenfolge ist zufällig, und die Bewertung der App bleibt verdeckt, damit sie dich nicht beeinflusst.",
        "Would you get in touch here? The order is random and the app's own score stays hidden, so that it does not influence you.",
    ),
    "label_done": ("Alles bewertet. Danke!", "All rated. Thank you!"),
    "open_source": ("Original öffnen", "Open original"),
    "skip": ("Überspringen", "Skip"),
    "ai_title": ("Vorschläge der KI", "Suggestions from the AI"),
    "ai_wait": ("Die KI liest deine Angaben und prüft Suchwörter …", "The AI reads your details and checks search words …"),
    "ai_help": ("Klicke an, was passt. Nur was du anklickst, kommt in die Suche.", "Click what fits. Only what you click is added to the search."),
    "ai_none": ("Keine weiteren Vorschläge. Deine Angaben reichen so.", "No further suggestions. Your details are fine."),
    "ai_failed": ("Die KI ist gerade nicht erreichbar. Du kannst trotzdem suchen.", "The AI is not available right now. You can still search."),
    "ai_again": ("Neue Vorschläge zu meinen Angaben", "New suggestions for my details"),
    "writing": (
        "Alle Treffer sind geprüft. Du kannst sie schon ansehen, die Nachrichten kommen nach und nach dazu.",
        "All matches are checked. You can look at them already, the messages follow one by one.",
    ),
    "refine": ("Angaben ändern", "Change details"),
    "criteria": ("Deine Kriterien", "Your criteria"),
    "sorted_out": ("Aussortiert", "Sorted out"),
    "yes": ("erfüllt", "fulfilled"),
    "no": ("nicht erfüllt", "not fulfilled"),
    "unknown": ("unklar", "unclear"),
    "likely": ("vermutlich erfüllt, nichts Gegenteiliges gefunden", "probably fulfilled, nothing to the contrary found"),
    "rerun": ("Weitere suchen", "Find more"),
    "legal_title": ("Warum nicht einfach alle anmailen?", "Why not just email everyone?"),
    "legal_text": (
        "Werbe-E-Mails ohne vorherige Einwilligung sind nach § 7 UWG unzulässig – auch an Firmen. "
        "ReachPilot schreibt dir deshalb Anrufleitfäden, Kontaktformular-Texte und LinkedIn-Nachrichten. "
        "Per E-Mail verschickt es nur an Kontakte, für die du eine Einwilligung oder eine bestehende "
        "Kundenbeziehung markierst, und nur nach deiner Freigabe.",
        "Under German law (§ 7 UWG) advertising emails without prior consent are not allowed – also to "
        "businesses. ReachPilot therefore writes call scripts, contact-form texts and LinkedIn notes. It only "
        "emails contacts you marked as consenting or existing customers, and only after you approve.",
    ),
    "facts": ("Was ReachPilot herausgefunden hat", "What ReachPilot found out"),
    "sources": ("Quellen", "Sources"),
    "contacts": ("Kontakte", "Contacts"),
    "message": ("Nachricht", "Message"),
    "approve": ("Freigeben", "Approve"),
    "approved": ("Freigegeben", "Approved"),
    "save": ("Speichern", "Save"),
    "copy": ("Kopieren", "Copy"),
    "copied": ("Kopiert", "Copied"),
    "fits": ("Passt", "Fits"),
    "no_fit": ("Passt nicht", "Doesn't fit"),
    "docs_title": ("Meine Unterlagen", "My documents"),
    "docs_help": (
        "Lebenslauf, Produktbeschreibung, Preisliste … ReachPilot verwendet nur Aussagen aus diesen Unterlagen.",
        "CV, product sheet, price list … ReachPilot only uses statements from these documents.",
    ),
    "upload": ("Hochladen", "Upload"),
    "attach": ("bei Bewerbungen anhängen", "attach to applications"),
    "delete": ("Löschen", "Delete"),
    "settings_title": ("Einstellungen", "Settings"),
    "empty_campaigns": ("Noch keine Suche. Beschreib oben, wen du erreichen willst.", "No searches yet. Describe above who you want to reach."),
    "empty_results": ("Noch keine Ergebnisse.", "No results yet."),
}

STATUS_LABELS = {
    "draft": ("Entwurf", "Draft"),
    "approved": ("Freigegeben", "Approved"),
    "sent": ("Gesendet", "Sent"),
    "blocked": ("Gesperrt", "Blocked"),
    "failed": ("Fehler", "Error"),
    "ok": ("recherchiert", "researched"),
    "partial": ("teilweise", "partial"),
    "email": ("E-Mail", "Email"),
    "call": ("Anruf", "Call"),
    "form": ("Kontaktformular", "Contact form"),
    "linkedin": ("LinkedIn", "LinkedIn"),
    "none": ("keine Einwilligung", "no consent"),
    "consent": ("Einwilligung liegt vor", "consent given"),
    "existing_customer": ("Bestandskunde", "existing customer"),
    "inquiry_request": ("echte Anfrage (keine Werbung)", "genuine request (no ad)"),
    "job_posting": ("Stellenausschreibung", "job posting"),
    "job_application": ("Bewerbung", "Job application"),
    "sales": ("Verkauf", "Sales"),
    "inquiry": ("Anfrage", "Request"),
    "new": ("neu", "new"),
    "running": ("läuft", "running"),
    "drafting": ("wird gelesen", "being read"),
    "intake": ("Angaben fehlen noch", "details needed"),
    "ready": ("fertig", "done"),
}


def translator(lang: str):
    i = 1 if lang == "en" else 0

    def t(key: str) -> str:
        if key in STRINGS:
            return STRINGS[key][i]
        if key in STATUS_LABELS:
            return STATUS_LABELS[key][i]
        return key

    return t
