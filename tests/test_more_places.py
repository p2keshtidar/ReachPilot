"""More places for every search: a second job board, a second way of mapping, twice the distance if there is little."""

import httpx
import numpy as np

from reachpilot.instant import instant_profile
from reachpilot.profile import TargetProfile, employment_in, strip_kind, subject_in
from reachpilot.quick import nearest_kind, sort_by_words
from reachpilot.sources.arbeitnow import ArbeitnowSource, town_of
from reachpilot.sources.ba_jobs import BAJobSource
from reachpilot.sources.base import Candidate
from reachpilot.sources.kinds import ALSO, INDUSTRY_TAGS, osm_filters
from reachpilot.ui import _unread

JOBS = [
    ("Werkstudent (m/w/d) Softwareentwicklung", "Frankfurt am Main, Germany", False),
    ("Senior Software Engineer", "Frankfurt", False),
    ("Working Student Software Engineering", "Munich", False),
    ("Koch (m/w/d)", "Mainz", False),
    ("Software Developer", "Remote", True),
]


def board(calls):
    def answer(request):
        calls.append(str(request.url))
        page = int(request.url.params["page"])
        data = [
            {"title": t, "company_name": f"Firma {i}", "location": where, "remote": far, "url": f"https://jobs.example/{i}", "created_at": 1798170917,
             "description": "<p>Wir bauen <b>Software</b>.</p>"}
            for i, (t, where, far) in enumerate(JOBS)
        ]  # fmt: skip
        return httpx.Response(200, json={"data": data if page == 1 else []})

    return ArbeitnowSource(httpx.Client(transport=httpx.MockTransport(answer)))


def test_the_second_board_is_searched_on_this_computer():
    calls = []
    source = board(calls)
    p = TargetProfile(mode="job_application", offer_summary="x", job_titles=["Softwareentwicklung"], employment_type="Werkstudent")
    p.regions = ["Frankfurt am Main"]
    found = source.search(p, 50)
    assert [c.name for c in found] == ["Firma 0"] and found[0].distance_km < 10 and "Wir bauen" in found[0].description
    assert found[0].source_url == "https://jobs.example/0" and found[0].legal_basis == "job_posting"
    regular = source.search(p.model_copy(update={"employment_type": "Vollzeit", "remote_ok": True, "job_titles": ["Software Engineer"]}), 50)
    assert {c.name for c in regular} == {"Firma 1", "Firma 4"}  # no student job, nobody from Munich
    again = Candidate(name="x", source="arbeitnow", source_url=found[0].source_url)
    source.enrich(again)  # a question to all matches needs the posting once more
    assert "Wir bauen" in again.description
    assert len(calls) == 8 and not any("Software" in c or "Frankfurt" in c for c in calls)  # fetched once, and nothing about the search is sent


def test_towns_in_english():
    assert town_of("Cologne, Germany") and town_of("Berlin Office") and town_of("Remote") is None and town_of("") is None


def test_little_nearby_means_looking_further():
    asked = []

    def answer(request):
        km = request.url.params["umkreis"]
        asked.append(km)
        many = 2 if km == "25" else 6
        jobs = [{"firma": f"F{i}", "referenznummer": f"r{i}", "stellenangebotsTitel": "Koch"} for i in range(many)]
        return httpx.Response(200, json={"ergebnisliste": jobs})

    source = BAJobSource(httpx.Client(transport=httpx.MockTransport(answer)))
    p = TargetProfile(mode="job_application", offer_summary="x", job_titles=["Koch"], regions=["Mainz"], radius_km=25)
    assert [c.name for c in source.search(p, 50)] == ["F0", "F1", "F2", "F3", "F4", "F5"] and asked == ["25", "50"]


def test_every_kind_is_looked_up_the_second_way_too():
    assert set(ALSO) <= set(INDUSTRY_TAGS) and '["healthcare"="dentist"]' in osm_filters(["Zahnarzt"], [])
    assert all(f.startswith("[") and f.endswith("]") for more in ALSO.values() for f in more)


