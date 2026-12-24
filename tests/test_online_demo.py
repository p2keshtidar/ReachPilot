"""The static online demo must build from the recorded answers alone and must not leak or link anything it should not."""

import json
import re
from pathlib import Path

import pytest

import scripts.build_demo as build


@pytest.fixture(scope="module")
def site(tmp_path_factory):
    build.DIST = tmp_path_factory.mktemp("site") / "dist"
    import sys

    argv, sys.argv = sys.argv, ["build_demo.py"]
    try:
        build.main()  # fails if a prompt or the demo data changed without a new recording
    finally:
        sys.argv = argv
    return build.DIST


def pages(site: Path):
    return {p: p.read_text(encoding="utf-8") for p in site.rglob("*.html")}


def test_every_link_leads_somewhere(site):
    for page, html in pages(site).items():
        for url in re.findall(r'(?:href|src|action|data-assist|data-places|data-result)="([^"#]+)"', html):
            known = url.startswith(("https://github.com/p2keshtidar", "tel:", "https://www.openstreetmap.org/copyright", "https://open"))
            assert known or (page.parent / url).exists(), f"{page.name}: {url}"


def test_scenarios_have_results_and_messages(site):
    for i in (1, 2, 3):
        html = (site / f"results-{i}.html").read_text(encoding="utf-8")
        assert html.count('class="rank"') >= 4 and "Entwurf" in html
    assert "Marktfrisch" not in (site / "results-1.html").read_text(encoding="utf-8")  # the cashier job


def test_only_invented_contacts(site):
    text = " ".join(pages(site).values())
    assert all(m.endswith(".example") for m in re.findall(r"[\w.+-]+@([\w.-]+\w)", text))
    assert "fonts.googleapis.com" not in text and "Keshtidar" not in text


def test_posting_plan_is_part_of_the_demo(site):
    plan = (site / "results-4.html").read_text(encoding="utf-8")
    assert plan.count("data-post=") == 8 and "Instagram" in plan
    assert (site / "posts-4.ics").read_text(encoding="utf-8").count("BEGIN:VEVENT") == 8
    form = (site / "form-4.html").read_text(encoding="utf-8")
    assert form.count(" checked>") == 2 and "Spielecke" in form


def test_a_company_sets_itself_up_and_finds_occasions(site):
    firm = (site / "firm.html").read_text(encoding="utf-8")
    assert "Malerbetrieb Buntwerk GmbH" in firm and 'action="form-5.html"' in firm
    form = (site / "form-5.html").read_text(encoding="utf-8")
    assert form.count('name="sources"') == 3 and form.count("checked") >= 2 and 'data-places="places-5.json"' in form
    assert json.loads((site / "places-5.json").read_text(encoding="utf-8"))["awards"] >= 3
    found = (site / "results-5.html").read_text(encoding="utf-8")
    assert found.count('class="rank"') >= 3 and "Öffentlicher Auftrag über" in found
    match = (site / re.search(r'href="(match-\d+\.html)"', found)[1]).read_text(encoding="utf-8")
    assert "Vernetzen, ohne zu werben" in match and "cordis.europa.eu" not in match  # an invented project has no page there


def test_every_page_says_that_it_is_a_demo(site):
    assert all('class="demo-banner"' in html for html in pages(site).values())


def test_the_start_page_finds_goals_without_a_server(site):
    start = (site / "index.html").read_text(encoding="utf-8")
    assert "data-finder" in start and 'id="demo-pages"' in start and "form-4.html" in start
    data = json.loads((site / "static/goals.json").read_text(encoding="utf-8"))
    assert len(data["goals"]) == len(data["bias"]) >= 77 and set(data["notices"]) == {"crisis", "violence", "private"}
    assert (site / "static/goals.json").stat().st_size < 1_000_000  # a fifth of it on the way, compressed


def test_everything_after_the_search_is_there(site):
    today = (site / "today.html").read_text(encoding="utf-8")
    assert "Nachfassen und antworten (2)" in today and re.search(r'href="match-\d+\.html"', today)
    assert (site / "compare-2.html").read_text(encoding="utf-8").count('<th scope="col"') >= 6
    assert 'class="sheet"' in (site / "letters-2.html").read_text(encoding="utf-8")
    assert "Danken und etwas fragen" in today and "von 3" in (site / "numbers.html").read_text(encoding="utf-8")
    replies = {mode: json.loads((site / f"reply-{mode}.json").read_text(encoding="utf-8")) for mode in ("job_application", "sales", "inquiry")}
    assert {mode: r["kind"] for mode, r in replies.items()} == {"job_application": "appointment", "sales": "interest", "inquiry": "offer"}
    assert 'class="radar"' in (site / "results-3.html").read_text(encoding="utf-8")


def test_the_company_quotes_its_own_articles(site):
    plan = (site / "results-6.html").read_text(encoding="utf-8")
    assert plan.count("Fachwissen") >= 4 and "Im Frühling streichen Sie doch sicher am liebsten.“" in plan
    assert "bekannt werden" not in (site / "posts-6.csv").read_text(encoding="utf-8")  # the aim is for ReachPilot, not for the readers
    assert 'value="malerbetrieb-buntwerk.example"' in (site / "form-6.html").read_text(encoding="utf-8")


def test_the_town_and_the_route_run_without_a_server(site):
    form = (site / "form-3.html").read_text(encoding="utf-8")
    assert "data-scene" in form and 'data-place="Frankfurt' in form and form.count("data-part=") == 4
    assert (site / "static/scene.js").exists() and (site / "static/route.js").exists()
    head = form[: form.index("</head>")]
    assert (site / "static/travel.js").exists() and head.index("travel.js") < head.index("app.css")  # before the first paint


def test_every_match_has_its_building(site):
    found = (site / "results-5.html").read_text(encoding="utf-8")
    assert found.count("data-lot=") == found.count('class="rank"') and 'data-lot="Holzbau Brandt GmbH ' in found


def test_replies_stand_side_by_side(site):
    page = (site / "answers-3.html").read_text(encoding="utf-8")
    assert "40 × 33 € + 120 €" in page and "1.440 €" in page and page.count("am günstigsten") == 1


def test_the_real_town_flies_without_a_server(site):
    page = (site / "en/city-3.html").read_text(encoding="utf-8")
    assert "../city/{x}-{y}.json" in page and '"match-' in page and "/api/" not in page.split('id="city-data"')[1].split("</script>")[0]
    assert (site / "city/8587-5548.json").exists() and (site / "static/city-worker.js").exists()
