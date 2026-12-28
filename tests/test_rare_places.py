"""285 names of places searched for real, and every result read. Who does not say it, is not it: a search for an Ausländerbehörde showed help for
addicts, a sailmaker was any tailor and a balloon ride a museum. And what the map knows nowhere nearby may be eighty kilometres away."""

import json
from uuid import uuid4

import pytest
from sqlmodel import Session, select

from reachpilot.agent.fit import check_fit, known_of
from reachpilot.db import init_db
from reachpilot.models import Campaign, FitResult, Organisation
from reachpilot.pipeline import _others, run_campaign
from reachpilot.profile import TargetProfile
from reachpilot.services import make_services
from reachpilot.settings import Settings
from reachpilot.sources.base import Candidate
from reachpilot.sources.own_map import Area, OwnMap, named_so, write


def shown(tmp_path, kinds, goal, places, must=(), says="", km=25):
    """A whole search on a small map around Mainz. places: tags, or (tags, degrees to the north; 0.1 are eleven kilometres)."""
    places = [p if isinstance(p, tuple) else (p, n / 500) for n, p in enumerate(places, 1)]
    rows = [("node", n, 50.0 + north, 8.27, tags) for n, (tags, north) in enumerate(places, 1)]
    file = tmp_path / f"{uuid4().hex}.db"
    write(file, rows, [("Mainz", 50.0, 8.27, 200_000)])
    services = make_services(Settings(data_dir=str(tmp_path / "data"), demo=False))
    services.sources["openstreetmap"], services.llm = OwnMap(file), None
    p = TargetProfile(mode="inquiry", concept=goal, offer_summary=kinds[0], industries=kinds, regions=["Mainz"], must_have=list(must), radius_km=km)
    with Session(init_db(f"sqlite:///{file}.found")) as s:
        said = says or f"{kinds[0]} in Mainz"
        camp = Campaign(mode="inquiry", concept=goal, description=said, profile_json=p.model_dump_json(), status="running")
        s.add(camp)
        s.commit()
        run_campaign(s, camp.id, services)
        found = s.exec(select(Organisation, FitResult).join(FitResult, FitResult.organisation_id == Organisation.id))
        return {o.name for o, fit in found if not json.loads(fit.data_json).get("rejected")}


DOCTOR, HOLIDAY = "firms-person-praxis-finden--facharzt", "firms-person-ausflug-planen"


def test_whoever_is_asked_instead_has_to_say_it(tmp_path):
    advice = [{"name": f"Beratungsstelle {n}", "office": "charity"} for n in range(3)]
    office = {"name": "Ausländerbehörde Beispielstadt", "office": "government"}
    assert shown(tmp_path, ["Ausländerbehörde"], "firms-person-beratungsstelle-finden", [*advice, office]) == {office["name"]}
    # a doctor may know about hormones without being mapped as such, and has to say so
    doctors = [{"name": "Praxis Dr. Beispiel", "amenity": "doctors"}, {"name": "Praxis für Innere Medizin und Endokrinologie", "amenity": "doctors"}]
    assert shown(tmp_path, ["Endokrinologe"], DOCTOR, doctors) == {"Praxis für Innere Medizin und Endokrinologie"}


def test_a_paediatrician_is_for_children(tmp_path):
    practices = [{"name": "Kinderarztpraxis Beispiel, Endokrinologie", "amenity": "doctors", "healthcare:speciality": "paediatrics"}]
    assert shown(tmp_path, ["Endokrinologe"], DOCTOR, practices) == set()
    assert len(shown(tmp_path, ["Endokrinologe"], DOCTOR, practices, says="Endokrinologe für mein Kind in Mainz")) == 1


def test_others_come_along_only_if_they_offer_it(tmp_path):
    """Some psychotherapists work with hypnosis. Ten who say nothing about it are no help."""
    places = [
        {"name": "Psychotherapie Beispiel", "healthcare": "psychotherapist"},
        {"name": "Psychotherapie und Hypnose Muster", "healthcare": "psychotherapist"},
        {"name": "Hypnosepraxis Beispiel", "office": "company"},
    ]
    found = shown(tmp_path, ["Hypnosetherapie", "Psychotherapie"], "firms-person-praxis-finden--psychotherapie", places, ["Hypnosetherapie"])
    assert found == {"Psychotherapie und Hypnose Muster", "Hypnosepraxis Beispiel"}