def test_how_many_are_left():
    assert _unread("Start\nVorauswahl: die 40 besten von 259 werden genau geprüft\nFertig") == 219
    assert _unread("Vorauswahl: die 40 besten von 90\nVorauswahl: die 40 besten von 50 werden") == 10 and _unread("Fertig") == 0


def test_a_town_the_list_does_not_know_never_means_the_whole_world():
    """'Frankfurt' is a name of two towns. A search there once brought postings from London and Sydney."""
    p = TargetProfile(mode="job_application", offer_summary="x", job_titles=["Software Engineer"], regions=["Freiburg"], radius_km=25)
    lost = board([])
    assert lost.search(p.model_copy(update={"regions": ["Quatschhausen"]}), 50) == []
    asked = []
    lost.position = lambda name: asked.append(name) or (50.11, 8.68)  # what the map says
    assert [c.name for c in lost.search(p.model_copy(update={"regions": ["Rhein-Main"]}), 50)] == ["Firma 1"] and asked == ["Rhein-Main"]
    assert [c.name for c in lost.search(p.model_copy(update={"regions": ["Frankfurt"]}), 50)] == ["Firma 1"]  # the big one is meant


def test_postings_from_other_countries_are_left_out():
    far = [("Software Engineer", "London", False), ("Software Engineer", "Sydney", True), ("Software Engineer", "Berlin", False)]
    far += [("Software Engineer", "Remote", True)]

    def answer(request):
        data = [{"title": t, "company_name": w, "location": w, "remote": r, "url": f"https://jobs.example/{w}"} for t, w, r in far]
        return httpx.Response(200, json={"data": data if request.url.params["page"] == "1" else []})

    p = TargetProfile(mode="job_application", offer_summary="x", job_titles=["Software Engineer"])
    for remote, right in ((False, ["Berlin"]), (True, ["Berlin", "Remote"])):
        source = ArbeitnowSource(httpx.Client(transport=httpx.MockTransport(answer)))
        assert [c.name for c in source.search(p.model_copy(update={"remote_ok": remote}), 50)] == right


def test_every_student_job_nearby_is_looked_at():
    asked = []

    def answer(request):
        q = dict(request.url.params)
        asked.append((q["was"], q["page"]))
        many = {("Werkstudent", "1"): 100, ("Werkstudent", "2"): 7}.get((q["was"], q["page"]), 1)
        return httpx.Response(200, json={"ergebnisliste": [{"firma": f"F{i}", "referenznummer": f"{q['page']}-{i}"} for i in range(many)]})

    p = TargetProfile(mode="job_application", offer_summary="x", job_titles=["Informatik"], regions=["Mainz"], employment_type="Werkstudent")
    found = BAJobSource(httpx.Client(transport=httpx.MockTransport(answer))).search(p, 400)
    assert asked == [("Werkstudent Informatik", "1"), ("Werkstudent", "1"), ("Werkstudent", "2")] and len(found) == 107


def test_a_student_looks_for_a_job_beside_the_studies():
    assert employment_in("Informatikstudent") == "Werkstudent" and subject_in("Informatikstudent") == "Informatik"
    assert subject_in("Ich studiere Maschinenbau in Kassel") == "Maschinenbau" and subject_in("BWL-Studentin") == "BWL"
    assert employment_in("Studentin sucht Nebenjob in Mainz") == "Minijob" and employment_in("Student sucht Praktikum") == "Praktikum"
    assert employment_in("Jurastudentin sucht Nebenjob") == "Werkstudent"
    assert employment_in("Absolventin, ehemals Studentin") == "" and employment_in("Studentenwohnheim gesucht") == ""
    assert subject_in("Werkstudent") == "" and strip_kind("Informatikstudent") == "Informatik" and strip_kind("Marketing-Praktikant") == "Marketing"
    p = instant_profile("Informatikstudent in Mainz", "job_application", "firms-person-stelle-finden")
    assert (p.job_titles, p.employment_type, p.regions) == (["Informatik"], "Werkstudent", ["Mainz"])


