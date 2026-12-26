"""Every search gets the sites where these people or companies really are, and none that make no sense for it."""

import re
from urllib.parse import unquote, urlsplit

import pytest
from fastapi.testclient import TestClient

from reachpilot.app import create_app
from reachpilot.concepts import BY_ID, TREE
from reachpilot.instant import instant_profile, places_in
from reachpilot.profile import TargetProfile
from reachpilot.where import first_words, link, places, read, search_of, table, words_of
from tests.test_pipeline import make_services

CAREER = re.compile(r"beruf|arbeitgeber|netzwerk|mitgruender|selbststaendig|bekannt-werden|spenden|kunden|projekt|kunst|thema|geld")


def profile(text: str, concept: str) -> TargetProfile:
    c = BY_ID[concept]
    return instant_profile(text, c.mode, concept) or TargetProfile(mode=c.mode, concept=concept, offer_summary=text, industries=c.industries)


def names(concept: str) -> list[str]:
    return [name for name, _ in search_of(concept).sites]


@pytest.fixture
def app(settings):
    with TestClient(create_app(settings, services=make_services())) as c:
        yield c


def test_every_goal_has_sites_and_every_site_is_used():
    used = set()
    for c in TREE:
        found = names(c.id)
        assert found and len(set(found)) == len(found) and (c.door == "firms" or len(found) >= 2), c.id
        assert c.door == "firms" or search_of(c.id).text, c.id  # nobody should have to think of the first message alone
        used |= set(found)
    assert used == set(table().sites)
    for site in table().sites.values():
        assert site.url.startswith("https://") and all(site.why) and not re.search(r"\d+ ?(?:Mio|Millionen)", site.why[0]), site.id


def test_linkedin_is_no_place_for_love_friends_or_flatmates():
    for c in TREE:
        if c.door == "people" and c.who == "person" and not CAREER.search(c.id):
            assert not [x for x in names(c.id) if x.startswith(("linkedin", "xing"))], c.id
    assert names("people-person-partner-fuers-leben-finden")[0] == "parship"
    assert names("people-person-mitbewohner-finden")[0] == "wg-gesucht"


def test_owners_of_companies_are_on_linkedin():
    for concept in ("firms-company-kunden-gewinnen", "people-company-kunden-ueber-linkedin-gewinnen"):
        assert names(concept)[:2] == ["linkedin-leute", "linkedin-firmen"]
    first = places(profile("Wir verkaufen Kassensysteme an Restaurants in Bad Homburg", "firms-company-kunden-gewinnen"))[0]
    assert "Restaurant" in first.words and unquote(first.url).endswith("Bad Homburg") and " " not in first.url


@pytest.mark.parametrize("concept", [c.id for c in TREE])
def test_links_are_whole_and_carry_the_words(concept):
    for x in places(profile(BY_ID[concept].example, concept)):
        assert "{" not in x.url + x.words and " " not in x.url and x.words == x.words.strip()
        assert urlsplit(x.url).netloc == urlsplit(x.site.url).netloc
        assert set(re.findall(r"\{\w+\}", x.pattern)) <= {"{was}"}


def test_words_with_odd_signs_and_no_words_at_all():
    shop, linkedin = table().sites["gelbeseiten"], table().sites["linkedin-leute"]
    assert link(shop, "Bau & Holz/Möbel", "Köln") == "https://www.gelbeseiten.de/suche/Bau%20%26%20Holz%2FM%C3%B6bel/K%C3%B6ln"
    assert link(linkedin, "", "Köln") == "https://www.linkedin.com/"  # nothing to search for: the page itself
    assert words_of(profile("Ich suche eine Stelle als Pflegefachkraft in Mainz", "firms-person-stelle-finden"))["beruf"] == "Pflegefachkraft"


def test_the_name_of_a_site_is_no_town():
    assert places_in("Geschäftsführer sollen uns bei LinkedIn kennen") == [] and places_in("Chor in Bad Homburg") == ["Bad Homburg"]


def test_a_mistake_in_the_file_names_the_line():
    site = "= a | A | https://a.example/ | no | firms\nGut | Good\n"
    with pytest.raises(ValueError, match="Zeile 3"):
        read(f"{site}[gibt-es-nicht]")
    with pytest.raises(ValueError, match="Zeile 4"):
        read(f"{site}[=customers]\nsites=b")
    with pytest.raises(ValueError, match="Zeile 4.*ort"):
        read(f"{site}[=customers]\nwas={{ort}}")


def test_the_sites_stand_above_the_matches(app):
    c = BY_ID["people-person-partner-fuers-leben-finden"]
    page = app.post("/campaigns", data={"concept": c.id, "description": "Ich suche in Mainz eine Partnerin fürs Leben"})
    assert 'id="doors"' in page.text and "parship" in page.text and "linkedin.com" not in page.text  # usable before the search has started
    done = app.post(f"{page.url}/start", data={"offer_summary": "Partnerin", "industries": "Tanzschule", "regions": "Mainz"}).text
    assert done.index('id="doors" open') < done.index('class="matches"' if 'class="matches"' in done else "</main>")
    assert "Hier findest du die richtigen Leute" in done and 'rel="noopener noreferrer"' in done and 'class="gap"' in done
    assert "Here you find the right people" in app.get(f"{page.url}?lang=en").text


def test_advertising_on_linkedin_comes_with_the_law(app):
    page = app.post("/campaigns", data={"concept": "people-company-kunden-ueber-linkedin-gewinnen", "description": "Wir beraten Firmen in Mainz"})
    assert "erst erlaubt, wenn die Person zugestimmt hat" in page.text


def test_the_first_message_leaves_open_what_nobody_said():
    text = first_words(profile("Ich suche einen Mitbewohner in Marburg", "people-person-mitbewohner-finden"))
    assert "Marburg" in text and "[" in text