def test_what_the_map_knows_nowhere_nearby(tmp_path):
    drills = {"name": "Brunnenbau Beispiel", "craft": "water_well_drilling"}
    goal = "firms-person-handwerker-finden"
    assert shown(tmp_path, ["Brunnenbauer"], goal, [(drills, 0.75)]) == {drills["name"]}  # 83 km
    assert shown(tmp_path, ["Brunnenbauer"], goal, [(drills, 1.0)]) == set()  # 111 km
    assert shown(tmp_path, ["Brunnenbauer"], goal, [(drills, 0.75)], km=10) == set()  # whoever says "10 km" means it
    may = [{"name": f"Autohaus {n}, Brunnenbau", "craft": "builder"} for n in range(1, 5)]  # enough nearby, by their names
    assert drills["name"] not in shown(tmp_path, ["Brunnenbauer"], goal, [*may, (drills, 0.75)])
    club = {"name": "Baseballclub Beispiel e.V.", "club": "sport", "sport": "baseball"}  # nobody trains so far away
    here = {"name": "Baseballverein Mainz e.V.", "club": "sport", "sport": "baseball"}
    assert shown(tmp_path, ["Baseballverein"], "firms-person-sportangebot-finden", [here, (club, 0.75)]) == {here["name"]}
    assert shown(tmp_path, ["Baseballverein"], "firms-person-sportangebot-finden", [(club, 0.75)]) == {club["name"]}  # but better than nothing
    slope = {"name": "Skigebiet Beispielberg", "landuse": "winter_sports"}  # but for a day in the snow
    assert shown(tmp_path, ["Skigebiet"], HOLIDAY, [(slope, 0.75)]) == {slope["name"]}


def test_the_office_of_another_county_is_not_in_charge(tmp_path):
    """The map knows no Ausländerbehörde in this town: the one 40 km away does not help, the town hall does. And at night a hospital."""
    hall, far = {"name": "Rathaus Beispielstadt", "amenity": "townhall"}, {"name": "Ausländerbehörde Kreis Muster", "office": "government"}
    goal = "firms-person-beratungsstelle-finden"
    assert shown(tmp_path, ["Ausländerbehörde"], goal, [hall, (far, 0.35)], km=50) == {hall["name"], far["name"]}
    here = {"name": "Ausländerbehörde Beispielstadt", "office": "government"}
    assert shown(tmp_path, ["Ausländerbehörde"], goal, [hall, here]) == {here["name"]}
    places = [
        {"name": "Klinikum Beispielstadt", "amenity": "hospital", "emergency": "yes"},
        {"name": "Hausarztpraxis Beispiel", "amenity": "doctors", "healthcare:speciality": "general;emergency"},
    ]
    assert shown(tmp_path, ["Bereitschaftspraxis"], DOCTOR, places) == {"Klinikum Beispielstadt"}
    offices = [{"name": "Erzbischöfliches Bauamt", "office": "government"}, {"name": "Rathaus Mainz", "amenity": "townhall"}]
    assert shown(tmp_path, ["Zulassungsstelle"], goal, offices) == {"Rathaus Mainz"}


def test_the_thing_itself_comes_before_whoever_offers_it_too(tmp_path):
    """A practice for urology next door mentions radiotherapy, the clinic for it is 17 km away."""
    p = TargetProfile(
        mode="inquiry", concept=DOCTOR, offer_summary="", industries=["Strahlentherapie"], regions=["Mainz"], must_have=["Strahlentherapie"]
    )
    clinic = Candidate(name="Strahlenklinik", source="openstreetmap", source_url="a", distance_km=17, raw={"healthcare:speciality": "radiotherapy"})
    other = Candidate(name="Urologie", source="openstreetmap", source_url="b", distance_km=3, raw={"_instead": "Strahlentherapie"})
    assert check_fit(p, clinic, "", None).value > check_fit(p, other, "Zusammenarbeit mit der Strahlentherapie", None).value > 0.3


def test_which_other_places_may_have_it():
    def others(kind, goal):
        camp = Campaign(mode="inquiry", concept=goal, description="")
        return _others(camp, TargetProfile(mode="inquiry", concept=goal, offer_summary=kind, industries=[kind]))

    assert others("Badminton", "firms-person-sportangebot-finden") == ["Fitnessstudio", "Sportverein"]
    assert others("Monteurzimmer", "firms-person-reise-planen") == ["Hotel", "Ferienwohnung"]
    for kind in ("Ballonfahrten", "Zoo", "Skigebiet"):  # nobody books a balloon at the zoo
        assert others(kind, HOLIDAY) == [], kind
    assert others("Buchbinder", "firms-person-etwas-anfertigen-lassen") == [] == others("Bereitschaftspraxis", DOCTOR)


