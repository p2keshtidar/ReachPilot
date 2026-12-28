"""What trades, shops and practices call themselves. Of ten car rentals with trailers one wrote "Anhängerverleih", the others "Anhänger mieten": only
the one was found. The words come from the websites that 285 real searches read. ! in front: this must prove nothing."""

import pytest

from reachpilot.sources.exact import EXACT
from reachpilot.told import told

SAID = {
    "Anhängerverleih": """Anhänger mieten | Anhängervermietung | Mietanhänger | Vermietung von Anhängern und Transportern | Leihanhänger |
        PKW-Anhänger zu vermieten | Verleih: PKW, Anhänger, Transporter | ! Wir reparieren Anhänger | ! PKW-Anhänger aller Marken""",
    "Bootsverleih": """Boote mieten | Tretboote zu vermieten | Verleih von Booten und Kanus | Boote und Kajaks mieten | Mietboote |
        ! Wir verkaufen Boote | ! Ferienwohnung mieten, Boot vorhanden""",
    "Boot mieten": "Bootsverleih | Boote zu vermieten | ! Bootszubehör",
    "Skiverleih": "Leihski | Skier ausleihen | Ski- und Snowboardverleih | ! Skiservice | ! Wir verkaufen Ski",
    "Wohnmobilvermietung": "Camper Miete | Wohnmobil günstig mieten | ! Der Kauf eines Wohnmobils hat gegenüber der Miete viele Vorteile",
    "Fahrradverleih": "Leihräder | E-Bikes mieten | ! Wir reparieren Fahrräder",
    "Autovermietung": "Mietwagen | Leihwagen | ! Autowerkstatt",
    "Baumaschinenverleih": "Mietpark | Vermietung von Baumaschinen | ! Baumaschinen aller Marken",  # these are sold
    # schools: a shop for divers and an art gallery teach nobody
    "Tauchschule": "Tauchkurse | Tauchen lernen | Tauchausbildung | ! Tauchen und Schnorcheln am Riff | ! Tauche ein in die digitale Welt",
    "Kunstschule": "Kunstkurse | Kunst lernen | ! Arbeiten von Künstlern der Region",
    "Jagdschule": "Jagdscheinkurse | Jagdschein machen | ! Punkte-Jagd | ! Verkauf nur mit gültigem Jagdschein",
    "Skischule": "Ski fahren lernen | Skikurse | ! Ski und Snowboards",
    # the name of a kind is met by the words people ask for it with, and a word by what others call the same
    "Wintergartenbauer": "Wintergärten aus Aluminium | ! Vordächer und Tore",
    "Schadstoffsanierung": "Asbestsanierung | Schimmelbeseitigung | ! Sanierung von Bädern",
    "Fahrzeugpflege": "Autoaufbereitung | Fahrzeugaufbereitung | ! Fahrzeugverkauf",
    "IT-Service": "Systemhaus | EDV-Betreuung | ! Impressum",
    "Mieterverein": "Mieterbund | Mieter helfen Mietern | ! Sie wollen mieten?",
    "Hautarzt": "Dermatologie | ! Hautpflege",
    "Handwerkskammer": "HWK | ! Handwerk",
    "Tischkicker": "Kicker und Dart | ! Stuttgarter Kickers | ! Hotel Kickert",
    # half a word that says nothing alone
    "Dorfladen": "! was sie in ihren Dörfern erlebt haben",
    "Weltladen": "fair gehandelt | ! Willkommen in der Welt der Bücher",
    "Copyshop": "Kopien ab 5 Cent | ! Copyright 2026",
    "Handyreparatur": "Smartphone-Reparatur | ! Handy: 0171 000",
    "Laufverein": "Lauftreff | Leichtathletik | ! Bleib auf dem Laufenden",
    "Ringerverein": "Unsere Ringer | ! 5. Zähringer Mannschaft | ! Nach langem Ringen | ! Ringe aus Gold",
    "Vollpension": "Halb- und Vollpension | ! vollständige Angaben",
    "Notfallpraxis": "Ärztlicher Bereitschaftsdienst | ! Im Notfall 112",
    # words that only sound like it
    "Bootshändler": "Boote und Yachten | ! Stiefeletten & Boots | ! Herren-Chelsea-Boot | ! Bootcamp im Park",
    "Anhängerhändler": "Verkauf von Anhängern | ! Ketten mit Anhänger | ! Schlüsselanhänger",
    "Accessoires": "Taschen und Accessoires | ! Schmuck ist weit mehr als ein Accessoire",
    "Kinesiologie": "Angewandte Kinesiologie | ! Kinesiologisches Taping",
    "Mühle": "Wassermühle von 1790 | ! Mühlendamm 5",
    "Übergrößen": "Mode in Übergrößen | ! eine übergroße Laterne",
    "Turnverein": "Turnen für Kinder | ! Turnier am Samstag",
    "Messerschleifer": "Messer- und Scherenschleifen | ! Messerschärfer",
    "Fertighausanbieter": "Massivhäuser | ! Holzhauser Str. 15",
    "Kräuterladen": "Kräuter und Gewürze | ! https://zeitung.example/region/kraeuterladen-in-der-altstadt",
}


@pytest.mark.parametrize(("wish", "line"), [(w, x.strip()) for w, lines in SAID.items() for x in lines.split("|")])
def test_what_they_call_it(wish, line):
    no = line.startswith("!")
    assert bool(told(wish, line.lstrip("! "))) != no


def test_every_kind_is_met_by_its_own_words():
    """Whoever adds a kind to the table writes down how people ask for it: these words count on a website too."""
    for kind in EXACT.values():
        if not any(x in kind.name.lower() for x in ("verleih", "vermiet")):
            assert all(told(kind.name, word) for word in kind.telling), kind.name