def test_a_bare_job_title_needs_no_language_model():
    p = instant_profile("Data Analyst Vollzeit in Berlin", "job_application", "firms-person-stelle-finden")
    assert (p.job_titles, p.employment_type, p.regions) == (["Data Analyst"], "Vollzeit", ["Berlin"])
    assert instant_profile("Koch in Mainz", "job_application", "firms-person-stelle-finden").job_titles == ["Koch"]
    assert instant_profile("Ich suche eine Stelle in Berlin", "job_application", "firms-person-stelle-finden") is None  # which one?
    assert instant_profile("irgendwas mit Menschen in Berlin", "job_application", "firms-person-stelle-finden") is None


def test_the_field_of_work_decides_for_students():
    """A stand-in for the small model: one axis for computers, one for selling, one for everything else."""

    class Axes:
        def embed(self, texts, timeout=None):
            def place(t):
                low = t.lower()
                computers, selling = any(w in low for w in ("informatik", "devops", "daten")), any(w in low for w in ("verkauf", "vertrieb"))
                v = np.array([1.0 * computers, 1.0 * selling, 0.0 if computers or selling else 1.0])
                return v / np.linalg.norm(v)

            return np.array([place(t) for t in texts])

    titles = ("Werkstudent DevOps", "Werkstudent Verkauf", "Werkstudent (m/w/d)")
    cands = [Candidate(name="x", title=t, source="s", source_url=t, raw={"by_kind": True}) for t in titles]
    p = TargetProfile(mode="job_application", offer_summary="x", job_titles=["Informatik"], employment_type="Werkstudent")
    sort_by_words(p, cands, Axes())
    assert [c.match for c in cands] == ["exact", "different", "different"]  # the last one says nothing about the work


def test_whom_a_sentence_is_after():
    def kinds(text, mode="sales", concept="customers"):
        p = instant_profile(text, mode, concept)
        return p and (p.industries, p.must_have)

    assert kinds("Wir beliefern Eisdielen in Ulm mit Waffeln") == (["Eisdiele"], [])  # the waffles are ours
    assert kinds("Unsere Brauerei sucht Gaststätten in Bamberg als Kunden") == (["Restaurant"], [])  # not other breweries
    assert kinds("Ich fotografiere für Weingüter und Winzer in Mainz") == (["Weingut"], [])
    assert kinds("Suche einen Chor in Bonn", "inquiry", "service") == (["Musikverein"], [])
    assert kinds("Brauche neue Reifen in Gießen", "inquiry", "service") == (["Reifenhandel"], [])
    assert kinds("Suche eine Metzgerei in Kassel mit Partyservice", "inquiry", "service") == (["Metzgerei"], ["Partyservice"])
    p = instant_profile("Ausbildung zum Fachinformatiker in Hanau", "job_application", "firms-person-stelle-finden")
    assert (p.job_titles, p.employment_type) == (["Fachinformatiker"], "Ausbildung")


def test_a_vague_word_leads_to_a_known_kind():
    class Two:
        def embed(self, texts, timeout=None):
            return np.array([[1.0, 0.0] if "ventlocation" in t or "Festorganisation" in t or "Raum" in t else [0.0, 1.0] for t in texts])

    assert nearest_kind(["Festorganisation"], "Wir suchen einen Raum", Two()) == ["Eventlocation"]
    assert nearest_kind(["Restaurant"], "Wir suchen einen Raum", Two()) == ["Restaurant"] and nearest_kind(["Xy"], "z", None) == ["Xy"]


def test_who_builds_a_solar_roof():
    assert instant_profile("Suche eine Autowerkstatt in Paderborn", "inquiry", "service").industries == ["Werkstatt"]
    p = instant_profile("Wer baut mir eine Solaranlage in Kassel aufs Dach", "inquiry", "service")
    assert p.industries == ["Solartechnik"] and "electrician" in " ".join(osm_filters(p.industries, []))


def test_a_specialist_is_not_any_doctor():
    p = instant_profile("Suche einen Kinderarzt in Mainz", "inquiry", "service")
    assert p.industries == ["Kinderarzt"] and osm_filters(p.industries, []) == ['["healthcare:speciality"~"paediatrics"]']
    assert instant_profile("Wir suchen einen Raum für 50 Personen in Marburg", "inquiry", "service").industries == ["Eventlocation"]