@pytest.mark.parametrize(
    ("kind", "tags", "yes"),
    [
        ("Gesundheitsamt", {"name": "Bundesinstitut für Beispiele", "office": "government", "government": "healthcare"}, False),
        ("Gesundheitsamt", {"name": "Gesundheits- und Veterinäramt", "office": "government", "government": "healthcare"}, True),
        ("Sozialamt", {"name": "Ambulanter Justizdienst", "office": "government", "government": "social_services"}, False),
        ("Finanzamt", {"name": "Oberfinanzdirektion", "office": "government", "government": "tax"}, False),
        ("Ausländerbehörde", {"name": "Landeserstaufnahmeeinrichtung", "office": "government", "government": "migration"}, False),
        ("Stadtwerke", {"name": "BKK der Energieversorgung", "office": "insurance"}, False),
        ("Bereitschaftspraxis", {"name": "Dr. Beispiel", "amenity": "doctors", "healthcare:speciality": "general;emergency"}, False),
        ("Bereitschaftspraxis", {"name": "KV-Bereitschaftspraxis", "amenity": "doctors"}, True),
        ("Betriebsarzt", {"name": "Ergotherapie Beispiel", "healthcare": "therapist", "healthcare:speciality": "occupational"}, False),
        ("Kürschner", {"name": "Pelzer Elektro GmbH", "office": "company"}, False),
        ("Kürschner", {"name": "Pelzhaus Beispiel", "shop": "clothes"}, True),
        ("Münzhändler", {"name": "Münzkabinett Beispiel", "shop": "collector"}, True),
        ("Hundezüchter", {"name": "Truthahnhof Beispiel", "amenity": "animal_breeding"}, False),
        ("Hundezüchter", {"name": "Labrador vom Beispielhof", "amenity": "animal_breeding"}, True),
        ("Skischule", {"name": "Prenski-Schule", "amenity": "school"}, False),
        ("Schauspielschule", {"name": "Beispiel Contracting GmbH", "office": "company"}, False),
        ("Tischfußball", {"name": "Hotel Kickert", "amenity": "restaurant"}, False),
        ("Mühle", {"name": "Freibad Mühlendamm", "leisure": "water_park"}, False),
        ("Ofenbauer", {"name": "Pressewelt Kaminsky", "shop": "newsagent"}, False),
        ("Musikverein", {"name": "Männergesangverein Beispiel", "club": "music"}, False),
        ("Orchester", {"name": "Sinfonieorchester Beispiel", "club": "music"}, True),
        ("Alpakahof", {"name": "Alpakagehege", "tourism": "attraction"}, False),
        ("Tiefkühlkost", {"name": "Salon Anna Eismann", "shop": "beauty"}, False),
        ("Taxiunternehmen", {"name": "Taxi Beispiel", "amenity": "taxi", "phone": "+49 30 000"}, True),
        ("Taxiunternehmen", {"name": "Hauptbahnhof", "amenity": "taxi"}, False),
        ("Reformhaus", {"name": "Reformhaus Beispiel", "shop": "health_food"}, True),
        ("Skigebiet", {"name": "SV Beispiel", "leisure": "sports_centre", "sport": "soccer;skiing"}, False),
    ],
)
def test_who_is_what_the_map_or_the_name_says(kind, tags, yes):
    assert bool(Area([("node", 1, 50.0, 8.0, json.dumps(tags))]).of([kind])) == yes


def test_where_a_name_is_proof():
    """Builders build houses too, so the pattern of the kind is only a guess. "Musterhaus" says it, a piano shop is no removal firm."""
    assert named_so("Fertighausanbieter", {"name": "Musterhaus Beispiel", "office": "estate_agent"})
    assert not named_so("Klaviertransport", {"name": "Klavierhaus Beispiel", "shop": "musical_instrument"})
    assert not named_so("Schloss", {"name": "Café am Schloss", "amenity": "cafe"})


@pytest.mark.parametrize(
    ("wish", "raw", "page", "yes"),
    [
        ("Handwerkskammer", {"name": "Tischler-Innung", "office": "chamber"}, "Mitglied der Handwerkskammer", False),  # all of them are
        ("Handwerkskammer", {"name": "Handwerkskammer Beispiel", "office": "chamber"}, "", True),
        ("IHK", {"name": "Industrie- und Handelskammer Beispiel", "office": "chamber"}, "", True),
        ("Rotes Kreuz", {"name": "Lions Club", "club": "yes"}, "Spende an das Rote Kreuz", False),
        ("Rotes Kreuz", {"name": "Kreisverband", "operator": "DRK", "office": "ngo"}, "", True),
        ("Kraftsportverein", {"name": "Fit & Fight", "leisure": "fitness_centre"}, "Kraftsport und Gewichtheben", False),
        ("Kraftsportverein", {"name": "Athletenclub 1909", "leisure": "sports_centre"}, "Kraftsport und Gewichtheben", True),
        ("Laufverein", {"name": "Lauffreunde Beispiel", "leisure": "sports_centre"}, "Unser Lauftreff. Unser Verein wächst", True),
    ],
)
def test_a_name_of_its_own_and_a_real_club(wish, raw, page, yes):
    found = known_of(wish, page, raw)
    assert bool(found and found["verdict"] == "yes") == yes
